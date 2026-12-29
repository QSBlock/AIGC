---
name: h3-prompt-writing
description: Write MiniMax H3 video generation prompts for T2VA, I2VA, FL2VA, L2VA, and Ref2VA. Use when rewriting multimodal requests into H3 prompt structures, composing integrated_multimodal_description, overall_soundscape, and non_diegetic_music, aligning keyframes, or defining reference labels for images, videos, and audio.
compatibility: Portable to any agent that can read local files — no external API calls, MiniMax Hub tools, or proprietary runtime required. The agents/openai.yaml file only adds optional ChatGPT/Codex UI metadata; it does not restrict the skill to OpenAI agents.
---

# H3 Prompt Writing

## Workflow

1. Identify the input mode: T2VA, I2VA, FL2VA, L2VA, or full-reference Ref2VA.
2. For base text/keyframe modes, read `references/base-en.txt` and follow its final prompt structure.
3. For full-reference mode, read `references/ref-en.txt` and follow its six-section rewrite format.
4. Preserve the exact field names, section order, labels, and timing notation from the selected guide.

## Base Modes

- T2VA: build the full audiovisual timeline from text.
- I2VA: start from the first frame and develop forward from it.
- FL2VA: describe the continuous path between the first and last frames.
- L2VA: infer a plausible opening and converge to the supplied last frame.

Use `integrated_multimodal_description`, `overall_soundscape`, and `non_diegetic_music` in the order shown in `references/base-en.txt`.

## Full-Reference Mode

Ref2VA rewrites use `subject_definitions`, `summary`, `retention_analysis`, `detailed_description`, `overall_soundscape`, and `non_diegetic_music` in that order. Reference labels stay consistent across all sections.

> Prompt labels are one-based (`<Picture 1>`, `<Video 1>`). ComfyUI API wiring for `MiniMaxH3ReferenceToVideo` is separate: its `COMFY_AUTOGROW_V3` input keys are zero-based and flattened (`ref_images.ref_image_0`, `ref_videos.ref_video_0`). Keep prompt labels one-based even though node input keys start at 0.
>
> **Specific character gate (2026-12-28, mandatory):** before any H3/Ref2VA run, establish the character with local Qwen-Image-Edit as `fullbody → front/side/back three views → face close-up`, verify all four, then only build scenes. For the local single-character whitebox default (`pfw.py h3-ref2va`), wire the four references: `--front`, `--side`, `--back`, and `--stage <face close-up>`, giving `<Picture 1>` front, `<Picture 2>` side, `<Picture 3>` back, `<Picture 4>` face, plus `<Video 1>` for the whitebox clip. The older three-image `front → back → face` set is a historical compatibility mode without a side reference, not the new default. The full compatible order remains `front → side → back → stage → extras`; other legal counts (2–9) remain structurally valid, but do not treat them as sufficient character lock for new specific-character tasks. Prompt label bounds are checked against the wired images, so update labels when adding or removing references. If a cloud generation reports a copyright/policy failure, switch directly to this local MiniMax H3 route; do not retry the cloud model.

Read `references/ref-en.txt` for label rules, retention analysis, and complete examples.

## Output Rules

- Write rewrite sections in English; preserve dialogue, lyrics, and visible scene text in their original language.
- Describe each shot by composition, subjects, environment, actions, camera, sound, and the exact point where referenced content appears.
- Avoid plot summaries, unresolved reference labels, and timing that does not match the requested duration.
## Tips for Better Results
- Always match the total duration of the description to the requested video length (4–15 seconds).
- Keep reference labels consistent (e.g. `<Picture 1>`, `<Video 1>`, `<Audio 1>`) across every section.
- Prefer concrete visual and audio details over abstract words like "cinematic" or "beautiful".
- When using keyframes (I2VA / FL2VA / L2VA), clearly state how the first and/or last frame connects to the timeline.
