"""Automatic consultations use the main model's real tool call and the child ledger."""
import pytest

from backend.agent_child_policy import DELEGATION_TOOLS
from backend.agent_contracts import public_child_run
from backend.agent_core.messages import get_current_tools
from core_script import CoreScript
from test_agent_creative_team import service_run


TASK = "帮我构思这一章。父亲之前一心要她走，晚饭时却把车票藏了，读起来有点假。"
ADVICE = "先给父亲一个推迟告别的理由。"
READ = "delegate_readonly_analysis"
AGENT = {"agent_id": "winter", "name": "晚风", "specialties": ["离别心理", "亲子冲突"],
         "allowed_tools": ["read_chapter"], "max_requests": 2}


def with_chapter(args):
    def bind_chapter(service, store, sid):
        args["material_refs"] = [store.story_store.list_chapters()[0]["id"]]
    return bind_chapter


def consult(tmp_path, *, prefs=None, text=TASK, expert=None, **kwargs):
    args = {"instruction": "父亲藏票与之前的态度如何衔接？", "tools": ["read_chapter"],
            **(expert if expert is not None else {"custom_agent_id": "winter"})}
    return service_run(tmp_path, {"mode": "auto"} if prefs is None else prefs, text=text, setup=with_chapter(args),
                       parent_tools=[READ], parent_args={READ: args}, child_outputs=[ADVICE],
                       chapter=True, agents=[AGENT], drive_children=True, **kwargs)


@pytest.mark.parametrize("text", [TASK, "全书核对时间线和人物动机", "核对全书时间线和人物动机"])
def test_no_experts_are_preallocated_before_the_main_model_asks(tmp_path, text):
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text=text, agents=[AGENT])
    assert turn["status"] == "succeeded" and not rows and len(scripts) == 1
    assert "creative_team_result" not in turn["context"]
    first = scripts[0].calls[0]
    assert READ in {t.name for t in get_current_tools(first.messages)}
    assert "离别心理" in str(first) and "expert_character" in str(first)
    assert "expert_structure" in str(first) and "expert_world" in str(first)


@pytest.mark.parametrize("proactive", [False, True])
def test_model_can_ask_one_project_expert_from_the_blueprint_and_resume(tmp_path, proactive):
    turn, rows, scripts = consult(tmp_path, proactive=proactive)
    assert turn["status"] == "succeeded", turn.get("error_message")
    assert len(rows) == 1, (turn["status"], str(scripts[0].calls[-1])[-400:])
    row = rows[0]
    assert row["status"] == "succeeded" and row["budget_reserved"] == 2
    assert row["options"]["custom_agent_id"] == "winter" and row["options"]["role"] == "晚风"
    assert public_child_run(row)["expert_kind"] == "project"
    assert "custom_agent_id" not in public_child_run(row)
    assert set(row["tools"]) == {"read_chapter"}
    assert ADVICE in str(scripts[-1].calls[-1])
    assert "creative_team_result" not in turn["context"]
    declared = {t.name for t in get_current_tools(scripts[0].calls[0].messages)}
    assert declared.intersection(DELEGATION_TOOLS) == {READ}
    assert not declared.intersection({"stage_blueprint_proposal", "write_chapter", "run_bash"})


@pytest.mark.parametrize("expert", [{"subagent_type": "expert_character"}, {"role": "离别心理顾问"}])
def test_automatic_builtin_and_temporary_expert_stay_within_one_round(tmp_path, expert):
    turn, rows, scripts = consult(tmp_path, expert=expert)
    assert turn["status"] == "succeeded" and len(rows) == 1, turn.get("error_message")
    row = rows[0]
    assert row["options"]["role"] == expert.get("role", "人物心理专家")
    assert public_child_run(row).get("expert_kind") == ("builtin" if "subagent_type" in expert else None)
    assert row["budget_reserved"] == 3 and row["profile"] == "readonly-analysis"
    assert ADVICE in str(scripts[-1].calls[-1])


def test_legacy_named_role_does_not_impersonate_builtin():
    row = {"options": {"role": "人物心理专家", "subagent_type": "expert_character"}}
    assert "expert_kind" not in public_child_run(row)
    row["options"]["builtin_expert"] = True
    assert public_child_run(row)["expert_kind"] == "builtin"


def test_main_model_can_consult_two_independent_experts_in_one_batch(tmp_path, monkeypatch):
    # CoreScript normally emits the same args for every call of a given tool.
    original = CoreScript._next_message

    def two_questions(self, context):
        message = original(self, context)
        if self.call_tools == [READ, READ] and len(message.content) == 2:
            message.content[1].arguments.update(
                subagent_type="expert_suspense", instruction="哪一句过早暴露了车票的下落？",
            )
        return message

    monkeypatch.setattr(CoreScript, "_next_message", two_questions)
    evidence = "删掉第二句的抽屉特写。"
    args = {"subagent_type": "expert_character", "instruction": "父亲的转变缺了哪一步？",
            "tools": ["read_chapter"]}
    turn, rows, scripts = service_run(
        tmp_path, {"mode": "auto"}, text=TASK + "另外读者好像一下子就猜到了。", chapter=True,
        parent_tools=[READ, READ], parent_args={READ: args}, setup=with_chapter(args),
        child_outputs=[ADVICE, evidence], routing="routed", drive_children=True,
    )
    assert turn["status"] == "succeeded"
    assert {row["options"]["role"] for row in rows} == {"人物心理专家", "伏笔与悬念专家"}
    assert len(rows) == 2 and all(row["status"] == "succeeded" for row in rows)
    assert all(row["budget_reserved"] == 3 for row in rows)
    assert all(note in str(scripts[-1].calls[-1]) for note in (ADVICE, evidence))
    assert all(note not in str(child.calls[0]) for child in scripts[1:3] for note in (ADVICE, evidence))


def test_routed_brainstorm_declares_experts_on_the_first_call(tmp_path):
    turn, rows, scripts = consult(tmp_path, routing="routed", expert={"subagent_type": "expert_character"})
    first = scripts[0].calls[0]
    assert READ in {t.name for t in get_current_tools(first.messages)}
    assert "expert_character" in str(first)
    assert len(rows) == 1 and turn["status"] == "succeeded"


@pytest.mark.parametrize("text", ["帮我重新想一下第三卷，感觉中间有点疲软。", "父亲劝她走又藏车票，读起来有点假。"])
def test_ordinary_chat_without_blueprint_preferences_can_still_ask_an_expert(tmp_path, text):
    turn, rows, scripts = consult(tmp_path, text=text, prefs={}, routing="routed",
                                  expert={"subagent_type": "expert_structure"})
    first = scripts[0].calls[0]
    assert "expert_structure" in str(first) and READ in {t.name for t in get_current_tools(first.messages)}
    assert len(rows) == 1 and turn["status"] == "succeeded" and ADVICE in str(scripts[-1].calls[-1])


def test_model_cannot_enlist_a_character_as_a_project_expert(tmp_path):
    actor = {"agent_id": "protagonist", "name": "郁明", "role_kind": "character", "specialties": ["藏票"]}
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text=TASK, agents=[actor],
                                     parent_tools=[READ], parent_args={READ: {
                                         "instruction": "分析人物", "custom_agent_id": "protagonist",
                                     }})
    assert not rows and turn["status"] == "succeeded"
    assert "郁明" not in str(scripts[0].calls[0])


@pytest.mark.parametrize("text, proactive", [(TASK, False), ("看看资料有没有矛盾", True)])
def test_catalog_and_execution_respect_exclusion_without_turning_off_everyone(tmp_path, text, proactive):
    turn, rows, scripts = consult(tmp_path, text=text, proactive=proactive,
                                  prefs={"mode": "auto", "exclude_agent_ids": ["winter"]})
    first = scripts[0].calls[0]
    assert "离别心理" not in str(first) and "expert_character" in str(first)
    assert READ in {t.name for t in get_current_tools(first.messages)}
    assert not rows and turn["status"] == "succeeded"


def test_team_setting_does_not_force_invites_or_staged_delegation(tmp_path):
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text="请生成全书大纲", proactive=True)
    first = scripts[0].calls[0]
    assert turn["status"] == "succeeded" and not rows
    assert "Team collaboration mode is active" not in str(first)
    assert {t.name for t in get_current_tools(first.messages)}.intersection(DELEGATION_TOOLS) == {READ}


def test_scoped_book_settings_never_invite_experts_or_advertise_unavailable_tools(tmp_path):
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text="请生成蓝图", proactive=True)
    first = scripts[0].calls[0]
    assert turn["status"] == "succeeded" and not rows
    assert turn["context"]["_book_settings"]["mode"] == "compose"
    declared = {t.name for t in get_current_tools(first.messages)}
    assert "stage_blueprint_proposal" in declared
    assert not declared.intersection(DELEGATION_TOOLS)
    assert "创作按需协作" not in str(first)
    assert "Team collaboration mode is active" not in str(first)


def test_expert_cannot_request_tools_outside_personal_allowlist(tmp_path):
    _, rows, _ = consult(tmp_path, expert={"custom_agent_id": "winter", "tools": ["read_blueprint"]})
    assert not rows


def test_automatic_consultation_retains_only_the_author_requested_proposal(tmp_path):
    turn, rows, scripts = service_run(tmp_path, {"mode": "auto"}, text="请生成全书大纲，解决父亲藏票的矛盾。")
    declared = {t.name for t in get_current_tools(scripts[0].calls[0].messages)}
    assert {READ, "stage_blueprint_proposal"}.issubset(declared)
    assert not declared.intersection({"delegate_staged_task", "write_chapter", "write_story_fact"})
    assert not rows and turn["status"] == "succeeded"


@pytest.mark.parametrize("kind,role,question", [
    ("expert_deai", "去 AI 味专家", "本章这几段很有AI味，帮我找一下哪里像套话。"),
    ("expert_style_consistency", "文风一致性检查专家", "本章和前章像换了个人写，文风还一致吗？"),
])
def test_prose_experts_available_to_parent_without_forcing_a_review(tmp_path, kind, role, question):
    turn, rows, scripts = consult(tmp_path, text=question, prefs={}, routing="routed",
                                  expert={"subagent_type": kind})
    assert kind in str(scripts[0].calls[0]) and role in str(scripts[0].calls[0])
    assert len(rows) == 1 and rows[0]["options"]["role"] == role
    assert public_child_run(rows[0])["expert_kind"] == "builtin"
    assert turn["status"] == "succeeded" and ADVICE in str(scripts[-1].calls[-1])


@pytest.mark.parametrize("kind", ["expert_deai", "expert_style_consistency", "expert_character"])
def test_automatic_prose_review_reads_the_editor_selection_only_for_prose_experts(tmp_path, kind):
    args = {"instruction": "核对此处。", "tools": ["read_chapter"], "subagent_type": kind}
    text = "选段还没保存，风吹着那盏灯。"
    turn, rows, scripts = service_run(
        tmp_path, {}, text="看看我选的这句。", chapter=True, quotes=[{"text": text}],
        parent_tools=[READ], parent_args={READ: args}, setup=with_chapter(args),
        child_outputs=[ADVICE], routing="routed", drive_children=True,
    )
    assert turn["status"] == "succeeded" and len(rows) == 1
    assert (text in str(scripts[1].calls[0])) == (kind != "expert_character")


@pytest.mark.parametrize("prefs", [{}, {"mode": "auto"}])
@pytest.mark.parametrize("kind,request_text,hidden", [
    ({"custom_agent_id": "winter"}, "这次不要请晚风，帮我看看这一段。", "离别心理"),
    ({"subagent_type": "expert_deai"}, "不要请去 AI 味专家，分析一下人物。", "expert_deai"),
    ({"subagent_type": "expert_style_consistency"}, "别让文风一致性检查专家参与。核对一下后果。", "expert_style_consistency"),
])
def test_declined_invitee_is_hidden_and_cannot_be_dispatched_by_a_model(tmp_path, prefs, kind, request_text, hidden):
    turn, rows, scripts = consult(tmp_path, text=request_text, prefs=prefs, routing="routed", expert=kind)
    assert not rows, [r["options"]["role"] for r in rows]
    first = str(scripts[0].calls[0])
    assert hidden not in first and "expert_character" in first
    assert turn["status"] == "succeeded"
