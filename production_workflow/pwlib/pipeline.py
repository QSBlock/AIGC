# -*- coding: utf-8 -*-
"""Stage orchestration for the local production workflow."""
from __future__ import annotations

import shutil
import time
from pathlib import Path

from .assemble import concat_videos_with_audio
from .common import (
    FACE_PYTHON, FACE_SCRIPT, copy_to_comfy_input, duration_seconds, ensure_dir,
    extract_frame, ffprobe_audio, ffprobe_video, run_cmd, trim_video,
)
from .comfy import ComfyClient
from .h3 import submit_h3_segment
from .moge import submit_depth
from .project import build_paths, load_project, segment_ref_images
from .qc import analyze_video, save_report
from .voice import build_project_audio, concat_audio, fit_audio, list_voices, clone_voice, speak


def _free_comfy(client: ComfyClient) -> None:
    """Ask ComfyUI to release its models before a different GPU engine (inswapper / VoiceStudio) runs."""
    try:
        client._request("POST", "/free", {"unload_models": True, "free_memory": True}, timeout=60)
        print("[gpu] asked ComfyUI to unload models", flush=True)
    except Exception as exc:
        print(f"[gpu] ComfyUI free skipped: {exc}", flush=True)


def _check_frames(path: str, expected: int, label: str) -> dict:
    info = ffprobe_video(path)
    if info["frames"] != expected:
        raise RuntimeError(f"{label}: expected {expected} frames, got {info['frames']} ({path})")
    return info


def prepare_depth(client: ComfyClient, project: dict, segment: dict, paths: dict, *, force: bool = False) -> str | None:
    """Produce a depth video of exactly segment['frames'] frames. Returns path or None."""
    expected = int(segment["frames"])
    depth_out = paths["depth"]
    if Path(depth_out).exists() and not force:
        info = _check_frames(depth_out, expected, "existing depth")
        return depth_out

    if segment.get("depth_video"):
        trim_video(segment["depth_video"], depth_out, start_frame=0, frames=expected, fps=project["fps"])
        _check_frames(depth_out, expected, "provided depth")
        return depth_out

    if not segment.get("motion_video"):
        return None

    motion_out = paths["motion"]
    if force or not Path(motion_out).exists():
        trim_video(
            segment["motion_video"], motion_out,
            start_frame=int(segment.get("motion_start_frame", 0)),
            frames=expected, fps=project["fps"],
        )
    else:
        _check_frames(motion_out, expected, "existing motion clip")

    info = _check_frames(motion_out, expected, "motion clip")
    video_name = copy_to_comfy_input(motion_out, tag=f"motion_{segment['id']}")
    print(f"[{segment['id']}] MoGe depth ({info['frames']} frames)...", flush=True)
    res = submit_depth(
        client, video_name, video_path_hint=f"{segment['id']}.mp4",
        fps=project["fps"], dest=depth_out, timeout=1800,
    )
    _check_frames(depth_out, expected, "MoGe depth")
    print(f"[{segment['id']}] depth done: {depth_out} ({res['prompt_id']})", flush=True)
    return depth_out


def render_segment(client: ComfyClient, project: dict, segment: dict, paths: dict, *, force: bool = False) -> str:
    expected = int(segment["frames"])
    out = paths["h3"]
    if Path(out).exists() and not force:
        _check_frames(out, expected, "existing h3 segment")
        return out

    depth_path = prepare_depth(client, project, segment, paths, force=False)
    depth_name = copy_to_comfy_input(depth_path, tag=f"depth_{segment['id']}") if depth_path else None
    first_name = copy_to_comfy_input(segment["first_frame"], tag=f"first_{segment['id']}")
    last_name = copy_to_comfy_input(segment["last_frame"], tag=f"last_{segment['id']}") if segment.get("last_frame") else None
    ref_names = [copy_to_comfy_input(p, tag=f"ref_{segment['id']}") for p in segment_ref_images(project, segment)]
    prompt_len = len(str(segment.get("prompt", "")))
    min_prompt_chars = int(project["h3"].get("min_prompt_chars", 1800))
    if prompt_len < min_prompt_chars:
        print(
            f"[{segment['id']}] PROMPT WARN: H3 prompt is only {prompt_len} chars (< {min_prompt_chars}); "
            "short prompts with depth control can make H3 mimic the depth video (black background / "
            "grayscale costumes) for stretches. Use a detailed six-section prompt with explicit "
            "live-action/full-color wording and time-coded action.",
            flush=True,
        )
    print(
        f"[{segment['id']}] H3: {expected} frames, {len(ref_names)} refs, "
        f"depth={'yes' if depth_name else 'no'}, steps={project['h3']['steps']}",
        flush=True,
    )
    res = submit_h3_segment(
        client, project, segment, first_image=first_name, last_image=last_name,
        depth_video=depth_name, ref_images=ref_names, dest=out, timeout=3600,
    )
    info = _check_frames(out, expected, "h3 segment")
    qc = analyze_video(out)
    save_report(qc, str(Path(paths["seg_dir"]) / "qc_h3.json"))
    if not qc["passed"]:
        print(
            f"[{segment['id']}] QC WARN: dark={qc['dark_frames']} bright={qc['bright_frames']} "
            f"dark_bg={qc.get('dark_background_frames', [])} gray={qc.get('gray_frames', [])[:12]} "
            f"jumps={len(qc['luma_jumps'])} (see qc_h3.json)",
            flush=True,
        )
    print(f"[{segment['id']}] H3 done: {out} ({info['width']}x{info['height']}, {res['prompt_id']})", flush=True)
    return out


def face_lock_segment(project: dict, segment: dict, paths: dict, *, force: bool = False) -> str | None:
    char = project["character"]
    refs = char.get("face_refs") or []
    if not char.get("face_lock", True) or not refs:
        return None
    src = paths["h3"]
    out = paths["face"]
    if not Path(src).exists():
        raise FileNotFoundError(src)
    if Path(out).exists() and not force:
        _check_frames(out, int(segment["frames"]), "existing face segment")
        return out
    log_path = str(Path(paths["seg_dir"]) / "face_log.json")
    cmd = [
        str(FACE_PYTHON), str(FACE_SCRIPT),
        "--src", src, "--out", out, "--refs", *refs, "--log", log_path,
        "--crf", "15", "--preset", "slow",
    ]
    print(f"[{segment['id']}] face lock ({len(refs)} refs)...", flush=True)
    run_cmd(cmd, timeout=3600)
    _check_frames(out, int(segment["frames"]), "face segment")
    qc = analyze_video(out)
    save_report(qc, str(Path(paths["seg_dir"]) / "qc_face.json"))
    if not qc["passed"]:
        print(
            f"[{segment['id']}] face QC WARN: dark={qc['dark_frames']} bright={qc['bright_frames']} "
            f"dark_bg={qc.get('dark_background_frames', [])} gray={qc.get('gray_frames', [])[:12]} "
            f"jumps={len(qc['luma_jumps'])} (see qc_face.json)",
            flush=True,
        )
    print(f"[{segment['id']}] face done: {out}", flush=True)
    return out


def ensure_voice(project: dict, *, force_clone: bool = False) -> str:
    voice_cfg = project["voice"]
    name = str(voice_cfg.get("voice") or voice_cfg.get("clone_name") or "").strip()
    clone_from = voice_cfg.get("clone_from") or ""
    clone_name = str(voice_cfg.get("clone_name") or name).strip()
    if clone_from:
        names = set()
        try:
            for item in list_voices() or []:
                if isinstance(item, dict) and item.get("name"):
                    names.add(item["name"])
        except Exception as exc:
            print(f"voice list failed: {exc}")
        if force_clone or clone_name not in names:
            print(f"creating cloned voice: {clone_name}", flush=True)
            clone_voice(clone_name, clone_from, language=voice_cfg.get("language", "zh"),
                        engine=voice_cfg.get("engine", "omnivoice"),
                        ref_text=str(voice_cfg.get("clone_text") or ""))
            name = clone_name
        else:
            name = clone_name
    if not name:
        raise RuntimeError("voice.voice is empty and no clone_from/clone_name is set")
    voice_cfg["voice"] = name
    return name


def run_voice_stage(project: dict, parts: dict, *, force: bool = False, only_segments=None) -> None:
    voice_cfg = project["voice"]
    need_tts = any(seg.get("voice_text") for seg in project["segments"])
    voice_name = ensure_voice(project) if need_tts else ""
    for seg in project["segments"]:
        if only_segments and seg["id"] not in only_segments:
            continue
        p = parts[seg["id"]]
        raw = seg.get("voice_audio") or p["voice_raw"]
        if seg.get("voice_text") and not seg.get("voice_audio"):
            if force or not Path(raw).exists():
                print(f"[{seg['id']}] TTS via VoiceStudio ({voice_name})...", flush=True)
                speak(
                    seg["voice_text"], voice_name, raw,
                    language=voice_cfg.get("language", "zh"),
                    engine=voice_cfg.get("engine", "omnivoice"),
                    speed=float(voice_cfg.get("speed", 1.0)),
                )
        p["voice_raw"] = raw
        dur = duration_seconds(seg["frames"], project["fps"])
        if Path(raw).exists():
            try:
                adur = ffprobe_audio(raw)["duration"]
                if adur > dur + 0.05:
                    print(
                        f"[{seg['id']}] warning: voice {adur:.2f}s > segment {dur:.2f}s, tail will be trimmed",
                        flush=True,
                    )
            except Exception:
                pass
            fit_audio(raw, p["voice_fit"], dur)
        else:
            p["voice_fit"] = ""


def assemble_project(project: dict, parts: dict, *, force: bool = False) -> dict:
    out = Path(project["_dir"]) / project["assemble"]["output"]
    videos = []
    for seg in project["segments"]:
        p = parts[seg["id"]]
        face = Path(p["face"])
        h3 = Path(p["h3"])
        if face.exists():
            videos.append(str(face))
        elif h3.exists():
            videos.append(str(h3))
        else:
            raise FileNotFoundError(f"segment {seg['id']} has no face/h3 video")
    audio = str(Path(project["_build"]) / "voice" / "timeline.wav")
    fits = [parts[seg["id"]]["voice_fit"] for seg in project["segments"]]
    timeline = Path(audio)
    need_rebuild = force or not timeline.exists()
    if not need_rebuild:
        t = timeline.stat().st_mtime
        need_rebuild = any(Path(f).exists() and Path(f).stat().st_mtime > t for f in fits)
    if need_rebuild:
        # Prefer the already fitted per-segment wavs; otherwise fit/create them from raw/voice_audio.
        if all(Path(f).exists() for f in fits):
            concat_audio(fits, audio)
        else:
            build_project_audio(project, parts, audio)
    asm = project.get("assemble") or {}
    total_duration = sum(int(seg["frames"]) for seg in project["segments"]) / float(project["fps"])
    print("[assemble] concatenating + muxing...", flush=True)
    res = concat_videos_with_audio(
        videos, str(out), audio=audio,
        bgm=asm.get("bgm") or None,
        bgm_volume=float(asm.get("bgm_volume", 0.2)),
        voice_volume=float(asm.get("voice_volume", 1.0)),
        duration=total_duration,
        width=int(project["width"]), height=int(project["height"]), fps=project["fps"],
    )
    print(f"[assemble] final: {res['file']} {res['video']} audio={res['audio']}", flush=True)
    return res


def run_project(project_path: str, *, stages=None, force: bool = False) -> dict:
    project = load_project(project_path)
    stages = set(stages or ["depth", "h3", "face", "voice", "assemble"])
    client = ComfyClient()
    if stages & {"depth", "h3"}:
        client.system_stats()  # fail early if ComfyUI is down

    parts = {}
    for seg in project["segments"]:
        parts[seg["id"]] = build_paths(project, seg)

    if "depth" in stages:
        for seg in project["segments"]:
            prepare_depth(client, project, seg, parts[seg["id"]], force=force)
    if "h3" in stages:
        for seg in project["segments"]:
            render_segment(client, project, seg, parts[seg["id"]], force=force)
    if "face" in stages:
        _free_comfy(client)
        for seg in project["segments"]:
            face_lock_segment(project, seg, parts[seg["id"]], force=force)
    if "voice" in stages:
        _free_comfy(client)
        run_voice_stage(project, parts, force=force)
    result = {}
    if "assemble" in stages:
        result = assemble_project(project, parts, force=force)
    return {"project": project, "parts": parts, "result": result}
