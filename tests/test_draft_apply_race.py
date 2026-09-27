"""K07 片 4 续格：`apply_draft` 的读-改-写竞态（DEV-20260926-023 定位、当时未修未证）。

形状：`backend/story_narrative.py#NarrativeStore.apply_draft` 先用 `get_candidate` 预检
"这条候选还挂着 staged"，随后三条 `UPDATE draft_candidates` **都不带 `status='staged'` 条件、
也不看影响行数**。并发的输家因此可以把赢家刚写的 `applied` 改回 `stale` ——
行里还留着赢家的 `applied_revision_id`，一处自相矛盾的终态。

窗口照 `tests/test_story_knowledge_cas.py` 的既有口径来：patch 预检那一读演出"我读到的是旧快照"，
不靠线程碰运气。落笔前先看这条判据在撤守卫时会不会红（反向抽查在本条记录里）。
"""

from __future__ import annotations

import pytest

from backend.story_documents import ChapterDocumentAdapter
from backend.story_narrative import NarrativeError, NarrativeStore
from backend.story_state import StoryStateError, StoryStateStore


def _staged_candidate(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    adapter = ChapterDocumentAdapter(tmp_path, store)
    chapter = adapter.create(note_path="第一章.md", title="第一章", content="雾从河面升起。", status="drafting")
    narrative = NarrativeStore(store)
    cards = narrative.create_card_set(chapter_id=chapter["id"], count=3, seed=17)
    run = narrative.create_run(
        chapter_id=chapter["id"],
        kind="draft",
        card_set_id=cards["card_set"]["id"],
        selected_card_id=cards["card_set"]["selected_card_id"],
        author_instruction="保持克制的第三人称。",
    )
    candidate = narrative.stage_draft_candidate(
        run["id"], title="第一章·候选", content="雾散开，灯塔露出黑色的轮廓。", risks=[]
    )
    return store, adapter, chapter, narrative, candidate


class _LosingAdapter:
    """模拟"我写的时候章已经被别人推进过"：抛的正是产品会抛的那句 revision conflict。"""

    def update(self, chapter_id, **changes):
        raise StoryStateError("revision conflict: expected before-the-winner, current after-the-winner")


def test_a_losing_apply_cannot_turn_an_applied_draft_back_to_stale(tmp_path, monkeypatch):
    store, adapter, _chapter, narrative, candidate = _staged_candidate(tmp_path)

    winner = narrative.apply_draft(candidate["id"], adapter=adapter, author="author")
    assert winner["draft"]["status"] == "applied"
    applied_revision = winner["draft"]["applied_revision_id"]

    # 输家手上是赢家提交**之前**读到的那一份 staged 快照（预检那一读被演成旧值）
    staged_snapshot = dict(candidate)
    real_get = NarrativeStore.get_candidate
    calls = {"n": 0}

    def patched(self, candidate_id):
        calls["n"] += 1
        if calls["n"] == 1:
            return dict(staged_snapshot)
        return real_get(self, candidate_id)

    monkeypatch.setattr(NarrativeStore, "get_candidate", patched)
    # 输家听到的那句从"stale"变成了"already resolved"：它那次写根本没落进表（守卫改了 0 行），
    # 报"你已经定过了"比报"这篇过期了"更贴事实 —— 判据的重点在下面两行状态断言，不在这句文案。
    with pytest.raises(NarrativeError, match="already resolved"):
        narrative.apply_draft(candidate["id"], adapter=_LosingAdapter(), author="author")
    assert calls["n"] >= 1, "预检那一读没被演出来，这条判据在空转"

    after = real_get(narrative, candidate["id"])
    assert after["status"] == "applied", (
        f"输家把赢家已 applied 的候选改回了 {after['status']}：终态不许被回写"
    )
    assert after["applied_revision_id"] == applied_revision, after


def test_a_losing_apply_cannot_stale_an_applied_draft_via_the_chapter_check(tmp_path, monkeypatch):
    """另一条支路同理：章已经被赢家推进，输家在"章版本对不上"那一支也不许回写终态。"""

    store, adapter, _chapter, narrative, candidate = _staged_candidate(tmp_path)
    winner = narrative.apply_draft(candidate["id"], adapter=adapter, author="author")

    staged_snapshot = dict(candidate)
    real_get = NarrativeStore.get_candidate
    calls = {"n": 0}

    def patched(self, candidate_id):
        calls["n"] += 1
        return dict(staged_snapshot) if calls["n"] == 1 else real_get(self, candidate_id)

    monkeypatch.setattr(NarrativeStore, "get_candidate", patched)
    with pytest.raises(NarrativeError, match="already resolved"):
        narrative.apply_draft(candidate["id"], adapter=adapter, author="author")
    assert calls["n"] >= 1, "预检那一读没被演出来，这条判据在空转"

    after = real_get(narrative, candidate["id"])
    assert after["status"] == "applied", f"已交付的候选被输家改成 {after['status']}：终态不许被回写"
    assert after["applied_revision_id"] == winner["draft"]["applied_revision_id"], after
