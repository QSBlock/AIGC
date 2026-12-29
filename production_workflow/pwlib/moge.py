# -*- coding: utf-8 -*-
"""MoGe depth extraction through ComfyUI."""
from __future__ import annotations

from .common import new_run_id


def build_depth_workflow(
    video_name: str,
    *,
    model_name: str,
    fps: float,
    prefix: str,
    resolution_level: int = 9,
    batch_size: int = 4,
    refine_steps: int = 2,
    apply_mask: bool = False,
) -> dict:
    return {
        "1": {"class_type": "LoadMoGeModel", "inputs": {"model_name": model_name}},
        "2": {"class_type": "LoadVideo", "inputs": {"file": video_name}},
        "3": {"class_type": "GetVideoComponents", "inputs": {"video": ["2", 0]}},
        "4": {"class_type": "MoGeInference", "inputs": {
            "moge_model": ["1", 0], "image": ["3", 0],
            "resolution_level": int(resolution_level),
            "fov_x_degrees": 0.0,
            "batch_size": int(batch_size),
            "force_projection": True,
            "apply_mask": bool(apply_mask),
            "refine_steps": int(refine_steps),
        }},
        "5": {"class_type": "MoGeRender", "inputs": {
            "moge_geometry": ["4", 0], "output": "depth"}},
        "6": {"class_type": "CreateVideo", "inputs": {
            "images": ["5", 0], "fps": float(fps)}},
        "7": {"class_type": "SaveVideo", "inputs": {
            "video": ["6", 0], "filename_prefix": prefix, "format": "auto"}},
    }


def submit_depth(client, video_name: str, *, video_path_hint: str, fps: float, dest: str,
                 model_name: str = "moge_3_vitl_fp16.safetensors",
                 resolution_level: int = 9, batch_size: int = 4, refine_steps: int = 2,
                 apply_mask: bool = False, timeout: float = 1800.0) -> dict:
    prefix = new_run_id("moge_" + video_path_hint)
    wf = build_depth_workflow(
        video_name, model_name=model_name, fps=fps, prefix=prefix,
        resolution_level=resolution_level, batch_size=batch_size,
        refine_steps=refine_steps, apply_mask=apply_mask,
    )
    return client.run(wf, prefix=prefix, suffix=".mp4", dest=dest, timeout=timeout)
