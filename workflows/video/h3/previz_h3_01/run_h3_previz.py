# -*- coding: utf-8 -*-
"""Run the strict local-H3 version of the 3D-previz workflow.

Inputs are exactly the same four reference images and the same whitebox
reference video as previz_mocap_01/seedance_3x4_cam_hands, with only video
model changed to local MiniMax H3.
"""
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
from pwlib.project import load_project  # noqa: F401 (ensures venv deps/path are available)

PROJECT = Path(__file__).resolve().parent
WIDTH, HEIGHT = 576, 768
LENGTH = 345
SEED = 20261226


def build_workflow(prompt: str, ref_names: list[str], video_name: str, prefix: str) -> dict:
    wf = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": "minimax_h3_fl2va_pruned_w6a8.safetensors", "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_int8_convrot.safetensors"}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
        "100": {"class_type": "LoraLoader", "inputs": {
            "model": ["1", 0], "clip": ["2", 0],
            "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
            "strength_model": 1.0, "strength_clip": 1.0}},
        "20": {"class_type": "MiniMaxH3SigmaShift", "inputs": {
            "model": ["100", 0], "shift_video": 12.0, "shift_audio": 3.0}},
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
        "clip": ["100", 1], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": prompt, "width": WIDTH, "height": HEIGHT, "length": LENGTH,
        "ref_image_size": "match",
        **ref_map,
        "ref_videos.ref_video_0": ["26", 0],
    }}
    wf["43"] = {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["100", 1]}}
    wf["50"] = {"class_type": "KSampler", "inputs": {
        "seed": SEED, "steps": 8, "cfg": 1.0, "sampler_name": "euler",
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
    for label, filename in (
        ("front", "front.png"), ("side", "side.png"), ("back", "back.png"), ("stage", "stage.png"),
    ):
        names.append(copy_to_comfy_input(PROJECT / "inputs" / filename, tag=f"h3previz_{label}"))
    video_name = copy_to_comfy_input(
        PROJECT / "inputs" / "whitebox_ref_576x768_24fps_345.mp4", tag="h3previz_whitebox")

    prefix = f"h3_previz_ref_{time.strftime('%Y%m%d_%H%M%S')}"
    wf = build_workflow(prompt, names, video_name, prefix)
    (PROJECT / "workflow.json").write_text(json.dumps(wf, ensure_ascii=False, indent=2), encoding="utf-8")

    client = ComfyClient()
    client.system_stats()
    prompt_id, resp = client.queue_prompt(wf)
    (PROJECT / "prompt_id.txt").write_text(prompt_id, encoding="utf-8")
    print(f"prompt_id={prompt_id}", flush=True)
    entry = client.wait(prompt_id, timeout=10800.0, poll=5.0)
    files = [p for p in client.output_files(entry) if p.suffix.lower() == ".mp4"]
    if not files:
        files = sorted(
            [p for p in COMFY_OUTPUT.rglob(prefix + "*.mp4")],
            key=lambda p: p.stat().st_mtime, reverse=True)
    if not files:
        raise RuntimeError("finished but no mp4 found")
    raw = PROJECT / "video_raw_345.mp4"
    shutil.copy2(files[0], raw)
    info = ffprobe_video(str(raw))
    (PROJECT / "generation.json").write_text(
        json.dumps({"prompt_id": prompt_id, "source": str(files[0]), "raw": str(raw), "video": info},
                   ensure_ascii=False, indent=2), encoding="utf-8")
    print("[raw]", json.dumps(info, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()

