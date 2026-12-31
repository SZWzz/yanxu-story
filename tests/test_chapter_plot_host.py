"""Author review precedes prose. These tests never use a live provider."""

import pytest

from backend.agent_service import _artifact_spec, _write_placement


def test_node_link_only_in_plot():
    from backend.agent_links import blueprint_link, plot_link

    assert plot_link("c", graph_id="g", node_id="n") == ("yanxu://plot/chapter/c?graph=g&node=n")
    assert blueprint_link("chapter:c", tab="plot") is None
    assert plot_link("c", node_id="n") is None
    assert plot_link("c", graph_id="../g") is None
    assert plot_link("../c") is None


def test_plot_preview_is_never_a_manuscript():
    for phase in ("plan", "edit"):
        assert (
            _artifact_spec(
                {
                    "chapter_id": "a",
                    "context": {
                        "workflow": "continue_chapter",
                        "_plot_phase": phase,
                    },
                }
            )
            is None
        )


def test_plot_rewrite_binds_version_and_replaces_not_appends():
    spec = _artifact_spec(
        {
            "chapter_id": "a",
            "context": {
                "workflow": "continue_chapter",
                "_plot_phase": "rewrite",
                "_plot_confirmation_id": "c",
                "_plot_graph_id": "g",
                "_plot_revision": 6,
                "_plot_route_id": "r",
            },
        }
    )
    assert _write_placement(spec["source_manifest"])[0] == "replace"
    assert spec["source_manifest"]["plot_confirmation_id"] == "c"
    assert spec["source_manifest"]["plot_revision"] == 6


@pytest.mark.parametrize(
    ("text", "mode"),
    [
        ("帮我写第十二章", "continue"),
        ("重写这一章的剧情", "rewrite"),
        ("按蓝图续写本章", "continue"),
        ("请起草第 3 章正文", "continue"),
        ("写下一章", "continue"),
        ("写第十二章的蓝图", ""),
        ("给这章润色一下", ""),
        ("只帮我分析这一章，不写正文", ""),
        ("我应该怎么写第十二章？", ""),
        ("续写这句话", ""),
        ("起草第一章开篇草稿并整理陈灯的角色设定提案", ""),
        ("整章重写", "rewrite"),
        ("我想按章节蓝图整章重写，保留下一章开头的伏笔。", "rewrite"),
        ("整章重起，承接上一章结尾。", "rewrite"),
        ("请重写整章，保留第四章开头的伏笔。", "rewrite"),
        ("整章重写，还是续写？", ""),
        ("写第七章的第一段", ""),
        ("按照第二章蓝图，帮我完成这一章正文", "continue"),
        ("请帮我生成第六章到第八章", "continue"),
        ("替我写一章", "continue"),
        ("生成下一章的标题", ""),
        ("暂时不要生成正文，分析人物行动", ""),
        ("帮我写一下第二章", "continue"),
        ("写完第九章", "continue"),
        ("撰写新的一章", "continue"),
        ("帮我重写一下第四章", "rewrite"),
        ("别续写这一章，先分析人物逻辑", ""),
        ("先不写第七章", ""),
        ("不要生成第二章，先给我三条建议", ""),
        ("帮我讨论「写第八章」这个说法", ""),
        ("先生成第一章蓝图，再续写第一章", "continue"),
        ("写第八章的剧情梗概", ""),
        ("写一下这一章的提纲", ""),
        ("先试写第一章三百字，看看她的语气，不做大纲", ""),
        ("只试写第 2 章 300 字的对白", ""),
        ("试写本章父女吃饭那场戏", ""),
        ("试写第三章的一小段", ""),
        ("先写第一章的一场戏", ""),
        ("试写第一章几百字，不用写整章", ""),
        ("试写第一章一场戏，不用编排整章", ""),
        ("先写第一章，里面有一场戏是两人见面", "continue"),
        ("先写第三章，共三千字", "continue"),
        ("试写完整的第一章，三千字", "continue"),
        ("请试写第一章完整正文，三千字", "continue"),
        ("先试写一段，再写完整的第一章", "continue"),
        ("写第六章，3000 字左右", "continue"),
        ("重写第一章，保留第一场戏", "rewrite"),
        ("写第一章，女儿说「先试写一段」", "continue"),
    ],
)
def test_plot_scope(text, mode):
    from backend.agent_plot_flow import plot_intent

    assert plot_intent(text) == mode


@pytest.mark.parametrize("workflow", [None, "continue_chapter"])
def test_plan_explicit_whole_rewrite_with_adjacent_chapter_constraints_still_needs_confirmation(workflow):
    from backend.agent_plot_flow import bind_plot_request, planning_mode, plot_intent

    prompt = (
        "请根据《第三章 风筝来信》的章节蓝图编排剧情图，等我确认后再起草正文。"
        " 本章已存在旧版正文，准备按蓝图整章重写。请承接第二章结尾阿青收起风筝，"
        "保留第四章开头所需的伏笔，尽量用 3 个场景。请直接提交可供我确认的本章剧情图。"
    )
    context = {"workflow": workflow} if workflow else {}
    assert plot_intent(prompt) == "rewrite"
    assert planning_mode(prompt, context) == "rewrite"
    bind_plot_request(None, "p", "s", "ch3", prompt, context, None)
    assert context["_plot_mode"] == "rewrite" and context["_plot_phase"] == "plan"
    assert "_plot_confirmation_id" not in context


@pytest.mark.parametrize("addition", [
    "不整章重写，请从原文末尾续写。", "不要按蓝图整章重写。", "暂不重写整章。",
    "角色在信里写下「整章重写」。", "整章重写合适吗？", "先讨论整章重写的利弊。",
    "是否需要整章重写？", "重写整章的开头。", "只改第三章开头，保留第四章开头的伏笔。",
])
def test_planning_does_not_promote_mentions_or_excerpts_to_whole_chapter_rewrites(addition):
    from backend.agent_plot_flow import planning_mode, plot_intent

    assert plot_intent(addition) != "rewrite"
    prompt = "请根据《第三章 整章重写》的章节蓝图编排剧情图，等我确认后再起草正文。" + addition
    assert planning_mode(prompt, {"workflow": "continue_chapter"}) == "continue"


def test_trial_excerpt_only_skips_planning_in_chat():
    from backend.agent_plot_flow import bind_plot_request, planning_mode

    prompt = "先试写第一章三百字，不要编排剧情图。"
    context = {}
    bind_plot_request(None, "p", "s", "ch", prompt, context, None)
    assert "_plot_phase" not in context
    assert planning_mode(prompt, {"workflow": "continue_chapter"}) == "continue"
    assert planning_mode(prompt, {"_plot_range": ["a", "b"]}) == "continue"
    assert planning_mode("先试写一段，再生成剧情图", {}) == "continue"
    assert planning_mode("先试写第一章三百字，不要先生成剧情图。", {}) == ""
    assert planning_mode("只试写这一场。备选想法「画剧情图」", {}) == ""
    material = "只试写这一场。围绕《编排第一章剧情图》的备选想法「改剧情图，再起草」"
    bind_plot_request(None, "p", "s", "ch", material, context, None)
    assert "_plot_phase" not in context
    assert planning_mode(material, {"author_workflow_source": {"kind": "outline_draft"}}) == ""


def test_browser_cannot_assert_plot_confirmation():
    from backend.agent_service import AgentService

    assert not AgentService._author_context_fields(
        {
            "_plot_confirmation_id": "forged",
            "_plot_phase": "draft",
            "plot_confirmation_id": "forged",
            "plot_approved": True,
        }
    )


def test_plot_api_is_registered_and_scoped(tmp_path, monkeypatch):
    from test_story_blueprint_api import client as isolated_client, _project, _chapter

    gen = isolated_client.__wrapped__(monkeypatch, tmp_path)
    with_context = next(gen)
    try:
        _project(with_context)
        _project(with_context, "beta")
        _, ch = _chapter(tmp_path)
        path = "/api/story/plot-graphs"
        response = with_context.post(
            path,
            params={"project_id": "alpha"},
            json={
                "chapter_id": ch["id"],
                "operation_id": "draft-1",
                "title": "渡口",
            },
        )
        assert response.status_code == 200, response.text
        row = response.json()
        assert row["chapter_id"] == ch["id"]
        assert with_context.get(f"{path}/{row['id']}?project_id=beta").status_code == 404
        assert with_context.get(path, params={"chapter_id": ch["id"], "project_id": "alpha"}).json()["items"]
        assert (
            with_context.post(
                path,
                params={"project_id": "alpha"},
                json={
                    "chapter_id": ch["id"],
                    "operation_id": "draft-2",
                    "building": True,
                },
            ).status_code
            == 422
        )
    finally:
        gen.close()
