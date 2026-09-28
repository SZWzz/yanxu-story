"""K05 的退出条款：用 K01 的合成夹具量 §6 K05 / §7 那几句，不靠小样例说好话。

夹具本身（`tests/synthetic_novel.py`）带三样为这件事准备的东西：
>30,000 字的长章、500 条量级的混合记录、以及"每个场景哪些来源必须入选 /
哪些绝不该进模型输入"。所以这里判的是 §6 K05 的原话：

* 长章尾部必需段落进入续写包；
* 无关资料增加不挤掉指定必需项；
* 预算不足明确失败 / 部分覆盖；
* 对照续写、改写、检查、规划四类任务，不能一套固定优先级包办；
* manifest 描述的是真正发给模型的那一份。
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

from backend.context_builder import build_context  # noqa: E402
from backend.context_prep import ContextRequestError, prepare_task_context  # noqa: E402
from tests.synthetic_novel import LONG_CHAPTER_INDEX, build  # noqa: E402
from tests.synthetic_novel import MAIN_PROJECT_ID  # noqa: E402


@pytest.fixture(scope="module")
def novel(tmp_path_factory):
    root = tmp_path_factory.mktemp("k05-fixture")
    return build(root)


def _tail_marker(novel) -> str:
    """长章最后一段的开头若干字：它进没进包，用这个判最省事。"""
    body = novel.read_note(novel.chapter(LONG_CHAPTER_INDEX))
    return body[-400:-360]


def test_the_long_chapter_tail_reaches_the_continuation_pack(novel):
    """§6 K05 退出第一句：30,000 字章的**尾部**要进续写包。

    旧打包器是从头部按字符数切的 —— 于是续写要接的那一段恰恰是被切掉的，
    而 manifest 还说"这一条已入选"。
    """
    chapter = novel.chapter(LONG_CHAPTER_INDEX)
    body = novel.read_note(chapter)
    assert len(body) > 30_000, f"夹具的长章回退了：{len(body)} 字"

    prep = prepare_task_context(
        novel.main,
        task_type="continue",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        query="章末",
        purpose="author_view",
        budget={"max_chars": 6000, "max_tokens": 2400},
    )
    assert _tail_marker(novel) in prep["model_input"], "章末尾部没进续写包"
    head_row = next(row for row in prep["included"] if row["bucket"] == "current_text")
    assert head_row["locator"], "进包的是哪一段要能说出来"
    assert head_row["included_chars"] <= 6000
    # 截断必须承认：整段窗口比包里的字数长时，要写清缺哪一截
    if head_row["partial"]:
        assert head_row["missing_range"] and head_row["missing_range"]["to"] > head_row["included_chars"]


def test_the_live_entry_carries_the_scene_window_and_names_its_eyes(novel):
    """K06 翻向之后：现役入口也要端上章末现场，并自己说清这次用了谁的钥匙。

    这一格在 DEV-20260926-012 里钉的是"没翻就别装作翻了"（窗口没带、尾部也确实不在包里）。
    翻向那天它按预期红了一次，现在改成钉新契约。
    """
    chapter = novel.chapter(LONG_CHAPTER_INDEX)
    bundle = build_context(
        str(novel.notes_root),
        novel.main,
        scene="chapter_generation",
        chapter_id=chapter["id"],
        query="章末",
        max_chars=6000,
        max_tokens=2400,
        scope="author",
    )
    assert bundle["scene_window_included"] is True
    assert _tail_marker(novel) in bundle["model_input"], "开关说带了，章末那一段却不在发给模型的串里"
    # 作者档不许伪装成"已按视角过滤"
    assert bundle["viewer_filter_applied"] is False
    assert bundle["purpose_applied"] == "author_view"


def test_the_live_pov_entry_keeps_the_undisclosed_secret_out(novel):
    """§6 K06 退出第二句的生成面：夹具里那条"只受可见性限制"的秘密不许进 POV 生成输入。

    夹具专门造了这条（`status=active` 且 `visibility=pov-limited`）：它能活着走过状态筛选，
    只有范围判定挡得住。K06 之前这一格在现役入口上无从判 —— 视角过滤那时是关着的。
    """
    secret_id = novel.observations["secret_ids"]["visibility_only"]
    chapter = novel.chapter(4)
    bundle = build_context(
        str(novel.notes_root),
        novel.main,
        scene="continuity_review",
        chapter_id=chapter["id"],
        query="潮线帮",
        max_chars=9000,
        max_tokens=3600,
        scope="pov",
        viewer_entity_id=novel.entity_by_name("示例人物")["id"],
    )
    rows = {row["source_id"]: row for row in bundle["manifest"]}
    assert f"relationship:{secret_id}" in rows, "被挡下的那条要在清单上看得见"
    assert rows[f"relationship:{secret_id}"]["selected"] is False
    assert f"relationship:{secret_id}" not in bundle["model_input"]
    assert not any(token in bundle["model_input"] for token in novel.forbidden_tokens), (
        "禁止令牌从现役 POV 入口漏进了模型输入"
    )


def test_added_unrelated_records_do_not_squeeze_out_the_named_source(novel):
    """§7：无关资料再多，也不能把作者点名的那一条挤出去或截掉。"""
    chapter = novel.chapter(3)
    required = (
        novel.required_sources["人物状态"]
        + novel.required_sources["伏笔线"]
        + novel.required_sources["第3章结盟"]
    )
    prep = prepare_task_context(
        novel.main,
        task_type="continue",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        query="盐帮",
        purpose="author_view",
        fixed_source_ids=required,
        budget={"max_chars": 6000, "max_tokens": 4000},
    )
    selected = {row["source_id"]: row for row in prep["included"]}
    for source_id in required:
        assert source_id in selected, f"必需项被挤掉：{source_id}"
        assert selected[source_id]["partial"] is False, f"必需项被截了却没说：{source_id}"
    # 分层要能在**排名**上看见：必需项整体站在召回材料之前，不然"没挤掉"只是这一格运气
    required_ranks = [row["rank"] for row in prep["included"] if row["required"]]
    recalled_ranks = [row["rank"] for row in prep["included"] if not row["required"]]
    assert required_ranks and recalled_ranks, "包里没同时出现两层材料，分层判据在空转"
    assert max(required_ranks) < min(recalled_ranks), "有召回材料排到了必需项前面"
    # 夹具的规模要真的在那儿，否则这条判据是在空转
    assert len(prep["omitted"]) > 0, "500 条量级的夹具没有产生任何省略：判据没压力"


def test_the_four_task_types_do_not_share_one_priority_order(novel):
    """§6 K05 + §5.2 第 2 步：续写 / 改写 / 检查 / 规划不能一套固定优先级包办。"""
    # 用那篇 >30,000 字的长章：章短的场合"章末窗口"与"本章全文"会同一段，量不出差别
    chapter = novel.chapter(LONG_CHAPTER_INDEX)
    body = novel.read_note(chapter)
    packs = {}
    for task_type, selection in (
        ("continue", None),
        ("rewrite", {"chapter_id": chapter["id"], "start": 0, "end": 60}),
        ("check", None),
        ("plan", None),
    ):
        prep = prepare_task_context(
            novel.main,
            task_type=task_type,
            notes_root=str(novel.notes_root),
            chapter_id=chapter["id"],
            selection=selection,
            query="盐帮 灯标",
            purpose="author_view",
            budget={"max_chars": 6000, "max_tokens": 2400},
        )
        scene_row = next((row for row in prep["included"] if row["bucket"] == "current_text"), None)
        packs[task_type] = {
            "buckets": {row["bucket"] for row in prep["included"]},
            "ids": {row["source_id"] for row in prep["included"]},
            "quota": {
                bucket: value["quota_chars"] for bucket, value in prep["budget"]["buckets"].items()
            },
            "scene": (scene_row or {}).get("locator", ""),
            "scene_chars": (scene_row or {}).get("included_chars", 0),
        }
    # 额度表是 dict，不能直接塞进 set —— 比的是"四套比例是不是真的不同"
    quota_keys = {tuple(sorted(packs[key]["quota"].items())) for key in packs}
    assert len(quota_keys) == 4, "四类任务共用同一套额度"
    assert all(packs[key]["buckets"] for key in packs)
    # §5.2 第 2 步的三样窗口要真的不一样：续写端章末、重写端选段、检查端本章
    assert packs["rewrite"]["scene"] == f"0-{min(60, len(body))}", (
        f"重写没按作者选的选段取窗口：{packs['rewrite']['scene']}"
    )
    assert packs["continue"]["scene"] != packs["check"]["scene"], "续写与检查拿到同一段现场"

    def _span(locator: str) -> int:
        start, _, end = locator.partition("-")
        return int(end) - int(start)

    # 三样窗口的**设计宽度**要各不同（装进包里的字数由额度决定，那是另一格判据）
    assert _span(packs["rewrite"]["scene"]) == 60
    assert _span(packs["continue"]["scene"]) < _span(packs["check"]["scene"]) == len(body)


def test_a_selection_that_runs_past_the_end_or_backwards_is_refused(novel):
    """选段是作者给的范围，超界与反向都不能被悄悄夹成另一件事。"""
    chapter = novel.chapter(6)
    body = novel.read_note(chapter)
    with pytest.raises(ContextRequestError, match="selection"):
        prepare_task_context(
            novel.main,
            task_type="rewrite",
            notes_root=str(novel.notes_root),
            chapter_id=chapter["id"],
            selection={"chapter_id": chapter["id"], "start": 30, "end": 10},
            purpose="author_view",
        )
    clipped = prepare_task_context(
        novel.main,
        task_type="rewrite",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        selection={"chapter_id": chapter["id"], "start": len(body) - 20, "end": len(body) + 500},
        purpose="author_view",
    )
    scene_row = next(row for row in clipped["included"] if row["bucket"] == "current_text")
    assert scene_row["locator"] == f"{len(body) - 20}-{len(body)}"
    assert body[-20:] in clipped["model_input"], "夹到章末之后连那 20 字都没端出来"


def test_a_short_budget_says_so_instead_of_quietly_dropping(novel):
    """§5.2 第 5 步：必需项放不下要显式报缺口，不静默切掉关键规则。"""
    chapter = novel.chapter(LONG_CHAPTER_INDEX)
    required = novel.required_sources["第12章现场"]
    prep = prepare_task_context(
        novel.main,
        task_type="continue",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        query="灯标",
        purpose="author_view",
        fixed_source_ids=required,
        budget={"max_chars": 800, "max_tokens": 300},
    )
    gaps = [gap for gap in prep["coverage_gaps"] if gap["kind"].startswith("required_")]
    assert gaps, f"800 字装不下 30,000 字长章的必需窗口，却没报任何缺口：{prep['coverage_gaps']}"
    assert {gap["source_id"] for gap in gaps} & set(required), "缺口没点名是哪一条必需项出的事"
    assert len(prep["model_input"]) <= 800


def test_forbidden_and_cross_project_sources_never_enter_the_pack(novel):
    """§7 的禁止面：另一项目的东西与未披露的秘密都不该进模型输入。"""
    chapter = novel.chapter(4)
    prep = prepare_task_context(
        novel.main,
        task_type="check",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        query="灯标 血债",
        purpose="author_view",
        excluded_source_ids=novel.forbidden_source_ids,
        budget={"max_chars": 9000, "max_tokens": 3600},
    )
    for token in novel.forbidden_tokens:
        assert token not in prep["model_input"], f"禁止进入模型输入的内容出现了：{token}"
    listed = {row["source_id"] for row in prep["included"]}
    assert not (listed & set(novel.forbidden_source_ids)), "被排除的来源仍进了包"
    dropped = {row["source_id"]: row["reason"] for row in prep["omitted"]}
    for source_id in novel.forbidden_source_ids:
        assert dropped.get(source_id) == "excluded_by_author", (source_id, dropped.get(source_id))


def test_the_manifest_describes_the_bytes_that_are_actually_sent(novel):
    """§5.1：manifest 描述真正发给模型的内容，估算要标成估算。"""
    chapter = novel.chapter(8)
    prep = prepare_task_context(
        novel.main,
        task_type="continue",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        query="旧港",
        purpose="author_view",
        budget={"max_chars": 7000, "max_tokens": 2800},
    )
    assert prep["budget"]["estimated"] is True
    assert prep["project_id"] == MAIN_PROJECT_ID
    included = prep["included"]
    assert included, "包里一条都没有，下面的判据全是空转"
    for row in included:
        assert row["included_preview"] in prep["model_input"], (
            f"{row['source_id']} 自称进了 {row['included_chars']} 字，但它的前 32 字不在模型输入里"
        )
    # 字数要能加回真正发出去的那一串：末块被上限切掉时，这里先红
    assert sum(row["included_chars"] for row in included) + 2 * (len(included) - 1) == len(
        prep["model_input"]
    ), "manifest 声明的字数加起来不等于模型输入的字节数"
    assert prep["budget"]["used_chars"] == len(prep["model_input"])
    # 整块退让要留痕：被上限拿掉的那几条，得能在 omitted 里找到同名理由
    if prep["budget"]["reconciled_rows"]:
        reasons = {row["source_id"]: row["reason"] for row in prep["omitted"]}
        for item in prep["budget"]["reconciled_rows"]:
            assert reasons.get(item["source_id"]) == item["reason"], item
            assert reasons[item["source_id"]] in {"char_ceiling", "token_ceiling"}
    # 指纹换了输入就该换：把一条作者点名的来源固定进去，产物必须不同
    pinned = prepare_task_context(
        novel.main,
        task_type="continue",
        notes_root=str(novel.notes_root),
        chapter_id=chapter["id"],
        query="旧港",
        purpose="author_view",
        fixed_source_ids=novel.required_sources["伏笔线"][:1],
        budget={"max_chars": 7000, "max_tokens": 2800},
    )
    assert pinned["fingerprint"] != prep["fingerprint"]
