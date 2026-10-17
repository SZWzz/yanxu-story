"""HA03 C6：摘要的等待上界 = min(摘要自己的期限, 这一跑剩余期限)。

摘要不是独立的一次运行：它发生在某一跑里。所以它不能比那一跑活得更久 —— 否则一次「摘要拖过
运行期限」会让整跑以超时收尾，而摘要本身并不产生正典效果。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from backend.agent_service import summary_wait_budget


def _created(seconds_ago: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds_ago)).isoformat()


def test_without_a_run_deadline_the_summary_keeps_its_own_budget():
    seconds, source = summary_wait_budget(
        attempt_created_at=_created(1), summary_deadline_seconds=45, run_deadline_seconds=None
    )
    assert (seconds, source) == (45.0, "summary")


def test_a_longer_summary_budget_is_capped_by_the_remaining_run_time():
    # 这一跑只剩约 10 秒，而摘要自己想要 45 秒 → 取 10 秒那一侧。
    seconds, source = summary_wait_budget(
        attempt_created_at=_created(20), summary_deadline_seconds=45, run_deadline_seconds=30
    )
    assert source == "run"
    assert 8.0 <= seconds <= 11.0, seconds


def test_an_expired_run_leaves_no_time_for_a_summary():
    seconds, source = summary_wait_budget(
        attempt_created_at=_created(120), summary_deadline_seconds=45, run_deadline_seconds=30
    )
    assert source == "run"
    assert seconds <= 0, "跑到期了就不该再给摘要任何时间"


def test_an_unusable_start_time_falls_back_to_the_summary_budget():
    """`created_at` 缺失或不是 ISO 时间：**不猜**这一跑剩多久，退回摘要自己的期限。"""

    for value in (None, "", "not-a-time"):
        seconds, source = summary_wait_budget(
            attempt_created_at=value, summary_deadline_seconds=45, run_deadline_seconds=30
        )
        assert (seconds, source) == (45.0, "summary"), value
