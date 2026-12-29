#!/usr/bin/env python
"""Video -> 3D human motion BVH, using the local ComfyUI SAM3D Body pipeline.

Usage:
    python production_workflow/previz/extract_motion_sam3d.py \
        --video INPUT.mp4 --out projects/<slug>/motion.bvh [--duration 0] \
        [--fps 30] [--width 540] [--smooth-window 7] \
        [--camera-translation centered] [--tag myclip] [--timeout 1800]

Requires ComfyUI (127.0.0.1:8188) with the SAM3D Body nodes and the
`sam_3d_body_dinov3_int8_convrot.safetensors` model in models/detection.

The clip must show one clearly visible person; SAM3D uses its full-frame
single-person fallback (no detector). Output is a BVH on the MHR rib (126
bones, generic joint_### names) which previz_render.py can drive directly.
"""
from __future__ import annotations

from pathlib import Path as _HomePath
import argparse
import json
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

COMFY_BASE = "http://127.0.0.1:8188"
SHARED_DIR = Path(str(_HomePath.home() / r"AppData\Local\Comfy-Desktop\ComfyUI-Shared"))
MODEL_FILE = "sam_3d_body_dinov3_int8_convrot.safetensors"
OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def log(*args):
    print("[mocap]", *args, flush=True)


def http_json(method, path, data=None, timeout=60):
    body = None if data is None else json.dumps(data).encode("utf-8")
    req = urllib.request.Request(
        COMFY_BASE + path, data=body, method=method,
        headers={"Content-Type": "application/json"} if body is not None else {},
    )
    try:
        with OPENER.open(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "replace")[:3000]
        raise RuntimeError(f"ComfyUI HTTP {exc.code} on {path}: {detail}") from exc


def run(cmd):
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(map(str, cmd))}\n{proc.stderr[-3000:]}")
    return proc.stdout


def probe_video(path):
    out = run([
        "ffprobe", "-v", "error", "-count_frames",
        "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,nb_read_frames:format=duration",
        "-of", "json", str(path),
    ])
    data = json.loads(out)
    stream = (data.get("streams") or [{}])[0]
    return {
        "width": int(stream.get("width") or 0),
        "height": int(stream.get("height") or 0),
        "fps": stream.get("r_frame_rate"),
        "frames": int(stream.get("nb_read_frames") or 0),
        "duration_s": float((data.get("format") or {}).get("duration") or 0.0),
    }


def bvh_frame_count(path):
    for line in Path(path).read_text(encoding="utf-8", errors="ignore").splitlines():
        m = re.match(r"Frames:\s*(\d+)", line)
        if m:
            return int(m.group(1))
    return 0


def build_workflow(video_name, duration_s, fps, smooth_window, camera_translation, tag):
    return {
        "1": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "2": {"class_type": "Video Slice", "inputs": {
            "video": ["1", 0], "start_time": 0.0, "duration": float(duration_s), "strict_duration": False}},
        "3": {"class_type": "GetVideoComponents", "inputs": {"video": ["2", 0]}},
        "4": {"class_type": "SAM3DBody_Loader", "inputs": {"model_file": MODEL_FILE}},
        "5": {"class_type": "SAM3DBody_Predict", "inputs": {
            "sam3d_body_model": ["4", 0], "image": ["3", 0],
            "run_hand_refinement": True, "fov": 0.0, "batch_size": 32}},
        "6": {"class_type": "SAM3DBody_Smooth", "inputs": {
            "mhr_pose_data": ["5", 0], "strength": 1.0, "method": "gaussian",
            "window": int(smooth_window), "rotation_threshold_degrees": 30.0}},
        "7": {"class_type": "BuildPoseFile", "inputs": {
            "pose_data": ["6", 0], "sam3d_body_model": ["4", 0],
            "format": "bvh", "format.units": "m", "fps": float(fps),
            "camera_translation": camera_translation, "track_index": 0}},
        "8": {"class_type": "Save3DAdvanced", "inputs": {
            "model_3d": ["7", 0], "filename_prefix": f"previz_mocap/cli_{tag}",
            "viewport_state": "", "width": 1024, "height": 1024}},
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--duration", type=float, default=0.0, help="seconds; 0 = whole clip")
    ap.add_argument("--fps", type=float, default=30.0)
    ap.add_argument("--width", type=int, default=540)
    ap.add_argument("--smooth-window", type=int, default=7)
    ap.add_argument("--camera-translation", default="centered", choices=["off", "centered", "absolute"])
    ap.add_argument("--tag", default=None)
    ap.add_argument("--timeout", type=float, default=1800.0)
    args = ap.parse_args()

    src = Path(args.video).resolve()
    out = Path(args.out).resolve()
    if not src.is_file():
        raise SystemExit(f"missing video: {src}")
    out.parent.mkdir(parents=True, exist_ok=True)
    tag = re.sub(r"[^A-Za-z0-9_]+", "_", args.tag or out.stem)[:40] or "clip"

    probe = probe_video(src)
    if not probe["width"] or not probe["height"]:
        raise SystemExit(f"no video stream in {src}")
    w = int(args.width)
    h = int(round(w * probe["height"] / probe["width"] / 2.0) * 2)
    in_dir = SHARED_DIR / "input"
    in_dir.mkdir(parents=True, exist_ok=True)
    in_name = f"previz_mocap_cli_{tag}_{uuid.uuid4().hex[:6]}.mp4"
    in_path = in_dir / in_name
    log(f"transcode {probe['width']}x{probe['height']} -> {w}x{h} @ {args.fps:g}fps")
    run([
        "ffmpeg", "-y", "-v", "error", "-i", str(src),
        "-vf", f"fps={args.fps:g},scale={w}:{h}:flags=lanczos",
        "-c:v", "libx264", "-preset", "fast", "-crf", "16",
        "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(in_path),
    ])
    norm = probe_video(in_path)
    duration = args.duration if args.duration > 0 else norm["duration_s"] + 0.05
    log(f"input frames={norm['frames']} duration={norm['duration_s']:.3f}s, slice={min(duration, norm['duration_s']):.3f}s")

    try:
        workflow = build_workflow(in_name, duration, args.fps, args.smooth_window, args.camera_translation, tag)
        res = http_json("POST", "/prompt", {"prompt": workflow, "client_id": f"previz-mocap-{tag}"})
        if res.get("node_errors"):
            raise RuntimeError(f"node errors: {json.dumps(res['node_errors'])[:2000]}")
        pid = res["prompt_id"]
        log("submitted", pid)
        t0 = time.time()
        while True:
            hist = http_json("GET", f"/history/{pid}")
            if pid in hist:
                status = hist[pid].get("status", {})
                state = status.get("status_str", "")
                if state == "success":
                    outputs = hist[pid].get("outputs", {})
                    files = []
                    for node_out in outputs.values():
                        files.extend(node_out.get("3d", []))
                    if not files:
                        raise RuntimeError("finished without a 3D output file")
                    f = files[0]
                    saved = SHARED_DIR / "output" / f.get("subfolder", "") / f["filename"]
                    out.write_bytes(saved.read_bytes())
                    frames = bvh_frame_count(out)
                    log(f"success in {time.time() - t0:.1f}s -> {out} ({out.stat().st_size} bytes, {frames} frames)")
                    print(json.dumps({"bvh": str(out), "frames": frames, "fps": args.fps,
                                      "task_id": pid, "elapsed_s": round(time.time() - t0, 1)}, ensure_ascii=False))
                    return 0
                if state == "error":
                    msgs = status.get("messages", [])
                    raise RuntimeError(f"comfy error: {json.dumps(msgs[-2:])[:2500]}")
            if time.time() - t0 > args.timeout:
                log("timeout; keep ComfyUI prompt id for manual inspection:", pid)
                return 3
            time.sleep(3.0)
    finally:
        try:
            in_path.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    raise SystemExit(main())
