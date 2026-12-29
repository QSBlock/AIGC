# -*- coding: utf-8 -*-
"""Build and submit a local MiniMax H3 depth-control workflow through ComfyUI /prompt."""
from pathlib import Path as _HomePath
import json
import sys
import urllib.request

COMFY = "http://127.0.0.1:8188"
PROMPT = """subject_definitions:
<Subject 1> is the young East Asian man in <Picture 1>, with short black hair and a red zip-up athletic jacket with a small round patch on the chest, shown against the bright indoor background of <Picture 1>.

summary:
[reference generation] The target video is a single continuous vertical take of <Subject 1> from <Picture 1>, preserving his face, short black hair, red jacket, and the bright indoor setting while he performs a thirteen-second sequence of dance-like upper-body and arm movements guided by a grayscale depth control video.

retention_analysis:
<Subject 1> (appears in [Shot 1]): fully_preserved - his facial features, short black hair, red zip-up athletic jacket, and the bright indoor look of <Picture 1> are retained throughout the target video.
The depth control video: reference - only its body, arm, and hand poses and timing guide the motion of <Subject 1>; its black background and monochrome depth-map style are not reproduced.

detailed_description:
The target video is a live-action, natural-looking vertical video in a bright indoor room with soft daylight and a light-colored wall.
[Shot 1] The shot opens from <Picture 1>, with <Subject 1> centered and facing the camera in his red zip-up athletic jacket against the same bright indoor background. The camera holds a static medium shot throughout the single continuous take, keeping <Subject 1>'s face, short black hair, and red jacket clearly visible while his torso and arms move freely.
From 0.0 to 2.0 seconds, he raises both hands beside his ears with his fingers loosely curled, tilts his head slightly, and rolls his shoulders in a relaxed opening pose.
From 2.0 to 4.0 seconds, he brings one hand toward his chest and lets the other fall toward his waist, shifting his weight to one side and bending his elbows in a smooth pop-dance rhythm.
From 4.0 to 6.0 seconds, he lifts one hand near his cheek, lowers it again, and then raises the other arm high above his head with an open hand while his free hand stays near his chin, his upper body swaying gently.
From 6.0 to 8.5 seconds, he alternates arms in a wide, sweeping arc, drawing one hand across his chest and stretching the other arm diagonally overhead, turning his shoulders slightly left and right as the move flows into the next beat.
From 8.5 to 11.0 seconds, he touches one hand to his chin while lifting the other hand out to shoulder height, then brings both hands up beside his shoulders with palms open and fingers curled, pulsing them outward in two small rhythmic beats.
From 11.0 to 13.6 seconds, he lowers one arm toward his hip and keeps the other hand raised beside his shoulder, finishing in a relaxed, confident pose facing the camera.
All movements are continuous, fluid, and anatomically natural, with smooth arm, wrist, shoulder, and torso motion, a consistent identity and red jacket, and no cuts or camera movement.

overall_soundscape:
Quiet indoor room tone with soft rustling of the jacket fabric as he moves and a faint breath from the light exercise; no speech.

non_diegetic_music:
N/A"""

NEGATIVE = (
    "blurry, low quality, watermark, text, letters, deformed face, different person, extra limbs, "
    "extra arms, flicker, grayscale, monochrome, black background, depth map, static, frozen, motionless"
)

workflow = {
    "1": {"class_type": "UNETLoader", "inputs": {
        "unet_name": "minimax_h3_fl2va_pruned_w6a8.safetensors", "weight_dtype": "default"}},
    "2": {"class_type": "CLIPLoader", "inputs": {
        "clip_name": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors", "type": "minimax", "device": "default"}},
    "3": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_video_vae_int8_convrot.safetensors"}},
    "4": {"class_type": "VAELoader", "inputs": {"vae_name": "minimax_h3_audio_vae_fp32.safetensors"}},
    "5": {"class_type": "LoraLoader", "inputs": {
        "model": ["1", 0], "clip": ["2", 0],
        "lora_name": "minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors",
        "strength_model": 1.0, "strength_clip": 1.0}},
    "8": {"class_type": "MiniMaxH3SigmaShift", "inputs": {
        "model": ["5", 0], "shift_video": 12.0, "shift_audio": 3.0}},
    "18": {"class_type": "ModelPatchLoader", "inputs": {
        "name": "minimax_h3_fun_controlnet_union_pruned_int8_convrot.safetensors"}},
    "13": {"class_type": "LoadVideo", "inputs": {"file": "seed_cloud_depth_328.mp4"}},
    "14": {"class_type": "GetVideoComponents", "inputs": {"video": ["13", 0]}},
    "19": {"class_type": "MiniMaxH3FunControlNetApply", "inputs": {
        "model": ["8", 0], "model_patch": ["18", 0], "vae": ["3", 0],
        "strength": 0.8, "start_percent": 0.0, "end_percent": 1.0,
        "control_video": ["14", 0]}},
    "30": {"class_type": "LoadImage", "inputs": {"image": "seed_cloud_person.png"}},
    "6": {"class_type": "MiniMaxH3ReferenceToVideo", "inputs": {
        "clip": ["5", 1], "vae": ["3", 0], "audio_vae": ["4", 0],
        "prompt": PROMPT, "width": 480, "height": 832, "length": 328,
        "ref_image_size": "match", "ref_images.ref_image_0": ["30", 0]}},
    "7": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["5", 1]}},
    "9": {"class_type": "KSampler", "inputs": {
        "seed": 20261220, "steps": 8, "cfg": 1.0, "sampler_name": "euler",
        "scheduler": "simple", "denoise": 1.0, "model": ["19", 0],
        "positive": ["6", 0], "negative": ["7", 0], "latent_image": ["6", 1]}},
    "10": {"class_type": "VAEDecode", "inputs": {"samples": ["9", 0], "vae": ["3", 0]}},
    "11": {"class_type": "VAEDecodeAudio", "inputs": {"samples": ["9", 0], "vae": ["4", 0]}},
    "12": {"class_type": "CreateVideo", "inputs": {
        "images": ["10", 0], "audio": ["11", 0], "fps": 24.0}},
    "20": {"class_type": "SaveVideo", "inputs": {
        "video": ["12", 0], "filename_prefix": "h3_seed_cloud_dance", "format": "auto"}},
}

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--write":
        with open(str(_HomePath.home() / r"AIGC\h3_dance_workflow.json"), "w", encoding="utf-8") as fh:
            json.dump(workflow, fh, ensure_ascii=False, indent=2)
        print("workflow written")
        sys.exit(0)

    body = json.dumps({"prompt": workflow, "client_id": "h3-depth-dance"}, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(COMFY + "/prompt", data=body, headers={"Content-Type": "application/json; charset=utf-8"})
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            out = json.loads(resp.read().decode("utf-8"))
        print("prompt_id=", out.get("prompt_id"))
        print("node_errors=", json.dumps(out.get("node_errors"), ensure_ascii=False)[:2000])
    except urllib.error.HTTPError as exc:
        print("HTTP", exc.code, exc.read().decode("utf-8", "replace")[:3000])
        raise
