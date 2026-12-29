# -*- coding: utf-8 -*-
"""Offline tests for the MiniMax H3 Ref2VA single-character whitebox C default.

Covers the optimized C default (E wiring, native 6 steps, 736x1312 output,
288x512 pre-scale), explicit step 8 E fallback plus 15/25 overrides, legacy
N6/E compatibility through explicit overrides, reference ordering/limits,
pre-ReferenceToVideo ImageScale wiring, prompt-label bounds, and video checks.
No ComfyUI server, model execution, upload, or generation is used.
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pwlib.h3_ref2va import (  # noqa: E402
    H3_REF2VA_SINGLE_CHARACTER_WHITEBOX_DEFAULTS as DEFAULTS,
    PRESET_ID,
    add_ref2va_whitebox_arguments,
    build_ref2va_whitebox_workflow,
    reference_frame_size,
    run_ref2va_whitebox,
    validate_prompt_labels,
    validate_whitebox_video,
)

EVIDENCE_DIR = Path(__file__).resolve().parents[2] / "workflows" / "video" / "h3" / "benchmarks"
BENCH_DIR = EVIDENCE_DIR
PROMPT = (
    "subject_definitions:\n<Picture 1> is the character; <Picture 2> is the stage.\n"
    "summary: Follow <Video 1>.\n"
)
DEFAULT_NODE_IDS = {"32", "35"}


class H3Ref2VAWhiteboxTests(unittest.TestCase):
    maxDiff = None

    def build(self, **overrides):
        params = dict(
            prompt=overrides.pop("prompt", PROMPT),
            front_image="front.png",
            stage_image="stage.png",
            ref_video="whitebox.mp4",
            output_prefix="test_prefix",
        )
        params.update(overrides)
        return build_ref2va_whitebox_workflow(**params)

    def test_default_preset_values_are_c_and_native_no_turbo(self):
        self.assertEqual(PRESET_ID, "h3_ref2va_single_character_whitebox_c")
        self.assertEqual(DEFAULTS["width"], 736)
        self.assertEqual(DEFAULTS["height"], 1312)
        self.assertEqual(DEFAULTS["fps"], 24.0)
        self.assertEqual(DEFAULTS["frames"], 124)
        self.assertEqual(DEFAULTS["seed"], 20261227)
        self.assertEqual(DEFAULTS["steps"], 6)
        self.assertEqual(DEFAULTS["cfg"], 1.0)
        self.assertEqual(DEFAULTS["sampler"], "res_multistep")
        self.assertEqual(DEFAULTS["scheduler"], "simple")
        self.assertEqual(DEFAULTS["shift_video"], 12.0)
        self.assertEqual(DEFAULTS["shift_audio"], 3.0)
        self.assertEqual(DEFAULTS["ref_short_edge"], 288)
        self.assertEqual(DEFAULTS["ref_image_size"], "match")
        self.assertEqual(DEFAULTS["negative_prompt"], "")
        self.assertEqual(DEFAULTS["model"], "minimax_h3_ref2va_pruned_w6a8.safetensors")
        self.assertFalse(any("turbo" in key.lower() for key in DEFAULTS))

    def test_default_c_workflow_keeps_e_wiring_flat_refs_and_no_lora(self):
        wf = self.build()
        self.assertFalse(any(node["class_type"] == "LoraLoader" for node in wf.values()))
        self.assertNotIn("MiniMaxH3FunControlNetApply",
                         {node["class_type"] for node in wf.values()})
        self.assertNotIn("MiniMaxH3AddGuide", {node["class_type"] for node in wf.values()})
        self.assertEqual(len(wf), 16)

        self.assertEqual(wf["1"]["inputs"]["unet_name"],
                         "minimax_h3_ref2va_pruned_w6a8.safetensors")
        self.assertEqual(wf["20"]["inputs"], {
            "model": ["1", 0], "shift_video": 12.0, "shift_audio": 3.0,
        })
        self.assertEqual(wf["25"]["inputs"], {"file": "whitebox.mp4"})
        self.assertEqual(wf["26"]["inputs"], {"video": ["25", 0]})
        self.assertEqual(wf["27"], {
            "class_type": "ImageScale",
            "inputs": {
                "image": ["26", 0], "upscale_method": "area",
                "width": 288, "height": 512, "crop": "disabled",
            },
        })

        ref = wf["40"]["inputs"]
        self.assertEqual(wf["40"]["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertNotIn("ref_images", ref)
        self.assertNotIn("ref_videos", ref)
        self.assertEqual(ref["ref_images.ref_image_0"], ["32", 0])
        self.assertEqual(ref["ref_images.ref_image_1"], ["35", 0])
        self.assertEqual(sorted(k for k in ref if k.startswith("ref_images.")),
                         ["ref_images.ref_image_0", "ref_images.ref_image_1"])
        self.assertEqual(ref["ref_videos.ref_video_0"], ["27", 0])
        self.assertEqual(wf["32"], {"class_type": "LoadImage", "inputs": {"image": "front.png"}})
        self.assertEqual(wf["35"], {"class_type": "LoadImage", "inputs": {"image": "stage.png"}})
        self.assertEqual(ref["prompt"], PROMPT)
        self.assertEqual((ref["width"], ref["height"], ref["length"]), (736, 1312, 124))
        self.assertEqual(ref["ref_image_size"], "match")
        self.assertNotIn("40", {v[0] for v in ref.values() if isinstance(v, list)})

        self.assertEqual(wf["43"]["inputs"], {"text": "", "clip": ["2", 0]})
        sample = wf["50"]["inputs"]
        self.assertEqual(sample["seed"], 20261227)
        self.assertEqual(sample["steps"], 6)
        self.assertEqual(sample["cfg"], 1.0)
        self.assertEqual(sample["sampler_name"], "res_multistep")
        self.assertEqual(sample["scheduler"], "simple")
        self.assertEqual(sample["denoise"], 1.0)
        self.assertEqual(sample["model"], ["20", 0])
        self.assertEqual(sample["positive"], ["40", 0])
        self.assertEqual(sample["negative"], ["43", 0])
        self.assertEqual(sample["latent_image"], ["40", 1])
        self.assertEqual(wf["53"]["inputs"], {"images": ["51", 0], "fps": 24.0})
        self.assertEqual(wf["54"]["inputs"], {
            "video": ["53", 0], "filename_prefix": "test_prefix", "format": "auto",
        })
        self.assertEqual(DEFAULT_NODE_IDS, {"32", "35"})

    def test_default_c_matches_measured_c_graph_exactly(self):
        path = BENCH_DIR / "C" / "workflow.json"
        if not path.exists():
            self.skipTest(f"missing C evidence file: {path}")
        evidence = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(evidence["50"]["inputs"]["steps"], 6)
        ref = evidence["40"]["inputs"]
        names = [evidence[ref[f"ref_images.ref_image_{i}"][0]]["inputs"]["image"]
                 for i in range(3)]
        scale_node = evidence[ref["ref_videos.ref_video_0"][0]]
        components_node = evidence[scale_node["inputs"]["image"][0]]
        video_name = evidence[components_node["inputs"]["video"][0]]["inputs"]["file"]
        built = self.build(
            prompt=ref["prompt"], front_image=names[0], back_image=names[1],
            stage_image=names[2], ref_video=video_name,
            output_prefix=evidence["54"]["inputs"]["filename_prefix"],
            frames=ref["length"],
        )
        self.assertEqual(built, evidence, "default C graph differs from measured C workflow")

    def test_legacy_n6_and_e_graphs_match_with_explicit_overrides(self):
        self.assertTrue(EVIDENCE_DIR.is_dir(), f"missing evidence dir: {EVIDENCE_DIR}")
        cases = (
            ("H3_N6_turn.json", None),
            ("h3_opt_E.json", 8),
            ("H3_E_turn.json", 8),
        )
        for name, expected_steps in cases:
            path = EVIDENCE_DIR / name
            if not path.exists():
                self.skipTest(f"missing evidence file: {path}")
            evidence = json.loads(path.read_text(encoding="utf-8"))
            self.assertEqual(evidence["50"]["inputs"]["steps"],
                             6 if expected_steps is None else expected_steps)
            ref = evidence["40"]["inputs"]
            front_name = evidence[ref["ref_images.ref_image_0"][0]]["inputs"]["image"]
            stage_name = evidence[ref["ref_images.ref_image_1"][0]]["inputs"]["image"]
            scale_node = evidence[ref["ref_videos.ref_video_0"][0]]
            components_node = evidence[scale_node["inputs"]["image"][0]]
            video_name = evidence[components_node["inputs"]["video"][0]]["inputs"]["file"]
            kwargs = {"width": 768, "height": 1024, "ref_short_edge": 384}
            if expected_steps is not None:
                kwargs["steps"] = expected_steps
            built = self.build(
                prompt=ref["prompt"], front_image=front_name, stage_image=stage_name,
                ref_video=video_name,
                output_prefix=evidence["54"]["inputs"]["filename_prefix"],
                **kwargs,
            )
            label = "legacy N6" if expected_steps is None else f"legacy E steps={expected_steps}"
            self.assertEqual(built, evidence, f"{label} graph differs from {name}")

    def test_full_runner_segments_follow_c_defaults_without_stale_scale_metadata(self):
        script = (Path(__file__).resolve().parents[2] / "workflows" / "video" / "h3" / "long-video" /
                  "run_full_ref2va.py")
        if not script.exists():
            self.skipTest(f"missing project runner: {script}")
        import runpy
        namespace = runpy.run_path(str(script))
        self.assertEqual(
            (namespace["WIDTH"], namespace["HEIGHT"], namespace["FPS"],
             namespace["STEPS"], namespace["SEED"], namespace["REF_SHORT_EDGE"],
             namespace["REF_WIDTH"], namespace["REF_HEIGHT"]),
            (736, 1312, 24.0, 6, 20261227, 288, 288, 512),
        )
        prompt = "<Picture 1> <Picture 2> <Picture 3> <Video 1>"
        for spec in namespace["SEGMENTS"]:
            wf = namespace["build_segment_workflow"](
                spec, prompt, "front", "back", "face", "video.mp4",
                "prefix", "anchor.png" if spec["anchor"] else None,
            )
            ref = wf["40"]["inputs"]
            scale = wf["27"]["inputs"]
            sample = wf["50"]["inputs"]
            self.assertEqual((ref["width"], ref["height"], ref["length"]),
                             (736, 1312, spec["frames"]))
            self.assertEqual(
                (scale["width"], scale["height"], scale["upscale_method"], scale["crop"]),
                (288, 512, "area", "disabled"),
            )
            self.assertEqual(
                [wf[ref[f"ref_images.ref_image_{i}"][0]]["inputs"]["image"] for i in range(3)],
                ["front", "back", "face"],
            )
            self.assertEqual((sample["steps"], sample["cfg"], sample["sampler_name"],
                              sample["scheduler"]), (6, 1.0, "res_multistep", "simple"))
            self.assertEqual("42" in wf, bool(spec["anchor"]))

    def test_reference_frame_size_exact_when_possible_and_no_crop(self):
        self.assertEqual(reference_frame_size(736, 1312), (288, 512))
        self.assertEqual(reference_frame_size(736, 1312, 384), (384, 672))
        self.assertEqual(reference_frame_size(768, 1024, 384), (384, 512))
        self.assertEqual(reference_frame_size(576, 1024), (288, 512))
        self.assertEqual(reference_frame_size(1024, 576), (512, 288))
        self.assertEqual(reference_frame_size(1024, 1024), (288, 288))
        rw, rh = reference_frame_size(736, 1312)
        self.assertEqual((rw, rh), (288, 512))
        self.assertEqual((rw % 32, rh % 32), (0, 0))
        self.assertLess(max(rw, rh), max(736, 1312))
        self.assertLess(abs((rw / rh) / (736 / 1312) - 1.0), 0.03)
        scale = self.build()["27"]["inputs"]
        self.assertEqual(scale["crop"], "disabled")
        self.assertEqual(scale["upscale_method"], "area")
        self.assertEqual((scale["width"], scale["height"]), (288, 512))

    def test_prompt_labels_must_point_to_wired_references(self):
        self.assertIsNone(validate_prompt_labels(PROMPT, 2, 1))
        for text in ("Use <Picture 3>.", "Use <Picture 0>.", "Use <Video 2>."):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    self.build(prompt=text)
        with self.assertRaises(ValueError):
            validate_prompt_labels(" ", 2, 1)

    def test_explicit_steps_8_15_25_remain_available_without_turbo(self):
        for steps in (8, 15, 25):
            with self.subTest(steps=steps):
                wf = self.build(steps=steps)
                self.assertEqual(wf["50"]["inputs"]["steps"], steps)
                self.assertEqual(wf["20"]["inputs"]["model"], ["1", 0])
                self.assertFalse(any(node["class_type"] == "LoraLoader"
                                     for node in wf.values()))

    def test_explicit_output_and_sampling_overrides_are_preserved(self):
        wf = self.build(
            width=576, height=1024, fps=30.0, frames=107, seed=123,
            steps=15, cfg=1.25, sampler="euler", scheduler="karras",
            shift_video=10.5, shift_audio=2.5, ref_short_edge=256,
            ref_image_size="max", negative_prompt="negative words",
        )
        ref = wf["40"]["inputs"]
        self.assertEqual((ref["width"], ref["height"], ref["length"]), (576, 1024, 107))
        self.assertEqual(ref["ref_image_size"], "max")
        scale = wf["27"]["inputs"]
        self.assertEqual((scale["width"], scale["height"]), (256, 448))
        self.assertEqual(scale["crop"], "disabled")
        sample = wf["50"]["inputs"]
        self.assertEqual(
            {k: sample[k] for k in ("seed", "steps", "cfg", "sampler_name", "scheduler")},
            {"seed": 123, "steps": 15, "cfg": 1.25,
             "sampler_name": "euler", "scheduler": "karras"},
        )
        self.assertEqual(wf["20"]["inputs"]["shift_video"], 10.5)
        self.assertEqual(wf["20"]["inputs"]["shift_audio"], 2.5)
        self.assertEqual(wf["43"]["inputs"]["text"], "negative words")
        self.assertEqual(wf["53"]["inputs"]["fps"], 30.0)

    def test_preferred_front_back_face_three_image_set_uses_32_34_35(self):
        wf = self.build(
            prompt="Use <Picture 1> through <Picture 3> and <Video 1>.",
            back_image="back.png", stage_image="face.png",
        )
        ref = wf["40"]["inputs"]
        for i, (nid, name) in enumerate((("32", "front.png"), ("34", "back.png"),
                                         ("35", "face.png"))):
            self.assertEqual(ref[f"ref_images.ref_image_{i}"], [nid, 0])
            self.assertEqual(wf[nid], {"class_type": "LoadImage", "inputs": {"image": name}})
        self.assertEqual(sorted(k for k in ref if k.startswith("ref_images.")),
                         [f"ref_images.ref_image_{i}" for i in range(3)])
        self.assertNotIn("33", wf)

    def test_optional_side_back_refs_use_front_side_back_stage_order(self):
        wf = self.build(
            prompt="Use <Picture 1> through <Picture 4> and <Video 1>.",
            side_image="side.png", back_image="back.png",
        )
        ref = wf["40"]["inputs"]
        for i, (nid, name) in enumerate((("32", "front.png"), ("33", "side.png"),
                                         ("34", "back.png"), ("35", "stage.png"))):
            self.assertEqual(ref[f"ref_images.ref_image_{i}"], [nid, 0])
            self.assertEqual(wf[nid], {"class_type": "LoadImage", "inputs": {"image": name}})
        self.assertEqual(sorted(k for k in ref if k.startswith("ref_images.")),
                         [f"ref_images.ref_image_{i}" for i in range(4)])

    def test_side_only_keeps_stage_id_and_contiguous_zero_based_keys(self):
        wf = self.build(
            prompt="Use <Picture 1> through <Picture 3> and <Video 1>.",
            side_image="side.png",
        )
        ref = wf["40"]["inputs"]
        self.assertEqual(ref["ref_images.ref_image_0"], ["32", 0])
        self.assertEqual(ref["ref_images.ref_image_1"], ["33", 0])
        self.assertEqual(ref["ref_images.ref_image_2"], ["35", 0])
        self.assertEqual(wf["33"]["inputs"]["image"], "side.png")
        self.assertEqual(wf["35"]["inputs"]["image"], "stage.png")
        self.assertNotIn("34", wf)

    def test_nine_refs_use_free_id_60_without_self_loop_and_ten_are_rejected(self):
        extras5 = [f"extra_{i}.png" for i in range(1, 6)]
        wf = self.build(
            prompt="Use <Picture 1> through <Picture 9> and <Video 1>.",
            side_image="side.png", back_image="back.png", extra_ref_images=extras5,
        )
        ref = wf["40"]["inputs"]
        ids = ["32", "33", "34", "35", "36", "37", "38", "39", "60"]
        self.assertEqual(sorted(k for k in ref if k.startswith("ref_images.")),
                         [f"ref_images.ref_image_{i}" for i in range(9)])
        for i, nid in enumerate(ids):
            self.assertEqual(ref[f"ref_images.ref_image_{i}"], [nid, 0])
            self.assertEqual(wf[nid]["class_type"], "LoadImage")
            self.assertNotEqual(nid, "40")
        for value in ref.values():
            if isinstance(value, list) and len(value) >= 2:
                self.assertNotEqual(value[0], "40")
        with self.assertRaisesRegex(ValueError, r"at most 9"):
            self.build(
                prompt="Use <Picture 1> through <Picture 10> and <Video 1>.",
                side_image="side.png", back_image="back.png",
                extra_ref_images=extras5 + ["extra_6.png"],
            )

    def test_invalid_dimensions_frames_and_short_edge_are_rejected(self):
        with self.assertRaisesRegex(ValueError, r"multiples of 32"):
            self.build(width=768, height=1000)
        with self.assertRaisesRegex(ValueError, r"17k\+5"):
            self.build(frames=120)
        with self.assertRaisesRegex(ValueError, r"smaller than the output short edge"):
            self.build(ref_short_edge=1024)
        with self.assertRaisesRegex(ValueError, r"at most 9"):
            self.build(side_image="s.png", back_image="b.png",
                       extra_ref_images=[f"e{i}.png" for i in range(6)])

    def test_cli_parser_defaults_and_overrides_match_preset(self):
        parser = argparse.ArgumentParser()
        add_ref2va_whitebox_arguments(parser)
        base = ["--prompt-file", "prompt.txt", "--front", "front.png",
                "--stage", "stage.png", "--video", "whitebox.mp4", "--out-dir", "out"]
        ns = parser.parse_args(base)
        for name in ("width", "height", "fps", "frames", "seed", "steps", "cfg",
                     "sampler", "scheduler", "shift_video", "shift_audio",
                     "ref_short_edge", "ref_image_size", "negative_prompt"):
            self.assertEqual(getattr(ns, name), DEFAULTS[name], name)
        self.assertEqual(ns.side, "")
        self.assertEqual(ns.back, "")
        self.assertEqual(ns.extra_ref, [])
        self.assertEqual(parser.parse_args(base + ["--steps", "8"]).steps, 8)
        self.assertEqual(parser.parse_args(base + ["--steps", "15"]).steps, 15)

        ns = parser.parse_args(base + [
            "--width", "576", "--height", "1024", "--fps", "30", "--frames", "107",
            "--seed", "123", "--steps", "25", "--cfg", "1.25", "--sampler", "euler",
            "--scheduler", "karras", "--shift-video", "10.5", "--shift-audio", "2.5",
            "--ref-short-edge", "256", "--ref-image-size", "max",
            "--negative-prompt", "neg", "--side", "side.png", "--back", "back.png",
            "--extra-ref", "e1.png", "--extra-ref", "e2.png",
        ])
        self.assertEqual(
            (ns.width, ns.height, ns.fps, ns.frames, ns.seed, ns.steps, ns.cfg,
             ns.sampler, ns.scheduler, ns.shift_video, ns.shift_audio,
             ns.ref_short_edge, ns.ref_image_size, ns.negative_prompt),
            (576, 1024, 30.0, 107, 123, 25, 1.25, "euler", "karras", 10.5, 2.5,
             256, "max", "neg"),
        )
        self.assertEqual((ns.side, ns.back, ns.extra_ref),
                         ("side.png", "back.png", ["e1.png", "e2.png"]))

    def test_whitebox_video_validation_rejects_mismatches(self):
        good = {"width": 768, "height": 1024, "fps": 24.0, "frames": 124}
        with patch("pwlib.h3_ref2va.ffprobe_video", return_value=good):
            self.assertEqual(validate_whitebox_video(
                "whitebox.mp4", width=768, height=1024, frames=124, fps=24.0), good)
        bad_cases = [
            ({**good, "frames": 107}, r"frames"),
            ({**good, "fps": 30.0}, r"fps"),
            ({**good, "width": 576, "height": 1024}, r"aspect"),
        ]
        for info, pattern in bad_cases:
            with self.subTest(info=info):
                with patch("pwlib.h3_ref2va.ffprobe_video", return_value=info):
                    with self.assertRaisesRegex(ValueError, pattern):
                        validate_whitebox_video(
                            "whitebox.mp4", width=768, height=1024, frames=124, fps=24.0)

    def test_run_entrypoint_refuses_to_overwrite_existing_artifacts(self):
        with tempfile.TemporaryDirectory() as td:
            (Path(td) / "workflow.json").write_text("{}", encoding="utf-8")
            with self.assertRaises(FileExistsError):
                run_ref2va_whitebox(
                    prompt=PROMPT, front="front.png", stage="stage.png",
                    video="whitebox.mp4", out_dir=td,
                )


if __name__ == "__main__":
    unittest.main()


