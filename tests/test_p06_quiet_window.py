"""`scripts/p06_perf_stream_baseline.py` 的「安静窗口」：测量条件必须是**脚本自己的断言**。

perf 基线 §3.1 要求「窗口内无并发负载」，而量具**原本**那条门是 `load1 < 核数` —— 在 10 核机器上
`load1 = 9.9` 也算「可以测」（那条粗门今天仍在，但它自己注明不是安静要求；安静门由下面这些用例补上）。§3.12 / §3.14 那两趟「安静窗口」其实是人工把关（我按 `load1 < 2`
挑时机），样本里只留下一个 `conditions.load1` 给人复核。这就是 §3.14 末尾自己记下的一格弱点：
**测量条件是手写的承诺时，它不属于机器，也就不属于证据。**

这里钉三件事：阈值有明确定义且可核对；判定看**窗口内峰值**而不是跑前那一次；
窗口不安静时**拒绝产出数字**（退出码非 0），而不是照常打印「过 / 不过」。
"""

from __future__ import annotations

import importlib.util
import base64
import json
import sys

import pytest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("p06_perf", REPO / "scripts/p06_perf_stream_baseline.py")
P06 = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules["p06_perf"] = P06
SPEC.loader.exec_module(P06)


def test_p06_turn_collection_waits_for_durable_run_finalization():
    """assistant_message_completed precedes final_success and run_finished; it is not a sample boundary."""
    assert "assistant_message_completed" not in P06.TERMINAL
    assert {"run_finished", "run_failed", "run_canceled", "run_unknown"} <= P06.TERMINAL


def test_the_old_gate_is_loose_on_purpose_and_the_new_threshold_is_not(tmp_path, monkeypatch):
    """`load1 < 核数` 拦的是「机器爆了」；§3.1 要的是「窗口安静」。两个门都要在，后者才是要钉的那个。"""
    assert P06._load_gate(9.9, 10) is True, "旧的硬门留着：9.9/10 核仍然放行（它本来就是防爆）"
    monkeypatch.delenv("P06_QUIET_LOAD1", raising=False)
    assert P06._quiet_threshold(10) == 2.0
    assert P06._quiet_threshold(4) == 1.0, "小机器按核数/4 收紧，不能恒为 2"
    assert P06._quiet_threshold(2) == 0.5
    assert P06._quiet_threshold(10) < 9.9, "安静门必须比防爆门严 —— 这才是本轮要补的那格"


def test_a_misconfigured_threshold_refuses_instead_of_silently_using_the_default(monkeypatch):
    """写错 `P06_QUIET_LOAD1` 时「退回默认」等于用操作者以为没在用的门跑掉一趟测量。"""
    monkeypatch.setenv("P06_QUIET_LOAD1", "two")
    assert P06._quiet_threshold(10) is None
    monkeypatch.setenv("P06_QUIET_LOAD1", "0")
    assert P06._quiet_threshold(10) is None, "0 或负数是误配，不是「永远安静」"
    monkeypatch.setenv("P06_QUIET_LOAD1", "1.5")
    assert P06._quiet_threshold(10) == 1.5, "显式覆盖要真的生效，否则这格旋钮是假的"


def test_the_window_is_judged_on_the_peak_over_every_sample_not_the_first_one():
    """跑前 1.0、中途 6.2、跑完又落回 1.1 —— 这一趟的数字是在负载下取的。"""
    noisy_mid_run = [1.0, 1.9, 6.2, 1.1]
    state = P06._quiet_state(noisy_mid_run, 2.0)
    assert state["ok"] is False, state
    assert state["peak_load1"] == 6.2, "判据要能指出是哪一次采样的峰"
    assert state["samples"] == noisy_mid_run, "采样必须随样本一起留下，不然「安静」不可复核"
    assert P06._quiet_state([1.0, 1.4, 1.7], 2.0)["ok"] is True
    assert P06._quiet_state([], 2.0)["ok"] is False, "一次都没采到不等于安静"


def test_the_three_published_runs_classify_the_way_the_perf_doc_describes_them():
    """§3.12 安静 pass A = 1.85、§3.13 忙碌 = 3.04、§3.14 安静 = 1.77（都是 10 核机器）。

    新阈值必须把两趟「安静」放行、把那一趟「忙碌」判成环境阻塞 —— 否则这一格改动就是在
    事后挑一个能让自己通过的数。
    """
    threshold = P06._quiet_threshold(10)
    assert P06._quiet_state([1.85], threshold)["ok"] is True
    assert P06._quiet_state([1.77], threshold)["ok"] is True
    assert P06._quiet_state([3.04], threshold)["ok"] is False


def test_a_noisy_window_withholds_the_numbers_instead_of_publishing_verdicts(tmp_path, monkeypatch):
    """不安静就不出数字：写下的那份样本要自己声明「这一份不作判定」。"""
    report = {"conditions": {"load1": 3.04}, "passes": {"短答": {"ok": 104}}}
    quiet = P06._quiet_state([3.04, 2.6], 2.0)
    code = P06._finish(report, quiet, tmp_path / "noisy.json")
    assert code == 1, f"环境阻塞必须走非零退出码，实得 {code}"
    written = json.loads((tmp_path / "noisy.json").read_text(encoding="utf-8"))
    assert written["verdict_withheld"], "样本要自证它不是判定用样本"
    assert written["conditions"]["quiet_window"]["peak_load1"] == 3.04

    ok_report = {"conditions": {"load1": 1.77}, "passes": {"短答": {"ok": 104}}}
    good = P06._quiet_state([1.77, 1.6], 2.0)
    assert P06._finish(ok_report, good, tmp_path / "quiet.json") == 0
    published = json.loads((tmp_path / "quiet.json").read_text(encoding="utf-8"))
    assert "verdict_withheld" not in published, "安静的那趟不许被顺手标成不作判定"


def test_no_successful_sample_still_wins_over_the_quiet_verdict(tmp_path):
    """两条拒绝理由同时成立时，先报「没有任何成功样本」—— 那才是这趟真正的死因。"""
    report = {"conditions": {"load1": 1.5}, "passes": {"短答": {"ok": 0}, "3120": {"ok": 0}}}
    assert P06._finish(report, P06._quiet_state([1.5], 2.0), tmp_path / "empty.json") == 1
    assert json.loads((tmp_path / "empty.json").read_text(encoding="utf-8"))["verdict_withheld"]


def test_generation_to_delivery_is_matched_by_row_id(tmp_path):
    """#23 批准的口径：「事件生成 → 客户端交付延迟」按 durable 行的 id 配对，不是"第一个带名事件"。

    作者裁定：事件必须通过 ID 对应；`P06_STUB_DELAY ≥ 200 ms` 是**交付能在生成结束前发生**的前提，
    不是延迟预算；作者可见进度与正文帧间隔分成两格，不许混成一个指标。
    """
    # 时间戳刻意取小值：1.7e18 ns 这个量级上 float64 已经存不下纳秒位（2^53 ≈ 9e15），
    # 拿真实 epoch 当夹具会让"到达"自己先错掉。wall − mono 的换算在生产里是减法后再乘，
    # 精度 ~0.2 µs，够用；这里只验配对口径。
    wall_minus_mono = 0.0
    frames = [
        # (事件名, 帧 id（来自 `id:` 行）, 载荷 created_at（秒）, 到达（monotonic ns）, 载荷自带行 id)
        ("run_queued", "1", 10.000, 10_005_000_000, "1"),
        ("model_started", "2", 10.010, 10_022_000_000, "2"),
        ("assistant_message_delta", "3", 10.020, 10_110_000_000, "3"),
    ]
    got = P06.generation_to_delivery_ms(frames, wall_minus_mono=wall_minus_mono)
    assert got["mismatches"] == [], got
    assert got["clock_anomalies"] == [], got
    # 交付延迟 = 到达(wall 化) − 行自带 created_at
    assert got["by_event_ms"]["run_queued"] == pytest.approx(5.0, abs=0.5)
    assert got["by_event_ms"]["model_started"] == pytest.approx(12.0, abs=0.5)
    # 两格分开：进度可见性只数状态帧，不把正文 delta 混进来
    assert got["progress_ms"]["p95"] == pytest.approx(max(5.0, 12.0), abs=0.7)
    assert got["progress_ms"]["n"] == 2, "每一格自己带样本量"


def test_generation_to_delivery_accepts_n07_opaque_cursor_bound_to_event_payload():
    """N07 uses an opaque project/session/epoch cursor in SSE id, not the numeric sequence."""
    cursor_payload = {
        "v": 1,
        "project_id": "alpha",
        "session_id": "session-alpha",
        "epoch": "epoch-alpha",
        "sequence": 17,
    }
    cursor = base64.urlsafe_b64encode(
        json.dumps(cursor_payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    event_payload = {"project_id": "alpha", "session_id": "session-alpha", "sequence": 17}

    got = P06.generation_to_delivery_ms(
        [("run_started", cursor, 10.0, 10_005_000_000, event_payload)],
        wall_minus_mono=0.0,
    )

    assert got["mismatches"] == [], got
    assert got["pairs"] == [("run_started", pytest.approx(5.0, abs=0.5))]


def test_generation_to_delivery_rejects_opaque_cursor_sequence_or_scope_mismatch():
    cursor_payload = {
        "v": 1,
        "project_id": "alpha",
        "session_id": "session-alpha",
        "epoch": "epoch-alpha",
        "sequence": 18,
    }
    cursor = base64.urlsafe_b64encode(
        json.dumps(cursor_payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    event_payload = {"project_id": "alpha", "session_id": "session-alpha", "sequence": 17}

    got = P06.generation_to_delivery_ms(
        [("run_started", cursor, 10.0, 10_005_000_000, event_payload)],
        wall_minus_mono=0.0,
    )

    assert len(got["mismatches"]) == 1, got
    assert got["pairs"] == [], got


def test_generation_to_delivery_rejects_opaque_cursor_with_wrong_project_scope():
    cursor_payload = {
        "v": 1,
        "project_id": "beta",
        "session_id": "session-alpha",
        "epoch": "epoch-alpha",
        "sequence": 17,
    }
    cursor = base64.urlsafe_b64encode(
        json.dumps(cursor_payload, separators=(",", ":")).encode("utf-8")
    ).decode("ascii").rstrip("=")
    event_payload = {"project_id": "alpha", "session_id": "session-alpha", "sequence": 17}

    got = P06.generation_to_delivery_ms(
        [("run_started", cursor, 10.0, 10_005_000_000, event_payload)],
        wall_minus_mono=0.0,
    )

    assert len(got["mismatches"]) == 1, got
    assert got["mismatches"][0]["scope_mismatch"] is True
    assert got["pairs"] == [], got


def test_generation_to_delivery_refuses_unmatched_ids(tmp_path):
    """帧 id 与载荷里的行 id 不一致 → 这一格必须被拒收并点名，而不是悄悄算个近似数。"""

    frames = [("run_queued", "7", 10.0, 10_005_000_000, "9")]   # 帧 id 7 ≠ 载荷行 id 9
    got = P06.generation_to_delivery_ms(frames, wall_minus_mono=0.0)
    assert got["by_event_ms"] == {}, got
    assert got["mismatches"], "id 对不上时必须留下证据"
    assert got["progress_ms"] == {}, "没有可统计的帧时这一格是空的，不是 0"


def test_stub_delay_is_a_precondition_not_a_budget(tmp_path):
    """`P06_STUB_DELAY < 200 ms` 时不能给出交付延迟的预算判定 —— 那时事件可能生成本身就是瓶颈。"""
    delivery_budget_eligibility = P06.delivery_budget_eligibility

    ok, reason = delivery_budget_eligibility(stub_delay_ms=0, quiet=True)
    assert not ok and "200" in reason
    ok, _ = delivery_budget_eligibility(stub_delay_ms=250, quiet=True)
    assert ok
    ok, reason = delivery_budget_eligibility(stub_delay_ms=250, quiet=False)
    assert not ok and "安静" in reason


def test_delivery_metric_names_its_start_point_honestly():
    """起点必须是「事件生成」而不是「durable 行提交」—— 代码里 `created_at` 取在 BEGIN IMMEDIATE 之前。

    `backend/agent_store.py#append_event` 先 `now = _now()` 再开事务，所以这段区间含
    写锁等待、INSERT、commit、进程内发布、传输、客户端解析。名字若说"提交后"，
    就会把"锁等了三毫秒"算成网络的账。
    """
    got = P06.generation_to_delivery_ms(
        [("run_queued", "1", 10.0, 10_005_000_000, "1")], wall_minus_mono=0.0)
    assert got["start_point"] == "事件生成（append_event 取时间戳，在 BEGIN IMMEDIATE 之前）"
    assert got["includes"] == ["写锁等待", "INSERT", "commit", "进程内发布", "传输", "客户端解析"]
    assert got["by_event_ms"]["run_queued"] == pytest.approx(5.0, abs=0.5)


def test_clock_anomalies_are_reported_not_silently_dropped():
    """到达时刻早于生成时刻 = 时钟或换算异常：必须单独列出来，并且不许静默算进分位数。"""
    frames = [
        ("run_queued", "1", 10.0, 10_005_000_000, "1"),
        ("model_started", "2", 20.0, 20_000_000_000 - 5_000_000, "2"),   # 负 5 ms
    ]
    got = P06.generation_to_delivery_ms(frames, wall_minus_mono=0.0)
    assert len(got["clock_anomalies"]) == 1, got
    assert got["clock_anomalies"][0]["event"] == "model_started"
    assert "model_started" not in got["by_event_ms"], "异常那一格不能进统计"
    assert got["pairs"] == [("run_queued", 5.0)]


def test_wall_to_monotonic_conversion_is_rechecked_and_bounded():
    """换算常数原来只在 import 时取一次 —— 中途 NTP 步进或休眠会整批污染却没痕迹。

    现在每回合现取并核对漂移：超过 `CLOCK_DRIFT_TOLERANCE_S` 就不作交付判定。
    """
    assert P06.CLOCK_DRIFT_TOLERANCE_S <= 0.005, "容差不能宽到把秒级步进当成噪声"
    ok, why = P06.clock_conversion_eligible(drift_s=0.9, quiet=True, stub_delay_ms=250)
    assert not ok and "漂移" in why
    ok, _ = P06.clock_conversion_eligible(drift_s=0.0002, quiet=True, stub_delay_ms=250)
    assert ok
    # 那道"import 时取一次"的旧尺子不许以任何形式回来：留着它，下一趟就会有人拿它当换算用
    assert not hasattr(P06, "WALL_MINUS_MONO"), "换算常数必须每回合现取，不能有进程级的一次性副本"
    a, b = P06._wall_minus_mono(), P06._wall_minus_mono()
    assert isinstance(a, float) and abs(a - b) < 1.0, "两次取值该落在同一条尺子上（差值是耗时，不是跳变）"


def _turn_sample(ok: bool = True, **over) -> dict:
    """造一份 `_measure_turn` 形状的成功样本：只填 `_summarize` 真读的那几格。"""
    base = {
        "ok": ok,
        "reason": None,
        "frame_gaps_ms": [300.0, 300.0],
        "wall_minus_mono": 1_700_000_000.5,
        "first_event_ms": 40.0, "post_handler_ms": 10.0, "sse_delivery_ms": 30.0,
        "server_side_ms": 15.0, "delivery_ms": 25.0,
        "first_delta_ms": 200.0, "turn_ms": 1000.0, "delta_frames": 4, "delta_chars": 96,
        "event_names": ["run_queued", "assistant_message_delta"],
        "delivery_by_event_ms": {}, "row_gaps_ms": {},
        "generation_to_delivery": {
            "pairs": [("run_queued", 5.0), ("model_started", 12.0), ("assistant_message_delta", 300.0)],
            "mismatches": [], "clock_anomalies": [],
        },
    }
    base.update(over)
    return base


def test_progress_visibility_and_frame_interval_stay_two_separate_cells():
    """#23 要求「作者可见进度」与「正文帧间隔」分成两格：混成一个数就再也说不慢在哪。"""
    summary = P06._summarize([_turn_sample()], [])
    assert summary["generation_to_delivery_progress_n"] == 2, "进度帧只数状态帧"
    assert summary["generation_to_delivery_delta_n"] == 1, "正文 delta 单独一格"
    assert summary["generation_to_delivery_n"] == 3, "总数是配对的格数，不是某一格的 n"
    # 每一格自己带样本量：单独看这格也知道它够不够当分位数
    assert summary["generation_to_delivery_progress_ms"]["n"] == 2
    assert summary["generation_to_delivery_delta_ms"]["n"] == 1
    assert summary["generation_to_delivery_progress_ms"]["thin_sample"] is True


def test_anomalies_from_a_discarded_turn_are_still_counted():
    """没通过的那一回合留下的错配/时钟异常也要数 —— 只数成功样本等于把坏消息跟着回合丢掉。"""
    bad = _turn_sample(ok=False, reason="未完成")
    bad["generation_to_delivery"] = {
        "pairs": [("run_queued", 5.0)], "mismatches": [{"event": "run_queued", "frame_id": "7", "payload_id": "9"}],
        "clock_anomalies": [{"event": "model_started", "row_id": "8", "computed_ms": -5.0}],
    }
    summary = P06._summarize([_turn_sample(), bad], [])
    assert summary["delivery_id_mismatches"] == 1, summary
    assert summary["delivery_clock_anomalies"] == 1, summary


def test_shapes_can_be_narrowed_but_never_silently(tmp_path, monkeypatch):
    """注入等待的那扇窗口只跑得起短答 —— 但"少跑了一个形状"必须写在样本里，不能靠我记得。

    长答在 `P06_STUB_DELAY=250 ms` 下是 130 帧 × 250 ms ≈ 33 秒/回合，一百回合要一小时；
    而交付那一格要的进度帧在短答里一样会出现。省时间可以，**偷偷换口径**不行。
    """
    monkeypatch.delenv("P06_SHAPES", raising=False)
    assert set(P06._shapes_selected()) == {"short", "long"}, "不设旋钮时两个形状都要跑"
    monkeypatch.setenv("P06_SHAPES", "short")
    assert P06._shapes_selected() == {"short": P06.SHAPES["short"]}
    monkeypatch.setenv("P06_SHAPES", "long,short")
    assert set(P06._shapes_selected()) == {"short", "long"}
    monkeypatch.setenv("P06_SHAPES", "nonsense")
    with pytest.raises(SystemExit) as raised:
        P06._shapes_selected()
    assert "nonsense" in str(raised.value), "写错形状名不能退回默认 —— 那等于跑了一扇没打算跑的窗口"


def test_a_single_turn_shape_cannot_claim_zero_drift(tmp_path):
    """只有一回合时首末之差恒为 0 —— 那是「没量到」，不是「没漂」，不许据此放行交付判定。"""
    one = _turn_sample()
    summary = P06._summarize([one], [])
    assert summary["clock_spread_s"] == 0.0
    assert summary["clock_spread_measurable"] is False
    report = {"conditions": {"load1": 1.2}, "passes": {"短答": {"ok": 1, **summary}}}
    assert P06._finish(report, P06._quiet_state([1.2], 2.0), tmp_path / "one.json") == 0
    budget = report["conditions"]["generation_to_delivery_budget"]
    assert budget["eligible"] is False and "漂移" in budget["reason"], budget
    assert budget["clock_drift_s"] is None, "未知要印成未知，不能四舍五入成 0"

    two = P06._summarize([one, _turn_sample(wall_minus_mono=1_700_000_001.5)], [])
    assert two["clock_spread_measurable"] is True and two["clock_spread_s"] == 1.0
