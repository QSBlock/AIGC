#!/usr/bin/env python
"""Post-process 3D previz renders (run with the system Python, not Blender's).

Usage:
    python previz_post.py <out_dir>

Reads out_dir/meta.json + out_dir/frames/*.png, then writes:
    whitebox.mp4, depth.mp4 (if depth frames exist)
    whitebox_first.png, whitebox_last.png
    contact_sheet.jpg
and enriches meta.json with probe info.
"""

import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise SystemExit(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{proc.stderr[-2000:]}")
    return proc.stdout


def probe(path):
    out = run(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-count_frames",
            "-show_entries",
            "stream=codec_name,width,height,r_frame_rate,nb_read_frames,pix_fmt:format=duration",
            "-of",
            "json",
            str(path),
        ]
    )
    data = json.loads(out)
    stream = (data.get("streams") or [{}])[0]
    fmt = data.get("format") or {}
    return {
        "codec": stream.get("codec_name"),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "r_frame_rate": stream.get("r_frame_rate"),
        "frames": int(stream.get("nb_read_frames") or 0),
        "pix_fmt": stream.get("pix_fmt"),
        "duration_s": float(fmt.get("duration") or 0.0),
    }


def encode(frames, fps, prefix, out_mp4, crf):
    if not frames:
        return None
    # require contiguous numbering starting at 1
    pattern = str(frames[0].parent / f"{prefix}_%04d.png")
    run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-framerate",
            str(fps),
            "-start_number",
            "1",
            "-i",
            pattern,
            "-c:v",
            "libx264",
            "-preset",
            "medium",
            "-crf",
            str(crf),
            "-pix_fmt",
            "yuv420p",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ]
    )
    return probe(out_mp4)


def load_font(size):
    for cand in (
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
    ):
        try:
            return ImageFont.truetype(cand, size)
        except Exception:
            continue
    return ImageFont.load_default()


def make_contact_sheet(frames, fps, out_jpg):
    n = len(frames)
    if n == 0:
        return None
    count = min(8, n)
    if count == 1:
        idxs = [0]
    else:
        idxs = [round(i * (n - 1) / (count - 1)) for i in range(count)]
    cols = 4 if count > 4 else count
    rows = math.ceil(count / cols)
    with Image.open(frames[0]) as probe_im:
        aspect = probe_im.width / max(1, probe_im.height)
    if aspect >= 1.2:
        tw, th = 480, round(480 / aspect)
    else:
        th = 360
        tw = round(360 * aspect)
    pad = 10
    label_h = 30
    title_h = 34
    W = cols * tw + (cols + 1) * pad
    H = title_h + rows * (th + label_h) + (rows + 1) * pad
    sheet = Image.new("RGB", (W, H), (18, 20, 24))
    draw = ImageDraw.Draw(sheet)
    f_title = load_font(20)
    f_label = load_font(16)
    draw.text((pad, 8), f"previz whitebox  |  {fps} fps  |  {n} frames ({n / fps:.2f}s)", fill=(230, 232, 236), font=f_title)
    for k, idx in enumerate(idxs):
        r, c = divmod(k, cols)
        x = pad + c * (tw + pad)
        y = title_h + pad + r * (th + label_h + pad)
        im = Image.open(frames[idx]).convert("RGB").resize((tw, th), Image.LANCZOS)
        sheet.paste(im, (x, y))
        label = f"#{idx + 1:04d}  t={idx / fps:.2f}s"
        draw.text((x + 4, y + th + 5), label, fill=(210, 214, 222), font=f_label)
    sheet.save(out_jpg, quality=92)
    return str(out_jpg)


def main():
    if len(sys.argv) < 2:
        raise SystemExit("usage: python previz_post.py <out_dir>")
    out_dir = Path(sys.argv[1]).resolve()
    meta_path = out_dir / "meta.json"
    meta = json.loads(meta_path.read_text(encoding="utf-8"))
    fps = int(meta["fps"])
    frames_dir = out_dir / "frames"
    whitebox = sorted(frames_dir.glob("whitebox_*.png"))
    depth = sorted(frames_dir.glob("depth_*.png"))

    outputs = {}
    if whitebox:
        info = encode(whitebox, fps, "whitebox", out_dir / "whitebox.mp4", 16)
        outputs["whitebox.mp4"] = info
        shutil.copyfile(whitebox[0], out_dir / "whitebox_first.png")
        shutil.copyfile(whitebox[-1], out_dir / "whitebox_last.png")
        make_contact_sheet(whitebox, fps, out_dir / "contact_sheet.jpg")
        outputs["contact_sheet.jpg"] = "ok"
    if depth:
        outputs["depth.mp4"] = encode(depth, fps, "depth", out_dir / "depth.mp4", 12)

    meta["outputs"] = outputs
    meta["n_frames_found"] = {"whitebox": len(whitebox), "depth": len(depth)}
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({"meta": str(meta_path), "outputs": outputs}, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
