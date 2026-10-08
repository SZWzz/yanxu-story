"""基础安装与可选 native extra 的安装面（SV08）。

这一份量的是"装法"而不是检索质量：

* 基础安装（不装 extra）必须能打开、建索引、用 Python 回退查询，也能备份/恢复；
* native 是**可选** extra，钉在已验证的 `0.1.9`，不进入基础依赖；
* native 安装 gate 用 `STORYIDE_REQUIRE_NATIVE=1`：缺 extra 时那些真 native 用例必须**变失败**，
  而不是 skip 后绿灯——"跳过的门等于没有门"。

平台矩阵（Linux x86_64 / Windows x86_64 / macOS ARM64 为首批实跑目标）依赖 CI 与真实机器；
本机只登记真实结论，缺失平台在 DEV 里记名，不靠 mock 标签证明加载。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from child_process import run_python_child

REPO = Path(__file__).resolve().parents[1]
NATIVE_TESTS = "tests/test_story_rag_native.py"


def _have_native() -> bool:
    try:
        import sqlite_vec  # noqa: F401
        return True
    except ImportError:
        return False


def test_the_native_extra_is_pinned_and_never_a_base_dependency():
    text = (REPO / "pyproject.toml").read_text(encoding="utf-8")
    base, _, optional = text.partition("[project.optional-dependencies]")
    assert "sqlite-vec" not in base, "native 不许进基础依赖"
    assert "retrieval-native" in optional
    assert "sqlite-vec==0.1.9" in optional, "native 版本必须钉死"


def test_the_base_install_retrieves_without_the_extra(tmp_path):
    """基础安装：建索引 + 查询回退 + 备份都用得上，不需要扩展。"""

    from backend.story_rag import _dense_search
    from backend.story_backup import create_story_backup
    from backend.story_rag_native import native_status
    from backend.story_state import StoryStateStore

    notes = tmp_path / "notes"
    notes.mkdir()
    (notes / "a.md").write_text("灯塔规则：潮汐改变时，灯火必须熄灭。", encoding="utf-8")
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")

    dense, trace, index = _dense_search(notes, store, "灯塔规则", limit=5)
    assert index["phase"] == "ready" and index["chunk_count"] == 1
    assert [item["path"] for item in dense] == ["a.md"]
    assert trace["status"] == "succeeded"

    if not _have_native():
        assert trace["backend"] == "python", trace
        assert trace["backend_reason"], "回退必须带可见原因"
        assert native_status()["status"] == "unavailable"

    with sqlite3.connect(store.knowledge_db_path) as connection:
        for table in ("story_rag_index_heads", "story_rag_index_vectors"):
            assert connection.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0] > 0
    artifact = create_story_backup(store, tmp_path, tmp_path / "base-install.zip")
    assert artifact.is_file() and artifact.stat().st_size > 0


def test_the_native_gate_treats_a_skip_as_a_failure():
    """缺 extra 时严格门必须非 0；宽松门显式 skip 且不算验收通过。"""

    strict = run_python_child(
        ["-m", "pytest", "-q", NATIVE_TESTS, "-k", "real_native", "-p", "no:cacheprovider"],
        extra_env={"STORYIDE_REQUIRE_NATIVE": "1"},
    )
    lenient = run_python_child(
        ["-m", "pytest", "-q", NATIVE_TESTS, "-k", "real_native", "-p", "no:cacheprovider"],
    )
    if _have_native():
        assert strict.returncode == 0, strict.stdout + strict.stderr
        assert lenient.returncode == 0, lenient.stdout + lenient.stderr
        return
    assert strict.returncode != 0, "缺 extra 时 native gate 不许绿：\n" + (strict.stdout or "")
    assert "required" in ((strict.stdout or "") + (strict.stderr or ""))
    assert lenient.returncode == 0, lenient.stdout + lenient.stderr
    assert "skipped" in (lenient.stdout or ""), lenient.stdout


def test_extension_loading_is_a_declared_platform_fact():
    """平台是否允许加载扩展必须是可核对的结论，不是靠 mock 标签。"""

    from backend.story_rag_native import native_status

    status = native_status()
    assert set(status) >= {"status", "reason", "version", "extension_loading", "sqlite"}
    assert isinstance(status["extension_loading"], bool)
    if not status["extension_loading"]:
        assert status["status"] == "unavailable" and status["reason"] == "extension-loading-disabled"
    assert status["sqlite"]
