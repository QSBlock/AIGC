# -*- coding: utf-8 -*-
"""Local 2.5D orbit previs: 360 panorama background + flat ground plane + view-dependent character billboard.

No cloud video model. The character is a camera-facing sprite whose view
(front/right/back/left) is crossfaded by camera azimuth. Both character and
ground stay at fixed world coordinates; only the camera moves.
"""
from __future__ import annotations

from pathlib import Path as _HomePath
import argparse
import math
from pathlib import Path

import cv2
import numpy as np

HERE = Path(__file__).resolve().parent
PANO_DEFAULT = Path(str(_HomePath.home() / r"AppData\Local\Comfy-Desktop\ComfyUI-Shared\output\krea2-5lora_00022_.png"))


def smoothstep(x: np.ndarray) -> np.ndarray:
    x = np.clip(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def load_sprite(name: str) -> np.ndarray:
    path = HERE / f"sprite_{name}.png"
    im = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_UNCHANGED)
    if im is None or im.shape[2] != 4:
        raise RuntimeError(f"bad sprite: {path}")
    return im


def composite_rgba(frame_bgr: np.ndarray, sprite_bgra: np.ndarray, x: int, y: int, w: int, h: int) -> None:
    """Alpha-composite a resized BGRA sprite onto a BGR frame, clipped."""
    if w <= 0 or h <= 0:
        return
    sp = cv2.resize(sprite_bgra, (w, h), interpolation=cv2.INTER_AREA if w < sprite_bgra.shape[1] else cv2.INTER_LANCZOS4)
    H, W = frame_bgr.shape[:2]
    x0, y0 = x, y
    x1, y1 = x0 + w, y0 + h
    sx0, sy0 = max(0, -x0), max(0, -y0)
    sx1, sy1 = w - max(0, x1 - W), h - max(0, y1 - H)
    if sx1 <= sx0 or sy1 <= sy0:
        return
    dx0, dy0 = max(0, x0), max(0, y0)
    dx1, dy1 = min(W, x1), min(H, y1)
    part = sp[sy0:sy1, sx0:sx1]
    alpha = part[:, :, 3:4].astype(np.float32) / 255.0
    dst = frame_bgr[dy0:dy1, dx0:dx1].astype(np.float32)
    frame_bgr[dy0:dy1, dx0:dx1] = (part[:, :, :3].astype(np.float32) * alpha + dst * (1.0 - alpha)).astype(np.uint8)


def render_frame(
    *,
    theta_deg: float,
    pano: np.ndarray,
    sprites: list[np.ndarray],
    W: int,
    H: int,
    focal: float,
    cam_dist: float,
    cam_height: float,
    target_height: float,
    char_height: float,
    pano_horizon: float,
) -> np.ndarray:
    theta = math.radians(theta_deg)
    cam = np.array([cam_dist * math.sin(theta), cam_height, cam_dist * math.cos(theta)], dtype=np.float32)
    target = np.array([0.0, target_height, 0.0], dtype=np.float32)
    world_up = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    forward = target - cam
    forward /= np.linalg.norm(forward)
    right = np.cross(forward, world_up)
    right /= np.linalg.norm(right)
    up = np.cross(right, forward)

    xs = (np.arange(W, dtype=np.float32) + 0.5 - W / 2.0) / focal
    ys = -(np.arange(H, dtype=np.float32) + 0.5 - H / 2.0) / focal
    xx, yy = np.meshgrid(xs, ys)
    dirs = forward[None, None, :] + xx[..., None] * right[None, None, :] + yy[..., None] * up[None, None, :]
    dirs /= np.linalg.norm(dirs, axis=2, keepdims=True)

    # Background: equirectangular panorama, with the panorama horizon aligned
    # to camera latitude 0.
    lon = np.arctan2(dirs[..., 0], -dirs[..., 2])
    lat = np.arcsin(np.clip(dirs[..., 1], -0.999999, 0.999999))
    ph, pw = pano.shape[:2]
    map_x = (lon / (2.0 * math.pi) + 0.5) * pw - 0.5
    map_x = np.mod(map_x, pw).astype(np.float32)
    map_y = ((0.5 - lat / math.pi) * ph + (pano_horizon - 0.5) * ph).astype(np.float32)
    map_y = np.clip(map_y, 0, ph - 1)
    frame = cv2.remap(pano, map_x, map_y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_WRAP)

    # Flat ground plane y=0, only for rays that point below the horizon.
    down = dirs[..., 1] < -1e-4
    if np.any(down):
        t = np.zeros((H, W), dtype=np.float32)
        t[down] = -cam_height / dirs[..., 1][down]
        gx = cam[0] + t * dirs[..., 0]
        gz = cam[2] + t * dirs[..., 2]
        # procedural grass with subtle patches
        n = (
            np.sin(gx * 0.35 + 1.3) * 0.5
            + np.sin(gz * 0.47 - 0.7) * 0.35
            + np.sin((gx + gz) * 0.19) * 0.25
        )
        grass = np.empty((H, W, 3), dtype=np.float32)
        grass[..., 0] = 70 + n * 15          # B
        grass[..., 1] = 146 + n * 22         # G
        grass[..., 2] = 82 + n * 10          # R
        # circular dirt path around the character (world-fixed)
        rad = np.sqrt(gx * gx + gz * gz)
        ring = np.exp(-((rad - 2.6) / 0.32) ** 4)
        dirt = np.stack([np.full_like(rad, 170), np.full_like(rad, 196), np.full_like(rad, 214)], axis=2)
        grass = grass * (1.0 - ring[..., None] * 0.85) + dirt * (ring[..., None] * 0.85)
        # soft contact shadow near the feet, biased to the right/rear of the light
        sh = np.exp(-(((gx - 0.18) / 0.38) ** 2 + ((gz - 0.10) / 0.30) ** 2))
        sh = np.clip(sh * 1.2, 0, 1)
        grass *= (1.0 - 0.50 * sh[..., None])
        # distance haze / horizon blend
        fog = np.exp(-t / 55.0)
        far = np.array([110, 180, 160], dtype=np.float32)
        grass = grass * fog[..., None] + far[None, None, :] * (1.0 - fog[..., None])
        # blend the generated ground into the panorama just below the horizon
        w = smoothstep((-dirs[..., 1]) / 0.16)
        blended = frame.astype(np.float32) * (1.0 - w[..., None]) + grass * w[..., None]
        frame = np.where(down[..., None], blended, frame)
        frame = np.clip(frame, 0, 255).astype(np.uint8)
    else:
        frame = np.clip(frame, 0, 255).astype(np.uint8)

    # Character billboard, camera-facing, view selected by camera azimuth.
    # 0=front, 90=right side, 180=back, 270=left side.
    path = np.array([0.0, 90.0, 180.0, 270.0, 360.0])
    theta_mod = theta_deg % 360.0
    idx = int(np.searchsorted(path, theta_mod, side="right") - 1)
    idx = min(max(idx, 0), 3)
    frac = (theta_mod - path[idx]) / 90.0
    # Hold the view, then crossfade over the middle 45 degrees.
    blend = float(smoothstep(np.array((frac - 0.25) / 0.50)))
    v0 = sprites[idx]
    v1 = sprites[(idx + 1) % 4]

    feet = np.array([0.0, 0.0, 0.0], dtype=np.float32)
    head = np.array([0.0, char_height, 0.0], dtype=np.float32)

    def project(p):
        v = p - cam
        z = float(np.dot(v, forward))
        if z <= 1e-5:
            return None
        x = W / 2.0 + focal * float(np.dot(v, right)) / z
        y = H / 2.0 - focal * float(np.dot(v, up)) / z
        return np.array([x, y], dtype=np.float32)

    pf = project(feet)
    phd = project(head)
    if pf is not None and phd is not None:
        px_h = max(1, int(round(pf[1] - phd[1])))
        # Use the longer sprite height; align bottom to feet.
        for sprite, a in ((v0, 1.0 - blend), (v1, blend)):
            if a <= 1e-4:
                continue
            sp = sprite
            aspect = sp.shape[1] / sp.shape[0]
            px_w = max(1, int(round(px_h * aspect)))
            x = int(round(W / 2.0 - px_w / 2.0))
            y = int(round(pf[1] - px_h))
            if a >= 0.999:
                composite_rgba(frame, sp, x, y, px_w, px_h)
            else:
                # per-sprite alpha scaling for a crossfade
                sp2 = sp.copy()
                sp2[:, :, 3] = (sp2[:, :, 3].astype(np.float32) * a).astype(np.uint8)
                composite_rgba(frame, sp2, x, y, px_w, px_h)

    return frame


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pano", default=str(PANO_DEFAULT))
    ap.add_argument("--out", default=str(HERE / "local_25d_orbit.mp4"))
    ap.add_argument("--frames-dir", default=str(HERE / "local_25d_frames"))
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=720)
    ap.add_argument("--fps", type=int, default=24)
    ap.add_argument("--seconds", type=float, default=10.0)
    ap.add_argument("--hfov", type=float, default=55.0)
    ap.add_argument("--cam-dist", type=float, default=4.5)
    ap.add_argument("--cam-height", type=float, default=1.15)
    ap.add_argument("--target-height", type=float, default=0.95)
    ap.add_argument("--char-height", type=float, default=1.65)
    ap.add_argument("--pano-horizon", type=float, default=0.25)
    args = ap.parse_args()

    W, H = args.width, args.height
    focal = (W / 2.0) / math.tan(math.radians(args.hfov) / 2.0)
    pano = cv2.imdecode(np.fromfile(args.pano, dtype=np.uint8), cv2.IMREAD_COLOR)
    if pano is None:
        raise RuntimeError(f"cannot read pano: {args.pano}")
    sprites = [load_sprite(n) for n in ("front", "side", "back", "left")]

    frames_dir = Path(args.frames_dir)
    frames_dir.mkdir(parents=True, exist_ok=True)
    total = int(round(args.seconds * args.fps))
    for i in range(total):
        theta = 360.0 * i / total
        frame = render_frame(
            theta_deg=theta, pano=pano, sprites=sprites, W=W, H=H, focal=focal,
            cam_dist=args.cam_dist, cam_height=args.cam_height,
            target_height=args.target_height, char_height=args.char_height,
            pano_horizon=args.pano_horizon,
        )
        cv2.imencode(".png", frame)[1].tofile(str(frames_dir / f"frame_{i:04d}.png"))
        if i % 24 == 0:
            print(f"{i}/{total} theta={theta:.1f}", flush=True)
    print(f"frames: {total} -> {frames_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
