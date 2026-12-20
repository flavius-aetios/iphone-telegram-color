"""Local HLG to Rec.709 conversion with optional paired video calibration."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
FILTER = (
    "zscale=m=gbr:r=full,format=gbrp16le,lut3d=file=match.cube:interp=tetrahedral,"
    "setparams=color_primaries=bt709:color_trc=bt709:colorspace=gbr:range=full,"
    "zscale=m=bt709:r=limited:dither=error_diffusion,format=yuv420p,"
    "sidedata=mode=delete:type=DOVI_RPU_BUFFER,sidedata=mode=delete:type=DOVI_METADATA,"
    "sidedata=mode=delete:type=AMBIENT_VIEWING_ENVIRONMENT"
)


def probe(path):
    info = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-show_streams", "-show_format", "-of", "json", path]))
    video = next(s for s in info["streams"] if s["codec_type"] == "video"
                 and not s["disposition"]["attached_pic"])
    video["seconds"] = float(video.get("duration") or info["format"]["duration"])
    video["audio"] = [s["codec_name"] for s in info["streams"] if s["codec_type"] == "audio"]
    angle = next((s["rotation"] for s in video.get("side_data_list", []) if "rotation" in s), 0)
    size = video["width"], video["height"]
    video["display"] = size[::-1] if abs(angle) % 180 == 90 else size
    return video


def tags(v):
    return tuple(v.get("color_" + k) for k in ("space", "primaries", "transfer", "range"))


def encode(src, meta, profile, work):
    tmp = work / "output.mp4"
    audio = meta["audio"]
    mode = ["-c:a", "copy"] if not audio or audio[0] == "aac" else ["-c:a", "aac", "-b:a", "256k"]
    rate = []
    num, den = map(int, meta["time_base"].split("/"))
    if num == 1:
        rate = ["-video_track_timescale", str(den)]
    subprocess.run([
        "ffmpeg", "-nostdin", "-v", "error", "-xerror", "-stats_period", "10", "-stats",
        "-n", "-i", src, "-map", f"0:{meta['index']}", "-map", "0:a:0?", "-map_metadata", "-1",
        "-vf", FILTER, "-c:v", "libx264", "-preset", "medium", "-crf", "16",
        "-pix_fmt", "yuv420p", "-colorspace", "bt709", "-color_trc", "bt709",
        "-color_primaries", "bt709", "-color_range", "tv", "-fps_mode", "passthrough",
        "-enc_time_base", "demux", *rate, *mode, "-movflags", "+faststart", tmp
    ], cwd=profile, check=True)
    out = probe(tmp)
    if (tags(out) != ("bt709", "bt709", "bt709", "tv") or out["display"] != meta["display"]
            or abs(out["seconds"] - meta["seconds"]) > 0.1
            or (meta.get("nb_frames") and out.get("nb_frames") != meta["nb_frames"])
            or bool(out["audio"]) != bool(audio)):
        raise ValueError("Output stream validation failed")
    subprocess.run(["ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", tmp,
                    "-map", "0:v:0", "-map", "0:a:0?", "-f", "null", "-"], check=True)
    return tmp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("--reference", type=Path, help="SDR Telegram copy of this exact recording")
    parser.add_argument("-o", "--output", type=Path)
    args = parser.parse_args()
    src = args.source.resolve(strict=True)
    dest = (args.output or src.with_name(src.stem + "_Telegram_match.mp4")).absolute()
    if dest.suffix.lower() != ".mp4" or os.path.lexists(dest):
        raise ValueError(f"Choose a new MP4 path with -o. No overwrite: {dest}")
    meta = probe(src)
    if tags(meta) != ("bt2020nc", "bt2020", "arib-std-b67", "tv"):
        raise ValueError(f"Expected limited-range BT.2020 HLG. Found {tags(meta)}")
    if len(meta["audio"]) > 1:
        raise ValueError("Multiple audio tracks. Select or preserve the required tracks separately.")
    with tempfile.TemporaryDirectory(prefix="hlg-", dir=dest.parent) as folder:
        work = Path(folder)
        profile = ROOT / "assets"
        if args.reference:
            from calibrate import calibrate, compare
            ref = args.reference.resolve(strict=True)
            target = probe(ref)
            w, h = meta["display"]
            rw, rh = target["display"]
            if (ref == src or abs((w * rh) / (h * rw) - 1) > 0.015 or
                    target.get("color_transfer") in ("arib-std-b67", "smpte2084") or
                    target.get("color_primaries") == "bt2020" or target.get("color_range") == "pc"):
                raise ValueError("Expected an SDR limited-range copy with matching orientation and framing")
            check = calibrate(src, ref, work)
            profile = work
        tmp = encode(src, meta, profile, work)
        if args.reference:
            compare(tmp, *check)
        if os.name == "nt":
            tmp.rename(dest)  # On Windows rename fails if the destination now exists.
        else:
            os.link(tmp, dest)
    print(f"OK {dest} | {meta['display']} | {meta['seconds']:.3f}s | {dest.stat().st_size} bytes")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, ImportError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))

