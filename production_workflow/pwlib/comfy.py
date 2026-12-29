# -*- coding: utf-8 -*-
"""Minimal ComfyUI HTTP client (standard library only)."""
from __future__ import annotations

import json
import shutil
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

from .common import COMFY_OUTPUT, COMFY_URL, ensure_dir


class ComfyError(RuntimeError):
    pass


class ComfyClient:
    def __init__(self, url: str | None = None, timeout: float = 60.0):
        self.url = (url or COMFY_URL).rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.client_id = f"pfw-{uuid.uuid4().hex[:10]}"

    def _request(self, method: str, path: str, payload=None, timeout: float | None = None):
        data = None
        headers = {"Accept": "application/json"}
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        req = urllib.request.Request(
            self.url + path, data=data, headers=headers, method=method
        )
        try:
            with self.opener.open(req, timeout=timeout or self.timeout) as resp:
                body = resp.read()
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:4000]
            raise ComfyError(f"HTTP {exc.code} {method} {path}: {detail}") from None
        except urllib.error.URLError as exc:
            raise ComfyError(f"ComfyUI unreachable at {self.url}: {exc.reason}") from None
        if not body:
            return {}
        return json.loads(body.decode("utf-8"))

    def system_stats(self) -> dict:
        return self._request("GET", "/system_stats", timeout=10)

    def object_info(self, node: str | None = None) -> dict:
        return self._request("GET", "/object_info" + (f"/{node}" if node else ""), timeout=30)

    def queue_prompt(self, workflow: dict) -> tuple[str, dict]:
        body = {"prompt": workflow, "client_id": self.client_id}
        # This HTTP-only client can route local progress to DSH's existing socket.
        if self.url in ("http://127.0.0.1:8188", "http://localhost:8188"):
            body["extra_data"] = {"pfw": True}
            try:
                marker = Path.home() / ".dsh/data/dsh-comfyui/pfw-panel.id"
                body["client_id"] = str(uuid.UUID(marker.read_text(encoding="ascii").strip()))
            except (OSError, ValueError):
                pass
        resp = self._request("POST", "/prompt", body, timeout=120)
        errors = resp.get("node_errors") or {}
        if errors:
            raise ComfyError("node_errors: " + json.dumps(errors, ensure_ascii=False)[:4000])
        prompt_id = resp.get("prompt_id")
        if not prompt_id:
            raise ComfyError(f"ComfyUI did not return prompt_id: {resp}")
        return str(prompt_id), resp

    def history(self, prompt_id: str) -> dict | None:
        data = self._request("GET", f"/history/{prompt_id}", timeout=30)
        return data.get(prompt_id) if prompt_id in data else None

    def wait(self, prompt_id: str, timeout: float = 3600.0, poll: float = 2.0) -> dict:
        deadline = time.monotonic() + timeout
        while True:
            entry = self.history(prompt_id)
            if entry:
                status = entry.get("status") or {}
                status_str = str(status.get("status_str", "")).lower()
                complete = status.get("completed")
                if status_str == "error" or complete is False:
                    msgs = []
                    for msg in status.get("messages", []) or []:
                        try:
                            msgs.append(json.dumps(msg, ensure_ascii=False)[:1500])
                        except Exception:
                            msgs.append(str(msg)[:1500])
                    raise ComfyError("ComfyUI execution failed: " + " | ".join(msgs)[:4000])
                if complete is True or status_str == "success" or entry.get("outputs"):
                    return entry
            remain = deadline - time.monotonic()
            if remain <= 0:
                raise TimeoutError(
                    f"ComfyUI prompt {prompt_id} timeout after {timeout:.0f}s; query /history/{prompt_id} later"
                )
            time.sleep(min(poll, remain))

    def output_files(self, entry: dict) -> list[Path]:
        files: list[Path] = []
        for _node_id, node_out in (entry.get("outputs") or {}).items():
            if not isinstance(node_out, dict):
                continue
            for _key, values in node_out.items():
                if not isinstance(values, list):
                    continue
                for item in values:
                    if isinstance(item, dict) and item.get("filename"):
                        files.append(
                            COMFY_OUTPUT / item.get("subfolder", "") / item["filename"]
                        )
        return files

    def run(self, workflow: dict, *, prefix: str, suffix: str = ".mp4",
            dest: str | Path | None = None, timeout: float = 3600.0,
            poll: float = 2.0) -> dict:
        started = time.time()
        prompt_id, _resp = self.queue_prompt(workflow)
        entry = self.wait(prompt_id, timeout=timeout, poll=poll)
        files = [p for p in self.output_files(entry) if p.suffix.lower() == suffix.lower() and p.exists()]
        if not files:
            files = sorted(
                [p for p in COMFY_OUTPUT.rglob(prefix + "*") if p.suffix.lower() == suffix.lower()],
                key=lambda p: p.stat().st_mtime,
                reverse=True,
            )
            files = [p for p in files if p.stat().st_mtime >= started - 2.0]
        if not files:
            raise ComfyError(
                f"prompt {prompt_id} finished but no {suffix} output matching {prefix} under {COMFY_OUTPUT}"
            )
        src = files[0]
        out_path = None
        if dest:
            out_path = Path(dest)
            ensure_dir(out_path.parent)
            shutil.copy2(src, out_path)
        return {"prompt_id": prompt_id, "entry": entry, "source": src, "dest": out_path}
