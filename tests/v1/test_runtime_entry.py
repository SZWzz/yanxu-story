import json
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen

from storyos import __main__ as engine_main


def test_runtime_entry_defaults_to_loopback_and_accepts_explicit_host(monkeypatch):
    monkeypatch.setattr(sys, "argv", ["storyos-engine", "--project", str(Path("book"))])
    assert engine_main._arguments().host == "127.0.0.1"
    monkeypatch.setattr(sys, "argv", ["storyos-engine", "--project", "book", "--host", "0.0.0.0"])
    assert engine_main._arguments().host == "0.0.0.0"


def test_docker_runtime_uses_container_bind_address():
    root = Path(__file__).parents[2]
    dockerfile = root.joinpath("Dockerfile").read_text(encoding="utf-8")
    assert '"--host", "0.0.0.0"' in dockerfile
    compose = root.joinpath("compose.yaml").read_text(encoding="utf-8")
    assert '"127.0.0.1:${STORYOS_PORT:-8765}:8765"' in compose


def test_docker_runtime_defaults_to_a_chinese_pypi_mirror_with_override():
    root = Path(__file__).parents[2]
    dockerfile = root.joinpath("Dockerfile").read_text(encoding="utf-8")
    assert "ARG PIP_INDEX_URL=https://pypi.tuna.tsinghua.edu.cn/simple" in dockerfile
    assert "ENV PIP_INDEX_URL=${PIP_INDEX_URL}" in dockerfile


def test_stdlib_runtime_keeps_artifact_metadata_on_api_route(tmp_path):
    root = Path(__file__).parents[2]
    token = "runtime-entry-test-token-1234567890"
    process = subprocess.Popen(
        [sys.executable, "-m", "storyos", "--project", str(tmp_path / "project"), "--port", "0", "--token", token],
        cwd=root,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        ready = json.loads(process.stdout.readline())
        base = f"http://127.0.0.1:{ready['port']}"

        def request(path, payload=None):
            body = None if payload is None else json.dumps(payload).encode("utf-8")
            request_obj = Request(
                base + path,
                data=body,
                method="POST" if body is not None else "GET",
                headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
            )
            with urlopen(request_obj, timeout=5) as response:
                return response.status, json.loads(response.read())

        status, exported = request("/api/v1/exports", {"kind": "manuscript", "format": "markdown"})
        assert status == 202
        artifact_id = exported["artifact"]["id"]
        status, metadata = request(f"/api/v1/artifacts/{artifact_id}/meta")
        assert status == 200 and metadata["artifact"]["id"] == artifact_id
    finally:
        process.terminate()
        process.wait(timeout=5)
