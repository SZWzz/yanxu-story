"""可选 sqlite-vec adapter 与可证明的 Python 回退（SV03）。

native 是可选 extra。这些用例因此分两层：

* **回退层在基础环境里跑**：python policy 绝不 import/load 原生包；auto 在包缺失、加载失败、
  连接不能加载扩展时都退成 python 并给出原因；已注册的连接不重复 load；加载失败后必须把
  「禁止任意扩展加载」恢复。这些都用假包/假连接证明，不依赖真装 sqlite-vec。
* **真 native 层只在装了 extra 的环境跑**：真的加载 0.1.9、真的 `vec_version()`、native 距离与
  Python 余弦合同在 1e-5 内一致、零向量不会变成有限分数。缺包时这些用例可 skip，但
  `STORYIDE_REQUIRE_NATIVE=1` 会让 skip 变成失败 —— native 安装 gate 必须用这个开关，skip 不算通过。
"""

from __future__ import annotations

import importlib
import math
import os
import sqlite3
import struct
import sys
import types

import pytest

from backend import story_rag_native
from backend.story_rag_index_repository import _cosine
from backend.story_rag_native import BACKEND_NATIVE, BACKEND_PYTHON, prepare_native

REPO = __import__("pathlib").Path(__file__).resolve().parents[1]
REQUIRE_NATIVE = os.environ.get("STORYIDE_REQUIRE_NATIVE") == "1"

try:  # the real optional extra, when installed
    import sqlite_vec  # noqa: F401
    HAVE_NATIVE = True
except ImportError:
    HAVE_NATIVE = False


def _native_gate(*, available: bool | None = None, required: bool | None = None) -> None:
    """Skip a native-only case, or fail it when the native gate demanded it run."""

    available = HAVE_NATIVE if available is None else available
    required = REQUIRE_NATIVE if required is None else required
    if available:
        return
    if required:
        pytest.fail("sqlite-vec is required for this gate (STORYIDE_REQUIRE_NATIVE=1) but is not installed")
    pytest.skip("the sqlite-vec extra is not installed")


class _RecordingConnection:
    """A deterministic adapter fake that records toggles without platform extensions."""

    def __init__(self) -> None:
        self.toggles: list[bool] = []

    def enable_load_extension(self, value: bool) -> None:
        self.toggles.append(bool(value))

    def execute(self, *args, **kwargs):
        raise sqlite3.OperationalError("vec_version is not registered")

    def close(self) -> None:
        return None


class _RegisteredConnection:
    def execute(self, sql, *args, **kwargs):
        if sql == "SELECT vec_version()":
            return type("Row", (), {"fetchone": lambda _self: ("v0.0.0-test",)})()
        raise sqlite3.OperationalError("unexpected query")

    def enable_load_extension(self, _value):
        raise AssertionError("a registered connection must not be reloaded")


class _NoExtensionConnection:
    def __init__(self) -> None:
        self.real = sqlite3.connect(":memory:")

    def execute(self, *args, **kwargs):
        return self.real.execute(*args, **kwargs)


def _fake_package(monkeypatch, load):
    module = types.ModuleType("sqlite_vec")
    module.load = load
    monkeypatch.setitem(sys.modules, "sqlite_vec", module)
    return module


def test_the_native_extra_is_optional_and_the_adapter_imports_it_lazily():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    base, _, optional = text.partition("[project.optional-dependencies]")
    assert "sqlite-vec==0.1.9" in base + optional
    assert "retrieval-native" in optional, "native 必须作为可选 extra 声明"
    assert "sqlite-vec" not in base, "native 不能进基础依赖，基础安装要照旧可用"

    source = (REPO / "backend" / "story_rag_native.py").read_text(encoding="utf-8")
    assert "import sqlite_vec" not in source, "可选包必须是惰性 import，不能进模块导入期"
    assert "import_module(" in source and '_NATIVE_MODULE = "sqlite_vec"' in source

    sys.modules.pop("sqlite_vec", None)
    importlib.import_module("backend.story_rag_native")
    assert "sqlite_vec" not in sys.modules, "导入 adapter 不许把可选包拉进来"


def test_the_policy_reads_the_environment_and_refuses_a_typo(monkeypatch):
    monkeypatch.delenv("STORYIDE_RAG_BACKEND", raising=False)
    assert story_rag_native.backend_policy() == "auto"
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "python")
    assert story_rag_native.backend_policy() == "python"
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "auto")
    assert story_rag_native.backend_policy() == "auto"
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "sqlite-vec")
    with pytest.raises(ValueError):
        story_rag_native.backend_policy()


def test_python_policy_never_touches_a_loadable_package(monkeypatch):
    calls: list[str] = []
    _fake_package(monkeypatch, lambda connection: calls.append("load"))
    connection = _RecordingConnection()
    try:
        result = prepare_native(connection, policy="python")
        assert result["backend"] == BACKEND_PYTHON
        assert result["status"] == "unavailable"
        assert result["reason"] == "policy-python"
        assert calls == [] and connection.toggles == [], "python policy 不许 import 或 load 原生包"
    finally:
        connection.close()


def test_auto_falls_back_when_the_package_is_missing(monkeypatch):
    monkeypatch.setitem(sys.modules, "sqlite_vec", None)
    connection = _RecordingConnection()
    try:
        result = prepare_native(connection, policy="auto")
        assert result["backend"] == BACKEND_PYTHON and result["status"] == "unavailable"
        assert result["reason"].startswith("import-"), result
        assert connection.toggles == [], "包都拉不进来时不该去开扩展加载"
    finally:
        connection.close()


def test_a_failing_load_returns_python_and_restores_the_extension_ban(monkeypatch):
    def boom(connection):
        raise sqlite3.OperationalError("wrong ABI")

    _fake_package(monkeypatch, boom)
    connection = _RecordingConnection()
    try:
        result = prepare_native(connection, policy="auto")
        assert result["backend"] == BACKEND_PYTHON and result["status"] == "unavailable"
        assert result["reason"].startswith("load-"), result
        assert connection.toggles == [True, False], "加载失败后必须恢复禁止任意扩展加载"
    finally:
        connection.close()


def test_a_connection_that_already_registers_the_function_is_not_reloaded(monkeypatch):
    calls: list[str] = []
    _fake_package(monkeypatch, lambda connection: calls.append("load"))
    connection = _RegisteredConnection()
    result = prepare_native(connection, policy="auto")
    assert result["status"] == "ready" and result["backend"] == BACKEND_NATIVE
    assert result["version"] == "v0.0.0-test"
    assert calls == [], "已注册过的连接不该重复 load"


def test_a_connection_without_extension_loading_returns_python(monkeypatch):
    _fake_package(monkeypatch, lambda connection: None)
    connection = _NoExtensionConnection()
    result = prepare_native(connection, policy="auto")
    assert result["backend"] == BACKEND_PYTHON and result["status"] == "unavailable"
    assert result["reason"] == "extension-loading-disabled"
    connection.real.close()


def test_an_unknown_policy_is_refused():
    connection = sqlite3.connect(":memory:")
    try:
        with pytest.raises(ValueError):
            prepare_native(connection, policy="sqlite-vec")
    finally:
        connection.close()


def test_native_status_reports_without_a_connection(monkeypatch):
    monkeypatch.delenv("STORYIDE_RAG_BACKEND", raising=False)
    status = story_rag_native.native_status()
    assert status["status"] in {"ready", "unavailable"}
    assert isinstance(status["extension_loading"], bool) and status["sqlite"]
    monkeypatch.setenv("STORYIDE_RAG_BACKEND", "python")
    assert story_rag_native.native_status()["reason"] == "policy-python"


def test_the_native_requirement_switch_turns_a_skip_into_a_failure():
    with pytest.raises(pytest.fail.Exception):
        _native_gate(available=False, required=True)
    with pytest.raises(pytest.skip.Exception):
        _native_gate(available=False, required=False)
    _native_gate(available=True, required=True)


def test_a_zero_or_truncated_blob_is_refused_before_any_native_call():
    from backend.story_rag_index_repository import _validated_blob

    with pytest.raises(ValueError):
        _validated_blob(struct.pack("<4f", 0.0, 0.0, 0.0, 0.0), 4)
    with pytest.raises(ValueError):
        _validated_blob(b"\x00\x00\x00", 4)


def test_real_native_distance_matches_the_python_cosine_contract():
    _native_gate()
    connection = sqlite3.connect(":memory:")
    try:
        result = prepare_native(connection, policy="auto")
        assert result["backend"] == BACKEND_NATIVE and result["status"] == "ready", result
        version = connection.execute("SELECT vec_version()").fetchone()[0]
        assert version == "v" + story_rag_native.PINNED_VERSION, version

        query = (0.25, -0.5, 0.75, 1.0)
        candidate = (0.75, 0.5, -0.25, 0.5)
        distance = connection.execute(
            "SELECT vec_distance_cosine(?, ?)",
            (struct.pack("<4f", *query), struct.pack("<4f", *candidate)),
        ).fetchone()[0]
        assert distance == pytest.approx(1.0 - _cosine(query, candidate), abs=1e-5)
    finally:
        connection.close()


def test_real_native_never_scores_a_zero_vector_as_finite():
    _native_gate()
    connection = sqlite3.connect(":memory:")
    try:
        prepare_native(connection, policy="auto")
        zero = struct.pack("<4f", 0.0, 0.0, 0.0, 0.0)
        one = struct.pack("<4f", 1.0, 0.0, 0.0, 0.0)
        score = connection.execute("SELECT vec_distance_cosine(?, ?)", (zero, one)).fetchone()[0]
        assert score is None or not math.isfinite(score), f"零向量不许得到有限分数：{score!r}"
    finally:
        connection.close()
