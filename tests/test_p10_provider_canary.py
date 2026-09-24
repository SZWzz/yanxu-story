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

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

import importlib.util  # noqa: E402

_spec = importlib.util.spec_from_file_location("p10_provider_canary", ROOT / "scripts/p10_provider_canary.py")
canary = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(canary)
from stub_openai_server import StubProvider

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

    assert code == canary.EXIT["ok"], (printed, json.loads(canary.REPORT_PATH.read_text()))
    report = json.loads(canary.REPORT_PATH.read_text(encoding="utf-8"))
    assert report["request"]["delta_frames"] >= 1, "交付物依赖的流式形状在真适配器上不成立"
    assert report["request"]["stop_reason"] == "stop"
    assert SENTINEL not in canary.REPORT_PATH.read_text(encoding="utf-8"), "报告里出现凭据"
    assert "key_present" in canary.REPORT_PATH.read_text(encoding="utf-8")


@pytest.mark.parametrize(
    ("outcome", "expected"),
    [
        ({"stop_reason": "error", "error_message": "provider_rate_limited: 429", "text_chars": 0,
          "text_head": "", "frame_kinds": ["error"], "delta_frames": 0,
          "usage": {"input": None, "output": None, "total": None}}, "provider_failed"),
        ({"stop_reason": "stop", "error_message": None, "text_chars": 12, "text_head": "一句话",
          "frame_kinds": ["done", "start"], "delta_frames": 0,
          "usage": {"input": 1, "output": 1, "total": 2}}, "shape_mismatch"),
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
    path = tmp_path / "canary.key"
    path.write_text(secret + "\n", encoding="utf-8")
    path.chmod(mode)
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
