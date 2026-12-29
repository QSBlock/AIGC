# -*- coding: utf-8 -*-
"""MiniMax H3 segment workflow: first/last frame guides + reference images + depth ControlNet + LoRA."""
from __future__ import annotations

from .common import new_run_id
from .project import character_loras


MAX_H3_REF_IMAGES = 9
# First eight refs keep IDs 32..39. Node 40 belongs to ReferenceToVideo itself,
# 41/42 are AddGuide and 43 is CLIPTextEncode; the ninth ref uses free ID 60.
_H3_REF_IMAGE_NODE_IDS = ("32", "33", "34", "35", "36", "37", "38", "39", "60")


def reference_image_node_ids(count: int) -> tuple[str, ...]:
    """Return non-conflicting LoadImage node IDs for H3 reference images."""
    if count < 0:
        raise ValueError(f"reference image count must be non-negative; got {count}")
    if count > MAX_H3_REF_IMAGES:
        raise ValueError(
            f"MiniMaxH3ReferenceToVideo supports at most {MAX_H3_REF_IMAGES} "
            f"reference images; got {count}"
        )
    return _H3_REF_IMAGE_NODE_IDS[:count]


def build_h3_workflow(
    project: dict,
    segment: dict,
    *,
    first_image: str,
    last_image: str | None,
    depth_video: str | None,
    ref_images: list[str],
    output_prefix: str,
) -> dict:
    h3 = project["h3"]
    wf: dict = {
        "1": {"class_type": "UNETLoader", "inputs": {
            "unet_name": h3["model"], "weight_dtype": "default"}},
        "2": {"class_type": "CLIPLoader", "inputs": {
            "clip_name": h3["clip"], "type": "minimax", "device": "default"}},
        "3": {"class_type": "VAELoader", "inputs": {"vae_name": h3["video_vae"]}},
        "4": {"class_type": "VAELoader", "inputs": {"vae_name": h3["audio_vae"]}},
    }

    # LoRA chain: turbo LoRA first, then optional character/style LoRAs.
    cur_model, cur_clip = ["1", 0], ["2", 0]
    loras = []
    if h3.get("turbo_lora"):
        loras.append({
            "name": h3["turbo_lora"],
            "strength_model": float(h3.get("turbo_lora_strength", 1.0)),
            "strength_clip": float(h3.get("turbo_lora_strength", 1.0)),
        })
    loras += character_loras(project, segment)
    next_id = 100
    for lora in loras:
        lid = str(next_id); next_id += 1
        wf[lid] = {"class_type": "LoraLoader", "inputs": {
            "model": cur_model, "clip": cur_clip,
            "lora_name": lora["name"],
            "strength_model": float(lora.get("strength_model", 1.0)),
            "strength_clip": float(lora.get("strength_clip", 1.0)),
        }}
        cur_model, cur_clip = [lid, 0], [lid, 1]

    wf["20"] = {"class_type": "MiniMaxH3SigmaShift", "inputs": {
        "model": cur_model,
        "shift_video": float(h3.get("shift_video", 12.0)),
        "shift_audio": float(h3.get("shift_audio", 3.0)),
    }}

    model_ref = ["20", 0]
    if depth_video:
        wf["21"] = {"class_type": "ModelPatchLoader", "inputs": {"name": h3["controlnet"]}}
        wf["22"] = {"class_type": "LoadVideo", "inputs": {"file": depth_video}}
        wf["23"] = {"class_type": "GetVideoComponents", "inputs": {"video": ["22", 0]}}
        wf["24"] = {"class_type": "MiniMaxH3FunControlNetApply", "inputs": {
            "model": ["20", 0], "model_patch": ["21", 0], "vae": ["3", 0],
            "strength": float(h3.get("control_strength", 0.8)),
            "start_percent": float(h3.get("control_start", 0.0)),
            "end_percent": float(h3.get("control_end", 1.0)),
            "control_video": ["23", 0],
        }}
        model_ref = ["24", 0]

    # First frame and optional last frame anchors.
    wf["30"] = {"class_type": "LoadImage", "inputs": {"image": first_image}}
    last_ref = None
    if last_image:
        wf["31"] = {"class_type": "LoadImage", "inputs": {"image": last_image}}
        last_ref = ["31", 0]

    # Reference images (character sheet, scene views, per-shot references).
    # MiniMaxH3ReferenceToVideo declares ref_images/ref_videos as COMFY_AUTOGROW_V3.
    # In API-format workflows ComfyUI expects flattened dotted input keys with
    # zero-based suffixes (e.g. ref_images.ref_image_0). A nested dict is ignored
    # silently; prompt labels (<Picture 1>) stay one-based.
    ref_map = {}
    ref_node_ids = reference_image_node_ids(len(ref_images))
    for i, (name, nid) in enumerate(zip(ref_images, ref_node_ids)):
        wf[nid] = {"class_type": "LoadImage", "inputs": {"image": name}}
        ref_map[f"ref_images.ref_image_{i}"] = [nid, 0]

    mode = h3.get("mode", "ref_guide")
    if mode == "flf2v":
        # Native first/last-frame conditioning; extra reference images are not used in this mode.
        flf_inputs = {
            "clip": cur_clip, "vae": ["3", 0], "prompt": str(segment["prompt"]),
            "width": int(project["width"]), "height": int(project["height"]),
            "length": int(segment["frames"]), "first_frame": ["30", 0],
        }
        if last_ref:
            flf_inputs["last_frame"] = last_ref
        wf["40"] = {"class_type": "MiniMaxH3ImageToVideo", "inputs": flf_inputs}
        positive_ref = ["40", 0]
    else:
        ref_inputs = {
            "clip": cur_clip, "vae": ["3", 0], "audio_vae": ["4", 0],
            "prompt": str(segment["prompt"]),
            "width": int(project["width"]), "height": int(project["height"]),
            "length": int(segment["frames"]),
            "ref_image_size": h3.get("ref_image_size", "match"),
        }
        if ref_map:
            ref_inputs.update(ref_map)
        wf["40"] = {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": ref_inputs}

        # Chain keyframe guides onto ReferenceToVideo's positive conditioning and shared latent.
        positive_ref = ["40", 0]
        guides_enabled = segment.get("use_keyframe_guides", h3.get("use_keyframe_guides", True))
        if guides_enabled:
            wf["41"] = {"class_type": "MiniMaxH3AddGuide", "inputs": {
                "positive": ["40", 0], "latent": ["40", 1], "vae": ["3", 0],
                "image": ["30", 0], "frame_idx": 0,
            }}
            positive_ref = ["41", 0]
            if last_ref:
                wf["42"] = {"class_type": "MiniMaxH3AddGuide", "inputs": {
                    "positive": ["41", 0], "latent": ["40", 1], "vae": ["3", 0],
                    "image": last_ref, "frame_idx": -1,
                }}
                positive_ref = ["42", 0]

    wf["43"] = {"class_type": "CLIPTextEncode", "inputs": {
        "text": h3.get("negative_prompt", ""), "clip": cur_clip}}

    sample_inputs = {
        "seed": int(segment.get("seed", project["seed"])),
        "steps": int(h3.get("steps", 8)),
        "cfg": float(h3.get("cfg", 1.0)),
        "sampler_name": h3.get("sampler", "euler"),
        "scheduler": h3.get("scheduler", "simple"),
        "denoise": 1.0,
        "model": model_ref,
        "positive": positive_ref,
        "negative": ["43", 0],
        "latent_image": ["40", 1],
    }
    wf["50"] = {"class_type": "KSampler", "inputs": sample_inputs}
    wf["51"] = {"class_type": "VAEDecode", "inputs": {"samples": ["50", 0], "vae": ["3", 0]}}

    create_inputs = {"images": ["51", 0], "fps": float(project["fps"])}
    if h3.get("keep_native_audio"):
        wf["52"] = {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["50", 0], "vae": ["4", 0]}}
        create_inputs["audio"] = ["52", 0]
    wf["53"] = {"class_type": "CreateVideo", "inputs": create_inputs}
    wf["54"] = {"class_type": "SaveVideo", "inputs": {
        "video": ["53", 0], "filename_prefix": output_prefix, "format": "auto"}}
    return wf


def submit_h3_segment(client, project, segment, *, first_image, last_image, depth_video,
                      ref_images, dest=None, timeout=3600.0, output_prefix=None) -> dict:
    prefix = output_prefix or new_run_id(f"h3_{segment['id']}")
    wf = build_h3_workflow(
        project, segment, first_image=first_image, last_image=last_image,
        depth_video=depth_video, ref_images=ref_images, output_prefix=prefix,
    )
    return client.run(wf, prefix=prefix, suffix=".mp4", dest=dest, timeout=timeout)
