"""K06 §6 的退出第一句：Agent 生成入口端到的输入，要和 manifest 说的是同一份，
而且**不许用作者的钥匙去开 POV 的门**。

现役形状（本轮实测，见 docs/DEVELOPMENT.md 的 DEV-20260926-013）：
`backend/agent_tools.py#_get_current_context` 里 `scope="author"` 是写死的，
选段又是在 bundle **之外**拼进 model_input 的 —— 于是
1) 视角受限的材料照样进了生成输入（§5.2 第 3 步"过滤发生在模型接触内容之前"落空），
2) 工具交出去的那串字节并不等于 manifest/指纹所描述的那一串（§5.1 "source manifest 必须描述
   真正发给模型的内容"落空），选段是一条没登记身份的来源。

这里三条判据各自钉其中一格，全部先红再修。
"""

from __future__ import annotations

import asyncio
import json

import pytest

from backend.agent_memory import AgentMemoryStore
from backend.agent_service import AgentService
from backend.agent_runtime.tools import run_gateway_tool
from backend.agent_tools import (
    AgentToolContext,
    PreviewStoryContextArgs,
    _context_bundle,
    _get_current_context,
    _preview_story_context,
    build_story_tool_registry,
)
from backend.story_state import StoryStateStore
from backend.story_state import StoryStateError
from backend.utils import save_note


def _novel(tmp_path, *, pov: bool = True):
    """一间灯塔小屋两个人：一条只有示例人物乙知道的事实，示例人物是本章视角。"""
    store = StoryStateStore(tmp_path, project_id="alpha")
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    chapter = store.create_chapter(
        title="第1章 灯灭之夜",
        note_path="章节/0001.md",
        pov_entity_id=shen if pov else None,
    )
    body = "# 第1章 灯灭之夜\n\n灯塔熄了一刻，甲板上只剩风声。\n"
    save_note(str(tmp_path), "章节/0001.md", body)
    store.update_chapter(
        chapter["id"],
        content_hash="k06-note-hash",
        content_length=len(body),
        author="author",
    )
    secret = store.create_fact(
        subject_entity_id=ahe,
        predicate="hid",
        object_value="示例人物乙把钥匙藏进了灯座的夹层",
        status="active",
    )
    # 只有示例人物乙认知过这条事实：视角人物示例人物既没被标"知道"也没被标"不知道" ⇒ 该材料对本书视角不可用
    store.record_cognition(ahe, record_type="fact", record_id=secret["id"], stance="knows", content="钥匙在灯座夹层")
    return store, shen, ahe, store.get_chapter(chapter["id"]), secret



def _secret_of(store):
    """夹具里那条"视角人物不知道的事实"。"""
    for row in store.list_facts():
        if str(row.get("object_value") or "").startswith("示例人物乙把钥匙"):
            return row
    raise AssertionError("夹具里没有那条秘密事实，判据前提不成立")


def _gateway_model(store, tmp_path, snapshot):
    """走网关出口拿**模型那一份**（判"模型读得到什么"只能这么量，见片 27 的教训）。"""
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot=snapshot,
    )
    payload = asyncio.run(
        run_gateway_tool(
            build_story_tool_registry(),
            context,
            name="get_current_context",
            tool_call_id="call-1",
            args={},
        )
    )
    text = "".join(str(getattr(block, "text", "") or "") for block in payload["content"])
    return text, json.loads(text), payload


def _run(store, tmp_path, snapshot):
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot=snapshot,
    )
    return asyncio.run(_get_current_context(context, object()))


def test_current_context_uses_turn_pins_and_exclusions_without_bypassing_pov(tmp_path):
    store, shen, _ahe, chapter, secret = _novel(tmp_path)
    known = store.create_fact(
        subject_entity_id=shen,
        predicate="keeps",
        object_value="灯塔钥匙在门卫室",
        status="active",
    )
    store.record_cognition(
        shen,
        record_type="fact",
        record_id=known["id"],
        stance="knows",
        content="钥匙在门卫室",
    )

    result = _run(
        store,
        tmp_path,
        {
            "scope": "pov",
            "chapter_id": chapter["id"],
            "query": "灯塔钥匙",
            "source_ids": [f"fact:{known['id']}", f"fact:{secret['id']}"],
            "excluded_source_ids": [f"fact:{known['id']}"],
        },
    )

    assert "灯塔钥匙在门卫室" not in result["model_input"]
    assert "示例人物乙把钥匙藏进了灯座的夹层" not in result["model_input"]
    excluded = next(row for row in result["manifest"] if row["source_id"] == f"fact:{known['id']}")
    hidden = next(row for row in result["manifest"] if row["source_id"] == f"fact:{secret['id']}")
    assert excluded["omitted_reason"] == "作者排除来源"
    assert hidden["selected"] is False


def test_context_tool_arguments_cannot_widen_or_change_turn_viewer(tmp_path):
    store, shen, ahe, chapter, _secret = _novel(tmp_path)
    context = AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=tmp_path,
        context_snapshot={
            "context_version": 2,
            "scope": "pov",
            "knowledge_mode": "character",
            "viewer_entity_id": shen,
            "chapter_id": chapter["id"],
        },
    )

    with pytest.raises(StoryStateError, match="cannot widen"):
        _context_bundle(context, PreviewStoryContextArgs(scope="author"))

    with pytest.raises(StoryStateError, match="cannot change"):
        _context_bundle(context, PreviewStoryContextArgs(viewer_entity_id=ahe))


def test_hidden_source_ids_in_turn_filters_do_not_reach_the_provider_manifest(tmp_path):
    store, _shen, _ahe, chapter, secret = _novel(tmp_path)

    text, _parsed, _payload = _gateway_model(
        store,
        tmp_path,
        {
            "scope": "pov",
            "chapter_id": chapter["id"],
            "query": "钥匙",
            "source_ids": [f"fact:{secret['id']}"],
            "excluded_source_ids": [f"fact:{secret['id']}"],
        },
    )

    assert secret["id"] not in text
    assert "示例人物乙把钥匙藏进了灯座的夹层" not in text


def _rule_rows(payload):
    """看 `manifest` 那一份：`sources` 只有作者要的 8 格，`omitted_code` 不在里面。"""

    return [row for row in payload.get("manifest") or [] if str(row.get("path") or "").endswith(("人物.md", "世界.md"))]


def _rule_visible(payload):
    return [row for row in payload.get("sources") or [] if str(row.get("path") or "").endswith(("人物.md", "世界.md"))]


def test_the_package_does_not_carry_the_author_rule_documents_into_a_pov_run(tmp_path):
    """DEC-005 在打包面的那一格：清单表里 `get_current_context` 那两格一直写着"设定文档的正文"。

    片 29 挡住了 `get_story_rules` / `read_file` / 两个搜索面与 `git_diff`，但打包面从没量过：
    实测（`<WINDOWS_PATH>`）POV 那一趟 `sources` 里躺着两条 `story_document` 行，
    `excerpt` 是整份文档正文（62/77 字），`model_input` 带着那句话，网关之后模型面照样读得到。
    这一格不是"投影没裁"（片 32 已经把投影与指纹合成一份），是**装行那一层根本没把它们标成被挡**。
    `#backend/context_prep.py` 里那句"发现取全，判定只在本模块做一处"就是这一格的退出条件。
    """
    store, _shen, _ahe, chapter, _secret = _novel(tmp_path)
    _write_project_free_text(tmp_path)
    snapshot = {"chapter_id": chapter["id"], "query": "灯座"}

    author = _run(store, tmp_path, {"scope": "author", **snapshot})
    assert RULE_TEXT in author["model_input"] and REVEAL_MARK in author["model_input"], (
        "夹具前提：作者档的包里本来就该带着那份规则原文（裁的是模型面，不是把作者的上下文 viewer 掏空）"
    )
    assert len(_rule_rows(author)) == 2, _rule_rows(author)

    pov = _run(store, tmp_path, {"scope": "pov", **snapshot})
    assert RULE_TEXT not in pov["model_input"] and REVEAL_MARK not in pov["model_input"], (
        "POV 那一趟还整份带着作者的规则原文"
    )
    rows = _rule_rows(pov)
    assert len(rows) == 2, f"包里连规则文档那一行都不剩了 ⇒ 裁成了「没有这份材料」，那是另一种谎：{rows}"
    assert all(row.get("selected") is False for row in rows), rows
    assert all(not str(row.get("excerpt") or "") for row in _rule_visible(pov)), _rule_visible(pov)
    assert all(not str(row.get("excerpt") or "") for row in rows), (
        f"被挡的那几行还带着正文：{[r.get('excerpt') for r in rows][:2]}"
    )
    assert all(str(row.get("omitted_code") or "") == "scope" for row in rows), (
        f"没打范围标记（网关那道不点名规则与投影指纹认的就是这个码）：{[r.get('omitted_code') for r in rows]}"
    )
    kinds = [str(gap["kind"]) for gap in pov["coverage_gaps"]]
    assert "scope_project_free_text" in kinds, (
        f"裁了却不单独报这一族缺口（与缺标注/记忆自由文本分开计）：{kinds}"
    )

    # 模型面：正文与身份都不许出现（DEC-003①/③），作者面照旧点名
    text, model, _payload = _gateway_model(
        store, tmp_path, {"scope": "pov", **snapshot}
    )
    assert RULE_TEXT not in text and REVEAL_MARK not in text
    assert not any("path" in row and str(row["path"]).endswith("世界.md") for row in model["sources"]), model["sources"]
    assert REVEAL_MARK in _gateway_model(store, tmp_path, {"scope": "author", **snapshot})[0]


def test_the_package_does_not_carry_a_project_skill_as_an_ordinary_note_row(tmp_path):
    """技能族的**第八处入口**（片 19/28/29 之后新量出来的）：技能以 `note` 那一类行进包。

    实测（`<WINDOWS_PATH>`）：`note:skills/dengweng/SKILL.md` 在 POV 那一趟带着
    119 字正文进 `model_input`。它不是 `story_document`，也不在 RAG 语料里（片 28 已挡），
    所以技能族此前那七处入口一处都挡不到它 —— 读码也看不出来（`context_prep` 里连 "skill" 都没有）。
    """
    store, _shen, _ahe, chapter, _secret = _novel(tmp_path)
    _write_project_free_text(tmp_path)
    snapshot = {"chapter_id": chapter["id"], "query": "擦 灯座"}

    author = _run(store, tmp_path, {"scope": "author", **snapshot})
    assert SKILL_MARK in author["model_input"], "夹具前提：作者档读得到那行技能的正文"
    skill_rows = [row for row in author["sources"] if str(row.get("path") or "").startswith("skills/")]
    assert skill_rows, "夹具没造出「技能被当成普通笔记发现」这一格，判据前提不成立"

    pov = _run(store, tmp_path, {"scope": "pov", **snapshot})
    assert SKILL_MARK not in pov["model_input"], "POV 那一趟还带着项目自带技能的指令正文"
    hidden = [row for row in pov["manifest"] if str(row.get("path") or "").startswith("skills/")]
    assert all(not str(row.get("excerpt") or "") for row in hidden), hidden
    assert "scope_project_free_text" in [str(gap["kind"]) for gap in pov["coverage_gaps"]]


def test_the_context_preview_does_not_carry_the_author_rule_documents(tmp_path):
    """预览面同一个 owner：`preview_story_context` 的 `model_input` 也带着那份原文。

    实测同一份量具（`probe_pack_rules.py`）里 `[preview_story_context/pov]` 那行：`sources` 那一格
    是空的（预览回包的形状不同），但 `model_input含RULE=True` ⇒ 只看 `sources` 会量漏。
    """
    store, _shen, _ahe, chapter, _secret = _novel(tmp_path)
    _write_project_free_text(tmp_path)
    args = {"chapter_id": chapter["id"], "query": "灯座"}

    def preview(scope):
        context = AgentToolContext(
            project_id="alpha",
            session_id="session-1",
            turn_id="turn-1",
            run_id="run-1",
            attempt_id="attempt-1",
            store=store,
            notes_root=tmp_path,
            context_snapshot={"scope": scope, "chapter_id": chapter["id"]},
        )
        return asyncio.run(_preview_story_context(context, PreviewStoryContextArgs(scope=scope, **args)))

    assert RULE_TEXT in preview("author")["model_input"], "夹具前提：作者档的预览里本来就有那份原文"
    pov = preview("pov")
    assert RULE_TEXT not in pov["model_input"] and SKILL_MARK not in pov["model_input"], pov["model_input"][:400]


def test_the_projection_fingerprint_only_hashes_what_the_model_will_see(tmp_path):
    """DEC-004（经 `#DEV-20260927-033` 澄清给打包层的那句）：指纹只对**可见投影**算。

    实测（`<WINDOWS_PATH>`）今天两头都偏：只改"视角读不到的那条事实"的正文，
    `model_input` 一字不变（网关没把被挡材料送出去，这一半是对的），
    可 `fingerprint` 跟着变了 —— 因为打包层把**整份原始 manifest**（含被挡行的 `content_fingerprint`
    ＝被挡正文自己的 sha256）喂进了哈希。那就是"藏起来的东西通过哈希仍然说话"。

    两头都要钉，缺任一头都能蒙过去：
    - 只改被挡正文 ⇒ 指纹**不许变**；
    - 只改可见正文 ⇒ 指纹**必须变**（否则它就是假稳定，K05/K07 的修订失效会读不到东西）。
    """
    store, _shen, _ahe, chapter, secret = _novel(tmp_path)
    snapshot = {"scope": "pov", "chapter_id": chapter["id"], "query": "钥匙"}

    first = _run(store, tmp_path, snapshot)

    store.update_fact(
        secret["id"], expected_revision_id=secret["revision_id"],
        object_value="示例人物乙把钥匙藏进了灯座的夹层（作者改过一次）",
    )
    after_hidden = _run(store, tmp_path, snapshot)
    assert after_hidden["model_input"] == first["model_input"], (
        "只改被挡正文却连模型输入都动了：那是另一条更重的漏，先回来改这条判据的口径"
    )
    assert after_hidden["fingerprint"] == first["fingerprint"], (
        "视角读不到的材料改了正文，模型侧指纹跟着变 ⇒ 指纹的哈希输入里还有被挡正文的哈希"
    )

    note = tmp_path / "章节" / "0001.md"
    note.write_text(
        note.read_text(encoding="utf-8") + "\n这一页作者又补了一句看得见的话。\n",
        encoding="utf-8",
    )
    after_visible = _run(store, tmp_path, snapshot)
    assert after_visible["fingerprint"] != after_hidden["fingerprint"], (
        "改可见正文指纹不变 ⇒ 这是假稳定，K05 的修订失效判据就再也读不到东西"
    )


def test_hidden_author_filter_ids_do_not_change_the_model_facing_fingerprint(tmp_path):
    store, _shen, _ahe, chapter, secret = _novel(tmp_path)
    base = {"scope": "pov", "chapter_id": chapter["id"], "query": "钥匙"}

    without_request = _run(store, tmp_path, base)
    with_hidden_request = _run(
        store,
        tmp_path,
        {
            **base,
            "source_ids": [f"fact:{secret['id']}"],
            "excluded_source_ids": [f"fact:{secret['id']}"],
        },
    )

    assert with_hidden_request["model_input"] == without_request["model_input"]
    assert with_hidden_request["fingerprint"] == without_request["fingerprint"]
    from backend.scope_projection import visible_projection

    assert visible_projection(with_hidden_request["manifest"]) == visible_projection(without_request["manifest"])


def test_blueprint_context_pins_resolve_current_alignment_and_change_fingerprint(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    chapter = store.create_chapter(
        title="第一章 灯塔",
        note_path="章节/第一章.md",
        contract={"goals": [{"id": "g1", "text": "找出熄灯原因"}]},
    )
    snapshot = {
        "scope": "author",
        "chapter_id": chapter["id"],
        "source_ids": ["blueprint:book", f"blueprint:chapter:{chapter['id']}"],
    }

    first = _run(store, tmp_path, snapshot)
    book = next(row for row in first["manifest"] if row["source_id"] == "blueprint:book")
    chapter_blueprint = next(
        row for row in first["manifest"]
        if row["source_id"] == f"blueprint:chapter:{chapter['id']}"
    )

    assert book["selected"] is False
    assert book["omitted_reason"] == "固定来源不存在或不属于本项目"
    assert chapter_blueprint["selected"] is True
    assert chapter_blueprint["status"] == "legacy"
    assert "找出熄灯原因" in first["model_input"]

    store.update_chapter(
        chapter["id"],
        contract={"goals": [{"id": "g1", "text": "找到熄灭灯塔的人"}]},
    )
    second = _run(store, tmp_path, snapshot)

    assert second["fingerprint"] != first["fingerprint"]
    assert "找到熄灭灯塔的人" in second["model_input"]


def test_document_context_pins_resolve_the_current_project_document_by_stable_id(tmp_path):
    from backend.document_service import DocumentService

    store = StoryStateStore(tmp_path, project_id="alpha")
    document_path = tmp_path / "资料" / "潮汐.md"
    document_path.parent.mkdir(parents=True, exist_ok=True)
    document_path.write_text("月相决定潮汐强弱。", encoding="utf-8")
    document = DocumentService(store, tmp_path).register_document("资料/潮汐.md")
    snapshot = {
        "scope": "author",
        "source_ids": [f"document:{document['document_id']}"],
    }

    first = _run(store, tmp_path, snapshot)
    row = next(item for item in first["manifest"] if item["source_id"] == snapshot["source_ids"][0])
    assert row["selected"] is True
    assert row["path"] == "资料/潮汐.md"
    assert "月相决定潮汐强弱" in first["model_input"]

    document_path.write_text("潮汐由两颗卫星共同牵引。", encoding="utf-8")
    second = _run(store, tmp_path, snapshot)
    assert second["fingerprint"] != first["fingerprint"]
    assert "潮汐由两颗卫星共同牵引" in second["model_input"]


def test_book_blueprint_context_uses_adopted_current_and_ignores_pending_drafts(tmp_path):
    store = StoryStateStore(tmp_path, project_id="alpha")
    service = store.blueprint_service()
    current = service.current("book")
    adopted_draft = service.save_draft(
        scope_key="book",
        content={"kind": "book", "premise": "本书采用的主线"},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_book_draft_1",
    )
    service.adopt(
        draft_id=adopted_draft["draft_id"],
        expected_draft_revision=adopted_draft["revision"],
        expected_current_hash=current["content_hash"],
        expected_adopted_revision_id=current["adopted_revision_id"],
        operation_id="op_book_adopt_1",
    )
    current = service.current("book")
    service.save_draft(
        scope_key="book",
        content={"kind": "book", "premise": "待审阅草稿不可进入"},
        base_content_hash=current["content_hash"],
        base_adopted_revision_id=current["adopted_revision_id"],
        base_book_revision_id=None,
        operation_id="op_book_draft_2",
    )

    result = _run(store, tmp_path, {"scope": "author", "source_ids": ["blueprint:book"]})
    row = next(item for item in result["manifest"] if item["source_id"] == "blueprint:book")

    assert row["selected"] is True
    assert row["status"] == "adopted"
    assert row["revision_id"] == current["adopted_revision_id"]
    assert "本书采用的主线" in result["model_input"]
    assert "待审阅草稿不可进入" not in result["model_input"]


def test_scope_projection_drops_author_exclusion_duplicate_for_hidden_source():
    from backend.scope_projection import visible_projection

    source_id = "fact:hidden_fact"
    rows = [
        {
            "source_id": source_id,
            "type": "fact",
            "label": "secret label",
            "content_fingerprint": "secret fingerprint",
            "omitted_code": "scope",
            "omitted_reason": "no cognition recorded for this viewer",
        },
        {
            "source_id": "fact:hidden_fact_2",
            "type": "fact",
            "label": "another secret label",
            "content_fingerprint": "another secret fingerprint",
            "priority": -4,
            "bucket": "constraints",
            "omitted_code": "scope",
            "omitted_reason": "no cognition recorded for this viewer",
        },
        {
            "source_id": source_id,
            "type": "fact",
            "label": "hidden_fact",
            "content_fingerprint": "",
            "omitted_code": "excluded_by_author",
            "omitted_reason": "作者排除来源",
        },
        {
            "source_id": "fact:visible_fact",
            "type": "fact",
            "label": "visible",
            "content_fingerprint": "visible fingerprint",
            "omitted_code": "excluded_by_author",
            "omitted_reason": "作者排除来源",
        },
    ]

    projected = visible_projection(rows)

    assert len(projected) == 2
    assert all(source_id not in json.dumps(row, ensure_ascii=False) for row in projected)
    assert "hidden_fact_2" not in json.dumps(projected, ensure_ascii=False)
    summary = next(row for row in projected if row.get("omitted_code") == "scope")
    assert set(summary) <= {"type", "omitted_code", "omitted_reason", "reason"}
    assert next(row for row in projected if row.get("source_id"))["source_id"] == "fact:visible_fact"

    from backend.agent_tools import withheld_for_model

    model_result, audit = withheld_for_model({"scope": {"filtered": True}, "manifest": rows})
    assert audit is not None
    assert len(model_result["manifest"]) == 2
    assert source_id not in json.dumps(model_result["manifest"], ensure_ascii=False)



def test_the_projection_rule_is_idempotent_so_the_two_consumers_cannot_diverge(tmp_path):
    """网关那道幂等防御校验要成立，前提是投影规则**裁两次等于裁一次**。

    澄清那句：对已打包的投影，重复校验不许再改变参与内容哈希的字段，否则要修的是同一份投影规则，
    不能返回一个与材料不匹配的指纹。所以这条测的不是产品行为，是**规则形状** ——
    打包层（算指纹）与网关（发之前再裁一次）现在是两个消费者，规则写两遍一定会分叉。
    """
    from backend.scope_projection import trim_scope_rows

    rows = [
        {
            "source_id": "note:章节/0002.md", "label": "第2章 血契那一夜", "path": "章节/0002.md",
            "locator": "0-9", "content_fingerprint": "deadbeef",
            "omitted_code": "scope", "omitted_reason": "scope", "selected": False, "included_chars": 0,
        },
        {"source_id": "note:章节/0001.md", "label": "第1章", "selected": True, "included_chars": 12},
    ]

    kept_once, marked = trim_scope_rows(rows)
    kept_twice, marked_again = trim_scope_rows(kept_once)

    assert kept_twice == kept_once, "第二遍还在改字段 ⇒ 打包层的指纹与网关送出的材料会分叉"
    # 第二遍只会重识别那个已去重的类型/理由摘要；作者审计仍保留第一次的逐来源原件。
    scope_summary = next(row for row in kept_once if row.get("omitted_code") == "scope")
    assert marked_again == [scope_summary], marked_again
    assert marked[0]["label"] == "第2章 血契那一夜", "作者侧审计那一份要仍带着身份，否则缺口定位不回来"
    assert set(scope_summary) <= {"type", "omitted_code", "omitted_reason", "reason"}
    assert "label" not in scope_summary and "content_fingerprint" not in scope_summary
    assert kept_once[0]["label"] == "第1章", "可给那一行不许被顺带摘掉身份（模型要认得出它读到了什么）"

def test_the_model_face_is_not_told_how_many_items_were_hidden(tmp_path):
    """DEC-004：`omitted_count` / `candidate_count` 这类**精确隐藏数量**只留作者审计。

    实测（同一把探针）：POV 档的模型面读得到 `budget.omitted_count=3`、`candidate_count=10`，
    作者档是 `0 / 10`。前者等于让模型数出"作者藏了三块"。
    片 31 已经在出口收掉了 `excluded.*` 那族真数，这一条收掉打包层这两个标量。
    模型侧留的是**不随隐藏材料增减变化**的那句"这一趟按视角裁过"，
    以及本来就该给的可见集合数（`selected_count`、`used_chars`）。
    """
    store, shen, _ahe, chapter, _secret = _novel(tmp_path)
    _memories(store, shen, _secret_of(store))
    text, parsed, payload = _gateway_model(store, tmp_path, {"scope": "pov", "chapter_id": chapter["id"], "query": "钥匙"})

    assert "omitted_count" not in text and "candidate_count" not in text, (
        "模型面还在读精确的隐藏条数与候选池大小"
    )
    assert parsed["budget"]["scope_limited"] is True
    assert parsed["budget"]["selected_count"] >= 1, (
        "可见集合的数要留着：没有它模型会把短列表读成「项目里就这些」"
    )
    audit = payload["scope_audit"]
    assert audit["budget_hidden"]["omitted_count"] >= 1, (
        f"摘掉之后作者侧要还能定位缺口：{audit.get('budget_hidden')}"
    )


def test_a_pov_turn_does_not_read_with_author_eyes(tmp_path):
    """§5.2 第 3 步 + §6 K06：本章视角看不到的东西，生成输入里就不该出现。"""
    store, _shen, _ahe, chapter, secret = _novel(tmp_path)

    result = _run(
        store,
        tmp_path,
        {
            "chapter_id": chapter["id"],
            "scope": "pov",
            "query": "钥匙",
            "context_char_budget": 9_000,
        },
    )

    assert secret["object_value"] not in result["model_input"], (
        "视角受限的事实照样进了生成输入：工具这一条路径用的是作者的钥匙"
    )
    excluded = [row for row in result["manifest"] if not row["selected"]]
    assert any(row["source_id"] == f"fact:{secret['id']}" for row in excluded), (
        "被拿掉的那条要能在清单里看到理由，不能凭空消失"
    )


def test_event_and_thread_node_candidates_use_pov_scope_before_gateway_text(tmp_path):
    """事件/线索进候选后仍须经过统一范围闸，节点也不能夹带父记录或所连事件的秘密。"""
    store, shen, _ahe, chapter, _secret = _novel(tmp_path)
    current = store.create_position(label="第1幕", ordinal=10)
    later = store.create_position(label="第9幕", ordinal=90)
    hidden_event = store.create_event(
        title="SECRET_EVENT_TITLE", summary="SECRET_EVENT_BODY", position_id=current["id"]
    )
    store.record_cognition(
        shen, record_type="event", record_id=hidden_event["id"], stance="knows", content="视角人物知道"
    )
    store.record_disclosure(
        record_type="event", record_id=hidden_event["id"], position_id=later["id"]
    )
    hidden_thread = store.create_thread(title="SECRET_THREAD_TITLE")
    visible_node = store.add_thread_node(
        hidden_thread["id"], stage="plant", event_id=hidden_event["id"],
        position_id=current["id"], note="VISIBLE_NODE_MARK",
    )
    store.record_cognition(
        shen,
        record_type="thread_node",
        record_id=visible_node["id"],
        stance="knows",
        content="视角人物知道：VISIBLE_NODE_MARK",
    )
    store.record_disclosure(
        record_type="thread_node", record_id=visible_node["id"], position_id=current["id"]
    )
    hidden_node = store.add_thread_node(
        hidden_thread["id"], stage="progress", position_id=current["id"], note="SECRET_NODE_BODY"
    )
    store.record_cognition(
        shen, record_type="thread_node", record_id=hidden_node["id"], stance="unaware", content="尚不知道"
    )
    store.record_disclosure(
        record_type="thread_node", record_id=hidden_node["id"], position_id=current["id"]
    )
    store.record_cognition(
        shen, record_type="thread", record_id=hidden_thread["id"], stance="unaware", content="这条线仍未知"
    )
    store.record_disclosure(
        record_type="thread", record_id=hidden_thread["id"], position_id=later["id"]
    )

    model_text, parsed, payload = _gateway_model(
        store,
        tmp_path,
        {
            "scope": "pov",
            "chapter_id": chapter["id"],
            "story_position_id": current["id"],
        },
    )

    assert "视角人物知道：VISIBLE_NODE_MARK" in model_text, "已知的故事线节点信念没有进入实际 Agent 上下文"
    for secret in (
        "SECRET_EVENT_TITLE", "SECRET_EVENT_BODY", "SECRET_NODE_BODY", "SECRET_THREAD_TITLE",
        hidden_event["id"], hidden_node["id"], hidden_thread["id"],
    ):
        assert secret not in model_text, f"POV 工具回包泄漏被挡材料的身份或正文：{secret}"
    scoped_types = {
        str(row.get("type") or "")
        for row in parsed.get("manifest") or []
        if row.get("omitted_code") == "scope"
    }
    assert {"event", "thread_node", "thread"} <= scoped_types, (
        f"候选需要进入范围闸，模型收到身份裁后的类型与理由：{scoped_types}"
    )
    audit_rows = payload["scope_audit"].get("omitted_scope") or []
    audit_ids = {str(row.get("source_id") or "") for row in audit_rows}
    assert {
        f"event:{hidden_event['id']}", f"thread_node:{hidden_node['id']}", f"thread:{hidden_thread['id']}"
    } <= audit_ids


def test_the_input_the_tool_hands_back_is_the_one_the_manifest_describes(tmp_path):
    """§5.1：交出去的那串字节必须就是清单与指纹描述的那一份（含选段与追加来源）。"""
    store, _shen, _ahe, chapter, _secret = _novel(tmp_path)

    result = _run(
        store,
        tmp_path,
        {
            "chapter_id": chapter["id"],
            "scope": "author",
            "selection": "甲板上那句没说完的话。",
            "context_char_budget": 9_000,
        },
    )

    assert "甲板上那句没说完的话。" in result["model_input"]
    # 选段是一条来源，不是一段贴在包外的裸文本：身份要能在清单里指出来
    selection_rows = [
        row
        for row in result["manifest"]
        if row["selected"] and "甲板上那句没说完的话。" in str(row.get("excerpt") or "")
    ]
    assert selection_rows, "选段没作为一条来源登记进清单：模型看到的是清单没提过的字节"
    assert result["budget"]["used_chars"] == len(result["model_input"]), (
        "预算说的是 bundle 的字节数，交出去的却是拼过选段的另一串"
    )


def test_a_turn_that_declares_no_view_says_which_eyes_it_used(tmp_path):
    """没声明视角的那次读取要说清自己用了谁的钥匙，不能默默按作者范围读。

    §5.2 第 1 步"固定来源仍服从项目隔离和视角规则，不得提升权限"：提升权限这件事
    可以是作者的显式选择，但不能是默认值。
    """
    store, _shen, _ahe, chapter, _secret = _novel(tmp_path, pov=False)

    result = _run(store, tmp_path, {"chapter_id": chapter["id"], "context_char_budget": 9_000})

    assert "scope" in result, "工具没说这次是按哪一档读的"
    assert result["budget"]["viewer_filter_applied"] is False
    assert any(
        gap["kind"] in {"pov_viewer_unknown", "scope_unannotated"} for gap in result["coverage_gaps"]
    ), "没有视角人物却没报覆盖缺口，等于把'无从判'当成'作者可看'"


SECRET_TEXT = "示例人物乙把钥匙藏进了灯座的夹层"
RULE_TEXT = "灯座一旦熄灭，海上就要出人命。"
REVEAL_MARK = "他是示例人物的父亲，第9幕才揭晓"
SKILL_MARK = "示例人物丙的节奏：每次他撒谎就先擦灯座。"


def _write_project_free_text(root):
    """DEC-005 那一族的两种载体，都写在作者档里：四份规则文档 + 一份项目自带技能。

    技能落在 `<notes_root>/skills/<名>/SKILL.md` —— 现役接线只有一个根
    （`#backend/agent_service.py#AgentService.__init__` 里 `workspace_root_provider or notes_root_provider`，
    `#backend/main.py` 只给了 notes_root），所以技能目录就是笔记根下那棵树。
    """

    save_note(str(root), "人物.md", "## 人物\n\n### 示例人物丙\n- 类型：人物\n- 简介：" + REVEAL_MARK + "\n")
    save_note(str(root), "世界.md", "## 世界规则\n\n- " + RULE_TEXT + "\n")
    save_note(str(root), "skills/dengweng/SKILL.md", "---\nname: dengweng\n---\n\n" + SKILL_MARK + "\n")


def _memories(store, shen, secret):
    """两条长期记忆：一条只引"视角人物不知道的那条事实"，一条只引已知的那条。

    后者是反向对照 —— 挡下前一条之后，若记忆通道整个空掉，这条判据就只是在测"没东西可进包"。
    """
    known = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value="灯塔的钥匙在门卫室", status="active"
    )
    store.record_cognition(
        shen, record_type="fact", record_id=known["id"], stance="knows", content="钥匙在门卫室"
    )
    memory = AgentMemoryStore(store)

    def remember(content: str, record_type: str, record_id: str) -> dict:
        proposed = memory.propose_long_term(
            kind="lesson",
            content=content,
            title="一条记忆",
            source_refs=[{"record_type": record_type, "record_id": record_id}],
        )
        return memory.activate_long_term(proposed["id"], expected_revision=int(proposed["revision"]))

    blocked = remember("上一轮记下的：" + SECRET_TEXT, "fact", secret["id"])
    opened = remember("灯塔的钥匙在门卫室", "fact", known["id"])
    memory.replace_short_term("本轮草稿：灯塔熄了一刻，甲板上只剩风声。")
    return blocked, opened


def test_agent_memory_snapshot_uses_story_pov_scope_without_entering_story_bundle(tmp_path):
    """Agent 记忆单独成块，并按其引用的故事记录应用同一 POV 判定。"""
    store, shen, _ahe, chapter, secret = _novel(tmp_path)
    blocked, opened = _memories(store, shen, secret)

    def bundle(scope):
        return AgentService._context_bundle_for(
            "alpha",
            tmp_path,
            store,
            {"id": "session-memory-scope"},
            {"scope": scope, "chapter_id": chapter["id"], "query": "钥匙"},
            context_window=None,
            max_output_tokens=None,
        )

    author = bundle("author")
    author_memory_ids = {
        str(source.get("memory_id") or "")
        for source in author["agent_memory_snapshot"]["sources"]
    }
    assert {blocked["id"], opened["id"]} <= author_memory_ids
    assert blocked["content"] not in author["model_input"]
    assert all(
        source.get("type") not in {"agent_short_term_memory", "agent_long_term_memory"}
        for source in author["manifest"]
    )

    result = bundle("pov")
    assert blocked["content"] not in result["model_input"], "故事上下文不能混入 Agent 记忆正文"
    assert opened["content"] not in result["model_input"]
    memory_snapshot = result["agent_memory_snapshot"]
    selected_ids = {
        str(source.get("memory_id") or "") for source in memory_snapshot["sources"]
    }
    omitted = {
        str(item.get("memory_id") or ""): str(item.get("reason") or "")
        for item in memory_snapshot["omitted"]
    }
    assert blocked["id"] not in selected_ids
    assert omitted.get(blocked["id"]) == "pov_scope"
    assert opened["id"] in selected_ids
    assert all(
        source.get("type") not in {"agent_short_term_memory", "agent_long_term_memory"}
        for source in result["manifest"]
    )


def test_old_working_memory_does_not_enter_the_story_context_by_default(tmp_path):
    store, shen, _ahe, chapter, secret = _novel(tmp_path)
    _memories(store, shen, secret)
    AgentMemoryStore(store).replace_short_term("本轮草稿：示例人物丙在第9幕才说出自己是示例人物的父亲。")

    result = _run(store, tmp_path, {"scope": "pov", "chapter_id": chapter["id"]})

    assert "示例人物丙在第9幕才说出自己是示例人物的父亲" not in result["model_input"]
    assert "scope_memory_free_prose" not in [str(gap["kind"]) for gap in result["coverage_gaps"]]


def test_a_memory_citing_a_deleted_record_is_omitted_from_the_frozen_snapshot(tmp_path):
    """悬空故事引用是判不动的 Agent 记忆，不能进入 POV 回合快照。"""
    store, shen, _ahe, chapter, secret = _novel(tmp_path)
    blocked, _opened = _memories(store, shen, secret)
    gone = store.create_fact(
        subject_entity_id=shen, predicate="remembers", object_value="一段已经作废的设定", status="active"
    )
    memory = AgentMemoryStore(store)
    orphan = memory.propose_long_term(
        kind="lesson",
        content="引一条已经不存在的记录",
        title="悬空引用",
        source_refs=[{"record_type": "fact", "record_id": gone["id"]}],
    )
    orphan = memory.activate_long_term(orphan["id"], expected_revision=int(orphan["revision"]))
    store.delete_fact(gone["id"], expected_revision_id=gone["revision_id"])

    result = AgentService._context_bundle_for(
        "alpha",
        tmp_path,
        store,
        {"id": "session-orphan-memory"},
        {"scope": "pov", "chapter_id": chapter["id"], "query": "悬空引用"},
        context_window=None,
        max_output_tokens=None,
    )
    snapshot = result["agent_memory_snapshot"]
    assert all(source.get("memory_id") != orphan["id"] for source in snapshot["sources"])
    assert any(
        item.get("memory_id") == orphan["id"] and item.get("reason") == "pov_unjudged"
        for item in snapshot["omitted"]
    )
    assert orphan["id"] not in result["model_input"]
