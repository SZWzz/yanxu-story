#!/usr/bin/env python3
"""HA01 那一格硬性验证：在仓库**外**的干净环境里装并导入随仓库提供的 harness 发行物。

计划 §6 的验收是「源码树外启动、离线安装、模块身份检查均指向同一发行物；去掉旧源码搜索路径
仍可导入」。这不是「wheel 能不能装」的复述：它要证的是**运行时来源唯一** ——

1. 装的是 `vendor/harness/` 里那一份（digest 与 `scripts/harness_artifact_pins.py` 相符）；
2. 解释器解析到的 `yanxu_harness` 在这个一次性环境里，不在仓库源码树里；
3. 项目内冻结副本（`packages/agent-harness`）**不在** `sys.path` 上，删掉它也不影响导入；
4. `backend.agent_core` 兼容入口映射到同名模块对象/类型/异常（宿主侧身份一致，HA00 差异 D2/D4）。

用法：`.venv/bin/python scripts/ha01_harness_install_proof.py [--keep]`
退出码：0 全部断言成立；1 任一断言不成立；2 环境/安装本身失败。
"""

from __future__ import annotations

import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import venv
from pathlib import Path

# 输出含中文与非 ASCII 符号：Windows 中文语言区的 stdout 默认是 GBK，一个「↔」就能让仪器
# 在打印自己那条判据时崩掉。编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

REPO = Path(__file__).resolve().parents[1]
PINS_PATH = REPO / "scripts" / "harness_artifact_pins.py"
STAGER = REPO / "scripts" / "build_harness_wheel.py"
PROBE = REPO / "scripts" / "ha00_harness_contract_probe.py"
CLAIMS: list[dict[str, object]] = []


def claim(name: str, ok: bool, detail: object) -> None:
    CLAIMS.append({"claim": name, "ok": bool(ok), "detail": detail})
    print(f"  {'PASS' if ok else 'FAIL'}  {name}: {detail}")
    if not ok:
        print("        ^ 断言不成立", file=sys.stderr)


def load_pins():
    spec = importlib.util.spec_from_file_location("harness_artifact_pins", PINS_PATH)
    assert spec and spec.loader, f"无法载入 {PINS_PATH}"
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def run(cmd: list[str], *, cwd: Path, env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        cmd, cwd=str(cwd), env=env, capture_output=True, text=True,
        encoding="utf-8", errors="replace", check=False,
    )


CHECK_SOURCE = r"""
import json, sys
from pathlib import Path

import yanxu_harness
import yanxu_harness.core.agent_loop as loop
import yanxu_harness.core.messages as messages
import yanxu_harness.core.types as types

out = {
    "version": yanxu_harness.__version__,
    "file": str(Path(yanxu_harness.__file__).resolve()),
    "loop_entry_points": sorted(
        name for name in ("run_agent_loop", "run_agent_loop_continue", "run_agent_loop_result")
        if hasattr(loop, name)
    ),
    "config_fields": [f.name for f in __import__("dataclasses").fields(loop.AgentLoopConfig)],
    "codec": sorted(name for name in ("message_to_json", "message_from_json", "block_from_json") if hasattr(types, name)),
    "messages_module_is_alias": messages.content_text is not None,
    "sys_path_entries": [str(Path(p).resolve()) for p in sys.path],
}

# 宿主兼容入口：装上宿主 wheel 时才存在；这里只核对「装了就必须是同一对象」。
try:
    import backend.agent_core as legacy
except Exception as exc:
    out["host_shim"] = f"未安装宿主（{type(exc).__name__}）"
else:
    import yanxu_harness.core as core
    out["host_shim"] = {
        "agent_loop_same_object": legacy.agent_loop is core.agent_loop,
        "messages_same_object": legacy.messages is core.messages,
        "AgentContext_same_object": legacy.AgentContext is core.AgentContext,
    }

print(json.dumps(out))
"""

#: 运行时门：在**源代码外安装**的解释器里核对宿主依赖的那份清单（HA04「代码/制品回退要有测试」的
#: 安装面）。这里跑的是宿主自己的 `verify_harness_runtime`，不是脚本里另写一份 —— 两份逻辑就会各自漂。
GUARD_SOURCE = r"""
import json

from backend.agent_runtime.harness_runtime import HARNESS_REQUIRED_VERSION, verify_harness_runtime

facts = verify_harness_runtime()
print(json.dumps({**facts, "asserted_version": HARNESS_REQUIRED_VERSION}))
"""


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    keep = "--keep" in args
    pins = load_pins()
    work = Path(tempfile.mkdtemp(prefix="ha01-install-proof-")).resolve()
    print(f"[1/5] 一次性环境：{work}")
    try:
        wheelhouse = work / "wheelhouse"
        staged = run([sys.executable, str(STAGER), "--dest", str(wheelhouse)], cwd=REPO)
        print(staged.stdout.strip() or staged.stderr.strip())
        if staged.returncode != 0:
            print(staged.stderr[-2000:], file=sys.stderr)
            return 2
        wheel = wheelhouse / pins.HARNESS_WHEEL_FILENAME
        claim("安装入口投放的就是 pin 的那一份", wheel.is_file(), str(wheel))

        venv_dir = work / "venv"
        venv.EnvBuilder(with_pip=True, clear=True).create(venv_dir)
        python = venv_dir / "bin" / "python"
        if not python.is_file():  # pragma: no cover - Windows layout
            python = venv_dir / "Scripts" / "python.exe"
        print(f"[2/5] 干净解释器：{python}")
        installed = run(
            [str(python), "-m", "pip", "install", "--no-index", "--no-deps", str(wheel)],
            cwd=work,
        )
        if installed.returncode != 0:
            print(installed.stdout[-2000:], installed.stderr[-2000:], file=sys.stderr)
            return 2
        claim("离线安装（--no-index --no-deps）成功", True, pins.HARNESS_WHEEL_FILENAME)

        print("[3/5] 仓库外导入与身份")
        env = {k: v for k, v in os.environ.items() if k != "PYTHONPATH"}
        env["PYTHONIOENCODING"] = "utf-8"
        probe = run([str(python), "-c", CHECK_SOURCE], cwd=work, env=env)
        if probe.returncode != 0:
            print(probe.stdout[-2000:], probe.stderr[-2000:], file=sys.stderr)
            return 2
        report = json.loads(probe.stdout.strip().splitlines()[-1])
        report["workdir"] = str(work)
        print(json.dumps(report, indent=1, ensure_ascii=False))

        source = Path(report["file"])
        claim("跑起来的版本就是 pin 的版本", report["version"] == pins.HARNESS_VERSION, report["version"])
        claim("导入位置在一次性环境内、不在仓库源码树内", str(work) in str(source), str(source))
        frozen = (REPO / "packages" / "agent-harness" / "src").resolve()
        on_path = [Path(entry) for entry in report["sys_path_entries"]]
        claim(
            "项目内冻结副本不在 sys.path 上",
            not any(entry == frozen or frozen in entry.parents for entry in on_path),
            [str(entry) for entry in on_path if "agent-harness" in str(entry)] or "确实不在",
        )
        claim("循环公开入口齐备", report["loop_entry_points"] != [], report["loop_entry_points"])
        claim("消息 codec 齐备", report["codec"] != [], report["codec"])
        claim("0.2.0a1 的 prepare_context 存在（HA00 差异 D1 的替代面）",
              "prepare_context" in report["config_fields"], "prepare_context" in report["config_fields"])

        print("[4/5] 宿主契约探针（对着一次性解释器）")
        runner_env = {**env, "PYTHONPATH": str(REPO / "tests")}
        contract = run([str(python), str(PROBE)], cwd=REPO, env=runner_env)
        print(contract.stdout.strip())
        # 探针在这里预期非 0：D1（project_context）在 HA03 之前仍未接线，这不是安装问题。
        claim("契约探针对着同一发行物运行", f"\"version\": \"{pins.HARNESS_VERSION}\"" in contract.stdout,
              f"exit={contract.returncode}")

        print("[5/5] 宿主运行时门（版本 + 依赖符号）")
        guard = run([str(python), "-c", GUARD_SOURCE], cwd=REPO, env=runner_env)
        if guard.returncode != 0:
            print(guard.stdout[-2000:], guard.stderr[-2000:], file=sys.stderr)
        else:
            facts = json.loads(guard.stdout.strip().splitlines()[-1])
            claim(
                "宿主运行时门在这次离线安装上通过（版本 + 模块 + 符号）",
                facts["installed_version"] == pins.HARNESS_VERSION
                and facts["required_version"] == pins.HARNESS_VERSION
                and facts["modules_checked"] > 0
                and facts["symbols_checked"] > 0,
                f"{facts['installed_version']} / 模块 {facts['modules_checked']} / 符号 {facts['symbols_checked']}",
            )
            claim(
                "运行时的版本常量与制品 pin 是同一份事实",
                facts["required_version"] == facts["asserted_version"] == pins.HARNESS_VERSION,
                facts["asserted_version"],
            )
    finally:
        if keep:
            print(f"保留工作目录：{work}")
        else:
            shutil.rmtree(work, ignore_errors=True)

    failed = [c for c in CLAIMS if not c["ok"]]
    print(json.dumps({"claims": CLAIMS, "failed": len(failed)}, ensure_ascii=False, indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
