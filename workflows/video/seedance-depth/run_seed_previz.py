# -*- coding: utf-8 -*-
"""Submit a Cloud Seedance multi-reference task (images + reference video) and download the result.

Resumes from task_id.txt when present so a timeout never causes a duplicate (billed) submission.
"""
from __future__ import annotations

from pathlib import Path as _HomePath
import argparse
import json
import sys
import time
from pathlib import Path

SEED_SRC = Path(__file__).resolve().parents[3] / "ComfyUI-SeedAPI"
sys.path.insert(0, str(SEED_SRC))
import seed_api as cloud  # noqa: E402

HERE = Path(__file__).resolve().parent


def save_json(path: Path, data) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=str(HERE / "request_config.json"))
    ap.add_argument("--out", default=str(HERE / "video.mp4"))
    ap.add_argument("--poll-interval", type=float, default=3.0)
    ap.add_argument("--timeout", type=float, default=3000.0)
    args = ap.parse_args()

    config_path = Path(args.config).resolve()
    base = config_path.parent
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    prompt = (base / cfg["prompt_file"]).read_text(encoding="utf-8").strip()
    content = cloud.build_video_content(
        prompt,
        reference_image_urls="\n".join(cfg.get("reference_image_urls", [])),
        reference_video_urls="\n".join(cfg.get("reference_video_urls", [])),
    )
    body = {
        "model": cfg["model"],
        "content": content,
        "duration": int(cfg["duration"]),
        "resolution": cloud.normalize_resolution(cfg["model"], cfg["resolution"]),
        "ratio": cfg["ratio"],
        "generate_audio": bool(cfg.get("generate_audio", False)),
        "watermark": bool(cfg.get("watermark", False)),
    }

    request_path = base / "request.json"
    if not request_path.exists():
        save_json(request_path, body)

    key = cloud.get_api_key()
    task_id_path = base / "task_id.txt"
    if task_id_path.exists():
        task_id = task_id_path.read_text(encoding="utf-8").strip()
        print(f"resume task {task_id}", flush=True)
    else:
        task_id = cloud.submit_video_task(key, body)
        task_id_path.write_text(task_id + "\n", encoding="utf-8")
        print(f"submitted task {task_id}", flush=True)
        save_json(base / "submit_response.json", {"id": task_id})

    url = f"{cloud.get_base_url()}/api/v3/contents/generations/tasks/{task_id}"
    deadline = time.monotonic() + args.timeout
    last_status = ""
    last_print = 0.0
    while True:
        data = cloud.request_json("GET", url, key, timeout=60.0)
        save_json(base / "task.json", data)
        status = str(data.get("status", "")).lower()
        now = time.monotonic()
        if status != last_status or now - last_print >= 30:
            print(
                f"[{time.strftime('%H:%M:%S')}] status={status or '?'} "
                f"elapsed={args.timeout - (deadline - now):.0f}s",
                flush=True,
            )
            last_status = status
            last_print = now
        if status == "succeeded":
            video_url = (data.get("content") or {}).get("video_url")
            if not video_url:
                raise RuntimeError(f"task {task_id} succeeded without content.video_url")
            (base / "video_url.txt").write_text(video_url + "\n", encoding="utf-8")
            out = Path(args.out)
            cloud.download_file(video_url, out)
            save_json(base / "download.json", {"task_id": task_id, "video_url": video_url, "file": str(out)})
            print(f"downloaded {out} ({out.stat().st_size} bytes)", flush=True)
            return 0
        if status == "failed":
            err = data.get("error") or {}
            print(f"task failed: {err.get('code', '')} {err.get('message', '')}", flush=True)
            return 2
        if time.monotonic() >= deadline:
            print(f"timeout waiting for task {task_id}; keep task_id.txt and resume later", flush=True)
            return 3
        time.sleep(args.poll_interval)


if __name__ == "__main__":
    raise SystemExit(main())
