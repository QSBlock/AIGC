# -*- coding: utf-8 -*-
"""VoiceStudio CLI wrapper and per-segment voice timeline helpers."""
from __future__ import annotations

import json
import os
import subprocess
import tempfile
import time
from pathlib import Path

from .common import FFMPEG, VOICE_CLI, duration_seconds, ensure_dir, run_cmd

OFFLINE_ENV = {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}


def _voice_env() -> dict:
    env = os.environ.copy()
    env.update(OFFLINE_ENV)
    return env


def _parse_json(text: str):
    text = (text or "").strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        # CLI may print progress lines before the JSON payload
        start = text.find("{")
        end = text.rfind("}")
        if start >= 0 and end > start:
            return json.loads(text[start:end + 1])
        return {"raw": text}


def run_cli(args: list[str], timeout: int = 600, retry_offline: bool = True) -> dict:
    """Invoke voicestudio with offline HF env. Retry once after resetting backend if it tried network."""
    cmd = [str(VOICE_CLI), "--json", "--timeout", str(timeout)] + [str(a) for a in args]
    proc = subprocess.run(
        cmd, capture_output=True, timeout=timeout + 30,
        encoding="utf-8", errors="replace", env=_voice_env(),
    )
    payload_text = proc.stdout or ""
    err_text = proc.stderr or ""
    data = _parse_json(payload_text)
    if proc.returncode == 0:
        return data
    joined = (payload_text + "\n" + err_text).lower()
    if retry_offline and ("http 500" in joined or "connecttimeout" in joined or "backend_error" in joined):
        stop_voice()
        time.sleep(1.0)
        proc = subprocess.run(
            cmd, capture_output=True, timeout=timeout + 30,
            encoding="utf-8", errors="replace", env=_voice_env(),
        )
        data = _parse_json(proc.stdout or "")
        if proc.returncode == 0:
            return data
        err_text = proc.stderr or proc.stdout or ""
    raise RuntimeError(f"VoiceStudio CLI failed ({proc.returncode}): {(data or err_text)[:2000]}")


def stop_voice() -> None:
    if VOICE_CLI.exists():
        subprocess.run(
            [str(VOICE_CLI), "stop"], capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=60, env=_voice_env(),
        )


def voice_status() -> dict:
    return run_cli(["status"], timeout=60)


def list_voices() -> list[dict]:
    data = run_cli(["voices", "list"], timeout=120)
    return data if isinstance(data, list) else data.get("voices", data)


def clone_voice(name: str, audio: str, *, language: str = "zh", engine: str = "omnivoice",
                ref_text: str = "", timeout: int = 600) -> dict:
    if not Path(audio).exists():
        raise FileNotFoundError(audio)
    args = ["voices", "clone", "--name", name, "--audio", str(audio),
            "--language", language, "--engine", engine]
    if ref_text:
        args += ["--ref-text", ref_text]
    return run_cli(args, timeout=timeout)


def speak(text: str, voice: str, out_path: str, *, language: str = "zh",
          engine: str = "omnivoice", speed: float = 1.0, timeout: int = 600) -> dict:
    out_path = Path(out_path).resolve()
    ensure_dir(out_path.parent)
    if out_path.exists():
        out_path.unlink()
    # Use a UTF-8 text file so long Chinese text and quoting never depend on the shell.
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as fh:
        fh.write(text)
        text_file = fh.name
    try:
        args = [
            "speak", "--voice", voice, "--language", language,
            "--engine", engine, "--speed", str(speed),
            "--text-file", text_file, "-o", str(out_path), "--overwrite",
        ]
        data = run_cli(args, timeout=timeout)
        if not out_path.exists():
            raise RuntimeError(f"VoiceStudio returned without output file: {data}")
        return data
    finally:
        try:
            Path(text_file).unlink()
        except OSError:
            pass


def fit_audio(raw: str, out_path: str, duration: float) -> dict:
    """Pad/trim a voice clip to the exact segment duration, 48 kHz stereo PCM."""
    ensure_dir(Path(out_path).parent)
    duration = max(0.01, float(duration))
    fade = min(0.02, duration / 4.0)
    af = f"apad,atrim=0:{duration:.6f},afade=t=out:st={max(0.0, duration - fade):.6f}:d={fade:.6f}"
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-i", str(raw), "-af", af,
           "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(out_path)]
    run_cmd(cmd)
    return {"file": str(out_path), "duration": duration}


def make_silence(out_path: str, duration: float) -> dict:
    ensure_dir(Path(out_path).parent)
    duration = max(0.01, float(duration))
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "lavfi",
           "-i", "anullsrc=r=48000:cl=stereo", "-t", f"{duration:.6f}",
           "-c:a", "pcm_s16le", str(out_path)]
    run_cmd(cmd)
    return {"file": str(out_path), "duration": duration}


def concat_audio(parts: list[str], out_path: str) -> dict:
    ensure_dir(Path(out_path).parent)
    list_path = Path(out_path).with_suffix(".list.txt")
    with open(list_path, "w", encoding="utf-8") as fh:
        for p in parts:
            pp = str(Path(p).resolve()).replace("'", "'\\''")
            fh.write(f"file '{pp}'\n")
    cmd = [FFMPEG, "-y", "-loglevel", "error", "-f", "concat", "-safe", "0",
           "-i", str(list_path), "-c:a", "pcm_s16le", str(out_path)]
    run_cmd(cmd)
    try:
        list_path.unlink()
    except OSError:
        pass
    return {"file": str(out_path)}


def build_project_audio(project: dict, parts: dict, out_path: str) -> dict:
    """parts: segment id -> voice raw wav (or empty for silence)."""
    timeline = []
    fps = float(project["fps"])
    for seg in project["segments"]:
        dur = duration_seconds(seg["frames"], fps)
        fit_path = parts[seg["id"]]["voice_fit"]
        raw = parts[seg["id"]].get("voice_raw") or ""
        if raw and Path(raw).exists() and Path(raw).stat().st_size > 0:
            fit_audio(raw, fit_path, dur)
        else:
            make_silence(fit_path, dur)
        timeline.append(fit_path)
    return concat_audio(timeline, out_path)
