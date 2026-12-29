# -*- coding: utf-8 -*-
"""Shared paths, subprocess and media helpers for the production workflow."""
from __future__ import annotations

from pathlib import Path as _HomePath
import json
import os
import re
import shutil
import subprocess
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AIGC_ROOT = ROOT.parent
COMFY_URL = os.environ.get("PFW_COMFY_URL", "http://127.0.0.1:8188").rstrip("/")
COMFY_SHARED = Path(
    os.environ.get(
        "PFW_COMFY_SHARED",
        str(_HomePath.home() / r"AppData\Local\Comfy-Desktop\ComfyUI-Shared"),
    )
)
COMFY_INPUT = Path(os.environ.get("PFW_COMFY_INPUT", str(COMFY_SHARED / "input")))
COMFY_OUTPUT = Path(os.environ.get("PFW_COMFY_OUTPUT", str(COMFY_SHARED / "output")))
COMFY_PYTHON = Path(
    os.environ.get(
        "PFW_COMFY_PYTHON",
        str(_HomePath.home() / r"AppData\Local\Comfy-Desktop\ComfyUI-Installs\ComfyUI\ComfyUI\.venv\Scripts\python.exe"),
    )
)
VOICE_CLI = Path(
    os.environ.get("PFW_VOICE_CLI", r"C:\software\VoiceStudio\resources\cli\voicestudio.exe")
)
FACE_SCRIPT = Path(
    os.environ.get(
        "PFW_FACE_SCRIPT",
        str(_HomePath.home() / r"AIGC\_facefix\h3_faceswap_video.py"),
    )
)
FACE_PYTHON = Path(os.environ.get("PFW_FACE_PYTHON", str(COMFY_PYTHON)))


def _find_exe(name: str, env_name: str, candidates: list[str]) -> str:
    value = os.environ.get(env_name)
    if value and Path(value).exists():
        return value
    found = shutil.which(name)
    if found:
        return found
    for candidate in candidates:
        if Path(candidate).exists():
            return candidate
    return name


FFMPEG = _find_exe(
    "ffmpeg",
    "PFW_FFMPEG",
    [
        str(_HomePath.home() / r"AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin\ffmpeg.exe"),
        r"C:\ffmpeg\bin\ffmpeg.exe",
    ],
)
FFPROBE = _find_exe(
    "ffprobe",
    "PFW_FFPROBE",
    [
        str(Path(FFMPEG).with_name("ffprobe.exe")),
        str(_HomePath.home() / r"AppData\Local\Microsoft\WinGet\Packages\Gyan.FFmpeg_Microsoft.Winget.Source_8wekyb3d8bbwe\ffmpeg-9.0.2-full_build\bin\ffprobe.exe"),
    ],
)


def ensure_dir(path: str | Path) -> Path:
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    return p


def read_json(path: str | Path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def write_json(path: str | Path, data) -> Path:
    p = Path(path)
    ensure_dir(p.parent)
    with open(p, "w", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return p


def safe_id(text: str) -> str:
    text = re.sub(r"[^A-Za-z0-9_.-]+", "_", str(text)).strip("._")
    return text or "item"


def run_cmd(cmd, *, cwd=None, timeout=None, check=True, quiet=True):
    """Run a command list, decode output as UTF-8 with replacement."""
    cmd = [str(c) for c in cmd]
    if os.environ.get("PFW_VERBOSE"):
        print("[cmd]", " ".join(cmd))
    proc = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        capture_output=True,
        timeout=timeout,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        tail = (proc.stderr or proc.stdout or "")[-2500:]
        raise RuntimeError(f"command failed ({proc.returncode}): {' '.join(cmd)}\n{tail}")
    if not quiet and proc.stdout:
        print(proc.stdout.rstrip())
    return proc


def ffprobe_video(path: str | Path) -> dict:
    cmd = [
        FFPROBE,
        "-v", "error",
        "-select_streams", "v:0",
        "-count_frames",
        "-show_entries", "stream=width,height,r_frame_rate,avg_frame_rate,nb_read_frames,duration,codec_name,pix_fmt",
        "-of", "json",
        str(path),
    ]
    data = json.loads(run_cmd(cmd).stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError(f"no video stream: {path}")
    s = streams[0]
    num, den = (s.get("r_frame_rate") or "0/1").split("/")
    fps = float(num) / max(float(den), 1.0)
    frames = s.get("nb_read_frames")
    return {
        "width": int(s["width"]),
        "height": int(s["height"]),
        "fps": fps,
        "frames": int(frames) if frames and str(frames).isdigit() else None,
        "duration": float(s.get("duration") or 0.0),
        "codec": s.get("codec_name"),
        "pix_fmt": s.get("pix_fmt"),
    }


def ffprobe_audio(path: str | Path) -> dict:
    cmd = [
        FFPROBE,
        "-v", "error",
        "-select_streams", "a:0",
        "-show_entries", "stream=codec_name,sample_rate,channels,duration",
        "-of", "json",
        str(path),
    ]
    data = json.loads(run_cmd(cmd).stdout or "{}")
    streams = data.get("streams") or []
    if not streams:
        raise RuntimeError(f"no audio stream: {path}")
    s = streams[0]
    return {
        "codec": s.get("codec_name"),
        "sample_rate": int(s.get("sample_rate") or 0),
        "channels": int(s.get("channels") or 0),
        "duration": float(s.get("duration") or 0.0),
    }


def trim_video(
    src: str | Path,
    dst: str | Path,
    *,
    start_frame: int = 0,
    frames: int | None = None,
    fps: float = 24.0,
) -> dict:
    """Frame-accurate re-encode of a clip (24 fps by default), silent."""
    ensure_dir(Path(dst).parent)
    vf = f"fps={fps},trim=start_frame={int(start_frame)}"
    if frames is not None:
        vf += f":end_frame={int(start_frame) + int(frames)}"
    vf += ",setpts=PTS-STARTPTS"
    cmd = [
        FFMPEG, "-y", "-loglevel", "error", "-i", str(src),
        "-vf", vf, "-an",
        "-c:v", "libx264", "-preset", "medium", "-crf", "14",
        "-pix_fmt", "yuv420p", "-r", str(fps),
    ]
    if frames is not None:
        cmd += ["-frames:v", str(int(frames))]
    cmd.append(str(dst))
    run_cmd(cmd)
    info = ffprobe_video(dst)
    if frames is not None and info["frames"] != int(frames):
        raise RuntimeError(
            f"trim produced {info['frames']} frames, expected {frames}: {dst}"
        )
    return info


def extract_frame(video: str | Path, frame_index: int, dst: str | Path, fps: float = 24.0) -> Path:
    """Extract one frame with PyAV (supports negative index from end)."""
    import av
    from PIL import Image

    ensure_dir(Path(dst).parent)
    container = av.open(str(video))
    stream = container.streams.video[0]
    frames = []
    for frame in container.decode(stream):
        frames.append(frame.to_image())
    if not frames:
        raise RuntimeError(f"no frames: {video}")
    idx = frame_index if frame_index >= 0 else len(frames) + frame_index
    if idx < 0 or idx >= len(frames):
        raise RuntimeError(f"frame index {frame_index} out of range (0..{len(frames)-1})")
    frames[idx].save(dst)
    container.close()
    return Path(dst)


def copy_to_comfy_input(path: str | Path, tag: str = "in") -> str:
    """Copy a file into the ComfyUI input directory and return its filename."""
    ensure_dir(COMFY_INPUT)
    src = Path(path)
    if not src.exists():
        raise FileNotFoundError(src)
    stem = safe_id(src.stem)[:48]
    name = f"pfw_{tag}_{int(time.time())}_{uuid.uuid4().hex[:6]}_{stem}{src.suffix.lower()}"
    shutil.copy2(src, COMFY_INPUT / name)
    return name


def new_run_id(tag: str = "run") -> str:
    return f"{safe_id(tag)}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:5]}"


def duration_seconds(frames: int, fps: float = 24.0) -> float:
    return float(frames) / float(fps)
