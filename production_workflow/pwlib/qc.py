# -*- coding: utf-8 -*-
"""Simple temporal QC for generated segments (black frames, luma extremes)."""
from __future__ import annotations

import json
from pathlib import Path

import av
import numpy as np


def analyze_video(path: str, *, dark_threshold: float = 0.06, bright_threshold: float = 0.985,
                  jump_threshold: float = 0.28, dark_pixel_threshold: float = 0.03,
                  dark_pixel_fraction_threshold: float = 0.25,
                  gray_chroma_threshold: float = 0.03) -> dict:
    """Return per-frame luma/chroma flags. Thresholds are on a 0..1 scale."""
    container = av.open(str(path))
    stream = container.streams.video[0]
    luma = []
    dark_pixel_fractions = []
    chroma = []
    for frame in container.decode(stream):
        rgb = frame.to_ndarray(format="rgb24").astype(np.float32) / 255.0
        lum = 0.2126 * rgb[..., 0] + 0.7152 * rgb[..., 1] + 0.0722 * rgb[..., 2]
        luma.append(float(lum.mean()))
        dark_pixel_fractions.append(float((lum < dark_pixel_threshold).mean()))
        chroma.append(float((rgb.max(axis=-1) - rgb.min(axis=-1)).mean()))
    arr = np.asarray(luma, dtype=np.float32)
    dark = [i for i, v in enumerate(luma) if v < dark_threshold]
    bright = [i for i, v in enumerate(luma) if v > bright_threshold]
    dark_bg = [i for i, v in enumerate(dark_pixel_fractions) if v > dark_pixel_fraction_threshold]
    gray = [i for i, v in enumerate(chroma) if v < gray_chroma_threshold]
    jumps = []
    for i in range(1, len(luma)):
        if abs(luma[i] - luma[i - 1]) > jump_threshold:
            jumps.append({"frame": i, "from": round(luma[i - 1], 4), "to": round(luma[i], 4)})
    report = {
        "file": str(Path(path)),
        "frames": len(luma),
        "luma_mean": round(float(arr.mean()), 4) if len(arr) else 0.0,
        "luma_min": round(float(arr.min()), 4) if len(arr) else 0.0,
        "luma_max": round(float(arr.max()), 4) if len(arr) else 0.0,
        "dark_threshold": dark_threshold,
        "dark_frames": dark,
        "bright_threshold": bright_threshold,
        "bright_frames": bright,
        "jump_threshold": jump_threshold,
        "luma_jumps": jumps,
        "dark_pixel_threshold": dark_pixel_threshold,
        "dark_pixel_fraction_threshold": dark_pixel_fraction_threshold,
        "dark_background_frames": dark_bg,
        "gray_chroma_threshold": gray_chroma_threshold,
        "gray_chroma_min": round(float(min(chroma)), 4) if chroma else 0.0,
        "gray_frames": gray,
        "passed": not (dark or bright or jumps or dark_bg or gray),
    }
    return report


def save_report(report: dict, path: str) -> None:
    Path(path).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
