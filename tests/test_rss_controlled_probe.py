"""HR04（R4）：受控 RSS 量具的**有界退出**、样本保留与退出码合同。

独立探针里那条「尝试耗尽后空转、报告不存在」在这里落成常规回归，并补上它没有覆盖的部分：

* 双侧耗尽、单侧耗尽、先无效后有效、双侧有效；
* 单次超时 / 子进程非零退出 / 空输出 / 坏 JSON / 健康检查非 200 / 缺 RSS 字段一律标 invalid
  并把无效样本逐条留下（不删不利样本）；
* 非法参数（0/负数）由 argparse 报错，而不是静默加上限；
* `ru_maxrss` 的平台单位显式，不支持的平台明确拒绝。

全部用替身（monkeypatch `subprocess.run`），不起真实测量进程、不碰真实 vault。
"""

from __future__ import annotations

import importlib.util
import json
import signal
import subprocess
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]


class Deadline(Exception):
    """量具空转时的有界挂起指示器（修好之后不会触发；它保证 RED 表现为断言失败而不是卡死）。"""


class _bounded_main:
    """带墙钟上限地调用 `main`：超时就当一次“没终止”的证据交回给断言。"""

    def __init__(self, seconds: float = 1.0) -> None:
        self.seconds = seconds

    def __enter__(self):
        if not hasattr(signal, "SIGALRM"):
            # All external probes are stubbed. Bound the Python retry loop
            # on platforms without interval timers, including Windows.
            self.previous_trace = sys.gettrace()
            end = time.monotonic() + self.seconds

            def check_time(_frame, _event, _arg):
                if time.monotonic() >= end:
                    self._expire()
                return check_time

            sys.settrace(check_time)
            return self
        self.previous = signal.signal(signal.SIGALRM, self._expire)
        signal.setitimer(signal.ITIMER_REAL, self.seconds)
        return self

    @staticmethod
    def _expire(*_args):
        raise Deadline("the gauge did not terminate")

    def __exit__(self, *_exc):
        if not hasattr(signal, "SIGALRM"):
            sys.settrace(self.previous_trace)
            return False
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, self.previous)
        return False


def _load():
    spec = importlib.util.spec_from_file_location(
        "rss_controlled_probe", ROOT / "scripts" / "p01_rss_controlled.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


module = _load()


def _ok_run(**overrides):
    payload = {
        "import_main_ms": 12.0,
        "startup_lifespan_ms": 30.0,
        "rss_after_import_kib": 90_000,
        "rss_after_startup_kib": 92_000,
        "health_status": 200,
        "main_file": str(ROOT / "backend" / "main.py"),
    }
    payload.update(overrides)
    return subprocess.CompletedProcess(
        args=["python"], returncode=0, stdout=json.dumps(payload) + "\n", stderr=""
    )


def _patch(monkeypatch, results):
    """把「跑一次子进程」换成一个按次序吐结果的替身，并去掉负载/并发判定。"""

    calls: list[tuple[tuple, dict]] = []
    iterator = iter(results)

    def fake_run(*args, **kwargs):
        calls.append((args, kwargs))
        item = next(iterator)
        if isinstance(item, Exception):
            raise item
        if callable(item):
            return item(len(calls))
        return item

    monkeypatch.setattr(module.subprocess, "run", fake_run)
    monkeypatch.setattr(module, "_load1", lambda: 0.0)
    monkeypatch.setattr(module, "_competing_processes", lambda _roots=(): [])
    return calls


def _main(tmp_path, *, runs=1, max_attempts=3, baseline=None, candidate=None, timeout=1.0):
    output = tmp_path / "rss-report.json"
    try:
        with _bounded_main(timeout):
            code = module.main([
                "--baseline", str(baseline or ROOT),
                "--candidate", str(candidate or ROOT),
                "--runs", str(runs),
                "--max-attempts", str(max_attempts),
                "--out", str(output),
            ])
    except Deadline as deadline:  # 没终止：把这条事实当成失败交给断言
        code = f"did-not-terminate: {deadline}"
    report = json.loads(output.read_text(encoding="utf-8")) if output.is_file() else None
    return code, report, output


def test_two_sided_exhaustion_terminates_and_writes_an_insufficient_report(tmp_path, monkeypatch):
    calls = _patch(monkeypatch, [_ok_run(rss_after_startup_kib=None)] * 8)

    code, report, output = _main(tmp_path, runs=1, max_attempts=2)

    assert output.is_file(), "尝试耗尽后必须写出汇总（原来会一直空转）"
    assert report["verdict"]["status"] == "insufficient", report["verdict"]
    assert code == 2, f"insufficient 必须是约定的非零退出码：{code}"
    assert len(calls) <= 4, f"双侧各 2 次之后不许继续采样：{len(calls)} 次"
    invalid = [record for record in report["records"] if not record["valid"]]
    assert len(invalid) == len(report["records"]) == 4, report["records"]
    assert all(record.get("invalid_reason") for record in invalid)
    assert [record["run"] for record in invalid] == [1, 1, 2, 2], "尝试号与树要逐条留下"


def test_the_default_attempt_limits_also_terminate(tmp_path, monkeypatch):
    """默认 `--runs 3 / --max-attempts 9`：两侧始终无效时也要有界结束（不靠人为中断）。"""

    calls = _patch(monkeypatch, [_ok_run(rss_after_startup_kib=None)] * 20)
    output = tmp_path / "rss-report.json"
    try:
        with _bounded_main(2.0):
            code = module.main([
                "--baseline", str(ROOT), "--candidate", str(ROOT),
                "--out", str(output),
            ])
    except Deadline as deadline:  # pragma: no cover - 修好之后不会走到这里
        raise AssertionError(f"默认上限下没有终止：{deadline}") from None

    assert code == 2 and output.is_file()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["attempts"] == {"baseline": 9, "candidate": 9}, report["attempts"]
    assert len(calls) == 18, f"每侧最多 9 次尝试：{len(calls)}"


def test_one_sided_exhaustion_terminates(tmp_path, monkeypatch):
    # 轮次顺序是交错的（B,C | C,B | …）：候选侧两次都拿不到有效样本，基线侧一次就够。
    _patch(monkeypatch, [
        _ok_run(),
        _ok_run(rss_after_startup_kib=None),
        _ok_run(rss_after_startup_kib=None),
    ])

    code, report, _output = _main(tmp_path, runs=1, max_attempts=2)

    assert report["verdict"]["status"] == "insufficient", report["verdict"]
    assert code == 2
    assert report["valid_runs"] == {"baseline": 1, "candidate": 0}
    assert report["attempts"] == {"baseline": 1, "candidate": 2}
    assert len(report["records"]) == 3


def test_a_session_with_both_sides_valid_reports_a_comparison_and_exits_zero(tmp_path, monkeypatch):
    # 顺序按轮次交错：B1, C1, C2, B2。
    _patch(monkeypatch, [
        _ok_run(rss_after_startup_kib=100_000),
        _ok_run(rss_after_startup_kib=98_000),
        _ok_run(rss_after_startup_kib=98_100),
        _ok_run(rss_after_startup_kib=100_100),
    ])

    code, report, _output = _main(tmp_path, runs=2, max_attempts=4)

    assert code == 0, report["verdict"]
    assert report["verdict"]["status"] == "candidate_lower", report["verdict"]
    assert report["valid_runs"] == {"baseline": 2, "candidate": 2}
    assert report["delta"]["median_kib"] == pytest.approx(-2000.0)


def test_invalid_then_valid_keeps_every_sample(tmp_path, monkeypatch):
    _patch(monkeypatch, [
        _ok_run(rss_after_startup_kib=None),
        _ok_run(rss_after_startup_kib=92_000),
        _ok_run(rss_after_startup_kib=100_000),
    ])

    _code, report, _output = _main(tmp_path, runs=1, max_attempts=3)

    assert report["verdict"]["status"] == "candidate_lower", report["verdict"]
    assert len(report["records"]) == 3, "无效样本不许被删掉"
    assert report["records"][0]["valid"] is False and report["records"][1]["valid"] is True
    assert report["protocol"]["invalid_marked_not_deleted"] is True


@pytest.mark.parametrize(
    "canned, reason_part",
    [
        (subprocess.CompletedProcess(args=["python"], returncode=1, stdout="", stderr="boom"), "failed"),
        (subprocess.CompletedProcess(args=["python"], returncode=0, stdout="", stderr=""), "no output"),
        (subprocess.CompletedProcess(args=["python"], returncode=0, stdout="not json\n", stderr=""), "JSON"),
        (_ok_run(health_status=500), "health"),
        (_ok_run(rss_after_startup_kib=None), "rss"),
        (subprocess.TimeoutExpired(cmd="python", timeout=module.CHILD_TIMEOUT_SECONDS), "timeout"),
    ],
)
def test_every_kind_of_broken_sample_is_marked_invalid_and_never_valid(tmp_path, monkeypatch, canned, reason_part):
    _patch(monkeypatch, [canned, _ok_run(rss_after_startup_kib=None)])

    _code, report, _output = _main(tmp_path, runs=1, max_attempts=1)

    record = report["records"][0]
    assert record["valid"] is False, record
    assert reason_part in str(record.get("invalid_reason") or ""), record


@pytest.mark.parametrize("flag, value", [("--runs", "0"), ("--runs", "-1"), ("--max-attempts", "0"), ("--max-attempts", "-3")])
def test_illegal_parameters_are_rejected_by_argparse(tmp_path, flag, value):
    with pytest.raises(SystemExit) as raised:
        module.main([
            "--baseline", str(ROOT), "--candidate", str(ROOT),
            flag, value, "--out", str(tmp_path / "rss.json"),
        ])
    assert raised.value.code == 2, "非法参数必须由 argparse 报错（退出码 2），不可静默加上限"


def test_a_missing_tree_is_an_environment_error_not_a_comparison(tmp_path):
    code = module.main([
        "--baseline", str(tmp_path / "nope"), "--candidate", str(ROOT),
        "--out", str(tmp_path / "rss.json"),
    ])
    assert code == 3, "起不来的树不能被当成一次成功比较"
    assert not (tmp_path / "rss.json").exists()


def test_ru_maxrss_units_are_explicit_per_platform():
    """macOS 的 `ru_maxrss` 是字节，Linux 的是 KiB —— 不把前者那一除 1024 套到后者。"""

    source = module.CHILD

    def rss_kib(platform: str, raw: int) -> int:
        body = source.split("def rss_kib():", 1)[1].split("\nt0 =", 1)[0]
        namespace: dict = {
            "sys": SimpleNamespace(platform=platform),
            "resource": SimpleNamespace(
                RUSAGE_SELF=0,
                getrusage=lambda _who: SimpleNamespace(ru_maxrss=raw),
            ),
        }
        exec("def rss_kib():" + body, namespace)  # noqa: S102 - 量具自己的那段源码
        return namespace["rss_kib"]()

    assert rss_kib("darwin", 2_048_000) == 2000, "macOS：字节 → KiB"
    assert rss_kib("linux", 2_048_000) == 2_048_000, "Linux：本来就是 KiB，不能再除一次"
    with pytest.raises(SystemExit):
        rss_kib("win32", 2_048_000)
    assert '"darwin"' in source and '"linux"' in source, "平台分支要显式写出来"
