"""H50-03：宿主控制能力的拒绝语义与身份边界，对着**真实**控制库跑一遍。

`scripts/h50_port_capability_probe.py` 是那段可运行的证据（16 条断言），这一格负责：

* 探针本身必须通过（子进程、有界超时、UTF-8 显式）；
* 「关闭能力」是明确拒绝，而不是 `isinstance` 通过或空方法返回 None；
* `require_execution_bindings` **不**检查能力开关 —— 宿主闸门必须自己读
  `orchestration_enabled`（这条写进 ADR，也在这里钉住，免得以后有人只调它就说"已接通"）；
* 产品任务表与 execution Task 表是两张表，产品行不会被写进控制表。

不启动服务、不读真实 vault：全部在 pytest 的临时目录里。
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[1]
if str(REPO / "tests") not in sys.path:
    sys.path.insert(0, str(REPO / "tests"))

from child_process import run_python_child  # noqa: E402

PROBE = REPO / "scripts" / "h50_port_capability_probe.py"


def test_the_public_control_store_provides_every_port_method(tmp_path: Path) -> None:
    out = tmp_path / "probe.json"
    result = run_python_child([str(PROBE), "--out", str(out)], timeout=180)
    assert result.returncode == 0, result.stdout + result.stderr
    report = json.loads(out.read_text(encoding="utf-8"))
    assert report["ok"] is True and report["failed"] == 0
    names = [item["claim"] for item in report["claims"]]
    assert "四个 port 的方法全部可调用" in names
    coverage = next(item["detail"] for item in report["claims"] if item["claim"] == "四个 port 的方法全部可调用")
    assert coverage["OrchestrationStore"] == {"methods": 27, "missing": []}
    assert coverage["ExecutionBindingStore"] == {"methods": 2, "missing": []}
    assert coverage["TypedBudgetStore"] == {"methods": 15, "missing": []}
    assert coverage["CoordinationStore"] == {"methods": 17, "missing": []}


def test_a_disabled_store_refuses_instead_of_pretending(tmp_path: Path) -> None:
    from yanxu_harness.plans.ports import require_orchestration
    from yanxu_harness.plans.types import PlanRefused
    from yanxu_harness.tasks import SqliteControlStore

    db = tmp_path / "agent.sqlite3"
    store = SqliteControlStore(db)
    try:
        assert getattr(store, "orchestration_enabled", None) is False
        with pytest.raises(PlanRefused) as refusal:
            require_orchestration(store)
        assert refusal.value.reason_code == "store_unsupported"
    finally:
        store.close()


def test_require_execution_bindings_is_presence_only_so_the_host_gate_rechecks(tmp_path: Path) -> None:
    """这条是 H50-03 最重要的实测结论：protocol 在 ≠ 能力开。"""

    from yanxu_harness.plans.ports import require_execution_bindings
    from yanxu_harness.tasks import SqliteControlStore

    store = SqliteControlStore(tmp_path / "agent.sqlite3")
    try:
        assert require_execution_bindings(store) is store, "方法在就返回 store：所以不能只靠它"
        assert store.orchestration_enabled is False, "能力本身是关的"
    finally:
        store.close()


def test_the_product_task_table_is_not_the_execution_task_table(tmp_path: Path) -> None:
    """产品批次与 execution Task 分属两张表：一个是作者组织语义，一个是控制事实。"""

    import sqlite3

    from yanxu_harness.tasks import SqliteControlStore

    db = tmp_path / "agent.sqlite3"
    with sqlite3.connect(db) as conn:
        conn.execute("CREATE TABLE agent_v2_tasks (task_id TEXT PRIMARY KEY, title TEXT)")
        conn.execute("INSERT INTO agent_v2_tasks(task_id, title) VALUES ('product-1', '作者批次')")
    store = SqliteControlStore(db, enable_orchestration=True)
    try:
        with sqlite3.connect(db) as conn:
            names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            assert {"agent_v2_tasks", "tasks", "plan_records"} <= names
            assert conn.execute("SELECT COUNT(*) FROM agent_v2_tasks").fetchone()[0] == 1
            assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 0
    finally:
        store.close()


def test_a_read_only_open_never_creates_the_control_schema(tmp_path: Path) -> None:
    """只读打开不建表：没有（或只有一半）控制 schema 就明确拒绝。

    两种缺失形状分开测，因为拒绝面不同：

    * 连 harness schema 都没有（全新文件）→ `sqlite3.OperationalError`（没有 `harness_meta`）；
    * harness schema 在、控制表不在 → `ContractError`（“reader does not create one”）。

    两种都必须**一个表都不建**，这正是 H50-04 迁移演练的前置条件。
    """

    import sqlite3

    from yanxu_harness.errors import ContractError
    from yanxu_harness.tasks import SqliteControlStore

    fresh = tmp_path / "fresh.sqlite3"
    with sqlite3.connect(fresh) as conn:
        conn.execute("CREATE TABLE agent_v2_tasks (task_id TEXT PRIMARY KEY)")
    with pytest.raises((ContractError, sqlite3.OperationalError)):
        SqliteControlStore(fresh, read_only=True)
    with sqlite3.connect(fresh) as conn:
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert names == {"agent_v2_tasks"}, f"只读打开建了表：{sorted(names)}"

    half = tmp_path / "half.sqlite3"
    with sqlite3.connect(half) as conn:
        conn.execute("CREATE TABLE harness_meta (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        conn.execute("INSERT INTO harness_meta(key, value) VALUES ('schema_version', '1')")
    with pytest.raises(ContractError):
        SqliteControlStore(half, read_only=True)
    with sqlite3.connect(half) as conn:
        names = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert names == {"harness_meta"}, f"只读打开建了控制表：{sorted(names)}"
