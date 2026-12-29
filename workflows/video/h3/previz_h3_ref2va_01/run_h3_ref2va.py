# -*- coding: utf-8 -*-
"""Run the proper H3 Ref2VA configuration on a 5.17 s motion-copy diagnostic."""
from pathlib import Path as _HomePath
import json
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4] / "production_workflow"
sys.path.insert(0, str(ROOT))
from pwlib.comfy import ComfyClient
from pwlib.common import COMFY_OUTPUT, copy_to_comfy_input, ffprobe_video
from pwlib.h3 import reference_image_node_ids
from pwlib.project import load_project  # noqa: F401

PROJECT = Path(__file__).resolve().parent
WIDTH, HEIGHT = 768, 1024
LENGTH = 124
STEPS = 25
SEED = 20261227


def build_workflow(prompt: str, ref_names: list[str], video_name: str, prefix: str) -> dict:
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "minimax_h3_ref2va_pruned_w6a8.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_int8_convrot.safetensors"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        "20": {"class_type": "MiniMaxH3SigmaShift", "inputs": {
            "model": ["1", 0], "shift_video": 12.0, "shift_audio": 3.0}},
        "25": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "26": {"class_type": "GetVideoComponents", "inputs": {"video": ["25", 0]}},
    }
    ref_map = {}
    ref_node_ids = reference_image_node_ids(len(ref_names))
    for i, (name, nid) in enumerate(zip(ref_names, ref_node_ids)):
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        # COMFY_AUTOGROW_V3 API keys are flattened and zero-based; prompt labels stay 1-based.
        ref_map[f"ref_images.ref_image_{i}"] = [nid, 0]
    wf["40"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
        "clip": ["2", 0], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": prompt, "width": WIDTH, "height": HEIGHT, "length": LENGTH,
        "ref_image_size": "match",
        **ref_map,
        "ref_videos.ref_video_0": ["26", 0],
    }}
    wf["43"] = {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["2", 0]}}
    wf["50"] = {"class_type": "KSampler", "inputs": {
        "seed": SEED, "steps": STEPS, "cfg": 1.0, "sampler_name": "res_multistep",
        "scheduler": "simple", "denoise": 1.0, "model": ["20", 0],
        "positive": ["40", 0], "negative": ["43", 0], "latent_image": ["40", 1]}}
    wf["51"] = {"class_type": "VAEDecode", "inputs": {"samples": ["50", 0], "vae": ["3", 0]}}
    wf["53"] = {"class_type": "CreateVideo", "inputs": {"images": ["51", 0], "fps": 24.0}}
    wf["54"] = {"class_type": "SaveVideo", "inputs": {
        "video": ["53", 0], "filename_prefix": prefix, "format": "auto"}}
    return wf


def main():
    prompt = (PROJECT / "prompt.txt").read_text(encoding="utf-8")
    names = []
    for label in ("front", "side", "back", "stage"):
        names.append(copy_to_comfy_input(PROJECT / "inputs" / f"{label}.png", tag=f"h3r2v_{label}"))
    video_name = copy_to_comfy_input(
        PROJECT / "inputs" / "whitebox_ref_768x1024_24fps_124.mp4", tag="h3r2v_whitebox")

    prefix = f"h3_ref2va_ab_{time.strftime('%Y%m%d_%H%M%S')}"
    wf = build_workflow(prompt, names, video_name, prefix)
    (PROJECT / "workflow.json").write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")

    client = ComfyClient()
    client.system_stats()
    prompt_id, resp = client.queue_prompt(wf)
    (PROJECT / "prompt_id.txt").write_text(prompt_id, encoding="utf-8")
    print(f"prompt_id={prompt_id}", flush=True)
    entry = client.wait(prompt_id, timeout=18000.0, poll=10.0)
    files = [p for p in client.output_files(entry) if p.suffix.lower() == ".mp4"]
    if not files:
        files = sorted(
            [p for p in COMFY_OUTPUT.rglob(prefix + "*.mp4")],
            key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise RuntimeError("finished but no mp4 found")
    raw = PROJECT / "video_raw.mp4"
    shutil.copy2(files[0], raw)
    info = ffprobe_video(str(raw))
    (PROJECT / "generation.json").write_text(
        json.dumps({"prompt_id": prompt_id, "source": str(files[0]), "raw": str(raw), "video": info},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print("[raw]", json.dumps(info, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

