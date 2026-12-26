#!/usr/bin/env python3
"""Download, verify, and stage the bundled `llama-server` runtime for desktop builds.

Uses only the Python standard library and verifies SHA-256 against
`desktop/scripts/llama_server_lock.json`. Rejects zip-slip paths, absolute paths,
and symlinks escaping the extraction directory.
"""

from __future__ import annotations

import argparse
import fnmatch
import hashlib
import json
import os
import platform as py_platform
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path, PurePosixPath

SCRIPT_DIR = Path(__file__).resolve().parent
REPO_ROOT = SCRIPT_DIR.parents[1]
LOCK_FILE = SCRIPT_DIR / "llama_server_lock.json"
DEFAULT_DEST = REPO_ROOT / "desktop" / "resources" / "llama"
LICENSE_FALLBACK = REPO_ROOT / "docs" / "licenses" / "llama-cpp-MIT.txt"


def _sha256_file(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def _matches_any(name: str, patterns: list[str]) -> bool:
    return any(fnmatch.fnmatch(name, pat) for pat in patterns)


def _validate_member_name(name: str) -> PurePosixPath:
    if "\x00" in name:
        raise SystemExit(f"unsafe archive entry (NUL byte): {name!r}")
    normalized = name.replace("\\", "/")
    if normalized.startswith("/") or (len(normalized) >= 2 and normalized[1] == ":"):
        raise SystemExit(f"unsafe archive entry (absolute path): {name!r}")
    pure = PurePosixPath(normalized)
    if any(part == ".." for part in pure.parts):
        raise SystemExit(f"unsafe archive entry (path traversal): {name!r}")
    return pure


def _safe_extract_archive(archive_path: Path, staging_dir: Path) -> None:
    staging_resolved = staging_dir.resolve()
    lower = archive_path.name.lower()
    if lower.endswith(".zip"):
        with zipfile.ZipFile(archive_path, "r") as zf:
            for info in zf.infolist():
                pure = _validate_member_name(info.filename)
                if not pure.parts or info.is_dir():
                    continue
                mode = info.external_attr >> 16
                if stat.S_ISLNK(mode):
                    raise SystemExit(f"unsafe zip symlink entry rejected: {info.filename!r}")
                target = (staging_resolved / Path(*pure.parts)).resolve()
                if staging_resolved not in target.parents and target != staging_resolved:
                    raise SystemExit(f"zip entry escapes staging directory: {info.filename!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info, "r") as src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                if mode & 0o111:
                    target.chmod(target.stat().st_mode | 0o755)
    elif lower.endswith(".tar.gz") or lower.endswith(".tgz"):
        with tarfile.open(archive_path, "r:gz") as tf:
            for member in tf.getmembers():
                pure = _validate_member_name(member.name)
                if not pure.parts or member.isdir():
                    continue
                if member.issym() or member.islnk():
                    link_target = member.linkname.replace("\\", "/")
                    if link_target.startswith("/") or ".." in PurePosixPath(link_target).parts:
                        raise SystemExit(
                            f"unsafe tar link entry rejected: {member.name!r} -> {member.linkname!r}"
                        )
                    target = (staging_resolved / Path(*pure.parts)).resolve()
                    if staging_resolved not in target.parents:
                        raise SystemExit(f"tar link escapes staging directory: {member.name!r}")
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if target.exists() or target.is_symlink():
                        target.unlink()
                    os.symlink(link_target, target)
                    continue
                if not member.isfile():
                    continue
                target = (staging_resolved / Path(*pure.parts)).resolve()
                if staging_resolved not in target.parents and target != staging_resolved:
                    raise SystemExit(f"tar entry escapes staging directory: {member.name!r}")
                target.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src is None:
                    continue
                with src, target.open("wb") as dst:
                    shutil.copyfileobj(src, dst)
                if member.mode & 0o111:
                    target.chmod(target.stat().st_mode | 0o755)
    else:
        raise SystemExit(f"unsupported archive format: {archive_path.name}")


def _host_platform_arch() -> tuple[str, str]:
    sys_name = sys.platform
    if sys_name == "darwin":
        plat = "darwin"
    elif sys_name == "win32":
        plat = "win32"
    else:
        plat = "linux"
    machine = py_platform.machine().lower()
    if machine in {"arm64", "aarch64"}:
        arch = "arm64"
    else:
        arch = "x64"
    return plat, arch


def _check_macos_rpaths(binary: Path) -> None:
    if sys.platform != "darwin" or not shutil.which("otool"):
        return
    result = subprocess.run(
        ["otool", "-L", str(binary)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )
    if result.returncode != 0:
        return
    for line in result.stdout.splitlines()[1:]:
        dep = line.strip().split(" ", 1)[0]
        if dep.startswith("/opt/") or dep.startswith("/Users/") or dep.startswith("/Volumes/"):
            raise SystemExit(f"macOS binary references non-portable path: {dep}")


def prepare_from_archive(
    *,
    lock: dict,
    target: str,
    archive_path: Path,
    dest: Path,
    clean: bool = False,
    run_smoke: bool = True,
) -> dict:
    if target not in lock.get("targets", {}):
        raise SystemExit(f"unknown target {target!r}; expected one of {list(lock.get('targets', {}))}")
    spec = lock["targets"][target]
    expected_sha = str(spec["archive_sha256"]).lower()
    actual_sha = _sha256_file(archive_path).lower()
    if actual_sha != expected_sha:
        raise SystemExit(
            f"SHA-256 mismatch for {archive_path.name}: expected {expected_sha}, got {actual_sha}"
        )

    plat, arch = target.split("-", 1)
    binary_name = spec["binary_name"]
    patterns = list(spec["file_patterns"])

    if clean and dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="yanxu-llama-extract-") as tmp_dir:
        staging = Path(tmp_dir)
        _safe_extract_archive(archive_path, staging)

        copied_files: list[str] = []
        # Walk extracted files and keep only binary, required shared libs, metal shader, and license.
        for candidate in sorted(staging.rglob("*")):
            if candidate.is_dir():
                continue
            if not _matches_any(candidate.name, patterns):
                continue
            target_file = dest / candidate.name
            if target_file.exists() or target_file.is_symlink():
                target_file.unlink()
            if candidate.is_symlink():
                os.symlink(os.readlink(candidate), target_file)
            else:
                shutil.copy2(candidate, target_file)
            if candidate.name == binary_name and plat != "win32":
                target_file.chmod(target_file.stat().st_mode | 0o755)
            copied_files.append(candidate.name)

    binary_path = dest / binary_name
    if not binary_path.is_file():
        raise SystemExit(f"expected binary {binary_name!r} not found in {archive_path.name}")

    # Always ensure MIT license text travels alongside the binary.
    if not any(name.upper().startswith("LICENSE") for name in copied_files) and LICENSE_FALLBACK.is_file():
        shutil.copy2(LICENSE_FALLBACK, dest / "LICENSE")
        copied_files.append("LICENSE")

    host_plat, host_arch = _host_platform_arch()
    if run_smoke and plat == host_plat and arch == host_arch:
        if plat == "darwin":
            _check_macos_rpaths(binary_path)
        res = subprocess.run(
            [str(binary_path), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=False,
        )
        if res.returncode != 0:
            raise SystemExit(f"llama-server --version failed ({res.returncode}): {res.stderr or res.stdout}")

    build_info = {
        "platform": plat,
        "arch": arch,
        "repository": lock.get("repository"),
        "release_tag": lock.get("release_tag"),
        "license": lock.get("license"),
        "archive_sha256": actual_sha,
        "binary": binary_name,
        "files": sorted(set(copied_files)),
    }
    (dest / "build-info.json").write_text(
        json.dumps(build_info, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return build_info


def verify_staged(dest: Path, target: str, lock: dict) -> dict:
    spec = lock["targets"][target]
    info_path = dest / "build-info.json"
    if not info_path.is_file():
        raise SystemExit(f"missing {info_path}")
    info = json.loads(info_path.read_text(encoding="utf-8"))
    if info.get("release_tag") != lock.get("release_tag"):
        raise SystemExit(f"release_tag drift: {info.get('release_tag')!r} != {lock.get('release_tag')!r}")
    if info.get("archive_sha256") != spec["archive_sha256"]:
        raise SystemExit("archive_sha256 mismatch against lockfile")
    binary_path = dest / spec["binary_name"]
    if not binary_path.is_file():
        raise SystemExit(f"missing binary: {binary_path}")
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--platform", choices=("darwin", "win32", "linux"), default=None)
    parser.add_argument("--arch", choices=("arm64", "x64"), default=None)
    parser.add_argument("--dest", type=Path, default=DEFAULT_DEST)
    parser.add_argument("--clean", action="store_true")
    parser.add_argument("--verify-only", action="store_true")
    parser.add_argument("--from-archive", type=Path, default=None)
    parser.add_argument("--skip-smoke", action="store_true")
    args = parser.parse_args(argv)

    host_plat, host_arch = _host_platform_arch()
    plat = args.platform or host_plat
    arch = args.arch or host_arch
    target = f"{plat}-{arch}"

    lock = json.loads(LOCK_FILE.read_text(encoding="utf-8"))
    if args.verify_only:
        info = verify_staged(args.dest, target, lock)
        print(f"llama-server OK: {target} {info['release_tag']} ({len(info['files'])} files)")
        return 0

    if args.from_archive is not None:
        info = prepare_from_archive(
            lock=lock,
            target=target,
            archive_path=args.from_archive,
            dest=args.dest,
            clean=args.clean,
            run_smoke=not args.skip_smoke,
        )
        print(f"staged llama-server from archive: {target} {info['release_tag']} ({len(info['files'])} files)")
        return 0

    spec = lock["targets"].get(target)
    if not spec:
        raise SystemExit(f"target {target!r} is not defined in {LOCK_FILE}")
    url = spec["url"]
    if not url.startswith("https://"):
        raise SystemExit(f"refusing non-HTTPS download URL: {url}")

    with tempfile.TemporaryDirectory(prefix="yanxu-llama-dl-") as tmp_dir:
        suffix = ".zip" if url.endswith(".zip") else ".tar.gz"
        archive_path = Path(tmp_dir) / f"llama-{lock['release_tag']}-{target}{suffix}"
        print(f"downloading {url} ...")
        req = urllib.request.Request(url, headers={"User-Agent": "YanxuStory/prepare-llama-server"})
        with urllib.request.urlopen(req, timeout=180) as resp, archive_path.open("wb") as out:
            shutil.copyfileobj(resp, out)
        info = prepare_from_archive(
            lock=lock,
            target=target,
            archive_path=archive_path,
            dest=args.dest,
            clean=args.clean,
            run_smoke=not args.skip_smoke,
        )
        print(f"staged llama-server: {target} {info['release_tag']} ({len(info['files'])} files)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
