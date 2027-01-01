"""User-managed GGUF weights and llama.cpp processes for local retrieval models."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import socket
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO
from urllib import error as urllib_error
from urllib import request as urllib_request

from .path_safety import is_link_or_junction


EMBEDDING_BASE_URL = "http://127.0.0.1:8080/v1"
RERANKER_BASE_URL = "http://127.0.0.1:8000"
DEFAULT_HF_ENDPOINT = "https://huggingface.co"
MODEL_KINDS = frozenset({"embedding", "reranker"})
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 60
SERVER_START_TIMEOUT_SECONDS = 120
DEFAULT_IDLE_TIMEOUT_SECONDS = 900.0
PORT_BIND_ATTEMPTS = 3

_PORT_ENV_VARS = {
    "embedding": "STORYIDE_LLAMA_EMBEDDING_PORT",
    "reranker": "STORYIDE_LLAMA_RERANKER_PORT",
}


@dataclass(frozen=True)
class ModelManifest:
    kind: str
    label: str
    model: str
    repository: str
    revision: str
    filename: str
    size_bytes: int
    sha256: str
    service_base_url: str
    server_port: int
    server_arguments: tuple[str, ...]

    @property
    def url(self) -> str:
        return (
            f"{DEFAULT_HF_ENDPOINT}/{self.repository}/resolve/"
            f"{self.revision}/{self.filename}"
        )


MANIFESTS: dict[str, ModelManifest] = {
    "embedding": ModelManifest(
        kind="embedding",
        label="Qwen3 Embedding 0.6B",
        model="Qwen/Qwen3-Embedding-0.6B",
        repository="Mungert/Qwen3-Embedding-0.6B-GGUF",
        revision="48ccc6bc9fd9edd966b973ea8b588f59c1f1904a",
        filename="Qwen3-Embedding-0.6B-q4_k_m.gguf",
        size_bytes=394704832,
        sha256="c608745221a03d45ee7328aab5ae180ef5db54c9a47eda43ef05f73156ba824b",
        service_base_url=EMBEDDING_BASE_URL,
        server_port=8080,
        server_arguments=("--embedding", "--pooling", "last"),
    ),
    "reranker": ModelManifest(
        kind="reranker",
        label="Qwen3 Reranker 0.6B",
        model="Qwen/Qwen3-Reranker-0.6B",
        repository="Mungert/Qwen3-Reranker-0.6B-GGUF",
        revision="041387f8ed7ead711b9496b153b682c5b2f5d158",
        filename="Qwen3-Reranker-0.6B-q4_k_m.gguf",
        size_bytes=394705248,
        sha256="66867f47323e058f9dbfe24a13268859a84d9e9a8bb89ad0789c7c52131267e2",
        service_base_url=RERANKER_BASE_URL,
        server_port=8000,
        server_arguments=("--embedding", "--pooling", "rank", "--reranking"),
    ),
}


def _pick_free_port() -> int:
    """Bind an ephemeral loopback port and return it for llama-server."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _base_url_for(kind: str, port: int) -> str:
    if kind == "embedding":
        return f"http://127.0.0.1:{port}/v1"
    return f"http://127.0.0.1:{port}"


def _normalize_hf_endpoint(raw: str | None, *, allow_insecure: bool = False) -> str:
    candidate = (raw or "").strip().rstrip("/")
    if not candidate:
        return DEFAULT_HF_ENDPOINT
    lower = candidate.lower()
    if lower.startswith("https://"):
        return candidate
    if allow_insecure and lower.startswith("http://127.0.0.1"):
        return candidate
    raise ValueError("镜像源地址必须使用 HTTPS 协议。")


def _parse_idle_timeout(raw: str | None) -> float:
    if raw is None or not str(raw).strip():
        return DEFAULT_IDLE_TIMEOUT_SECONDS
    try:
        value = float(str(raw).strip())
    except ValueError:
        return DEFAULT_IDLE_TIMEOUT_SECONDS
    return max(0.0, value)


class _HttpsRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Allow Hugging Face CDN redirects while refusing HTTPS downgrade redirects."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        if not newurl.lower().startswith("https://"):
            return None
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _NoRedirectHandler(urllib_request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[no-untyped-def]
        return None


class LocalRagModelManager:
    """Downloads pinned weights and starts only the selected local model on demand."""

    def __init__(
        self,
        vault_root: Path,
        llama_server: str | None = None,
        *,
        hf_endpoint: str | None = None,
        idle_timeout_seconds: float | None = None,
        allow_insecure_hf: bool = False,
    ) -> None:
        self.vault_root = Path(vault_root).expanduser().resolve()
        self.root = self.vault_root / ".storyide" / "models" / "qwen3-q4_k_m"
        configured = os.getenv("STORYIDE_LLAMA_SERVER", "").strip()
        bundled_flag = os.getenv("STORYIDE_LLAMA_BUNDLED", "").strip() in {"1", "true", "yes"}
        discovered_source = "missing"
        if llama_server:
            discovered: str | None = llama_server
            discovered_source = "bundled" if bundled_flag else "env"
        elif configured:
            discovered = configured
            discovered_source = "bundled" if bundled_flag else "env"
        else:
            from_path = shutil.which("llama-server")
            discovered = from_path
            if from_path:
                discovered_source = "path"
        self.llama_server = str(Path(discovered).expanduser().resolve()) if discovered else None
        self._binary_source = discovered_source if self.llama_server else "missing"

        self._settings_path = self.root / "runtime-settings.json"
        saved_settings = self._load_runtime_settings()
        raw_endpoint = (
            hf_endpoint
            if hf_endpoint is not None
            else saved_settings.get("hf_endpoint")
            if "hf_endpoint" in saved_settings
            else os.getenv("STORYIDE_HF_ENDPOINT")
        )
        self.hf_endpoint = _normalize_hf_endpoint(raw_endpoint, allow_insecure=allow_insecure_hf)
        self._allow_insecure_hf = allow_insecure_hf

        if idle_timeout_seconds is not None:
            self.idle_timeout_seconds = max(0.0, float(idle_timeout_seconds))
        elif "idle_timeout_seconds" in saved_settings:
            self.idle_timeout_seconds = _parse_idle_timeout(str(saved_settings["idle_timeout_seconds"]))
        else:
            self.idle_timeout_seconds = _parse_idle_timeout(os.getenv("STORYIDE_LLAMA_IDLE_TIMEOUT_SECONDS"))

        self._lock = threading.RLock()
        self._lifecycle_locks = {kind: threading.Lock() for kind in MANIFESTS}
        self._downloads: dict[str, dict[str, Any]] = {}
        self._processes: dict[str, subprocess.Popen[Any]] = {}
        self._active_ports: dict[str, int] = {}
        self._last_used_at: dict[str, float] = {}
        self._in_flight: dict[str, int] = {}
        self._idle_stopped: set[str] = set()
        self._log_handles: dict[str, Any] = {}
        self._verified: set[str] = set()
        self._runtime_errors: dict[str, str] = {}
        self._reaper_stop = threading.Event()
        self._reaper_thread: threading.Thread | None = None

    def model_url(self, manifest: ModelManifest) -> str:
        return (
            f"{self.hf_endpoint}/{manifest.repository}/resolve/"
            f"{manifest.revision}/{manifest.filename}"
        )

    def _engine_status(self) -> dict[str, Any]:
        available = bool(self.llama_server and Path(self.llama_server).is_file())
        if available and os.name != "nt":
            available = os.access(self.llama_server or "", os.X_OK)
        binary_source = self._binary_source if available else "missing"
        if available:
            if binary_source == "bundled":
                message = "内置 llama-server 运行时已就绪。"
            else:
                message = "llama-server 运行时已就绪。"
        else:
            message = (
                "未检测到可用的 llama-server 运行时。"
                "桌面安装包与官方 Docker 镜像均已内置；源码运行可通过 STORYIDE_LLAMA_SERVER 指定。"
            )
        return {
            "available": available,
            "message": message,
            "binary_source": binary_source,
            "hf_endpoint": self.hf_endpoint,
            "idle_timeout_seconds": self.idle_timeout_seconds,
            "running_count": sum(1 for proc in self._processes.values() if proc is not None and proc.poll() is None),
        }

    def _load_runtime_settings(self) -> dict[str, Any]:
        try:
            if not self._storage_path_is_safe() or self._settings_path.is_symlink() or not self._settings_path.is_file():
                return {}
            raw = json.loads(self._settings_path.read_text(encoding="utf-8"))
            return raw if isinstance(raw, dict) else {}
        except (OSError, ValueError, TypeError):
            return {}

    def _save_runtime_settings(self, payload: dict[str, Any]) -> None:
        self._require_storage_path_safe()
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self._settings_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        os.replace(tmp, self._settings_path)

    def configure_runtime(
        self,
        *,
        hf_endpoint: str | None = None,
        idle_timeout_seconds: float | int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            saved = self._load_runtime_settings()
            if hf_endpoint is not None:
                normalized = _normalize_hf_endpoint(hf_endpoint, allow_insecure=self._allow_insecure_hf)
                self.hf_endpoint = normalized
                saved["hf_endpoint"] = normalized
            if idle_timeout_seconds is not None:
                if isinstance(idle_timeout_seconds, bool):
                    raise ValueError("空闲卸载时间必须是数字。")
                value = float(idle_timeout_seconds)
                if not math.isfinite(value) or value < 0 or value > 86400:
                    raise ValueError("空闲卸载时间必须在 0 到 86400 秒之间。")
                self.idle_timeout_seconds = value
                saved["idle_timeout_seconds"] = value
            self._save_runtime_settings(saved)
        if self.idle_timeout_seconds > 0:
            self._ensure_reaper_running()
        return self.status()

    def stop_all(self) -> dict[str, Any]:
        for kind in list(self._lifecycle_locks):
            with self._lifecycle_locks[kind]:
                with self._lock:
                    self._runtime_errors.pop(kind, None)
                    self._idle_stopped.discard(kind)
                self._stop_process_locked(kind)
        return self.status()

    def status(self) -> dict[str, Any]:
        engine = self._engine_status()
        models: dict[str, dict[str, Any]] = {}
        with self._lock:
            storage_safe = self._storage_path_is_safe()
            for kind, manifest in MANIFESTS.items():
                target = self._model_path(manifest)
                partial = self._partial_path(manifest)
                state = dict(self._downloads.get(kind, {}))
                target_exists = storage_safe and target.is_file() and not target.is_symlink()
                downloaded = target_exists and target.stat().st_size == manifest.size_bytes
                partial_bytes = (
                    partial.stat().st_size
                    if storage_safe and partial.is_file() and not partial.is_symlink()
                    else 0
                )
                process = self._processes.get(kind)
                running = process is not None and process.poll() is None
                active_port = self._active_ports.get(kind) if running else None
                service_base_url = (
                    _base_url_for(kind, active_port)
                    if running and active_port is not None
                    else manifest.service_base_url
                )
                if state.get("status") == "downloading":
                    status_name = "downloading"
                elif state.get("status") == "failed":
                    status_name = "failed"
                elif downloaded:
                    status_name = "downloaded"
                elif not storage_safe or target_exists:
                    status_name = "invalid"
                elif partial_bytes:
                    status_name = "partial"
                else:
                    status_name = "not_downloaded"
                downloaded_bytes = int(state.get("downloaded_bytes", partial_bytes))
                if status_name == "downloaded":
                    downloaded_bytes = manifest.size_bytes
                models[kind] = {
                    "kind": kind,
                    "label": manifest.label,
                    "model": manifest.model,
                    "format": "GGUF Q4_K_M (INT4)",
                    "filename": manifest.filename,
                    "size_bytes": manifest.size_bytes,
                    "downloaded_bytes": min(downloaded_bytes, manifest.size_bytes),
                    "progress": min(1.0, downloaded_bytes / manifest.size_bytes),
                    "status": status_name,
                    "downloaded": downloaded,
                    "running": running,
                    "port": active_port,
                    "idle_stopped": kind in self._idle_stopped and not running,
                    "error": (
                        "模型目录包含符号链接，已拒绝访问。"
                        if not storage_safe
                        else str(state.get("error") or "")[:500]
                    ),
                    "runtime_error": self._runtime_errors.get(kind, "")[:500],
                    "service_base_url": service_base_url,
                }
        return {
            "engine": engine,
            "models": models,
        }

    def start_download(self, kind: str) -> dict[str, Any]:
        manifest = self._manifest(kind)
        with self._lock:
            current = self._downloads.get(kind, {})
            if current.get("status") == "downloading":
                return self.status()
            self._require_storage_path_safe()
            target = self._model_path(manifest)
            if target.is_symlink():
                raise ValueError("模型目标路径是符号链接，已拒绝写入。")
            if target.is_file() and target.stat().st_size == manifest.size_bytes:
                return self.status()
            self.root.mkdir(parents=True, exist_ok=True)
            if target.exists():
                target.unlink()
            self._downloads[kind] = {
                "status": "downloading",
                "downloaded_bytes": self._partial_size(manifest),
                "error": "",
            }
            worker = threading.Thread(
                target=self._download,
                args=(manifest,),
                name=f"storyide-{kind}-model-download",
                daemon=True,
            )
            worker.start()
        return self.status()

    def import_local_file(self, kind: str, source_stream: BinaryIO) -> dict[str, Any]:
        """Stream a user-provided local GGUF file into storage with strict SHA-256 verification."""
        manifest = self._manifest(kind)
        with self._lock:
            current = self._downloads.get(kind, {})
            if current.get("status") == "downloading":
                raise ValueError("当前模型正在下载中，请等待或取消后再导入。")
            self._require_storage_path_safe()
            target = self._model_path(manifest)
            partial = self._partial_path(manifest)
            if target.is_symlink() or partial.is_symlink():
                raise ValueError("模型目标路径是符号链接，已拒绝写入。")
            self.root.mkdir(parents=True, exist_ok=True)

        received = 0
        hasher = hashlib.sha256()
        try:
            with partial.open("wb") as output:
                while True:
                    chunk = source_stream.read(DOWNLOAD_CHUNK_BYTES)
                    if not chunk:
                        break
                    received += len(chunk)
                    if received > manifest.size_bytes:
                        raise ValueError("导入文件大小超过清单标注大小，已拒绝。")
                    hasher.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if received != manifest.size_bytes:
                raise ValueError(
                    f"导入文件大小不匹配：收到 {received} / {manifest.size_bytes} 字节。"
                )
            if hasher.hexdigest() != manifest.sha256:
                raise ValueError("导入文件 SHA-256 校验失败，已删除。")
            with self._lock:
                self._require_storage_path_safe()
                if target.is_symlink():
                    raise ValueError("模型目标路径变成了符号链接，已拒绝安装。")
                os.replace(partial, target)
                self._verified.add(kind)
                self._runtime_errors.pop(kind, None)
                self._downloads[kind] = {
                    "status": "downloaded",
                    "downloaded_bytes": manifest.size_bytes,
                    "error": "",
                }
        except Exception:
            partial.unlink(missing_ok=True)
            raise
        return self.status()

    def touch(self, kind: str) -> None:
        """Record recent usage to defer idle unloading for a running model."""
        with self._lock:
            self._last_used_at[kind] = time.monotonic()

    def ensure_server(self, kind: str) -> str:
        manifest = self._manifest(kind)
        with self._lifecycle_locks[kind]:
            return self._ensure_server_locked(manifest)

    def _select_port(self, kind: str) -> tuple[int, bool]:
        env_var = _PORT_ENV_VARS.get(kind, "")
        raw_fixed = os.getenv(env_var, "").strip() if env_var else ""
        if raw_fixed:
            try:
                port = int(raw_fixed)
                if 1 <= port <= 65535:
                    return port, False
            except ValueError:
                pass
        return _pick_free_port(), True

    def _ensure_server_locked(self, manifest: ModelManifest) -> str:
        kind = manifest.kind
        self._require_storage_path_safe()
        target = self._model_path(manifest)
        if not target.is_file() or target.is_symlink() or target.stat().st_size != manifest.size_bytes:
            raise RuntimeError(f"{manifest.label} 尚未下载完成，请先在设置中点击下载。")
        if not self.llama_server or not Path(self.llama_server).is_file():
            raise RuntimeError("当前安装没有 llama-server 推理运行时。")
        if os.name != "nt" and not os.access(self.llama_server, os.X_OK):
            raise RuntimeError("llama-server 没有执行权限。")
        with self._lock:
            verified = kind in self._verified
            if not verified and self._verify_sha256(target, manifest.sha256):
                self._verified.add(kind)
                verified = True
            if not verified:
                self._downloads[kind] = {
                    "status": "failed",
                    "downloaded_bytes": 0,
                    "error": "文件 SHA-256 校验失败，请重新下载。",
                }
                target.unlink(missing_ok=True)
                raise RuntimeError(f"{manifest.label} 文件校验失败，请重新下载。")

        with self._lock:
            process = self._processes.get(kind)
            existing_port = self._active_ports.get(kind)
            if process is not None and process.poll() is None and existing_port is not None:
                self._last_used_at[kind] = time.monotonic()
                self._idle_stopped.discard(kind)
                return _base_url_for(kind, existing_port)

        last_exc: BaseException | None = None
        for attempt in range(1, PORT_BIND_ATTEMPTS + 1):
            port, is_dynamic = self._select_port(kind)
            with self._lock:
                self._in_flight[kind] = self._in_flight.get(kind, 0) + 1
            try:
                try:
                    process = self._start_server(manifest, target, port=port)
                except OSError as exc:
                    with self._lock:
                        self._runtime_errors[kind] = str(exc)[:500]
                    raise
                with self._lock:
                    self._processes[kind] = process
                    self._active_ports[kind] = port
                    self._last_used_at[kind] = time.monotonic()
                    self._idle_stopped.discard(kind)
                self._wait_until_ready(kind, manifest.label, port, process)
                with self._lock:
                    self._runtime_errors.pop(kind, None)
                    self._last_used_at[kind] = time.monotonic()
                self._ensure_reaper_running()
                return _base_url_for(kind, port)
            except Exception as exc:
                last_exc = exc
                self._stop_process_locked(kind)
                log_tail = self._server_log_tail(kind).lower()
                port_conflict = is_dynamic and attempt < PORT_BIND_ATTEMPTS and (
                    "address already in use" in log_tail or "bind" in log_tail or "port" in log_tail
                )
                if not port_conflict:
                    with self._lock:
                        self._runtime_errors[kind] = str(exc)[:500]
                    raise
            finally:
                with self._lock:
                    remaining = self._in_flight.get(kind, 1) - 1
                    if remaining <= 0:
                        self._in_flight.pop(kind, None)
                    else:
                        self._in_flight[kind] = remaining
        if last_exc is not None:
            raise last_exc
        raise RuntimeError(f"{manifest.label} 推理服务启动失败。")

    def stop_server(self, kind: str) -> dict[str, Any]:
        self._manifest(kind)
        with self._lifecycle_locks[kind]:
            with self._lock:
                self._runtime_errors.pop(kind, None)
                self._idle_stopped.discard(kind)
            self._stop_process_locked(kind)
        return self.status()

    def _stop_process_locked(
        self,
        kind: str,
        *,
        expected: subprocess.Popen[Any] | None = None,
        mark_idle_stopped: bool = False,
    ) -> None:
        with self._lock:
            process = self._processes.get(kind)
            if expected is not None and process is not expected:
                return
            if process is not None and process.poll() is None:
                try:
                    process.terminate()
                except ProcessLookupError:
                    pass
                else:
                    # status() can see exit before wait() returns. Record the reason
                    # under its lock, but leave the blocking wait outside the lock.
                    if mark_idle_stopped:
                        self._idle_stopped.add(kind)
        if process is not None:
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                try:
                    process.kill()
                except ProcessLookupError:
                    pass
                process.wait(timeout=5)
        with self._lock:
            if self._processes.get(kind) is process:
                self._processes.pop(kind, None)
                self._active_ports.pop(kind, None)
                self._last_used_at.pop(kind, None)
            log_handle = self._log_handles.pop(kind, None)
        if log_handle is not None:
            log_handle.close()

    def _ensure_reaper_running(self) -> None:
        if self.idle_timeout_seconds <= 0:
            return
        with self._lock:
            if self._reaper_thread is not None and self._reaper_thread.is_alive():
                return
            self._reaper_stop.clear()
            thread = threading.Thread(
                target=self._idle_reaper_loop,
                name="storyide-llama-idle-reaper",
                daemon=True,
            )
            self._reaper_thread = thread
            thread.start()

    def _idle_reaper_loop(self) -> None:
        while not self._reaper_stop.is_set():
            timeout = self.idle_timeout_seconds
            if timeout <= 0:
                return
            interval = min(10.0, max(0.05, timeout / 4.0))
            if self._reaper_stop.wait(interval):
                return
            now = time.monotonic()
            with self._lock:
                if not self._processes:
                    self._reaper_thread = None
                    return
                candidates = [
                    kind
                    for kind, proc in self._processes.items()
                    if proc.poll() is None
                    and self._in_flight.get(kind, 0) == 0
                    and (now - self._last_used_at.get(kind, now)) >= timeout
                ]
            for kind in candidates:
                lock = self._lifecycle_locks.get(kind)
                if lock is None or not lock.acquire(blocking=False):
                    continue
                try:
                    with self._lock:
                        proc = self._processes.get(kind)
                        last = self._last_used_at.get(kind, now)
                        still_idle = (
                            proc is not None
                            and proc.poll() is None
                            and self._in_flight.get(kind, 0) == 0
                            and (time.monotonic() - last) >= self.idle_timeout_seconds
                        )
                    if still_idle:
                        self._stop_process_locked(kind, expected=proc, mark_idle_stopped=True)
                finally:
                    lock.release()

    def shutdown(self) -> None:
        self._reaper_stop.set()
        thread = self._reaper_thread
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2.0)
        with self._lock:
            self._reaper_thread = None
        for kind in list(self._lifecycle_locks):
            with self._lifecycle_locks[kind]:
                self._stop_process_locked(kind)

    def _download(self, manifest: ModelManifest) -> None:
        target = self._model_path(manifest)
        partial = self._partial_path(manifest)
        try:
            self._require_storage_path_safe()
            if partial.is_symlink():
                raise ValueError("下载临时文件是符号链接，已拒绝写入。")
            offset = self._partial_size(manifest)
            if offset >= manifest.size_bytes:
                partial.unlink(missing_ok=True)
                offset = 0
            headers = {
                "Accept": "application/octet-stream",
                "User-Agent": "Yanxu/0.6.4a1 local-model-downloader",
            }
            if offset:
                headers["Range"] = f"bytes={offset}-"
            request = urllib_request.Request(self.model_url(manifest), headers=headers)
            opener = urllib_request.build_opener(_HttpsRedirectHandler())
            with opener.open(request, timeout=DOWNLOAD_TIMEOUT_SECONDS) as response:
                status = int(getattr(response, "status", response.getcode()))
                if offset and status == 206:
                    content_range = response.headers.get("Content-Range", "")
                    match = re.match(r"bytes (\d+)-", content_range)
                    if not match or int(match.group(1)) != offset:
                        raise RuntimeError("下载服务器返回了不匹配的续传位置。")
                    mode = "ab"
                elif status == 200:
                    offset = 0
                    mode = "wb"
                else:
                    raise RuntimeError(f"下载服务器返回 HTTP {status}。")
                received = offset
                last_update = 0.0
                with partial.open(mode) as output:
                    while True:
                        chunk = response.read(DOWNLOAD_CHUNK_BYTES)
                        if not chunk:
                            break
                        received += len(chunk)
                        if received > manifest.size_bytes:
                            raise RuntimeError("下载内容超过清单标注大小，已停止。")
                        output.write(chunk)
                        now = time.monotonic()
                        if now - last_update >= 0.25:
                            self._set_download_progress(manifest.kind, received)
                            last_update = now
                    output.flush()
                    os.fsync(output.fileno())
            if received != manifest.size_bytes:
                raise RuntimeError(f"下载不完整：收到 {received} / {manifest.size_bytes} 字节。")
            if not self._verify_sha256(partial, manifest.sha256):
                partial.unlink(missing_ok=True)
                raise RuntimeError("SHA-256 校验失败，已删除不匹配的文件。")
            if target.is_symlink():
                raise ValueError("模型目标路径变成了符号链接，已拒绝安装。")
            os.replace(partial, target)
            with self._lock:
                self._verified.add(manifest.kind)
                self._runtime_errors.pop(manifest.kind, None)
                self._downloads[manifest.kind] = {
                    "status": "downloaded",
                    "downloaded_bytes": manifest.size_bytes,
                    "error": "",
                }
        except (OSError, urllib_error.URLError, TimeoutError, ValueError, RuntimeError) as exc:
            detail = self._download_error(exc)
            with self._lock:
                self._downloads[manifest.kind] = {
                    "status": "failed",
                    "downloaded_bytes": self._partial_size(manifest),
                    "error": detail,
                }

    def _spawn_llama_process(
        self,
        log_key: str,
        model_path: Path,
        *,
        port: int,
        extra_args: tuple[str, ...] = (),
        ctx_size: int = 4096,
    ) -> subprocess.Popen[Any]:
        """Reusable llama-server launcher (shared with future local chat GGUF Phase 1B)."""
        assert self.llama_server is not None
        log_root = self.root / "logs"
        log_root.mkdir(parents=True, exist_ok=True)
        log_handle = (log_root / f"{log_key}.log").open("ab")
        self._log_handles[log_key] = log_handle
        command = [
            self.llama_server,
            "--model",
            str(model_path),
            *extra_args,
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
            "--ctx-size",
            str(ctx_size),
            "--parallel",
            "1",
            "--no-webui",
        ]
        popen_kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": log_handle,
            "stderr": subprocess.STDOUT,
            "close_fds": True,
        }
        if os.name == "nt":
            popen_kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
        try:
            return subprocess.Popen(command, **popen_kwargs)
        except OSError:
            log_handle.close()
            self._log_handles.pop(log_key, None)
            raise

    def _start_server(
        self,
        manifest: ModelManifest,
        model_path: Path,
        *,
        port: int | None = None,
    ) -> subprocess.Popen[Any]:
        resolved_port = port if port is not None else manifest.server_port
        return self._spawn_llama_process(
            manifest.kind,
            model_path,
            port=resolved_port,
            extra_args=manifest.server_arguments,
        )

    def _wait_until_ready(
        self,
        kind: str,
        label: str,
        port: int,
        process: subprocess.Popen[Any],
    ) -> None:
        health_url = f"http://127.0.0.1:{port}/health"
        deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
        opener = urllib_request.build_opener(_NoRedirectHandler())
        while time.monotonic() < deadline:
            if process.poll() is not None:
                detail = self._server_log_tail(kind)
                raise RuntimeError(f"{label} 推理服务启动失败。{detail}".strip())
            request = urllib_request.Request(health_url, headers={"User-Agent": "Yanxu/0.6.4a1"})
            try:
                with opener.open(request, timeout=1) as response:
                    if response.status == 200:
                        return
            except (urllib_error.URLError, TimeoutError, OSError):
                pass
            time.sleep(0.1)
        raise RuntimeError(f"{label} 推理服务启动超时。")

    def _set_download_progress(self, kind: str, downloaded_bytes: int) -> None:
        with self._lock:
            state = self._downloads.get(kind)
            if state and state.get("status") == "downloading":
                state["downloaded_bytes"] = downloaded_bytes

    def _manifest(self, kind: str) -> ModelManifest:
        try:
            return MANIFESTS[kind]
        except KeyError as exc:
            raise ValueError("未知的本地检索模型。") from exc

    def _model_path(self, manifest: ModelManifest) -> Path:
        return self.root / manifest.filename

    def _partial_path(self, manifest: ModelManifest) -> Path:
        return self.root / f"{manifest.filename}.part"

    def _partial_size(self, manifest: ModelManifest) -> int:
        partial = self._partial_path(manifest)
        if partial.is_symlink() or not partial.is_file():
            return 0
        size = partial.stat().st_size
        return size if 0 < size < manifest.size_bytes else 0

    def _storage_path_is_safe(self) -> bool:
        return not any(
            is_link_or_junction(path)
            for path in (
                self.vault_root / ".storyide",
                self.vault_root / ".storyide" / "models",
                self.root,
            )
        )

    def _require_storage_path_safe(self) -> None:
        if not self._storage_path_is_safe():
            raise ValueError("模型目录包含符号链接，已拒绝访问。")

    @staticmethod
    def _verify_sha256(path: Path, expected: str) -> bool:
        try:
            with path.open("rb") as source:
                digest = hashlib.file_digest(source, "sha256").hexdigest()
        except OSError:
            return False
        return digest == expected

    def _download_error(self, exc: BaseException) -> str:
        if isinstance(exc, urllib_error.HTTPError):
            return f"下载失败（HTTP {exc.code}）。"
        return str(exc)[:500] or type(exc).__name__

    def _server_log_tail(self, kind: str) -> str:
        path = self.root / "logs" / f"{kind}.log"
        try:
            with path.open("rb") as source:
                source.seek(max(0, path.stat().st_size - 2048))
                return source.read().decode("utf-8", errors="replace")[-800:]
        except OSError:
            return ""


def manager_for_runtime(runtime: Any | None = None) -> LocalRagModelManager:
    if runtime is None:
        from .bootstrap.runtime import current_runtime

        runtime = current_runtime()
    manager = getattr(runtime, "local_rag_model_manager", None)
    if manager is None:
        manager = LocalRagModelManager(Path(runtime.vault_root))
        runtime.local_rag_model_manager = manager
    return manager


def ensure_local_rag_model_service(kind: str) -> str:
    """Start and wait for a managed model server before a local RAG request."""
    try:
        return manager_for_runtime().ensure_server(kind)
    except RuntimeError as exc:
        raise ValueError(str(exc)) from exc
