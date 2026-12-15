"""K05 片 1 的判据：§5.1 的"一个权威准备入口"与 §5.2 的八步选择/预算。

这些判据**先按 §5 的原文写**，不是照现在能实现什么写：
今天 `backend/context_builder.build_context` 只有一个全局预算、一个固定优先级表，
并且按 `source_id` 字典序决定同优先级谁先入选 —— 那正是 C01/C03/C04 的形状。
本片先把"服务端解析目标 / 分桶预算 / 视角过滤前置 / 去重 / 真实 manifest / 指纹绑定"钉住，
把 `build_context` 转成适配层（避免两套选择策略并行）留给下一片，并记名。
"""

from __future__ import annotations

import json

import pytest

from backend.context_prep import ContextRequestError, TASK_BUDGETS, _candidate, _dedupe, _pack, check_preview, prepare_task_context
from backend.story_jobs import DurableJobService
from backend.story_narrative import NarrativeStore
from backend.story_rag import update_rag_settings
from backend.story_state import StoryStateStore

LONG_BODY = "海雾压在旧港的栈桥上。" * 400  # 约 4000 字，用来把预算挤满


def test_overlapping_document_snippets_only_spend_context_budget_once():
    source = "0123456789ABCDEFGHIJ"
    first = _candidate(
        source_id="note:scene#0-12", type_="note", label="场景前段", text=source[:12],
        bucket="current_text", reason="本章正文", locator="0-12", dedupe_key="scene#0-12",
    )
    second = _candidate(
        source_id="rag:scene#8-20", type_="note", label="检索片段", text=source[8:],
        bucket="evidence", reason="检索命中", locator="8-20", dedupe_key="scene#8-20",
    )
    first["document_identity"] = second["document_identity"] = "notes/chapter.md@revision-1"

    deduped, counts = _dedupe([first, second])

    emitted = "".join(str(row["text"]) for row in deduped)
    assert emitted == source
    assert emitted.count(source[8:12]) == 1
    assert any(row.get("deduped_overlap") for row in deduped)
    assert counts["scene#0-12"] == counts["scene#8-20"] == 1


def test_atomic_rag_evidence_is_omitted_as_a_whole_when_budget_cannot_fit_it():
    row = _candidate(
        source_id="note:handoff.md",
        type_="note",
        label="交接记录",
        text=("交接前的保管说明。" * 20)
        + "\n\n顾宁没有把潮汐表交给陆大有。\n\n"
        + ("交接后的登记说明。" * 20),
        bucket="evidence",
        reason="混合 RAG 命中",
        locator="20-80",
    )
    row["atomic"] = True

    included, omitted, _gaps, model_input, _accounting = _pack(
        [row], max_chars=128, max_tokens=None, profile=TASK_BUDGETS["continue"]
    )

    assert included == [], "预算不足时不能把带上下文的证据段截成残句"
    assert omitted and omitted[0]["reason"] == "budget"
    assert model_input == ""


def test_rag_manifest_points_to_exact_neighboring_source_text_and_detects_drift(vault):
    store, notes = vault
    person = store.create_entity(kind="character", name="顾宁")
    chapter = _chapter(store, notes, 88, pov=person["id"], body="顾宁在灯塔值守。" * 20)
    note_path = notes / "handoff.md"
    content = "\n\n".join(
        [
            "交接前，潮汐表锁在灯塔柜中。",
            "顾宁拿到钥匙，但没有打开柜子。",
            "交接后，账房登记了封存时间。",
        ]
    )
    note_path.write_text(content, encoding="utf-8")
    update_rag_settings(store, retrieval_mode="lexical")

    prep = prepare_task_context(
        store,
        **_request(store, notes, chapter_id=chapter["id"], query="顾宁"),
    )
    row = next(item for item in prep["included"] if item.get("path") == "handoff.md")
    start, end = (int(value) for value in row["locator"].split("-", 1))
    assert row["excerpt"].startswith(content[start:end])

    note_path.write_text(
        content.replace("交接后，账房登记了封存时间。", "交接后，账房没有登记封存时间。"),
        encoding="utf-8",
    )
    drift = check_preview(store, prep)

    assert drift["drifted"] is True
    assert "note:handoff.md" in {str(item.get("source_id") or "") for item in drift["changes"]}


def test_staged_draft_candidate_is_not_read_as_chapter_canon(vault):
    store, notes = vault
    chapter = _chapter(store, notes, 89, body="顾宁仍在灯塔值守。" * 20)
    narrative = NarrativeStore(store, notes_root=notes)
    run = narrative.create_run(chapter_id=chapter["id"], kind="draft")
    jobs = DurableJobService(store)
    _job, lease = jobs.claim(worker_id="context-candidate-fixture", job_id=run["job_id"])
    jobs.finish(run["job_id"], lease, result={"text": "待作者确认的候选句：未确认的航线从未成为正典。"})
    narrative.sync_run(run["id"])
    candidate = narrative.stage_draft_candidate(
        run["id"], title="未确认的航线", content="待作者确认的候选句：未确认的航线从未成为正典。"
    )

    prep = prepare_task_context(
        store,
        **_request(store, notes, chapter_id=chapter["id"], query="未确认的航线"),
    )

    assert candidate["status"] == "staged"
    assert "未确认的航线从未成为正典" not in prep["model_input"]
    assert all(candidate["id"] != row["source_id"] for row in prep["included"])


@pytest.fixture
def vault(tmp_path):
    root = tmp_path / "vault"
    notes = tmp_path / "notes"
    notes.mkdir(parents=True)
    store = StoryStateStore(root, project_id="alpha")
    return store, notes


def _chapter(store, notes, index, *, pov=None, body=None):
    path = f"章节/第{index}章.md"
    (notes / "章节").mkdir(exist_ok=True)
    (notes / path).write_text(body or f"第{index}章正文。" + ("内容。" * 60), encoding="utf-8")
    return store.create_chapter(note_path=path, title=f"第{index}章", status="drafting", pov_entity_id=pov)


def _request(store, notes, **overrides):
    payload = {
        "task_type": "continue",
        "notes_root": str(notes),
        "author_request": "接着往下写，别揭出账簿",
        "purpose": "pov_generation",
        "viewer_entity_id": None,
        "story_position_id": None,
        "fixed_source_ids": [],
        "excluded_source_ids": [],
        "budget": {"max_chars": 6000, "max_tokens": 2400},
    }
    payload.update(overrides)
    return payload


def test_the_request_resolves_the_target_without_guessing_a_project(vault):
    """§5.1：服务端解析目标章节；工具没给章节就回退到会话绑定章，冲突要报错而不是猜。"""
    store, notes = vault
    session = _chapter(store, notes, 7)
    other = StoryStateStore(store.vault_root, project_id="beta")
    foreign = other.create_chapter(note_path="章节/别人.md", title="别人的章", status="drafting")

    prep = prepare_task_context(
        store, **_request(store, notes, task_type="continue", session_chapter_id=session["id"])
    )
    assert prep["chapter"]["id"] == session["id"], "没有目标章时应回退到会话绑定章"
    assert prep["project_id"] == "alpha"

    with pytest.raises(ContextRequestError, match="another project"):
        prepare_task_context(store, **_request(store, notes, chapter_id=foreign["id"]))

    with pytest.raises(ContextRequestError, match="chapter"):
        prepare_task_context(store, **_request(store, notes, chapter_id="ch_not_here"))

    with pytest.raises(ContextRequestError, match="task_type"):
        prepare_task_context(store, **_request(store, notes, task_type="vibes", session_chapter_id=session["id"]))


def test_a_required_item_is_never_silently_cut_when_the_budget_runs_out(vault):
    """§5.2 第 5/6 步：必需项放不下要显式报缺口，不能静默切掉关键规则，也不能把截断标成全文。"""
    store, notes = vault
    chapter = _chapter(store, notes, 9, body=LONG_BODY)
    tiny = _request(store, notes, task_type="continue", chapter_id=chapter["id"], budget={"max_chars": 900, "max_tokens": 400})

    prep = prepare_task_context(store, **tiny)
    current = [item for item in prep["included"] if item["bucket"] == "current_text"]
    assert current, "章末现场这一格没进包"
    head = current[0]
    assert head["partial"] is True, "被截断却仍标成完整材料"
    assert head["missing_range"], "截断了要说出缺哪一段"
    assert len(prep["model_input"]) <= 900
    assert any(gap["kind"] == "required_bucket_short" for gap in prep["coverage_gaps"]), prep["coverage_gaps"]

    # "该给的空间里不许截"：换一份装得下的预算再来一遍。
    # 注意额度现在**两个币种各一份**（见 DEV-20260926-013）：`continue` 给 current_text 45%，
    # 而中文里 1 字≈1 Token，所以 2400 Token 那一档算出来只有约 993 Token 给章末窗口，
    # 1200 字的尾巴会被截并**报缺口** —— 那是额度在起作用，不是静默切。这里要证明的是
    # "预算真够时不许留缺口"，所以取一份按两条维度都装得下的预算。
    roomy = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=chapter["id"],
            budget={"max_chars": 12_000, "max_tokens": 4000},
        )
    )
    whole = [item for item in roomy["included"] if item["bucket"] == "current_text"][0]
    assert whole["partial"] is False and whole["missing_range"] is None
    assert not any(gap["kind"] == "required_bucket_short" for gap in roomy["coverage_gaps"])


def test_unrelated_material_cannot_squeeze_out_the_named_required_item(vault):
    """§5.2 退出条款：无关资料增加不挤掉指定必需项。"""
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 12, body="账房在港口东头。" * 30, pov=wen)
    for index in range(40):
        fact = store.create_fact(
            subject_entity_id=wen,
            predicate="knows",
            object_value=f"无关背景资料第{index}条，写得很长以占预算" + "。" * 120,
            status="active",
        )
        store.record_cognition(wen, record_type="fact", record_id=fact["id"], stance="knows")
    fixed_fact = store.create_fact(
        subject_entity_id=wen, predicate="owe", object_value="盐帮欠的是血债", status="active"
    )
    store.record_cognition(wen, record_type="fact", record_id=fixed_fact["id"], stance="knows")

    prep = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=chapter["id"],
            fixed_source_ids=[f"fact:{fixed_fact['id']}"],
            budget={"max_chars": 4000, "max_tokens": 1600},
        ),
    )
    included_ids = {item["source_id"] for item in prep["included"]}
    assert f"fact:{fixed_fact['id']}" in included_ids, "作者点名的必需项被无关资料挤掉了"
    fixed = [item for item in prep["included"] if item["source_id"] == f"fact:{fixed_fact['id']}"][0]
    assert fixed["partial"] is False, "必需项被截了却不说"
    assert any("作者固定" in (item["reason"] or "") for item in prep["included"] if item["bucket"] == "constraints")


def test_priority_does_not_come_from_the_random_source_id(vault):
    """§5.2 第 4 步：综合相关度/邻近性/来源权威性排序，不靠随机 ID 决定内容优先级。

    判法不指望运气：随机 uuid 的字典序不可控，所以断言两件事 ——
    (1) 服务**声明**它的排序键，且 `source_id` 只能出现在最后一格（纯 tie-break）；
    (2) 相关度更高的一条确实排在更低的一条前面，与二者的 id 大小无关。
    """
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 20, body="灯塔的钥匙不见了。" * 20, pov=wen)

    relevant = store.create_fact(
        subject_entity_id=wen, predicate="holds", object_value="钥匙藏在灯塔底座", status="active"
    )
    irrelevant = store.create_fact(
        subject_entity_id=wen, predicate="likes", object_value="他喜欢港口的面包", status="active"
    )
    store.record_cognition(wen, record_type="fact", record_id=relevant["id"], stance="knows")
    store.record_cognition(wen, record_type="fact", record_id=irrelevant["id"], stance="knows")

    prep = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=chapter["id"],
            query="灯塔 钥匙",
            viewer_entity_id=wen,
            budget={"max_chars": 4000, "max_tokens": 1600},
        ),
    )
    assert prep["ranking_keys"][-1] == "source_id", prep["ranking_keys"]
    assert "relevance" in prep["ranking_keys"] and "proximity" in prep["ranking_keys"]

    ranks = {item["source_id"]: item["rank"] for item in prep["manifest"]}
    relevant_id = f"fact:{relevant['id']}"
    irrelevant_id = f"fact:{irrelevant['id']}"
    assert ranks[relevant_id] < ranks[irrelevant_id], (
        f"相关度没赢过随机 id：{relevant_id}={ranks[relevant_id]}, {irrelevant_id}={ranks[irrelevant_id]}"
    )
    assert prep["manifest"][0]["sort_key"][-1] == prep["manifest"][0]["source_id"]


def test_pov_generation_filters_before_the_model_sees_the_content(vault):
    """§5.2 第 3 步：过滤发生在模型接触内容之前 —— 不是"发出去再叫模型别用"。"""
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    lu = store.create_entity(kind="character", name="陆大有")["id"]
    chapter = _chapter(store, notes, 30, body="两人在栈桥上碰头。", pov=wen)
    secret = store.create_fact(
        subject_entity_id=wen, predicate="hide", object_value="账簿藏在灯塔底座", status="active"
    )
    store.record_cognition(wen, record_type="fact", record_id=secret["id"], stance="knows")

    as_wen = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="continue", chapter_id=chapter["id"], viewer_entity_id=wen
        ),
    )
    assert any(
        "账簿藏在灯塔底座" in item["excerpt"]
        for item in as_wen["included"]
        if item["bucket"] == "evidence"
    ), as_wen["included"]

    as_lu = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="continue", chapter_id=chapter["id"], viewer_entity_id=lu
        ),
    )
    assert "账簿藏在灯塔底座" not in as_lu["model_input"], "秘密仍然进了另一个视角的模型块"
    dropped = [item for item in as_lu["omitted"] if item["source_id"] == f"fact:{secret['id']}"]
    assert dropped and dropped[0]["reason"] == "scope", dropped
    assert "excerpt" not in dropped[0] and "text" not in dropped[0], "被排除的来源把正文又回显了"

    # 固定来源服从视角规则：作者点名也**不提升权限**，且这一条要看得出是"固定被拒"
    pinned = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="continue", chapter_id=chapter["id"], viewer_entity_id=lu,
            fixed_source_ids=[f"fact:{secret['id']}"],
        ),
    )
    refused = [item for item in pinned["omitted"] if item["source_id"] == f"fact:{secret['id']}"]
    assert refused[0]["requested_as"] == "fixed" and refused[0]["reason"] == "scope", refused
    assert "账簿藏在灯塔底座" not in pinned["model_input"]



def test_a_fact_block_embedded_in_a_kept_row_is_cut_before_the_model_sees_it(vault):
    """判了一行不等于判住了那一行里**嵌着**的东西（`#backend/context_prep.py#_clip_embedded_records`）。

    载体从 HTTP 那一面搬过来（片 33）：`tests/test_story_cognition_api.py` 原来用 `关系.md` 当载体，
    而四份作者规则文档现在整份不进 POV 的包（DEC-005）⇒ 那条通道上只剩"裁整行"，"裁行里嵌的块"
    再也量不到。这里走**章节正文**那条通道：标记是完整的，判定看得见。
    顺带写下量到的一件事：检索切块会把标记打断成 `!-- storyide:…`（`<` 落在块边界外），
    那道正则就不认了 —— 那一格另记 `#DEV-20260927-037` 的未裁项，不在本片顺手改。
    """
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    lu = store.create_entity(kind="character", name="陆大有")["id"]
    secret = store.create_fact(
        subject_entity_id=lu, predicate="hide", object_value="账簿藏在灯塔底座", status="active"
    )
    store.record_cognition(lu, record_type="fact", record_id=secret["id"], stance="knows", content="自己藏的")
    chapter = _chapter(
        store,
        notes,
        12,
        pov=wen,
        # 章节正文里嵌着一块结构化事实：这一行整体是给得出去的，那块不行
        body="两人在栈桥上碰头。\n\n"
        f"<!-- storyide:fact:{secret['id']} -->\n账簿藏在灯塔底座\n\n后面的话照常写。\n",
    )

    as_wen = prepare_task_context(store, **_request(store, notes, chapter_id=chapter["id"], viewer_entity_id=wen))
    assert "账簿藏在灯塔底座" not in as_wen["model_input"], as_wen["model_input"]
    rows = [row for row in as_wen["included"] if int(row.get("embedded_withheld") or 0) > 0]
    assert rows, as_wen["included"]
    assert any(str(row["source_id"]).startswith(f"chapter:{chapter['id']}") for row in rows), rows
    assert "scope_embedded_withheld" in {gap["kind"] for gap in as_wen["coverage_gaps"]}, as_wen["coverage_gaps"]
    # 裁的是那块，不是那一行：笔记自己的话要留着，否则"挡下"就成了"这一章没材料"
    kept_row = next(row for row in rows if str(row["source_id"]).startswith(f"chapter:{chapter['id']}"))
    assert "两人在栈桥上碰头" in str(kept_row.get("excerpt") or ""), kept_row

    # 反向对照：这条事实对**知道的人**那一档不裁 ⇒ 上面那句不是"永远裁"
    as_lu = prepare_task_context(store, **_request(store, notes, chapter_id=chapter["id"], viewer_entity_id=lu))
    assert "自己藏的" in as_lu["model_input"], as_lu["model_input"]
    assert "账簿藏在灯塔底座" not in as_lu["model_input"], as_lu["model_input"]
    assert not [row for row in as_lu["included"] if int(row.get("embedded_withheld") or 0) > 0], as_lu["included"]


def test_author_purpose_sees_what_pov_does_not(vault):
    """§5.2：作者审阅/调查可用完整作者范围，但必须与 POV 生成的上下文分开 —— 这里就是两枚不同指纹。"""
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 31, body="栈桥上只有风。", pov=wen)
    secret = store.create_fact(
        subject_entity_id=wen, predicate="hide", object_value="账簿藏在灯塔底座", status="active"
    )
    store.record_cognition(wen, record_type="fact", record_id=secret["id"], stance="knows")

    author = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="check", chapter_id=chapter["id"], purpose="author_view",
            fixed_source_ids=[f"fact:{secret['id']}"],
        ),
    )
    pov = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="check", chapter_id=chapter["id"], purpose="pov_generation",
            viewer_entity_id=store.create_entity(kind="character", name="外人")["id"],
            fixed_source_ids=[f"fact:{secret['id']}"],
        ),
    )
    assert "账簿藏在灯塔底座" in author["model_input"]
    assert "账簿藏在灯塔底座" not in pov["model_input"]
    assert author["fingerprint"] != pov["fingerprint"]
    assert author["purpose"] == "author_view" and pov["purpose"] == "pov_generation"


def test_a_private_record_stays_out_of_the_author_tier_package(vault):
    """DEC-007 那句"private 不进模型（含作者档模型）"要管到打包层 —— 作者档的包也是模型输入。

    片 36 那张清单表量的是 44 个读工具面，打包层不在表里：`#_apply_scope` 在作者档整个不跑
    （`context_builder` 传的 `apply_viewer_filter=(scope == "pov")` 把它连记录判定一起关掉了）。
    三条一起看，缺一会读成别的东西：
    ① `private` 那一行关系不进作者档的 `model_input`，且要作为 `omitted` 报出来（理由说得出是可见性）；
    ② `pov-limited` 那一行在作者档照进包（名单管"给哪个视角"，不是"瞒着作者"，DEC-009）；
    ③ 反证：同一次作者档读数里，一条 POV 因缺认知挡下的事实照进包 ——
       否则①可以靠"把作者档整个变成 POV 档"骗过去。
    """
    store, notes = vault
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    deng = store.create_entity(kind="character", name="示例人物丙")["id"]
    chapter = _chapter(store, notes, 41, body="栈桥上只有风。", pov=shen)
    private_rel = store.create_relationship(
        source_entity_id=shen, target_entity_id=deng, relation_type="siblings", status="active",
        visibility="private", notes="示例人物与示例人物丙其实是同父异母的兄弟",
    )["id"]
    limited_rel = store.create_relationship(
        source_entity_id=ahe, target_entity_id=deng, relation_type="mentor", status="active",
        visibility="pov-limited", notes="这条线我只准备讲给示例人物乙一个人听",
    )["id"]
    secret_fact = store.create_fact(
        subject_entity_id=ahe, predicate="hide", object_value="账簿藏在灯塔底座", status="active"
    )
    store.record_cognition(shen, record_type="fact", record_id=secret_fact["id"], stance="knows")

    author = prepare_task_context(
        store, **_request(store, notes, task_type="check", chapter_id=chapter["id"], purpose="author_view")
    )
    included = {str(item["source_id"]) for item in author["included"]}
    omitted = {str(item["source_id"]): item for item in author["omitted"]}

    assert f"relationship:{private_rel}" not in included, "作者档的包里带着一条 `private` 关系"
    assert "示例人物 siblings 示例人物丙" not in author["model_input"], "被挡那行的渲染文本进了作者档模型输入"
    dropped = omitted.get(f"relationship:{private_rel}")
    assert dropped is not None, f"`private` 那一行要作为缺口报出来，不是静默少答：{sorted(omitted)}"
    assert "visibility is private" in str(dropped.get("detail") or ""), dropped

    # ② 同一趟作者档读数里，`pov-limited` 那一行照进包
    assert f"relationship:{limited_rel}" in included, (
        "作者档把 `pov-limited` 也拦了 —— 名单管的是给哪个视角，不是瞒着作者（DEC-009）"
    )
    # ③ 反证：POV 因缺认知挡下的那条事实，作者档读得到（否则①是"作者档变成 POV 档"骗过去的）
    assert "账簿藏在灯塔底座" in author["model_input"], "作者档不该按视角裁掉普通正典材料"


def test_excluded_sources_are_actually_excluded(vault):
    """§5.2：排除来源要真生效。K01 实测今天是"根本没有排除来源这个 API"，所以这一格必须有名字。"""
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 33, body="雾里传来号角。", pov=wen)
    noise = store.create_fact(
        subject_entity_id=wen, predicate="knows", object_value="号角是旧港的号灯", status="active"
    )
    store.record_cognition(wen, record_type="fact", record_id=noise["id"], stance="knows")

    with_it = prepare_task_context(
        store, **_request(store, notes, task_type="continue", chapter_id=chapter["id"], viewer_entity_id=wen)
    )
    assert any(item["source_id"] == f"fact:{noise['id']}" for item in with_it["included"])

    without = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="continue", chapter_id=chapter["id"], viewer_entity_id=wen,
            excluded_source_ids=[f"fact:{noise['id']}"],
        ),
    )
    assert not any(item["source_id"] == f"fact:{noise['id']}" for item in without["included"])
    assert "号角是旧港的号灯" not in without["model_input"]
    dropped = [item for item in without["omitted"] if item["source_id"] == f"fact:{noise['id']}"]
    assert dropped[0]["reason"] == "excluded_by_author"


def test_the_same_source_found_by_two_channels_only_pays_the_budget_once(vault):
    """§5.2 第 7 步去重：同一条记录被"作者固定"和"本章人物相关"两条通道各发现一次，
    包里只出现一份、合并理由，并把合并次数记进 `dedupe`（否则预算付两次、manifest 说不清）。"""
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 40, body="灯塔看守人换了三班。" * 30, pov=wen)
    pinned = store.create_fact(
        subject_entity_id=wen, predicate="holds", object_value="灯塔钥匙在他手上", status="active"
    )
    store.record_cognition(wen, record_type="fact", record_id=pinned["id"], stance="knows")

    prep = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=chapter["id"],
            viewer_entity_id=wen,
            query="灯塔",
            fixed_source_ids=[f"fact:{pinned['id']}"],
        ),
    )
    ids = [item["source_id"] for item in prep["included"]]
    assert len(ids) == len(set(ids)), "同一个来源在包里出现了两次"
    rows = [item for item in prep["included"] if item["source_id"] == f"fact:{pinned['id']}"]
    assert len(rows) == 1, "固定来源与证据通道各留了一份，预算付了两次"
    row = rows[0]
    assert "作者固定" in row["reason"], row["reason"]
    # 合并保留更强的那一条声明：固定来源进约束桶，不挤在证据桶里
    assert row["bucket"] == "constraints"
    assert row["required"] is True
    # §8-3：固定来源经后端校验后要在产物里说清钉住了什么、拒了什么
    assert prep["pins"]["resolved"] == [f"fact:{pinned['id']}"]
    assert prep["pins"]["refused"] == []


def test_the_manifest_describes_the_actual_model_block(vault):
    """§5.1：source manifest 必须描述**真正**发给模型的内容；估算要标成估算。"""
    store, notes = vault
    chapter = _chapter(store, notes, 41, body="账房点了三次灯。" * 60)
    prep = prepare_task_context(
        store,
        **_request(
            store, notes, task_type="continue", chapter_id=chapter["id"], budget={"max_chars": 3000, "max_tokens": 1200}
        ),
    )

    assert prep["model_input"].strip()
    assert prep["included"], "包里没有一项"
    for item in prep["included"]:
        assert item["included_chars"] > 0
        assert item["bucket"] in prep["budget"]["buckets"]
        # 每一行都留一段可对照的预览：manifest 说的是"发出去的那一截"，不是候选池里的全文
        assert item["included_preview"] and item["included_preview"] in prep["model_input"], item
    joined = sum(item["included_chars"] for item in prep["included"])
    assert joined <= prep["budget"]["used_chars"] + 2 * len(prep["included"])
    assert prep["budget"]["used_chars"] <= 3000
    assert prep["budget"]["estimated"] is True, "字符/Token 数不能冒充精确 Token"
    assert prep["policy_version"]
    assert prep["preparation_id"].startswith("prep_")


def test_the_fingerprint_binds_versions_task_params_policy_and_content(vault):
    """§5.1：指纹绑定版本、任务参数、策略版本与最终内容。"""
    store, notes = vault
    chapter = _chapter(store, notes, 42, body="潮水在两点钟退。" * 40)
    base = _request(store, notes, task_type="continue", chapter_id=chapter["id"])
    first = prepare_task_context(store, **base)
    again = prepare_task_context(store, **dict(base))
    assert first["fingerprint"] == again["fingerprint"], "同一输入该给同一产物"

    rewritten = prepare_task_context(store, **_request(store, notes, task_type="rewrite", chapter_id=chapter["id"]))
    assert rewritten["fingerprint"] != first["fingerprint"], "任务参数没绑进指纹"

    (notes / chapter["note_path"]).write_text("潮水改了时间。" * 40, encoding="utf-8")
    store.update_chapter(chapter["id"], content_hash="sha256:new", content_length=200)
    changed = prepare_task_context(store, **base)
    assert changed["fingerprint"] != first["fingerprint"], "正文版本变了指纹没变"
    assert changed["chapter"]["current_revision_id"] != first["chapter"]["current_revision_id"]


def test_the_live_entry_now_reports_what_it_cut_and_what_it_kept(vault):
    """K05 片 2 的翻向判据：`build_context` 走上新打包层之后，C01/C03/C04 的形状必须消失。

    这一条原本是"复现缺陷"（DEV-20260926-007 记着它当时断言缺陷还在）。翻向之后要量的是：
    截断与缺口**说得出来**、必需项不被同优先级的一堆资料挤掉，
    而旧的键（`priority`/`omitted_reason`/`budget.*`/`visible_sources`）仍然在 —— 兼容面没塌。
    """
    from backend.context_builder import build_context

    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 44, body="灯塔的钥匙不见了。" * 90, pov=wen)
    # 4 条命中查询 + 12 条不命中，同优先级同一头实体：这样"留下谁"只能由相关度决定
    relevant_ids = []
    for index in range(4):
        fact = store.create_fact(
            subject_entity_id=wen,
            predicate="witnessed",
            object_value=f"灯塔第{index}号记录" + "。" * 12,
            status="active",
        )
        relevant_ids.append(fact["id"])
        store.record_cognition(wen, record_type="fact", record_id=fact["id"], stance="knows")
    for index in range(12):
        fact = store.create_fact(
            subject_entity_id=wen,
            predicate="knows",
            object_value=f"背景资料{index}" + "。" * 40,
            status="active",
        )
        store.record_cognition(wen, record_type="fact", record_id=fact["id"], stance="knows")
    pinned = store.create_fact(
        subject_entity_id=wen, predicate="owe", object_value="盐帮欠的是血债", status="active"
    )
    # §5.2 第 1 步"固定来源仍服从视角规则，不得提升权限"：作者点名一条 POV 不该看见的东西，
    # 它照样进不了 POV 生成包（那一格另有判据）。这里要量的是**预算**挤不挤得掉必需项，
    # 所以这条得先被标成"该人物知道"。
    store.record_cognition(wen, record_type="fact", record_id=pinned["id"], stance="knows")

    result = build_context(
        str(notes),
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        query="灯塔",
        max_chars=1500,
        max_tokens=600,
        source_ids=[f"fact:{pinned['id']}"],
    )
    manifest = result["manifest"]

    # C01/C03：截断与缺口现在都在产物里
    assert all("partial" in row and "missing_range" in row for row in manifest)
    assert isinstance(result["coverage_gaps"], list)
    assert result["budget"]["omitted_count"] > 0, "2400 字装不下这些候选，却没有一项被报为省略"

    # C04：选择按声明的相关度/邻近性/权威性走，绝不"丢高相关留低相关"
    # （我原本想断言"入选集合不等于 id 字典序前几名"，但那判不出东西：
    #  一组 relevance 全等的资料里，任何确定性策略最后都只能按 id 收，
    #  真正的判据是**单调性** —— 高相关的一律先于低相关留下。）
    group = [row for row in manifest if int(row["priority"]) == 30]
    assert len(group) > 3, "夹具没造出同优先级的一组，判据不成立"
    kept = [row for row in group if row["selected"]]
    dropped = [row for row in group if not row["selected"]]
    assert kept and dropped, "同优先级组要么全进要么全不出：预算没造出真实的取舍"
    best_dropped = max(int(row["relevance"]) for row in dropped)
    worst_kept = min(int(row["relevance"]) for row in kept)
    assert worst_kept >= best_dropped, (
        f"留下了低相关（{worst_kept}）却丢了高相关（{best_dropped}）：排序没看相关度"
    )
    assert all(
        int(row["relevance"]) > 0 for row in kept if row["source_id"] in {f"fact:{item}" for item in relevant_ids}
    )
    for item in relevant_ids:
        assert f"fact:{item}" in {row["source_id"] for row in kept}, f"命中查询的 {item} 没被留下"
    assert f"fact:{pinned['id']}" in {row["source_id"] for row in manifest if row["selected"]}, (
        "作者点名的必需项被无关资料挤掉了"
    )

    # 省略理由分得清是"字符窗口不够"还是"Token 上限不够"（都写成一句含糊的"超预算"就没法诊断）。
    # K06 翻向之后现役包里还会多出一族"范围判定挡下"的理由：判据按**机器码**分档，
    # 中文文案留给界面，二者各查各的（按文案比会一改措辞就碎，端机器码是给作者看天书）。
    codes = {row["omitted_code"] for row in manifest if not row["selected"] and row["omitted_code"]}
    assert codes <= {
        "budget",
        "token_budget",
        "char_ceiling",
        "token_ceiling",
        "empty",
        "scope",
        "excluded_by_author",
        "missing_or_other_project",
        "cross_project",
    }, codes
    budget_family = {
        row["omitted_reason"]
        for row in manifest
        if row["omitted_code"] in {"budget", "token_budget", "char_ceiling", "token_ceiling", "empty"}
    }
    assert budget_family <= {
        "超出上下文预算",
        "超出上下文 Token 预算",
        "超出上下文预算（整块退让）",
        "超出上下文 Token 预算（整块退让）",
        "内容为空",
    }, budget_family
    scope_rows = [row for row in manifest if row["omitted_code"] == "scope"]
    assert all(str(row["omitted_reason"]).strip() and row["omitted_code"] not in str(row["omitted_reason"]) for row in scope_rows), (
        "范围判定那一格要把理由说成人话，不许把 `scope` 这个码端给作者"
    )
    assert any(row["included_chars"] > 0 and row["partial"] for row in manifest if row["selected"]) or (
        result["budget"]["unused_chars"] > 0
    ), "既没截断也没剩额度，却报了省略：账对不上"

    # 兼容面：旧消费者读的键都还在
    assert result["budget"]["max_chars"] == 1500
    assert result["budget"]["used_chars"] <= 1500
    assert result["budget"]["used_tokens"] <= 600
    assert result["visible_sources"] and result["builder_version"]
    assert result["fingerprint"]


def test_bucket_quotas_bind_in_tokens_too_and_not_only_in_chars(vault):
    """§5.2 第 5 步"各有额度"必须作用在真正紧的那一格上：中文正文里 Token 才是硬约束。

    K06 翻向之后实测到的形状（1100 字 / 460 Token 的续写请求）：章末窗口按 45% 拿到 455 **字**，
    而 455 个中日韩字约等于 455 个 Token —— 桶额度只管字符时，这一个桶就把整份 Token 预算花完，
    evidence/constraints 一格都进不去，产物同时报着"unused_chars 530"。
    那副样子跟 C03（窗口没用满却少了资料）是同一族，只是换了币种。
    """
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    chapter = _chapter(store, notes, 46, body="灯塔的钥匙不见了。" * 90, pov=wen)
    fact_ids = []
    for index in range(8):
        fact = store.create_fact(
            subject_entity_id=wen,
            predicate="knows",
            object_value=f"第{index}号记录" + "。" * 20,
            status="active",
        )
        fact_ids.append(fact["id"])
        store.record_cognition(wen, record_type="fact", record_id=fact["id"], stance="knows")

    prep = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=chapter["id"],
            query="记录",
            budget={"max_chars": 1100, "max_tokens": 460},
        )
    )
    buckets = prep["budget"]["buckets"]
    assert buckets["current_text"]["quota_tokens"] < 460, "桶额度没分到 Token 这一格"
    assert buckets["current_text"]["quota_tokens"] == int(prep["budget"]["packable_tokens"] * 0.45)
    for bucket in ("current_text", "evidence", "constraints"):
        allowance = buckets[bucket]["quota_tokens"] + buckets[bucket]["borrowed_tokens"]
        assert buckets[bucket]["used_tokens"] <= allowance, f"{bucket} 花超了自己的 Token 额度"
    assert buckets["evidence"]["used_tokens"] > 0, (
        f"整份 Token 预算被 current_text 一个桶花完：{ {k: v['used_tokens'] for k, v in buckets.items()} }"
    )
    assert prep["budget"]["used_tokens"] > 380, "Token 那一份没用满就被判'超预算'，额度还是只管字符"
    # 修好之后仍可能剩字符空位（Token 先满就是先满），但不许再出现
    # "字符窗口剩一大半、同时有成组资料被**字符**理由拒掉"那种形状 —— 那才是 C03 的原形。
    assert prep["budget"]["unused_tokens"] <= 40, prep["budget"]["unused_tokens"]
    refused_for_chars = [row for row in prep["omitted"] if row["reason"] in {"budget", "char_ceiling"}]
    assert not refused_for_chars or prep["budget"]["unused_chars"] < 120, (
        f"按字符理由拒了 {len(refused_for_chars)} 条，而字符窗口还剩：{prep['budget']['unused_chars']}"
    )
    # 两遍各拒一次时，报的是**最后真正拒它的那一格**（第一遍的理由留在 first_pass_reason）：
    # 只写第一遍的理由，作者就会盯着没用满的字符窗口找不到原因
    two_pass = [row for row in prep["omitted"] if row.get("first_pass_reason")]
    for row in two_pass:
        assert row["reason"] != row["first_pass_reason"], row
        assert row["reason"] == "token_budget", f"Token 先满的那一格应当被记成最终理由：{row}"


def test_a_pinned_source_does_not_raise_privileges_on_the_live_pov_entry(vault):
    """§5.2 第 1 步：固定来源仍服从视角规则，**不得提升权限** —— 在现役入口上量。

    K06 翻向之前这一格没法量：`build_context` 的视角过滤是关着的，作者点名的东西一定进包。
    翻向之后这才是真判据：作者把一条本章视角人物没被标过"知道"的事实钉进 POV 生成请求，
    它要留在清单上并写明是被范围判定拿掉的，而不是悄悄进模型输入。
    """
    from backend.context_builder import build_context

    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    lu = store.create_entity(kind="character", name="陆大有")["id"]
    chapter = _chapter(store, notes, 44, pov=wen, body="灯标下新增了一笔借款。" * 40)
    secret = store.create_fact(
        subject_entity_id=lu,
        predicate="owe",
        object_value="陆大有欠盐帮的是一笔没人提过的人情",
        status="active",
    )

    pov_bundle = build_context(
        str(notes),
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        query="借款",
        max_chars=4000,
        max_tokens=1600,
        source_ids=[f"fact:{secret['id']}"],
        scope="pov",
    )
    rows = {row["source_id"]: row for row in pov_bundle["manifest"]}
    assert f"fact:{secret['id']}" in rows, "被拿掉的那条要在清单上看得见，不许凭空消失"
    assert rows[f"fact:{secret['id']}"]["selected"] is False
    assert secret["object_value"] not in pov_bundle["model_input"], (
        "作者点名就跨过了视角闸：POV 生成拿到了本章人物不该知道的东西"
    )
    assert pov_bundle["viewer_filter_applied"] is True
    assert pov_bundle["viewer_entity_id"] == wen, "视角人物要从本章的 pov_entity_id 认出来"
    assert pov_bundle["viewer_entity_source"] == "chapter_pov"

    # 同一份请求换成作者档：读得到，且产物说清用了谁的钥匙
    author_bundle = build_context(
        str(notes),
        store,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        query="借款",
        max_chars=4000,
        max_tokens=1600,
        source_ids=[f"fact:{secret['id']}"],
        scope="author",
    )
    assert secret["object_value"] in author_bundle["model_input"]
    assert author_bundle["viewer_filter_applied"] is False


def test_a_pov_request_with_no_viewer_degrades_and_says_so(vault):
    """没写视角人物时只保留作者请求与目标场景，不能扩大到正典来源。"""
    store, notes = vault
    chapter = _chapter(store, notes, 45, pov=None, body="灯塔换了三次班。" * 30)
    person = store.create_entity(kind="character", name="灯守")
    secret = store.create_fact(
        subject_entity_id=person["id"], predicate="conceals", object_value="POV_MISSING_CANON_SECRET", status="active"
    )

    prep = prepare_task_context(store, **_request(store, notes, chapter_id=chapter["id"]))

    assert prep["purpose"] == "pov_generation", "调用方要的那一档要原样留着"
    assert prep["purpose_applied"] == "pov_missing"
    assert prep["viewer_filter_applied"] is False
    assert prep["viewer_entity_source"] == ""
    assert any(gap["kind"] == "pov_viewer_unknown" for gap in prep["coverage_gaps"]), prep["coverage_gaps"]
    assert "POV_MISSING_CANON_SECRET" not in prep["model_input"]
    assert f"fact:{secret['id']}" not in prep["model_input"]



def test_a_retrieval_snippet_never_splits_a_canon_marker(vault):
    """OPEN-031 的正面断言（片 39 处置之后）：检索摘要的窗口起点不许落在嵌块标记的中间。

    这一格原本是"现状登记"（`test_a_canon_block_whose_marker_is_cut_by_the_snippet_window_still_reaches_the_model`，
    钉的是"半截标记 ⇒ 正文照旧进模型"），它自己的 docstring 写了"读数变了就回来改口" —— 片 38 的代裁 DEC-010
    把 `_snippet` 修成不切标记，于是这一条从现状钉改成正面判据，两档都问：
    ① 查询词落在块内/块之后（以前正是这一档漏）：窗口里的标记要么完整要么根本没有，被挡那条事实的正文不进 `model_input`；
    ② 查询词落在块之前（原本就裁得动那一档）：读数不变；
    ③ 反证：两档里笔记**自己的话**都留着 —— 否则"整行干脆不给"也能骗过①，而那不是这道闸要的形状。
    """
    store, notes = vault
    wen = store.create_entity(kind="character", name="示例人物")["id"]
    lu = store.create_entity(kind="character", name="陆大有")["id"]
    secret = store.create_fact(
        subject_entity_id=lu, predicate="hide", object_value="账簿藏在灯塔底座", status="active"
    )
    store.record_cognition(lu, record_type="fact", record_id=secret["id"], stance="knows", content="自己藏的")
    chapter = _chapter(store, notes, 21, pov=wen, body="两人在栈桥上碰头，谁也没提灯座。" + "海风。" * 30)
    (notes / "目击记录.md").write_text(
        "\n".join(
            [
                "# 目击记录",
                "",
                "那一夜的账，抄在下面这块里。",
                "",
                f"<!-- storyide:fact:{secret['id']} -->",
                "账簿藏在灯塔底座",
                "",
                "后来灯座被人擦过一遍，擦的人没说话。",
                "",
            ]
        ),
        encoding="utf-8",
    )

    def ask(query):
        return prepare_task_context(
            store, **_request(store, notes, task_type="continue", chapter_id=chapter["id"], query=query, viewer_entity_id=wen)
        )

    # ① 以前正是这一档漏：窗口起点掉进标记中间
    after = ask("账簿")
    assert "账簿藏在灯塔底座" not in after["model_input"], "被挡事实的正文从检索通道回到了 POV 的模型输入"
    assert "!-- storyide:" not in after["model_input"], "模型输入里出现了半截标记（那等于判定看不见它）"
    after_rows = [row for row in after["included"] if str(row.get("path") or "") == "目击记录.md"]
    assert not after_rows, after["included"]
    dropped = [row for row in after["omitted"] if str(row.get("source_id") or "") == "note:目击记录.md"]
    # 实测形状：窗口整段落在被挡的那一块里 ⇒ 整行省略（不是静默少答），理由说得出是嵌块
    assert dropped and dropped[0]["reason"] == "scope", after["omitted"]
    assert "嵌入块" in str(dropped[0].get("detail") or ""), dropped[0]

    # ② 原本就裁得动那一档：读数一格没变（标记整段在窗口里 ⇒ 闸看得见它）
    intact = ask("那一夜的账")
    intact_rows = [row for row in intact["included"] if str(row.get("path") or "") == "目击记录.md"]
    assert intact_rows, intact["included"]
    assert "那一夜的账" in str(intact_rows[0].get("excerpt") or ""), intact_rows[0]
    assert int(intact_rows[0].get("embedded_withheld") or 0) == 1, intact_rows[0]
    assert "账簿藏在灯塔底座" not in intact["model_input"]
    # ③ 反证：裁的是那一块，不是那一行 —— 笔记自己的话在两档都还有可见的时候
    #    （①那一档这次整行落在块里，所以是"整行不给"；②这一档块前的话留着。两种都不是"整篇笔记永远不许读"）
    assert "海风" in intact["model_input"], "目标章的现场材料被顺带裁掉了"
    assert "账簿藏在灯塔底座" not in intact["model_input"], (
        "反向对照红了：标记完整时那道闸也不再裁块 ⇒ 是闸坏了，不是这一格漏了"
    )


def test_a_stale_preview_is_refused_instead_of_executing_new_content(vault):
    """§5.1：预览与实际执行复用同一产物；版本一变就失效重建并说明变化，不能拿旧预览跑新正文。"""
    store, notes = vault
    chapter = _chapter(store, notes, 43, body="旧正文：灯亮着。" * 30)
    prep = prepare_task_context(store, **_request(store, notes, task_type="continue", chapter_id=chapter["id"]))
    assert prep["preview"]["drifted"] is False

    (notes / chapter["note_path"]).write_text("新正文：灯灭了。" * 30, encoding="utf-8")
    store.update_chapter(chapter["id"], content_hash="sha256:changed", content_length=200)

    drift = check_preview(store, prep)
    assert drift["drifted"] is True
    assert {item["source_id"] for item in drift["changes"]} == {f"chapter:{chapter['id']}#scene"}, drift["changes"]
    assert drift["action"] == "rebuild"
    assert prep["fingerprint"] != drift["current_fingerprint"]


def test_the_previous_chapter_reaches_the_model_even_when_the_budget_is_tight(vault):
    """写第 N 章时，第 N-1 章的正文必须进包 —— 否则"接着写"没有可接的东西。

    2026-12-08 在真实 vault 上实测：`build_context(scope="author")` 里 47 个实体、
    46 条关系、12 条事实、7 条故事线、6 个事件把 50k 预算吃光，**9 章前文全部
    `omitted: budget`**，模型只看到当前章契约与实体表。写第 11 章时看不到第 10 章。

    成因是分桶：`chapter_text` 进 `evidence` 桶（`BUCKET_BY_TYPE`），而 `required`
    只发给 `constraints` 桶与 `priority < 0` 的来源。于是前章正文永远排在实体之后，
    预算一紧就先被截。`recent_summary` 桶留了 10% 预算，但没有任何生产者。

    这一条钉的是最小承诺：**紧预算下，最近一章的正文仍然进包**（可以截，但要报缺口）。
    """

    store, notes = vault
    previous = _chapter(store, notes, 1, body="上一章结尾：他把灯芯剪短了一截。" * 40)
    current = _chapter(store, notes, 2, body="")
    # 一堆无关资料，把 evidence 桶挤满 —— 真实 vault 的形状。
    wen = store.create_entity(kind="character", name="顾宁")["id"]
    for index in range(40):
        store.create_fact(
            subject_entity_id=wen,
            predicate="knows",
            object_value=f"无关背景第{index}条" + "。" * 200,
            status="active",
        )

    # `author_view`：POV 模式缺视角人物时只给当前现场（那是设计行为，见
    # `pov_viewer_unknown` 缺口），量不到"前章被实体挤掉"这件事。
    prep = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=current["id"],
            purpose="author_view",
            budget={"max_chars": 3000, "max_tokens": 1200},
        ),
    )
    included_ids = {item["source_id"] for item in prep["included"]}
    assert f"chapter:{previous['id']}" in included_ids, (
        "紧预算下上一章正文被挤掉了；模型没有可接的前文。"
        f"实际进包：{sorted(included_ids)}"
    )


def test_earlier_chapters_reach_the_model_as_summaries(vault):
    """更早的章节进不了全文，但必须进摘要 —— 否则长篇越写越失忆。

    2026-12-08 实测：真实 vault 写第十章时，9 章前文里只有紧邻的第九章进包，
    其余 8 章全部 `omitted: budget`。`recent_summary` 桶留了 10% 预算，
    `BUCKET_BY_TYPE` 也写了 `"chapter_summary": "recent_summary"`，
    但**没有任何生产者** —— 那个类型名全仓只出现一次，就是那张映射表。

    这一条钉的是：紧邻上一章之外的更早章节，以 `chapter_summary` 进 `recent_summary` 桶。
    """

    store, notes = vault
    chapters = [_chapter(store, notes, index, body=f"第{index}章正文。" * 60) for index in range(1, 6)]
    current = _chapter(store, notes, 6, body="")

    prep = prepare_task_context(
        store,
        **_request(
            store,
            notes,
            task_type="continue",
            chapter_id=current["id"],
            purpose="author_view",
            budget={"max_chars": 12_000, "max_tokens": 4000},
        ),
    )
    summaries = [item for item in prep["included"] if item["type"] == "chapter_summary"]
    assert summaries, (
        "更早的章节一条摘要都没进包；recent_summary 桶仍然是空的。"
        f"实际进包类型：{sorted({item['type'] for item in prep['included']})}"
    )
    assert all(item["bucket"] == "recent_summary" for item in summaries), (
        f"摘要没有进 recent_summary 桶：{[(i['type'], i['bucket']) for i in summaries]}"
    )
    # 紧邻上一章仍然走全文，不重复占摘要额度
    previous_id = chapters[-1]["id"]
    assert not any(item["source_id"] == f"chapter_summary:{previous_id}" for item in summaries), (
        "紧邻上一章已经有全文，不该再占一份摘要额度"
    )
