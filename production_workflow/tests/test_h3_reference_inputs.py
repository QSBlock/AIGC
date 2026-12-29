# -*- coding: utf-8 -*-
"""Offline regression tests for MiniMaxH3ReferenceToVideo API input wiring.

ComfyUI 0.45.6 exposes the node's ref_images/ref_videos groups as
COMFY_AUTOGROW_V3. API-format workflows must use flattened dotted keys with
zero-based suffixes. Prompt labels such as <Picture 1> remain one-based.
No ComfyUI server, model execution, or network access is used here.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AIGC_ROOT = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from pwlib.h3 import build_h3_workflow  # noqa: E402


# Minimal capture of the installed node's object_info schema (2026-12-27).
AUTOGROW_SCHEMA = {
    "ref_images": {
        "type": "COMFY_AUTOGROW_V3",
        "prefix": "ref_image_",
        "min": 0,
        "max": 9,
    },
    "ref_videos": {
        "type": "COMFY_AUTOGROW_V3",
        "prefix": "ref_video_",
        "min": 0,
        "max": 3,
    },
}
REFS = ["front.png", "side.png", "back.png", "stage.png"]
NINE_REFS = [f"ref_{i}.png" for i in range(1, 10)]
NINE_NODE_IDS = ["32", "33", "34", "35", "36", "37", "38", "39", "60"]
TEN_REFS = [f"ref_{i}.png" for i in range(1, 11)]


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class H3ReferenceInputTests(unittest.TestCase):
    maxDiff = None

    def assert_flat_autogrow_group(self, workflow: dict, node_id: str, group: str, expected_nodes: list[str]):
        """Assert the API node has flat keys and no silently-ignored nested dict."""
        node = workflow[node_id]
        inputs = node["inputs"]
        self.assertEqual(node["class_type"], "MiniMaxH3ReferenceToVideo")
        self.assertNotIn(group, inputs, f"nested {group!r} is silently dropped by ComfyUI")
        spec = AUTOGROW_SCHEMA[group]
        prefix = f"{group}.{spec['prefix']}"
        actual = sorted(k for k in inputs if k.startswith(f"{group}."))
        expected = [f"{prefix}{i}" for i in range(len(expected_nodes))]
        self.assertEqual(actual, expected, f"{group} keys must be contiguous and zero-based")
        self.assertLessEqual(len(expected_nodes) - 1, spec["max"] - 1)
        for i, source_node in enumerate(expected_nodes):
            self.assertEqual(inputs[f"{prefix}{i}"], [source_node, 0])

    def assert_valid_reference_sources(self, workflow: dict, node_id: str, refs: list[str], expected_nodes: list[str]):
        """Assert flat ref keys point to real LoadImage nodes and never to the consumer."""
        self.assert_flat_autogrow_group(workflow, node_id, "ref_images", expected_nodes)
        for key, value in workflow[node_id]["inputs"].items():
            if isinstance(value, list) and len(value) >= 2 and value[0] == node_id:
                self.fail(f"node {node_id}.{key} self-references node {node_id}")
        for i, (nid, name) in enumerate(zip(expected_nodes, refs)):
            self.assertIn(nid, workflow)
            self.assertNotEqual(nid, node_id)
            self.assertEqual(workflow[nid]["class_type"], "LoadImage")
            self.assertEqual(workflow[nid]["inputs"], {"image": name})
            self.assertEqual(workflow[node_id]["inputs"][f"ref_images.ref_image_{i}"], [nid, 0])

    def minimal_project(self) -> dict:
        return {
            "width": 768,
            "height": 1024,
            "fps": 24,
            "seed": 20261227,
            "h3": {
                "model": "minimax_h3_ref2va_pruned_w6a8.safetensors",
                "clip": "qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors",
                "video_vae": "minimax_h3_video_vae_int8_convrot.safetensors",
                "audio_vae": "minimax_h3_audio_vae_fp32.safetensors",
                "steps": 25,
                "cfg": 1.0,
                "sampler": "res_multistep",
                "scheduler": "simple",
                "shift_video": 12.0,
                "shift_audio": 3.0,
                "ref_image_size": "match",
                "mode": "ref_guide",
                "use_keyframe_guides": True,
                "extra_loras": [],
                "negative_prompt": "",
            },
            "character": {"extra_loras": []},
        }

    def test_pwlib_ref_guide_uses_zero_based_flat_keys_and_keeps_guides(self):
        project = self.minimal_project()
        segment = {
            "id": "s01",
            "frames": 124,
            "prompt": "Follow <Picture 1> to <Picture 4> and <Video 1>.",
            "seed": 20261227,
        }
        wf = build_h3_workflow(
            project, segment,
            first_image="first.png", last_image="last.png", depth_video=None,
            ref_images=REFS, output_prefix="test_h3",
        )
        self.assert_flat_autogrow_group(wf, "40", "ref_images", ["32", "33", "34", "35"])
        self.assertNotIn("ref_videos", wf["40"]["inputs"])
        self.assertEqual(wf["40"]["inputs"]["prompt"], segment["prompt"])
        self.assertEqual(wf["41"]["class_type"], "MiniMaxH3AddGuide")
        self.assertEqual(wf["41"]["inputs"]["positive"], ["40", 0])
        self.assertEqual(wf["41"]["inputs"]["latent"], ["40", 1])
        self.assertEqual(wf["42"]["inputs"]["positive"], ["41", 0])
        self.assertEqual(wf["42"]["inputs"]["frame_idx"], -1)
        self.assertEqual(wf["50"]["inputs"]["positive"], ["42", 0])
        self.assertEqual(wf["50"]["inputs"]["steps"], 25)

    def test_pwlib_depth_path_keeps_controlnet_and_guide_wiring(self):
        project = self.minimal_project()
        project["h3"]["controlnet"] = "controlnet.safetensors"
        segment = {"id": "s02", "frames": 90, "prompt": "Use <Picture 1> and depth.", "seed": 7}
        wf = build_h3_workflow(
            project, segment,
            first_image="first.png", last_image=None, depth_video="depth.mp4",
            ref_images=REFS[:2], output_prefix="test_depth",
        )
        self.assert_flat_autogrow_group(wf, "40", "ref_images", ["32", "33"])
        self.assertEqual(wf["24"]["class_type"], "MiniMaxH3FunControlNetApply")
        self.assertEqual(wf["24"]["inputs"]["control_video"], ["23", 0])
        self.assertEqual(wf["24"]["inputs"]["model"], ["20", 0])
        self.assertEqual(wf["50"]["inputs"]["model"], ["24", 0])
        self.assertEqual(wf["41"]["inputs"]["positive"], ["40", 0])
        self.assertEqual(wf["41"]["inputs"]["latent"], ["40", 1])

    def test_pwlib_zero_refs_adds_no_shadowed_group(self):
        project = self.minimal_project()
        segment = {"id": "s03", "frames": 90, "prompt": "Text only.", "seed": 9}
        wf = build_h3_workflow(
            project, segment,
            first_image="first.png", last_image=None, depth_video=None,
            ref_images=[], output_prefix="test_no_refs",
        )
        self.assertNotIn("ref_images", wf["40"]["inputs"])
        self.assertNotIn("ref_images.ref_image_0", wf["40"]["inputs"])

    def test_pwlib_nine_refs_use_free_id_and_no_self_loop(self):
        project = self.minimal_project()
        segment = {"id": "s04", "frames": 90, "prompt": "Use <Picture 1> through <Picture 9>.", "seed": 10}
        wf = build_h3_workflow(
            project, segment,
            first_image="first.png", last_image="last.png", depth_video=None,
            ref_images=NINE_REFS, output_prefix="test_nine_refs",
        )
        self.assert_valid_reference_sources(wf, "40", NINE_REFS, NINE_NODE_IDS)
        self.assertEqual(wf["60"]["class_type"], "LoadImage")
        self.assertEqual(wf["40"]["inputs"]["ref_images.ref_image_8"], ["60", 0])

    def test_pwlib_ten_refs_are_rejected(self):
        project = self.minimal_project()
        segment = {"id": "s05", "frames": 90, "prompt": "Ten references.", "seed": 11}
        with self.assertRaisesRegex(ValueError, r"at most 9"):
            build_h3_workflow(
                project, segment,
                first_image="first.png", last_image=None, depth_video=None,
                ref_images=TEN_REFS, output_prefix="test_ten_refs",
            )

    def test_whitebox_runners_accept_nine_refs_without_self_loop(self):
        cases = [
            ("previz_nine", AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_01" / "run_h3_previz.py"),
            ("ref2va_nine", AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_ref2va_01" / "run_h3_ref2va.py"),
        ]
        for label, path in cases:
            with self.subTest(runner=label):
                module = load_module(label, path)
                wf = module.build_workflow("Use <Picture 1> through <Picture 9> and <Video 1>.",
                                           NINE_REFS, "whitebox.mp4", "prefix_test")
                self.assert_valid_reference_sources(wf, "40", NINE_REFS, NINE_NODE_IDS)
                self.assert_flat_autogrow_group(wf, "40", "ref_videos", ["26"])
                self.assertEqual(wf["60"]["class_type"], "LoadImage")
                self.assertEqual(wf["40"]["inputs"]["ref_images.ref_image_8"], ["60", 0])

    def test_whitebox_runners_reject_ten_refs(self):
        cases = [
            ("previz_ten", AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_01" / "run_h3_previz.py"),
            ("ref2va_ten", AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_ref2va_01" / "run_h3_ref2va.py"),
        ]
        for label, path in cases:
            with self.subTest(runner=label):
                module = load_module(label, path)
                with self.assertRaisesRegex(ValueError, r"at most 9"):
                    module.build_workflow("Ten references.", TEN_REFS, "whitebox.mp4", "prefix_test")

    def test_previz_runner_uses_flat_image_and_video_keys_with_same_sampling(self):
        module = load_module("run_h3_previz", AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_01" / "run_h3_previz.py")
        prompt = "Use <Picture 1> through <Picture 4> and <Video 1>."
        wf = module.build_workflow(prompt, REFS, "whitebox.mp4", "prefix_test")
        self.assert_flat_autogrow_group(wf, "40", "ref_images", ["32", "33", "34", "35"])
        self.assert_flat_autogrow_group(wf, "40", "ref_videos", ["26"])
        self.assertEqual(wf["40"]["inputs"]["prompt"], prompt)
        self.assertEqual(wf["1"]["inputs"]["unet_name"], "minimax_h3_fl2va_pruned_w6a8.safetensors")
        sample = wf["50"]["inputs"]
        self.assertEqual(
            {k: sample[k] for k in ("seed", "steps", "cfg", "sampler_name", "scheduler")},
            {"seed": 20261226, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple"},
        )
        self.assertEqual((wf["40"]["inputs"]["width"], wf["40"]["inputs"]["height"], wf["40"]["inputs"]["length"]),
                         (576, 768, 345))

    def test_ref2va_runner_uses_flat_keys_with_same_sampling(self):
        module = load_module("run_h3_ref2va", AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_ref2va_01" / "run_h3_ref2va.py")
        prompt = "Use <Picture 1> through <Picture 4> and <Video 1>."
        wf = module.build_workflow(prompt, REFS, "whitebox.mp4", "prefix_test")
        self.assert_flat_autogrow_group(wf, "40", "ref_images", ["32", "33", "34", "35"])
        self.assert_flat_autogrow_group(wf, "40", "ref_videos", ["26"])
        self.assertEqual(wf["40"]["inputs"]["prompt"], prompt)
        self.assertEqual(wf["1"]["inputs"]["unet_name"], "minimax_h3_ref2va_pruned_w6a8.safetensors")
        self.assertNotIn("100", wf)  # no turbo LoRA in the 25-step Ref2VA A/B
        sample = wf["50"]["inputs"]
        self.assertEqual(
            {k: sample[k] for k in ("seed", "steps", "cfg", "sampler_name", "scheduler")},
            {"seed": 20261227, "steps": 25, "cfg": 1.0, "sampler_name": "res_multistep", "scheduler": "simple"},
        )
        self.assertEqual((wf["40"]["inputs"]["width"], wf["40"]["inputs"]["height"], wf["40"]["inputs"]["length"]),
                         (768, 1024, 124))

    def test_dance_submit_import_is_offline_and_uses_flat_image_key(self):
        module = load_module("h3_dance_submit", AIGC_ROOT / "workflows" / "video" / "h3" / "h3_dance_submit.py")
        wf = module.workflow
        self.assert_flat_autogrow_group(wf, "6", "ref_images", ["30"])
        self.assertNotIn("ref_videos", wf["6"]["inputs"])
        sample = wf["9"]["inputs"]
        self.assertEqual(
            {k: sample[k] for k in ("seed", "steps", "cfg", "sampler_name", "scheduler")},
            {"seed": 20261220, "steps": 8, "cfg": 1.0, "sampler_name": "euler", "scheduler": "simple"},
        )

    def test_prompt_labels_remain_one_based(self):
        prompts = [
            AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_01" / "prompt.txt",
            AIGC_ROOT / "workflows" / "video" / "h3" / "previz_h3_ref2va_01" / "prompt.txt",
        ]
        for path in prompts:
            text = path.read_text(encoding="utf-8")
            self.assertIn("<Picture 1>", text)
            self.assertIn("<Video 1>", text)
            self.assertNotIn("<Picture 0>", text)
            self.assertNotIn("<Video 0>", text)


if __name__ == "__main__":
    unittest.main()

