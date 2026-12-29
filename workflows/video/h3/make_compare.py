# -*- coding: utf-8 -*-
"""Compare the local H3 depth-reference run with the accepted Seedance run."""
from pathlib import Path as _HomePath
from PIL import Image, ImageDraw
import os
import subprocess
import tempfile

ROOT = str(_HomePath.home() / r"AIGC")
SRC = ROOT + r"\production_workflow\projects\anime_blue_dance\assets\ref_video.mp4"
DEPTH = ROOT + r"\projects\depthref_h3_01\inputs\source_depth_3x4pad.mp4"
OLD_H3 = ROOT + r"\production_workflow\projects\anime_blue_dance\final.mp4"
LOCAL_H3 = ROOT + r"\projects\depthref_h3_01\video.mp4"
SEEDANCE = ROOT + r"\projects\depthref_seedance_01\video.mp4"
OUT_SHEET = ROOT + r"\projects\depthref_h3_01\compare_depth_oldh3_localh3_seedance.jpg"
OUT_VIDEO = ROOT + r"\projects\depthref_h3_01\depth_localh3_seedance_compare.mp4"

TIMES = [0.0, 1.5, 2.5, 4.0, 6.0, 7.0, 9.0, 12.0, 13.9]
W, H = 216, 320
HEAD = 34
ROW_LABEL = 22
ROWS = [
    ("source RGB", SRC),
    ("depth control", DEPTH),
    ("old local H3 2:3", OLD_H3),
    ("new local H3 3:4", LOCAL_H3),
    ("Cloud Seedance 2.5", SEEDANCE),
]


def fit(im):
    im = im.convert("RGB")
    r = min(W / im.width, H / im.height)
    nw, nh = max(1, round(im.width * r)), max(1, round(im.height * r))
    tile = Image.new("RGB", (W, H), (10, 10, 12))
    tile.paste(im.resize((nw, nh), Image.LANCZOS), ((W - nw) // 2, (H - nh) // 2))
    return tile


def grab(video, t, tag, tmp):
    path = os.path.join(tmp, f"{tag}_{t}.jpg")
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", str(t), "-i", video, "-frames:v", "1", path],
        check=True,
    )
    return Image.open(path)


def main():
    cols = len(TIMES)
    sheet = Image.new("RGB", (cols * W, HEAD + len(ROWS) * (H + ROW_LABEL)), (18, 20, 24))
    d = ImageDraw.Draw(sheet)
    d.text(
        (8, 9),
        "depth control / old local H3 (2:3) / new local H3 (3:4) / Cloud Seedance 2.5 (accepted) - same timestamps",
        fill=(235, 235, 240),
    )
    tmp = tempfile.mkdtemp()
    for c, t in enumerate(TIMES):
        x = c * W
        d.text((x + 4, HEAD + 2), f"{t:.1f}s", fill=(255, 220, 120))
        for r, (label, video) in enumerate(ROWS):
            y = HEAD + ROW_LABEL + r * (H + ROW_LABEL)
            d.text((x + 4, y - 13), label, fill=(150, 200, 255))
            sheet.paste(fit(grab(video, t, f"r{r}", tmp)), (x, y))
    sheet.save(OUT_SHEET, quality=92)
    print(OUT_SHEET)

    # Three-panel synchronized review: depth, local H3, Seedance.
    cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-i", DEPTH, "-i", LOCAL_H3, "-i", SEEDANCE,
        "-filter_complex",
        "[0:v]fps=24,scale=270:360:force_original_aspect_ratio=decrease,pad=280:380:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[a];"
        "[1:v]fps=24,scale=270:360:force_original_aspect_ratio=decrease,pad=280:380:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[b];"
        "[2:v]fps=24,scale=270:360:force_original_aspect_ratio=decrease,pad=280:380:(ow-iw)/2:(oh-ih)/2:black,setpts=PTS-STARTPTS[c];"
        "[a][b][c]hstack=inputs=3[out]",
        "-map", "[out]", "-an", "-c:v", "libx264", "-preset", "medium", "-crf", "20",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", OUT_VIDEO,
    ]
    subprocess.run(cmd, check=True)
    print(OUT_VIDEO)


if __name__ == "__main__":
    main()
