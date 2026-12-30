#!/usr/bin/env python3
"""Smoke-test the sidecar the way the desktop app launches it.

Checks, from a temporary working directory **outside** the repository:

* the process starts without the checkout (frozen build) or with the project
  interpreter (development build);
* ``/health`` reports a healthy workspace **and** a built UI;
* ``/`` serves the real Vite bundle, not the "UI not built" page;
* ``/api/config`` reports the absolute workspace root that was passed in;
* the vault's ``.storyide`` state is created under that root — never inside the
  install directory or the current working directory;
* ``SIGTERM`` shuts the process down within the deadline.

Exit code 0 means every check passed; any failure prints the observed value and
returns non-zero. Nothing here touches ``data/.storyide``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
import signal
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SIDECAR = REPO_ROOT / "desktop" / "resources" / "sidecar"
HEALTH_TIMEOUT_S = 120
SHUTDOWN_TIMEOUT_S = 20


def _free_port() -> int:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _get(url: str, timeout: float = 10.0):
    with urllib.request.urlopen(url, timeout=timeout) as response:
        return response.status, response.read()


def _wait_for_health(base: str, child: subprocess.Popen) -> dict:
    deadline = time.time() + HEALTH_TIMEOUT_S
    last = "never answered"
    while time.time() < deadline:
        if child.poll() is not None:
            raise SystemExit(f"sidecar exited before health (code {child.returncode})")
        try:
            status, body = _get(f"{base}/health", timeout=3.0)
            if status == 200:
                payload = json.loads(body)
                if payload.get("status") == "healthy" and payload.get("ui", {}).get("built"):
                    return payload
                last = json.dumps(payload, ensure_ascii=False)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            last = f"{type(exc).__name__}: {exc}"
        time.sleep(0.25)
    raise SystemExit(f"health gate timed out; last observation: {last}")


def _json_call(method: str, url: str, payload: dict | None = None, timeout: float = 30.0):
    data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
    request = urllib.request.Request(
        url, data=data, method=method, headers={"content-type": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return response.status, json.loads(response.read().decode("utf-8") or "{}")


def _plan_loop(base: str, workspace: Path) -> None:
    """HUP-17/AC36：在**冻结二进制**里跑一次短 Plan 闭环（临时 vault + 本机桩）。"""

    stub_port = _free_port()
    stub = subprocess.Popen(
        [
            sys.executable,
            str(REPO_ROOT / "tests" / "stub_openai_server.py"),
            "--port",
            str(stub_port),
            "--text",
            "雨夜旧站台，丙示例没有撑伞。",
            "--delay",
            "0",
        ],
        cwd=REPO_ROOT,
        env={**os.environ, "PYTHONPATH": str(REPO_ROOT), "PYTHONIOENCODING": "utf-8"},
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        deadline = time.time() + 20
        while time.time() < deadline:
            try:
                status, _ = _json_call("GET", f"http://127.0.0.1:{stub_port}/v1/models", timeout=2)
                if status == 200:
                    break
            except Exception:  # noqa: BLE001 - still starting
                time.sleep(0.1)
        else:
            raise SystemExit("plan loop: stub provider never answered")

        status, config = _json_call("GET", f"{base}/api/config")
        project = config["story"]["projectId"]
        status, _ = _json_call(
            "PUT",
            f"{base}/api/story/model-settings?project_id={project}",
            {
                "provider": "openai",
                "base_url": f"http://127.0.0.1:{stub_port}/v1",
                "model": "stub-writer",
                "api_key": "sk-sidecar-plan-smoke",
                "timeout_seconds": 30,
            },
        )
        if status != 200:
            raise SystemExit("plan loop: model settings were not accepted")
        _json_call("POST", f"{base}/api/projects/{project}/agent/plans/enable", {})
        status, session = _json_call(
            "POST", f"{base}/api/agent/sessions?project_id={project}", {"title": "sidecar-plan"}
        )
        status, created = _json_call(
            "POST",
            f"{base}/api/projects/{project}/agent/plans",
            {
                "session_id": session["id"],
                "title": "sidecar 短计划",
                "goal": "读一句资料并给待审提纲。",
                "steps": [
                    {"title": "读取资料", "instruction": "只读，复述一句。"},
                    {"title": "给提纲", "instruction": "给三行提纲。"},
                ],
                "request_id": "sidecar-plan-create",
            },
        )
        if status != 200:
            raise SystemExit(f"plan loop: create returned {status}")
        plan = created["plan"]
        status, reviewed = _json_call(
            "POST",
            f"{base}/api/projects/{project}/agent/plans/{plan['plan_id']}/review",
            {
                "expected_control_version": plan["control_version"],
                "request_id": "sidecar-plan-review",
            },
        )
        if status != 200:
            raise SystemExit(f"plan loop: review returned {status}")
        plan = reviewed["plan"]
        status, approved = _json_call(
            "POST",
            f"{base}/api/projects/{project}/agent/plans/{plan['plan_id']}/approve",
            {
                "expected_control_version": plan["control_version"],
                "request_id": "sidecar-plan-approve",
                "decision_id": "sidecar-plan-approval",
            },
        )
        if status != 200:
            raise SystemExit(f"plan loop: approve returned {status}")
        _json_call(
            "POST", f"{base}/api/projects/{project}/agent/plans/{plan['plan_id']}/execute", {}
        )
        deadline = time.time() + 120
        final = None
        while time.time() < deadline:
            status, body = _json_call(
                "GET", f"{base}/api/projects/{project}/agent/plans/{plan['plan_id']}"
            )
            final = body["plan"]
            if final["status"] in {"completed", "failed", "cancelled", "paused"}:
                break
            time.sleep(0.25)
        if final is None or final["status"] != "completed":
            try:
                _, events = _json_call(
                    "GET",
                    f"{base}/api/projects/{project}/agent/plans/{plan['plan_id']}/events",
                )
                tail_events = [
                    (event.get("type"), event.get("payload", {}).get("reason"))
                    for event in events.get("events", [])[-6:]
                ]
            except Exception as exc:  # noqa: BLE001
                tail_events = [("events_unreadable", type(exc).__name__)]
            raise SystemExit(
                "plan loop: plan did not complete: "
                f"{final and final['status']} reason={final and final.get('reason')!r} "
                f"events={tail_events}"
            )
        _, steps = _json_call(
            "GET",
            f"{base}/api/projects/{project}/agent/plans/{plan['plan_id']}/steps",
        )
        if [row["state"] for row in steps["steps"]] != ["accepted", "accepted"]:
            raise SystemExit(f"plan loop: steps not accepted: {steps}")
        if not any(row.get("artifact_id") for row in steps["steps"]):
            raise SystemExit("plan loop: no readable artifact")
        print("smoke: frozen Plan loop completed (2 steps accepted, artifact recorded)")
    finally:
        if stub.poll() is None:
            stub.kill()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--command",
        default=None,
        help="sidecar executable (default: desktop/resources/sidecar/yanxu-sidecar)",
    )
    parser.add_argument("--python", default=None, help="run the dev launcher with this interpreter")
    parser.add_argument("--keep", action="store_true", help="keep the temporary workspace for inspection")
    parser.add_argument(
        "--plan-loop",
        action="store_true",
        help="also run a two-step Plan through the frozen sidecar with a local stub provider",
    )
    parser.add_argument(
        "--llama-server",
        default=None,
        help="optional llama-server binary path to pass via STORYIDE_LLAMA_SERVER",
    )
    parser.add_argument(
        "--require-llama",
        action="store_true",
        help="require /api/story/local-rag-models to report engine.available == True and llama-server --version to exit 0",
    )
    parser.add_argument(
        "--require-native-rag",
        action="store_true",
        help="require /api/story/rag/index/status to report backend == 'sqlite-vec' with no fallback reason",
    )
    args = parser.parse_args()

    if args.python:
        command = [args.python, str(REPO_ROOT / "desktop" / "sidecar" / "main.py")]
        resource_root = REPO_ROOT
        config_file = REPO_ROOT / "config.yaml"
        mode = "development"
    else:
        filename = "yanxu-sidecar.exe" if os.name == "nt" else "yanxu-sidecar"
        executable = Path(args.command or (DEFAULT_SIDECAR / filename))
        if not executable.is_file():
            raise SystemExit(f"sidecar executable missing: {executable}")
        command = [str(executable)]
        resource_root = executable.parent / "_internal"
        config_file = resource_root / "config.yaml"
        mode = "packaged"

    if not (resource_root / "frontend" / "dist" / "index.html").is_file():
        raise SystemExit(f"frontend build missing under {resource_root / 'frontend' / 'dist'}")

    default_llama = REPO_ROOT / "desktop" / "resources" / "llama" / (
        "llama-server.exe" if os.name == "nt" else "llama-server"
    )
    llama_bin = Path(args.llama_server) if args.llama_server else (default_llama if default_llama.is_file() else None)
    if args.require_llama and (llama_bin is None or not llama_bin.is_file()):
        raise SystemExit(f"required llama-server binary missing: {args.llama_server or default_llama}")
    if args.require_llama and llama_bin is not None:
        version_run = subprocess.run(
            [str(llama_bin), "--version"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=20,
            check=False,
        )
        if version_run.returncode != 0:
            raise SystemExit(f"llama-server --version failed ({version_run.returncode}): {version_run.stderr or version_run.stdout}")
        print(f"smoke: llama-server --version ok ({llama_bin})")

    workspace = Path(tempfile.mkdtemp(prefix="yanxu-sidecar-smoke-"))
    vault = workspace / "vault"
    vault.mkdir()
    plugins = workspace / "plugins"
    port = _free_port()
    base = f"http://127.0.0.1:{port}"
    env = {
        **os.environ,
        "NOTES_DIR": str(vault),
        "PLUGINS_DIR": str(plugins),
        "STORYIDE_CONFIG_FILE": str(config_file),
        "STORYIDE_RESOURCE_ROOT": str(resource_root),
        "STORYIDE_HOST": "127.0.0.1",
        "PORT": str(port),
        "DEMO_MODE": "false",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONUNBUFFERED": "1",
        # 开发模式（--python）从任意 cwd 启动时，源码树要能 import。
        **({"PYTHONPATH": str(REPO_ROOT)} if args.python else {}),
        **({"AGENT_PLANS_ENABLED": "1"} if args.plan_loop else {}),
        **({"STORYIDE_LLAMA_SERVER": str(llama_bin.resolve()), "STORYIDE_LLAMA_BUNDLED": "1"} if llama_bin else {}),
    }
    # Prove the resource root wins even when the process starts somewhere else.
    cwd = workspace / "cwd"
    cwd.mkdir(exist_ok=True)

    print(f"smoke: mode={mode} command={' '.join(command)}")
    print(f"smoke: cwd={cwd} vault={vault} resource_root={resource_root}")
    child = subprocess.Popen(
        command,
        cwd=cwd,
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
    )
    try:
        health = _wait_for_health(base, child)
        print(f"smoke: /health ok status={health['status']} version={health.get('version')}")

        status, body = _get(f"{base}/")
        html = body.decode("utf-8", "replace")
        assert status == 200, f"/ returned {status}"
        if "ui_not_built" in html:
            raise SystemExit("/ served the ui-not-built page instead of the bundle")
        if 'id="root"' not in html:
            raise SystemExit("/ did not serve the built index.html")

        status, body = _get(f"{base}/static/vendor/MANIFEST.json")
        if status != 200:
            raise SystemExit(f"/static/vendor/MANIFEST.json returned {status}")
        print(f"smoke: vendored browser libraries served ({len(body)} bytes)")

        status, body = _get(f"{base}/api/config")
        config = json.loads(body)
        reported = config.get("workspaceRoot")
        expected = str(vault.resolve())
        if reported != expected:
            raise SystemExit(f"/api/config workspaceRoot={reported!r}, expected {expected!r}")
        print(f"smoke: /api/config workspaceRoot={reported} version={config.get('version')}")

        status, body = _get(f"{base}/api/license")
        if status != 200:
            raise SystemExit(f"/api/license returned {status}")
        license_state = json.loads(body).get("state")
        if license_state not in {"none", "active", "invalid"}:
            raise SystemExit(f"/api/license returned an unknown state: {license_state!r}")
        print(f"smoke: /api/license state={license_state}")

        status, body = _get(f"{base}/api/licenses")
        if status != 200:
            raise SystemExit(f"/api/licenses returned {status}")
        notices = json.loads(body).get("licenses") or []
        if not notices:
            raise SystemExit(
                "/api/licenses is empty: the installer must ship docs/licenses "
                "(third-party notices are a distribution requirement)"
            )
        status, body = _get(f"{base}/api/licenses/{notices[0]['name']}")
        if status != 200 or not body:
            raise SystemExit(f"/api/licenses/{notices[0]['name']} returned {status}")
        print(f"smoke: {len(notices)} third-party notices served")

        state = vault / ".storyide"
        if not state.is_dir():
            raise SystemExit(f"vault state directory was not created under {state}")
        if (cwd / ".storyide").exists() or (workspace / ".storyide").exists():
            raise SystemExit("state leaked outside the chosen workspace root")
        print(f"smoke: vault state -> {state}")

        if args.require_llama:
            status, body = _get(f"{base}/api/story/local-rag-models")
            if status != 200:
                raise SystemExit(f"/api/story/local-rag-models returned {status}")
            models_payload = json.loads(body)
            engine = models_payload.get("engine") or {}
            if not engine.get("available"):
                raise SystemExit(f"local llama-server engine not available: {engine!r}")
            print(f"smoke: local-rag-models engine ok source={engine.get('binary_source')}")

        if args.require_native_rag:
            status, body = _get(f"{base}/api/story/rag/index/status?project_id=default")
            if status != 200:
                raise SystemExit(f"/api/story/rag/index/status returned {status}")
            rag_payload = json.loads(body)
            if rag_payload.get("backend") != "sqlite-vec" or rag_payload.get("backend_reason") is not None:
                raise SystemExit(f"native sqlite-vec backend not active in packaged sidecar: {rag_payload!r}")
            print(f"smoke: rag native backend ok backend={rag_payload.get('backend')}")

        if args.plan_loop:
            _plan_loop(base, workspace)

        # POSIX gets a real SIGTERM (uvicorn closes listeners and waits for
        # in-flight work). Windows has no SIGTERM: Popen.terminate() is
        # TerminateProcess, so the check there is "it exits promptly", not
        # "it shut down gracefully".
        if os.name == "nt":
            child.terminate()
            label = "shutdown (terminate)"
        else:
            child.send_signal(signal.SIGTERM)
            label = "graceful shutdown"
        try:
            code = child.wait(timeout=SHUTDOWN_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            child.kill()
            raise SystemExit("sidecar did not exit within the shutdown deadline")
        print(f"smoke: {label} exit={code}")
        if child.poll() is None:
            raise SystemExit("sidecar still running after shutdown")
    finally:
        if child.poll() is None:
            child.kill()
        output = child.stdout.read() if child.stdout else ""
        if args.keep:
            print(f"smoke: kept workspace at {workspace}")
        else:
            import shutil

            shutil.rmtree(workspace, ignore_errors=True)
        if output.strip():
            print("---- sidecar output (tail) ----")
            print("\n".join(output.strip().splitlines()[-15:]))

    print("smoke: ok")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
