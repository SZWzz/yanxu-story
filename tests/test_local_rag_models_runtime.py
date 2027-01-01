"""Focused TDD tests for LocalRagModelManager runtime hardening (Wave 1 L01–L03)."""

from __future__ import annotations

import hashlib
import io
import json
import socket
import stat
import subprocess
import sys
import time
from path_links import directory_link
from pathlib import Path
from unittest.mock import Mock

import pytest

from backend import local_rag_models as lrm
from tests.child_process import child_interpreter


def _launch_python_test_server_on_windows(tmp_path, monkeypatch):
    """Windows cannot execute the fixture's Python shebang as a PE binary."""
    if sys.platform != "win32":
        return
    original = subprocess.Popen
    fixture = str((tmp_path / "llama-server").resolve())

    def launch(command, *args, **kwargs):
        if isinstance(command, list) and command and command[0] == fixture:
            command = [child_interpreter(), *command]
        return original(command, *args, **kwargs)

    monkeypatch.setattr(lrm.subprocess, "Popen", launch)


def _write_fake_llama_server(path: Path) -> Path:
    """Create a tiny Python-backed HTTP server mimicking llama-server /health."""
    script = f"""#!{child_interpreter()}
import argparse, http.server, sys
parser = argparse.ArgumentParser()
parser.add_argument("--host", default="127.0.0.1")
parser.add_argument("--port", type=int, required=True)
parser.add_argument("--model", required=False)
parser.add_argument("--ctx-size", required=False)
parser.add_argument("--parallel", required=False)
parser.add_argument("--no-webui", action="store_true")
parser.add_argument("--embedding", action="store_true")
parser.add_argument("--pooling", required=False)
parser.add_argument("--reranking", action="store_true")
parser.add_argument("--version", action="store_true")
args, _ = parser.parse_known_args()
if args.version:
    print("fake-llama-server 0.0.1")
    sys.exit(0)
class Handler(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/health":
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b'{{"status":"ok"}}')
        else:
            self.send_response(404)
            self.end_headers()
    def log_message(self, *a):
        pass
server = http.server.HTTPServer((args.host, args.port), Handler)
server.serve_forever()
"""
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _fake_manifest(kind: str, content: bytes, *, port: int) -> lrm.ModelManifest:
    digest = hashlib.sha256(content).hexdigest()
    base = f"http://127.0.0.1:{port}/v1" if kind == "embedding" else f"http://127.0.0.1:{port}"
    return lrm.ModelManifest(
        kind=kind,
        label=f"Fake {kind}",
        model=f"fake/{kind}",
        repository="fake/repo",
        revision="deadbeef",
        filename=f"fake-{kind}.gguf",
        size_bytes=len(content),
        sha256=digest,
        service_base_url=base,
        server_port=port,
        server_arguments=("--embedding",),
    )


def test_dynamic_ports_avoid_occupied_defaults_and_isolate_both_models(tmp_path, monkeypatch):
    _launch_python_test_server_on_windows(tmp_path, monkeypatch)
    emb_bytes = b"GGUF-EMBED-TEST-DATA"
    rer_bytes = b"GGUF-RERANK-TEST-DATA"
    # Bind two sockets to simulate default 8080/8000 (or chosen defaults) already in use.
    sock_emb = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock_rer = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock_emb.bind(("127.0.0.1", 0))
    sock_rer.bind(("127.0.0.1", 0))
    sock_emb.listen(1)
    sock_rer.listen(1)
    occupied_emb = sock_emb.getsockname()[1]
    occupied_rer = sock_rer.getsockname()[1]
    try:
        manifests = {
            "embedding": _fake_manifest("embedding", emb_bytes, port=occupied_emb),
            "reranker": _fake_manifest("reranker", rer_bytes, port=occupied_rer),
        }
        monkeypatch.setattr(lrm, "MANIFESTS", manifests)
        fake_bin = _write_fake_llama_server(tmp_path / "llama-server")
        manager = lrm.LocalRagModelManager(tmp_path / "vault", llama_server=str(fake_bin))
        manager.root.mkdir(parents=True, exist_ok=True)
        (manager.root / manifests["embedding"].filename).write_bytes(emb_bytes)
        (manager.root / manifests["reranker"].filename).write_bytes(rer_bytes)
        try:
            emb_url = manager.ensure_server("embedding")
            rer_url = manager.ensure_server("reranker")
            assert emb_url.endswith("/v1")
            assert not rer_url.endswith("/v1")
            assert f":{occupied_emb}/" not in emb_url
            assert not rer_url.endswith(f":{occupied_rer}")

            status = manager.status()
            emb_status = status["models"]["embedding"]
            rer_status = status["models"]["reranker"]
            assert emb_status["running"] is True
            assert rer_status["running"] is True
            assert emb_status["port"] is not None
            assert rer_status["port"] is not None
            assert emb_status["port"] != rer_status["port"]
            assert emb_status["service_base_url"] == emb_url
            assert rer_status["service_base_url"] == rer_url
        finally:
            manager.shutdown()
    finally:
        sock_emb.close()
        sock_rer.close()


def test_windows_start_server_passes_create_no_window(tmp_path, monkeypatch):
    emb_bytes = b"GGUF-WIN-TEST"
    manifest = _fake_manifest("embedding", emb_bytes, port=8080)
    monkeypatch.setattr(lrm, "MANIFESTS", {"embedding": manifest})
    fake_bin = _write_fake_llama_server(tmp_path / "llama-server")
    manager = lrm.LocalRagModelManager(tmp_path / "vault", llama_server=str(fake_bin))
    model_path = manager.root / manifest.filename
    model_path.parent.mkdir(parents=True, exist_ok=True)
    model_path.write_bytes(emb_bytes)

    captured_kwargs: dict = {}

    class DummyProc:
        def poll(self):
            return None

    def fake_popen(cmd, **kwargs):
        captured_kwargs.update(kwargs)
        return DummyProc()

    monkeypatch.setattr(lrm.os, "name", "nt")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    monkeypatch.setattr(lrm.subprocess, "Popen", fake_popen)
    try:
        manager._start_server(manifest, model_path, port=19001)
    finally:
        handle = manager._log_handles.pop("embedding", None)
        if handle is not None:
            handle.close()
    assert captured_kwargs.get("creationflags") == 0x08000000


@pytest.mark.parametrize("idle", [True, False])
def test_stop_reason_is_visible_as_soon_as_poll_reports_exit(tmp_path, idle):
    manager = lrm.LocalRagModelManager(tmp_path / "vault")
    process = Mock(spec=subprocess.Popen)
    process.poll.return_value = None
    manager._processes["embedding"] = process

    def wait(*, timeout):
        # A status request may observe exit before wait() returns to the reaper.
        assert manager.status()["models"]["embedding"]["idle_stopped"] is False
        process.poll.return_value = 0
        model = manager.status()["models"]["embedding"]
        assert model["running"] is False
        assert model["idle_stopped"] is idle
        return 0

    process.wait.side_effect = wait
    with manager._lifecycle_locks["embedding"]:
        manager._stop_process_locked("embedding", expected=process, mark_idle_stopped=idle)
    process.wait.assert_called_once()
    assert manager.status()["models"]["embedding"]["idle_stopped"] is idle


def test_idle_timeout_auto_unloads_running_server_and_reports_status(tmp_path, monkeypatch):
    _launch_python_test_server_on_windows(tmp_path, monkeypatch)
    emb_bytes = b"GGUF-IDLE-TEST"
    manifest = _fake_manifest("embedding", emb_bytes, port=0)
    monkeypatch.setattr(lrm, "MANIFESTS", {"embedding": manifest})
    monkeypatch.setenv("STORYIDE_LLAMA_IDLE_TIMEOUT_SECONDS", "0.2")
    monkeypatch.setenv("STORYIDE_LLAMA_BUNDLED", "1")
    fake_bin = _write_fake_llama_server(tmp_path / "llama-server")
    manager = lrm.LocalRagModelManager(tmp_path / "vault", llama_server=str(fake_bin))
    manager.root.mkdir(parents=True, exist_ok=True)
    (manager.root / manifest.filename).write_bytes(emb_bytes)
    try:
        url = manager.ensure_server("embedding")
        assert url.startswith("http://127.0.0.1:")
        st = manager.status()
        assert st["engine"]["binary_source"] == "bundled"
        assert st["engine"]["idle_timeout_seconds"] == pytest.approx(0.2)
        deadline = time.monotonic() + 3.0
        while time.monotonic() < deadline:
            cur = manager.status()["models"]["embedding"]
            if not cur["running"]:
                break
            time.sleep(0.05)
        cur = manager.status()["models"]["embedding"]
        assert cur["running"] is False
        assert cur["idle_stopped"] is True
    finally:
        manager.shutdown()


def test_hf_endpoint_override_and_refuses_http_downgrade(tmp_path, monkeypatch):
    manifest = _fake_manifest("embedding", b"abc", port=8080)
    monkeypatch.setenv("STORYIDE_HF_ENDPOINT", "https://hf-mirror.com/")
    manager = lrm.LocalRagModelManager(tmp_path / "vault")
    assert manager.model_url(manifest).startswith("https://hf-mirror.com/fake/repo/resolve/")

    monkeypatch.setenv("STORYIDE_HF_ENDPOINT", "http://insecure.example.com")
    with pytest.raises(ValueError, match="HTTPS"):
        lrm.LocalRagModelManager(tmp_path / "vault")


def test_import_local_file_verifies_sha256_size_and_symlink_safety(tmp_path, monkeypatch):
    emb_bytes = b"GGUF-LOCAL-IMPORT-PAYLOAD"
    manifest = _fake_manifest("embedding", emb_bytes, port=8080)
    monkeypatch.setattr(lrm, "MANIFESTS", {"embedding": manifest})
    manager = lrm.LocalRagModelManager(tmp_path / "vault")

    # 1. Bad SHA-256 rejected and leaves no stray files.
    bad_bytes = b"X" * len(emb_bytes)
    with pytest.raises(ValueError, match="SHA-256"):
        manager.import_local_file("embedding", io.BytesIO(bad_bytes))
    assert not (manager.root / manifest.filename).exists()
    assert not (manager.root / f"{manifest.filename}.part").exists()

    # 2. Oversized stream rejected and cleaned up.
    with pytest.raises(ValueError, match="大小"):
        manager.import_local_file("embedding", io.BytesIO(emb_bytes + b"!"))
    assert not (manager.root / manifest.filename).exists()
    assert not (manager.root / f"{manifest.filename}.part").exists()

    # 3. Valid stream succeeds atomically and marks downloaded.
    status = manager.import_local_file("embedding", io.BytesIO(emb_bytes))
    assert status["models"]["embedding"]["downloaded"] is True
    assert (manager.root / manifest.filename).read_bytes() == emb_bytes

    # 4. Symlinked models directory rejected.
    sym_vault = tmp_path / "sym-vault"
    target_dir = tmp_path / "elsewhere"
    target_dir.mkdir()
    (sym_vault / ".storyide").mkdir(parents=True)
    directory_link(sym_vault / ".storyide" / "models", target_dir)
    sym_manager = lrm.LocalRagModelManager(sym_vault)
    with pytest.raises(ValueError, match="符号链接"):
        sym_manager.import_local_file("embedding", io.BytesIO(emb_bytes))
    assert list(target_dir.iterdir()) == []


def test_http_import_local_rag_model_endpoint(tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from backend.http.routers import context as ctx_router

    emb_bytes = b"GGUF-HTTP-IMPORT-PAYLOAD"
    manifest = _fake_manifest("embedding", emb_bytes, port=8080)
    monkeypatch.setattr(lrm, "MANIFESTS", {"embedding": manifest})
    manager = lrm.LocalRagModelManager(tmp_path / "vault")
    monkeypatch.setattr(ctx_router, "manager_for_runtime", lambda runtime=None: manager)

    app = FastAPI()
    app.include_router(ctx_router.api_router, prefix="/api")
    client = TestClient(app)

    bad = client.post(
        "/api/story/local-rag-models/embedding/import",
        files={"file": ("bad.gguf", b"X" * len(emb_bytes), "application/octet-stream")},
    )
    assert bad.status_code == 400
    assert "SHA-256" in bad.json()["detail"]

    unknown = client.post(
        "/api/story/local-rag-models/unknown/import",
        files={"file": ("a.gguf", emb_bytes, "application/octet-stream")},
    )
    assert unknown.status_code == 404

    ok = client.post(
        "/api/story/local-rag-models/embedding/import",
        files={"file": ("good.gguf", emb_bytes, "application/octet-stream")},
    )
    assert ok.status_code == 200
    assert ok.json()["models"]["embedding"]["downloaded"] is True
