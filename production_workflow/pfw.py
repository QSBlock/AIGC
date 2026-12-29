# -*- coding: utf-8 -*-
"""PFW command line entry for the local AIGC production workflow."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pwlib import common  # noqa: E402
from pwlib.assemble import concat_videos_with_audio  # noqa: E402
from pwlib.comfy import ComfyClient  # noqa: E402
from pwlib.edit import (  # noqa: E402
    QWEN_LIGHTNING_4STEP, make_character_sheet, submit_edit,
)
from pwlib.h3 import submit_h3_segment  # noqa: E402
from pwlib.h3_ref2va import (  # noqa: E402
    add_ref2va_whitebox_arguments, run_ref2va_whitebox,
)
from pwlib.moge import submit_depth  # noqa: E402
from pwlib.pano import make_pano_views  # noqa: E402
from pwlib.pipeline import (  # noqa: E402
    _free_comfy, assemble_project, face_lock_segment, ensure_voice, prepare_depth,
    render_segment, run_project,
)
from pwlib.project import build_paths, load_project, segment_ref_images  # noqa: E402
from pwlib.qc import analyze_video  # noqa: E402
from pwlib.voice import clone_voice, speak, stop_voice  # noqa: E402


def cmd_check(args):
    report = {
        "comfy_url": common.COMFY_URL,
        "comfy_input": str(common.COMFY_INPUT),
        "comfy_output": str(common.COMFY_OUTPUT),
        "ffmpeg": common.FFMPEG,
        "ffmpeg_ok": common.run_cmd([common.FFMPEG, "-version"], check=False).returncode == 0,
        "voice_cli": str(common.VOICE_CLI),
        "voice_cli_exists": common.VOICE_CLI.exists(),
        "face_script": str(common.FACE_SCRIPT),
        "face_script_exists": common.FACE_SCRIPT.exists(),
    }
    client = ComfyClient()
    try:
        stats = client.system_stats()
        info = client.object_info()
        report["comfy_ok"] = True
        report["comfy_version"] = stats.get("system", {}).get("comfyui_version")
        report["vram_free_gb"] = round((stats.get("devices") or [{}])[0].get("vram_free", 0) / 1024**3, 2)
        nodes = [
            "MiniMaxH3ReferenceToVideo", "MiniMaxH3AddGuide", "MiniMaxH3FunControlNetApply",
            "MoGeInference", "TextEncodeQwenImageEditPlus", "UnetLoaderGGUF", "SaveVideo",
        ]
        report["missing_nodes"] = [n for n in nodes if n not in info]
    except Exception as exc:
        report["comfy_ok"] = False
        report["comfy_error"] = str(exc)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def cmd_pano(args):
    yaws = [float(x) for x in args.yaws.split(",") if x.strip()]
    pitches = [float(x) for x in args.pitches.split(",") if x.strip()]
    manifest = make_pano_views(
        args.pano, args.out_dir, yaws=yaws, pitches=pitches, hfov=args.hfov,
        width=args.width, height=args.height,
    )
    print(f"views: {len(manifest['views'])} -> {Path(args.out_dir).resolve()}")
    for v in manifest["views"]:
        print(" ", v["file"])


def cmd_character(args):
    client = ComfyClient()
    res = make_character_sheet(
        client, args.base, args.out_dir, seed=args.seed,
        steps=args.steps, cfg=args.cfg, lora_strength=args.lora_strength,
        lightning_lora=QWEN_LIGHTNING_4STEP if args.lightning else "",
        lightning_strength=args.lightning_strength,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def resolve_edit_settings(args):
    """Keep general edits and explicit overrides compatible with the original CLI."""
    target = Path(args.out)
    character = ("character_lock" in [part.lower() for part in target.resolve().parts[:-1]]
                 and target.name.lower() in {"fullbody.png", "face.png"})
    auto = (character and len(args.images) == 1 and not args.lora
            and args.steps is None and args.cfg is None)
    fast = auto if args.lightning is None else args.lightning
    if fast and (args.steps not in (None, 4) or args.cfg not in (None, 1.0)):
        raise ValueError("--lightning uses 4 steps and CFG 1. Use --no-lightning for custom settings.")
    steps = args.steps if args.steps is not None else (4 if fast else 20)
    cfg = args.cfg if args.cfg is not None else (1.0 if fast else 4.0)
    extra = [(QWEN_LIGHTNING_4STEP, 1.0)] if fast else None
    if fast and args.lora and Path(args.lora).name.casefold() == QWEN_LIGHTNING_4STEP.casefold():
        raise ValueError("Lightning is already enabled. Omit the duplicate --lora.")
    return steps, cfg, extra


def cmd_edit(args):
    steps, cfg, extra = resolve_edit_settings(args)
    client = ComfyClient()
    res = submit_edit(
        client, args.images, args.prompt, args.out,
        seed=args.seed, steps=steps, cfg=cfg, extra_loras=extra,
        lora_name=args.lora or "", lora_strength=args.lora_strength,
    )
    print(json.dumps({"output": str(Path(args.out).resolve()), "prompt_id": res["prompt_id"]}, ensure_ascii=False))


def cmd_depth(args):
    client = ComfyClient()
    src = Path(args.video).resolve()
    if args.start_frame or args.frames:
        tmp = Path(args.out).with_suffix(".motion.mp4")
        common.trim_video(src, tmp, start_frame=args.start_frame, frames=args.frames, fps=args.fps)
        src = tmp
    name = common.copy_to_comfy_input(src, tag="depth_in")
    res = submit_depth(
        client, name, video_path_hint=src.name, fps=args.fps, dest=args.out,
        resolution_level=args.resolution_level, batch_size=args.batch_size,
        refine_steps=args.refine_steps, apply_mask=args.apply_mask,
    )
    print(json.dumps({"output": str(Path(args.out).resolve()), "prompt_id": res["prompt_id"]}, ensure_ascii=False))


def cmd_h3_ref2va(args):
    if bool(args.prompt) == bool(args.prompt_file):
        raise SystemExit("provide exactly one of --prompt or --prompt-file")
    prompt = args.prompt
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    res = run_ref2va_whitebox(
        prompt=prompt,
        front=args.front,
        stage=args.stage,
        video=args.video,
        out_dir=args.out_dir,
        side=args.side or None,
        back=args.back or None,
        extra_refs=args.extra_ref or [],
        width=args.width,
        height=args.height,
        fps=args.fps,
        frames=args.frames,
        seed=args.seed,
        steps=args.steps,
        cfg=args.cfg,
        sampler=args.sampler,
        scheduler=args.scheduler,
        shift_video=args.shift_video,
        shift_audio=args.shift_audio,
        ref_short_edge=args.ref_short_edge,
        ref_image_size=args.ref_image_size,
        negative_prompt=args.negative_prompt,
        timeout=args.timeout,
        poll=args.poll,
    )
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_qc(args):
    report = analyze_video(args.video, dark_threshold=args.dark_threshold,
                           bright_threshold=args.bright_threshold, jump_threshold=args.jump_threshold)
    print(json.dumps(report, ensure_ascii=False, indent=2))


def _parts_for_project(project):
    return {seg["id"]: build_paths(project, seg) for seg in project["segments"]}


def cmd_segment(args):
    project = load_project(args.project)
    seg = next((s for s in project["segments"] if s["id"] == args.id), None)
    if not seg:
        raise SystemExit(f"unknown segment id: {args.id}")
    paths = build_paths(project, seg)
    client = ComfyClient()
    client.system_stats()
    stages = args.stage or ["depth", "h3", "face"]
    if "depth" in stages:
        print(prepare_depth(client, project, seg, paths, force=args.force) or "no motion/depth source")
    if "h3" in stages:
        print(render_segment(client, project, seg, paths, force=args.force))
    if "face" in stages:
        _free_comfy(client)
        print(face_lock_segment(project, seg, paths, force=args.force) or "face lock skipped (no face_refs)")


def cmd_face(args):
    project = load_project(args.project)
    seg = next((s for s in project["segments"] if s["id"] == args.id), None)
    if not seg:
        raise SystemExit(f"unknown segment id: {args.id}")
    paths = build_paths(project, seg)
    _free_comfy(ComfyClient())
    print(face_lock_segment(project, seg, paths, force=args.force))


def cmd_voice_clone(args):
    print(json.dumps(clone_voice(args.name, args.audio, language=args.language,
                                  engine=args.engine, ref_text=args.ref_text), ensure_ascii=False, indent=2))


def cmd_voice_speak(args):
    text = args.text
    if args.text_file:
        text = Path(args.text_file).read_text(encoding="utf-8")
    if not text:
        raise SystemExit("provide --text or --text-file")
    res = speak(text, args.voice, args.out, language=args.language, engine=args.engine, speed=args.speed)
    print(json.dumps(res, ensure_ascii=False, indent=2))


def cmd_voice_stage(args):
    project = load_project(args.project)
    paths = _parts_for_project(project)
    from pwlib.pipeline import run_voice_stage
    _free_comfy(ComfyClient())
    run_voice_stage(project, paths, force=args.force)
    print(json.dumps(paths, ensure_ascii=False, indent=2))


def cmd_assemble(args):
    project = load_project(args.project)
    paths = _parts_for_project(project)
    print(json.dumps(assemble_project(project, paths, force=args.force), ensure_ascii=False, indent=2))


def cmd_run(args):
    stages = [s.strip() for s in args.stages.split(",") if s.strip()] if args.stages else None
    result = run_project(args.project, stages=stages, force=args.force)
    print(json.dumps(result.get("result", {}), ensure_ascii=False, indent=2, default=str))


def main():
    ap = argparse.ArgumentParser(prog="pfw", description="Local AIGC production workflow (H3 / MoGe / Qwen / VoiceStudio / FFmpeg)")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("check", help="check local dependencies and ComfyUI")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("pano", help="slice an equirectangular 360 panorama into perspective views")
    p.add_argument("--pano", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--yaws", default="0,45,90,135,180,225,270,315")
    p.add_argument("--pitches", default="0")
    p.add_argument("--hfov", type=float, default=90.0)
    p.add_argument("--width", type=int, default=1024)
    p.add_argument("--height", type=int, default=1024)
    p.set_defaults(func=cmd_pano)

    p = sub.add_parser("qc", help="flag black/bright frames and sharp luma jumps in a video")
    p.add_argument("--video", required=True)
    p.add_argument("--dark-threshold", type=float, default=0.06)
    p.add_argument("--bright-threshold", type=float, default=0.985)
    p.add_argument("--jump-threshold", type=float, default=0.28)
    p.set_defaults(func=cmd_qc)

    p = sub.add_parser("character",
                       help="generate a front/side/back character sheet with Qwen-Image-Edit 2509 "
                            "(default: 4-step Lightning)")
    p.add_argument("--base", required=True)
    p.add_argument("--out-dir", required=True)
    p.add_argument("--seed", type=int, default=20261221)
    p.add_argument("--steps", type=int, default=4)
    p.add_argument("--cfg", type=float, default=1.0)
    p.add_argument("--lora-strength", type=float, default=0.8)
    p.add_argument("--lightning", action=argparse.BooleanOptionalAction, default=True,
                   help="stack the 4-step Lightning LoRA (default: on; "
                        "use --no-lightning with --steps 20 --cfg 4.0 for the old fallback)")
    p.add_argument("--lightning-strength", type=float, default=1.0)
    p.set_defaults(func=cmd_character)

    p = sub.add_parser("edit", help="Qwen-Image-Edit 2509 multi-image edit (keyframes, scenes, character placement)")
    p.add_argument("--images", nargs="+", required=True)
    p.add_argument("--prompt", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--seed", type=int, default=20261221)
    p.add_argument("--steps", type=int, default=None)
    p.add_argument("--cfg", type=float, default=None)
    p.add_argument("--lora", default="")
    p.add_argument("--lora-strength", type=float, default=0.8)
    p.add_argument("--lightning", action=argparse.BooleanOptionalAction, default=None,
                   help="4 steps, CFG 1, Lightning 1.0. Auto for single-image character_lock "
                        "fullbody.png and face.png without overrides. --no-lightning uses 20 steps, CFG 4.")
    p.set_defaults(func=cmd_edit)

    p = sub.add_parser("depth", help="run MoGe depth extraction on a motion clip")
    p.add_argument("--video", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--start-frame", type=int, default=0)
    p.add_argument("--frames", type=int, default=0)
    p.add_argument("--fps", type=float, default=24.0)
    p.add_argument("--resolution-level", type=int, default=9)
    p.add_argument("--batch-size", type=int, default=4)
    p.add_argument("--refine-steps", type=int, default=2)
    p.add_argument("--apply-mask", action="store_true")
    p.set_defaults(func=cmd_depth)

    p = sub.add_parser("segment", help="render one project segment (depth, h3, face)")
    p.add_argument("--project", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--stage", nargs="+", choices=["depth", "h3", "face"], default=None)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_segment)

    p = sub.add_parser("face", help="run face lock on one rendered segment")
    p.add_argument("--project", required=True)
    p.add_argument("--id", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_face)

    p = sub.add_parser("voice-clone", help="create a VoiceStudio voice profile from reference audio")
    p.add_argument("--name", required=True)
    p.add_argument("--audio", required=True)
    p.add_argument("--language", default="zh")
    p.add_argument("--engine", default="omnivoice")
    p.add_argument("--ref-text", default="")
    p.set_defaults(func=cmd_voice_clone)

    p = sub.add_parser("voice-speak", help="synthesize speech with a VoiceStudio voice")
    p.add_argument("--voice", required=True)
    p.add_argument("--text", default="")
    p.add_argument("--text-file", default="")
    p.add_argument("--out", required=True)
    p.add_argument("--language", default="zh")
    p.add_argument("--engine", default="omnivoice")
    p.add_argument("--speed", type=float, default=1.0)
    p.set_defaults(func=cmd_voice_speak)

    p = sub.add_parser("voice", help="generate per-segment voice clips for a project")
    p.add_argument("--project", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_voice_stage)

    p = sub.add_parser("assemble", help="concat segments and mux the voice timeline")
    p.add_argument("--project", required=True)
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_assemble)

    p = sub.add_parser("run", help="run the full project pipeline (resume by existing files)")
    p.add_argument("--project", required=True)
    p.add_argument("--stages", default="", help="comma list: depth,h3,face,voice,assemble")
    p.add_argument("--force", action="store_true")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser(
        "h3-ref2va",
        help="MiniMax H3 single-character whitebox motion replication "
             "(Ref2VA native 6 steps default, no Turbo, C preset 736x1312, "
             "288x512 action-reference scale, 24fps; prefer front/back/face "
             "references when available)")
    add_ref2va_whitebox_arguments(p)
    p.set_defaults(func=cmd_h3_ref2va)

    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
