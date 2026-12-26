"""Offline packaging & security tests for bundled llama-server assets (Wave 1 L04)."""

from __future__ import annotations

import hashlib
import importlib.util
import io
import json
import tarfile
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
LOCK_PATH = ROOT / "desktop" / "scripts" / "llama_server_lock.json"
SCRIPT_PATH = ROOT / "desktop" / "scripts" / "prepare-llama-server.py"


def _load_script():
    assert SCRIPT_PATH.is_file(), "desktop/scripts/prepare-llama-server.py must exist"
    spec = importlib.util.spec_from_file_location("prepare_llama_server", SCRIPT_PATH)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(module)
    return module


def test_lockfile_has_all_four_targets_and_real_sha256():
    assert LOCK_PATH.is_file(), "desktop/scripts/llama_server_lock.json must exist"
    lock = json.loads(LOCK_PATH.read_text(encoding="utf-8"))
    assert lock["license"] == "MIT"
    assert lock["repository"] == "ggml-org/llama.cpp"
    assert lock["release_tag"].startswith("b")
    for target in ("darwin-arm64", "darwin-x64", "win32-x64", "linux-x64"):
        entry = lock["targets"][target]
        assert entry["url"].startswith("https://github.com/ggml-org/llama.cpp/releases/download/")
        assert "cuda" not in entry["url"].lower()
        sha = entry["archive_sha256"]
        assert len(sha) == 64 and all(c in "0123456789abcdef" for c in sha), f"invalid sha256 for {target}: {sha}"
        assert entry["binary_name"] == ("llama-server.exe" if target.startswith("win32") else "llama-server")
        assert entry["file_patterns"], f"empty file_patterns for {target}"


def test_license_and_notices_include_llama_cpp():
    mit_path = ROOT / "docs" / "licenses" / "llama-cpp-MIT.txt"
    assert mit_path.is_file(), "docs/licenses/llama-cpp-MIT.txt must exist"
    assert "MIT License" in mit_path.read_text(encoding="utf-8")

    backend_notices = (ROOT / "docs" / "licenses" / "yanxu-story-backend-third-party-notices.md").read_text(
        encoding="utf-8"
    )
    assert "llama.cpp" in backend_notices

    notice = (ROOT / "NOTICE").read_text(encoding="utf-8")
    assert "llama.cpp" in notice


def test_prepare_script_rejects_zip_slip_and_bad_sha256_and_writes_build_info(tmp_path):
    mod = _load_script()

    # 1. Valid tar.gz extracts binary + dylib + LICENSE and writes build-info.json.
    good_tar = tmp_path / "good.tar.gz"
    with tarfile.open(good_tar, "w:gz") as tf:
        for name, data, mode in (
            ("build/bin/llama-server", b"#!/bin/sh\necho llama\n", 0o755),
            ("build/bin/libllama.dylib", b"dylib-bytes", 0o644),
            ("build/bin/LICENSE", b"MIT License\n", 0o644),
            ("build/bin/unrelated-tool", b"skip-me", 0o755),
        ):
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mode = mode
            tf.addfile(info, io.BytesIO(data))
    good_sha = hashlib.sha256(good_tar.read_bytes()).hexdigest()
    fake_lock = {
        "repository": "ggml-org/llama.cpp",
        "release_tag": "btest",
        "license": "MIT",
        "targets": {
            "darwin-arm64": {
                "url": "https://example.invalid/good.tar.gz",
                "archive_sha256": good_sha,
                "binary_name": "llama-server",
                "file_patterns": ["llama-server", "libllama*", "LICENSE"],
            }
        },
    }
    dest = tmp_path / "out"
    mod.prepare_from_archive(
        lock=fake_lock,
        target="darwin-arm64",
        archive_path=good_tar,
        dest=dest,
        clean=True,
        run_smoke=False,
    )
    assert (dest / "llama-server").is_file()
    assert (dest / "libllama.dylib").is_file()
    assert (dest / "LICENSE").is_file()
    assert not (dest / "unrelated-tool").exists()
    build_info = json.loads((dest / "build-info.json").read_text(encoding="utf-8"))
    assert build_info["platform"] == "darwin"
    assert build_info["arch"] == "arm64"
    assert build_info["release_tag"] == "btest"
    assert build_info["archive_sha256"] == good_sha
    assert "llama-server" in build_info["files"]

    # 2. Tampered SHA-256 rejected.
    bad_lock = json.loads(json.dumps(fake_lock))
    bad_lock["targets"]["darwin-arm64"]["archive_sha256"] = "0" * 64
    with pytest.raises(SystemExit):
        mod.prepare_from_archive(
            lock=bad_lock,
            target="darwin-arm64",
            archive_path=good_tar,
            dest=tmp_path / "out-bad-sha",
            clean=True,
            run_smoke=False,
        )

    # 3. Zip-slip entry rejected.
    slip_zip = tmp_path / "slip.zip"
    with zipfile.ZipFile(slip_zip, "w") as zf:
        zf.writestr("../escape/llama-server", b"evil")
    slip_sha = hashlib.sha256(slip_zip.read_bytes()).hexdigest()
    slip_lock = json.loads(json.dumps(fake_lock))
    slip_lock["targets"]["darwin-arm64"]["archive_sha256"] = slip_sha
    with pytest.raises(SystemExit):
        mod.prepare_from_archive(
            lock=slip_lock,
            target="darwin-arm64",
            archive_path=slip_zip,
            dest=tmp_path / "out-slip",
            clean=True,
            run_smoke=False,
        )
