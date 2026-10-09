"""User-managed GGUF weights and llama.cpp processes for local retrieval models."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib import error as urllib_error
from urllib import request as urllib_request


EMBEDDING_BASE_URL = "http://127.0.0.1:8080/v1"
RERANKER_BASE_URL = "http://127.0.0.1:8000"
MODEL_KINDS = frozenset({"embedding", "reranker"})
DOWNLOAD_CHUNK_BYTES = 1024 * 1024
DOWNLOAD_TIMEOUT_SECONDS = 60
SERVER_START_TIMEOUT_SECONDS = 120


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
            f"https://huggingface.co/{self.repository}/resolve/"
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

    def __init__(self, vault_root: Path, llama_server: str | None = None) -> None:
        self.vault_root = Path(vault_root).expanduser().resolve()
        self.root = self.vault_root / ".storyide" / "models" / "qwen3-q4_k_m"
        configured = os.getenv("STORYIDE_LLAMA_SERVER", "").strip()
        discovered = llama_server or configured or shutil.which("llama-server")
        self.llama_server = str(Path(discovered).expanduser().resolve()) if discovered else None
        self._lock = threading.RLock()
        self._lifecycle_locks = {kind: threading.Lock() for kind in MANIFESTS}
        self._downloads: dict[str, dict[str, Any]] = {}
        self._processes: dict[str, subprocess.Popen[Any]] = {}
        self._log_handles: dict[str, Any] = {}
        self._verified: set[str] = set()
        self._runtime_errors: dict[str, str] = {}

    def status(self) -> dict[str, Any]:
        engine_available = bool(self.llama_server and Path(self.llama_server).is_file())
        if engine_available and os.name != "nt":
            engine_available = os.access(self.llama_server or "", os.X_OK)
        engine_message = "llama.cpp 已就绪。" if engine_available else (
            "当前安装未包含 llama-server；正式 Docker 镜像内置运行时。"
        )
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
                    "error": (
                        "模型目录包含符号链接，已拒绝访问。"
                        if not storage_safe
                        else str(state.get("error") or "")[:500]
                    ),
                    "runtime_error": self._runtime_errors.get(kind, "")[:500],
                    "service_base_url": manifest.service_base_url,
                }
        return {
            "engine": {"available": engine_available, "message": engine_message},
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

    def ensure_server(self, kind: str) -> str:
        manifest = self._manifest(kind)
        with self._lifecycle_locks[kind]:
            return self._ensure_server_locked(manifest)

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
            if process is None or process.poll() is not None:
                try:
                    process = self._start_server(manifest, target)
                    self._processes[kind] = process
                except OSError as exc:
                    self._runtime_errors[kind] = str(exc)[:500]
                    raise
        try:
            self._wait_until_ready(kind, manifest, process)
        except Exception as exc:
            with self._lock:
                self._runtime_errors[kind] = str(exc)[:500]
            self._stop_process_locked(kind, expected=process)
            raise
        with self._lock:
            self._runtime_errors.pop(kind, None)
        return manifest.service_base_url

    def stop_server(self, kind: str) -> dict[str, Any]:
        self._manifest(kind)
        with self._lifecycle_locks[kind]:
            with self._lock:
                self._runtime_errors.pop(kind, None)
            self._stop_process_locked(kind)
        return self.status()

    def _stop_process_locked(
        self,
        kind: str,
        *,
        expected: subprocess.Popen[Any] | None = None,
    ) -> None:
        with self._lock:
            process = self._processes.get(kind)
            if expected is not None and process is not expected:
                return
        if process is not None:
            if process.poll() is None:
                try:
                    process.terminate()
                except ProcessLookupError:
                    pass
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
            log_handle = self._log_handles.pop(kind, None)
        if log_handle is not None:
            log_handle.close()

    def shutdown(self) -> None:
        for kind in MANIFESTS:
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
                "User-Agent": "StoryIDE/0.4 local-model-downloader",
            }
            if offset:
                headers["Range"] = f"bytes={offset}-"
            request = urllib_request.Request(manifest.url, headers=headers)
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

    def _start_server(self, manifest: ModelManifest, model_path: Path) -> subprocess.Popen[Any]:
        assert self.llama_server is not None
        log_root = self.root / "logs"
        log_root.mkdir(parents=True, exist_ok=True)
        log_handle = (log_root / f"{manifest.kind}.log").open("ab")
        self._log_handles[manifest.kind] = log_handle
        command = [
            self.llama_server,
            "--model",
            str(model_path),
            *manifest.server_arguments,
            "--host",
            "127.0.0.1",
            "--port",
            str(manifest.server_port),
            "--ctx-size",
            "4096",
            "--parallel",
            "1",
            "--no-webui",
        ]
        try:
            return subprocess.Popen(
                command,
                stdin=subprocess.DEVNULL,
                stdout=log_handle,
                stderr=subprocess.STDOUT,
                close_fds=True,
            )
        except OSError:
            log_handle.close()
            self._log_handles.pop(manifest.kind, None)
            raise

    def _wait_until_ready(
        self,
        kind: str,
        manifest: ModelManifest,
        process: subprocess.Popen[Any],
    ) -> None:
        health_url = f"http://127.0.0.1:{manifest.server_port}/health"
        deadline = time.monotonic() + SERVER_START_TIMEOUT_SECONDS
        opener = urllib_request.build_opener(_NoRedirectHandler())
        while time.monotonic() < deadline:
            if process.poll() is not None:
                detail = self._server_log_tail(kind)
                raise RuntimeError(
                    f"{manifest.label} 推理服务启动失败。{detail}".strip()
                )
            request = urllib_request.Request(health_url, headers={"User-Agent": "StoryIDE/0.4"})
            try:
                with opener.open(request, timeout=1) as response:
                    if response.status == 200:
                        return
            except (urllib_error.URLError, TimeoutError, OSError):
                pass
            time.sleep(0.25)
        raise RuntimeError(f"{manifest.label} 推理服务启动超时。")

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
            path.is_symlink()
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
