# -*- coding: utf-8 -*-
"""Project manifest loading, defaults and validation."""
from __future__ import annotations

import copy
from pathlib import Path

from .common import ensure_dir, read_json, safe_id

MAX_SEGMENT_SECONDS = 5.0

DEFAULTS = {
    "width": 480,
    "height": 832,
    "fps": 24,
    "segment_frames": 107,  # largest 17k+5 frame count <= 5s at 24 fps
    "seed": 20261221,
    "h3": {
        "model": "minimax_h3_fl2va_pruned_w6a8.safetensors",
        "clip": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
        "video_vae": "minimax_h3_video_vae_int8_convrot.safetensors",
        "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
        "controlnet": "minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors",
        "control_strength": 0.8,
        "control_start": 0.0,
        "control_end": 1.0,
        "steps": 8,
        "cfg": 1.0,
        "sampler": "euler",
        "scheduler": "simple",
        "shift_video": 12.0,
        "shift_audio": 3.0,
        "turbo_lora": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "turbo_lora_strength": 1.0,
        "ref_image_size": "match",
        "mode": "ref_guide",
        "use_keyframe_guides": True,
        "min_prompt_chars": 1800,
        "keep_native_audio": False,
        "extra_loras": [],
        "negative_prompt": (
            "blurry, low quality, watermark, text, letters, deformed face, different person, "
            "extra limbs, extra arms, flicker, grayscale, monochrome, black background, "
            "depth map, static, frozen, motionless"
        ),
    },
    "character": {
        "name": "hero",
        "video_refs": [],
        "face_refs": [],
        "extra_loras": [],
        "face_lock": True,
    },
    "scene": {
        "name": "scene",
        "views": [],
    },
    "voice": {
        "engine": "omnivoice",
        "voice": "",
        "language": "zh",
        "speed": 1.0,
        "clone_from": "",
        "clone_name": "",
        "clone_text": "",
    },
    "segments": [],
    "assemble": {
        "output": "final.mp4",
        "bgm": "",
        "bgm_volume": 0.2,
        "voice_volume": 1.0,
    },
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = copy.deepcopy(value)
    return out


def _resolve(base: Path, value) -> str:
    if value in (None, ""):
        return ""
    p = Path(value)
    if not p.is_absolute():
        p = base / p
    return str(p.resolve())


def _resolve_list(base: Path, values) -> list[str]:
    return [_resolve(base, v) for v in (values or []) if str(v).strip()]


def validate_frames(frames: int, fps: float) -> None:
    if frames < 5 or (frames - 5) % 17 != 0:
        raise ValueError(f"frames must be 17k+5 (5,22,39,...,107,124), got {frames}")
    if frames / float(fps) > MAX_SEGMENT_SECONDS + 1e-6:
        raise ValueError(
            f"segment {frames} frames at {fps} fps = {frames / fps:.3f}s > {MAX_SEGMENT_SECONDS}s; "
            "use 107 frames (4.458s) or lower"
        )


def load_project(path: str | Path) -> dict:
    project_path = Path(path).resolve()
    raw = read_json(project_path)
    base = project_path.parent
    cfg = _deep_merge(DEFAULTS, raw)
    cfg["_path"] = str(project_path)
    cfg["_dir"] = str(base)
    cfg["_build"] = str(ensure_dir(base / "build"))

    width, height = int(cfg["width"]), int(cfg["height"])
    if width % 32 or height % 32:
        raise ValueError(f"width/height must be multiples of 32, got {width}x{height}")
    fps = float(cfg["fps"])
    cfg["fps"] = fps
    cfg["segment_frames"] = int(cfg["segment_frames"])
    validate_frames(cfg["segment_frames"], fps)

    h3 = cfg["h3"]
    h3["steps"] = int(h3["steps"])
    turbo = str(h3.get("turbo_lora") or "")
    if h3["steps"] == 8 and "4step" in turbo.lower():
        raise ValueError("h3.steps=8 but h3.turbo_lora is a 4-step LoRA; use the 8-step LoRA or set steps=4")
    if h3["steps"] == 4 and "8step" in turbo.lower():
        raise ValueError("h3.steps=4 but h3.turbo_lora is an 8-step LoRA; use the 4-step LoRA or set steps=8")

    char = cfg["character"]
    char["video_refs"] = _resolve_list(base, char.get("video_refs"))
    char["face_refs"] = _resolve_list(base, char.get("face_refs"))
    for ref in char["face_refs"]:
        if not Path(ref).exists():
            raise FileNotFoundError(f"character.face_refs missing: {ref}")

    scene = cfg["scene"]
    scene["views"] = _resolve_list(base, scene.get("views"))
    scene["pano"] = _resolve(base, scene.get("pano"))

    voice = cfg["voice"]
    voice["clone_from"] = _resolve(base, voice.get("clone_from"))
    cfg["assemble"]["bgm"] = _resolve(base, cfg["assemble"].get("bgm"))

    segments = cfg.get("segments") or []
    if not isinstance(segments, list) or not segments:
        raise ValueError("segments must be a non-empty list")
    seen = set()
    prev_last = None
    for i, seg in enumerate(segments):
        seg_id = safe_id(seg.get("id") or f"s{i + 1:02d}")
        if seg_id in seen:
            raise ValueError(f"duplicate segment id: {seg_id}")
        seen.add(seg_id)
        seg["id"] = seg_id
        frames = int(seg.get("frames") or cfg["segment_frames"])
        validate_frames(frames, fps)
        seg["frames"] = frames

        first = _resolve(base, seg.get("first_frame")) or ""
        last = _resolve(base, seg.get("last_frame")) or ""
        if not first and prev_last:
            first = prev_last
        if not first:
            raise ValueError(f"segment {seg_id}: first_frame is required (or previous segment needs a last_frame)")
        if not Path(first).exists():
            raise FileNotFoundError(f"segment {seg_id}: first_frame missing: {first}")
        if last and not Path(last).exists():
            raise FileNotFoundError(f"segment {seg_id}: last_frame missing: {last}")
        seg["first_frame"] = first
        seg["last_frame"] = last
        prev_last = last or prev_last

        seg["motion_video"] = _resolve(base, seg.get("motion_video"))
        seg["depth_video"] = _resolve(base, seg.get("depth_video"))
        seg["motion_start_frame"] = int(seg.get("motion_start_frame") or 0)
        seg["ref_images"] = _resolve_list(base, seg.get("ref_images"))
        seg["extra_loras"] = list(seg.get("extra_loras") or [])
        seg["voice_text"] = str(seg.get("voice_text") or "")
        seg["voice_audio"] = _resolve(base, seg.get("voice_audio"))
        seg["seed"] = int(seg.get("seed") or cfg["seed"])
        if not seg.get("prompt"):
            raise ValueError(f"segment {seg_id}: prompt is required")

    cfg["segments"] = segments
    return cfg


def character_loras(project: dict, segment: dict) -> list[dict]:
    items = []
    for src in (
        project["h3"].get("extra_loras") or [],
        project["character"].get("extra_loras") or [],
        segment.get("extra_loras") or [],
    ):
        for item in src:
            if isinstance(item, str):
                items.append({"name": item, "strength_model": 1.0, "strength_clip": 1.0})
            elif isinstance(item, dict) and item.get("name"):
                items.append({
                    "name": item["name"],
                    "strength_model": float(item.get("strength_model", 1.0)),
                    "strength_clip": float(item.get("strength_clip", 1.0)),
                })
    return items


def segment_ref_images(project: dict, segment: dict) -> list[str]:
    refs = list(project["character"].get("video_refs") or []) + list(project["scene"].get("views") or [])
    refs += list(segment.get("ref_images") or [])
    # de-dup while preserving order
    seen = set()
    out = []
    for p in refs:
        if p not in seen:
            seen.add(p)
            out.append(p)
    return out


def build_paths(project: dict, segment: dict) -> dict:
    seg_dir = ensure_dir(Path(project["_build"]) / "segments" / segment["id"])
    voice_dir = ensure_dir(Path(project["_build"]) / "voice")
    return {
        "seg_dir": str(seg_dir),
        "motion": str(seg_dir / "motion.mp4"),
        "depth": str(seg_dir / "depth.mp4"),
        "h3": str(seg_dir / "h3.mp4"),
        "face": str(seg_dir / "face.mp4"),
        "voice_raw": str(voice_dir / f"{segment['id']}.wav"),
        "voice_fit": str(voice_dir / f"{segment['id']}_fit.wav"),
    }
