# -*- coding: utf-8 -*-
"""MiniMax H3 single-character whitebox Ref2VA workflow (C default, E wiring).

Default preset (2026-12-27 optimized C, validated at 141 frames):
- native ref2va model, no turbo LoRA;
- 736x1312, 124 frames, 24 fps, seed 20261227;
- 6 steps, cfg 1.0, res_multistep / simple, shift 12 / 3;
- character front image + third reference image (stage or face) + whitebox video;
- flat COMFY_AUTOGROW_V3 reference keys (zero-based);
- video frames are area-scaled (no crop) to 288x512 before ReferenceToVideo.

The builder keeps explicit overrides for output size, frame count, fps, seed,
steps (8 is the E fallback; 15/25 remain available), cfg, sampler, scheduler,
shifts, reference short edge, ref_image_size, negative prompt, optional
side/back/extra reference images, and output prefix. When front, back and
face references are available, the preferred three-image order is front,
back, face; the face image occupies the stage slot in the existing graph.
"""
from __future__ import annotations

import math
import re
import shutil
import time
from pathlib import Path
from typing import Sequence

from .common import (
    COMFY_OUTPUT, copy_to_comfy_input, ensure_dir, ffprobe_video, new_run_id, write_json,
)
from .comfy import ComfyClient
from .h3 import MAX_H3_REF_IMAGES, reference_image_node_ids

PRESET_ID = "h3_ref2va_single_character_whitebox_c"

DEFAULT_WIDTH = 736
DEFAULT_HEIGHT = 1312
DEFAULT_FPS = 24.0
DEFAULT_FRAMES = 124
DEFAULT_SEED = 20261227
DEFAULT_STEPS = 6
DEFAULT_CFG = 1.0
DEFAULT_SAMPLER = "res_multistep"
DEFAULT_SCHEDULER = "simple"
DEFAULT_SHIFT_VIDEO = 12.0
DEFAULT_SHIFT_AUDIO = 3.0
DEFAULT_REF_SHORT_EDGE = 288
DEFAULT_REF_IMAGE_SIZE = "match"
DEFAULT_MODEL = "minimax_h3_ref2va_pruned_w6a8.safetensors"
DEFAULT_CLIP = "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors"
DEFAULT_VIDEO_VAE = "minimax_h3_video_vae_int8_convrot.safetensors"
DEFAULT_AUDIO_VAE = "minimax_h3_audio_vae_fp32.safetensors"

H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS = {
    "width": DEFAULT_WIDTH,
    "height": DEFAULT_HEIGHT,
    "fps": DEFAULT_FPS,
    "frames": DEFAULT_FRAMES,
    "seed": DEFAULT_SEED,
    "steps": DEFAULT_STEPS,
    "cfg": DEFAULT_CFG,
    "sampler": DEFAULT_SAMPLER,
    "scheduler": DEFAULT_SCHEDULER,
    "shift_video": DEFAULT_SHIFT_VIDEO,
    "shift_audio": DEFAULT_SHIFT_AUDIO,
    "ref_short_edge": DEFAULT_REF_SHORT_EDGE,
    "ref_image_size": DEFAULT_REF_IMAGE_SIZE,
    "negative_prompt": "",
    "model": DEFAULT_MODEL,
    "clip": DEFAULT_CLIP,
    "video_vae": DEFAULT_VIDEO_VAE,
    "audio_vae": DEFAULT_AUDIO_VAE,
}

_PICTURE_LABEL_RE = re.compile(r"<Picture\s+(\d+)>")
_VIDEO_LABEL_RE = re.compile(r"<Video\s+(\d+)>")
_OUTPUT_FILES = ("workflow.json", "prompt.txt", "request_config.json",
                 "prompt_id.txt", "video.mp4", "generation.json")


def _pick(name: str, override):
    return H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS[name] if override is None else override


def _validate_output_size(width: int, height: int) -> tuple[int, int]:
    try:
        width, height = int(width), int(height)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"width/height must be integers; got {width!r}x{height!r}") from exc
    if width <= 0 or height <= 0:
        raise ValueError(f"width/height must be positive; got {width}x{height}")
    if width % 32 or height % 32:
        raise ValueError(f"width/height must be multiples of 32; got {width}x{height}")
    return width, height


def _validate_frames(frames: int) -> int:
    try:
        frames = int(frames)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"frames must be an integer; got {frames!r}") from exc
    if frames < 5 or (frames - 5) % 17:
        raise ValueError(f"frames must be 17k+5 (e.g. 107, 124, 141); got {frames}")
    return frames


def _validate_ref_short_edge(short_edge: int) -> int:
    try:
        short_edge = int(short_edge)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"ref_short_edge must be an integer; got {short_edge!r}") from exc
    if short_edge <= 0:
        raise ValueError(f"ref_short_edge must be positive; got {short_edge}")
    return short_edge


def reference_frame_size(width: int, height: int, short_edge: int = DEFAULT_REF_SHORT_EDGE) -> tuple[int, int]:
    """Return the pre-ReferenceToVideo ImageScale size (32-px grid, no crop).

    The exact output aspect is used when a smaller 32-px-aligned pair exists.
    For aspect ratios that cannot be represented exactly on that grid below the
    output size, both sides are snapped to the nearest 32-px values while the
    short side stays as close as possible to ``short_edge``. ImageScale still
    uses crop=disabled, so no pixels are cropped in either case.
    """
    width, height = _validate_output_size(width, height)
    short_edge = _validate_ref_short_edge(short_edge)
    if short_edge >= min(width, height):
        raise ValueError(
            f"ref_short_edge={short_edge} must be smaller than the output short edge "
            f"({min(width, height)}) to avoid upscaling the reference")
    scale = short_edge / float(min(width, height))

    # Prefer an exact-aspect pair on the 32-px grid, no larger than short_edge.
    g = math.gcd(width, height)
    base_w, base_h = width // g, height // g
    t = 1
    while (base_w * t) % 32 or (base_h * t) % 32:
        t += 1
    exact: list[tuple[int, int]] = []
    k = 1
    while k <= 256:
        rw, rh = base_w * t * k, base_h * t * k
        if rw >= width or rh >= height:
            break
        exact.append((rw, rh))
        k += 1
    fits = [pair for pair in exact if min(pair) <= short_edge]
    if fits:
        return max(fits, key=lambda pair: (min(pair), pair[0] * pair[1]))

    # Fallback for ratios with no smaller exact 32-px pair (e.g. 736x1312).
    rw = max(32, 32 * int(round(width * scale / 32.0)))
    rh = max(32, 32 * int(round(height * scale / 32.0)))
    while rw >= width or rh >= height:
        short_edge -= 32
        if short_edge <= 0:
            raise ValueError("could not derive a smaller reference size on the 32-px grid")
        scale = short_edge / float(min(width, height))
        rw = max(32, 32 * int(round(width * scale / 32.0)))
        rh = max(32, 32 * int(round(height * scale / 32.0)))
    return rw, rh


def validate_prompt_labels(prompt: str, image_count: int, video_count: int = 1) -> None:
    """Reject prompt labels that point past the references wired in the graph."""
    if not str(prompt).strip():
        raise ValueError("prompt must not be empty")
    for match in _PICTURE_LABEL_RE.finditer(str(prompt)):
        idx = int(match.group(1))
        if idx < 1 or idx > image_count:
            raise ValueError(
                f"prompt references <Picture {idx}> but only {image_count} reference images are wired")
    for match in _VIDEO_LABEL_RE.finditer(str(prompt)):
        idx = int(match.group(1))
        if idx < 1 or idx > video_count:
            raise ValueError(
                f"prompt references <Video {idx}> but only {video_count} reference video is wired")


def build_ref2va_whitebox_workflow(
    *,
    prompt: str,
    front_image: str,
    stage_image: str,
    ref_video: str,
    output_prefix: str,
    side_image: str | None = None,
    back_image: str | None = None,
    extra_ref_images: Sequence[str] = (),
    width: int | None = None,
    height: int | None = None,
    fps: float | None = None,
    frames: int | None = None,
    seed: int | None = None,
    steps: int | None = None,
    cfg: float | None = None,
    sampler: str | None = None,
    scheduler: str | None = None,
    shift_video: float | None = None,
    shift_audio: float | None = None,
    ref_short_edge: int | None = None,
    ref_image_size: str | None = None,
    negative_prompt: str | None = None,
) -> dict:
    """Build the C-default Ref2VA graph, honoring every explicit override."""
    width, height = _validate_output_size(_pick("width", width), _pick("height", height))
    fps = float(_pick("fps", fps))
    if fps <= 0:
        raise ValueError(f"fps must be positive; got {fps}")
    frames = _validate_frames(_pick("frames", frames))
    seed = int(_pick("seed", seed))
    steps = int(_pick("steps", steps))
    if steps < 1:
        raise ValueError(f"steps must be at least 1; got {steps}")
    cfg = float(_pick("cfg", cfg))
    if cfg < 0:
        raise ValueError(f"cfg must be non-negative; got {cfg}")
    sampler = str(_pick("sampler", sampler))
    scheduler = str(_pick("scheduler", scheduler))
    shift_video = float(_pick("shift_video", shift_video))
    shift_audio = float(_pick("shift_audio", shift_audio))
    ref_short_edge = int(_pick("ref_short_edge", ref_short_edge))
    ref_image_size = str(_pick("ref_image_size", ref_image_size))
    negative_prompt = str(_pick("negative_prompt", negative_prompt))
    output_prefix = str(output_prefix).strip()
    if not output_prefix:
        raise ValueError("output_prefix must not be empty")
    for label, value in (("front_image", front_image), ("stage_image", stage_image),
                         ("ref_video", ref_video)):
        if not str(value).strip():
            raise ValueError(f"{label} must not be empty")

    extras = [str(name) for name in (extra_ref_images or []) if str(name).strip()]
    total = 1 + int(bool(side_image)) + int(bool(back_image)) + 1 + len(extras)
    if total > MAX_H3_REF_IMAGES:
        raise ValueError(
            f"MiniMaxH3ReferenceToVideo supports at most {MAX_H3_REF_IMAGES} "
            f"reference images; got {total}")
    validate_prompt_labels(prompt, total, 1)

    ref_width, ref_height = reference_frame_size(width, height, ref_short_edge)
    # Keep the recorded E layout: front=32, side=33, back=34, stage=35,
    # extra refs=36..39 and 60. This preserves E's default 32/35 pair.
    slots = reference_image_node_ids(MAX_H3_REF_IMAGES)
    entries: list[tuple[str, str, str]] = [(slots[0], "front", str(front_image))]
    if side_image:
        entries.append((slots[1], "side", str(side_image)))
    if back_image:
        entries.append((slots[2], "back", str(back_image)))
    entries.append((slots[3], "stage", str(stage_image)))
    for j, name in enumerate(extras):
        slot = 4 + j
        if slot >= len(slots):
            raise ValueError(
                f"MiniMaxH3ReferenceToVideo supports at most {MAX_H3_REF_IMAGES} "
                f"reference images; got {total}")
        entries.append((slots[slot], f"extra_{j + 1}", name))

    wf: dict = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": DEFAULT_MODEL, "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": DEFAULT_CLIP, "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": DEFAULT_VIDEO_VAE}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": DEFAULT_AUDIO_VAE}},
        "20": {"class_type": "MiniMaxH3SigmaShift", "inputs": {
            "model": ["1", 0], "shift_video": shift_video, "shift_audio": shift_audio}},
        "25": {"class_type": "LoadVideo", "inputs": {"file": str(ref_video)}},
        "26": {"class_type": "GetVideoComponents", "inputs": {"video": ["25", 0]}},
        "27": {"class_type": "ImageScale", "inputs": {
            "image": ["26", 0], "upscale_method": "area",
            "width": ref_width, "height": ref_height, "crop": "disabled"}},
    }

    ref_map: dict[str, list[str]] = {}
    for i, (nid, _role, name) in enumerate(entries):
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        # COMFY_AUTOGROW_V3 keys are flattened and zero-based; prompt labels stay one-based.
        ref_map[f"ref_images.ref_image_{i}"] = [nid, 0]

    ref_inputs = {
        "clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": str(prompt), "width": width, "height": height, "length": frames,
        "ref_image_size": ref_image_size,
        **ref_map,
        "ref_videos.ref_video_0": ["27", 0],
    }
    wf["40"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": ref_inputs}
    wf["43"] = {"class_type": "CLIPTextEncode", "inputs": {
        "text": negative_prompt, "clip": ["2", 0]}}
    wf["50"] = {"class_type": "KSampler", "inputs": {
        "seed": seed, "steps": steps, "cfg": cfg,
        "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
        "model": ["20", 0], "positive": ["40", 0],
        "negative": ["43", 0], "latent_image": ["40", 1]}}
    wf["51"] = {"class_type": "VAEDecode", "inputs": {"samples": ["50", 0], "vae": ["3", 0]}}
    wf["53"] = {"class_type": "CreateVideo", "inputs": {"images": ["51", 0], "fps": fps}}
    wf["54"] = {"class_type": "SaveVideo", "inputs": {
        "video": ["53", 0], "filename_prefix": output_prefix, "format": "auto"}}
    return wf


def validate_whitebox_video(
    path: str | Path,
    *,
    width: int,
    height: int,
    frames: int,
    fps: float,
    aspect_tolerance: float = 0.01,
    fps_tolerance: float = 0.01,
) -> dict:
    """Verify a whitebox clip matches the target canvas, length, and cadence.

    Mismatches fail before submitting anything; this entry deliberately does not
    crop or retime the reference in the background.
    """
    info = ffprobe_video(path)
    actual_frames = info.get("frames")
    if actual_frames != int(frames):
        raise ValueError(
            f"whitebox video has {actual_frames} frames; expected {frames}. "
            "Prepare an exact clip with the target frame count first.")
    actual_fps = float(info.get("fps") or 0.0)
    if abs(actual_fps - float(fps)) > fps_tolerance:
        raise ValueError(
            f"whitebox video is {actual_fps:.3f} fps; expected {float(fps):.3f} fps")
    actual_ratio = float(info["width"]) / float(info["height"])
    target_ratio = float(width) / float(height)
    if abs(actual_ratio / target_ratio - 1.0) > aspect_tolerance:
        raise ValueError(
            f"whitebox video aspect {info['width']}x{info['height']} does not match the "
            f"target canvas {width}x{height}; render/trim a matching clip instead of cropping")
    return info


def _collect_output(client: ComfyClient, entry: dict, prefix: str, started: float) -> Path:
    files = [p for p in client.output_files(entry)
             if p.suffix.lower() == ".mp4" and p.exists()]
    if not files:
        files = [
            p for p in sorted(COMFY_OUTPUT.rglob(prefix + "*.mp4"),
                              key=lambda p: p.stat().st_mtime, reverse=True)
            if p.stat().st_mtime >= started - 2.0
        ]
    if not files:
        raise RuntimeError(
            f"generation finished but no MP4 matching {prefix!r} was found under {COMFY_OUTPUT}")
    return files[0]


def add_ref2va_whitebox_arguments(parser):
    """Add the PFW CLI options for the C default; returns the same parser."""
    parser.add_argument("--prompt", default="",
                        help="Ref2VA prompt text (use exactly one of --prompt/--prompt-file)")
    parser.add_argument("--prompt-file", default="", help="UTF-8 file containing the Ref2VA prompt")
    parser.add_argument("--front", required=True, help="character front reference image")
    parser.add_argument("--stage", required=True,
                        help="third reference image: stage normally; for the preferred "
                             "front/back/face character set, pass the face close-up here")
    parser.add_argument("--video", required=True,
                        help="whitebox reference video; must match requested fps/frames/aspect")
    parser.add_argument("--side", default="", help="optional side reference image (<Picture 2> when present)")
    parser.add_argument("--back", default="",
                        help="optional back reference image; with --front and "
                             "--stage <face close-up>, gives the preferred front/back/face set")
    parser.add_argument("--extra-ref", action="append", default=[], metavar="PATH",
                        help="append a further reference image (repeatable; total references <= 9)")
    parser.add_argument("--out-dir", required=True,
                        help="fresh output directory; existing workflow/video artifacts are never overwritten")
    parser.add_argument("--width", type=int, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["width"],
                        help="output width (default 736; multiple of 32)")
    parser.add_argument("--height", type=int, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["height"],
                        help="output height (default 1312; multiple of 32)")
    parser.add_argument("--fps", type=float, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["fps"],
                        help="output/reference fps (default 24)")
    parser.add_argument("--frames", type=int, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["frames"],
                        help="output frames (default 124; any 17k+5 legal; "
                             "141 is a benchmark length, not mandatory)")
    parser.add_argument("--seed", type=int, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["seed"])
    parser.add_argument("--steps", type=int, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["steps"],
                        help="default 6 (native Ref2VA, no Turbo); 8 is the E fallback; 15/25 remain explicit options")
    parser.add_argument("--cfg", type=float, default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["cfg"])
    parser.add_argument("--sampler", default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["sampler"])
    parser.add_argument("--scheduler", default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["scheduler"])
    parser.add_argument("--shift-video", type=float,
                        default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["shift_video"])
    parser.add_argument("--shift-audio", type=float,
                        default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["shift_audio"])
    parser.add_argument("--ref-short-edge", type=int,
                        default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["ref_short_edge"],
                        help="ImageScale target short edge (default 288; 32-px aligned; crop disabled)")
    parser.add_argument("--ref-image-size", default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["ref_image_size"])
    parser.add_argument("--negative-prompt", default=H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS["negative_prompt"])
    parser.add_argument("--timeout", type=float, default=7200.0, help="seconds to wait after submission")
    parser.add_argument("--poll", type=float, default=5.0)
    return parser


def run_ref2va_whitebox(
    *,
    prompt: str,
    front: str | Path,
    stage: str | Path,
    video: str | Path,
    out_dir: str | Path,
    side: str | Path | None = None,
    back: str | Path | None = None,
    extra_refs: Sequence[str | Path] = (),
    width: int | None = None,
    height: int | None = None,
    fps: float | None = None,
    frames: int | None = None,
    seed: int | None = None,
    steps: int | None = None,
    cfg: float | None = None,
    sampler: str | None = None,
    scheduler: str | None = None,
    shift_video: float | None = None,
    shift_audio: float | None = None,
    ref_short_edge: int | None = None,
    ref_image_size: str | None = None,
    negative_prompt: str | None = None,
    timeout: float = 7200.0,
    poll: float = 5.0,
    client: ComfyClient | None = None,
) -> dict:
    """Prepare inputs, submit one C-preset run, and record its artifacts.

    A fresh ``out_dir`` is required; existing workflow/video files are never
    overwritten. ComfyUI is reached through ``ComfyClient()`` and therefore uses
    the established PFW default endpoint (or PFW_COMFY_URL when explicitly set).
    """
    prompt = str(prompt)
    width, height = _validate_output_size(_pick("width", width), _pick("height", height))
    fps = float(_pick("fps", fps))
    if fps <= 0:
        raise ValueError(f"fps must be positive; got {fps}")
    frames = _validate_frames(_pick("frames", frames))
    ref_short_edge = int(_pick("ref_short_edge", ref_short_edge))
    seed = int(_pick("seed", seed))
    steps = int(_pick("steps", steps))
    if steps < 1:
        raise ValueError(f"steps must be at least 1; got {steps}")
    cfg = float(_pick("cfg", cfg))
    if cfg < 0:
        raise ValueError(f"cfg must be non-negative; got {cfg}")
    sampler = str(_pick("sampler", sampler))
    scheduler = str(_pick("scheduler", scheduler))
    shift_video = float(_pick("shift_video", shift_video))
    shift_audio = float(_pick("shift_audio", shift_audio))
    ref_image_size = str(_pick("ref_image_size", ref_image_size))
    negative_prompt = str(_pick("negative_prompt", negative_prompt))

    extra_values = [p for p in extra_refs if str(p).strip()]
    total = 1 + int(bool(side)) + int(bool(back)) + 1 + len(extra_values)
    if total > MAX_H3_REF_IMAGES:
        raise ValueError(
            f"MiniMaxH3ReferenceToVideo supports at most {MAX_H3_REF_IMAGES} "
            f"reference images; got {total}")
    validate_prompt_labels(prompt, total, 1)

    out = Path(out_dir).resolve()
    conflicts = [name for name in _OUTPUT_FILES if (out / name).exists()]
    if conflicts:
        raise FileExistsError(
            f"refusing to overwrite existing artifacts in {out}: {', '.join(conflicts)}; "
            "choose a fresh --out-dir")

    paths = {
        "front": Path(front).resolve(), "stage": Path(stage).resolve(),
        "video": Path(video).resolve(),
    }
    if side:
        paths["side"] = Path(side).resolve()
    if back:
        paths["back"] = Path(back).resolve()
    extra_paths = [Path(p).resolve() for p in extra_values]
    for role, path in list(paths.items()) + [(f"extra_{i + 1}", p) for i, p in enumerate(extra_paths)]:
        if not path.is_file():
            raise FileNotFoundError(f"{role} input not found: {path}")

    info = validate_whitebox_video(paths["video"], width=width, height=height,
                                   frames=frames, fps=fps)
    ref_width, ref_height = reference_frame_size(width, height, ref_short_edge)

    ensure_dir(out)
    prefix = new_run_id("h3_ref2va_c")
    names = {
        "front": copy_to_comfy_input(paths["front"], tag="ref2va_front"),
        "stage": copy_to_comfy_input(paths["stage"], tag="ref2va_stage"),
        "video": copy_to_comfy_input(paths["video"], tag="ref2va_whitebox"),
    }
    if "side" in paths:
        names["side"] = copy_to_comfy_input(paths["side"], tag="ref2va_side")
    if "back" in paths:
        names["back"] = copy_to_comfy_input(paths["back"], tag="ref2va_back")
    names["extras"] = [copy_to_comfy_input(p, tag=f"ref2va_extra_{i + 1}")
                       for i, p in enumerate(extra_paths)]

    wf = build_ref2va_whitebox_workflow(
        prompt=prompt,
        front_image=names["front"], stage_image=names["stage"], ref_video=names["video"],
        side_image=names.get("side"), back_image=names.get("back"),
        extra_ref_images=names["extras"], width=width, height=height, fps=fps, frames=frames,
        seed=seed, steps=steps, cfg=cfg, sampler=sampler, scheduler=scheduler,
        shift_video=shift_video, shift_audio=shift_audio, ref_short_edge=ref_short_edge,
        ref_image_size=ref_image_size, negative_prompt=negative_prompt, output_prefix=prefix,
    )
    order = ["front"] + (["side"] if side else []) + (["back"] if back else []) + ["stage"]
    order += [f"extra_{i + 1}" for i in range(len(extra_paths))]
    request = {
        "preset": PRESET_ID,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "sources": {role: str(p) for role, p in paths.items()},
        "extra_refs": [str(p) for p in extra_paths],
        "comfy_inputs": names,
        "reference_order": order,
        "reference_video_scale": {
            "method": "ImageScale area", "width": ref_width, "height": ref_height,
            "crop": "disabled", "source_info": info,
        },
        "params": {
            "width": width, "height": height, "fps": fps, "frames": frames,
            "seed": seed, "steps": steps, "cfg": cfg, "sampler": sampler,
            "scheduler": scheduler, "shift_video": shift_video, "shift_audio": shift_audio,
            "ref_short_edge": ref_short_edge, "ref_image_size": ref_image_size,
            "negative_prompt": negative_prompt,
        },
    }
    (out / "prompt.txt").write_text(prompt, encoding="utf-8")
    write_json(out / "workflow.json", wf)
    write_json(out / "request_config.json", request)

    comfy = client or ComfyClient()
    comfy.system_stats()
    started = time.time()
    prompt_id, _resp = comfy.queue_prompt(wf)
    (out / "prompt_id.txt").write_text(prompt_id, encoding="utf-8")
    entry = comfy.wait(prompt_id, timeout=timeout, poll=poll)
    source = _collect_output(comfy, entry, prefix, started)
    dest = out / "video.mp4"
    shutil.copy2(source, dest)
    out_info = ffprobe_video(dest)
    if (out_info.get("width") != width or out_info.get("height") != height
            or out_info.get("frames") != frames
            or abs(float(out_info.get("fps") or 0.0) - fps) > 0.01):
        raise RuntimeError(
            f"generated video does not match request {width}x{height}/{frames}f/{fps}fps: "
            f"{out_info}")
    elapsed = round(time.time() - started, 3)
    write_json(out / "generation.json", {
        "preset": PRESET_ID,
        "prompt_id": prompt_id,
        "source": str(source),
        "video": str(dest),
        "reference_time_seconds": elapsed,
        "output_info": out_info,
        "reference_video_scale": {"width": ref_width, "height": ref_height,
                                  "method": "area", "crop": "disabled"},
    })
    return {
        "preset": PRESET_ID,
        "prompt_id": prompt_id,
        "video": str(dest),
        "out_dir": str(out),
        "reference_time_seconds": elapsed,
        "output_info": out_info,
    }
