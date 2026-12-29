# -*- coding: utf-8 -*-
"""Concatenate segment videos and mux the voice timeline."""
from __future__ import annotations

from pathlib import Path

from .common import FFMPEG, ensure_dir, ffprobe_audio, ffprobe_video, run_cmd


def concat_videos_with_audio(
    videos: list[str],
    out_path: str,
    *,
    audio: str | None = None,
    bgm: str | None = None,
    bgm_volume: float = 0.2,
    voice_volume: float = 1.0,
    duration: float | None = None,
    width: int = 480,
    height: int = 832,
    fps: float = 24.0,
    crf: int = 15,
) -> dict:
    if not videos:
        raise ValueError("no videos to concat")
    for v in videos:
        if not Path(v).exists():
            raise FileNotFoundError(v)
    out = Path(out_path)
    ensure_dir(out.parent)
    list_path = out.with_suffix(".videos.txt")
    with open(list_path, "w", encoding="utf-8") as fh:
        for v in videos:
            vp = str(Path(v).resolve()).replace("'", "'\\''")
            fh.write(f"file '{vp}'\n")

    if bgm and not Path(bgm).exists():
        raise FileNotFoundError(bgm)
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(list_path)]
    if audio:
        if not Path(audio).exists():
            raise FileNotFoundError(audio)
        cmd += ["-i", str(audio)]
    if bgm:
        cmd += ["-stream_loop", "-1", "-i", str(bgm)]

    filter_parts = []
    vf = (
        f"scale={int(width)}:{int(height)}:force_original_aspect_ratio=decrease,"
        f"pad={int(width)}:{int(height)}:(ow-iw)/2:(oh-ih)/2,setsar=1"
    )
    audio_label = None
    if audio and bgm:
        total = float(duration or 0.0)
        vchain = f"[1:a]volume={float(voice_volume):.3f}[v]"
        bchain = f"[2:a]volume={float(bgm_volume):.3f}"
        if total > 0:
            bchain += f",atrim=0:{total:.6f},asetpts=PTS-STARTPTS,afade=t=out:st={max(0.0, total - 1.0):.6f}:d=1.000"
        bchain += "[b]"
        filter_parts += [vchain, bchain, "[v][b]amix=inputs=2:duration=first:dropout_transition=0[aout]"]
        audio_label = "[aout]"
    elif audio:
        if abs(float(voice_volume) - 1.0) > 1e-6:
            filter_parts.append(f"[1:a]volume={float(voice_volume):.3f}[aout]")
            audio_label = "[aout]"
    if filter_parts:
        cmd += ["-filter_complex", ";".join(filter_parts)]

    cmd += [
        "-map", "0:v:0",
        "-vf", vf,
        "-c:v", "libx264", "-preset", "medium", "-crf", str(int(crf)),
        "-pix_fmt", "yuv420p", "-r", str(fps),
    ]
    if audio:
        cmd += ["-map", audio_label or "1:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2"]
    else:
        cmd += ["-an"]
    cmd += ["-shortest", "-movflags", "+faststart", str(out)]
    run_cmd(cmd, timeout=3600)
    try:
        list_path.unlink()
    except OSError:
        pass
    info = ffprobe_video(out)
    result = {"file": str(out), "video": info}
    try:
        result["audio"] = ffprobe_audio(out)
    except RuntimeError:
        result["audio"] = None
    return result
