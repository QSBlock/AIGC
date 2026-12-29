# -*- coding: utf-8 -*-
"""Generate the four 24fps segments for the full Ling dance replication.

The segments cover one continuous 22.25s timeline at the C-production default
736x1312. Later segments use AddGuide to anchor frame 0 to the previous
segment's final frame. The shared production graph builder stays the source of
truth for the Ref2VA node wiring; this script only adds the optional
first-frame guide and derives all scale metadata from the production defaults.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from pathlib import Path

PROD_ROOT = Path(__file__).resolve().parents[4] / "production_workflow"
sys.path.insert(0, str(PROD_ROOT))

from pwlib.comfy import ComfyClient  # noqa: E402
from pwlib.common import (  # noqa: E402
    COMFY_OUTPUT, copy_to_comfy_input, extract_frame, ffprobe_video, new_run_id,
    write_json,
)
from pwlib.h3_ref2va import (  # noqa: E402
    H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS as REF2VA_DEFAULTS,
    PRESET_ID, build_ref2va_whitebox_workflow, reference_frame_size,
    validate_prompt_labels, validate_whitebox_video,
)

PROJECT = Path(__file__).resolve().parent
RUN_ROOT = PROJECT / "runs" / "full_22s"
SEGMENTS = [
    {
        "id": "seg01", "frames": 141, "contribution": 141,
        "ref": PROJECT / "inputs" / "full_segments" / "seg01_ref_736x1312_24fps_141.mp4",
        "prompt": PROJECT / "prompts" / "full_seg01.txt", "anchor": None,
    },
    {
        "id": "seg02", "frames": 141, "contribution": 140,
        "ref": PROJECT / "inputs" / "full_segments" / "seg02_ref_736x1312_24fps_141.mp4",
        "prompt": PROJECT / "prompts" / "full_seg02.txt", "anchor": "seg01",
    },
    {
        "id": "seg03", "frames": 141, "contribution": 140,
        "ref": PROJECT / "inputs" / "full_segments" / "seg03_ref_736x1312_24fps_141.mp4",
        "prompt": PROJECT / "prompts" / "full_seg03.txt", "anchor": "seg02",
    },
    {
        "id": "seg04", "frames": 124, "contribution": 113,
        "ref": PROJECT / "inputs" / "full_segments" / "seg04_ref_736x1312_24fps_124.mp4",
        "prompt": PROJECT / "prompts" / "full_seg04.txt", "anchor": "seg03",
    },
]
WIDTH = int(REF2VA_DEFAULTS["width"])
HEIGHT = int(REF2VA_DEFAULTS["height"])
FPS = float(REF2VA_DEFAULTS["fps"])
STEPS = int(REF2VA_DEFAULTS["steps"])
SEED = int(REF2VA_DEFAULTS["seed"])
REF_SHORT_EDGE = int(REF2VA_DEFAULTS["ref_short_edge"])
REF_WIDTH, REF_HEIGHT = reference_frame_size(WIDTH, HEIGHT, REF_SHORT_EDGE)


def segment_spec(seg_id: str) -> dict:
    for spec in SEGMENTS:
        if spec["id"] == seg_id:
            return spec
    raise SystemExit(f"unknown segment: {seg_id}")


def valid_segment(run_dir: Path, frames: int) -> dict | None:
    video = run_dir / "video.mp4"
    if not video.is_file():
        return None
    try:
        info = ffprobe_video(video)
    except Exception:
        return None
    if (info.get("width") != WIDTH or info.get("height") != HEIGHT
            or info.get("frames") != frames
            or abs(float(info.get("fps") or 0.0) - FPS) > 0.01):
        return None
    return info


def build_segment_workflow(spec: dict, prompt: str, front_name: str, back_name: str,
                           face_name: str, video_name: str, prefix: str,
                           anchor_name: str | None) -> dict:
    wf = build_ref2va_whitebox_workflow(
        prompt=prompt,
        front_image=front_name,
        stage_image=face_name,
        ref_video=video_name,
        output_prefix=prefix,
        back_image=back_name,
        width=WIDTH,
        height=HEIGHT,
        fps=FPS,
        frames=spec["frames"],
        seed=SEED,
        steps=STEPS,
        cfg=1.0,
        sampler="res_multistep",
        scheduler="simple",
        shift_video=12.0,
        shift_audio=3.0,
        ref_short_edge=REF_SHORT_EDGE,
        ref_image_size="match",
        negative_prompt="",
    )
    if anchor_name:
        # Node ids 41/42 are free in the production Ref2VA graph.
        wf["41"] = {"class_type": "LoadImage", "inputs": {"image": anchor_name}}
        wf["42"] = {"class_type": "MiniMaxH3AddGuide", "inputs": {
            "positive": ["40", 0], "latent": ["40", 1], "vae": ["3", 0],
            "image": ["41", 0], "frame_idx": 0,
        }}
        wf["50"]["inputs"]["positive"] = ["42", 0]
    return wf


def run_segment(spec: dict) -> dict:
    seg_id = spec["id"]
    run_dir = RUN_ROOT / seg_id
    done = valid_segment(run_dir, spec["frames"])
    if done:
        print(f"[skip] {seg_id} already complete: {run_dir / 'video.mp4'}", flush=True)
        return {"segment": seg_id, "run_dir": str(run_dir), "video": str(run_dir / "video.mp4"),
                "output_info": done, "reference_time_seconds": None}

    prompt = spec["prompt"].read_text(encoding="utf-8")
    validate_prompt_labels(prompt, 3, 1)
    ref_info = validate_whitebox_video(
        spec["ref"], width=WIDTH, height=HEIGHT, frames=spec["frames"], fps=FPS)

    anchor_path = None
    if spec["anchor"]:
        anchor_path = RUN_ROOT / "anchors" / f"{seg_id}_first_frame.png"
        extract_frame(RUN_ROOT / spec["anchor"] / "video.mp4", -1, anchor_path)
        print(f"[anchor] {seg_id} <- {RUN_ROOT / spec['anchor'] / 'video.mp4'} last frame", flush=True)

    run_dir.mkdir(parents=True, exist_ok=True)
    names = {
        "front": copy_to_comfy_input(PROJECT / "inputs" / "ling_front.png", tag=f"full_{seg_id}_front"),
        "back": copy_to_comfy_input(PROJECT / "inputs" / "ling_back.png", tag=f"full_{seg_id}_back"),
        "face": copy_to_comfy_input(PROJECT / "inputs" / "ling_face.png", tag=f"full_{seg_id}_face"),
        "video": copy_to_comfy_input(spec["ref"], tag=f"full_{seg_id}_ref"),
    }
    anchor_name = None
    if anchor_path:
        anchor_name = copy_to_comfy_input(anchor_path, tag=f"full_{seg_id}_anchor")

    prefix = new_run_id(f"h3_full_{seg_id}_c")
    wf = build_segment_workflow(
        spec, prompt, names["front"], names["back"], names["face"], names["video"],
        prefix, anchor_name)

    request = {
        "segment": seg_id,
        "preset": PRESET_ID,
        "created_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "reference_order": ["front", "back", "face"],
        "prompt_labels": {"front": "<Picture 1>", "back": "<Picture 2>",
                          "face": "<Picture 3>", "motion": "<Video 1>"},
        "sources": {
            "front": str(PROJECT / "inputs" / "ling_front.png"),
            "back": str(PROJECT / "inputs" / "ling_back.png"),
            "face": str(PROJECT / "inputs" / "ling_face.png"),
            "video": str(spec["ref"]),
        },
        "first_frame_anchor": str(anchor_path) if anchor_path else None,
        "anchor_source": (str(RUN_ROOT / spec["anchor"] / "video.mp4")
                          if spec["anchor"] else None),
        "comfy_inputs": {**names, "anchor": anchor_name},
        "reference_video_scale": {"width": REF_WIDTH, "height": REF_HEIGHT,
                                  "method": "area", "crop": "disabled",
                                  "source_info": ref_info},
        "params": {
            "width": WIDTH, "height": HEIGHT, "fps": FPS, "frames": spec["frames"],
            "seed": SEED, "steps": STEPS, "cfg": 1.0, "sampler": "res_multistep",
            "scheduler": "simple", "shift_video": 12.0, "shift_audio": 3.0,
            "ref_short_edge": REF_SHORT_EDGE, "ref_image_size": "match",
        },
    }
    (run_dir / "prompt.txt").write_text(prompt, encoding="utf-8")
    write_json(run_dir / "workflow.json", wf)
    write_json(run_dir / "request_config.json", request)

    comfy = ComfyClient()
    comfy.system_stats()
    started = time.time()
    prompt_id, _ = comfy.queue_prompt(wf)
    (run_dir / "prompt_id.txt").write_text(prompt_id, encoding="utf-8")
    print(f"[submit] {seg_id} prompt_id={prompt_id}", flush=True)
    entry = comfy.wait(prompt_id, timeout=7200.0, poll=10.0)
    files = [p for p in comfy.output_files(entry) if p.suffix.lower() == ".mp4" and p.exists()]
    if not files:
        files = sorted(
            [p for p in COMFY_OUTPUT.rglob(prefix + "*.mp4")
             if p.stat().st_mtime >= started - 2.0],
            key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise RuntimeError(f"{seg_id}: finished but no mp4 matching {prefix} found")
    dest = run_dir / "video.mp4"
    shutil.copy2(files[0], dest)
    info = ffprobe_video(dest)
    if (info.get("width") != WIDTH or info.get("height") != HEIGHT
            or info.get("frames") != spec["frames"]
            or abs(float(info.get("fps") or 0.0) - FPS) > 0.01):
        raise RuntimeError(f"{seg_id}: output mismatch {info}")
    elapsed = round(time.time() - started, 3)
    write_json(run_dir / "generation.json", {
        "segment": seg_id,
        "prompt_id": prompt_id,
        "source": str(files[0]),
        "video": str(dest),
        "reference_time_seconds": elapsed,
        "output_info": info,
        "first_frame_anchor": str(anchor_path) if anchor_path else None,
        "stages_covered": "generated without guide" if not anchor_path else "frame 0 guided from previous segment last frame",
    })
    print(f"[done] {seg_id} {elapsed:.1f}s -> {dest}", flush=True)
    return {"segment": seg_id, "run_dir": str(run_dir), "video": str(dest),
            "output_info": info, "reference_time_seconds": elapsed}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--segments", default="all",
                        help="comma-separated ids, or all")
    args = parser.parse_args()
    if args.segments == "all":
        specs = SEGMENTS
    else:
        wanted = [x.strip() for x in args.segments.split(",") if x.strip()]
        specs = [segment_spec(x) for x in wanted]
    results = []
    for spec in specs:
        results.append(run_segment(spec))
    write_json(RUN_ROOT / "segments_run_summary.json", results)
    print(json.dumps(results, ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()

