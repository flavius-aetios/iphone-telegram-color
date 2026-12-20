"""Estimate a clip-specific 3D LUT from paired, visually aligned frames."""
import subprocess

import numpy as np


def raw(path, vf):
    return subprocess.check_output([
        "ffmpeg", "-v", "error", "-nostdin", "-xerror", "-i", path, "-map", "0:V:0",
        "-vf", vf + ",setpts=N", "-enc_time_base", "1:30",
        "-fps_mode", "passthrough", "-f", "rawvideo", "-"
    ])


def thumbnails(path):
    data = raw(path, "scale=32:18:flags=area,format=gray,settb=1/30")
    return np.frombuffer(data, np.uint8).reshape(-1, 576)


def normalized(data):
    x = data.astype("f")
    x -= x.mean(1, keepdims=True)
    return x / np.maximum(np.linalg.norm(x, axis=1, keepdims=True), 1)


def align(src, ref):
    a, b = thumbnails(src), thumbnails(ref)
    ids = np.linspace(0, len(b) - 1, min(len(b), 45), dtype=int)
    query = normalized(b[ids])
    scores = np.concatenate([query @ normalized(a[i:i+4096]).T
                             for i in range(0, len(a), 4096)], axis=1)
    best = scores.argmax(1)
    quality = scores.max(1)
    # Estimate a single time mapping robust to repeated poses and trimmed ends.
    di = ids[:, None] - ids
    ds = best[:, None] - best
    pairs = (di > len(b) / 4) & (ds > 0) & (np.minimum.outer(quality, quality) > .96)
    if pairs.sum() < 5:
        raise ValueError("No reliable temporal alignment. Check the reference.")
    slope = np.median(ds[pairs] / di[pairs])
    offset = np.median((best - slope * ids)[quality > .96])
    aligned = []
    for row, index in enumerate(ids):
        center = round(index * slope + offset)
        lo, hi = max(0, center - 3), min(len(a), center + 4)
        if hi <= lo:
            continue
        j = lo + scores[row, lo:hi].argmax()
        if scores[row, j] > .96 and (not aligned or j > aligned[-1][0]):
            aligned.append((j, index))
    if len(aligned) < max(6, len(ids) * .65):
        raise ValueError("Too few matching frames. Check for crops, edits or a different clip.")
    print(f"Matched {len(aligned)} pairs. Source frame ~ {slope:.5f} * reference + {offset:.2f}", flush=True)
    return np.array(aligned).T


def samples(path, indices):
    select = "+".join(f"eq(n,{n})" for n in indices)
    data = raw(path, f"select='{select}',zscale=w=480:h=270:filter=bilinear,format=yuv444p16le,settb=1/30")
    return np.frombuffer(data, "<u2").reshape(len(indices), 3, 270, 480).transpose(0, 2, 3, 1).astype("f") / 256


def features(x):
    u, v = (x[:, 1:].T - 128) / 16
    return np.column_stack([np.ones_like(u), u, v, u*u, v*v, u*v])


def fit(source, reference):
    order = source[:, 0].argsort()
    x = source[order].astype(float)
    target = reference[order].astype(float)
    knots = np.arange(16, 236, 4)
    params = np.full((len(knots), 6, 3), np.nan)
    ridge = np.diag([0, 5, 5, 80, 80, 80, 1, 25, 25, 1])
    for i, k in enumerate(knots):
        lo, hi = x[:, 0].searchsorted([k-7, k+7])
        if hi - lo < 120:
            continue
        d = x[lo:hi]
        z = target[lo:hi] - d
        h = (d[:, 0] - k) / 7
        w = (1 - h*h)**2
        if w.sum() < 50:
            continue
        f = features(d)
        f = np.column_stack([f, h, h*f[:, 1], h*f[:, 2], h*h])
        wt = w
        for _ in range(3):
            fw = f.T * wt
            p = np.linalg.solve(fw @ f + ridge, fw @ z)
            wt = w / (1 + np.sum((z - f @ p)**2, axis=1) / 8)
        params[i] = p[:6]
    good = np.isfinite(params[:, 0, 0])
    if good.sum() < 4:
        raise ValueError("Insufficient tonal range to fit a LUT")
    for col in params.reshape(len(knots), -1).T:
        col[:] = np.interp(knots, knots[good], col[good])
    return params


def write_cube(params, path):
    n = 65
    blue, green, red = np.indices((n, n, n)).reshape(3, -1) / (n - 1)
    y = .2627*red + .678*green + .0593*blue
    v = np.column_stack([16 + 219*y, 128 + 112*(blue-y)/.9407, 128 + 112*(red-y)/.7373])
    k = ((v[:, 0] - 16) / 4).clip(0, len(params) - 1.001)
    i = k.astype(int)
    t = (k - i)[:, None]
    f = features(v)
    v += np.einsum("ij,ijk->ik", f, params[i]) * (1-t) + np.einsum("ij,ijk->ik", f, params[i+1]) * t
    y, u, cr = ((v - [16, 128, 128]) / [219, 224, 224]).T
    r = y + 1.5748 * cr
    b = y + 1.8556 * u
    g = (y - .2126*r - .0722*b) / .7152
    lut = np.column_stack([r, g, b]).clip(0, 1)
    np.savetxt(path, lut, fmt="%.7f", header="LUT_3D_SIZE 65", comments="")


def calibrate(src, ref, work):
    ix, iy = align(src, ref)
    a, b = samples(src, ix), samples(ref, iy)
    params = fit(a[1::2].reshape(-1, 3), b[1::2].reshape(-1, 3))
    write_cube(params, work / "match.cube")
    return ix[::2], b[::2].copy()


def compare(path, indices, target):
    error = abs(samples(path, indices) - target).mean((0, 1, 2), dtype=float)
    print(f"Holdout MAE Y/Cb/Cr (8-bit, {len(indices)} frames): {error.round(3)}")
    if np.any(error > [6, 4, 4]):
        raise ValueError("Poor match on held-out frames. Inspect temporal alignment and color tags.")

