"""YMC07：树外 base/extra 安装证明（不碰项目 `.venv`）。

两个一次性 venv，装的是仓库里那一份固定 wheel：

* **base**：只有基础发行物 + 加密依赖。断言 `mcp` SDK 不存在、导入 MCP 适配器不拉起
  SDK、`sdk_available()` 为假、`load_sdk()` 给出可照做的 `McpExtraMissing`，并且宿主
  runtime 的 `discover()` 报 `dependency_missing` 而不是伪造就绪；
* **extra**：同一个 wheel 加 `[mcp]`。断言 SDK 到位、`load_sdk()` 返回 pinned 协议集。

用法：

```bash
.venv/bin/python scripts/ymc_packaging_proof.py --out docs/implementation/evidence/ymc07-packaging-proof.json
```

**两段式**（这才是"离线"的意思）：

1. 先把固定 wheel 与 extra 的全部传递依赖**下载**进临时 wheelhouse（这一步可以联网）；
2. 再在**全新 venv** 里用 `--no-index --find-links <wheelhouse>` 安装——第二阶段完全没有索引，
   所以它证明的是"这套版本组合能离线装起来"，而不是"这次恰好能联网装成功"。

脚本同时把 wheelhouse 里的每个分发写成 `requirements-mcp.lock`（名字==版本 + sha256），
让依赖闭包可复现。索引不可达时如实失败并打印原因，不把"没装成"写进证据。
脚本只写临时目录、`--lock` 与 `--out`，不修改仓库其它内容与项目 venv。
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from scripts.harness_artifact_pins import (  # noqa: E402
    HARNESS_REQUIREMENT,
    HARNESS_VENDOR_DIR,
    HARNESS_WHEEL_FILENAME,
)

WHEEL = REPO_ROOT / HARNESS_VENDOR_DIR / HARNESS_WHEEL_FILENAME

BASE_PROBE = """
import importlib.util, json, sys
import yanxu_harness.integrations.mcp as mcp_adapter

result = {
    "sdk_spec": importlib.util.find_spec("mcp") is not None,
    "sdk_available": mcp_adapter.sdk_available(),
    "adapter_import_loaded_sdk": any(
        name == "mcp" or name.startswith("mcp.") or name == "mcp_types" for name in sys.modules
    ),
}
try:
    mcp_adapter.load_sdk()
    result["load_sdk"] = "ok"
except Exception as exc:  # noqa: BLE001 - the base install must fail with a named error
    result["load_sdk"] = type(exc).__name__
    result["load_sdk_message"] = str(exc)

from backend import mcp_settings
from backend.agent_runtime.mcp_runtime import McpRuntime, McpRuntimeError

mcp_settings.create_server(
    {
        "server_id": "probe",
        "transport": "stdio",
        "protocol": "2025-11-25",
        "command": sys.executable,
        "args": ["-c", "pass"],
    }
)
runtime = McpRuntime()
try:
    import asyncio

    async def _discover():
        try:
            await runtime.discover("probe", authorization_scope="probe")
            return "unexpected-success"
        except McpRuntimeError as exc:
            return str(exc)

    result["discover"] = asyncio.run(_discover())
finally:
    result["status"] = runtime.status("probe")["state"]
print(json.dumps(result))
"""

EXTRA_PROBE = """
import json
import yanxu_harness.integrations.mcp as mcp_adapter

sdk = mcp_adapter.load_sdk()
print(json.dumps({
    "sdk_available": mcp_adapter.sdk_available(),
    "protocols": list(sdk.supported_protocols()),
}))
"""


def _run(command: list[str], *, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    print("$", " ".join(command), flush=True)
    return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", env=env, check=False)


def _venv_python(root: Path) -> Path:
    return root / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def _make_venv(root: Path, env: dict[str, str]) -> Path:
    result = _run([sys.executable, "-m", "venv", str(root)], env=env)
    if result.returncode != 0:
        raise SystemExit(f"venv failed: {result.stdout}\n{result.stderr}")
    return _venv_python(root)


def _extra_requirements(wheel: Path, extra: str = "mcp") -> list[str]:
    """The `Requires-Dist` lines the wheel marks for one extra.

    `pip download <path.whl>` does not expand an extra's dependencies (a local file has
    no extras metadata to resolve), so the wheelhouse has to be filled from the wheel's
    own METADATA — which is also the single source of truth for what the extra means.
    """

    import zipfile

    with zipfile.ZipFile(wheel) as archive:
        name = next(n for n in archive.namelist() if n.endswith(".dist-info/METADATA"))
        metadata = archive.read(name).decode("utf-8")
    requirements: list[str] = []
    for line in metadata.splitlines():
        if not line.startswith("Requires-Dist: "):
            continue
        requirement = line.split(": ", 1)[1]
        if f'extra == "{extra}"' in requirement:
            requirements.append(requirement.split(";", 1)[0].strip())
    return requirements


def _constraints_file(source: Path, target: Path) -> Path:
    """Rewrite a requirements file into a constraints file.

    pip 的约束文件不允许带 extras（`uvicorn[standard]==…` 会被拒），而应用的 requirements 里
    正好有这么一条。这里只做一件事：把 `name[extra]` 的方括号去掉，版本规格原样保留 ——
    约束本身不装 extras，装 extras 的是后面的安装命令。
    """

    import re

    lines: list[str] = ["# generated from requirements.txt (extras stripped for use as constraints)"]
    for raw in source.read_text(encoding="utf-8").splitlines():
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        lines.append(re.sub(r"^([A-Za-z0-9_.\-]+)\[[^\]]*\]", r"\1", line))
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return target


def _download(
    wheelhouse: Path,
    requirement: str,
    env: dict[str, str],
    *,
    constraints: Path | None = None,
) -> None:
    args = [
        sys.executable,
        "-m",
        "pip",
        "download",
        "--disable-pip-version-check",
        "--no-input",
        "-d",
        str(wheelhouse),
    ]
    if constraints is not None and constraints.is_file():
        # Resolve the extra's closure **on top of the app's own pins**, so the lock cannot
        # quietly upgrade a dependency the application already fixed.
        args += ["-c", str(constraints)]
    args.append(requirement)
    result = _run(args, env=env)
    if result.returncode != 0:
        raise SystemExit(f"download failed ({requirement}):\n{result.stdout}\n{result.stderr}")


def _install_offline(
    python: Path, requirement: str, env: dict[str, str], *, wheelhouse: Path
) -> None:
    """Install with **no index at all**: the wheelhouse is the only source."""

    result = _run(
        [
            str(python),
            "-m",
            "pip",
            "install",
            "--disable-pip-version-check",
            "--no-input",
            "--no-index",
            "--find-links",
            str(wheelhouse),
            requirement,
        ],
        env=env,
    )
    if result.returncode != 0:
        raise SystemExit(f"offline install failed ({requirement}):\n{result.stdout}\n{result.stderr}")


def _write_lock(wheelhouse: Path, destination: Path) -> list[dict[str, str]]:
    """Every distribution in the wheelhouse, pinned with the blob digest."""

    import hashlib
    import re

    rows: list[dict[str, str]] = []
    for path in sorted(wheelhouse.iterdir()):
        if not path.is_file():
            continue
        name, _sep, _tail = path.name.partition("-")
        version = ""
        if path.suffix == ".whl":
            parts = path.name.split("-")
            if len(parts) >= 2:
                name, version = parts[0], parts[1]
        else:
            match = re.match(r"(.+)-([0-9][^-]*)\.tar\.gz$", path.name)
            if match:
                name, version = match.group(1), match.group(2)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        rows.append({"name": name, "version": version, "sha256": digest, "file": path.name})
    rows.sort(key=lambda item: (item["name"].lower(), item["version"]))
    lines = [
        "# 外部工具（MCP）可选 extra 的可复现闭包（YMC01/AC01）。",
        "# 由 `scripts/ymc_packaging_proof.py --lock` 从同一个 wheelhouse 生成；安装时：",
        "#   pip install --no-index --find-links <wheelhouse> -r requirements-mcp.lock",
        "# 解析时以 `requirements.txt` 为约束（不会把应用已钉住的依赖升上去）。",
        "# 注意：这里只钉版本与摘要，不声明平台标记；`mcp` 自身的 pywin32 只在 Windows 出现。",
    ]
    for row in rows:
        # PEP 503 把 `_`/`-` 视为同一字符；统一写成短横线便于人读。
        lines.append(f"{row['name'].replace('_', '-')}=={row['version']} --hash=sha256:{row['sha256']}")
    destination.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return rows


def _probe(python: Path, source: str, env: dict[str, str]) -> dict:
    """Run a probe with MCP config pointed **inside the temporary root**.

    A probe that used the default user-level path would create a real
    `mcp-servers.json` in the developer's config directory (the first version of this
    script did exactly that, and left a `probe` server behind). The base probe exercises
    `McpRuntime.discover`, so it must be sandboxed like any other test.
    """

    result = _run([str(python), "-c", source], env=env)
    if result.returncode != 0:
        raise SystemExit(f"probe failed:\n{result.stdout}\n{result.stderr}")
    return json.loads(result.stdout.strip().splitlines()[-1])


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="", help="write the JSON evidence here")
    parser.add_argument("--lock", default="", help="write the pinned closure (requirements-mcp.lock)")
    parser.add_argument("--keep", action="store_true", help="keep the temporary venvs")
    args = parser.parse_args(argv)

    if not WHEEL.is_file():
        raise SystemExit(f"missing pinned wheel: {WHEEL}")
    root = Path(tempfile.mkdtemp(prefix="ymc-packaging-"))
    env = {
        **os.environ,
        "PIP_DISABLE_PIP_VERSION_CHECK": "1",
        "PYTHONIOENCODING": "utf-8",
        # Never let a probe write to the developer's real MCP config/secret registry.
        "STORYIDE_MCP_CONFIG_FILE": str(root / "probe" / "mcp-servers.json"),
        "STORYIDE_MCP_SECRETS_FILE": str(root / "probe" / "mcp-secrets.json"),
    }
    evidence: dict[str, object] = {
        "wheel": HARNESS_WHEEL_FILENAME,
        "requirement": HARNESS_REQUIREMENT,
        "base": {},
        "extra": {},
        "ok": False,
    }
    try:
        wheelhouse = root / "wheelhouse"
        # Stage 1 — collect. The pinned wheel is a *local file*: naming the distribution
        # instead would ask the index for a version that is deliberately not published.
        # cryptography is what the host's encrypted stores need; it is part of the base deps.
        constraints = _constraints_file(
            REPO_ROOT / "requirements.txt", root / "constraints.txt"
        )
        _download(wheelhouse, str(WHEEL), env, constraints=constraints)
        _download(wheelhouse, "cryptography", env, constraints=constraints)
        extra_requirements = _extra_requirements(WHEEL)
        evidence["extra_requirements_from_wheel"] = extra_requirements
        for requirement in extra_requirements:
            _download(wheelhouse, requirement, env, constraints=constraints)
        evidence["constrained_by"] = "requirements.txt (extras stripped)"

        # Stage 2 — install with no index at all.
        base_python = _make_venv(root / "base", env)
        _install_offline(base_python, str(WHEEL), env, wheelhouse=wheelhouse)
        # The host's encrypted stores import `cryptography` directly (declared in the base
        # deps), so the base probe needs it installed from the same offline wheelhouse.
        _install_offline(base_python, "cryptography", env, wheelhouse=wheelhouse)
        evidence["base"] = _probe(base_python, BASE_PROBE, env)

        extra_python = _make_venv(root / "extra", env)
        _install_offline(extra_python, f"{WHEEL}[mcp]", env, wheelhouse=wheelhouse)
        evidence["extra"] = _probe(extra_python, EXTRA_PROBE, env)
        evidence["wheelhouse_distributions"] = len([p for p in wheelhouse.iterdir() if p.is_file()])
        evidence["offline_install"] = True
        if args.lock:
            rows = _write_lock(wheelhouse, Path(args.lock))
            evidence["lock"] = {"path": args.lock, "distributions": len(rows)}

        base = evidence["base"]
        extra = evidence["extra"]
        checks = {
            "base_has_no_sdk": base["sdk_spec"] is False,
            "base_import_is_lazy": base["adapter_import_loaded_sdk"] is False,
            "base_reports_missing": base["sdk_available"] is False,
            "base_load_sdk_raises_extra_missing": base["load_sdk"] == "McpExtraMissing",
            "base_discover_is_dependency_missing": str(base["discover"]).startswith("dependency_missing"),
            "base_status_is_dependency_missing": base["status"] == "dependency_missing",
            "extra_has_sdk": extra["sdk_available"] is True,
            "extra_pins_both_protocols": {"2025-11-25", "2026-07-28"} <= set(extra["protocols"]),
            "installed_offline_from_a_wheelhouse": evidence["offline_install"] is True,
        }
        evidence["checks"] = checks
        evidence["ok"] = all(checks.values())
        if not evidence["ok"]:
            evidence["failed_checks"] = [name for name, ok in checks.items() if not ok]
        print(json.dumps(evidence, ensure_ascii=False, indent=2))
        if args.out:
            out = Path(args.out)
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        return 0 if evidence["ok"] else 1
    finally:
        if not args.keep:
            import shutil

            shutil.rmtree(root, ignore_errors=True)
        else:
            print(f"kept venvs under {root}")


if __name__ == "__main__":
    raise SystemExit(main())
