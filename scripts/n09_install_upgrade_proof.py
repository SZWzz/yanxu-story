#!/usr/bin/env python3
"""Build a wheel and exercise its installed entry point outside the source tree."""

from __future__ import annotations

import glob
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[1]
CLAIMS: list[dict[str, Any]] = []
ENTRYPOINT_CALL = (
    "import importlib.metadata,sys; "
    "sys.argv=['storyide', *sys.argv[1:]]; "
    "entry=next(ep for ep in importlib.metadata.entry_points(group='console_scripts') "
    "if ep.name=='storyide'); "
    "result=entry.load()(); "
    "raise SystemExit(result if isinstance(result,int) else 0)"
)


def claim(name: str, ok: bool, detail: Any) -> None:
    CLAIMS.append({"claim": name, "ok": bool(ok), "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}", flush=True)


def run(cmd: list[str], *, cwd: Path, env: dict[str, str], timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd,
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def request_json(url: str, timeout: float = 10) -> tuple[int, Any]:
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            body = response.read().decode("utf-8", "replace")
            return int(response.status), json.loads(body) if body else None
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", "replace")
        try:
            return int(exc.code), json.loads(body)
        except json.JSONDecodeError:
            return int(exc.code), body[:300]
    except OSError as exc:
        return 0, f"{type(exc).__name__}: {exc}"


def entrypoint_call(cwd: Path, env: dict[str, str], *args: str) -> subprocess.CompletedProcess[str]:
    return run([sys.executable, "-c", ENTRYPOINT_CALL, *args], cwd=cwd, env=env)


def main() -> int:
    work = Path(tempfile.mkdtemp(prefix="storyide-n09-wheel-")).resolve()
    build_dir = work / "build"
    site = work / "installed"
    run_dir = work / "outside-repository"
    for path in (build_dir, site, run_dir):
        path.mkdir(parents=True)
    server: subprocess.Popen[bytes] | None = None
    server_log = None
    wheel: Path | None = None
    try:
        print("[1/5] Build and install wheel into an isolated target")
        built = run(
            [sys.executable, "-m", "pip", "wheel", "--no-deps", str(REPO), "-w", str(build_dir)],
            cwd=run_dir,
            env=dict(os.environ),
        )
        wheels = glob.glob(str(build_dir / "*.whl"))
        if not wheels:
            print(built.stderr[-3000:], file=sys.stderr)
            return 2
        wheel = Path(wheels[0])
        installed = run(
            [sys.executable, "-m", "pip", "install", "--no-deps", "--target", str(site), str(wheel)],
            cwd=run_dir,
            env=dict(os.environ),
        )
        if installed.returncode != 0:
            print(installed.stderr[-3000:], file=sys.stderr)
            return 2

        config = run_dir / "config.yaml"
        config.write_text((REPO / "config.yaml").read_text(encoding="utf-8"), encoding="utf-8")
        port = free_port()
        env = dict(os.environ)
        env.update(
            {
                "PYTHONPATH": str(site),
                "STORYIDE_CONFIG_FILE": str(config),
                "NOTES_DIR": str(run_dir / "vault"),
                "PLUGINS_DIR": str(run_dir / "plugins"),
                "PORT": str(port),
                "AUTHENTICATION_ENABLED": "false",
                "STORYIDE_PROVIDER_CONFIG_FILE": str(run_dir / "providers.json"),
                "OPENCODE_AUTH_FILE": str(run_dir / "opencode-auth.json"),
            }
        )
        env.pop("PYTHONHOME", None)

        print("[2/5] Start the installed storyide entry point from an external directory")
        server_log = open(work / "storyide.log", "wb")
        server = subprocess.Popen(
            [sys.executable, "-c", ENTRYPOINT_CALL],
            cwd=run_dir,
            env=env,
            stdout=server_log,
            stderr=server_log,
        )
        base = f"http://127.0.0.1:{port}"
        deadline = time.time() + 40
        health = (0, "not started")
        while time.time() < deadline:
            if server.poll() is not None:
                break
            health = request_json(f"{base}/health")
            if health[0] == 200:
                break
            time.sleep(0.2)
        claim("installed entry point starts /health", health[0] == 200, health)
        import_probe = run(
            [sys.executable, "-c", "import backend.main as m; print(m.__file__)"],
            cwd=run_dir,
            env=env,
        )
        claim(
            "backend.main resolves to the installed wheel",
            import_probe.returncode == 0 and import_probe.stdout.strip().startswith(str(site)),
            import_probe.stdout.strip(),
        )

        vault = run_dir / "vault"
        sample_code = (
            "from backend.story_state import StoryStateStore; "
            "from backend.story_backup import create_story_backup; "
            "from pathlib import Path; "
            f"root=Path({str(vault)!r}); store=StoryStateStore(root, project_id='n09'); "
            "store.create_entity(kind='character', name='安装态角色'); "
            f"create_story_backup(store, root, Path({str(run_dir / 'project.zip')!r}))"
        )
        sample = run([sys.executable, "-c", sample_code], cwd=run_dir, env=env)
        claim("installed package writes an isolated project backup fixture", sample.returncode == 0, sample.stderr[-300:])

        print("[3/5] Stop service before explicit maintenance commands")
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        if server_log is not None:
            server_log.close()
            server_log = None

        print("[4/5] Installed diagnosis, preflight, upgrade copy, and ZIP restore")
        project_id = "n09"
        diagnose = entrypoint_call(
            run_dir, env, "diagnose", "--vault-root", str(vault), "--project-id", project_id
        )
        try:
            diagnosis = json.loads(diagnose.stdout)
        except json.JSONDecodeError:
            diagnosis = {"error": diagnose.stdout[-300:], "stderr": diagnose.stderr[-300:]}
        claim("installed CLI read-only diagnose", diagnose.returncode == 0 and diagnosis.get("status") == "supported", diagnosis.get("status"))

        preflight = entrypoint_call(
            run_dir, env, "preflight", "--vault-root", str(vault), "--project-id", project_id
        )
        try:
            preflight_report = json.loads(preflight.stdout)
        except json.JSONDecodeError:
            preflight_report = {"error": preflight.stdout[-300:], "stderr": preflight.stderr[-300:]}
        claim(
            "installed CLI preflight leaves source DB hash unchanged",
            preflight.returncode == 0
            and preflight_report.get("source_sha256_before") == preflight_report.get("source_sha256_after"),
            {
                "status": preflight_report.get("status"),
                "before": preflight_report.get("source_sha256_before"),
                "after": preflight_report.get("source_sha256_after"),
            },
        )

        target = run_dir / "upgraded-vault"
        raw_backup = run_dir / "pre-upgrade.sqlite3"
        upgrade = entrypoint_call(
            run_dir, env,
            "upgrade", "--vault-root", str(vault), "--project-id", project_id,
            "--target", str(target), "--backup", str(raw_backup),
        )
        try:
            upgrade_report = json.loads(upgrade.stdout)
        except json.JSONDecodeError:
            upgrade_report = {"error": upgrade.stdout[-300:], "stderr": upgrade.stderr[-300:]}
        claim(
            "installed CLI creates recoverable migrated copy",
            upgrade.returncode == 0 and upgrade_report.get("status") == "upgraded_copy"
            and target.is_dir() and raw_backup.is_file(),
            {"returncode": upgrade.returncode, "status": upgrade_report.get("status")},
        )

        restored = run_dir / "restored-vault"
        restore = entrypoint_call(
            run_dir, env,
            "restore", str(run_dir / "project.zip"), "--target", str(restored), "--project-id", project_id,
        )
        try:
            restore_report = json.loads(restore.stdout)
        except json.JSONDecodeError:
            restore_report = {"error": restore.stdout[-300:], "stderr": restore.stderr[-300:]}
        restored_check = run(
            [sys.executable, "-c", "from backend.story_state import StoryStateStore; import sys; s=StoryStateStore(sys.argv[1], project_id='n09'); print(s.list_entities(kind='character')[0]['name'])", str(restored)],
            cwd=run_dir,
            env=env,
        )
        claim(
            "installed CLI ZIP restore is readable in the installed package",
            restore.returncode == 0 and restored_check.returncode == 0
            and "安装态角色" in restored_check.stdout,
            {"status": restore_report.get("status"), "readback": restored_check.stdout.strip()},
        )

        print("[5/5] Summary")
        report = {
            "fixture": "n09-installed-wheel-v1",
            "python": sys.version.split()[0],
            "platform": sys.platform,
            "wheel": wheel.name,
            "workdir_outside_repository": True,
            "vault_outside_repository": True,
            "claims": CLAIMS,
            "ok": all(item["ok"] for item in CLAIMS),
        }
        report_path = REPO / "docs/implementation/fixtures/n09-installed-wheel.json"
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"report: {report_path}")
        return 0 if report["ok"] else 1
    finally:
        if server is not None and server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=10)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait(timeout=5)
        if server_log is not None:
            server_log.close()
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
