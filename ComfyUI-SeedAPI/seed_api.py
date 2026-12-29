"""Cloud AIGC API client helpers.

Endpoints:
  video:  POST /api/v3/contents/generations/tasks      -> {id}
          GET  /api/v3/contents/generations/tasks/{id} -> status / content.video_url
  image:  POST /api/v3/images/generations              -> data[0].url (sync)
  audio:  POST /api/v3/contents/generations            -> content.audios[0].url (sync)
Auth: Authorization: Bearer <key>.
"""
from __future__ import annotations

import base64
import io
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path



VIDEO_MODELS = {
    "seedance-2-0-mini-260615": {
        "label": "Seedance 2.0 Mini",
        "max_duration": 15,
        "resolutions": ["480p", "720p"],
    },
    "seedance-2-0-fast-260128": {
        "label": "Seedance 2.0 Fast",
        "max_duration": 15,
        "resolutions": ["480p", "720p"],
    },
    "seedance-2-0-260128": {
        "label": "Seedance 2.0",
        "max_duration": 15,
        "resolutions": ["480p", "720p", "1080p", "4K"],
    },
    "seedance-2-5-260628": {
        "label": "Seedance 2.5",
        "max_duration": 30,
        "resolutions": ["480p", "720p", "1080p", "4k"],
    },
    "seedance-2-5-flash-261115": {
        "label": "Seedance 2.5 Flash",
        "max_duration": 30,
        "resolutions": ["480p", "720p"],
    },
}
VIDEO_MODEL_OPTIONS = list(VIDEO_MODELS.keys())
VIDEO_RESOLUTION_OPTIONS = ["480p", "720p", "1080p", "4k"]
VIDEO_RATIO_OPTIONS = ["adaptive", "16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
DEFAULT_VIDEO_MODEL = "seedance-2-0-mini-260615"

SEEDREAM_MODEL = "seedream-5-5-261028"
SEEDREAM_SIZE_OPTIONS = ["1K", "1.5K", "2K"]

AUDIO_MODEL = "seed-audio-1-5-261128"


def get_base_url() -> str:
    url = os.environ.get("SEED_API_BASE_URL", "").strip().rstrip("/")
    if not url.startswith("https://") or not url[8:]:
        raise RuntimeError("请设置 SEED_API_BASE_URL 为服务商的 HTTPS 根地址")
    return url


def resolve_model(alias: str) -> str:
    mapping = json.loads(os.environ.get("SEED_API_MODEL_MAP") or "{}")
    if not isinstance(mapping, dict):
        raise ValueError("SEED_API_MODEL_MAP must be a JSON object")
    model = mapping.get(alias, alias)
    if not isinstance(model, str) or not model.strip():
        raise ValueError("Invalid model ID")
    return model


def get_api_key() -> str:
    """Read the key from env or a local sidecar file; never from workflow JSON."""
    for name in ("SEED_API_KEY", "SEED_CLOUD_KEY"):
        value = os.environ.get(name, "").strip()
        if value:
            return value

    candidates: list[Path] = []
    key_file = os.environ.get("SEED_API_KEY_FILE", "").strip()
    if key_file:
        candidates.append(Path(key_file).expanduser())
    candidates.append(Path.home() / ".seed_api_key")
    candidates.append(Path.home() / ".dsh" / ".credentials.yaml")

    for path in candidates:
        try:
            if not path.is_file():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if path.name == ".credentials.yaml":
            match = re.search(r'^\s*SEED_API_KEY\s*:\s*["\']?([^\s"\']+)', text, re.M)
            if match:
                return match.group(1)
            continue
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            value = line.split("=", 1)[-1].strip().strip('"').strip("'")
            if value:
                return value

    raise RuntimeError(
        "没有找到云端 API Key：请设置环境变量 SEED_API_KEY（或 SEED_CLOUD_KEY），"
        "或写入 ~/.seed_api_key（一行 key）。节点不会把 key 写进工作流。"
    )


def request_json(method: str, url: str, key: str, payload: dict | None = None, timeout: float = 120.0) -> dict:
    if payload and "model" in payload:
        payload = {**payload, "model": resolve_model(payload["model"])}
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Authorization": f"Bearer {key}", "Accept": "application/json"}
    if data is not None:
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
    except urllib.error.HTTPError as exc:
        try:
            detail = exc.read().decode("utf-8", "replace")[:2000]
        except Exception:
            detail = ""
        raise RuntimeError(f"云端 API HTTP {exc.code} ({method} {url}): {detail}") from None
    except urllib.error.URLError as exc:
        raise RuntimeError(f"云端 API 请求失败 ({method} {url}): {exc.reason}") from None
    if not body:
        return {}
    try:
        return json.loads(body.decode("utf-8"))
    except json.JSONDecodeError:
        raise RuntimeError(f"云端 API 返回非 JSON ({method} {url}): {body[:500]!r}") from None


def download_file(url: str, dest: Path, timeout: float = 600.0) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "ComfyUI-SeedAPI/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp, open(tmp, "wb") as fh:
            while True:
                chunk = resp.read(1024 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
        os.replace(tmp, dest)
    except Exception:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    return dest


def _lines(value: str) -> list[str]:
    return [line.strip() for line in (value or "").splitlines() if line.strip()]


def image_tensor_to_data_url(image) -> str:
    """ComfyUI IMAGE tensor ([B,H,W,C] float 0..1) -> JPEG data URL (first batch)."""
    import numpy as np
    from PIL import Image

    if hasattr(image, "detach"):
        image = image.detach().cpu().numpy()
    arr = np.asarray(image)
    if arr.ndim == 4:
        arr = arr[0]
    arr = np.clip(arr * 255.0 + 0.5, 0, 255).astype("uint8")
    if arr.shape[-1] == 4:
        img = Image.fromarray(arr, "RGBA").convert("RGB")
    else:
        img = Image.fromarray(arr[..., :3], "RGB")
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=92)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def normalize_resolution(model: str, resolution: str) -> str:
    spec = VIDEO_MODELS[model]
    allowed = spec["resolutions"]
    chosen = resolution
    if resolution.lower() == "4k":
        for candidate in allowed:
            if candidate.lower() == "4k":
                chosen = candidate
                break
    if chosen not in allowed:
        raise ValueError(
            f"模型 {model} 不支持分辨率 {resolution}，可选：{', '.join(allowed)}"
        )
    return chosen


def build_video_content(
    prompt: str,
    *,
    first_frame_image=None,
    first_frame_url: str = "",
    last_frame_url: str = "",
    reference_image_urls: str = "",
    reference_video_urls: str = "",
    reference_audio_urls: str = "",
) -> list[dict]:
    content: list[dict] = []
    text = (prompt or "").strip()
    if text:
        content.append({"type": "text", "text": text})
    if first_frame_image is not None:
        content.append(
            {
                "type": "image_url",
                "role": "first_frame",
                "image_url": {"url": image_tensor_to_data_url(first_frame_image)},
            }
        )
    if first_frame_url.strip():
        content.append(
            {
                "type": "image_url",
                "role": "first_frame",
                "image_url": {"url": first_frame_url.strip()},
            }
        )
    if last_frame_url.strip():
        content.append(
            {
                "type": "image_url",
                "role": "last_frame",
                "image_url": {"url": last_frame_url.strip()},
            }
        )
    for url in _lines(reference_image_urls):
        content.append({"type": "image_url", "role": "reference_image", "image_url": {"url": url}})
    for url in _lines(reference_video_urls):
        content.append({"type": "video_url", "role": "reference_video", "video_url": {"url": url}})
    for url in _lines(reference_audio_urls):
        content.append({"type": "audio_url", "role": "reference_audio", "audio_url": {"url": url}})
    if not content:
        raise ValueError("至少填写提示词或一项素材 URL")
    return content


def submit_video_task(key: str, body: dict) -> str:
    url = f"{get_base_url()}/api/v3/contents/generations/tasks"
    data = request_json("POST", url, key, body, timeout=120.0)
    task_id = data.get("id")
    if not task_id:
        raise RuntimeError(f"提交成功但没有返回任务 id：{data}")
    return str(task_id)


def wait_video_task(key: str, task_id: str, poll_interval: float = 3.0, timeout: float = 1800.0) -> tuple[str, dict]:
    url = f"{get_base_url()}/api/v3/contents/generations/tasks/{task_id}"
    deadline = time.monotonic() + timeout
    last_status = ""
    while True:
        try:
            import comfy.model_management as model_management

            model_management.throw_exception_if_processing_interrupted()
        except ImportError:
            pass
        data = request_json("GET", url, key, timeout=60.0)
        status = str(data.get("status", "")).lower()
        last_status = status
        if status == "succeeded":
            video_url = (data.get("content") or {}).get("video_url")
            if not video_url:
                raise RuntimeError(f"任务 {task_id} 状态 succeeded 但没有 content.video_url：{data}")
            return video_url, data
        if status == "failed":
            err = data.get("error") or {}
            raise RuntimeError(
                f"Seedance 任务 {task_id} 失败：{err.get('code', '')} {err.get('message', '')}".strip()
            )
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError(
                f"等待任务 {task_id} 超时（最后状态 {last_status or '未知'}）。"
                "任务可能仍在网关执行，可用该 id 继续查询，不要重复提交。"
            )
        time.sleep(min(poll_interval, remaining))


def generate_seedream(key: str, body: dict, timeout: float = 600.0) -> str:
    url = f"{get_base_url()}/api/v3/images/generations"
    data = request_json("POST", url, key, body, timeout=timeout)
    try:
        return data["data"][0]["url"]
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"Seedream 返回中没有 data[0].url：{data}") from None


def generate_seed_audio(key: str, body: dict, timeout: float = 600.0) -> tuple[str, dict]:
    url = f"{get_base_url()}/api/v3/contents/generations"
    data = request_json("POST", url, key, body, timeout=timeout)
    try:
        return data["content"]["audios"][0]["url"], data
    except (KeyError, IndexError, TypeError):
        raise RuntimeError(f"Seed Audio 返回中没有 content.audios[0].url：{data}") from None


def load_waveform(path: str):
    """Decode an audio file to (waveform [1,C,T] float32 tensor, sample_rate)."""
    import av
    import torch

    with av.open(path) as af:
        if not af.streams.audio:
            raise RuntimeError(f"音频文件没有音频流：{path}")
        stream = af.streams.audio[0]
        sample_rate = stream.codec_context.sample_rate
        channels = stream.channels
        frames = []
        for frame in af.decode(streams=stream.index):
            buf = torch.from_numpy(frame.to_ndarray())
            if buf.shape[0] != channels:
                buf = buf.view(-1, channels).t()
            frames.append(buf)
        if not frames:
            raise RuntimeError(f"音频解码为空：{path}")
        wav = torch.cat(frames, dim=1)
        if wav.dtype.is_floating_point:
            pass
        elif wav.dtype == torch.int16:
            wav = wav.float() / (2**15)
        elif wav.dtype == torch.int32:
            wav = wav.float() / (2**31)
        else:
            wav = wav.float()
        return wav.unsqueeze(0), int(sample_rate)
