# -*- coding: utf-8 -*-
"""Qwen-Image-Edit 2509 (GGUF) helpers: character sheets and keyframe edits."""
from __future__ import annotations

from pathlib import Path

from .common import copy_to_comfy_input, ensure_dir, new_run_id

QWEN_GGUF = "qwen-image-edit-2509-Q3_K_M.gguf"
QWEN_CLIP = "qwen_2.5_vl_7b_nvfp4.safetensors"
QWEN_VAE = "qwen_image_vae.safetensors"
QWEN_ANGLES_LORA = "Qwen-Edit-2509-Multiple-angles.safetensors"
QWEN_LIGHTNING_4STEP = "Qwen-Image-Edit-2509-Lightning-4steps-V1.0-bf16.safetensors"


def build_qwen_edit_workflow(
    *,
    image_names: list[str],
    prompt: str,
    prefix: str,
    seed: int = 20261221,
    steps: int = 20,
    cfg: float = 4.0,
    lora_name: str = "",
    lora_strength: float = 0.8,
    extra_loras: list[tuple[str, float]] | None = None,
    sampler: str = "euler",
    scheduler: str = "simple",
    unet_name: str = QWEN_GGUF,
) -> dict:
    if not 1 <= len(image_names) <= 3:
        raise ValueError("Qwen-Edit-2509 supports 1..3 input images")
    wf: dict = {
        "1": {"class_type": "UnetLoaderGGUF", "inputs": {"unet_name": unet_name}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": QWEN_CLIP, "type": "qwen_image", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": QWEN_VAE}},
    }
    model_ref = ["1", 0]
    lora_nodes: list[tuple[str, float]] = []
    if lora_name:
        lora_nodes.append((lora_name, lora_strength))
    if extra_loras:
        lora_nodes.extend(extra_loras)
    for idx, (name, strength) in enumerate(lora_nodes):
        node_id = "4" if idx == 0 else str(40 + idx)
        wf[node_id] = {"class_type": "LoraLoaderModelOnly", "inputs": {
            "model": model_ref, "lora_name": name,
            "strength_model": float(strength)}}
        model_ref = [node_id, 0]
    wf["5"] = {"class_type": "ModelSamplingAuraFlow", "inputs": {"model": model_ref, "shift": 3.0}}
    wf["6"] = {"class_type": "CFGNorm", "inputs": {
        "model": ["5", 0], "strength": 1.0, "pre_cfg": False}}

    scaled_images = []
    for i, name in enumerate(image_names, start=1):
        load_id = str(10 + i)
        scale_id = str(20 + i)
        wf[load_id] = {"class_type": "LoadImage", "inputs": {"image": name}}
        wf[scale_id] = {"class_type": "FluxKontextImageScale", "inputs": {"image": [load_id, 0]}}
        scaled_images.append([scale_id, 0])

    pos_inputs = {"clip": ["2", 0], "vae": ["3", 0], "prompt": prompt}
    neg_inputs = {"clip": ["2", 0], "vae": ["3", 0], "prompt": ""}
    for i, ref in enumerate(scaled_images, start=1):
        pos_inputs[f"image{i}"] = ref
        neg_inputs[f"image{i}"] = ref
    wf["30"] = {"class_type": "TextEncodeQwenImageEditPlus", "inputs": pos_inputs}
    wf["31"] = {"class_type": "TextEncodeQwenImageEditPlus", "inputs": neg_inputs}
    wf["32"] = {"class_type": "VAEEncode", "inputs": {"pixels": scaled_images[0], "vae": ["3", 0]}}
    wf["33"] = {"class_type": "KSampler", "inputs": {
        "seed": int(seed), "steps": int(steps), "cfg": float(cfg),
        "sampler_name": sampler, "scheduler": scheduler, "denoise": 1.0,
        "model": ["6", 0], "positive": ["30", 0], "negative": ["31", 0],
        "latent_image": ["32", 0],
    }}
    wf["34"] = {"class_type": "VAEDecode", "inputs": {"samples": ["33", 0], "vae": ["3", 0]}}
    wf["35"] = {"class_type": "SaveImage", "inputs": {
        "images": ["34", 0], "filename_prefix": prefix}}
    return wf


def submit_edit(
    client,
    images: list[str],
    prompt: str,
    dest: str,
    *,
    seed: int = 20261221,
    steps: int = 20,
    cfg: float = 4.0,
    lora_name: str = "",
    lora_strength: float = 0.8,
    extra_loras: list[tuple[str, float]] | None = None,
    timeout: float = 1800.0,
) -> dict:
    names = [copy_to_comfy_input(p, tag="edit") for p in images]
    prefix = new_run_id("qwen_edit")
    wf = build_qwen_edit_workflow(
        image_names=names, prompt=prompt, prefix=prefix, seed=seed, steps=steps,
        cfg=cfg, lora_name=lora_name, lora_strength=lora_strength,
        extra_loras=extra_loras,
    )
    return client.run(wf, prefix=prefix, suffix=".png", dest=dest, timeout=timeout)


def character_prompts() -> dict:
    keep = (
        "Using Picture 1 as the sole character reference, preserve the same person's face, "
        "hairstyle, body proportions, clothing design, colors, and accessories exactly. "
    )
    return {
        "front": keep + (
            "Generate a clean character turnaround reference: front view, neutral standing pose, "
            "looking straight at the camera, arms relaxed slightly away from the body, full body "
            "visible from head to toe, pure white seamless background, soft even studio lighting, "
            "no text, no labels, no props, no extra people, no cropping."
        ),
        "side": keep + (
            "Generate a clean character turnaround reference: left side profile view (90 degrees), "
            "neutral standing pose, arms relaxed at the sides, full body visible from head to toe, "
            "pure white seamless background, soft even studio lighting, no text, no labels, "
            "no props, no extra people, no cropping."
        ),
        "back": keep + (
            "Generate a clean character turnaround reference: rear view (180 degrees), neutral "
            "standing pose, arms relaxed at the sides, full body visible from head to toe, pure "
            "white seamless background, soft even studio lighting, no text, no labels, no props, "
            "no extra people, no cropping."
        ),
    }


def make_character_sheet(client, base_image: str, out_dir: str, *, seed: int = 20261221,
                         steps: int = 4, cfg: float = 1.0,
                         lora_strength: float = 0.8,
                         lightning_lora: str = QWEN_LIGHTNING_4STEP,
                         lightning_strength: float = 1.0,
                         timeout: float = 1800.0) -> dict:
    ensure_dir(out_dir)
    outputs = {}
    prompts = character_prompts()
    extra = [(lightning_lora, lightning_strength)] if lightning_lora else None
    for view in ("front", "side", "back"):
        dest = str((Path(out_dir) / f"{view}.png").resolve())
        res = submit_edit(
            client, [base_image], prompts[view], dest,
            seed=seed, steps=steps, cfg=cfg,
            lora_name=QWEN_ANGLES_LORA, lora_strength=lora_strength,
            extra_loras=extra, timeout=timeout,
        )
        outputs[view] = {"file": dest, "prompt_id": res["prompt_id"]}
        print(f"character {view}: {dest}")
    return outputs
