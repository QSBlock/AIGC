# -*- coding: utf-8 -*-
"""Stitch the four full-run segments, dropping each duplicated guide frame."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] / "production_workflow"
sys.path.insert(0, str(ROOT))
from pwlib.common import FFMPEG, ffprobe_video, run_cmd  # noqa: E402

PROJECT = Path(__file__).resolve().parent
RUN_ROOT = PROJECT / "runs" / "full_22s"
FINAL = RUN_ROOT / "ling_liekongwu_full_736x1312_24fps_534f.mp4"
COMPARE = PROJECT / "analysis" / "compare_full_ref_n6.mp4"
SOURCE_MASTER = PROJECT / "inputs" / "source_736x1312_24fps_534f.mp4"


def check_segment(seg_id: str, frames: int) -> Path:
    path = RUN_ROOT / seg_id / "video.mp4"
    info = ffprobe_video(path)
    if (info["width"], info["height"], info["frames"]) != (736, 1312, frames):
        raise RuntimeError(f"{seg_id}: unexpected input {info}")
    return path


def main():
    paths = [
        check_segment("seg01", 141),
        check_segment("seg02", 141),
        check_segment("seg03", 141),
        check_segment("seg04", 124),
    ]
    # seg01 contributes all 141 frames. seg02/seg03 each start on a duplicate
    # AddGuide frame and contribute 140. seg04 starts on its guide and contributes
    # 113 frames, completing the source master's 534 frames (22.25 s at 24 fps).
    fg = [
        "-filter_complex",
        (
            "[0:v]trim=start_frame=0:end_frame=141,setpts=PTS-STARTPTS[v0];"
            "[1:v]trim=start_frame=1:end_frame=141,setpts=PTS-STARTPTS[v1];"
            "[2:v]trim=start_frame=1:end_frame=141,setpts=PTS-STARTPTS[v2];"
            "[3:v]trim=start_frame=1:end_frame=114,setpts=PTS-STARTPTS[v3];"
            "[v0][v1][v2][v3]concat=n=4:v=1:a=0,fps=24[v]"
        ),
        "-map", "[v]", "-frames:v", "534", "-r", "24",
        "-c:v", "libx264", "-preset", "slow", "-crf", "15",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-an",
    ]
    cmd = [str(FFMPEG), "-y", "-loglevel", "error"]
    for p in paths:
        cmd += ["-i", str(p)]
    cmd += fg + [str(FINAL)]
    run_cmd(cmd)
    info = ffprobe_video(FINAL)
    if (info["width"], info["height"], info["frames"], round(info["fps"], 3)) != (736, 1312, 534, 24.0):
        raise RuntimeError(f"final output mismatch: {info}")

    # Full-length side-by-side comparison, each panel at half size.
    (PROJECT / "analysis").mkdir(exist_ok=True)
    cmd = [
        str(FFMPEG), "-y", "-loglevel", "error", "-i", str(SOURCE_MASTER),
        "-i", str(FINAL), "-filter_complex",
        (
            "[0:v]scale=368:656,drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':"
            "text='REFERENCE':x=10:y=10:fontsize=24:fontcolor=white:borderw=4:"
            "bordercolor=black[r];"
            "[1:v]scale=368:656,drawtext=fontfile='C\\:/Windows/Fonts/arial.ttf':"
            "text='H3 N6':x=10:y=10:fontsize=24:fontcolor=white:borderw=4:"
            "bordercolor=black[o];[r][o]hstack=inputs=2[v]"
        ),
        "-map", "[v]", "-frames:v", "534", "-r", "24",
        "-c:v", "libx264", "-preset", "medium", "-crf", "18",
        "-pix_fmt", "yuv420p", "-an", str(COMPARE),
    ]
    run_cmd(cmd)
    compare_info = ffprobe_video(COMPARE)
    result = {"final": str(FINAL), "final_info": info, "compare": str(COMPARE),
              "compare_info": compare_info, "contributions": [141, 140, 140, 113],
              "guide_frames_dropped": [0, 1, 1, 1]}
    (RUN_ROOT / "full_result.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

