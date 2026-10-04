"""蓝图采用：只改规划、CAS 只允许一次、失败全回滚、恢复新增版本（B04）。"""

from __future__ import annotations

import pytest

from backend import story_blueprint_repository as repo
from backend.story_blueprint_service import BlueprintConflict
from backend.story_state import StoryStateStore


class Env:
    def __init__(self, tmp_path, project_id: str = "alpha") -> None:
        self.vault = tmp_path
        self.store = StoryStateStore(tmp_path, project_id=project_id)
        (tmp_path / "章节").mkdir(exist_ok=True)
        self.chapter_path = tmp_path / "章节" / "1.md"
        self.chapter_path.write_text("章节正文原样。\n", encoding="utf-8")
        self.chapter = self.store.create_chapter(note_path="章节/1.md", title="第一章")
        self.chapter_id = self.chapter["id"]
        self.blueprints = self.store.blueprint_service()
        self.scope_key = f"chapter:{self.chapter_id}"

    def current(self) -> dict:
        return self.blueprints.current(self.scope_key)

    def book_current(self) -> dict:
        return self.blueprints.current("book")

    def save_chapter_draft(self, content: dict, operation_id: str = "op_save_1") -> dict:
        current = self.current()
        return self.blueprints.save_draft(
            scope_key=self.scope_key,
            content=content,
            base_content_hash=current["content_hash"],
            base_adopted_revision_id=current["adopted_revision_id"],
            base_book_revision_id=None,
            operation_id=operation_id,
        )

    def save_book_draft(self, content: dict, operation_id: str = "op_book_save_1") -> dict:
        current = self.book_current()
        return self.blueprints.save_draft(
            scope_key="book",
            content=content,
            base_content_hash=current["content_hash"],
            base_adopted_revision_id=current["adopted_revision_id"],
            base_book_revision_id=None,
            operation_id=operation_id,
        )

    def adopt_args(self, draft_id: str, operation_id: str = "op_adopt_1", **overrides) -> dict:
        current = self.current()
        draft = self.blueprints.draft(draft_id)
        args = {
            "draft_id": draft_id,
            "expected_draft_revision": draft["revision"],
            "expected_current_hash": current["content_hash"],
            "expected_adopted_revision_id": current["adopted_revision_id"],
            "operation_id": operation_id,
        }
        args.update(overrides)
        return args


CHAPTER_CONTENT = {
    "kind": "chapter",
    "title": "第一章",
    "purpose": "让主角第一次看见灯塔",
    "goals": [{"id": "goal-1", "text": "灯塔必须出现"}],
    "direction": "由远及近",
    "outline": [{"id": "beat-1", "text": "雾里先听见钟声"}],
    "conflict_and_emotion": "期待与不安",
    "author_notes": "保持短句",
    "references": [{"kind": "entity", "id": "ent_1"}],
    "thread_plans": [],
}


def test_adoption_is_metadata_only(tmp_path):
    env = Env(tmp_path)
    saved = env.save_chapter_draft(dict(CHAPTER_CONTENT))
    draft = env.blueprints.draft(saved["draft_id"])
    before_body = env.chapter_path.read_bytes()
    before_chapter = env.store.get_chapter(env.chapter_id)
    args = env.adopt_args(saved["draft_id"])

    receipt = env.blueprints.adopt(**args)

    after = env.store.get_chapter(env.chapter_id)
    assert after["contract"]["goals"] == CHAPTER_CONTENT["goals"]
    assert after["contract"]["blueprint"]["direction"] == "由远及近"
    assert after["contract"]["blueprint"]["outline"] == CHAPTER_CONTENT["outline"]
    assert after["contract"]["blueprint"]["adopted_revision_id"] == receipt["revision_id"]
    assert after["current_revision_id"] == before_chapter["current_revision_id"]
    assert after["status"] == before_chapter["status"]
    assert after["note_path"] == before_chapter["note_path"]
    assert after["content_hash"] == before_chapter["content_hash"]
    assert env.chapter_path.read_bytes() == before_body

    current = env.current()
    assert current["alignment"] == "adopted"
    assert current["adopted_revision_id"] == receipt["revision_id"]
    assert current["content_hash"] == draft["content_hash"]

    # 同一操作号 + 同一输入 ⇒ 原回执，不产生第二个采用版本。
    assert env.blueprints.adopt(**args) == receipt
    assert len(env.blueprints.history(env.scope_key, limit=10)["items"]) == 1
    assert env.blueprints.draft(saved["draft_id"])["status"] == "adopted"


def test_save_draft_alone_never_changes_the_current_blueprint(tmp_path):
    env = Env(tmp_path)
    before = env.current()

    env.save_chapter_draft(dict(CHAPTER_CONTENT))

    after = env.current()
    assert after["content_hash"] == before["content_hash"]
    assert after["adopted_revision_id"] is None
    assert env.store.get_chapter(env.chapter_id)["contract"].get("goals") is None
    assert env.blueprints.history(env.scope_key, limit=10)["items"] == []


def test_only_one_adoption_can_be_based_on_a_given_current_state(tmp_path):
    env = Env(tmp_path)
    first = env.save_chapter_draft(dict(CHAPTER_CONTENT))
    second = env.save_chapter_draft(
        {**CHAPTER_CONTENT, "goals": [{"id": "goal-2", "text": "另一个目标"}]},
        operation_id="op_save_2",
    )
    args = env.adopt_args(first["draft_id"])

    first_receipt = env.blueprints.adopt(**args)

    # 第二份草稿带着**过期**的当前指纹：必须 409，而不是覆盖刚采用的版本。
    with pytest.raises(BlueprintConflict) as conflict:
        env.blueprints.adopt(
            draft_id=second["draft_id"],
            expected_draft_revision=1,
            expected_current_hash=args["expected_current_hash"],
            expected_adopted_revision_id=None,
            operation_id="op_adopt_2",
        )
    assert conflict.value.code == "blueprint_stale"
    assert env.current()["adopted_revision_id"] == first_receipt["revision_id"]
    assert env.blueprints.draft(second["draft_id"])["status"] == "editing"


def test_adoption_rolls_back_everything_when_a_later_step_fails(tmp_path, monkeypatch):
    env = Env(tmp_path)
    saved = env.save_chapter_draft(dict(CHAPTER_CONTENT))
    before_chapter = env.store.get_chapter(env.chapter_id)
    before_body = env.chapter_path.read_bytes()
    args = env.adopt_args(saved["draft_id"])

    def boom(*_args, **_kwargs):
        raise RuntimeError("receipt write failed")

    # 采用事务的最后一步失败：指针、版本、章节 contract、草稿状态都必须回到原样。
    monkeypatch.setattr(repo, "insert_operation", boom)

    with pytest.raises(RuntimeError):
        env.blueprints.adopt(**args)

    after = env.store.get_chapter(env.chapter_id)
    assert after["contract"] == before_chapter["contract"]
    assert after["updated_at"] == before_chapter["updated_at"]
    assert env.chapter_path.read_bytes() == before_body
    assert repo.get_head(env.store, env.scope_key) is None
    assert repo.list_revisions(env.store, env.scope_key, limit=10) == []
    assert env.blueprints.draft(saved["draft_id"])["status"] == "editing"


def test_book_adoption_creates_no_chapter_and_touches_no_chapter_target(tmp_path):
    env = Env(tmp_path)
    before_chapter = env.store.get_chapter(env.chapter_id)
    saved = env.save_book_draft({
        "kind": "book",
        "premise": "一座会移动的灯塔",
        "themes": "记忆与承诺",
        "references": [{"kind": "entity", "id": "ent_1"}],
    })
    current = env.book_current()

    receipt = env.blueprints.adopt(
        draft_id=saved["draft_id"],
        expected_draft_revision=1,
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=None,
        operation_id="op_book_adopt_1",
    )

    after_book = env.book_current()
    assert after_book["alignment"] == "adopted"
    assert after_book["content"]["premise"] == "一座会移动的灯塔"
    assert after_book["adopted_revision_id"] == receipt["revision_id"]

    after_chapter = env.store.get_chapter(env.chapter_id)
    assert after_chapter["contract"] == before_chapter["contract"]
    assert after_chapter["title"] == before_chapter["title"]
    assert after_chapter["current_revision_id"] == before_chapter["current_revision_id"]
    assert len(env.store.chapter_sequence()) == 1
    # 全书版本成为章动作的全书依赖。
    assert env.current()["target_ref"]["book_revision_id"] == receipt["revision_id"]
    assert env.current()["target_ref"]["book_hash"] == receipt["content_hash"]


def test_restore_adds_a_new_adopted_revision_without_rewriting_history(tmp_path):
    env = Env(tmp_path)
    first = env.save_chapter_draft(dict(CHAPTER_CONTENT))
    first_args = env.adopt_args(first["draft_id"], operation_id="op_adopt_1")
    first_receipt = env.blueprints.adopt(**first_args)

    second = env.save_chapter_draft(
        {**CHAPTER_CONTENT, "goals": [{"id": "goal-2", "text": "第二个目标"}]},
        operation_id="op_save_2",
    )
    second_receipt = env.blueprints.adopt(**env.adopt_args(second["draft_id"], operation_id="op_adopt_2"))
    assert second_receipt["revision_id"] != first_receipt["revision_id"]

    current = env.current()
    restored = env.blueprints.restore(
        revision_id=first_receipt["revision_id"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_restore_1",
    )

    assert restored["revision_id"] not in (first_receipt["revision_id"], second_receipt["revision_id"])
    assert env.current()["content_hash"] == first_receipt["content_hash"]
    assert env.store.get_chapter(env.chapter_id)["contract"]["goals"] == CHAPTER_CONTENT["goals"]

    history = env.blueprints.history(env.scope_key, limit=10)
    assert [item["id"] for item in history["items"]][0] == restored["revision_id"]
    assert len(history["items"]) == 3
    # 历史行本身没有被改写。
    older = env.blueprints.revision(first_receipt["revision_id"])
    assert older["content"]["goals"] == CHAPTER_CONTENT["goals"]
    assert older["source"]["kind"] == "draft_adoption"


def test_adoption_preserves_unrelated_contract_keys_and_allows_no_goals(tmp_path):
    """旧 contract 的其他键必须保留；作者也可以完全不填目标就采用。"""

    env = Env(tmp_path)
    env.store.update_chapter(
        env.chapter_id,
        contract={"custom_note": "别处写的备注", "goals": [], "blueprint": {"legacy_field": "旧键"}},
    )
    # 无目标、无走向的最小手稿：采用本身不受限。
    saved = env.save_chapter_draft({"kind": "chapter", "title": "第一章", "goals": []})

    env.blueprints.adopt(**env.adopt_args(saved["draft_id"]))

    after = env.store.get_chapter(env.chapter_id)
    contract = after["contract"]
    assert contract["custom_note"] == "别处写的备注"
    assert contract["blueprint"]["legacy_field"] == "旧键"
    assert contract["goals"] == []
    assert contract["blueprint"]["adopted_revision_id"]
    assert after["current_revision_id"] == env.chapter["current_revision_id"]


def test_reject_keeps_the_current_and_the_chapter_untouched(tmp_path):
    env = Env(tmp_path)
    before = env.current()
    saved = env.save_chapter_draft(dict(CHAPTER_CONTENT))
    repo.update_draft(env.store, saved["draft_id"], expected_revision=1, status="proposed")

    receipt = env.blueprints.reject(
        draft_id=saved["draft_id"], expected_draft_revision=2, operation_id="op_reject_1"
    )

    assert receipt["status"] == "rejected"
    assert env.blueprints.draft(saved["draft_id"])["status"] == "rejected"
    assert env.current() == before
    assert env.blueprints.history(env.scope_key, limit=10)["items"] == []
    assert env.store.get_chapter(env.chapter_id)["contract"].get("goals") is None


def test_a_staged_proposal_is_never_adopted_by_itself_and_the_manual_copy_is_what_gets_adopted(tmp_path):
    """整条链：AI 只暂存 → 作者复制成手工副本 → 采用手工副本；正文自始至终不动。

    浏览器那一格（B14 场景 1 的后半段）在本环境跑不了，所以这条把同一套语义钉在服务面：
    提案本身永远不会自己变成采用版本，采用只发生在作者明确点的那一份上。
    """

    env = Env(tmp_path)
    current = env.current()
    staged = env.blueprints.stage_proposal(
        target_snapshot={
            "scope_key": env.scope_key,
            "current_content_hash": current["content_hash"],
            "adopted_revision_id": current["adopted_revision_id"],
            "book_revision_id": current["target_ref"]["book_revision_id"],
        },
        content={
            "kind": "chapter",
            "title": "第一章",
            "purpose": "AI 提案里的意图",
            "goals": [{"id": "goal-ai", "text": "AI 提的目标"}],
        },
        source={"kind": "agent_tool_call", "id": "call_1", "hash": "h_1"},
        operation_id="op_stage_1",
    )
    proposal_id = staged["proposal"]["id"]

    # 暂存不改规划：current 仍是空态，正文也没动。
    assert env.current()["adopted_revision_id"] is None
    assert env.current()["content"]["purpose"] == ""
    original_body = env.chapter_path.read_text(encoding="utf-8")

    # 作者「复制到工作副本」= 另存一份手工草稿，提案原样留在待审状态。
    copy = env.save_chapter_draft(
        {**CHAPTER_CONTENT, "purpose": "作者改过的意图"},
        operation_id="op_copy_1",
    )
    assert copy["draft_id"] != proposal_id
    assert env.blueprints.draft(proposal_id)["status"] == "proposed"

    env.blueprints.adopt(**env.adopt_args(copy["draft_id"], operation_id="op_adopt_copy_1"))

    assert env.current()["content"]["purpose"] == "作者改过的意图"
    assert env.current()["content"]["goals"] == CHAPTER_CONTENT["goals"]
    # 采用只改规划：正文一个字节没动，提案也还在那里。
    assert env.chapter_path.read_text(encoding="utf-8") == original_body
    assert env.blueprints.draft(proposal_id)["status"] == "proposed"
