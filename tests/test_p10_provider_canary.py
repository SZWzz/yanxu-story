"""0.6.0 P10 §8 验收 4 的那条 canary **脚本本身**的可测面。

分工要说清：这一文件的绿**不等于**「真实 Provider 可用」—— 它只证明那条命令的机制是对的：
没授权就一个包都不发、凭据不落任何输出、四种结果各自落不同退出码。真实结论只能来自作者
在明确授权下跑那一次 `STORYIDE_PROVIDER_CANARY=1`（`RTK.md:123`）。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

from scripts import private_file_acl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("p10_provider_canary", ROOT / "scripts/p10_provider_canary.py")
canary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(canary)
from stub_openai_server import StubProvider, requests_seen

SENTINEL = "sk-CANARY-NEVER-PRINT-ME"


@pytest.fixture(autouse=True)
def _isolated_report(tmp_path, monkeypatch):
    report = tmp_path / "report.json"
    monkeypatch.setattr(canary, "REPORT_PATH", report)
    monkeypatch.setattr(canary, "get_provider_api_key", lambda _provider: SENTINEL)
    return report


def _args(tmp_path, base_url=None):
    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    return [
        "--vault", str(vault),
        "--provider", "openai",
        "--base-url", base_url or "https://provider.invalid/v1",
        "--model", "canary-model",
    ]


def test_it_sends_nothing_without_the_opt_in(monkeypatch, tmp_path, capsys):
    """未授权时连适配器都不许被构造出来 —— 「先体检再决定」不能变成「顺手发一个请求」。"""

    def explode(*_args, **_kwargs):
        raise AssertionError("未授权却不该构造适配器：那意味着已经要发请求了")

    monkeypatch.delenv(canary.AUTHORIZATION_ENV, raising=False)
    monkeypatch.setattr(canary, "OpenAICompatStreamFn", explode)

    code = canary.main(_args(tmp_path))
    printed = capsys.readouterr().out

    assert code == canary.EXIT["not_authorized"], printed
    assert "一次请求都没发" in printed
    assert SENTINEL not in printed, "凭据只能以 key_present 的形式出现"


def test_config_gap_still_sends_nothing_even_when_authorized(monkeypatch, tmp_path, capsys):
    """授权了但配置不齐 —— 仍然不发请求，且不许把缺哪项糊成「provider 故障」。"""

    def explode(*_args, **_kwargs):
        raise AssertionError("配置不全是发请求之前的判定，不该走到适配器")

    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")
    monkeypatch.setattr(canary, "OpenAICompatStreamFn", explode)

    vault = tmp_path / "vault"
    vault.mkdir(exist_ok=True)
    code = canary.main(["--vault", str(vault), "--provider", "openai", "--model", "", "--base-url", ""])

    assert code == canary.EXIT["not_authorized"], capsys.readouterr().out
    assert "配置不全" in capsys.readouterr().out


def test_an_authorized_run_drives_the_shipped_adapter_end_to_end(monkeypatch, tmp_path, capsys):
    """机制面：授权之后走的是**生产适配器**打到本地桩，并写出可复核的 JSON。

    这条**不**回答 §8 第 4 条 —— 桩不是真 Provider。它存在的理由是：作者那一次真授权执行
    不该是这条路径第一次被跑。
    """
    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")
    with StubProvider(text="灯塔的光每六秒扫过一次。", chunk_size=6) as stub:
        code = canary.main(_args(tmp_path, base_url=stub.base_url))
    printed = capsys.readouterr().out

    assert code == canary.EXIT["ok"], (printed, json.loads(canary.REPORT_PATH.read_text(encoding="utf-8")))
    report = json.loads(canary.REPORT_PATH.read_text(encoding="utf-8"))
    assert report["request"]["delta_frames"] >= 1, "交付物依赖的流式形状在真适配器上不成立"
    assert report["request"]["stop_reason"] == "stop"
    assert requests_seen()[-1]["body"]["max_tokens"] == 32, "真实 canary 默认输出预算必须保持很小"
    assert report["max_output_tokens"] == 32
    assert SENTINEL not in canary.REPORT_PATH.read_text(encoding="utf-8"), "报告里出现凭据"
    assert "key_present" in canary.REPORT_PATH.read_text(encoding="utf-8")


def test_canary_output_budget_clamps_a_large_saved_model_limit(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")
    monkeypatch.setattr(canary, "_read_config", lambda _vault: {
        "provider": "openai",
        "model": "canary-model",
        "context_window": 1_000_000,
        "max_output_tokens": 100_000,
    })
    with StubProvider(text="好", chunk_size=1) as stub:
        code = canary.main(_args(tmp_path, base_url=stub.base_url) + ["--max-output-tokens", "16"])

    printed = capsys.readouterr().out
    assert code == canary.EXIT["ok"], printed
    assert requests_seen()[-1]["body"]["max_tokens"] == 16
    report = json.loads(canary.REPORT_PATH.read_text(encoding="utf-8"))
    assert report["max_output_tokens"] == 16


def test_canary_allows_a_bounded_128_token_output_budget(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")
    monkeypatch.setattr(canary, "_read_config", lambda _vault: {
        "provider": "openai",
        "model": "canary-model",
        "context_window": 1_000_000,
        "max_output_tokens": 100_000,
    })
    with StubProvider(text="好", chunk_size=1) as stub:
        code = canary.main(_args(tmp_path, base_url=stub.base_url) + ["--max-output-tokens", "128"])

    printed = capsys.readouterr().out
    assert code == canary.EXIT["ok"], printed
    assert requests_seen()[-1]["body"]["max_tokens"] == 128
    report = json.loads(canary.REPORT_PATH.read_text(encoding="utf-8"))
    assert report["max_output_tokens"] == 128


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ({"stop_reason": "error", "error_message": "provider_rate_limited: 429", "text_chars": 0,
          "text_head": "", "frame_kinds": ["error"], "delta_frames": 0,
          "usage": {"input": None, "output": None, "total": None}}, "provider_failed"),
        ({"stop_reason": "stop", "error_message": None, "text_chars": 12, "text_head": "一句话",
          "frame_kinds": ["done", "start"], "delta_frames": 0,
          "usage": {"input": 1, "output": 1, "total": 2}}, "shape_mismatch"),
        ({"stop_reason": "length", "error_message": None, "text_chars": 1, "text_head": "好",
          "frame_kinds": ["done", "start", "text_delta"], "delta_frames": 1,
          "usage": {"input": 35, "output": 16, "total": 51}}, "output_limited"),
        ({"exception_type": "OSError", "exception": "connection reset"}, "provider_failed"),
    ],
)
def test_each_outcome_lands_on_its_own_exit_code(monkeypatch, tmp_path, outcome, expected, capsys):
    """四种结果不许都长成「跑通了」。尤其是「能通但没 delta」那一格 —— 它是作者的体验，不是错误码。"""
    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")

    def fake_once(_adapter, _model, _prompt):
        return dict(outcome)

    monkeypatch.setattr(canary, "_run_once", fake_once)
    code = canary.main(_args(tmp_path))

    assert code == canary.EXIT[expected], (expected, code, capsys.readouterr().out)
    assert outcome.get("exception") is None or SENTINEL not in capsys.readouterr().out


EPHEMERAL_SECRET = "sk-ca-ny-temp-9f3c1a"


def _key_file(tmp_path, *, mode=0o600, secret=EPHEMERAL_SECRET):
    """造临时凭据文件；`mode` 要私有时就得在**本机真私有**。

    POSIX 上 `chmod` 就够了；NTFS 上它不够 —— canary 现在按 DACL 判私有，夹具只 chmod 会造出
    一个「看着 0600、实际 Users 组可读」的文件（实测：`chmod 600` 之后 `icacls` 里
    `BUILTIN\\Users:(I)(RX)` 原样在）。所以调用方要私有档位时这里真去收紧 ACL，收不动就直接
    失败 —— 一条用例不该因为夹具造不出前提而红在别处。要「松」档位（专测拒绝路径）时保持松，
    也别去断言私有。
    """
    import os
    import subprocess

    path = tmp_path / "canary.key"
    path.write_text(secret + "\n", encoding="utf-8")
    path.chmod(mode)
    if mode & 0o077:
        if os.name == "nt":
            # A CI temp directory can itself be private. Use an explicit grant on this fake key.
            subprocess.run(
                ["icacls", str(path), "/grant", "*S-1-1-0:R"],
                capture_output=True, encoding="utf-8", errors="replace", check=True,
            )
        return path
    if os.name == "nt":
        done = subprocess.run(["icacls", str(path), "/inheritance:r",
                               "/grant:r", f"{os.environ.get('USERNAME', '')}:F"],
                              capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=60)
        if done.returncode != 0:
            pytest.fail(f"icacls 没能收紧夹具的 ACL，canary 按 DACL 判会拒这道夹具：{done.stdout[:200]}")
    private, why = canary._credential_file_is_private(path)
    assert private, f"夹具自己造不出「对本机私有的凭据文件」（{why}）"
    return path


def test_a_temporary_key_file_is_used_and_never_reaches_the_report(monkeypatch, tmp_path, capsys):
    """作者可以「临时凭据 + 一条命令」跑 canary，而不用先把密钥存进 app 的加密库。

    这一条测的是**管子**，不是 provider 可用性 —— 可用性只有作者拿真凭据跑才算（RTK.md 的
    「有效、临时且明确授权」）。所以这里指向的是仓库里那个桩，且报告里必须留着
    `credential_source = ephemeral-file` 这个自我声明，免得日后有人把这条绿当成验收 4 的证据。
    """
    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")
    key_path = _key_file(tmp_path)

    def _never_ask_app_config(_provider):
        raise AssertionError("给了 --api-key-file 就不该再去读 app 的凭据存储")

    monkeypatch.setattr(canary, "get_provider_api_key", _never_ask_app_config)

    def fake_once(_adapter, _model, _prompt):
        return {"stop_reason": "stop", "error_message": None, "text_chars": 6, "text_head": "你好。",
                "frame_kinds": ["text_delta", "text_delta", "done"], "delta_frames": 2,
                "usage": {"input": 1, "output": 2, "total": 3}}

    monkeypatch.setattr(canary, "_run_once", fake_once)
    captured: dict[str, object] = {}
    real_adapter = canary.OpenAICompatStreamFn

    def spy(**kwargs):
        captured.update(kwargs)
        return real_adapter(**kwargs)

    monkeypatch.setattr(canary, "OpenAICompatStreamFn", spy)
    code = canary.main(_args(tmp_path) + ["--api-key-file", str(key_path)])

    assert code == canary.EXIT["ok"], (code, capsys.readouterr().out)
    assert captured.get("api_key") == EPHEMERAL_SECRET, "临时凭据必须真的递给适配器"
    report_text = canary.REPORT_PATH.read_text(encoding="utf-8")
    assert json.loads(report_text)["credential_source"] == "ephemeral-file"
    assert EPHEMERAL_SECRET not in report_text, "报告里不许出现凭据本身"
    assert EPHEMERAL_SECRET not in capsys.readouterr().out


@pytest.mark.parametrize("mode, reason", [(0o644, "其他用户可读"), (0o600, "命令行明文")])
def test_a_loose_key_file_or_a_command_line_key_is_refused_before_any_request(monkeypatch, tmp_path, capsys, mode, reason):
    """凭据形态也是这条命令的一部分：全局可读的文件、以及出现在进程列表里的明文，都直接拒。"""
    monkeypatch.setenv(canary.AUTHORIZATION_ENV, "1")

    def explode(**_kwargs):
        raise AssertionError(f"{reason} 这一格必须先拒，一次请求都不许发")

    monkeypatch.setattr(canary, "OpenAICompatStreamFn", explode)
    if mode == 0o600:
        code = canary.main(_args(tmp_path) + ["--api-key", EPHEMERAL_SECRET])
    else:
        code = canary.main(_args(tmp_path) + ["--api-key-file", str(_key_file(tmp_path, mode=mode))])

    assert code == canary.EXIT["not_authorized"], (reason, code, capsys.readouterr().out)
    printed = capsys.readouterr().out
    assert EPHEMERAL_SECRET not in printed
    assert "拒绝" in printed


def test_the_report_lands_outside_the_fixture_sweep_and_stays_untracked() -> None:
    """canary 的读数既不能撞清理版那道门，也不能被顺手提交上去。

    2026-09-25 真跑 §8-4 时它落在 `docs/implementation/fixtures/` 底下，而那份树是
    「每个原件都要有对应清理版」的判据范围 —— 跑一次 canary 就让
    `prepare_commit_fixtures --check` 红一条，症状和当时的改动毫无关系，最难查。
    现在它有自己的目录，并且和 `fixtures/` 一样被 git 忽略（报告含机器绝对路径与时间戳）。

    判的是**脚本里那份真常量**：本文件有个 autouse 夹具会把 `canary.REPORT_PATH`
    换到 tmp_path 下，读属性就只能量到夹具的形状。
    """
    import re
    import subprocess

    source = (ROOT / "scripts/p10_provider_canary.py").read_text(encoding="utf-8")
    declared = re.search(r'REPORT_PATH = REPO / "([^"]+)"', source)
    assert declared, "脚本里 REPORT_PATH 不再用 `REPO / \"…\"` 的写法了，这条守卫要看住的那件事就跑空了"
    relative = declared.group(1)
    report = ROOT / relative
    assert not report.is_relative_to(ROOT / "docs/implementation/fixtures"), (
        f"报告又回到被清理版扫描的那棵树里：{relative}")
    assert list(report.parts[-2:]) == ["canary", "p10-provider-canary.json"], relative
    done = subprocess.run(["git", "check-ignore", "-q", relative],
                          cwd=ROOT, capture_output=True, text=True, encoding="utf-8")
    assert done.returncode == 0, f"一次性仪器读数必须被 git 忽略，否则下一次真跑会污染提交集：{done.stderr[:160]}"


class _OnlyMode:
    """假文件：只提供 `_credential_file_is_private` 在 POSIX 那一支需要的 stat。"""

    def __init__(self, mode: int) -> None:
        self._mode = mode

    def stat(self):
        return type("S", (), {"st_mode": self._mode})()


def test_posix_still_judges_the_credential_file_by_mode(monkeypatch) -> None:
    """非 Windows 那一支一字未改：0600 私有、0644 不私有。"""
    monkeypatch.setattr(canary.os, "name", "posix")
    assert canary._credential_file_is_private(_OnlyMode(0o600))[0] is True
    assert canary._credential_file_is_private(_OnlyMode(0o644))[0] is False


def test_ntfs_credentials_are_judged_by_the_dacl_not_by_st_mode() -> None:
    """Windows 上 mode 那三位与 ACL 无关 —— 旧写法只看它，等于这道门在 NTFS 上永远进不去。

    2026-09-25 实测：作者给的临时凭据文件收紧 ACL 之后 `st_mode` 仍是 0o666，
    Git Bash 的 `chmod 600` 也不改 ACL（`icacls` 里 Users 组的继承 ACE 原样在）。
    所以判私有必须看 DACL，而且别的主体一旦有 Allow 就不算私有。
    """
    me = "SHENZY-INTEL" + chr(92) + "shenz"
    other = "BUILTIN" + chr(92) + "Users"
    system = "NT AUTHORITY" + chr(92) + "SYSTEM"
    assert private_file_acl.acl_is_private([(me, "Allow")], me) is True
    assert private_file_acl.acl_is_private([(me, "Allow"), (other, "Allow")], me) is False
    assert private_file_acl.acl_is_private([(system, "Allow")], me) is True
    assert private_file_acl.acl_is_private([], me) is False, "读不出主体就等于没证据，不许当合规"
    assert private_file_acl.acl_is_private([("stranger", "Deny")], me) is False, "没有 Allow 主体 = 没证据"


def test_another_domain_with_the_same_account_name_is_not_the_current_user() -> None:
    assert not private_file_acl.acl_is_private([(r"OTHER\writer", "Allow")], r"HOME\writer")


def test_owner_rights_only_grant_access_to_the_current_file_owner() -> None:
    rules = [("S-1-3-4", "Allow")]
    assert private_file_acl.acl_is_private(rules, "me", owner="me")
    assert not private_file_acl.acl_is_private(rules, "me", owner="other")
    assert not private_file_acl.acl_is_private([("me", "Allow")], "me", owner="other")


def test_an_unrecognised_access_rule_is_not_treated_as_private() -> None:
    assert not private_file_acl.acl_is_private([("me", "Allow"), ("other", "unknown")], "me")


def test_acl_lines_that_do_not_parse_are_dropped_not_guessed() -> None:
    """PowerShell 输出里坏行不猜成「没人能读」也不猜成「只有我能读」。"""
    NL = chr(10)
    rules = private_file_acl.acl_principals("me" + chr(92) + "x|Allow" + NL + NL + "garbage-no-separator" + NL)
    assert rules == [("me" + chr(92) + "x", "allow")], rules


def test_an_unreadable_dacl_refuses_the_credential_file(monkeypatch, tmp_path) -> None:
    """ACL 读不出来 → 拒（fail closed）。读不到不等于合规。"""
    monkeypatch.setattr(canary.os, "name", "nt")

    def boom(*_a, **_k):
        raise OSError("no powershell here")

    monkeypatch.setattr(private_file_acl.subprocess, "run", boom)
    ok, why = canary._credential_file_is_private(tmp_path / "key")
    assert ok is False and "读 ACL 失败" in why, why
