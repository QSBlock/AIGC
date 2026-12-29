"""ComfyUI nodes for Cloud Seedance / Seedream / Seed Audio APIs."""
from __future__ import annotations

import io as _io
import time
import uuid
from pathlib import Path

from comfy_api.latest import ComfyExtension, Input, InputImpl, io, ui

try:
    from .seed_api import (
        AUDIO_MODEL,
        DEFAULT_VIDEO_MODEL,
        SEEDREAM_MODEL,
        SEEDREAM_SIZE_OPTIONS,
        VIDEO_MODEL_OPTIONS,
        VIDEO_MODELS,
        VIDEO_RATIO_OPTIONS,
        VIDEO_RESOLUTION_OPTIONS,
        build_video_content,
        download_file,
        generate_seed_audio,
        generate_seedream,
        get_api_key,
        load_waveform,
        normalize_resolution,
        submit_video_task,
        wait_video_task,
    )
except ImportError:  # loaded as a top-level module
    from seed_api import (  # type: ignore
        AUDIO_MODEL,
        DEFAULT_VIDEO_MODEL,
        SEEDREAM_MODEL,
        SEEDREAM_SIZE_OPTIONS,
        VIDEO_MODEL_OPTIONS,
        VIDEO_MODELS,
        VIDEO_RATIO_OPTIONS,
        VIDEO_RESOLUTION_OPTIONS,
        build_video_content,
        download_file,
        generate_seed_audio,
        generate_seedream,
        get_api_key,
        load_waveform,
        normalize_resolution,
        submit_video_task,
        wait_video_task,
    )

import folder_paths

OUTPUT_SUBFOLDER = "seed_cloud"


def _output_dir() -> Path:
    path = Path(folder_paths.get_output_directory()) / OUTPUT_SUBFOLDER
    path.mkdir(parents=True, exist_ok=True)
    return path


class SeedAPISeedanceVideo(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SeedAPISeedanceVideo",
            display_name="SeedAPI Seedance 视频",
            category="seed_cloud",
            description=(
                "调用云端网关的 Seedance 异步视频接口：提交任务、轮询状态、下载 mp4 到 output/seed_cloud。"
                "相同输入命中 ComfyUI 缓存不会重新计费；改「重跑标记」会重新提交新任务（再次计费）。"
            ),
            is_output_node=True,
            inputs=[
                io.String.Input("prompt", display_name="提示词", multiline=True, default=""),
                io.Combo.Input(
                    "model",
                    display_name="模型",
                    options=VIDEO_MODEL_OPTIONS,
                    default=DEFAULT_VIDEO_MODEL,
                ),
                io.Int.Input("duration", display_name="时长(秒)", default=4, min=4, max=30, step=1),
                io.Combo.Input(
                    "resolution",
                    display_name="分辨率",
                    options=VIDEO_RESOLUTION_OPTIONS,
                    default="480p",
                ),
                io.Combo.Input(
                    "ratio",
                    display_name="画幅比例",
                    options=VIDEO_RATIO_OPTIONS,
                    default="9:16",
                ),
                io.Boolean.Input("generate_audio", display_name="生成音频", default=True),
                io.Boolean.Input("watermark", display_name="水印", default=False),
                io.Image.Input(
                    "first_frame",
                    display_name="首帧图(IMAGE)",
                    optional=True,
                    tooltip="由 ComfyUI 的 IMAGE 输入，会转成 JPEG Base64 内联到请求",
                ),
                io.String.Input(
                    "first_frame_url",
                    display_name="首帧图 URL",
                    default="",
                    optional=True,
                    tooltip="HTTPS 直链；与首帧图 IMAGE 二选一",
                ),
                io.String.Input(
                    "last_frame_url",
                    display_name="尾帧图 URL",
                    default="",
                    optional=True,
                ),
                io.String.Input(
                    "reference_image_urls",
                    display_name="参考图 URL(每行一个)",
                    multiline=True,
                    default="",
                    optional=True,
                ),
                io.String.Input(
                    "reference_video_urls",
                    display_name="参考视频 URL(每行一个)",
                    multiline=True,
                    default="",
                    optional=True,
                ),
                io.String.Input(
                    "reference_audio_urls",
                    display_name="参考音频 URL(每行一个)",
                    multiline=True,
                    default="",
                    optional=True,
                ),
                io.Float.Input(
                    "poll_interval",
                    display_name="轮询间隔(秒)",
                    default=3.0,
                    min=1.0,
                    max=60.0,
                    step=0.5,
                ),
                io.Int.Input(
                    "timeout",
                    display_name="最长等待(秒)",
                    default=1800,
                    min=60,
                    max=7200,
                    step=10,
                ),
                io.Int.Input(
                    "rerun_tag",
                    display_name="重跑标记",
                    default=0,
                    min=0,
                    max=2147483647,
                    step=1,
                    tooltip="相同输入会命中缓存；改这个值强制重新提交（会再次扣费）",
                ),
            ],
            outputs=[
                io.Video.Output(display_name="视频"),
                io.String.Output(display_name="任务ID"),
                io.String.Output(display_name="本地文件"),
            ],
        )

    @classmethod
    def execute(
        cls,
        prompt,
        model,
        duration,
        resolution,
        ratio,
        generate_audio,
        watermark,
        first_frame=None,
        first_frame_url="",
        last_frame_url="",
        reference_image_urls="",
        reference_video_urls="",
        reference_audio_urls="",
        poll_interval=3.0,
        timeout=1800,
        rerun_tag=0,
    ) -> io.NodeOutput:
        if model not in VIDEO_MODELS:
            raise ValueError(f"未知模型：{model}")
        spec = VIDEO_MODELS[model]
        duration = int(duration)
        if not (4 <= duration <= spec["max_duration"]):
            raise ValueError(
                f"模型 {model} 时长必须在 4–{spec['max_duration']} 秒之间（收到 {duration}）"
            )
        if first_frame is not None and str(first_frame_url).strip():
            raise ValueError("首帧图 IMAGE 和首帧图 URL 只能填一个")

        content = build_video_content(
            prompt or "",
            first_frame_image=first_frame,
            first_frame_url=first_frame_url or "",
            last_frame_url=last_frame_url or "",
            reference_image_urls=reference_image_urls or "",
            reference_video_urls=reference_video_urls or "",
            reference_audio_urls=reference_audio_urls or "",
        )
        body = {
            "model": model,
            "content": content,
            "duration": duration,
            "resolution": normalize_resolution(model, resolution),
            "ratio": ratio,
            "generate_audio": bool(generate_audio),
            "watermark": bool(watermark),
        }

        key = get_api_key()
        task_id = submit_video_task(key, body)
        video_url, _task = wait_video_task(key, task_id, float(poll_interval), float(timeout))

        filename = f"seedance_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.mp4"
        dest = _output_dir() / filename
        try:
            download_file(video_url, dest)
        except Exception as exc:
            raise RuntimeError(
                f"任务 {task_id} 已生成但下载失败：{exc}；video_url={video_url}"
            ) from None

        video = InputImpl.VideoFromFile(str(dest))
        preview = ui.PreviewVideo(
            [ui.SavedResult(filename, OUTPUT_SUBFOLDER, io.FolderType.output)]
        )
        return io.NodeOutput(video, task_id, str(dest), ui=preview)


class SeedAPISeedreamImage(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SeedAPISeedreamImage",
            display_name="SeedAPI Seedream 图片",
            category="seed_cloud",
            description="调用云端网关的 Seedream 图片接口（同步返回），输出 IMAGE 并保存 PNG 到 output/seed_cloud。",
            inputs=[
                io.String.Input("prompt", display_name="提示词", multiline=True, default=""),
                io.Combo.Input(
                    "model", display_name="模型", options=[SEEDREAM_MODEL], default=SEEDREAM_MODEL
                ),
                io.Combo.Input(
                    "size", display_name="尺寸档位", options=SEEDREAM_SIZE_OPTIONS, default="2K"
                ),
                io.Boolean.Input("watermark", display_name="水印", default=False),
                io.String.Input(
                    "image_urls",
                    display_name="参考图 URL(每行一个)",
                    multiline=True,
                    default="",
                    optional=True,
                    tooltip="HTTP(S) 图片直链；填一个时按单图发送，多个时按数组发送",
                ),
                io.Int.Input(
                    "rerun_tag",
                    display_name="重跑标记",
                    default=0,
                    min=0,
                    max=2147483647,
                    step=1,
                ),
            ],
            outputs=[io.Image.Output(display_name="图片"), io.String.Output(display_name="本地文件")],
        )

    @classmethod
    def execute(
        cls,
        prompt,
        model,
        size,
        watermark,
        image_urls="",
        rerun_tag=0,
    ) -> io.NodeOutput:
        if not str(prompt or "").strip():
            raise ValueError("提示词不能为空")
        body = {
            "model": model,
            "prompt": prompt,
            "size": size,
            "output_format": "png",
            "response_format": "url",
            "watermark": bool(watermark),
        }
        urls = [line.strip() for line in (image_urls or "").splitlines() if line.strip()]
        if urls:
            body["image"] = urls[0] if len(urls) == 1 else urls

        key = get_api_key()
        url = generate_seedream(key, body)
        filename = f"seedream_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
        dest = _output_dir() / filename
        try:
            download_file(url, dest)
        except Exception as exc:
            raise RuntimeError(f"Seedream 已生成但下载失败：{exc}；url={url}") from None

        import numpy as np
        import torch
        from PIL import Image

        img = Image.open(str(dest)).convert("RGB")
        arr = np.asarray(img).astype(np.float32) / 255.0
        images = torch.from_numpy(arr)[None, ...]
        return io.NodeOutput(images, str(dest), ui=ui.PreviewImage(images))


class SeedAPISeedAudio(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="SeedAPISeedAudio",
            display_name="SeedAPI Seed Audio 音频",
            category="seed_cloud",
            description="调用云端网关的 Seed Audio 接口（同步返回），输出 AUDIO 并保存 WAV 到 output/seed_cloud。",
            inputs=[
                io.String.Input("prompt", display_name="提示词", multiline=True, default=""),
                io.Int.Input(
                    "speech_rate",
                    display_name="语速(-50..100)",
                    default=0,
                    min=-50,
                    max=100,
                    step=1,
                ),
                io.Int.Input(
                    "rerun_tag",
                    display_name="重跑标记",
                    default=0,
                    min=0,
                    max=2147483647,
                    step=1,
                ),
            ],
            outputs=[io.Audio.Output(display_name="音频"), io.String.Output(display_name="本地文件")],
        )

    @classmethod
    def execute(cls, prompt, speech_rate, rerun_tag=0) -> io.NodeOutput:
        if not str(prompt or "").strip():
            raise ValueError("提示词不能为空")
        body = {
            "model": AUDIO_MODEL,
            "content": [{"type": "text", "text": prompt}],
            "output_format": "wav",
            "audio_config": {"sample_rate": 44100, "speech_rate": int(speech_rate)},
        }
        key = get_api_key()
        url, _resp = generate_seed_audio(key, body)
        filename = f"seed_audio_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.wav"
        dest = _output_dir() / filename
        try:
            download_file(url, dest)
        except Exception as exc:
            raise RuntimeError(f"Seed Audio 已生成但下载失败：{exc}；url={url}") from None

        waveform, sample_rate = load_waveform(str(dest))
        audio = {"waveform": waveform, "sample_rate": sample_rate}
        return io.NodeOutput(audio, str(dest), ui=ui.PreviewAudio(audio))


class SeedAPIExtension(ComfyExtension):
    async def get_node_list(self) -> list[type[io.ComfyNode]]:
        return [SeedAPISeedanceVideo, SeedAPISeedreamImage, SeedAPISeedAudio]


async def comfy_entrypoint() -> SeedAPIExtension:
    return SeedAPIExtension()
