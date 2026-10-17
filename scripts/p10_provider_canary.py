"""0.6.0 P10 §8 验收 4：真实 Provider 可用性的**独立**检查。

它不证明任何东西是「好的」—— 它只是把那一句「模型服务能不能用」变成一条命令、一份可复核的
JSON，并且明确写清在什么条件下它拒绝发请求。`RTK.md:123` 要求 canary 只在
「存在有效、临时且明确授权的凭据」时执行，所以：

* **默认不发任何请求。** 没有 `STORYIDE_PROVIDER_CANARY=1` 就只做体检：配置齐不齐、凭据在不在、
  会打到哪个端点，然后按退出码 2 结束。这不是失败，是「未授权」这一等状态被显式说出来。
* **不碰 vault。** provider 配置用 `sqlite3` 以 `mode=ro` 读，凭据走
  `provider_credentials.get_provider_api_key()`（全局加密文件，与项目库无关）。
  不构造 `StoryStateStore`，因此不会有迁移写入。
* **凭据不出现在任何输出里。** 报告只记 `key_present: true|false`。

打出去的是**生产适配器本身**（`OpenAICompatStreamFn`），不是另写的请求构造 —— 否则测的就不是
交付物。四件事各自有退出码，见 `EXIT`。

用法：
    .venv/bin/python scripts/p10_provider_canary.py                    # 只体检，不发请求
    STORYIDE_PROVIDER_CANARY=1 .venv/bin/python scripts/p10_provider_canary.py
    # 临时凭据（不写进 app 的加密库；文件必须 0600/0400，密钥不进命令行、不进报告）：
    STORYIDE_PROVIDER_CANARY=1 STORYIDE_CANARY_API_KEY_FILE=/tmp/canary.key \
        .venv/bin/python scripts/p10_provider_canary.py --provider openai \
        --base-url https://<provider>/v1 --model <model>
    STORYIDE_PROVIDER_CANARY=1 STORYIDE_CANARY_PROMPT="说一句话" .venv/bin/python scripts/p10_provider_canary.py
    STORYIDE_PROVIDER_CANARY=1 .venv/bin/python scripts/p10_provider_canary.py --max-output-tokens 16
"""

from __future__ import annotations

import argparse
import getpass
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from backend.agent_core.types import AgentContext, Model, StopReason, TextContent, UserMessage  # noqa: E402
from backend.agent_runtime.provider import OpenAICompatStreamFn  # noqa: E402
from backend.provider_credentials import get_provider_api_key, normalize_provider_name  # noqa: E402

AUTHORIZATION_ENV = "STORYIDE_PROVIDER_CANARY"
# 不放在 `fixtures/` 底下：那棵树是「每个原件都要有对应清理版」的判据范围，
# 一份一次性仪器报告掉进去会让 `prepare_commit_fixtures --check` 无缘由地红
# （2026-09-25 真跑 §8-4 时实测撞到）。它也不是夹具，是**这一次** canary 的读数。
REPORT_PATH = REPO / "docs/implementation/canary/p10-provider-canary.json"
DEFAULT_CANARY_MAX_OUTPUT_TOKENS = 32
CANARY_MAX_OUTPUT_TOKENS_LIMIT = 128
EXIT = {
    "ok": 0,                  # 打到真服务、拿到终态且正文非空、并且看见了 delta 帧
    "not_authorized": 2,      # 没给授权，或配置/凭据不全 —— 一次请求都没发
    "provider_failed": 3,     # 发出去了，但 provider 回了 error/aborted（代码原样报出来）
    "shape_mismatch": 4,      # 能通、但交付物依赖的形状不对（例如一条 delta 都没有）
    "output_limited": 5,      # Provider 可达，但本次 canary 的输出 token 硬上限先耗尽
}


def _log(message: str) -> None:
    print(f"[canary] {message}", flush=True)


def _read_config(vault: Path) -> dict[str, Any]:
    """只读地取 provider 配置；库被服务持有或表不存在时给出原因，不自己编一份。"""
    db = vault / "story.sqlite3"
    if not db.exists():
        return {"error": f"读不到 vault 数据库：{db}"}
    try:
        connection = sqlite3.connect(f"file:{db}?mode=ro", uri=True, timeout=2)
        row = connection.execute(
            "select provider, base_url, model, timeout_seconds, reasoning_effort, context_window, max_output_tokens"
            " from story_model_settings order by updated_at desc limit 1"
        ).fetchone()
    except sqlite3.Error as exc:
        return {"error": f"只读打开配置失败：{type(exc).__name__}: {exc}"}
    if row is None:
        return {"error": "story_model_settings 是空表：这台机器没配置过 Agent 模型服务"}
    keys = ("provider", "base_url", "model", "timeout_seconds", "reasoning_effort", "context_window", "max_output_tokens")
    return dict(zip(keys, row))


def _canary_output_cap(configured: Any, requested: int) -> int:
    """Cap the one-shot request even when the saved model window is very large."""
    try:
        saved = int(configured)
    except (TypeError, ValueError):
        saved = 0
    return min(saved, requested) if saved > 0 else requested


async def _drive(adapter: OpenAICompatStreamFn, model: Model, prompt: str) -> dict[str, Any]:
    frame_kinds: list[str] = []
    stream = await adapter(model, AgentContext(messages=[UserMessage(content=prompt)]), {})
    async for frame in stream:
        frame_kinds.append(str(frame.get("type") or "?"))
    final = await stream.result()
    text = "".join(block.text for block in final.content if isinstance(block, TextContent))
    return {
        "stop_reason": getattr(final.stop_reason, "value", str(final.stop_reason)),
        "error_message": final.error_message,
        "text_chars": len(text),
        "text_head": text[:80],
        "frame_kinds": sorted(set(frame_kinds)),
        "delta_frames": frame_kinds.count("text_delta"),
        "usage": {"input": final.usage.input, "output": final.usage.output, "total": final.usage.total_tokens},
    }


def _acl_principals(raw: str) -> list[tuple[str, str]]:
    """把 PowerShell 给的 `主体|允许/拒绝` 行读成列表（坏行丢掉，不猜）。"""
    rules: list[tuple[str, str]] = []
    for line in raw.splitlines():
        identity, _, kind = line.strip().partition("|")
        if identity and kind:
            rules.append((identity, kind.strip().lower()))
    return rules


def _acl_is_private(rules: list[tuple[str, str]], current: str) -> bool:
    """ACL 里除了我自己（与系统/管理员）以外还有别人能读，就不算私有。

    空 ACL 也判「不私有」：读不出主体就等于没证据，**读不到不当合规**（fail closed）。
    """
    allowed = {current.lower(), "nt authority\\system", "builtin\\administrators", "nt authority\\self"}
    # `getpass.getuser()` 给裸名（shenz），而 ACL 里通常是限定名（DOMAIN\\shenz）—— 同一个账号
    # 的两种写法，比较最后一段才对得上。只认这一条等价，不放宽成「名字里含我就算」。
    me = current.split("\\")[-1].lower()

    def _is_me(identity: str) -> bool:
        lowered = identity.lower()
        return lowered in allowed or lowered.split("\\")[-1] == me

    # 归一大小写在这里做，不在调用方：PowerShell 给的是 `Allow`，别人传 `allow` 也一样算。
    grantees = [(identity, kind) for identity, kind in rules if kind.lower().startswith("allow")]
    return bool(grantees) and all(_is_me(identity) for identity, _kind in grantees)


def _read_acl_rules(path: Path) -> tuple[list[tuple[str, str]], str]:
    """读 NTFS DACL。读不出来就返回 (空, 原因) —— 调用方按「不私有」处理。

    那句 `[Console]::OutputEncoding=UTF8` 不是装饰：PowerShell 5.1 往管道里写的是**控制台
    代码页**（中文 Windows 上 cp936），而账户名完全可能带中文，父端按 UTF-8 解就会死在
    reader 线程上（实测：`icacls` 的"已处理…"第一句的 0xd2 就是这个形状）。解码死掉的后果
    是 `stdout` 变 None → 规则为空 → 判「不私有」，一个本来合规的凭据文件被误拒。
    `errors="replace"` 兜的是另一半：万一某台机器改不了控制台编码，坏字节也只毁一个名字，
    不毁整条判断链。
    """
    script = ("[Console]::OutputEncoding=[System.Text.Encoding]::UTF8; "
              "(Get-Acl -LiteralPath $env:STORYIDE_ACL_TARGET).Access | ForEach-Object { "
              "$_.IdentityReference.Value + '|' + $_.AccessControlType }")
    try:
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", script],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=45,
                              env={**os.environ, "STORYIDE_ACL_TARGET": str(path)})
    except (OSError, subprocess.SubprocessError) as exc:
        return [], f"读 ACL 失败（{type(exc).__name__}）"
    if proc.returncode != 0:
        return [], f"读 ACL 退出码 {proc.returncode}"
    return _acl_principals(proc.stdout or ""), "acl"


def _credential_file_is_private(path: Path) -> tuple[bool, str]:
    """凭据文件的「只有我读得到」按**本机真正生效的那套机制**判。

    POSIX 看 mode 的 group/other 位。Windows 不看 mode：CPython 对任何可写文件一律报
    `0o666`，那几位与 NTFS ACL 毫无关系 —— 旧写法（只看 mode）在 NTFS 上**永远拒**，
    于是这道门在非 POSIX 机器上根本进不去，还会误导人以为「chmod 600 就够了」
    （Git Bash 的 `chmod` 同样不改 ACL，实测 `icacls` 里 `BUILTIN\\Users:(I)(RX)` 原样在）。
    所以这里读 DACL，只允许当前用户与系统/管理员；**读不出来也拒**。
    """
    if os.name != "nt":
        mode = path.stat().st_mode & 0o777
        return not (mode & 0o077), f"mode {oct(mode)}"
    rules, why = _read_acl_rules(path)
    if why != "acl":
        return False, why
    return _acl_is_private(rules, getpass.getuser()), "acl " + "、".join(i for i, _k in rules)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="StoryIDE 真实 Provider canary（默认不发请求）")
    parser.add_argument("--vault", default=str(REPO / "data/.storyide"), help="只读 provider 配置的来源目录")
    parser.add_argument("--provider", default=None, help="覆盖 vault 里的 provider")
    parser.add_argument("--base-url", default=None, help="覆盖 vault 里的 base_url")
    parser.add_argument("--model", default=None, help="覆盖 vault 里的模型名")
    parser.add_argument(
        "--max-output-tokens",
        type=int,
        default=DEFAULT_CANARY_MAX_OUTPUT_TOKENS,
        help=f"本次 canary 的输出 token 硬上限（1–{CANARY_MAX_OUTPUT_TOKENS_LIMIT}，默认 {DEFAULT_CANARY_MAX_OUTPUT_TOKENS}）",
    )
    parser.add_argument("--api-key-file", default=None,
                        help="临时凭据的**文件路径**（0600），不写进加密库、不进命令行、不进报告。"
                             "没有这个选项就从 app 的 provider 配置里取。")
    parser.add_argument("--api-key", default=None, help=argparse.SUPPRESS)
    parser.add_argument("--project", default="canary", help="报告里带的标识，不进任何数据库")
    args = parser.parse_args(argv)
    if not 1 <= args.max_output_tokens <= CANARY_MAX_OUTPUT_TOKENS_LIMIT:
        parser.error(f"--max-output-tokens 必须在 1–{CANARY_MAX_OUTPUT_TOKENS_LIMIT} 之间")

    config = _read_config(Path(args.vault))
    provider = normalize_provider_name(args.provider or config.get("provider") or "offline")
    base_url = args.base_url or str(config.get("base_url") or "")
    model_name = args.model or str(config.get("model") or "")
    timeout = float(config.get("timeout_seconds") or 30.0)
    output_cap = _canary_output_cap(config.get("max_output_tokens"), args.max_output_tokens)
    if args.api_key:
        # 命令行参数在 `ps`、shell history 和任何进程列表里都是明文 —— 临时凭据只收文件路径。
        _log("拒绝：--api-key 会把凭据暴露在进程列表里。改用 --api-key-file 指向一个 0600 的文件。")
        return EXIT["not_authorized"]
    key_file = args.api_key_file or os.environ.get("STORYIDE_CANARY_API_KEY_FILE") or ""
    credential_source = "app-config"
    credential_check = "none"
    if key_file:
        path = Path(key_file)
        if not path.is_file():
            _log(f"拒绝：--api-key-file 指向的文件不存在（{path}）。")
            return EXIT["not_authorized"]
        private, credential_check = _credential_file_is_private(path)
        if not private:
            # 凭据的落地形态也是这次体检的一项：一个别人也读得到的密钥文件不是「临时」。
            _log(f"拒绝：无法证明凭据文件只对当前用户可读（{credential_check}）。")
            return EXIT["not_authorized"]
        api_key = path.read_text(encoding="utf-8").strip()
        credential_source = "ephemeral-file"
    else:
        api_key = get_provider_api_key(provider) if provider not in {"", "offline", "fake", "test"} else ""

    report: dict[str, Any] = {
        "checked_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "project": args.project,
        "provider": provider,
        "base_url": base_url,
        "model": model_name,
        "timeout_seconds": timeout,
        "max_output_tokens": output_cap,
        "key_present": bool(api_key),
        "credential_source": credential_source,
        # 私有性是**按本机机制**证的（POSIX mode / NTFS DACL），报告里写下证的是哪一种，
        # 免得下一次有人以为「Windows 上那个 chmod 600 真的存在」。不含凭据本身。
        "credential_check": credential_check,
        "config_error": config.get("error"),
        "authorized": os.environ.get(AUTHORIZATION_ENV) == "1",
        "request": None,
        "verdict": None,
        "exit_code": None,
    }

    if not report["authorized"]:
        missing = [name for name, ok in (("provider", provider not in {"", "offline", "fake", "test"}),
                                        ("base_url", bool(base_url)), ("model", bool(model_name)),
                                        ("api_key", bool(api_key))) if not ok]
        report["verdict"] = (
            f"未授权：设置 {AUTHORIZATION_ENV}=1 才会真的发请求。"
            + (f"另外这些配置项还是空的：{missing}。" if missing else "配置看起来齐全。")
        )
        report["exit_code"] = EXIT["not_authorized"]
        _log(report["verdict"])
        _log("一次请求都没发。")
        return report["exit_code"]

    if not (base_url and model_name and api_key and provider not in {"", "offline", "fake", "test"}):
        report["verdict"] = "已授权但配置不全，仍然不发请求（凭据不落进任何项目库，也不打印）。"
        report["exit_code"] = EXIT["not_authorized"]
        _log(report["verdict"])
        return report["exit_code"]

    adapter = OpenAICompatStreamFn(
        base_url=base_url, provider=provider, model_name=model_name, api_key=api_key, timeout_seconds=timeout
    )
    model = Model(id=model_name, provider=provider,
                  context_window=config.get("context_window") or None,
                  max_output_tokens=output_cap)
    prompt = os.environ.get("STORYIDE_CANARY_PROMPT") or "只回一句话：你好。"
    started = time.perf_counter()
    try:
        report["request"] = _run_once(adapter, model, prompt)
    except Exception as exc:  # 传输层的意外也要落成显式状态，不能只留一段栈
        report["request"] = {"exception_type": type(exc).__name__, "exception": str(exc)[:400]}
    report["request"]["wall_ms"] = round((time.perf_counter() - started) * 1000, 2)

    outcome = report["request"]
    if "exception_type" in outcome:
        report["verdict"] = f"适配器抛出异常（本该终态化而不是抛出）：{outcome['exception_type']}"
        report["exit_code"] = EXIT["provider_failed"]
    elif outcome["stop_reason"] == StopReason.LENGTH.value:
        report["verdict"] = f"Provider 可达，但输出达到本次 {output_cap} token 上限后被截断。"
        report["exit_code"] = EXIT["output_limited"]
    elif outcome["stop_reason"] not in {StopReason.STOP.value, StopReason.TOOL_USE.value}:
        report["verdict"] = f"provider 回了终态 {outcome['stop_reason']}：{outcome['error_message'] or '（无原因）'}"
        report["exit_code"] = EXIT["provider_failed"]
    elif not outcome["delta_frames"]:
        report["verdict"] = "能通，但一条 text_delta 都没有：作者会看不见流式输出（P10 §5.1 那一格）。"
        report["exit_code"] = EXIT["shape_mismatch"]
    else:
        report["verdict"] = "真实 provider 可达，交付物依赖的形状也对（有 delta、有终态正文）。"
        report["exit_code"] = EXIT["ok"]

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    _log(f"判定：{report['verdict']}")
    try:
        shown = REPORT_PATH.relative_to(REPO)
    except ValueError:
        shown = REPORT_PATH
    _log(f"报告落 {shown}（不含凭据）")
    return report["exit_code"]


def _run_once(adapter: OpenAICompatStreamFn, model: Model, prompt: str) -> dict[str, Any]:
    import asyncio

    async def go() -> dict[str, Any]:
        return await asyncio.wait_for(_drive(adapter, model, prompt), timeout=float(adapter.timeout_seconds) + 10)

    return asyncio.run(go())


if __name__ == "__main__":
    sys.exit(main())
