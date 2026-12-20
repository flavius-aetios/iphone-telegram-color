# Telegram-style color for iPhone video

[Русский](README.md) · **English**

If an iPhone HDR clip looks washed out on an SDR screen but the copy you get from Telegram looks better, this tool can reproduce a similar look on your computer. It converts HLG video to **SDR Rec.709** and saves a separate MP4. Run it as a Codex skill or a standalone Python script.

**You only need the original video to get started.** The script processes files locally and never uploads your footage.

| What you have | Which mode to use |
| --- | --- |
| The original iPhone video | Use the built-in color profile. It was fitted to an iPhone 13 mini recording and its SDR copy from Telegram. Results can vary with lighting. |
| The original and an SDR copy of the same recording | Use `--reference` to fit a profile for that clip. Both video and audio come from the original. |

## Quick start

You'll need Python 3.10+, Git for cloning, and both FFmpeg and `ffprobe` on your `PATH`. Your FFmpeg build must support `libx264`, `zscale`, `lut3d`, `setparams` and `sidedata`. Tested on Windows with FFmpeg 9.1.

Clone the repository into your Codex skills directory. These commands work in PowerShell and Bash. If the skill is already installed, open its directory and skip the clone step.

```sh
git clone https://github.com/flavius-aetios/iphone-telegram-color.git "$HOME/.codex/skills/iphone-telegram-color"
cd "$HOME/.codex/skills/iphone-telegram-color"
```

### In Codex

Start a new chat in the folder containing your videos and name the file you want to convert.

> $iphone-telegram-color Convert clip.MOV with the built-in profile. Keep the original.

For reference matching, name both files.

> $iphone-telegram-color Match the colors of clip.MOV to clip_telegram.mp4.

### From the command line

Run the following commands from the repository root. Replace the sample paths with your own. If your Python executable is called `python3`, use that command in place of `python`.

```sh
python scripts/convert.py "path/to/clip.MOV"
```

The script saves `clip_Telegram_match.mp4` next to the original and refuses to overwrite existing files. To choose another name, add `-o "path/to/result.mp4"`. The destination directory must already exist.

## Getting a closer match to Telegram

Install NumPy in the Python environment that runs the script. Use an SDR copy of **the same recording** with the same framing.

```sh
python -m pip install numpy
python scripts/convert.py "path/to/clip.MOV" --reference "path/to/clip_telegram.mp4" -o "path/to/matched.mp4"
```

The script finds matching frames, estimates the time offset and fits a temporary 3D lookup table (LUT). It checks brightness and color against the reference on a separate set of frames. The built-in profile stays unchanged.

If the reference is trimmed at either end, the output still includes the full recording. Cuts within the clip, cropping or very little movement can prevent reliable alignment. If matching fails, check the file pair or run the script without `--reference`.

## Compatibility and quality

- **Input** — limited-range BT.2020 HLG, including the compatible base layer of Dolby Vision 8.4. The source can have one audio track or none. The script rejects SDR, PQ and incompatible color tags.
- **Output** — MP4, H.264, 8-bit SDR Rec.709, CRF 16. Encoding is lossy. Bitrate and file size depend on the scene. The script preserves display resolution, accounting for rotation, and frame timestamps.
- **Audio** — AAC passes through unchanged. Other audio codecs are converted to 256 kbps AAC. The script leaves out auxiliary camera tracks and global source metadata.

To check the color tags on your original, run

```sh
ffprobe -v error -select_streams V:0 -show_entries stream=color_space,color_primaries,color_transfer,color_range -of default=nw=1 "path/to/clip.MOV"
```

Expected values are `color_space=bt2020nc`, `color_primaries=bt2020`, `color_transfer=arib-std-b67` and `color_range=tv`.

This is an independent project. It approximates Telegram's output using SDR examples. The match depends on the footage.
