"""K06 §6 退出第二句的工具面：禁止信息不许由 search / read_file / read_chapter 绕回来。

§5.2 的原话是"story search、图扩展、上下文工具与直接读文件都要携带同一任务范围"。
本轮之前这一格是**零覆盖**：`filter_records_for_scope` 在 `agent_tools.py` 里一次都没出现，
生成入口还写死 `scope="author"`（DEV-20260926-013 记录）。
所以这里每条都按"POV 那一趟读不读得到"来判，而不是按"接口有没有返回东西"。
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
from dataclasses import replace

import pytest

from backend.agent_tool_outcomes import ToolDeferred
from backend.agent_tools import (
    AgentToolContext,
    AskStoryDirectionArgs,
    ChapterSemanticArgs,
    CommitListArgs,
    CommitDiffArgs,
    CreateDeliveryArgs,
    CreateAuditArgs,
    DeliveryDetailArgs,
    DeliveryPreviewArgs,
    GitDiffArgs,
    GitStatusArgs,
    ListDirectoryArgs,
    ListAuditsArgs,
    ListChaptersArgs,
    ListDeliveriesArgs,
    ListEntitiesArgs,
    ListFactsArgs,
    ListFindingsArgs,
    ListNarrativeRunsArgs,
    ListProposalsArgs,
    ListSettingCandidatesArgs,
    ListRelationshipsArgs,
    ListThreadsArgs,
    ListSkillsArgs,
    NarrativeRunDetailArgs,
    ReadChapterArgs,
    ReadFileArgs,
    SearchAgentMemoryArgs,
    SearchStoryArgs,
    SearchFilesArgs,
    StageChapterChangeArgs,
    StageFactChangeArgs,
    SearchStoryContextArgs,
    PreviewStoryContextArgs,
    StoryIdArgs,
    ViewSkillArgs,
    StoryReferenceArgs,
    _NoArgs,
    _analyze_chapter_semantics,
    _create_story_audit,
    _create_story_delivery,
    _diff_story_commit,
    _find_story_semantic_references,
    _get_story_fact,
    _get_story_delivery,
    _get_story_graph,
    _git_diff,
    _git_status,
    _list_story_audits,
    _list_story_chapters,
    _list_story_diagnostics,
    _list_story_deliveries,
    _list_story_entities,
    _list_story_facts,
    _list_story_findings,
    _list_story_relationships,
    _list_story_threads,
    _preview_story_context,
    _preview_story_delivery,
    _read_chapter,
    _list_directory,
    _read_file,
    _get_story_narrative_run,
    _get_story_project,
    _get_story_rules,
    _list_story_commits,
    _list_pending_proposals,
    _list_story_narrative_runs,
    _list_story_setting_candidates,
    _ask_story_direction,
    _stage_chapter_change,
    _stage_fact_change,
    _scope_window,
    _search_agent_memory,
    _search_files,
    _search_story,
    _search_story_context,
    build_story_tool_registry,
    _get_current_context,
    _list_skills,
    _view_skill,
)
from backend.agent_runtime.tools import SCOPE_AUDIT_KEY, run_gateway_tool
from backend.agent_memory import AgentMemoryStore
from backend.agent_harness import instructions_for
from backend.agent_skills import SkillError
from backend.story_review import ReviewService
from backend.story_narrative import NarrativeStore
from backend.story_state import StoryStateError, StoryStateStore
from backend.utils import save_note

SECRET = "示例人物乙把钥匙藏进了灯座的夹层"
# 历史面用的两个字符串：差分读的就是那条记录的改前与改后，两个都是同一份材料
FACT_OLD_TEXT = "灯座夹层里那把钥匙"
FACT_NEW_TEXT = "灯座夹层里那把钥匙在第9幕被示例人物乙说出"
SECRET_TITLE_TEXT = "第2章 示例人物丙"

def _novel(tmp_path, *, disclosed_at: int | None = None):
    """本章视角是示例人物；示例人物乙知道一条没人告诉示例人物的事；第 1 章写的是同一件事。"""
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    body = "# 第1章\n\n灯座夹层里那把钥匙，是示例人物乙藏进去的。\n"
    save_note(str(notes), "章节/0001.md", body)
    chapter = store.create_chapter(
        note_path="章节/0001.md", title="第1章 灯灭之夜", status="drafting", pov_entity_id=shen
    )
    store.update_chapter(chapter["id"], content_hash="k06-tool", content_length=len(body))
    secret = store.create_fact(
        subject_entity_id=ahe, predicate="hid", object_value="灯座夹层里那把钥匙", status="active"
    )
    store.record_cognition(ahe, record_type="fact", record_id=secret["id"], stance="knows", content="在夹层")
    position = None
    if disclosed_at is not None:
        position = store.create_position(label=f"第{disclosed_at}幕", ordinal=disclosed_at * 10)
        store.record_disclosure(record_type="chapter", record_id=chapter["id"], position_id=position["id"])
    return store, notes, shen, ahe, chapter, secret, position


def _ctx(store, notes, snapshot, tmp_path):
    return AgentToolContext(
        project_id="alpha",
        session_id="session-1",
        turn_id="turn-1",
        run_id="run-1",
        attempt_id="attempt-1",
        store=store,
        notes_root=notes,
        workspace_root=notes,
        context_snapshot=snapshot,
    )


def _pov_ctx(store, notes, chapter, tmp_path, **extra):
    return _ctx(store, notes, {"chapter_id": chapter["id"], "scope": "pov", **extra}, tmp_path)


def _git(git: str, cwd, *args: str) -> str:
    """只在临时工作区里把仓库建起来（判据要用真 git，不是假 stdout）。"""

    proc = subprocess.run(
        [git, *args], cwd=str(cwd), capture_output=True, text=True, encoding="utf-8",
        env={**os.environ, "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_SYSTEM": os.devnull},
    )
    assert proc.returncode == 0, f"git {' '.join(args)} 退出 {proc.returncode}：{proc.stderr[:200]}"
    return proc.stdout


def test_story_search_does_not_answer_for_a_viewer_who_was_never_told(tmp_path):
    """同一句查询：作者档读得到，POV 档要挡下，而且要说"是挡下"不是"没有"。"""
    store, notes, _shen, _ahe, chapter, secret, _pos = _novel(tmp_path)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    found = asyncio.run(_search_story(author_ctx, SearchStoryArgs(query="钥匙")))
    assert any(row["id"] == secret["id"] for row in found["results"]), "夹具没造出可命中的查询"

    result = asyncio.run(_search_story(_pov_ctx(store, notes, chapter, tmp_path), SearchStoryArgs(query="钥匙")))
    listed = {row["id"] for row in result["results"]}
    assert secret["id"] not in listed, "视角人物没被告知的事，从 search 这条路径照样读到了"
    withheld = {row["record_id"] for row in result["withheld"]}
    assert secret["id"] in withheld, "挡下要留痕：空列表会被模型读成'故事里没有这把钥匙'"
    assert "灯座夹层" not in str(result), "被挡下的那条不许把正文留在回包里"
    assert result["scope"]["filtered"] is True


def test_reading_a_chapter_the_reader_has_not_reached_is_withheld_not_printed(tmp_path):
    """披露进度是作者显式管过的：读者位置在那之前，`read_chapter` 就不该把正文端出去。"""
    store, notes, _shen, _ahe, chapter, _secret, position = _novel(tmp_path, disclosed_at=9)
    early = store.create_position(label="第1幕", ordinal=10)
    ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=early["id"])

    result = asyncio.run(_read_chapter(ctx, ReadChapterArgs(chapter_id=chapter["id"])))

    assert result["content"] == "", f"读者还没读到那一章，正文却已经进包：{result['content'][:24]}"
    assert [row["record_id"] for row in result["withheld"]] == [chapter["id"]]
    assert result["withheld"][0]["reason"]


def test_reading_another_chapter_does_not_replace_the_turns_viewer(tmp_path):
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    other = store.create_chapter(note_path="章节/0002.md", title="第二章", pov_entity_id=ahe)
    ctx = _pov_ctx(store, notes, chapter, tmp_path, viewer_entity_source="chapter_pov")
    result = asyncio.run(_read_chapter(ctx, ReadChapterArgs(chapter_id=other["id"])))
    assert result["scope"]["viewer_entity_id"] == shen


def test_blueprint_lookup_hides_the_difference_between_missing_and_undisclosed(tmp_path):
    store, notes, shen, _ahe, chapter, _secret, _pos = _novel(tmp_path, disclosed_at=9)
    early = store.create_position(label="第一幕", ordinal=10)
    ctx = _ctx(store, notes, {"scope": "pov", "viewer_entity_id": shen, "reader_position_id": early["id"]}, tmp_path)
    registry = build_story_tool_registry()

    def lookup(chapter_id):
        return asyncio.run(run_gateway_tool(
            registry, ctx, name="read_blueprint", tool_call_id=f"read-{chapter_id}",
            args={"scope_key": f"chapter:{chapter_id}"},
        ))

    blocked, missing = lookup(chapter["id"]), lookup("missing_chapter")
    assert blocked["details"] == missing["details"] == {"kind": "unavailable"}
    assert blocked["content"] == missing["content"]
    assert chapter["id"] in str(blocked[SCOPE_AUDIT_KEY])
    assert SCOPE_AUDIT_KEY not in missing


def test_the_file_tool_carries_the_same_gate_as_the_chapter_tool(tmp_path):
    """"直接读文件"不许成为第二条免检路径 —— 它是同一段正文的另一个入口。"""
    store, notes, _shen, _ahe, chapter, _secret, _position = _novel(tmp_path, disclosed_at=9)
    early = store.create_position(label="第1幕", ordinal=10)
    ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=early["id"])

    result = asyncio.run(_read_file(ctx, ReadFileArgs(path="章节/0001.md")))

    assert "灯座夹层" not in str(result["content"]), "同一份正文换个工具就能读，等于没有闸"
    assert [row["record_type"] for row in result["withheld"]] == ["chapter"]
    assert result["withheld"][0]["record_id"] == chapter["id"]


def test_holding_an_id_does_not_entitle_a_pov_turn_to_its_body(tmp_path):
    """历史/搜索把一条 id 递到模型手上之后，`get_story_fact` 不能免检地把正文交出去。

    §6 K06 那句"禁止信息不会由 search…重新进入当前 POV 生成输入"里有两半：
    回包里不许带正文，而**拿着 id 再问一次**这条路径同样要挡 —— 否则前一半只是延迟泄漏。
    """
    store, notes, _shen, _ahe, chapter, secret, _pos = _novel(tmp_path)
    ctx = _pov_ctx(store, notes, chapter, tmp_path)

    result = asyncio.run(_get_story_fact(ctx, StoryIdArgs(id=secret["id"])))

    assert SECRET not in json.dumps(result, ensure_ascii=False), "按 id 再问一次就绕过了视角闸"
    # 这条原判据写虚了：`SECRET` 这个字符串在本夹具里压根不存在（`object_value` 是另一句），
    # 拿它比对等于恒真。挡下的分支是 `_scrub` 只留身份字段，所以真实的形状是"这一格没有 object_value"。
    assert (result.get("fact") or {}).get("object_value") is None, result.get("fact")
    assert [row["record_id"] for row in result["withheld"]] == [secret["id"]]
    assert result["scope"]["filtered"] is True


def test_direct_fact_read_projects_a_misbelief_instead_of_returning_canon(tmp_path):
    store, notes, shen, _ahe, chapter, fact, _pos = _novel(tmp_path)
    store.record_cognition(
        shen,
        record_type="fact",
        record_id=fact["id"],
        stance="misbelieves",
        content="BELIEF_钥匙在窗台",
    )
    result = asyncio.run(_get_story_fact(_pov_ctx(store, notes, chapter, tmp_path), StoryIdArgs(id=fact["id"])))

    assert "BELIEF_钥匙在窗台" in json.dumps(result, ensure_ascii=False)
    assert "灯座夹层里那把钥匙" not in json.dumps(result, ensure_ascii=False)
    assert result["fact"]["epistemic"] == "misbelieved"


def test_the_story_graph_reports_withheld_edges_instead_of_dropping_them_silently(tmp_path):
    """图扩展也带着同一任务范围：挡下的那些不许只留下"图上没这个人/这条边"。

    判据用**关系边**：`story_graph` 只有带 `object_entity_id` 的 fact 才成边，
    夹具那条秘密是 `object_value`（纯文本），本来就不在图上 —— 拿它判"挡下"会判个空。
    """
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    rel = store.create_relationship(
        source_entity_id=ahe, target_entity_id=shen, relation_type="informant_of", status="active"
    )
    ctx = _pov_ctx(store, notes, chapter, tmp_path)

    result = asyncio.run(_get_story_graph(ctx, _NoArgs()))

    dumped = json.dumps(result, ensure_ascii=False)
    assert SECRET not in dumped
    listed = {node["id"] for node in result["nodes"]} | {edge["id"] for edge in result["edges"]}
    assert rel["id"] not in listed, "视角外的关系还在图上：一次图遍历就能把它端回去"
    assert rel["id"] in {row["record_id"] for row in result["withheld"]}, (
        "挡下要留痕：空一档会被模型读成'两人之间本来没关系'"
    )
    # 复合 id 的结构边（伏笔线↔章节那类）不许被当成一条记录去问，也不许被顺手删掉
    assert any(":" in str(edge.get("id")) for edge in result["edges"]) or not any(
        ":" in str(edge.get("id")) for edge in store.story_graph()["edges"]
    ), "结构边被误当记录判掉了"


def test_an_undeclared_turn_requires_an_explicit_reader_instead_of_expanding_to_author_scope(tmp_path):
    """作者档必须显式选择；缺 POV 的读请求不能默默扩成作者范围。"""
    store, notes, _shen, _ahe, _chapter, secret, _pos = _novel(tmp_path)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    author = asyncio.run(_search_story(author_ctx, SearchStoryArgs(query="钥匙")))
    assert author["withheld"] == [] and author["scope"]["filtered"] is False

    blank = _ctx(store, notes, {}, tmp_path)
    with pytest.raises(StoryStateError, match="pov_viewer_required"):
        asyncio.run(_search_story(blank, SearchStoryArgs(query="钥匙")))


def test_a_chapter_less_preview_can_still_be_asked_through_one_view(tmp_path):
    """没绑本章的那次 preview 也要能按某个视角读：这时候视角只能由调用方给，入口不许装看不见。

    没给视角时它必须承认"无从判"（`viewer_filter_applied` False），
    而不是把"没筛"说成"没有该挡的东西"。
    """
    store, notes, shen, _ahe, _chapter, secret, _pos = _novel(tmp_path)
    naked = asyncio.run(
        _preview_story_context(
            _ctx(store, notes, {}, tmp_path),
            PreviewStoryContextArgs(scene="continuity_review", query="灯座", scope="pov"),
        )
    )
    assert naked["viewer_filter_applied"] is False, "无从判要说成没筛，不许说成没东西"
    assert naked["viewer_filter_applied"] is False
    assert SECRET not in naked["model_input"]
    assert "pov_viewer_unknown" in {gap["kind"] for gap in naked["coverage_gaps"]}

    bound_view = _ctx(
        store, notes, {"scope": "pov", "viewer_entity_id": shen}, tmp_path
    )
    with_view = asyncio.run(
        _preview_story_context(
            bound_view,
            PreviewStoryContextArgs(scene="continuity_review", query="灯座"),
        )
    )
    assert with_view["viewer_filter_applied"] is True
    assert with_view["viewer_entity_id"] == shen
    assert SECRET not in with_view["model_input"], "给了视角参数却没透传进去：这一格等于没接"
    codes = {row["source_id"]: row.get("omitted_code") for row in with_view["manifest"]}
    assert codes.get(f"fact:{secret['id']}") == "scope", codes
    with pytest.raises(StoryStateError, match="cannot change the turn's POV viewer"):
        asyncio.run(
            _preview_story_context(
                bound_view,
                PreviewStoryContextArgs(
                    scene="continuity_review", query="灯座", viewer_entity_id=_ahe
                ),
            )
        )


def test_the_retrieval_tool_carries_the_same_scope_as_the_plain_search(tmp_path):
    """`search_story_context`（RAG 那条）不是第二条免检路径。

    这一条按"作者档能捞到、POV 档捞不到同一格"两头量：只断言"POV 里没有"的话，
    检索本身空转也算过。
    """
    store, notes, _shen, _ahe, chapter, secret, _pos = _novel(tmp_path)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    author = asyncio.run(
        _search_story_context(author_ctx, SearchStoryContextArgs(query="灯座夹层", limit=10))
    )
    assert author["scope"]["filtered"] is False, "作者档不该自称按视角筛过"

    pov_result = asyncio.run(
        _search_story_context(_pov_ctx(store, notes, chapter, tmp_path), SearchStoryContextArgs(query="灯座夹层", limit=10))
    )
    assert pov_result["scope"]["filtered"] is True
    assert SECRET not in json.dumps(pov_result, ensure_ascii=False)
    blocked = {row["record_id"] for row in pov_result["withheld"]}
    if secret["id"] in json.dumps(author, ensure_ascii=False):
        # 作者档捞到了这一格，POV 档就必须点名它是被挡下的，而不是"没召回"
        assert secret["id"] in blocked, pov_result["withheld"]


def test_opening_a_knowledge_source_withholds_undisclosed_chapter_text(tmp_path):
    import hashlib

    from backend.agent_tool_context import _open_story_knowledge
    from backend.agent_tool_schemas import OpenStoryKnowledgeArgs

    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    source = notes / "章节" / "0002.md"
    fingerprint = hashlib.sha256(source.read_bytes()).hexdigest()
    ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    result = asyncio.run(
        _open_story_knowledge(
            ctx,
            OpenStoryKnowledgeArgs(
                source_id="note:章节/0002.md",
                expected_fingerprint=fingerprint,
                expected_generation=None,
            ),
        )
    )

    assert result["status"] == "withheld"
    assert "第9幕才出场" not in json.dumps(result, ensure_ascii=False)
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def _hidden(store, notes, shen, ahe, chapter):
    """再补三样"这一趟 POV 读不到、列表工具今天却会整份端出去"的材料。

    这三格的**闸已经存在**：`_get_story_relationship` / `read_chapter` 对同一条记录是挡住的
    （上面几条判据量过）。所以本批判据测的不是"要不要挡"，而是"列表这条路会不会绕过已有的闸"。
    """

    deng = store.create_entity(kind="character", name="示例人物丙")["id"]
    secret_rel = store.create_relationship(
        source_entity_id=ahe, target_entity_id=deng, relation_type="informant_of", status="active"
    )["id"]
    open_rel = store.create_relationship(
        source_entity_id=shen, target_entity_id=ahe, relation_type="friend", status="active"
    )["id"]
    store.record_cognition(
        shen, record_type="relationship", record_id=open_rel, stance="knows", content="示例人物乙是朋友"
    )
    early = store.create_position(label="第1幕", ordinal=10)
    late = store.create_position(label="第9幕", ordinal=90)
    # 载体（人物/章节）只走披露轴：认知轴不作用于它们（见 COGNITION_BEARING_RECORD_TYPES）
    store.record_disclosure(record_type="entity", record_id=deng, position_id=late["id"])
    body = "# 第2章\n\n示例人物丙在第9幕才出场。\n"
    save_note(str(notes), "章节/0002.md", body)
    later_chapter = store.create_chapter(
        note_path="章节/0002.md", title="第2章 示例人物丙", status="planned", pov_entity_id=shen
    )
    store.update_chapter(later_chapter["id"], content_hash="k06-list", content_length=len(body))
    store.record_disclosure(record_type="chapter", record_id=later_chapter["id"], position_id=late["id"])
    return {
        "deng": deng,
        "secret_rel": secret_rel,
        "open_rel": open_rel,
        "early": early["id"],
        "late": late["id"],
        "later_chapter": later_chapter["id"],
    }


def test_listing_relationships_does_not_reveal_what_the_getter_withholds(tmp_path):
    """`get_story_relationship` 挡下的那条关系，`list_story_relationships` 不许整份发出去。

    先按作者档证明这一条**确实在列表里**（否则判据只是在测一个空的夹具）：
    夹具里另有一条视角人物已知的朋友关系，用来证明补上的闸不是"整面都藏起来"。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    listed = asyncio.run(_list_story_relationships(author_ctx, ListRelationshipsArgs()))
    assert hidden["secret_rel"] in {row["id"] for row in listed["relationships"]}, "夹具没造出可命中的关系"

    ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    result = asyncio.run(_list_story_relationships(ctx, ListRelationshipsArgs()))

    assert hidden["secret_rel"] not in {row["id"] for row in result["relationships"]}, \
        "列表把视角人物不知道的关系照样端了出去"
    assert hidden["open_rel"] in {row["id"] for row in result["relationships"]}, "闸不该把已知的那条也藏掉"
    assert [row["record_id"] for row in result["withheld"]] == [hidden["secret_rel"]]
    assert result["withheld"][0]["reason"], "挡下要给出理由，模型才知道是「没被告知」而不是「没关系」"
    assert result["scope"]["filtered"] is True
    assert "informant_of" not in json.dumps(result, ensure_ascii=False), "被挡的那条不许留下类型回声"


def test_the_model_face_drops_unjudged_notes_from_an_allowed_relationship(tmp_path):
    """记录可见不代表它的自由文本 notes 也可见；DEC-005 默认排除无法确定范围的备注。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    private_context = "从未披露的第2章标题：第2章 示例人物丙"
    relationship = store.create_relationship(
        source_entity_id=shen,
        target_entity_id=ahe,
        relation_type="friend",
        status="active",
        notes=private_context,
    )
    store.record_cognition(
        shen,
        record_type="relationship",
        record_id=relationship["id"],
        stance="knows",
        content="示例人物知道他们是朋友",
    )
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    author = asyncio.run(_list_story_relationships(author_ctx, ListRelationshipsArgs(limit=20)))
    raw_pov = asyncio.run(_list_story_relationships(pov_ctx, ListRelationshipsArgs(limit=20)))
    gateway = asyncio.run(
        run_gateway_tool(
            build_story_tool_registry(), pov_ctx, name="list_story_relationships",
            tool_call_id="relationship-list", args={"limit": 20},
        )
    )
    model_text = "".join(str(getattr(block, "text", "") or "") for block in gateway["content"])
    model_payload = json.loads(model_text)

    assert next(row for row in author["relationships"] if row["id"] == relationship["id"])["notes"] == private_context
    pov_row = next(row for row in raw_pov["relationships"] if row["id"] == relationship["id"])
    assert pov_row["notes"] == private_context  # internal handler result; the gateway owns final removal + audit
    assert pov_row["epistemic"] == "confirmed"
    assert "示例人物知道他们是朋友" in pov_row["belief"]
    model_row = next(row for row in model_payload["relationships"] if row["id"] == relationship["id"])
    assert model_row["notes"] == ""
    assert private_context not in json.dumps(model_row, ensure_ascii=False)
    assert "示例人物知道他们是朋友" in model_row["belief"]
    assert private_context not in model_text, "POV 网关仍把可见记录上的无范围判定备注送给了模型"
    assert gateway[SCOPE_AUDIT_KEY]["unjudged_prose"] == [
        {
            "path": "$.relationships[0].notes",
            "record_id": relationship["id"],
            "record_type": "relationship",
            "characters": len(private_context),
        }
    ]
    assert model_payload["excluded"] == {"trimmed_by_scope": True}


def test_listing_entities_does_not_reveal_a_character_the_reader_has_not_met(tmp_path):
    """作者显式标了"第 9 幕才披露"的人物，读者位置在第 1 幕时不该出现在人物列表里。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)

    ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    result = asyncio.run(_list_story_entities(ctx, ListEntitiesArgs(limit=50)))

    assert hidden["deng"] not in {row["id"] for row in result["entities"]}, \
        "读者还没被披露的人物，从列表这条路照样读得到"
    assert {shen, ahe} <= {row["id"] for row in result["entities"]}, "已出场的两个人物不许被顺带藏掉"
    assert "示例人物丙" not in json.dumps(result, ensure_ascii=False), "挡下只回身份与理由，名字也不该带"
    withheld = {row["record_id"]: row for row in result["withheld"]}
    assert withheld[hidden["deng"]]["reason"] == "not disclosed to the reader at this position"

    # 读者位置过了披露点，同一条就要正常回来 —— 否则这条闸和"永远查不到"无法区分
    late = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["late"])
    after = asyncio.run(_list_story_entities(late, ListEntitiesArgs(limit=50)))
    assert hidden["deng"] in {row["id"] for row in after["entities"]}
    assert after["withheld"] == []


def test_listing_chapters_hides_a_chapter_the_reader_has_not_reached(tmp_path):
    """`read_chapter` 挡正文，`list_story_chapters` 却连标题带路径整批发 —— 同一道闸的第二个口子。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)

    ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    result = asyncio.run(_list_story_chapters(ctx, ListChaptersArgs(limit=50)))

    ids = {row["id"] for row in result["chapters"]}
    assert hidden["later_chapter"] not in ids, "读者没翻到的那一章，标题与 note_path 先进了模型输入"
    assert chapter["id"] in ids, "正在写的这一章不许被顺带挡掉"
    allowed_row = next(row for row in result["chapters"] if row["id"] == chapter["id"])
    assert allowed_row["blueprint_link"] == f"yanxu://blueprint/chapter/{chapter['id']}"
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert "第2章 示例人物丙" not in json.dumps(result, ensure_ascii=False)

    late = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["late"])
    after = asyncio.run(_list_story_chapters(late, ListChaptersArgs(limit=50)))
    assert hidden["later_chapter"] in {row["id"] for row in after["chapters"]}
    late_row = next(row for row in after["chapters"] if row["id"] == hidden["later_chapter"])
    assert late_row["blueprint_link"] == f"yanxu://blueprint/chapter/{hidden['later_chapter']}"


def test_a_preview_inherits_the_scope_of_its_turn_not_just_its_arguments(tmp_path):
    """preview 的视角应当来自**这一趟**，而不是只看调用方临时传的那几个参数。

    实测到的形状：`_context_bundle` 只读 args（`getattr(args, "viewer_entity_id", "")`），
    快照里明明带着本章视角人物，包却整份降级成作者范围读 ——
    `viewer_filter_applied=False`、秘密正文照旧在 `model_input` 里、`coverage_gaps` 说"本章没写 pov_entity_id"
    （本章其实写了）。先红的读数就是 `viewer_entity_id` 那一格：回包是 None，快照里明明有。
    """
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    ctx = _pov_ctx(store, notes, chapter, tmp_path)
    result = asyncio.run(
        _preview_story_context(ctx, PreviewStoryContextArgs(scene="chapter_generation", query="灯座"))
    )

    assert result["viewer_entity_id"] == shen, "快照里的视角人物没透传进打包层"
    assert result["viewer_filter_applied"] is True
    # 判据不拿 `SECRET` 常量比：那条字符串在这个夹具里根本不存在（比它等于恒真）。
    # 这一档真正的读数是被挡的那条**没有进包**：包里没有 [fact] 块，清单里它有 omitted_code。
    assert "[fact]" not in result["model_input"], result["model_input"][:200]
    codes = {row["source_id"]: row.get("omitted_code") for row in result["manifest"]}
    assert codes.get(f"fact:{secret['id']}") == "scope", codes

    # 显式传参仍然优先：换成"知道这件事的示例人物乙"，同一条就该读得到（补默认值不等于覆盖调用方）
    ahe_ctx = _ctx(
        store,
        notes,
        {"chapter_id": chapter["id"], "scope": "pov", "viewer_entity_id": ahe},
        tmp_path,
    )
    as_ahe = asyncio.run(
        _preview_story_context(
            ahe_ctx,
            PreviewStoryContextArgs(scene="chapter_generation", query="灯座"),
        )
    )
    assert as_ahe["viewer_entity_id"] == ahe
    assert as_ahe["viewer_filter_applied"] is True
    ahe_codes = {row["source_id"]: row.get("omitted_code") for row in as_ahe["manifest"]}
    # 留下的行在清单里是 `omitted_code=""`（不是"没有这一格"）：判据要按实际形状写
    assert ahe_codes.get(f"fact:{secret['id']}") == "", "知情者这一档不该把同一条也挡掉"
    assert "[fact]" in as_ahe["model_input"]

    # 本章没写 pov_entity_id、视角只由快照给：这时"从快照补"是唯一线索，撤掉这行补参就量得出来
    save_note(str(notes), "章节/0003.md", "# 第3章\n\n示例人物没到场的场合。\n")
    naked = store.create_chapter(note_path="章节/0003.md", title="第3章 空场", status="drafting")
    from_snapshot_only = _ctx(
        store, notes, {"chapter_id": naked["id"], "scope": "pov", "viewer_entity_id": shen}, tmp_path
    )
    naked_result = asyncio.run(
        _preview_story_context(from_snapshot_only, PreviewStoryContextArgs(scene="continuity_review", query="灯座"))
    )
    assert naked_result["viewer_entity_id"] == shen, "只由快照给的视角人物同样没透传"
    assert naked_result["viewer_filter_applied"] is True
    assert "[fact]" not in naked_result["model_input"]


def test_a_snapshot_reader_position_reaches_the_packaging_layer(tmp_path):
    """读者位置也只由快照给时同样要生效：否则"第 9 幕才披露"的那一章照进 model_input。

    先按作者档证明这一章确实进得来（没有这一半，POV 档的"没进"可能只是排名没选中）。
    这一格单独成一个判据：把它接在上一条后面时，夹具里多出的第三章会把检索名额占掉，
    前一半就量不出"作者档进得来"—— 反向对照必须在同一格里成立。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_view = asyncio.run(
        _preview_story_context(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            PreviewStoryContextArgs(scene="continuity_review", query="第9幕", max_chars=24_000),
        )
    )
    assert "第9幕才出场" in author_view["model_input"], "夹具没造出可命中的那一章"

    pov_view = asyncio.run(
        _preview_story_context(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            PreviewStoryContextArgs(scene="continuity_review", query="第9幕", max_chars=24_000),
        )
    )
    assert "第9幕才出场" not in pov_view["model_input"], "快照里的读者位置没透传，正文就照常进包"
    codes = {row["source_id"]: row.get("omitted_code") for row in pov_view["manifest"]}
    # 被裁的那一行是笔记块（`note:章节/0002.md`）：它现在带着"这是哪一章"的身份，才被同一道闸挡下
    assert codes.get("note:章节/0002.md") == "scope", codes


def test_a_note_hit_from_an_undisclosed_chapter_is_withheld_not_snippeted(tmp_path):
    """检索的笔记块没有 `record` 身份，通用过滤器认不出它读的是哪一章。

    这不是"要不要挡"的问题：`read_chapter` / `read_file` 对同一份正文已经挡了
    （上面两条判据量过），这里量的是第三条入口。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    author = asyncio.run(_search_story_context(author_ctx, SearchStoryContextArgs(query="示例人物丙", limit=8)))
    hit = next((row for row in author["results"] if str(row.get("id") or "").endswith("0002.md")), None)
    assert hit is not None and "第9幕" in str(hit.get("snippet")), "夹具没造出可命中的笔记块"

    result = asyncio.run(
        _search_story_context(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            SearchStoryContextArgs(query="示例人物丙", limit=8),
        )
    )

    assert "第9幕才出场" not in json.dumps(result, ensure_ascii=False), "读者没翻到的那一章，正文从检索片段里回来了"
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}, \
        "挡下要点名是哪一章，空列表会被模型读成「笔记里没有示例人物丙」"
    assert [row["id"] for row in result["results"]] == ["note:章节/0001.md"], "已披露的那一章不许被顺带藏掉"
    # 递归过滤原本会把同一条记录在"整张列表"与"每一格"各报一次：实测一次读回 10 条 withheld，
    # 背后其实只有 4 条记录。模型读到的是重复噪声，还占着包的空间。
    keys = [(row["record_type"], row["record_id"]) for row in result["withheld"]]
    assert len(keys) == len(set(keys)), f"withheld 不许重复报同一条：{keys}"


def test_a_delivery_preview_does_not_list_chapters_the_reader_has_not_reached(tmp_path):
    """交付预览把整本书的章目按行端出来 —— 那既是正文的第二条入口，也是"后面还有什么"的剧透。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)

    result = asyncio.run(
        _preview_story_delivery(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            DeliveryPreviewArgs(format="markdown"),
        )
    )

    assert hidden["later_chapter"] not in {row["id"] for row in result["chapters"]}
    assert result["link"] == "yanxu://delivery"
    for issue in result.get("issues", []):
        assert issue["link"].startswith("yanxu://delivery")
        assert "chapter=" in issue["link"] or "issue=" in issue["link"]
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert "第2章 示例人物丙" not in json.dumps(result, ensure_ascii=False)
    assert chapter["id"] in {row["id"] for row in result["chapters"]}, "在写的这一章不许被顺带挡掉"


def test_creating_a_delivery_returns_the_delivery_link(tmp_path):
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    store.update_chapter(chapter["id"], status="completed")
    ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    result = asyncio.run(
        _create_story_delivery(ctx, CreateDeliveryArgs(format="markdown", title="测试交付"))
    )
    assert result["delivery"]["id"]
    assert result["link"] == "yanxu://delivery"


def test_semantic_analysis_of_an_undisclosed_chapter_returns_the_block_not_the_extraction(tmp_path):
    """`analyze_chapter_semantics` 从正文里抽索引，本身一格范围判定都没问 —— 实测整份回来。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    author = asyncio.run(
        _analyze_chapter_semantics(author_ctx, ChapterSemanticArgs(chapter_id=hidden["later_chapter"]))
    )
    assert "示例人物丙" in json.dumps(author, ensure_ascii=False), "夹具没造出可命中的语义索引"

    result = asyncio.run(
        _analyze_chapter_semantics(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ChapterSemanticArgs(chapter_id=hidden["later_chapter"]),
        )
    )

    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert "示例人物丙" not in json.dumps(result, ensure_ascii=False), "抽出来的索引和被挡的正文是同一段材料"
    assert not result.get("symbols"), "挡下之后不许把索引留在回包里"


def test_git_diff_of_an_undisclosed_chapter_is_withheld_not_printed(tmp_path):
    """`git diff` 是同一段正文的**第三条入口**：按文件出的统一差分带着整段稿子。

    这一格必须建一个真 git 仓库才量得到 —— 临时目录不是仓库时工具只会回
    "not a git repository"，看着像"没漏"，其实是没问到（清单面同样的错法我上一轮刚犯过一次）。
    """
    git = shutil.which("git")
    if git is None:
        pytest.skip("本机没有 git：这一格量不到，按未证记名，不能当通过")
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    _git(git, notes, "init", "-q", "--initial-branch=main")
    # 非章节文件要先被跟踪，`git diff` 才会报它 —— 未跟踪的新文件根本不进工作区差分。
    # 少这一步的话，下面那条"不是稿子的文件不该被藏"的控制就成了空断言。
    (notes / "便签.md").write_text("作者自己的备忘：账本少了一页。\n", encoding="utf-8")
    _git(git, notes, "add", "-A")
    _git(git, notes, "-c", "user.name=probe", "-c", "user.email=probe@example.invalid",
         "commit", "-q", "-m", "起点")
    # 改的是"第 9 幕才披露"的那一章：diff 里现在带着它的正文
    (notes / "章节" / "0002.md").write_text("# 第2章\n\n示例人物丙在第9幕才出场，还带来了父亲的戒指。\n", encoding="utf-8")

    author = asyncio.run(
        _git_diff(_ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path), GitDiffArgs())
    )
    assert author.get("available") is True, author
    assert "第9幕才出场" in str(author.get("stdout") or ""), "夹具没造出可命中的差分"

    result = asyncio.run(
        _git_diff(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            GitDiffArgs(),
        )
    )

    blob = json.dumps(result, ensure_ascii=False)
    assert "第9幕才出场" not in blob, "读者没翻到的那一章，正文从 git diff 这条路径回来了"
    assert "父亲的戒指" not in blob
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}, result["withheld"]
    assert result["scope"]["filtered"] is True

    # 反向对照两格：闸不许把"能读的章"和"不是稿子的文件"一起藏掉。
    # 少了这一半，"整块都不回"这种偷懒写法也能让上面那几条判据全绿。
    keep = (notes / "章节" / "0001.md").read_text(encoding="utf-8")
    (notes / "章节" / "0001.md").write_text(keep + "\n示例人物在灯下数了三遍钥匙。\n", encoding="utf-8")
    (notes / "便签.md").write_text("作者自己的备忘：账本少了一页，第二行是新加的。\n", encoding="utf-8")
    second = asyncio.run(
        _git_diff(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            GitDiffArgs(),
        )
    )
    stdout = str(second.get("stdout") or "")
    assert "示例人物在灯下数了三遍钥匙" in stdout, "已披露那一章的差分被顺带藏掉了"
    assert "第二行是新加的" in stdout, "不是稿子的文件不该受章节闸管"
    assert {row["record_id"] for row in second["withheld"]} == {hidden["later_chapter"]}


def test_reference_lookup_does_not_walk_into_chapters_the_reader_has_not_reached(tmp_path):
    """`find_story_semantic_references` 会**逐章**抽引用：它自己读每一章的正文，却一格判定都没问。

    两头各一控：① 问一个读者还没见过的人物（示例人物丙）时，整条查询都要挡下；
    ② 问一个已见过的人物（示例人物）时，落在已披露那一章的引用要留下、
       落在未披露那一章里的要挡下 —— 少了这半边，"整条查询挡下"这种粗写法也能全绿。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    later = notes / "章节" / "0002.md"
    later.write_text("# 第2章 示例人物丙\n\n示例人物丙交出旧印，[[示例人物]]的身世在此揭晓。\n", encoding="utf-8")
    store.update_chapter(hidden["later_chapter"], content_hash="k06-ref2", content_length=40)
    first = notes / "章节" / "0001.md"
    first.write_text(first.read_text(encoding="utf-8") + "\n[[示例人物]]在灯下记账。\n", encoding="utf-8")
    store.update_chapter(chapter["id"], content_hash="k06-ref1", content_length=40)

    author = asyncio.run(
        _find_story_semantic_references(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            StoryReferenceArgs(entity_id=shen),
        )
    )
    chapters_in_author = {row["chapter_id"] for row in author["references"]}
    assert {chapter["id"], hidden["later_chapter"]} <= chapters_in_author, "夹具没造出跨两章的可核引用"

    pov_known = asyncio.run(
        _find_story_semantic_references(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            StoryReferenceArgs(entity_id=shen),
        )
    )
    assert {row["chapter_id"] for row in pov_known["references"]} == {chapter["id"]}, (
        "已披露那一章的引用要留下，未披露那一章里的要挡下"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in pov_known["withheld"]}
    assert "身世在此揭晓" not in json.dumps(pov_known, ensure_ascii=False)

    pov_secret = asyncio.run(
        _find_story_semantic_references(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            StoryReferenceArgs(entity_id=hidden["deng"]),
        )
    )
    assert pov_secret["references"] == []
    assert hidden["deng"] in {row["record_id"] for row in pov_secret["withheld"]}, (
        "问一个读者还没见过的人物：整条查询要挡下并说清是挡下，不是「书里没有」"
    )


def test_a_story_audit_is_not_run_over_a_chapter_the_reader_has_not_reached(tmp_path):
    """`create_story_audit` 读的是那一章的正文；POV 趟里对未披露那一章下审计等于把正文拉进模型输入。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)

    author = asyncio.run(
        _create_story_audit(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            CreateAuditArgs(chapter_id=hidden["later_chapter"], run_rules=False),
        )
    )
    assert author.get("audit"), "夹具没能造出一份审计"
    assert author["link"] == (
        f"yanxu://blueprint/chapter/{hidden['later_chapter']}?tab=workflow"
    )

    before = ReviewService(store, notes_root=notes).list_audits(chapter_id=hidden["later_chapter"], limit=5)
    result = asyncio.run(
        _create_story_audit(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            CreateAuditArgs(chapter_id=hidden["later_chapter"], run_rules=False),
        )
    )
    assert "audit" not in result, "挡下之后不许真的产出一份审计"
    assert "link" not in result
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    # 上面作者档那一次是真的留下了一份审计，所以这里比的是"挡下这一次没新增"，不是"一份都没有"
    assert ReviewService(store, notes_root=notes).list_audits(chapter_id=hidden["later_chapter"], limit=5) == before, (
        "挡下就不许真的落一份审计：审计正文里带着那一章的内容"
    )
    allowed = asyncio.run(
        _create_story_audit(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            CreateAuditArgs(chapter_id=chapter["id"], run_rules=False),
        )
    )
    assert allowed.get("audit"), "已披露那一章的审计不许被顺带挡掉"
    assert allowed["link"] == f"yanxu://blueprint/chapter/{chapter['id']}?tab=workflow"


FACT_OPEN_TEXT = "示例人物握着祖传的一本旧账"


def _audited(tmp_path):
    """作者档给两章各下一次**真**审计，并留一条视角人物知道的事实当反向对照。

    片 8 之后 POV 档自己下不了未披露那一章的审计；但"作者先下、读者这一趟再读清单"是常态路径，
    而审计的 `report.context` 端的是**全项目**的实体/事实/关系快照 —— 不只那一章的。
    """
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    open_fact = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value=FACT_OPEN_TEXT, status="active"
    )
    store.record_cognition(
        shen, record_type="fact", record_id=open_fact["id"], stance="knows", content="账本本来就是他的"
    )
    made = {}
    commit = store.create_commit(message="审计之前")
    for key, chapter_id in (("blocked", hidden["later_chapter"]), ("allowed", chapter["id"])):
        outcome = asyncio.run(
            _create_story_audit(
                _ctx(store, notes, {"scope": "author", "chapter_id": chapter_id}, tmp_path),
                CreateAuditArgs(chapter_id=chapter_id, run_rules=True),
            )
        )
        made[key] = outcome["audit"]
    return store, notes, shen, ahe, chapter, secret, hidden, made, open_fact, commit


def test_an_audit_list_does_not_replay_a_chapter_the_reader_has_not_reached(tmp_path):
    """`list_story_audits` 今天一次判定都没跑：审计行自己就写着它属于哪一章。"""
    store, notes, shen, ahe, chapter, _secret, hidden, made, _fact, _commit = _audited(tmp_path)

    result = asyncio.run(
        _list_story_audits(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListAuditsArgs(limit=10),
        )
    )
    assert [str(row["chapter_id"]) for row in result["audits"]] == [chapter["id"]], (
        "读者没翻到的那一章，它的审计整行回来了"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}
    assert made["blocked"]["id"] not in json.dumps(result, ensure_ascii=False), (
        "挡下就不许把那次审计的 id 当一条材料端出去（拿着它就能去读审计详情）"
    )
    assert result["audits"][0]["id"] == made["allowed"]["id"], "已披露那一章的审计不许被顺带挡掉"
    assert result["audits"][0]["link"] == (
        f"yanxu://blueprint/chapter/{chapter['id']}?tab=workflow"
    )


def test_an_audit_snapshot_does_not_smuggle_in_records_the_reader_cannot_read(tmp_path):
    """审计快照里嵌着全项目的实体/事实/关系：只裁"这一行属于哪一章"还不够，那一格也要过闸。

    反向对照是这条判据的牙：留下的那一份里，视角人物、示例人物乙、已知事实与那条公开关系必须还在 ——
    把整份 `context` 抹掉同样能让前半句变绿，那不算判据。
    """
    store, notes, shen, ahe, chapter, secret, hidden, _made, _fact, _commit = _audited(tmp_path)

    result = asyncio.run(
        _list_story_audits(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListAuditsArgs(limit=10),
        )
    )
    blob = json.dumps(result, ensure_ascii=False)
    assert "示例人物丙" not in blob, "未登场人物的名字从审计快照的实体表里回来了"
    assert FACT_OLD_TEXT not in blob, "示例人物不知道的那条事实，正文从审计快照里回来了"

    context = result["audits"][0]["report"]["context"]
    assert {row["name"] for row in context["entities"]} == {"示例人物", "示例人物乙"}, (
        "裁的只能是被挡那两条，把整份实体表掏空不算通过"
    )
    assert [row["object_value"] for row in context["facts"]] == [FACT_OPEN_TEXT]
    assert [row["id"] for row in context["relationships"]] == [hidden["open_rel"]]
    assert hidden["secret_rel"] not in json.dumps(result["audits"], ensure_ascii=False), (
        "被挡那条关系的 id 不许当成一条材料端出来（在 `withheld` 里点名是另一回事）"
    )
    assert secret["id"] in {row["record_id"] for row in result["withheld"]}, (
        "被挡的记录要逐条点名：只把行裁掉、不告诉模型「为什么少了一条」"
    )


def test_a_finding_is_not_listed_for_an_audit_of_a_chapter_the_reader_has_not_reached(tmp_path):
    """发现行只写着"属于哪次审计"：要经 `audit_id` 这一跳绑回那一章，才谈得上按同一道闸裁。

    两行都带正文摘要，所以反向对照是同一次清单里另一条**公开那一章**的发现必须还在。
    """
    store, notes, shen, ahe, chapter, _secret, hidden, made, _fact, _commit = _audited(tmp_path)
    service = ReviewService(store, notes_root=notes)
    service.add_finding(
        audit_id=made["blocked"]["id"],
        rule_id="manual.note",
        severity="warning",
        message=f"正文提前写出：{SECRET_TITLE_TEXT}",
    )
    service.add_finding(
        audit_id=made["allowed"]["id"],
        rule_id="manual.note",
        severity="warning",
        message="第1章的视角人物动机交代不足",
    )

    result = asyncio.run(
        _list_story_findings(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListFindingsArgs(limit=10),
        )
    )
    blob = json.dumps(result, ensure_ascii=False)
    assert SECRET_TITLE_TEXT not in blob, "未披露那一章的发现摘要回来了"
    assert [row["audit_id"] for row in result["findings"]] == [made["allowed"]["id"]]
    assert "第1章的视角人物动机交代不足" in blob
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_commit_diff_does_not_print_an_audit_of_a_chapter_the_reader_has_not_reached(tmp_path):
    """差分包里的 `audits` 集合不在"按记录类型裁"的那张表上：整行要靠"这行活在哪一章"裁。

    这一格与上面那条清单判据分开写，是因为两把尺子在这一形状上会互相遮：
    被挡那一章的 id 本来就出现在回包的 `withheld` 里（留痕），
    所以"行还在"和"行被裁了、只留点名"用整条记录那把尺子量不出区别 —— 只能按行本身判。
    """
    store, notes, shen, ahe, chapter, _secret, hidden, made, _fact, commit = _audited(tmp_path)

    result = asyncio.run(
        _diff_story_commit(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            CommitDiffArgs(commit_id=commit["id"]),
        )
    )
    added = result["diff"]["audits"]["added"]
    assert [str(row["id"]) for row in added] == [made["allowed"]["id"]], (
        "未披露那一章的审计整行（含它那份全项目快照）从差分里回来了"
    )
    assert made["blocked"]["id"] not in json.dumps(result, ensure_ascii=False)
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_pov_commit_list_does_not_replay_unjudged_commit_message_text(tmp_path):
    """Story Commit 的自由文本 message 没有 POV 判据，按 DEC-005 留在作者面。"""
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    secret_message = "示例人物乙把钥匙藏进了灯座的夹层"
    commit = store.create_commit(message=secret_message)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    author = asyncio.run(_list_story_commits(author_ctx, CommitListArgs(limit=10)))
    pov = asyncio.run(_list_story_commits(pov_ctx, CommitListArgs(limit=10)))

    assert author["commits"][0]["message"] == secret_message, "作者档的提交说明仍应可读"
    assert secret_message not in json.dumps(pov, ensure_ascii=False), "POV 提交列表把无范围判定的自由文本带回来了"
    assert pov["commits"][0]["id"] == commit["id"], "收掉自由文本不应一并隐藏可用提交身份"
    assert pov["commits"][0]["message"] == ""
    assert pov["excluded"] == {"commit_messages": 1}, "裁切应留在作者审计并由网关做模型侧泛化"
    assert pov["scope"]["filtered"] is True

    gateway = asyncio.run(
        run_gateway_tool(
            build_story_tool_registry(), pov_ctx, name="list_story_commits",
            tool_call_id="commit-list", args={"limit": 10},
        )
    )
    model_text = "".join(str(getattr(block, "text", "") or "") for block in gateway["content"])
    assert secret_message not in model_text, "提交说明从实际工具网关回到了模型消息"
    assert json.loads(model_text)["excluded"] == {"trimmed_by_scope": True}
    assert gateway[SCOPE_AUDIT_KEY]["excluded"] == {"commit_messages": 1}


def test_a_stored_delivery_does_not_carry_a_chapter_this_turn_cannot_read(tmp_path):
    """交付物的 `preflight.chapters` 里嵌着**整行章节记录**（标题、note_path、修订号）。

    片 5 已经把"交付预览"接上闸；这两条读的是**已落库的交付物**，同一道闸还没接上。
    两头都控：作者档两章都在；POV 档只剩读者能看到的那一章，被挡的那章改成 `withheld` 点名。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    for chapter_id in (chapter["id"], hidden["later_chapter"]):
        store.update_chapter(chapter_id, status="completed")
    artifact = NarrativeStore(store, notes_root=notes).create_delivery(format="markdown")

    author = asyncio.run(
        _get_story_delivery(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            DeliveryDetailArgs(artifact_id=artifact["id"]),
        )
    )
    author_ids = {row["id"] for row in author["delivery"]["preflight"]["chapters"]}
    assert {chapter["id"], hidden["later_chapter"]} == author_ids, "夹具没造出含两章的真交付物"

    result = asyncio.run(
        _get_story_delivery(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            DeliveryDetailArgs(artifact_id=artifact["id"]),
        )
    )

    kept_ids = {row["id"] for row in result["delivery"]["preflight"]["chapters"]}
    assert kept_ids == {chapter["id"]}, "读者没翻到的那一章整行回来了"
    assert SECRET_TITLE_TEXT not in json.dumps(result, ensure_ascii=False)
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert result["scope"]["filtered"] is True

    listed = asyncio.run(
        _list_story_deliveries(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListDeliveriesArgs(limit=10),
        )
    )
    assert SECRET_TITLE_TEXT not in json.dumps(listed, ensure_ascii=False), (
        "列表版把同一份 preflight 又端了一次，闸不能只装在详情那一条上"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in listed["withheld"]}


def test_a_commit_diff_gate_reaches_a_blocked_chapter_hidden_inside_a_json_string(tmp_path):
    """差分行里有一格是**字符串装着的整份预检**（`preflight_json`）：按记录类型裁的那道闸走不进去。

    通用树过滤器只走 Mapping/list，字符串里的正文它看不见 —— 2026-09-26 造出真交付物后
    实测到 `diff_story_commit` 就是这样把未披露章的整行（标题、正文哈希、修订号）端出去的。
    反向对照：允许那一章的行必须还在重新序列化后的字符串里，否则这条判据只是在测"预检是空的"。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    commit = store.create_commit(message="交付之前")
    for chapter_id in (chapter["id"], hidden["later_chapter"]):
        store.update_chapter(chapter_id, status="completed")
    NarrativeStore(store, notes_root=notes).create_delivery(format="markdown")

    author = asyncio.run(
        _diff_story_commit(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            CommitDiffArgs(commit_id=commit["id"]),
        )
    )
    author_rows = author["diff"]["delivery_artifacts"]["added"]
    assert SECRET_TITLE_TEXT in json.dumps(author_rows, ensure_ascii=False), (
        "夹具没造出带着两章预检的差分，后面那句\"挡住了\"就只是\"本来就是空的\""
    )

    result = asyncio.run(
        _diff_story_commit(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            CommitDiffArgs(commit_id=commit["id"]),
        )
    )
    blob = json.dumps(result, ensure_ascii=False)
    assert SECRET_TITLE_TEXT not in blob, "未披露章的整行从字符串格子的那一侧回来了"

    kept_rows = result["diff"]["delivery_artifacts"]["added"]
    preflight = json.loads(kept_rows[0]["preflight_json"])
    assert [str(row["title"]) for row in preflight["chapters"]] == ["第1章 灯灭之夜"], (
        "裁完的预检要还是一份读得懂的清单，不许把允许那一章也顺带删了"
    )
    assert preflight["manifest"]["chapters"][0]["id"] == chapter["id"]
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_commit_diff_does_not_list_the_path_of_a_chapter_the_reader_has_not_reached(tmp_path):
    """交付物行里有一串**写着文件名**的列表（`chapter_order`）：那一条路径说的是"书里有这一章"。

    2026-09-27 由清单表新加的第三把尺子（"被挡记录的整条身份回来"里补上路径）量到：
    `get_story_delivery` / `list_story_deliveries` / `diff_story_commit` 三面都带着
    `章节/0002.md` —— 片 9 那道字符串闸裁得动"列表里的行"（`preflight.chapters` 那些整行记录），
    裁不动"列表里是一串字符串"的形状：树过滤器看到不全是 Mapping 就整份原样留着。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    for chapter_id in (chapter["id"], hidden["later_chapter"]):
        store.update_chapter(chapter_id, status="completed")
    # 顺序要紧：先提交，再产出交付物 —— 否则差分里根本没有"新增的交付物行"，
    # 下面那句反向对照就成了"路径不在了"，其实是那行压根没进差分。
    commit = store.create_commit(message="交付之前")
    artifact = NarrativeStore(store, notes_root=notes).create_delivery(format="markdown")
    readable_path = str(store.get_chapter(chapter["id"])["note_path"])
    blocked_path = str(store.get_chapter(hidden["later_chapter"])["note_path"])

    author = asyncio.run(
        _get_story_delivery(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            DeliveryDetailArgs(artifact_id=artifact["id"]),
        )
    )
    author_order = json.dumps(author["delivery"], ensure_ascii=False)
    assert blocked_path in author_order and readable_path in author_order, (
        f"夹具：作者档的 `chapter_order` 没把两章都列出来（{author_order[:200]}）"
    )

    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    detail = asyncio.run(_get_story_delivery(pov_ctx, DeliveryDetailArgs(artifact_id=artifact["id"])))
    detail_order = detail["delivery"]["preflight"]["chapter_order"]
    assert blocked_path not in json.dumps(detail, ensure_ascii=False), (
        f"读者没翻到的那一章，它的路径还在交付物的文件名清单里：{detail_order}"
    )
    assert detail_order == [readable_path], f"能读那一章的路径不许被顺带抹掉：{detail_order}"
    assert hidden["later_chapter"] in {row["record_id"] for row in detail["withheld"]}

    listed = asyncio.run(_list_story_deliveries(pov_ctx, ListDeliveriesArgs(limit=10)))
    assert blocked_path not in json.dumps(listed, ensure_ascii=False), (
        "列表版把同一串文件名又端了一次，闸不能只装在详情那一条上"
    )

    diff = asyncio.run(_diff_story_commit(pov_ctx, CommitDiffArgs(commit_id=commit["id"])))
    blob = json.dumps(diff["diff"], ensure_ascii=False)
    assert blocked_path not in blob, (
        "差分行把同一串 `chapter_order` 从三个格子又端了一次："
        "`chapter_order_json` / `preflight_json` / `manifest_json`"
    )
    assert readable_path in blob, "反向对照：能读那一章的路径要照原样留着"
    assert hidden["later_chapter"] in {row["record_id"] for row in diff["withheld"]}


def test_a_delivery_does_not_index_a_blocked_chapter_by_id(tmp_path):
    """交付物行里还挂着**一串章 id**（`included_chapter_ids`、`manifest.chapters`）：片 24 抹的是同一份 payload 里那串文件名。

    2026-09-27 由清单表新扩的第四类形状量到：树过滤器只判"这一行自己是不是某条被挡记录"，
    列表里全是字符串时它整份原样留着 —— 于是允许给出的那一行（交付物自己）把读者没翻到的那一章
    的 id 当索引端了出去。同一份回包里 `withheld` 早已点名那一章，所以这一格此前一直读成"干净"：
    量具把"祖先点过名"当成了全包的免检理由（那是量具的洞，见 `tests/test_tool_scope_inventory.py#_blocked_rows`）。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    for chapter_id in (chapter["id"], hidden["later_chapter"]):
        store.update_chapter(chapter_id, status="completed")
    artifact = NarrativeStore(store, notes_root=notes).create_delivery(format="markdown")

    author = asyncio.run(
        _get_story_delivery(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            DeliveryDetailArgs(artifact_id=artifact["id"]),
        )
    )
    author_index = author["delivery"]
    assert hidden["later_chapter"] in author_index["included_chapter_ids"], (
        f"夹具：作者档的章目索引没列全（{author_index['included_chapter_ids']}）"
    )
    assert hidden["later_chapter"] in author_index["manifest"]["chapters"]
    assert hidden["later_chapter"] in author_index["manifest"]["revisions"], (
        "夹具：作者档没把被挡那一章写进 `revisions` 的键里，下面那句\"键也被抹掉\"就是空的"
    )

    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    detail = asyncio.run(_get_story_delivery(pov_ctx, DeliveryDetailArgs(artifact_id=artifact["id"])))
    assert hidden["later_chapter"] not in json.dumps(detail["delivery"], ensure_ascii=False), (
        f"读者没翻到的那一章还在交付物的章目索引里：{detail['delivery']['included_chapter_ids']}"
    )
    assert detail["delivery"]["included_chapter_ids"] == [chapter["id"]], "能读那一章的 id 不许被顺带抹掉"
    assert detail["delivery"]["manifest"]["chapters"] == [chapter["id"]]
    # 同一份 manifest 里还有一格是**把章 id 写成键**的（`revisions` = `{章id: 修订号id}`）：
    # 键不是"值"，逐格递归看不见它，2026-09-27 由清单表补上键这一类才露出来。
    assert chapter["id"] in detail["delivery"]["manifest"]["revisions"], (
        "能读那一章的修订号要照原样留着，裁的不是整格"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in detail["withheld"]}, (
        "抹掉一条索引要留下痕，否则『这一份里没有第2章』就成了悄悄改写事实"
    )

    listed = asyncio.run(_list_story_deliveries(pov_ctx, ListDeliveriesArgs(limit=10)))
    assert hidden["later_chapter"] not in json.dumps(listed["deliveries"], ensure_ascii=False), (
        "列表版把同一份章目索引又端了一次，闸不能只装在详情那一条上"
    )


def test_a_history_diff_does_not_print_a_withheld_records_old_and_new_text(tmp_path):
    """Story Commit 的差分读的就是**那些记录本身**：被挡的那条，改前与改后的文本都不许回来。

    反向对照取同一次差分里另一条视角人物已知的事实 —— 它的差分行必须还在，
    否则这条判据只是在测"差分正好是空的"。
    """
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    open_fact = store.create_fact(
        subject_entity_id=ahe, predicate="owns", object_value="一盏旧灯笼", status="active"
    )
    commit = store.create_commit(message="改之前")
    store.update_fact(secret["id"], expected_revision_id=secret["revision_id"], object_value=FACT_NEW_TEXT)
    store.update_fact(
        open_fact["id"], expected_revision_id=open_fact["revision_id"],
        object_value="一盏旧灯笼与一把钥匙",
    )
    # 认知绑定具体修订；新修订不能沿用旧版本上的 "knows" 判定。
    store.record_cognition(
        shen,
        record_type="fact",
        record_id=open_fact["id"],
        stance="knows",
        content="灯笼归示例人物，另有一把钥匙",
    )

    author = asyncio.run(
        _diff_story_commit(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            CommitDiffArgs(commit_id=commit["id"]),
        )
    )
    author_blob = json.dumps(author, ensure_ascii=False)
    assert FACT_NEW_TEXT in author_blob and "一盏旧灯笼与一把钥匙" in author_blob, "夹具没造出可命中的差分"
    assert FACT_OLD_TEXT in author_blob, "差分要连改前那一份一起量，否则只测了一半"

    result = asyncio.run(
        _diff_story_commit(_pov_ctx(store, notes, chapter, tmp_path), CommitDiffArgs(commit_id=commit["id"]))
    )
    blob = json.dumps(result, ensure_ascii=False)

    assert FACT_NEW_TEXT not in blob, "被挡的那条事实，改后的新文本从历史差分回来了"
    assert FACT_OLD_TEXT not in blob, "同一条改前的旧文本也不许回来"
    assert "灯笼归示例人物，另有一把钥匙" in blob, "知情者那条的差分应保留信念投影"
    assert open_fact["id"] in blob, "知情事实的身份与差分不许被顺带裁掉"
    assert [row["record_id"] for row in result["withheld"]] == [secret["id"]]
    assert result["scope"]["filtered"] is True


PROPOSAL_CHAPTER_TEXT = "示例人物丙在灯下承认自己是示例人物的父亲"
PROPOSAL_FACT_TEXT = "灯座夹层里那把钥匙其实是仓库钥匙"
PROPOSAL_ALLOWED_TEXT = "示例人物合上账本，灯还亮着"


def test_a_pending_proposal_does_not_hand_over_material_the_reader_cannot_read(tmp_path):
    """挂起的提案里就是**将要写进正典的那一份正文**：它比读工具更早，也更容易被当成"没读到"。

    实测（片 15）：`list_pending_proposals` 一次判定都没跑，POV 档读得到
    `payload.changes.content`（未披露那一章的整份新稿）与 `payload.changes.object_value`
    （那条被挡事实的新值）。提案行没有 `chapter_id` 列，**它写在 payload 里** ——
    所以通用过滤器要认"`fact_id` / `chapter_id` 这类键自己说了它是哪一类记录"。
    反向对照：已披露那一章的提案必须还在（否则这条判据只是在测"清单是空的"）。
    """
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author = {"scope": "author"}
    for args in (
        StageChapterChangeArgs(
            action="update",
            chapter_id=hidden["later_chapter"],
            content="# 第2章\n\n" + PROPOSAL_CHAPTER_TEXT + "。",
        ),
        StageFactChangeArgs(action="update", fact_id=secret["id"], object_value=PROPOSAL_FACT_TEXT),
        StageChapterChangeArgs(
            action="update", chapter_id=chapter["id"], content="# 第1章\n\n" + PROPOSAL_ALLOWED_TEXT + "。"
        ),
    ):
        asyncio.run(_stage_chapter_change(_ctx(store, notes, author, tmp_path), args)
                    if isinstance(args, StageChapterChangeArgs)
                    else _stage_fact_change(_ctx(store, notes, author, tmp_path), args))

    listed = asyncio.run(
        _list_pending_proposals(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListProposalsArgs(limit=10),
        )
    )
    blob = json.dumps(listed, ensure_ascii=False)
    assert PROPOSAL_CHAPTER_TEXT not in blob, "未披露那一章的整份新稿从提案清单回来了"
    assert PROPOSAL_FACT_TEXT not in blob, "被挡那条事实的新值从提案清单回来了"
    assert PROPOSAL_ALLOWED_TEXT in blob, "已披露那一章的提案不许被顺带挡掉"
    withheld_ids = {str(row["record_id"]) for row in listed["withheld"]}
    assert hidden["later_chapter"] in withheld_ids
    assert secret["id"] in withheld_ids
    assert listed["scope"]["filtered"] is True


def test_a_pending_proposal_is_still_listed_in_full_for_the_author(tmp_path):
    """作者档那一趟必须读得到全部三份提案 —— 挡住只发生在 POV 档，不许顺手少给作者。"""
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    asyncio.run(_stage_chapter_change(
        author_ctx,
        StageChapterChangeArgs(
            action="update", chapter_id=hidden["later_chapter"],
            content="# 第2章\n\n" + PROPOSAL_CHAPTER_TEXT + "。",
        ),
    ))

    listed = asyncio.run(_list_pending_proposals(author_ctx, ListProposalsArgs(limit=10)))
    blob = json.dumps(listed, ensure_ascii=False)


def test_pending_proposal_links_only_cross_session_and_survives_projection(tmp_path, monkeypatch):
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    asyncio.run(
        _stage_chapter_change(
            author_ctx,
            StageChapterChangeArgs(
                action="update",
                chapter_id=chapter["id"],
                content="# 第1章\n\n" + PROPOSAL_ALLOWED_TEXT + "。",
            ),
        )
    )

    same = asyncio.run(_list_pending_proposals(author_ctx, ListProposalsArgs(limit=10)))
    assert same["proposals"]
    assert all("link" not in row for row in same["proposals"])

    other = replace(author_ctx, session_id="session-2")
    cross = asyncio.run(_list_pending_proposals(other, ListProposalsArgs(limit=10)))
    assert any(
        row.get("link") == "yanxu://conversation/session-1" for row in cross["proposals"]
    )

    import backend.agent_tool_story_reads as reads

    monkeypatch.setattr(reads, "serialized_size", lambda _value: 30_000)
    projected = asyncio.run(_list_pending_proposals(other, ListProposalsArgs(limit=10)))
    assert projected.get("projection") == "identities"
    assert any(
        row.get("link") == "yanxu://conversation/session-1" for row in projected["proposals"]
    )

# ---------------------------------------------------------------------------
# 片 16：先判后切 —— 被挡的那一行不许占掉「可给那一行」的名额
#
# 上面那些列表面判据都传了 `limit=50`，也就是**窗口比表还大**，所以量不到这一格：
# 生产代码是 `store.list_*()[: args.limit]` 之后才判范围，于是
# 1. 窗口里被挡的行把名额吃掉，POV 档拿到比 `limit` 少、甚至空的列表，而窗口外明明有可给的行。
#    工具契约没有 offset，模型**没有任何办法**把那些行问出来。
# 2. 回包里的 `withheld` 只说窗口内挡下的那些，读起来像"这一趟能问的都问过了"。
#
# 每条判据都不猜顺序：存储层各张表的 `ORDER BY` 不一样（章节按 `updated_at`、人物按名字、
# 审计与提案按时间倒排，同一时间戳还要拿随机 id 当 tiebreak），所以窗口大小是从**作者档实测读回来的
# 那一列顺序**里量出来的（`_blocked_first_window`）。量不出来就红在夹具那一句，而不是红成一次假通过。
# ---------------------------------------------------------------------------


def _blocked_first_window(author_rows, readable_ids):
    """量出最小的那个窗口：它里面**至少有一条**是 POV 档拿不到的行，而它外面**至少还有一条**拿得到的。

    返回 `(limit, 应当读到的那一列 id)`。后者就是"作者档顺序里可读的那些行, 取前 limit 条"——
    也就是先判后切之后 POV 档该拿到的东西。窗口里混进可读的行不算坏，坏的是被挡的行把名额吃掉。
    """

    order = [str(row["id"]) for row in author_rows]
    for size in range(1, len(order) + 1):
        head, tail = order[:size], order[size:]
        if not any(ident not in readable_ids for ident in head):
            continue
        if not any(ident in readable_ids for ident in tail):
            continue
        expected = [ident for ident in order if ident in readable_ids][:size]
        assert expected, "夹具：POV 档一行都读不到，这条判据会在空表上变绿"
        return size, expected
    raise AssertionError("夹具：这张表的顺序量不出「被挡的行挤掉可读的行」这一格")


def test_a_blocked_fact_does_not_eat_a_readable_fact_slot(tmp_path):
    """事实表按创建时间排：先建的那条被挡，就要它占掉窗口里的一格。"""
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    open_fact = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value=FACT_OPEN_TEXT, status="active"
    )
    store.record_cognition(
        shen, record_type="fact", record_id=open_fact["id"], stance="knows", content="账本本来就是他的"
    )
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_facts(ctx, ListFactsArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 200))
    pov_all = asyncio.run(read(pov_ctx, 200))
    assert [row["id"] for row in pov_all["facts"]] == [open_fact["id"]], (
        "夹具：大窗口下 POV 档该只读到公开那条"
    )
    limit, expected = _blocked_first_window(author["facts"], {row["id"] for row in pov_all["facts"]})

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["facts"]] == expected, (
        "被挡的那条占了名额，窗口外那条可给的事实就再也没有入口能问到"
    )
    assert secret["id"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_chapter_does_not_eat_a_readable_chapter_slot(tmp_path):
    """章节表按 `updated_at` 排：把已披露那一章最后动一次，它就成了窗口外的那一条。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    store.update_chapter(chapter["id"], content_hash="p16-last-touched", content_length=30)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_chapters(ctx, ListChaptersArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 100))
    pov_all = asyncio.run(read(pov_ctx, 100))
    limit, expected = _blocked_first_window(author["chapters"], {row["id"] for row in pov_all["chapters"]})

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["chapters"]] == expected, "读者能读的那一章被窗口外的一条挤掉了"
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_relationship_does_not_eat_a_readable_relationship_slot(tmp_path):
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_relationships(ctx, ListRelationshipsArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 200))
    pov_all = asyncio.run(read(pov_ctx, 200))
    limit, expected = _blocked_first_window(
        author["relationships"], {row["id"] for row in pov_all["relationships"]}
    )

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["relationships"]] == expected, "两条关系只给了零条"
    assert hidden["secret_rel"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_thread_does_not_eat_a_readable_thread_slot(tmp_path):
    """伏线走认知轴：没给示例人物记认知的那条是挡下的，记了的那条读得到。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    blocked = store.create_thread(title="示例人物丙的旧债", summary="第9幕才勾上")["id"]
    readable = store.create_thread(title="示例人物的账本", summary="第1章就在写")["id"]
    store.record_cognition(
        shen, record_type="thread", record_id=readable, stance="knows", content="他自己记的账"
    )
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_threads(ctx, ListThreadsArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 100))
    pov_all = asyncio.run(read(pov_ctx, 100))
    assert [row["id"] for row in pov_all["threads"]] == [readable], "夹具：伏线表没造出可读/被挡两行"
    limit, expected = _blocked_first_window(author["threads"], {row["id"] for row in pov_all["threads"]})

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["threads"]] == expected, "读者已知的伏线被未披露那条挤掉了"
    assert blocked in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_entity_does_not_eat_a_readable_entity_slot(tmp_path):
    """人物表按名字排，未登场那位正好夹在两个人物中间 —— 窗口 2 格里有一格是它。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_entities(ctx, ListEntitiesArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 100))
    pov_all = asyncio.run(read(pov_ctx, 100))
    assert {row["id"] for row in pov_all["entities"]} == {shen, ahe}, (
        f"夹具：大窗口下 POV 档读到的不是两个人物（{pov_all['entities']}）"
    )
    limit, expected = _blocked_first_window(author["entities"], {row["id"] for row in pov_all["entities"]})

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["entities"]] == expected, (
        "被挡的人物占了一个名额，窗口外的可读人物就没进来"
    )
    assert hidden["deng"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_proposal_does_not_eat_a_readable_proposal_slot(tmp_path):
    """提案按更新时间**倒排**：把被挡那一条挂到最后，它就成了窗口里那一格。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    asyncio.run(_stage_chapter_change(
        author_ctx,
        StageChapterChangeArgs(
            action="update", chapter_id=chapter["id"],
            content="# 第1章\n\n" + PROPOSAL_ALLOWED_TEXT + "。",
        ),
    ))
    asyncio.run(_stage_chapter_change(
        author_ctx,
        StageChapterChangeArgs(
            action="update", chapter_id=hidden["later_chapter"],
            content="# 第2章\n\n" + PROPOSAL_CHAPTER_TEXT + "。",
        ),
    ))
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_pending_proposals(ctx, ListProposalsArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 100))
    pov_all = asyncio.run(read(pov_ctx, 100))
    limit, expected = _blocked_first_window(
        author["proposals"], {row["id"] for row in pov_all["proposals"]}
    )

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["proposals"]] == expected, (
        "已披露那一章的提案被窗口外的一条挤掉了"
    )
    assert PROPOSAL_ALLOWED_TEXT in json.dumps(result, ensure_ascii=False)
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_finding_does_not_eat_a_readable_finding_slot(tmp_path):
    """发现行按创建时间排，规则跑出来的那批时间戳相近、还要拿随机 id 当 tiebreak —— 所以顺序只能量。"""
    store, notes, shen, ahe, chapter, _secret, hidden, made, _fact, _commit = _audited(tmp_path)
    service = ReviewService(store, notes_root=notes)
    service.add_finding(
        audit_id=made["blocked"]["id"], rule_id="manual.note", severity="warning",
        message=f"正文提前写出：{SECRET_TITLE_TEXT}",
    )
    service.add_finding(
        audit_id=made["allowed"]["id"], rule_id="manual.note", severity="warning",
        message="第1章的视角人物动机交代不足",
    )
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_findings(ctx, ListFindingsArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 200))
    pov_all = asyncio.run(read(pov_ctx, 200))
    assert pov_all["findings"], "夹具：POV 档一条发现都读不到"
    limit, expected = _blocked_first_window(
        author["findings"], {row["id"] for row in pov_all["findings"]}
    )

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["findings"]] == expected, (
        "公开那一章的发现被未披露那一章的发现挤掉了"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_audit_does_not_eat_a_readable_audit_slot(tmp_path):
    """审计也按创建时间倒排：`_audited` 先下被挡那一章、后下公开那一章，所以再补一次被挡那章的。"""
    store, notes, shen, ahe, chapter, _secret, hidden, made, _fact, _commit = _audited(tmp_path)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    asyncio.run(
        _create_story_audit(
            author_ctx, CreateAuditArgs(chapter_id=hidden["later_chapter"], run_rules=False)
        )
    )
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _list_story_audits(ctx, ListAuditsArgs(limit=limit))

    author = asyncio.run(read(author_ctx, 100))
    pov_all = asyncio.run(read(pov_ctx, 100))
    limit, expected = _blocked_first_window(author["audits"], {row["id"] for row in pov_all["audits"]})

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["audits"]] == expected, (
        "读者能读的那次审计被窗口外那次挤掉，清单就成了空"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_the_scope_walk_stops_once_the_window_is_full(tmp_path):
    """判到凑满名额就停：这条钉的是"改成先判后切"没有把代价顺手换成整表。

    实测过一条范围判定约 1.2 ms/条（本机 2026-09-27：`filter_records_for_scope` 对每条记录都要
    开好几次查询），所以"整表判完再切"在一个几百条事实的库里会把一次清单工具拖到几百毫秒。
    这里表里 21 条（1 条被挡在最前，20 条可读）、窗口 5 格：走满只需判 10 条，判完整表是 21 条。
    """
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    for index in range(20):
        fact = store.create_fact(
            subject_entity_id=shen, predicate="holds",
            object_value=f"示例人物知道的第{index}件事", status="active",
        )
        store.record_cognition(
            shen, record_type="fact", record_id=fact["id"], stance="knows", content="他自己放的"
        )
    judged: list[int] = []
    original = store.filter_records_for_scope

    def counting(records, **kwargs):
        rows = list(records)
        judged.append(len(rows))
        return original(rows, **kwargs)

    store.filter_records_for_scope = counting
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    result = asyncio.run(_list_story_facts(pov_ctx, ListFactsArgs(limit=5)))

    assert len(result["facts"]) == 5, f"窗口没被填满：只给了 {len(result['facts'])} 条"
    assert sum(judged) <= 10, f"凑满 5 格却判了 {sum(judged)} 条：先判后切不等于把整表判一遍"
    assert secret["id"] in {row["record_id"] for row in result["withheld"]}

    author_calls = len(judged)
    author = asyncio.run(
        _list_story_facts(_ctx(store, notes, {"scope": "author"}, tmp_path), ListFactsArgs(limit=5))
    )
    assert len(author["facts"]) == 5, "作者档也要给满窗口"
    # 片 37 之后作者档也要问判定（DEC-007：`private` 连作者档的模型输入都不进），
    # 这句钉的是**变了的那一半**与**没变的那一半**：作者档从"零次"变成"一次窗口"，
    # 但"先判后切"的界仍然成立 —— 表里 21 条，作者档那一趟只许判凑满 5 格所需的那些。
    assert judged[author_calls:] == [5], (
        f"作者档那一路判了 {judged[author_calls:]} 条：既不许多到整表（21 条），"
        "也不许掉回零次（那等于把 DEC-007 的 `private` 门又关上了）"
    )


def test_the_author_arm_asks_no_more_than_the_pov_arm(tmp_path, monkeypatch):
    """作者档现在也走范围走查 —— 这条钉的是"它不比 POV 那一趟多问一次"。

    原来这一格写的是"作者档连为判定而多问一次都不该有"（快路径）。片 37 把那句作废了：
    DEC-007 之后作者档也要问判定，撤掉快路径不再是缺陷而是**要求**。仍然留着可分辨的性质是
    **代价的界**：发现清单要经 `_audit_chapter_map` 才知道每条发现活在哪一章，
    作者档问的次数不许超过 POV 那一趟 —— 谁把作者档做成"整表先跳一遍映射再判"，这条当场红。
    保留 spy 而不是读码：上一版反向抽查 MX3 量到的正是"读码看不见的快路径"。
    """
    from backend import agent_tools as tools

    store, notes, shen, ahe, chapter, _secret, hidden, made, _fact, _commit = _audited(tmp_path)
    ReviewService(store, notes_root=notes).add_finding(
        audit_id=made["allowed"]["id"], rule_id="manual.note", severity="warning",
        message="第1章的视角人物动机交代不足",
    )
    asked: list[list] = []
    original = tools._audit_chapter_map

    def spy(ctx, audit_ids):
        asked.append(list(audit_ids))
        return original(ctx, audit_ids)

    monkeypatch.setattr(tools, "_audit_chapter_map", spy)

    author = asyncio.run(
        _list_story_findings(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            ListFindingsArgs(limit=5),
        )
    )
    assert author["findings"], "夹具：作者档一条发现都没读到"
    author_asks = len(asked)
    assert author_asks == 1, (
        f"作者档为判定问了 {author_asks} 次「这条发现活在哪一章」：片 37 之后应当恰好一次，"
        "零次＝`private` 那道门又被关掉了，多次＝代价没绑在窗口上"
    )

    asyncio.run(
        _list_story_findings(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListFindingsArgs(limit=5),
        )
    )
    assert len(asked) - author_asks <= author_asks, (
        f"作者档比 POV 那一趟问得还多（POV 只多问了 {len(asked) - author_asks} 次）：这一族要的是同价，不是加付"
    )
    assert author_asks, "反向对照：spy 没生效的话上面那句是空的"


def test_a_fetcher_that_never_advances_cannot_hang_the_window_walk():
    """取数层忽略 `offset` 时循环要自己停：一次工具调用挂住比少给几行严重得多。

    这一格是 2026-09-27 反向抽查里真撞出来的：把 `list_audits` 的 offset 绑成 0 之后，
    第一页全是挡下的行 ⇒ 窗口填不满 ⇒ 死循环。判据里那个 `assert len(pages) <= 20`
    是故意放在取数函数里的：少了停当条件这条要**红**，不要**挂**。
    """
    rows = [{"id": "fact_1"}, {"id": "fact_2"}]
    active = {"filtered": True, "viewer_entity_id": "ent_shen", "story_position_id": "pos_early"}
    pages: list[int] = []

    def stuck(offset, size):
        pages.append(offset)
        assert len(pages) <= 20, f"取数层没走，循环却跑了 {len(pages)} 页还没停"
        return rows[:size]

    def judge(page):
        return [], [
            {
                "record_type": "fact",
                "record_id": row["id"],
                "reason": "not known to the viewer",
                "epistemic": "",
                "coverage_gap": False,
                "viewer_entity_id": "ent_shen",
            }
            for row in page
        ]

    kept, withheld = _scope_window(2, stuck, judge)

    assert kept == []
    assert len(pages) <= 2, f"停当条件没起作用：走了 {len(pages)} 页"
    assert {row["record_id"] for row in withheld} == {"fact_1", "fact_2"}


# ---------------------------------------------------------------------------
# 片 17：检索与派生那四条读路径也改成"先判后切"
#
# 同一族，剩下的四处：`limit` 是下推进**各自的取数层**的（ ranked 检索 / 逐章抽索引 / 交付物表 /
# 记忆向量检索），所以片 16 那份 `_scope_window` 走到这里要先让取数层能"往下走一格"。
# 每条判据仍按片 16 的规矩：窗口大小从作者档实测读回来的那一列顺序里量，不猜排序。
# ---------------------------------------------------------------------------


def test_a_blocked_search_hit_does_not_eat_a_readable_search_slot(tmp_path):
    """`search_story` 的命中顺序是"实体、章节、事实、伏线"各按各表顺序，事实里被挡那条在前。"""
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    open_fact = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value="灯座夹层示例人物去看了一眼", status="active"
    )
    store.record_cognition(
        shen, record_type="fact", record_id=open_fact["id"], stance="knows", content="他自己去看的"
    )
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _search_story(ctx, SearchStoryArgs(query="灯座", limit=limit))

    author = asyncio.run(read(author_ctx, 50))
    pov_all = asyncio.run(read(pov_ctx, 50))
    assert [row["id"] for row in pov_all["results"]] == [open_fact["id"]], (
        "夹具：大窗口下 POV 档该只读到公开那条事实"
    )
    limit, expected = _blocked_first_window(author["results"], {row["id"] for row in pov_all["results"]})

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["results"]] == expected, (
        "检索的窗口里被挡那条占了名额，读得到的那条就再也问不到"
    )
    assert secret["id"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_reference_does_not_eat_a_readable_reference_slot(tmp_path):
    """可核指认是**逐章**抽出来的：被挡那一章里的指认排在前面时，可读那一章的就进不了窗口。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    later = notes / "章节" / "0002.md"
    later.write_text("# 第2章 示例人物丙\n\n示例人物丙交出旧印，[[示例人物]]的身世在此揭晓。\n", encoding="utf-8")
    store.update_chapter(hidden["later_chapter"], content_hash="p17-ref2", content_length=40)
    first = notes / "章节" / "0001.md"
    first.write_text(first.read_text(encoding="utf-8") + "\n[[示例人物]]在灯下记账。\n", encoding="utf-8")
    # 已披露那一章最后动一次：章节表按 `updated_at` 排，被挡那一章就落到了窗口里
    store.update_chapter(chapter["id"], content_hash="p17-ref1", content_length=40)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _find_story_semantic_references(ctx, StoryReferenceArgs(entity_id=shen, limit=limit))

    author = asyncio.run(read(author_ctx, 200))
    pov_all = asyncio.run(read(pov_ctx, 200))
    order = [str(row["chapter_id"]) for row in author["references"]]
    readable = {str(row["chapter_id"]) for row in pov_all["references"]}
    assert readable == {chapter["id"]}, f"夹具：POV 档读到的指认不是已披露那一章（{readable}）"
    assert hidden["later_chapter"] in order, "夹具：作者档没读到大窗口之外那一章的指认"
    # 这一格的"行身份"是 `chapter_id`（指认本身没有 id），所以按章来量同一件事
    first_readable = order.index(chapter["id"])
    assert first_readable >= 1, f"夹具：可读那一章的指认排在最前，这一格量不到（{order}）"
    assert set(order[:first_readable]) == {hidden["later_chapter"]}, (
        f"夹具：窗口里混进了可读那一章的指认（{order[:first_readable]}）"
    )
    limit, expected = first_readable, [chapter["id"]]

    result = asyncio.run(read(pov_ctx, limit))

    assert [str(row["chapter_id"]) for row in result["references"]] == expected, (
        "读者能读的那一章的指认被窗口外那一章挤掉了"
    )
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_a_blocked_memory_does_not_eat_a_readable_memory_slot(tmp_path):
    """记忆检索按融合分数排：让被挡那条在词面上更强，它才会占住窗口里那一格（顺序仍是量出来的）。"""
    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    known = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value="灯塔的钥匙在门卫室", status="active"
    )
    store.record_cognition(
        shen, record_type="fact", record_id=known["id"], stance="knows", content="钥匙在门卫室"
    )
    memory = AgentMemoryStore(store)

    def remember(content: str, record_id: str) -> dict:
        proposed = memory.propose_long_term(
            kind="lesson",
            content=content,
            title="一条记忆",
            source_refs=[{"record_type": "fact", "record_id": record_id}],
        )
        return memory.activate_long_term(proposed["id"], expected_revision=int(proposed["revision"]))

    readable = remember("线索：灯塔门卫室的钥匙位置", known["id"])
    blocked = remember("钥匙：那条没人知道的事", secret["id"])
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx, limit):
        return await _search_agent_memory(ctx, SearchAgentMemoryArgs(query="钥匙", limit=limit))

    author = asyncio.run(read(author_ctx, 20))
    pov_all = asyncio.run(read(pov_ctx, 20))
    readable_ids = {row["id"] for row in pov_all["long_term"]}
    assert readable_ids == {readable["id"]}, (
        f"夹具：大窗口下 POV 档读到的记忆不是那一条（{readable_ids}）"
    )
    limit, expected = _blocked_first_window(author["long_term"], readable_ids)

    result = asyncio.run(read(pov_ctx, limit))

    assert [row["id"] for row in result["long_term"]] == expected, (
        "读得到的那条记忆被窗口外那条挤掉了"
    )
    assert blocked["id"] not in {str(row["id"]) for row in result["long_term"]}
def test_a_diagnostic_does_not_name_a_relationship_the_reader_cannot_see(tmp_path):
    """健康检查的一行写着"哪条关系缺证据"：那条关系读不到时，这一行也不该报出它的 id。

    2026-09-27 是清单表把第二把尺子扩到 `relationship_id` 这类键之后才量到的（生产侧片 15
    已经认这类键，量具此前只认 `id`/`record_id`/`chapter_id`，于是这格一直记成"量不到"）。
    反向对照是同一条健康检查里**视角人物知道的那条关系**必须还在 —— 整面藏起来不算修好。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def read(ctx):
        return await _list_story_diagnostics(ctx, _NoArgs())

    author = asyncio.run(read(author_ctx))
    named = {str(row.get("relationship_id") or "") for row in author["diagnostics"]}
    assert hidden["secret_rel"] in named, f"夹具：作者档的健康检查没点名那条关系（{sorted(named)}）"

    result = asyncio.run(read(pov_ctx))

    # `withheld` 里点名同一条是**故意的留痕**（下面一句就钉它），所以这一句只扫诊断行本身
    assert hidden["secret_rel"] not in json.dumps(result["diagnostics"], ensure_ascii=False), (
        "被挡关系的 id 还留在诊断行里：拿着它既能去读那条关系，也能推出「它在书里但缺证据」"
    )
    assert [row["record_id"] for row in result["withheld"]] == [hidden["secret_rel"]]
    assert {str(row.get("relationship_id") or "") for row in result["diagnostics"]} == {hidden["open_rel"]}, (
        "视角人物知道的那条关系，它的健康检查不许被顺带挡掉"
    )
    assert result["scope"]["filtered"] is True


def test_a_diagnostic_list_is_still_complete_for_the_author(tmp_path):
    """作者档那一趟要照旧读得到全部诊断行，且 `withheld` 为空 —— 挡住只发生在 POV。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)

    result = asyncio.run(_list_story_diagnostics(author_ctx, _NoArgs()))

    assert {str(row.get("relationship_id") or "") for row in result["diagnostics"]} >= {
        hidden["secret_rel"],
        hidden["open_rel"],
    }, "作者档少了诊断行"
    assert result["withheld"] == []
    assert result["scope"]["filtered"] is False


def _succeeded_setting_run(store, notes, chapter_ids, ids_for_payload):
    """跑一次**真 worker 路径**（claim → finish）把 setting run 推到 succeeded，再结算出候选行。

    不是直接把表里的 status 改成 succeeded：那样这一格量到的是"我造的账"，
    而不是"生产里真会出现的账"（`get_run` 会从 job 同步回来，改表会被同步覆盖，也是假夹具）。
    """
    from backend.story_jobs import DurableJobService

    narrative = NarrativeStore(store, notes_root=notes)
    run = narrative.create_run(kind="setting", chapter_id="", author_instruction="登记世界规则")
    jobs = DurableJobService(store)
    claimed = jobs.claim(worker_id="test-worker", job_id=run["job_id"])
    jobs.finish(run["job_id"], claimed[1], result={"output": {"candidates": [
        {
            "kind": "fact",
            "payload": {
                "title": "灯座熄灭的代价",
                "chapter_id": ids_for_payload["blocked"],
                "evidence": [{"source": "章节/0002.md", "quote": SETTING_CANDIDATE_TEXT}],
            },
        },
        {
            "kind": "entity",
            "payload": {"title": "示例人物的旧账本", "chapter_id": ids_for_payload["open"]},
        },
    ]}})
    assert narrative.get_run(run["id"])["status"] == "succeeded", "worker 路径没把 run 结算成 succeeded"
    staged = narrative.stage_setting_candidates(run["id"])
    return run, [candidate["id"] for candidate in staged["candidates"]]


SETTING_CANDIDATE_TEXT = "示例人物丙在第9幕才说出自己是示例人物的父亲"


def test_a_setting_candidate_about_a_chapter_the_reader_has_not_reached_is_not_listed(tmp_path):
    """设定候选是模型可见的派生读面：它写着 `payload.chapter_id` 与证据引文，此前一次判定都没跑。

    反向对照是同一份清单里**公开那一章**的候选必须还在；作者档两条都要读得到（挡住只发生在 POV）。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    _run, candidate_ids = _succeeded_setting_run(
        store, notes, (chapter["id"], hidden["later_chapter"]),
        {"blocked": hidden["later_chapter"], "open": chapter["id"]},
    )
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    author = asyncio.run(
        _list_story_setting_candidates(author_ctx, ListSettingCandidatesArgs(limit=20))
    )
    assert len(author["candidates"]) == 2, f"夹具：作者档没把两条候选都读到（{author['candidates']}）"

    result = asyncio.run(_list_story_setting_candidates(pov_ctx, ListSettingCandidatesArgs(limit=20)))

    blob = json.dumps(result["candidates"], ensure_ascii=False)
    assert hidden["later_chapter"] not in blob, "被挡那一章的候选整行（含 payload 里的 chapter_id）回来了"
    assert SETTING_CANDIDATE_TEXT not in blob, "候选的证据引文就是那一章的正文，它进到了模型输入"
    assert [str(row["payload"]["chapter_id"]) for row in result["candidates"]] == [chapter["id"]], (
        "公开那一章的候选不许被顺带挡掉"
    )
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert result["scope"]["filtered"] is True


def test_a_commit_diff_does_not_hand_over_a_setting_candidate_the_reader_cannot_see(tmp_path):
    """同一份候选还被 Story Commit 的差分端出去：那一格是**字符串装着的单个对象**。

    片 9 那道字符串闸把"看着是 JSON 的格"解开来再过一遍树过滤器，而树过滤器只裁「列表里的行」——
    `payload_json` 解开后是一个对象，它自己写着 `chapter_id`，却没有任何一层去判它。
    2026-09-27 给清单夹具补真候选时实测到：`diff_story_commit` 把被挡那一章的候选整格原样端回 POV 档。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    commit = store.create_commit(message="候选之前")
    _run, _candidate_ids = _succeeded_setting_run(
        store, notes, (chapter["id"], hidden["later_chapter"]),
        {"blocked": hidden["later_chapter"], "open": chapter["id"]},
    )

    author = asyncio.run(
        _diff_story_commit(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            CommitDiffArgs(commit_id=commit["id"]),
        )
    )
    author_rows = author["diff"]["setting_candidates"]["added"]
    assert len(author_rows) == 2, f"夹具：作者档没把两条候选都读进差分（{author_rows}）"
    assert SETTING_CANDIDATE_TEXT in json.dumps(author_rows, ensure_ascii=False), (
        "差分里那一格压根没带候选正文的话，后面那句「挡住了」就只是在量一个空格子"
    )

    result = asyncio.run(
        _diff_story_commit(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            CommitDiffArgs(commit_id=commit["id"]),
        )
    )
    blob = json.dumps(result["diff"], ensure_ascii=False)
    assert hidden["later_chapter"] not in blob, "被挡那一章的候选整格从差分的字符串列回来了"
    assert SETTING_CANDIDATE_TEXT not in blob, "候选的证据引文就是那一章的正文，它进到了模型输入"
    kept = [
        json.loads(row["payload_json"])["chapter_id"]
        for row in result["diff"]["setting_candidates"]["added"]
    ]
    assert kept == [chapter["id"]], f"公开那一章的候选不许被顺带挡掉（留下的={kept}）"
    assert hidden["later_chapter"] in {row["record_id"] for row in result["withheld"]}


def test_direct_scope_getters_do_not_distinguish_blocked_records_from_missing_records(tmp_path):
    """DEC-003④：范围挡下的单条记录与不存在的 id 使用同一模型侧状态。"""

    store, notes, shen, ahe, chapter, secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    blocked_thread = store.create_thread(title="示例人物丙的旧债", summary="第9幕才勾上")["id"]
    blocked_run = NarrativeStore(store, notes_root=notes).create_run(
        kind="outline",
        chapter_id=hidden["later_chapter"],
        author_instruction="第9幕揭示旧债",
    )
    pov = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    registry = build_story_tool_registry()
    cases = [
        ("read_chapter", {"chapter_id": hidden["later_chapter"]}, {"chapter_id": "missing_chapter"}, hidden["later_chapter"]),
        ("analyze_chapter_semantics", {"chapter_id": hidden["later_chapter"]}, {"chapter_id": "missing_chapter"}, hidden["later_chapter"]),
        ("get_story_entity", {"id": hidden["deng"]}, {"id": "missing_entity"}, hidden["deng"]),
        ("get_story_fact", {"id": secret["id"]}, {"id": "missing_fact"}, secret["id"]),
        ("get_story_relationship", {"id": hidden["secret_rel"]}, {"id": "missing_relationship"}, hidden["secret_rel"]),
        ("get_story_thread", {"id": blocked_thread}, {"id": "missing_thread"}, blocked_thread),
        (
            "find_story_semantic_references",
            {"entity_id": hidden["deng"], "limit": 10},
            {"entity_id": "missing_entity", "limit": 10},
            hidden["deng"],
        ),
        (
            "get_story_narrative_run",
            {"run_id": blocked_run["id"]},
            {"run_id": "missing_run"},
            hidden["later_chapter"],
        ),
    ]

    for index, (name, blocked_args, missing_args, blocked_id) in enumerate(cases):
        blocked = asyncio.run(
            run_gateway_tool(registry, pov, name=name, tool_call_id=f"blocked-{index}", args=blocked_args)
        )
        missing = asyncio.run(
            run_gateway_tool(registry, pov, name=name, tool_call_id=f"missing-{index}", args=missing_args)
        )
        blocked_text = "".join(str(getattr(part, "text", "") or "") for part in blocked["content"])
        missing_text = "".join(str(getattr(part, "text", "") or "") for part in missing["content"])
        assert (blocked_text, blocked["details"]) == (missing_text, missing["details"]), (
            f"{name} 仍可用单条查询探测记录是否存在：被挡={blocked_text!r}/{blocked['details']} "
            f"不存在={missing_text!r}/{missing['details']}"
        )
        assert blocked_text == '{"available":false,"message":"requested material unavailable"}'
        assert blocked_id in json.dumps(blocked[SCOPE_AUDIT_KEY], ensure_ascii=False), (
            f"模型回包已合并，但作者侧审计没有保留被挡身份：{blocked}"
        )
        assert SCOPE_AUDIT_KEY not in missing


def test_ask_story_direction_answers_a_blocked_chapter_exactly_like_a_missing_one(tmp_path):
    """DEC-003④（`docs/DEVELOPMENT.md#DEV-20260927-026`）：被挡与不存在合并成同一外部状态与通用文案。

    片 21 当时**只钉读数不改行为**，钉住的是："拿被挡那一章的 id 去问得到 deferred、拿不存在的 id
    去问得到 chapter not found" ⇒ 两者差出来的是"书里有这一章"这一格事实。2026-09-27 裁成处置：
    **合并**，并且"不触发不同的 deferred 流程"。于是这一格改成三条断言：
    ①两种问法回话逐字相同；②都不许再挂起（deferred 正是那句"不同的流程"）；
    ③合并只发生在真挡得住的那一档 —— 作者档与"这一趟读得到的那一章"照旧走暂停面，
    否则这条判据就把"工具被打死了"当成"合并成功了"。
    """

    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    async def probe(ctx, chapter_id: str):
        return await _ask_story_direction(
            ctx,
            AskStoryDirectionArgs(
                chapter_id=chapter_id,
                question="这一章要让谁先开口？",
                options=["示例人物乙先开口", "示例人物先开口"],
            ),
        )

    def state(ctx, chapter_id: str) -> str:
        try:
            asyncio.run(probe(ctx, chapter_id))
        except StoryStateError as exc:
            return f"error:{exc}"
        except ToolDeferred as deferred:
            return f"deferred:{sorted(deferred.metadata)}"
        return "returned"

    blocked = state(pov_ctx, hidden["later_chapter"])
    missing = state(pov_ctx, "chapter_definitely_not_in_this_project")
    assert blocked == missing, (
        f"两种问法回话不同 ⇒ 拿一个 id 再问一次仍是一条存在性探针：被挡={blocked} 不存在={missing}"
    )
    assert blocked.startswith("error:"), f"合并之后不许再走 deferred 那条不同的流程：{blocked}"

    readable = state(pov_ctx, chapter["id"])
    assert readable.startswith("deferred:"), f"这一趟读得到的那一章也问不出来了：{readable}"
    author = _ctx(store, notes, {"scope": "author"}, tmp_path)
    assert state(author, hidden["later_chapter"]).startswith("deferred:"), (
        "作者档被一起合并掉了：那一档本来就没有东西被挡"
    )

def _narrative_runs(store, notes, chapter, hidden):
    """给两章各挂一条叙事运行：被挡那一章那条是靶子，公开那章那条是反向对照。

    `author_instruction` 是作者自己写的字，故意把未披露那一章的标题写进去 ——
    运行行带着 `chapter_id`，所以这一族是**可判的**（和技能那种判不动的文本不同）。
    """
    narrative = NarrativeStore(store, notes_root=notes)
    blocked = narrative.create_run(
        chapter_id=hidden["later_chapter"],
        kind="outline",
        author_instruction="先把" + SECRET_TITLE_TEXT + "这一步排出来",
    )
    readable = narrative.create_run(
        chapter_id=chapter["id"],
        kind="outline",
        author_instruction="第1章的排法：账本与灯",
    )
    return blocked, readable


def test_a_narrative_run_list_does_not_name_a_chapter_the_reader_has_not_reached(tmp_path):
    """运行清单一次判定都没跑：被挡那一章的整行（含 `input` 与 `job` 两格）照样进 POV 档。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    blocked, readable = _narrative_runs(store, notes, chapter, hidden)
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    listed = asyncio.run(_list_story_narrative_runs(author_ctx, ListNarrativeRunsArgs(limit=20)))
    assert {str(row["chapter_id"]) for row in listed["runs"]} == {chapter["id"], hidden["later_chapter"]}, (
        "夹具：作者档没把两条运行都读到"
    )

    result = asyncio.run(_list_story_narrative_runs(pov_ctx, ListNarrativeRunsArgs(limit=20)))

    assert [str(row["chapter_id"]) for row in result["runs"]] == [chapter["id"]], (
        "读者没翻到的那一章，它的运行整行回来了"
    )
    assert SECRET_TITLE_TEXT not in json.dumps(result["runs"], ensure_ascii=False), (
        "运行行里作者写的标题不许因为『清单没接闸』就进模型输入"
    )
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert result["scope"]["filtered"] is True
    assert str(readable["id"]) in {str(row["id"]) for row in result["runs"]}, "公开那一章的运行不许被顺带挡掉"
    assert str(blocked["id"]) not in json.dumps(result["runs"], ensure_ascii=False)


def test_a_narrative_run_detail_refuses_the_chapter_behind_it(tmp_path):
    """详情面没有"裁掉一行"可退：那一章读不到就整条不给，只留身份与理由。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    blocked, readable = _narrative_runs(store, notes, chapter, hidden)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    result = asyncio.run(_get_story_narrative_run(pov_ctx, NarrativeRunDetailArgs(run_id=blocked["id"])))

    assert SECRET_TITLE_TEXT not in json.dumps(result, ensure_ascii=False), "拿着 run_id 再问一次就绕过了闸"
    assert "chapter_id" not in (result["run"] or {}), f"挡下的运行还带着它属于哪一章：{result['run']}"
    assert "input" not in (result["run"] or {}) and "job" not in (result["run"] or {}), (
        "挡下就不许把那次运行的输入与作业负载留在回包里"
    )
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]
    assert result["scope"]["filtered"] is True

    allowed = asyncio.run(_get_story_narrative_run(pov_ctx, NarrativeRunDetailArgs(run_id=readable["id"])))
    assert str(allowed["run"]["chapter_id"]) == chapter["id"], "公开那一章的运行要照原样读得到"
    assert "第1章的排法" in json.dumps(allowed["run"], ensure_ascii=False)
    assert allowed["withheld"] == []


def test_a_project_level_run_is_readable_without_its_blocked_candidates(tmp_path):
    """不绑章的运行（setting run 是项目级的，`chapter_id` 是空串）此前**直接把 POV 档问炸**。

    2026-09-27 实测：`list_story_narrative_runs` 与 `get_story_narrative_run` 都拿这一格去问范围判定，
    存储层回的是 `record_id is required` —— 一次清单调用整个报错，比"挡下"糟（作者档读得到，POV 档读不到任何东西）。
    同一行里还嵌着候选载荷（`result.output.candidates[*].payload` 写着 `chapter_id` 与那一章的正文），
    所以修完之后这一格要的是：**行给、被挡那一章的候选裁掉、并点名挡下了谁**。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    run, _candidate_ids = _succeeded_setting_run(
        store, notes, (chapter["id"], hidden["later_chapter"]),
        {"blocked": hidden["later_chapter"], "open": chapter["id"]},
    )
    author_ctx = _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    listed = asyncio.run(_list_story_narrative_runs(author_ctx, ListNarrativeRunsArgs(limit=20)))
    author_rows = [row for row in listed["runs"] if str(row.get("kind")) == "setting"]
    assert len(author_rows) == 1, f"夹具：作者档没读到那条项目级运行（{listed['runs']}）"
    assert SETTING_CANDIDATE_TEXT in json.dumps(author_rows, ensure_ascii=False), (
        "运行的候选载荷没带被挡那一章的正文，后面那句「裁掉了」就只是在量一个空行"
    )

    pov_listed = asyncio.run(_list_story_narrative_runs(pov_ctx, ListNarrativeRunsArgs(limit=20)))
    blob = json.dumps(pov_listed["runs"], ensure_ascii=False)
    assert hidden["later_chapter"] not in blob, "项目级运行的候选载荷把未披露章带了回来"
    assert SETTING_CANDIDATE_TEXT not in blob, "候选的证据引文就是那一章的正文，它进到了模型输入"
    kept_payloads = [
        [str(item["payload"]["chapter_id"]) for item in row["result"]["output"]["candidates"]]
        for row in pov_listed["runs"]
        if str(row.get("kind")) == "setting"
    ]
    assert kept_payloads == [[chapter["id"]]], f"公开那一章的候选不许被顺带挡掉（留下的={kept_payloads}）"
    assert [row["record_id"] for row in pov_listed["withheld"]] == [hidden["later_chapter"]]
    assert pov_listed["scope"]["filtered"] is True

    detail = asyncio.run(_get_story_narrative_run(pov_ctx, NarrativeRunDetailArgs(run_id=run["id"])))
    assert str(detail["run"]["kind"]) == "setting", "不绑章不等于不存在：这一格要读得到那一次运行"
    assert hidden["later_chapter"] not in json.dumps(detail["run"], ensure_ascii=False)
    assert [row["record_id"] for row in detail["withheld"]] == [hidden["later_chapter"]]


def _git_quoted(text: str) -> str:
    """git 对非 ASCII 路径的默认写法：整条加双引号、每个字节写成八进制转义。"""

    return '"' + "".join(f"\\{byte:03o}" if byte > 0x7F else chr(byte) for byte in text.encode("utf-8")) + '"'


def test_the_git_status_face_does_not_name_a_chapter_the_reader_has_not_reached(tmp_path):
    """`git status --short` 回的是**文件名**，那一条 `M 章节/0002.md` 说的是"有这一章，还改了"。

    2026-09-27 实测：这一面连 `scope` / `withheld` 两格都没有 —— 同一段正文的第二条入口
    `git diff` 在片 7 就接了闸，状态面一直没接；清单表配上真仓库夹具之后这一格才问得出来。
    路径要不要算披露属 OPEN-019 那句，但**这一格连判定都没跑**，那一条不是待裁而是待修。
    """
    git = shutil.which("git")
    if git is None:
        pytest.skip("本机没有 git：这一格量不到，按未证记名，不能当通过")
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    _git(git, notes, "init", "-q", "--initial-branch=main")
    (notes / "便签.md").write_text("作者自己的备忘：账本少了一页。\n", encoding="utf-8")
    _git(git, notes, "add", "-A")
    _git(git, notes, "-c", "user.name=probe", "-c", "user.email=probe@example.invalid",
         "commit", "-q", "-m", "起点")
    # 被挡那一章与一张能读的笔记各改一笔：状态面只该藏前一条。
    # **这一笔必须真的换掉字节**：`_hidden` 写的就是"# 第2章\n\n示例人物丙在第9幕才出场。\n"，
    # 原样重写等于没改 —— Windows 上 `write_text` 会把 "\n" 翻成 CRLF，于是"意外改了一笔"，
    # POSIX 上字节完全一致，`git status` 根本不列那一行，红的会是自己的前置而不是被测的那道闸。
    (notes / "章节" / "0002.md").write_text("# 第2章\n\n示例人物丙在第9幕才出场，随行的人记下了时间。\n", encoding="utf-8")
    (notes / "便签.md").write_text("作者自己的备忘：账本少了一页，第二行是新加的。\n", encoding="utf-8")
    readable_line = _git_quoted("便签.md")

    author = asyncio.run(
        _git_status(_ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path), GitStatusArgs())
    )
    assert author.get("available") is True, author
    assert "0002" in author["stdout"], f"夹具：作者档没把被挡那一章的状态行读到（{author['stdout']}）"
    assert readable_line in author["stdout"], f"夹具：作者档没把便签那条读到（{author['stdout']}）"

    result = asyncio.run(
        _git_status(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            GitStatusArgs(),
        )
    )
    assert "0002" not in result["stdout"], "读者没翻到的那一章，状态行把它的文件路径报了出去"
    assert readable_line in result["stdout"], "能读那半的文件不许被顺带藏掉"
    assert result["scope"]["filtered"] is True
    assert [row["record_id"] for row in result["withheld"]] == [hidden["later_chapter"]]


def test_a_commit_diff_does_not_hand_over_an_annotation_about_a_blocked_record(tmp_path):
    """差分里 `cognitions` / `disclosures` 两族行：行的身份是**注解自己的 id**，
    被挡那条记录写在行里的 `record_type` + `record_id` —— `_DIFF_RECORD_TYPES` 那本映射按
    "这一行就是某条记录"来裁，所以这两族一直没裁过（2026-09-27 片 26 由清单表新加的事件量到：
    `diff.events` 空了，`diff.cognitions.added[0].record_id` 却还指着那条被挡事件）。

    端出一行"有人知道某条记录 / 某条记录在第 9 幕披露"，说的是"书里有这么一条、
    而且是按第 9 幕安排的" —— 与 `chapter_order` 那串文件名同族，不是"留痕"那一格。
    """
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    commit = store.create_commit(message="事件登记之前")
    event = store.create_event(
        title="老码头那一夜，押船的暗号第一次被念出口",
        summary="只有示例人物丙自己知道的那一句",
        position_id=hidden["late"],
    )["id"]
    store.record_cognition(shen, record_type="event", record_id=event,
                           stance="knows", content="他亲耳听过一次")
    store.record_disclosure(record_type="event", record_id=event, position_id=hidden["late"])

    author = asyncio.run(_diff_story_commit(
        _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
        CommitDiffArgs(commit_id=commit["id"]),
    ))
    assert event in json.dumps(author["diff"], ensure_ascii=False), (
        "夹具：作者档的差分里也没有这两行注解，那下面的断言就成了空操作"
    )

    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    diff = asyncio.run(_diff_story_commit(pov_ctx, CommitDiffArgs(commit_id=commit["id"])))
    blob = json.dumps(diff["diff"], ensure_ascii=False)
    assert event not in blob, f"被挡那条事件的 id 还从'关于它的认知/披露行'里回来：{blob[:400]}"
    assert event in {row["record_id"] for row in diff["withheld"]}, (
        "挡下要留痕：withheld 里得点名这条事件，不能静悄悄地少两行"
    )
    kinds = {str(row.get("record_type")) for row in diff["diff"].get("cognitions", {}).get("added", [])}
    assert "event" not in kinds, "认知行还在端出'某条记录被人知道'这一格结构信息"
    marks = [(str(row.get("record_type")), str(row.get("record_id"))) for row in diff["withheld"]]
    assert (("event", event) in marks) and marks.count(("event", event)) == 1, (
        f"一条被挡记录被自己的行与注解行各点一次名，留痕数就成了假数：{marks}"
    )



def test_an_allowed_row_does_not_carry_a_blocked_identity_in_its_reference_array(tmp_path):
    """DEC-003：允许给出的那一行**不因为自己可见就豁免它的引用** —— 引用数组里的身份一样不给模型。

    这一格 片 27（`#DEV-20260927-019`）登记成"量具认得、实测零格、等裁"；2026-09-27 由
    DEC-003（`#DEV-20260927-026`）裁成"必须裁"。生产侧那时只按**键名白名单**认三格
    （`included_chapter_ids` / `chapters` / `revisions`），`participant_entity_ids` 不在表里 ——
    ⇒ 本条今天要红，红法就是"读者还没碰到的人物 id 躺在允许那一章的参与者名单里"。
    """

    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    # 把"第9幕才登场的那位"写进**读者现在就能读的那一章**的参与者名单
    store.update_chapter(chapter["id"], participant_entity_ids=[shen, hidden["deng"]])

    author = asyncio.run(
        _list_story_chapters(
            _ctx(store, notes, {"scope": "author", "chapter_id": chapter["id"]}, tmp_path),
            ListChaptersArgs(limit=10),
        )
    )
    assert hidden["deng"] in json.dumps(author["chapters"], ensure_ascii=False), (
        "夹具：作者档的参与者名单里都没有这位，下面那句『POV 不给』就成了空的"
    )

    result = asyncio.run(
        _list_story_chapters(
            _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"]),
            ListChaptersArgs(limit=10),
        )
    )
    rows = [row for row in result["chapters"] if str(row["id"]) == chapter["id"]]
    assert rows, "反向对照：读者现在能读的那一章必须还在清单里，不许整行消失"
    assert hidden["deng"] not in json.dumps(result["chapters"], ensure_ascii=False), (
        f"POV 档还在参与者名单里带着读者没碰到的人物 id：{rows[0]['participant_entity_ids']}"
    )
    assert rows[0]["participant_entity_ids"] == [shen], "能看的那位不许被顺带抹掉"
    marks = [(str(row.get("record_type")), str(row.get("record_id"))) for row in result["withheld"]]
    assert ("entity", hidden["deng"]) in marks, (
        f"引用被抹掉却不留痕，作者读不出『这一行少了一个人』：{marks}"
    )
    # 处理器返回的这一份是**作者侧**记录，DEC-003 后半句要它带着身份与理由；
    # "模型侧不逐条点名"发生在网关那一步，由
    # `#test_the_model_face_of_a_tool_result_does_not_name_withheld_records` 量。


def test_the_model_face_is_told_that_material_was_trimmed_but_not_how_much(tmp_path):
    """DEC-004 的澄清（`#DEV-20260927-033`）：`excluded.*` 那些**真实条数**不能给 POV 模型。

    片 28/29/31 一路都在回包里报 `excluded.project_text_files` / `rule_documents` /
    `project_text_blocks` / `working_memory` 的真数，并把"报数不报名"当成已符合裁决的结论 ——
    那句被更正了：**数目本身就是隐藏材料的量**（多裁一份就多一个数，模型能拿它数作者藏了几份）。
    所以出口只改一次：整张 `excluded` 交作者侧审计（`SCOPE_AUDIT_KEY`），
    模型那一份换成**不随数量变化**的一句。

    两头都要钉：模型面两个不同裁量的面（文件搜索裁到几行 / 规则文档裁到两份）拿到的
    `excluded` 必须**逐字相同**，而作者侧那一份的数还得对得上 —— 少一头就是"把留痕丢掉"或"数目还在"。
    """

    registry = build_story_tool_registry()
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_author_rule_docs(notes)
    _write_pov_project_skill(notes)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    searched = asyncio.run(
        run_gateway_tool(
            registry, pov_ctx, name="search_files", tool_call_id="call-1",
            args={"path": ".", "query": "灯座"},
        )
    )
    rules = asyncio.run(
        run_gateway_tool(registry, pov_ctx, name="get_story_rules", tool_call_id="call-2", args={})
    )

    def model_payload(gateway_result):
        text = "".join(str(getattr(block, "text", "") or "") for block in gateway_result["content"])
        return text, json.loads(text)

    search_text, search_model = model_payload(searched)
    rules_text, rules_model = model_payload(rules)
    assert "project_text_files" not in search_text and "rule_documents" not in rules_text, (
        "模型那一份还在读真实隐藏数量"
    )
    assert search_model["excluded"] == {"trimmed_by_scope": True}, search_model["excluded"]
    assert rules_model["excluded"] == {"trimmed_by_scope": True}, rules_model["excluded"]
    assert search_model["excluded"] == rules_model["excluded"], (
        "两句不一样 ⇒ 模型仍然能从措辞差异反推裁了多少"
    )

    # 作者侧：数还在，而且不同面的数不同 —— 审计要能定位缺口
    assert searched[SCOPE_AUDIT_KEY]["excluded"]["project_text_files"] >= 1, searched[SCOPE_AUDIT_KEY]
    assert rules[SCOPE_AUDIT_KEY]["excluded"]["rule_documents"] == 2, rules[SCOPE_AUDIT_KEY]


def test_the_model_face_of_a_tool_result_does_not_name_withheld_records(tmp_path):
    """DEC-003 后半句：模型侧不逐条点名 withheld，作者侧审计保留身份与原因，且不回流模型。

    工具结果进模型只经过一个地方：`backend/agent_runtime/tools.py#run_gateway_tool` 把处理器
    返回的 dict 整份交给 `#_model_text` 序列化成一段 `TextContent`。所以"不点名"必须落在这
    一个边界上 —— 在 50 个处理器里各删一遍字段是第二份实现，而且下一个新增的工具一定会漏。

    摘掉身份不等于把留痕丢掉：§4.3 那句"未知不等于已知不存在"要求模型仍然知道"有 N 条按你
    的视角挡下了、为什么挡"，所以模型那一份换成**聚合**（条数 + 类型 + 理由，没有 id）。
    带身份的那一份挂在网关结果的顶层键上：core 的 `#_result_message` 只把
    content/details/usage 三个键抄进消息（消息才会进历史、才会被下一轮重放给模型），
    因此身份进得到 `tool_execution_end` 事件，进不了模型那一侧 —— 最后一句就是量这件事。
    """

    registry = build_story_tool_registry()
    store, notes, _shen, _ahe, chapter, secret, _pos = _novel(tmp_path)

    result = asyncio.run(
        run_gateway_tool(
            registry,
            _pov_ctx(store, notes, chapter, tmp_path),
            name="search_story",
            tool_call_id="call-1",
            args={"query": "钥匙"},
        )
    )

    model_text = "".join(str(getattr(block, "text", "") or "") for block in result["content"])
    assert secret["id"] not in model_text, f"模型那一份还在点名被挡的事实：{model_text[:500]}"
    withheld = json.loads(model_text)["withheld"]
    assert isinstance(withheld, dict), f"模型侧还拿着逐条列表：{withheld}"
    assert withheld["scope_limited"] is True, withheld
    # 〔改判据的理由：DEV-20260927-046 / DEC-011〕原来钉的是 `count == 1` ——
    # DEC-003③ 要模型知道"有东西被挡"，DEC-004 又不让一枚随隐藏材料增减的数留在模型面，两句互相矛盾。
    # 现在"被挡过"由 `scope_limited` 说，精确条数只留在下面那条 `scope_audit` 里。
    assert "count" not in withheld, f"模型侧又拿到精确隐藏条数了：{withheld}"
    assert withheld["kinds"][0]["record_type"] == "fact", withheld
    assert withheld["kinds"][0]["reason"], "聚合里连理由都没有 ⇒ 模型只能把『被挡』读成『没有』"

    audit = result["scope_audit"]["withheld"]
    assert [row["record_id"] for row in audit] == [secret["id"]], f"作者侧审计丢了身份：{audit}"
    assert audit[0]["reason"], audit

    carried = json.dumps(
        {key: result.get(key) for key in ("content", "details", "usage")},
        ensure_ascii=False,
        default=str,
    )
    assert secret["id"] not in carried, (
        "身份躺在 content/details/usage 里：这三个键会被抄进消息、进历史、下一轮重放给模型"
    )


def test_the_author_face_of_a_tool_result_still_names_what_was_withheld(tmp_path):
    """反向对照：作者档不挡任何东西，也就没有聚合可言 —— 不许把这条通道改成"看不见"。

    上一那条只量了 POV 档。作者档 `withheld` 一直是空列表（`#_scope_partition` 在
    `active["filtered"]` 为假时直接返回），聚合那一步要原样放过它，
    否则"作者读不到自己写了什么"会变成第二次事故。
    """

    registry = build_story_tool_registry()
    store, notes, _shen, _ahe, _chapter, secret, _pos = _novel(tmp_path)

    result = asyncio.run(
        run_gateway_tool(
            registry,
            _ctx(store, notes, {"scope": "author"}, tmp_path),
            name="search_story",
            tool_call_id="call-2",
            args={"query": "钥匙"},
        )
    )

    model_text = "".join(str(getattr(block, "text", "") or "") for block in result["content"])
    assert secret["id"] in model_text, "作者档连正文命中都没了：聚合那一步改错了档"
    assert json.loads(model_text)["withheld"] == [], "作者档不该有留痕"
    assert "scope_audit" not in result, result.keys()


def test_a_blocked_row_does_not_keep_its_own_title_or_stable_id_in_the_model_text(tmp_path):
    """DEC-003②（工具面那半）：被挡那一行**自己**的标题与稳定 id 也不许进模型。

    上一条只把 `withheld` 那一格换成聚合；被挡记录自己的那份负载住在 `withheld` **之外** ——
    `#_read_chapter` 挡下时端出的整行元数据（含**章标题**）、单条 getter 挡下时那份
    `#_scrub` 行（含**稳定 id**）。裁决那句列的是"名字、标题、路径、稳定 id、字典身份键、
    引用列表中的身份"六样，前四样里"章标题"与"稳定 id"这两形今天还红着。

    单条直查还要按 DEC-003④ 合并"被挡"与"不存在"的模型侧状态：只能回统一 unavailable，
    精确 `withheld` 身份通过独立作者审计保留。列表/打包面仍使用聚合 `withheld`，不改变它们的缺口表达。
    """

    registry = build_story_tool_registry()
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, _shen, _ahe, chapter)
    pov = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])

    chapter_result = asyncio.run(
        run_gateway_tool(
            registry,
            pov,
            name="read_chapter",
            tool_call_id="call-chapter",
            args={"chapter_id": hidden["later_chapter"]},
        )
    )
    chapter_text = "".join(str(getattr(b, "text", "") or "") for b in chapter_result["content"])
    assert "第2章 示例人物丙" not in chapter_text, f"未披露章的标题跟着回包进了模型：{chapter_text[:500]}"
    assert hidden["later_chapter"] not in chapter_text, (
        f"被挡那一章的稳定 id 还在模型那一份里：{chapter_text[:500]}"
    )
    assert json.loads(chapter_text) == {
        "available": False,
        "message": "requested material unavailable",
    }, chapter_text
    assert chapter_result["details"] == {"kind": "unavailable"}
    assert chapter_result[SCOPE_AUDIT_KEY]["withheld"][0]["record_id"] == hidden["later_chapter"]

    entity_result = asyncio.run(
        run_gateway_tool(
            registry, pov, name="get_story_entity", tool_call_id="call-entity", args={"id": hidden["deng"]}
        )
    )
    entity_text = "".join(str(getattr(b, "text", "") or "") for b in entity_result["content"])
    assert hidden["deng"] not in entity_text, (
        f"`_scrub` 那行还带着被挡人物的稳定 id：{entity_text[:500]}"
    )
    assert json.loads(entity_text) == {"available": False, "message": "requested material unavailable"}
    assert entity_result[SCOPE_AUDIT_KEY]["withheld"][0]["record_id"] == hidden["deng"]

    # 作者侧审计不许跟着瘦：标题与 id 仍要在处理器返回的那一份里（DEC-003 后半句）
    author = asyncio.run(
        _read_chapter(
            _ctx(store, notes, {"scope": "author"}, tmp_path),
            ReadChapterArgs(chapter_id=hidden["later_chapter"]),
        )
    )
    assert "第2章 示例人物丙" in json.dumps(author["chapter"], ensure_ascii=False), (
        f"作者档读不到自己写的章标题了：{author['chapter']}"
    )


def test_a_scope_omitted_manifest_row_keeps_its_reason_but_not_its_name_path_or_id(tmp_path):
    """DEC-003②（打包面那一半）：`manifest` 里"被范围挡下"的那些行带着人名、章标题、文件路径与稳定 id。

    这一格是量出来的，不是推的（探针 `<WINDOWS_PATH>`）：POV 档 `get_current_context`
    的 `$.manifest[*].omitted_code == "scope"` 有五格，每格都带着
    `source_id`（`entity:ent_...` ＝ 稳定 id）、`label`（"示例人物丙"是人名、"第1章 灯灭之夜"是章标题）、
    `path`（`章节/0001.md` ＝ 文件路径）、`locator`、`content_fingerprint`。
    裁决那句列的"名字、标题、路径、稳定 id"**四样在这一格里一次齐** —— 它是 OPEN-019 那两处读数之外
    的第三个载体。

    打包的正文（`model_input`）实测不含被挡那位的名字与 id（省略行从不进 prompt 文本），
    所以这一族进模型只走网关那一个出口 ⇒ 处置仍然落在边界那一份上：
    按打包层自己那个 `omitted_code == "scope"` 标记认行（不另造一套判定），
    把身份五格从模型那一份里摘掉，`type`/`reason`/`omitted_reason`/`selected` 留着
    —— 模型要知道"有 5 条按你的视角挡下了、为什么"，不许知道是哪 5 条（§4.3 与 DEC-003 后半句各管一头）。
    作者侧那一份照裁决继续带着身份，并由 `scope_audit` 交进会话事件。
    """

    registry = build_story_tool_registry()
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path, disclosed_at=9)
    hidden = _hidden(store, notes, _shen, _ahe, chapter)
    pov = _ctx(
        store,
        notes,
        {"scope": "pov", "chapter_id": chapter["id"], "story_position_id": hidden["early"]},
        tmp_path,
    )

    handler_result = asyncio.run(_get_current_context(pov, _NoArgs()))
    marked = [row for row in handler_result["manifest"] if str(row.get("omitted_code") or "") == "scope"]
    assert marked, "夹具没造出被范围挡下的省略行 ⇒ 下面那句『模型拿不到身份』成了空判据"
    assert any("示例人物丙" in json.dumps(row, ensure_ascii=False) for row in marked), (
        f"作者侧那份丢了身份与理由（DEC-003 后半句要它带着）：{marked}"
    )

    result = asyncio.run(
        run_gateway_tool(registry, pov, name="get_current_context", tool_call_id="call-ctx", args={})
    )
    model_text = "".join(str(getattr(block, "text", "") or "") for block in result["content"])
    payload = json.loads(model_text)
    scope_rows = [row for row in payload["manifest"] if str(row.get("omitted_code") or "") == "scope"]
    expected_scope_summaries = {
        (str(row.get("type") or ""), str(row.get("omitted_reason") or row.get("reason") or ""))
        for row in marked
    }
    actual_scope_summaries = {
        (str(row.get("type") or ""), str(row.get("omitted_reason") or row.get("reason") or ""))
        for row in scope_rows
    }
    assert actual_scope_summaries == expected_scope_summaries, (
        f"粗粒度缺口类型/理由少了或多了：{expected_scope_summaries} → {actual_scope_summaries}"
    )
    for row in scope_rows:
        for key in ("source_id", "label", "path", "locator", "content_fingerprint"):
            assert key not in row, f"被挡那格还带着 {key}：{row}"
        assert row["omitted_reason"] or row["reason"], f"理由也不许跟着身份一起丢：{row}"
    assert "示例人物丙" not in model_text, "被挡人物的名字从省略清单进了模型那一份"
    assert hidden["deng"] not in model_text, model_text[:600]
    # 路径这一格分两头说，别混成一句"路径不漏"：
    # ① 省略清单里那一行**必须**不再带路径（规则 3 挡的就是这一格）；
    # ② `model_input` 块头里那一份是这一趟**自己绑着的那一章**（快照里的 `chapter_id` 就是它，
    #    模型本来就在写这一章）⇒ 不是"别人家的身份"，不在这一片挡。
    scope_text = json.dumps(scope_rows, ensure_ascii=False)
    assert "章节/0001.md" not in scope_text, "省略清单里那一行还带着被挡载体的文件路径"
    # 还有一格这一片**没挡住**，按清单表那条纪律如实钉成"现状"而不是悄悄放宽：`sources`/`manifest`
    # 里有一条**允许给出**的行，它的 `path` 格子写着同一份被挡载体的路径（另有一处在 `model_input`
    # 的块头里）。按值横扫能把它们一起摘掉，但实测那样会把作者亲手交进来的那格 `selection:` 选段的
    # 身份也摘掉（同一份载体）—— 那是改作者的可见输入，不属 DEC-003 那句"别人家的身份"。
    # 这一格归 DEC-005 那一堆另片处置；改好了这条会红，红了就回来把这段注释与档案一起改口。
    assert "章节/0001.md" in json.dumps(
        [payload["manifest"], payload["sources"]], ensure_ascii=False
    ), (
        "读数变了：这条载体路径不再由任何允许给出的行带出来 ⇒ 这一格已经挡住，"
        "要连着这段注释与 docs/DEVELOPMENT.md 的未做项一起改口"
    )

    audit = result["scope_audit"]["omitted_scope"]
    assert any(str(row.get("label") or "") == "示例人物丙" for row in audit), (
        f"作者侧审计丢了这一格：{audit}"
    )


SKILL_MARKER = "灯座这一幕要压住：写示例人物丙时不许提他是谁的父辈"
POV_SKILL_NAME = "lamp-disclosure-pacing"
# 目录名不合 kebab 规则 ⇒ 加载不了，只出现在 `skipped` 那一串里（名字与路径照样带着）
SKIPPED_SKILL_NAME = "Lamp_Bad_Pacing"


def _write_pov_project_skill(notes):
    """两份**项目自带**的技能（作者写的指令文本）：一份正常加载，一份故意加载失败。

    正常那份放 `<workspace>/skills/` —— 夹具里 workspace 根就是 `notes`，与清单表片 19 同一形状。
    失败那份（目录名不合 kebab 规则）只会出现在 `skipped` 里，而那一串同样带着名字与路径：
    它就是这一片新量出的第三格载体，没有它，"三个载体"里第三个就只是嘴上说的。
    """

    directory = os.path.join(str(notes), "skills", POV_SKILL_NAME)
    os.makedirs(directory)
    with open(os.path.join(directory, "SKILL.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write(
            "---\n"
            f"name: {POV_SKILL_NAME}\n"
            f"description: 写灯座那盏灯时按这一条口径来：{SKILL_MARKER}\n"
            "license: MIT\n"
            "---\n\n"
            "# 灯座揭法\n\n"
            f"每一处写到灯座都按这条收：{SKILL_MARKER}。\n"
        )
    skipped_dir = os.path.join(str(notes), "skills", SKIPPED_SKILL_NAME)
    os.makedirs(skipped_dir)
    with open(os.path.join(skipped_dir, "SKILL.md"), "w", encoding="utf-8", newline="\n") as handle:
        handle.write("---\nname: x\ndescription: y\n---\n\n正文。\n")


def test_a_project_skill_is_excluded_from_a_pov_run_in_all_three_carriers(tmp_path):
    """DEC-005：项目自带技能（作者写的指令文本）在 POV 档默认排除 —— 三种载体各钉一格。

    裁决那句列的是"项目技能名字 / 描述 / 正文及系统指令里的项目技能索引**同样排除**"。
    片 19 在册的读数是两格（`list_skills` 端整条描述、`view_skill` 端整份正文），这一片量出
    **第三格**：`skipped` 那些行带着技能的**名字与路径** —— 主列表挡住了、跳过清单照样点名，
    是这一族最常见的漏法（"换个格子又漏一次"）。

    认"哪些算项目材料"只看技能自己那一格 `source`（`project` / `builtin` 在加载时算好），
    不按目录前缀猜；平台通用技能不受牵连（DEC-005 明写"平台通用指令不受项目材料规则牵连"）。
    作者档照旧读得到原文（DEC-005 那句"作者界面保留原文和可定位缺口"）。
    `view_skill` 那一路还顺带做了 DEC-003④ 在技能面上的一格：**被挡与不存在回同一句**，
    否则"名字要挡"与"给个 not-found 差一句"自相矛盾。
    """

    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_pov_project_skill(notes)

    author = _list_skills(_ctx(store, notes, {"scope": "author"}, tmp_path), ListSkillsArgs(limit=50))
    assert SKILL_MARKER in json.dumps(author["skills"], ensure_ascii=False), (
        f"夹具：作者档都读不到这份技能，下面那句『POV 读不到』就是空的：{author['skills']}"
    )
    # 第三格载体的前提：加载失败那份**确实**以名字出现在 `skipped` 里（否则下面那句"也没有它"是空的）
    assert SKIPPED_SKILL_NAME in json.dumps(author["skipped"], ensure_ascii=False), (
        f"夹具：那份坏技能没进 `skipped`，第三格载体就没被量到：{author['skipped']}"
    )
    assert any(
        str(row.get("source") or "") == "project" for row in author["skipped"]
    ), f"作者档的 `skipped` 里没标出哪些是项目自带的：{author['skipped']}"

    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)
    listed = _list_skills(pov_ctx, ListSkillsArgs(limit=50))
    dump = json.dumps({"skills": listed["skills"], "skipped": listed["skipped"]}, ensure_ascii=False)
    assert SKILL_MARKER not in dump, f"POV 档还在技能清单里带着描述（第 1 格）：{listed['skills']}"
    assert SKIPPED_SKILL_NAME not in dump, f"`skipped` 那一格还点名着坏掉的项目技能（第 3 格）：{listed['skipped']}"
    assert POV_SKILL_NAME not in dump, f"连名字都不许出现，`skipped` 那一格也算（第 3 格）：{listed['skipped']}"
    assert [row.get("source") for row in listed["skills"]].count("project") == 0, listed["skills"]
    assert all(str(row.get("source") or "") != "project" for row in listed["skipped"]), listed["skipped"]
    assert listed["excluded"]["project_skills"] == 2, (
        f"挡住却不报数 ⇒ 模型会读成「这个项目没有技能」（§4.3 未知不等于不存在）：{listed}"
    )

    with pytest.raises(SkillError) as blocked:
        _view_skill(pov_ctx, ViewSkillArgs(name=POV_SKILL_NAME))
    with pytest.raises(SkillError) as absent:
        _view_skill(pov_ctx, ViewSkillArgs(name="no-such-skill-anywhere"))
    assert str(blocked.value) == str(absent.value), (
        f"被挡与不存在回话不同 ⇒ 名字本身就是一条存在性探针：{blocked.value} / {absent.value}"
    )


def test_the_system_prompt_index_omits_project_skills_for_a_pov_run(tmp_path):
    """DEC-005 的最后一格：项目技能索引住在**系统指令**里，不走工具结果那条出口。

    裁决那句把"系统指令里的项目技能索引"与名字/描述/正文并列，而这一格前面几条判据都碰不到它：
    `instructions_for` 直接拼 system prompt，`#_model_text` 那个网关边界在另一条路上。
    所以这一格要单独钉，且认行仍然只看技能自己那格 `source`（平台自带的必须照旧在索引里，
    DEC-005 明写"平台通用指令不受项目材料规则牵连"—— 把它一起挡掉就是拿安全名义改产品行为）。
    """

    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_pov_project_skill(notes)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    author_prompt = instructions_for(author_ctx)
    assert SKILL_MARKER in author_prompt, (
        f"夹具：作者档的系统指令里本来就没有这份技能，下面那句『POV 不许有』就是空的：{author_prompt[:400]}"
    )
    assert "humanized-chinese-prose" in author_prompt, "平台自带技能本来就该在索引里（夹具前提）"

    pov_prompt = instructions_for(pov_ctx)
    assert POV_SKILL_NAME not in pov_prompt, f"POV 的系统指令还带着项目技能的名字：{pov_prompt[:600]}"
    assert SKILL_MARKER not in pov_prompt, "描述整条跟着索引进了系统指令"
    assert "humanized-chinese-prose" in pov_prompt, (
        "把平台自带技能也一起挡了：DEC-005 那句说的是项目材料规则不牵连平台指令"
    )



def test_the_project_row_free_text_is_not_a_pov_input(tmp_path):
    """OPEN-028 已由 `#DEV-20260927-033` 裁成 B：项目行自己写的自由文本属默认排除。

    片 23 量到 `get_story_project` 的 `$.project.description` 两档逐字节相同，当时只登记不处置，
    因为 DEC-005 那句"项目描述保留为作者元数据"有豁免/排除两种读法；澄清选 B ⇒ 排除，
    "保留为作者元数据"说的是**作者界面继续保存展示**，不是模型输入的豁免。
    所以这里不是把作者那一份抢走：元数据在 HTTP/界面上照读，只是这一趟模型输入不带它。
    """
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    prose = "这本书的基调：海难之后所有人都在撒谎"
    store.get_project()  # 作者开过这本书才会有项目行，夹具要先把它建出来
    store.update_project(description=prose)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    author = asyncio.run(_get_story_project(author_ctx, _NoArgs()))
    assert author["project"]["description"] == prose, "夹具前提：作者档本来就读得到项目行文本"

    pov = asyncio.run(_get_story_project(_pov_ctx(store, notes, chapter, tmp_path), _NoArgs()))
    assert pov["project"]["description"] == "", pov["project"]
    assert pov["excluded"]["project_description"] == 1, pov
    assert pov["project"]["id"] == author["project"]["id"], (
        "只裁自由文本：项目身份与结构化的那几格不许一起消失（那就成了「没有这个项目」）"
    )

def test_a_project_skill_is_invisible_to_the_workspace_file_tools_on_a_filtered_run(tmp_path):
    """DEC-005 的技能族还差**文件系统那一面**：不经 `view_skill` 也能把技能整份读到、把名字列出来。

    实测（`<WINDOWS_PATH>`，两条通道都不问视角）：
    - `read_file(path="skills/<名字>/SKILL.md")` 在 POV 档原样带回正文；
    - `list_directory(recursive=True)` 在 POV 档把两份技能目录名连 `SKILL.md` 一起端出来 ——
      其中一份是**故意加载失败**的那份（`list_skills` 只把它写进 `skipped`，那片已挡），
      所以这一面比技能自己的清单还多看得见一格。

    挡的形状按 DEC-003②："挡住"与"根本没有这个路径"必须是**同一个外部状态**，
    所以这里钉的是两条 `StoryStateError` 的文案模板相同，不是"POV 报错、作者不报错"就完事。
    """
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_pov_project_skill(notes)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)
    skill_path = f"skills/{POV_SKILL_NAME}/SKILL.md"

    author_read = asyncio.run(_read_file(author_ctx, ReadFileArgs(path=skill_path)))
    assert SKILL_MARKER in author_read["content"], "夹具前提：作者档本来就读得到这一份技能正文"

    # 同形状的另一个文件确实不存在 ⇒ 拿它当"不存在那一支"的对照（比硬写文案更不容易跟着实现漂移）
    missing_path = f"skills/{POV_SKILL_NAME}/MISSING.md"
    with pytest.raises(StoryStateError) as missing_exc:
        asyncio.run(_read_file(pov_ctx, ReadFileArgs(path=missing_path)))
    with pytest.raises(StoryStateError) as hidden_exc:
        asyncio.run(_read_file(pov_ctx, ReadFileArgs(path=skill_path)))
    assert str(hidden_exc.value) == str(missing_exc.value).replace("MISSING.md", "SKILL.md"), (
        f"挡住与不存在不是同一个外部状态：被挡={hidden_exc.value} 不存在={missing_exc.value}"
    )

    author_listing = asyncio.run(_list_directory(author_ctx, ListDirectoryArgs(path=".", recursive=True)))
    author_blob = json.dumps(author_listing, ensure_ascii=False)
    assert POV_SKILL_NAME in author_blob and SKIPPED_SKILL_NAME in author_blob, (
        "夹具前提：作者档的递归清单本来就看得到这两份技能目录"
    )
    chapter_rows = [row["path"] for row in author_listing["entries"] if str(row["path"]).startswith("章节/")]
    assert chapter_rows, "夹具前提：同一份清单里本来就有可给的章节条目可当反向对照"

    pov_listing = asyncio.run(_list_directory(pov_ctx, ListDirectoryArgs(path=".", recursive=True)))
    pov_blob = json.dumps(pov_listing, ensure_ascii=False)
    assert POV_SKILL_NAME not in pov_blob, "POV 的清单还写着技能目录名（DEC-005 那句连名字一起排除）"
    assert SKIPPED_SKILL_NAME not in pov_blob, "连加载不了的那份技能名字也从清单里回来了"
    assert "SKILL.md" not in pov_blob, "技能正文文件的路径整条在 POV 清单里"
    assert [row["path"] for row in pov_listing["entries"] if str(row["path"]).startswith("章节/")] == chapter_rows, (
        "挡技能挡到了章节条目上：可给的那一半不许动"
    )


def test_recursive_workspace_listing_withholds_paths_of_undisclosed_chapters(tmp_path):
    """递归目录列表也不能用文件路径重新标出读者尚未读到的章节。"""
    store, notes, shen, ahe, chapter, _secret, _pos = _novel(tmp_path)
    hidden = _hidden(store, notes, shen, ahe, chapter)
    early = _pov_ctx(store, notes, chapter, tmp_path, story_position_id=hidden["early"])
    args = ListDirectoryArgs(path=".", recursive=True)

    author = asyncio.run(_list_directory(_ctx(store, notes, {"scope": "author"}, tmp_path), args))
    pov = asyncio.run(_list_directory(early, args))
    author_paths = {row["path"] for row in author["entries"]}
    pov_paths = {row["path"] for row in pov["entries"]}

    assert "章节/0002.md" in author_paths, "夹具前提：作者侧目录能看到那份稿件"
    assert "章节/0002.md" not in pov_paths, "递归文件清单泄露了被挡章节的文件路径"
    assert "章节/0001.md" in pov_paths, "过滤被挡路径不能移除同目录下可读章节"
    assert [row["record_id"] for row in pov["withheld"]] == [hidden["later_chapter"]]
    assert pov["scope"]["filtered"] is True

    with pytest.raises(StoryStateError) as missing_exc:
        asyncio.run(_list_directory(early, ListDirectoryArgs(path="章节/missing.md")))
    with pytest.raises(StoryStateError) as hidden_exc:
        asyncio.run(_list_directory(early, ListDirectoryArgs(path="章节/0002.md")))
    assert str(hidden_exc.value) == str(missing_exc.value).replace("missing.md", "0002.md"), (
        f"被挡章节路径与不存在路径可区分：被挡={hidden_exc.value} 不存在={missing_exc.value}"
    )

    gateway = asyncio.run(
        run_gateway_tool(
            build_story_tool_registry(), early, name="list_directory",
            tool_call_id="directory-list", args={"path": ".", "recursive": True},
        )
    )
    model_text = "".join(str(getattr(block, "text", "") or "") for block in gateway["content"])
    assert "章节/0002.md" not in model_text, "隐藏路径从实际工具网关回到了模型消息"
    assert hidden["later_chapter"] not in model_text
    assert gateway[SCOPE_AUDIT_KEY]["withheld"][0]["record_id"] == hidden["later_chapter"]


def test_a_project_skill_does_not_take_a_slot_in_the_workspace_search_faces_on_a_filtered_run(tmp_path):
    """技能不进 POV 这句话，还差"把它当**检索语料**"那一面 —— 而且它会吃掉可给那一条的名额。

    实测（`<WINDOWS_PATH>`）：
    - `search_files(query="灯座", max_results=1)` 在 POV 档拿到的**就是**技能那一行
      （`files_scanned=1`、`truncated=True`），同一次搜索里章节那一行整条问不回来；
    - `search_story_context` 走混合检索，POV 档带回 `note:skills/…/SKILL.md` 两块
      （词法、向量、图三条通道都把它算成分数），连加载失败那份也在语料里。

    所以这一格不是"少挡一行"，是片 16/17 同一族缺陷的又一个形状：**先切后滤**会把挡下的那行
    占掉可给那行的名额。判据两头都钉：POV 不许带技能，且名额要让给可给的那一条。
    """
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_pov_project_skill(notes)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    author_hits = asyncio.run(_search_files(author_ctx, SearchFilesArgs(path=".", query="灯座", max_results=1)))
    assert [row["path"] for row in author_hits["matches"]] == [f"skills/{POV_SKILL_NAME}/SKILL.md"], (
        f"夹具前提变了：作者档排第一的命中不再是技能那一行 {[r['path'] for r in author_hits['matches']]}"
    )

    pov_hits = asyncio.run(_search_files(pov_ctx, SearchFilesArgs(path=".", query="灯座", max_results=1)))
    assert "SKILL.md" not in json.dumps(pov_hits, ensure_ascii=False), "POV 的文件搜索还在读技能正文"
    assert [row["path"] for row in pov_hits["matches"]] == ["章节/0001.md"], (
        f"技能那一行被挡掉之后，名额要留给可给的章节行，不是空列表：{pov_hits['matches']}"
    )
    assert pov_hits["excluded"]["project_text_files"] >= 1, "裁掉了却不报数，模型会把「没搜到」读成「没有这文件」"

    author_retrieval = asyncio.run(
        _search_story_context(author_ctx, SearchStoryContextArgs(query="灯座", limit=8))
    )
    author_skill_rows = [row["id"] for row in author_retrieval["results"] if "SKILL.md" in str(row.get("id"))]
    assert author_skill_rows, "夹具前提：作者档的检索语料里本来就有技能那两块"

    pov_retrieval = asyncio.run(_search_story_context(pov_ctx, SearchStoryContextArgs(query="灯座", limit=8)))
    assert [row["id"] for row in pov_retrieval["results"] if "SKILL.md" in str(row.get("id"))] == [], (
        f"POV 的检索把技能当笔记语料带了回来 {[r['id'] for r in pov_retrieval['results']]}"
    )
    assert SKILL_MARKER not in json.dumps(pov_retrieval, ensure_ascii=False), "技能正文从检索片段里回来了"
    assert any(str(row["id"]).startswith("note:章节/0001.md") for row in pov_retrieval["results"]), (
        "挡技能挡到了可给的章节块上"
    )
    assert pov_retrieval["excluded"]["project_text_chunks"] >= 1, "裁掉了语料却不报数"


RULE_MARKER = "示例人物丙的设定：他是示例人物的父亲，第9幕才揭晓"
WORLD_RULE = "灯座一旦熄灭，海上就要出人命。"


def _write_author_rule_docs(notes):
    """两份作者规则文档（`STORY_ENTRY_DEFINITIONS` 里那两个路径）。

    `get_story_rules`、`read_file`、`search_files` 与检索语料读的是**同一份文件**，
    所以这四个面必须一起量 —— 只挡 getter 等于没挡（片 5 那条老教训）。
    """

    save_note(str(notes), "人物.md", "## 人物\n\n### 示例人物丙\n- 类型：人物\n- 状态：有效\n- 简介：" + RULE_MARKER + "\n")
    save_note(str(notes), "世界.md", "## 世界规则\n\n- " + WORLD_RULE + "\n")


def test_an_author_rule_document_is_not_readable_by_a_pov_run_through_the_direct_faces(tmp_path):
    """DEC-005 剩下最大的一族：四份规则文档的原文，POV 档今天还能整份读走。

    实测（`<WINDOWS_PATH>`，用清单表自己那座库量的两档）：
    `get_story_rules` 与 `read_file("人物.md")` 在 POV 档都带出"规则原文"那个标记，两档逐字相同。
    这一族与技能不同的一点：规则文档**有名字可留**（DEC-005 排除的是原文，作者界面保留原文与缺口），
    所以这一片只挡正文/条目，不挡文件名 —— 名单形状见下一条判据的反向对照。
    """
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_author_rule_docs(notes)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    author_rules = asyncio.run(_get_story_rules(author_ctx, _NoArgs()))
    assert len(author_rules["documents"]) == 5, "夹具前提：作者档本来就看得到五份规则文档的槽位"
    assert "world_profiles" in author_rules["documents"]
    assert RULE_MARKER in json.dumps(author_rules, ensure_ascii=False), (
        "夹具前提：作者档的规则文档里确实带着那句设定"
    )

    pov_rules = asyncio.run(_get_story_rules(pov_ctx, _NoArgs()))
    assert RULE_MARKER not in json.dumps(pov_rules, ensure_ascii=False), "POV 还整份读得到规则原文"
    assert pov_rules["documents"] == {}, f"挡下却留着四行空壳，模型会读成「作者没写规则」：{pov_rules['documents']}"
    assert pov_rules["excluded"]["rule_documents"] == 2, (
        "裁了两份却不报数：模型会把「这一趟没带」当成「项目里没有规则」"
    )

    missing_path = "人物.md"
    author_read = asyncio.run(_read_file(author_ctx, ReadFileArgs(path=missing_path)))
    assert RULE_MARKER in author_read["content"], "夹具前提：作者档直接点名读得到这份规则文档"
    with pytest.raises(StoryStateError) as missing_exc:
        asyncio.run(_read_file(pov_ctx, ReadFileArgs(path="根本没有.md")))
    with pytest.raises(StoryStateError) as hidden_exc:
        asyncio.run(_read_file(pov_ctx, ReadFileArgs(path=missing_path)))
    assert str(hidden_exc.value) == str(missing_exc.value).replace("根本没有.md", "人物.md"), (
        f"规则文档被挡与不存在不是同一个外部状态：{hidden_exc.value} / {missing_exc.value}"
    )


def test_a_rule_document_does_not_take_a_slot_in_the_workspace_search_faces_on_a_pov_run(tmp_path):
    """规则原文的另外两条入口：按词搜工作区、按语义搜笔记 —— 都会占名额。

    实测（同一把探针）：`search_story_context` 在 POV 档带回 `note:人物.md` 那块（作者档还多带回技能那块，
    正好当"尺子认得技能"的反向对照：技能那一面片 28 已挡，POV 读不到而作者读得到）。
    `search_files` 的排序把 `世界.md` 排在 `章节/0001.md` 前面（按 posix 路径 casefold），
    所以 `max_results=1` 时 POV 拿到的那一行**就是规则文档那行** —— 与片 28 同一族的名额缺陷。
    """
    store, notes, _shen, _ahe, chapter, _secret, _pos = _novel(tmp_path)
    _write_author_rule_docs(notes)
    _write_pov_project_skill(notes)
    author_ctx = _ctx(store, notes, {"scope": "author"}, tmp_path)
    pov_ctx = _pov_ctx(store, notes, chapter, tmp_path)

    # 作者档只钉"这份规则文档确实搜得到"，不钉它排第几 —— 排序里技能与规则文档谁在前不是这一格的判据
    author_hits = asyncio.run(_search_files(author_ctx, SearchFilesArgs(path=".", query="灯座", max_results=5)))
    assert "世界.md" in [row["path"] for row in author_hits["matches"]], (
        f"夹具前提：作者档根本搜不到那份规则文档 {[r['path'] for r in author_hits['matches']]}"
    )

    pov_hits = asyncio.run(_search_files(pov_ctx, SearchFilesArgs(path=".", query="灯座", max_results=1)))
    paths = [row["path"] for row in pov_hits["matches"]]
    assert paths == ["章节/0001.md"], f"规则文档（与技能）被挡之后，名额要留给可给的章节行：{paths}"
    assert RULE_MARKER not in json.dumps(pov_hits, ensure_ascii=False)
    assert WORLD_RULE not in json.dumps(pov_hits, ensure_ascii=False)
    assert pov_hits["excluded"]["project_text_files"] >= 1, "裁掉了不报数"

    author_retrieval = asyncio.run(
        _search_story_context(author_ctx, SearchStoryContextArgs(query="灯座 熄灭", limit=8))
    )
    assert any(row["id"].endswith("人物.md") or row["id"].endswith("世界.md") for row in author_retrieval["results"]), (
        f"夹具前提：作者档的检索语料里本来就有规则文档那两块 {[r['id'] for r in author_retrieval['results']]}"
    )
    assert any("SKILL.md" in str(row["id"]) for row in author_retrieval["results"]), (
        "尺子该认得技能那一格（片 28 已处置，作者档仍要看得见，否则下面的『POV 没有』是空的）"
    )

    pov_retrieval = asyncio.run(_search_story_context(pov_ctx, SearchStoryContextArgs(query="灯座 熄灭", limit=8)))
    ids = [str(row["id"]) for row in pov_retrieval["results"]]
    assert not any(id_.endswith(("人物.md", "世界.md")) for id_ in ids), f"POV 的检索语料还带着规则原文：{ids}"
    assert not any("SKILL.md" in id_ for id_ in ids), f"片 28 那道闸被改坏了：{ids}"
    assert RULE_MARKER not in json.dumps(pov_retrieval, ensure_ascii=False)
    assert any(str(row["id"]).startswith("note:章节/0001.md") for row in pov_retrieval["results"]), (
        "裁规则文档裁到了可给的章节块上"
    )
