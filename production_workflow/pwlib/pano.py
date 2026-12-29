# -*- coding: utf-8 -*-
"""Equirectangular 360 panorama -> fixed-position perspective reference views."""
from __future__ import annotations

import json
import math
from pathlib import Path

import cv2
import numpy as np

from .common import ensure_dir


def equirect_to_perspective(
    pano_bgr: np.ndarray,
    *,
    yaw_deg: float = 0.0,
    pitch_deg: float = 0.0,
    hfov_deg: float = 90.0,
    width: int = 1024,
    height: int = 1024,
) -> np.ndarray:
    h, w = pano_bgr.shape[:2]
    focal = (width / 2.0) / math.tan(math.radians(hfov_deg) / 2.0)
    xs = (np.arange(width, dtype=np.float32) + 0.5) - width / 2.0
    ys = (np.arange(height, dtype=np.float32) + 0.5) - height / 2.0
    xx, yy = np.meshgrid(xs, ys)

    dx = xx / focal
    dy = -yy / focal
    dz = np.ones_like(dx)
    norm = np.sqrt(dx * dx + dy * dy + dz * dz)
    dx, dy, dz = dx / norm, dy / norm, dz / norm

    yaw = math.radians(yaw_deg)
    pitch = math.radians(pitch_deg)
    # yaw around +Y (positive turns camera to the right), then pitch around +X.
    x1 = dx * math.cos(yaw) + dz * math.sin(yaw)
    z1 = -dx * math.sin(yaw) + dz * math.cos(yaw)
    y2 = dy * math.cos(pitch) + z1 * math.sin(pitch)
    z2 = -dy * math.sin(pitch) + z1 * math.cos(pitch)
    x2 = x1

    lon = np.arctan2(x2, z2)
    lat = np.arcsin(np.clip(y2, -0.999999, 0.999999))
    map_x = (lon / (2.0 * math.pi) + 0.5) * w - 0.5
    map_y = (0.5 - lat / math.pi) * h - 0.5
    map_x = np.mod(map_x.astype(np.float32), w).astype(np.float32)
    map_y = np.clip(map_y.astype(np.float32), 0.0, h - 1.0)
    return cv2.remap(pano_bgr, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)


def make_pano_views(
    pano_path: str,
    out_dir: str,
    *,
    yaws: list[float] | None = None,
    pitches: list[float] | None = None,
    hfov: float = 90.0,
    width: int = 1024,
    height: int = 1024,
) -> dict:
    pano_path = str(Path(pano_path).resolve())
    pano = cv2.imdecode(np.fromfile(pano_path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if pano is None:
        raise RuntimeError(f"cannot read panorama: {pano_path}")
    yaws = yaws or [0, 45, 90, 135, 180, 225, 270, 315]
    pitches = pitches or [0]
    out = ensure_dir(out_dir)
    views = []
    for pitch in pitches:
        for yaw in yaws:
            img = equirect_to_perspective(
                pano, yaw_deg=float(yaw), pitch_deg=float(pitch),
                hfov_deg=float(hfov), width=int(width), height=int(height),
            )
            name = f"view_yaw{float(yaw):+04.0f}_pitch{float(pitch):+03.0f}.png"
            dest = out / name
            cv2.imencode(".png", img)[1].tofile(str(dest))
            views.append({
                "file": str(dest),
                "yaw": float(yaw), "pitch": float(pitch),
                "hfov": float(hfov), "width": int(width), "height": int(height),
            })
    manifest = {
        "pano": pano_path,
        "source_size": [int(pano.shape[1]), int(pano.shape[0])],
        "coordinate_system": "equirectangular; yaw 0 at image center, positive right; pitch positive up",
        "views": views,
    }
    (out / "pano_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    return manifest
