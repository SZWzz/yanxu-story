"""K06 §6 退出条件的两句，端到端量：

1. 「禁止信息不会由 search/read_file/read_chapter 或旧历史重新进入当前 POV 生成输入」——
   前三条路径在 DEV-20260926-013 里已接上同一处范围判定；这里量**旧历史**那半句：
   上一回合用作者的钥匙读进来的东西，不能因为「它已经在会话历史里」就跟着进本轮 POV 输入。
2. 「端到端 stub Provider 捕获的实际输入与 manifest 对得上」—— 前几片只有单元级证据
   （`used_chars == len(model_input)`）。这里让**真**模型路径（`submit_message` → harness →
   provider → 桩服务）去调 `get_current_context`，再看桩服务收到的那一格里
   清单声明的字节与实际发出的字节是不是同一份。

`tests/stub_openai_server.py` 是协议桩，不是模型：它只证明管线，不证明生成质量。
"""

from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))

from backend.agent_memory import AgentMemoryStore  # noqa: E402
from backend.agent_service import AgentService  # noqa: E402
from backend.agent_tools import scope_history_for_turn  # noqa: E402
from backend.ai import update_model_settings  # noqa: E402
from backend.story_state import StoryStateStore  # noqa: E402
from backend.utils import save_note  # noqa: E402
from stub_openai_server import StubProvider, requests_seen  # noqa: E402

SECRET = "示例人物乙把钥匙藏进了灯座的夹层"


def _novel(tmp_path):
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    notes = tmp_path / "notes"
    notes.mkdir(parents=True, exist_ok=True)
    shen = store.create_entity(kind="character", name="示例人物")["id"]
    ahe = store.create_entity(kind="character", name="示例人物乙")["id"]
    body = "# 第1章\n\n灯塔熄了一刻，甲板上只剩风声。\n"
    save_note(str(notes), "章节/0001.md", body)
    chapter = store.create_chapter(
        note_path="章节/0001.md", title="第1章 灯灭之夜", status="drafting", pov_entity_id=shen
    )
    store.update_chapter(chapter["id"], content_hash="k06-h", content_length=len(body))
    secret = store.create_fact(
        subject_entity_id=ahe, predicate="hid", object_value=SECRET, status="active"
    )
    store.record_cognition(ahe, record_type="fact", record_id=secret["id"], stance="knows", content="在夹层")
    return store, notes, shen, ahe, chapter, secret


def _read_payload(store, record, *, value: str) -> dict:
    """上一回合（作者档）从 search 读回来的那一份：今天它长这样。"""

    return {
        "project_id": store.project_id,
        "query": "钥匙",
        "scope": {"purpose_applied": "author_view", "filtered": False},
        "results": [{"id": record["id"], "type": "fact", "label": "hid", "object_value": value}],
        "withheld": [],
    }


def _tool_message(payload: dict, *, call_id: str = "call_1") -> dict:
    """按**会话列里真实存的样子**造：回包在 `content` 那段文本里，
    `details` 只是 `{"kind": "ok"}` 这样的状态信封（量出来的形状，不是猜的）。
    """

    return {
        "role": "toolResult",
        "tool_call_id": call_id,
        "tool_name": "search_story",
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False)}],
        "is_error": False,
        "details": {"kind": "ok"},
    }


def _message_text(message: dict) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(str(block.get("text") or "") for block in content if isinstance(block, dict))
    return str(content or "")


def test_a_wider_scope_read_does_not_ride_history_into_a_pov_turn(tmp_path):
    """§6 K06：本回合按 POV 读，历史里那条作者档读回来的要被换成占位说明。"""
    store, _notes, shen, _ahe, _chapter, secret = _novel(tmp_path)
    history = [
        {"role": "user", "content": [{"type": "text", "text": "接着上一章往下写"}]},
        _tool_message(_read_payload(store, secret, value=SECRET)),
    ]

    kept, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=shen,
        story_position_id=None,
    )

    dumped = json.dumps(kept, ensure_ascii=False)
    assert SECRET not in dumped, "秘密从旧历史原样带回本轮 POV 输入"
    assert secret["id"] not in dumped, "连「读过这一条」的指认都不该留下：那条 id 本身就是线索"
    assert [item["kind"] for item in actions] == ["history_withheld"], actions
    # 结构必须仍是合法的一轮：角色序列与配对不动，只换内容
    assert [item["role"] for item in kept] == ["user", "toolResult"]
    assert kept[1]["tool_call_id"] == "call_1", "换内容不许把工具调用的配对改掉（provider 会当坏请求拒收）"
    assert "withheld_by_history_scope" in kept[1]["content"][0]["text"]


def test_missing_pov_does_not_report_withheld_history_when_history_is_empty(tmp_path):
    store, _notes, _shen, _ahe, _chapter, _secret = _novel(tmp_path)

    kept, actions = scope_history_for_turn(
        store,
        [],
        purpose_applied="pov_missing",
        viewer_entity_id=None,
        story_position_id=None,
    )

    assert kept == []
    assert actions == [], "空历史没有材料可 withheld，不应产出误导性的审计事件"


def test_missing_pov_keeps_dialogue_context_but_drops_tool_calls_and_results(tmp_path):
    """无 POV 时不读故事资料，但同一会话的自然语言对话仍要能续上。"""
    store, _notes, _shen, _ahe, _chapter, secret = _novel(tmp_path)
    history = [
        {"role": "user", "content": [{"type": "text", "text": "可以，按照你的设定来"}]},
        {
            "role": "assistant",
            "content": [
                {"type": "text", "text": "我建议按方案一补充东蔷与煞气的设定。"},
                {"type": "toolCall", "id": "read-secret", "name": "get_current_context", "arguments": {}},
            ],
            "stop_reason": "toolUse",
        },
        {
            "role": "toolResult",
            "tool_call_id": "read-secret",
            "tool_name": "get_current_context",
            "content": [{"type": "text", "text": SECRET}],
        },
    ]

    kept, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_missing",
        viewer_entity_id=None,
        story_position_id=None,
    )

    serialized = json.dumps(kept, ensure_ascii=False)
    assert "可以，按照你的设定来" in serialized
    assert "我建议按方案一补充东蔷与煞气的设定。" not in serialized
    assert "[历史回答因知识范围变化而省略]" in serialized
    assert "read-secret" not in serialized
    assert "get_current_context" not in serialized
    assert SECRET not in serialized
    assert all(item["role"] != "toolResult" for item in kept)
    assert {item["kind"] for item in actions} == {"history_prose_withheld", "history_withheld"}


def test_allowed_misbelief_in_history_is_projected_without_canonical_text(tmp_path):
    store, _notes, shen, _ahe, _chapter, fact = _novel(tmp_path)
    store.record_cognition(
        shen,
        record_type="fact",
        record_id=fact["id"],
        stance="misbelieves",
        content="BELIEF_钥匙在窗台",
    )
    history = [_tool_message(_read_payload(store, fact, value=SECRET))]

    kept, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=shen,
        story_position_id=None,
    )

    serialized = json.dumps(kept, ensure_ascii=False)
    assert "BELIEF_钥匙在窗台" in serialized
    assert SECRET not in serialized
    assert "人物认知状态：误解（misbelieved）" in serialized
    assert [item["kind"] for item in actions] == ["history_projected"], actions


def test_a_known_record_in_history_keeps_the_belief_projection(tmp_path):
    """允许重用的历史也要保留认知标签，不能把正典回包原样送回去。"""
    store, _notes, shen, _ahe, _chapter, _secret = _novel(tmp_path)
    known = store.create_fact(
        subject_entity_id=shen, predicate="owe", object_value="盐帮欠的是血债", status="active"
    )
    store.record_cognition(shen, record_type="fact", record_id=known["id"], stance="knows", content="血债")
    payload = _read_payload(store, known, value="盐帮欠的是血债")
    history = [{"role": "user", "content": [{"type": "text", "text": "继续"}]}, _tool_message(payload)]

    kept, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=shen,
        story_position_id=None,
    )

    serialized = json.dumps(kept, ensure_ascii=False)
    assert "血债" in serialized
    assert "盐帮欠的是血债" not in serialized
    assert [item["kind"] for item in actions] == ["history_projected"], actions


def test_assistant_prose_from_an_unknown_policy_branch_is_neutralized(tmp_path):
    """Legacy assistant prose has no trustworthy source policy and cannot enter POV history."""
    store, _notes, shen, _ahe, _chapter, _secret = _novel(tmp_path)
    history = [
        {"role": "user", "content": [{"type": "text", "text": "钥匙藏在哪？"}]},
        {"role": "assistant", "content": [{"type": "text", "text": f"我记得是：{SECRET}。"}]},
    ]

    kept, actions = scope_history_for_turn(
        store,
        history,
        purpose_applied="pov_generation",
        viewer_entity_id=shen,
        story_position_id=None,
    )

    assert SECRET not in json.dumps(kept, ensure_ascii=False)
    assert kept[1]["content"][0]["text"] == "[历史回答因知识范围变化而省略]"
    assert [item["kind"] for item in actions] == ["history_prose_withheld"], actions


def test_a_wider_read_lands_in_history_and_the_next_pov_turn_does_not_carry_it(tmp_path):
    """两句合到一条真回合物件上量：同一会话两回合。

    第 1 回合是作者档，`search_story` 把秘密读进历史；第 2 回合改按 POV 读。
    断言分两头：第 1 回合的**续跑那一趟**里确实有秘密（证明这格以前真的会漏，
    不是拿空历史骗绿），第 2 回合送到 provider 的那一份里没有秘密，
    且占位说明在 —— 历史的一轮结构不许被擦坏（provider 会当坏请求拒收）。
    """
    store, _notes, _shen, _ahe, chapter, secret = _novel(tmp_path)
    root = tmp_path / "project"
    root.mkdir(parents=True, exist_ok=True)
    plan = [[{"id": "call_search_1", "function": {"name": "search_story", "arguments": {"query": "钥匙"}}}]]
    with StubProvider(text="记下了。", tool_plan=plan) as stub:
        update_model_settings(
            store, provider="openai", base_url=stub.base_url, model="stub-writer", api_key="sk-stub-test"
        )
        service = AgentService(
            lambda _pid: store,
            lambda _pid: _notes,
            workspace_root_provider=lambda _pid: root,
        )

        async def exercise():
            session = service.create_session("alpha")
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-author",
                content="查一下钥匙那条记录",
                context={"scope": "author"},
            )
            for _ in range(900):
                if service.timeline("alpha", session["id"])["turns"][0]["status"] == "succeeded":
                    break
                await asyncio.sleep(0.01)
            first_turn_requests = len(requests_seen())
            # 第二回合是一趟**绑了本章**的 POV 生成：视角人物从本章的 pov_entity_id 认出来。
            # 不绑章的那趟按定义无从判视角（产物要报 `pov_viewer_unknown`），不是这一格的场景。
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-pov",
                content="接着写这一段",
                context={"scope": "pov", "chapter_id": chapter["id"]},
            )
            for _ in range(900):
                timeline = service.timeline("alpha", session["id"])
                if len(timeline["turns"]) >= 2 and timeline["turns"][1]["status"] == "succeeded":
                    return timeline, first_turn_requests
                await asyncio.sleep(0.01)
            raise AssertionError("第二回合没有在预期时间内进入终态")

        timeline, first_turn_requests = asyncio.run(exercise())

    bodies = [item["body"] for item in requests_seen()]
    assert [turn["status"] for turn in timeline["turns"][:2]] == ["succeeded", "succeeded"], timeline
    # `search_story` 的回包本来就不带 `object_value`，所以这一格的泄漏不是那句秘密，
    # 而是**指向它的那条 id**：模型拿着 id 就能再问一次，而"存在这么一条"本身就已经揭露了。
    marker = secret["id"]
    in_turn_one = any(marker in json.dumps(body, ensure_ascii=False) for body in bodies[:first_turn_requests])
    assert in_turn_one, "第 1 回合的历史里本来就没有这条指认：这一判据在空转，测不到'带回'那一格"
    second_turn_bodies = bodies[first_turn_requests:]
    assert second_turn_bodies, "第 2 回合没向 provider 发过请求"
    assert not any(marker in json.dumps(body, ensure_ascii=False) for body in second_turn_bodies), (
        "旧历史把上一回合作者档读到的那条指认带进了本轮 POV 输入"
    )
    assert not any(SECRET in json.dumps(body, ensure_ascii=False) for body in second_turn_bodies)
    assert any("withheld_by_history_scope" in json.dumps(body, ensure_ascii=False) for body in second_turn_bodies), (
        "被挡下的那一格要留下说明：悄悄删历史等于让模型以为自己从没读过"
    )
    # 挡历史这件事要在作者端看得见：走 `timeline()` 这条公开面（公开投影里那一格叫 `type`，
    # 不是 store 内部的 `event_type` —— 按内部字段名断言会永远查不到）
    events = [event for event in timeline["events"] if event.get("type") == "history_scope"]
    assert events, f"宿主挡了历史但作者端查不到：{[e.get('type') for e in timeline['events']]}"
    assert events[-1]["status"] == "withheld", events[-1]
    assert events[-1]["payload"]["scope"]["viewer_entity_source"] == "chapter_pov", events[-1]
    assert any(row["kind"] == "history_withheld" for row in events[-1]["payload"]["actions"]), events[-1]


def test_the_context_a_stub_provider_actually_received_matches_its_manifest(tmp_path):
    """§6 K06 退出第一句：桩服务收到的那一格 = 清单声明的那一份（走真模型路径）。"""
    store, _notes, shen, _ahe, chapter, secret = _novel(tmp_path)
    root = tmp_path / "project"
    root.mkdir(parents=True, exist_ok=True)
    save_note(str(root), "章节/0001.md", "# 第1章\n\n灯塔熄了一刻，甲板上只剩风声。\n")

    plan = [[{"id": "call_ctx_1", "function": {"name": "get_current_context", "arguments": {}}}]]
    with StubProvider(text="看到了，接着写。", tool_plan=plan) as stub:
        update_model_settings(
            store, provider="openai", base_url=stub.base_url, model="stub-writer", api_key="sk-stub-test"
        )
        service = AgentService(lambda _pid: store, lambda _pid: root)

        async def exercise():
            session = service.create_session("alpha")
            context = {
                "chapter_id": chapter["id"],
                "scope": "pov",
                "selection": "甲板上只剩风声。",
                "query": "接着写这一段",
                "context_char_budget": 9_000,
            }
            preview = service.preview_context("alpha", session["id"], context=context)
            context.update(
                context_preparation_id=preview["preparation_id"],
                context_fingerprint=preview["fingerprint"],
            )
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-k06-manifest",
                content="接着写这一段",
                context=context,
            )
            for _ in range(900):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        turn = asyncio.run(exercise())

    assert turn["status"] == "succeeded", turn
    bodies = [item["body"] for item in requests_seen()]
    # 防自己造一条空转的判据：这一回合必须真的**跑过两趟**模型请求（第一趟要工具，第二趟带结果）
    assert len(bodies) >= 2, f"没看到工具往返，桩服务只收到 {len(bodies)} 趟：{bodies}"
    tool_messages = [
        message
        for body in bodies
        for message in body.get("messages", [])
        if message.get("role") in {"tool", "toolResult"}
    ]
    assert tool_messages, "桩服务没收到工具回包：这一回合根本没走 get_current_context"
    payload = json.loads(_message_text(tool_messages[-1]))
    assert payload["manifest"], "清单是空的：下面的对账全是空转"
    assert "灯塔熄了一刻" in payload["model_input"], "本章正文根本没送到 provider，对账无从谈起"
    assert payload["scope"] == "pov"
    assert payload["scope_applied"] == "pov_generation", "视角档没被真的用上：入口又偷偷回到作者档"
    assert payload["viewer_entity_id"] == shen
    assert payload["budget"]["used_chars"] == len(payload["model_input"]), "清单声明的字节数与交给模型的那一串不相等"
    assert "甲板上只剩风声。" in payload["model_input"]
    assert any(
        str(row.get("source_id") or "").startswith("selection:") and row["selected"]
        for row in payload["manifest"]
    ), "选段没作为一条来源出现在清单里：模型看到的是清单没提过的字节"
    assert SECRET not in json.dumps(payload, ensure_ascii=False), "视角外的事实从生成入口进了端到端输入"
    # DEC-003② 之后这一格只能按"点不点名"来问：模型那一份清单里既不许有这条事实的稳定 id,
    # 也不许把它标成已选 —— 两件事要分开说，只说前一件挡不住"点名着不选"，只说后一件挡不住"悄悄删"
    # （清单少一行而模型不知道自己少了什么，等于把缺口也抹了）。
    manifest_text = json.dumps(payload["manifest"], ensure_ascii=False)
    assert f"fact:{secret['id']}" not in manifest_text, "视角外那条事实的稳定 id 从清单回了模型"
    assert any(
        str(row.get("omitted_code") or "") == "scope" and not row.get("selected")
        for row in payload["manifest"]
    ), "清单里没有任何『按视角挡下』的那一行 ⇒ 悄悄删材料等于让模型以为自己没漏什么"


MEMORY_OPEN_TEXT = "灯塔的钥匙这一章写在门卫室"


def _two_memories(store, shen, secret):
    """两条 active 长期记忆：一条引视角人物不知道的事实，一条只引他知道的那条。

    后者是反向对照 —— 挡下前一条之后若整段记忆都不发了，这条判据就只是在测"这一格本来就是空的"。
    """
    known = store.create_fact(
        subject_entity_id=shen, predicate="holds", object_value=MEMORY_OPEN_TEXT, status="active"
    )
    store.record_cognition(
        shen, record_type="fact", record_id=known["id"], stance="knows", content="他自己拿着钥匙"
    )
    memory = AgentMemoryStore(store)

    def remember(content: str, record_id: str) -> str:
        proposed = memory.propose_long_term(
            kind="lesson",
            content=content,
            title="一条记忆",
            source_refs=[{"record_type": "fact", "record_id": record_id}],
        )
        activated = memory.activate_long_term(proposed["id"], expected_revision=int(proposed["revision"]))
        return str(activated["id"])

    remember("上一轮记下的：" + SECRET, secret["id"])
    remember(MEMORY_OPEN_TEXT, known["id"])
    # 旧工作记忆是项目共享文件；普通新会话不自动读取它。
    memory.replace_short_term("本轮草稿：接着写风声那一段。")


def test_a_pov_turn_does_not_receive_memory_it_cannot_be_told_about(tmp_path):
    """长期记忆在运行时按同一道 POV 判定；旧共享工作记忆不自动进入新会话。

    与打包层那条判据（`tests/test_agent_context_scope.py`）分开写是有原因的：
    Agent 记忆从独立快照进入模型，不经过 `_apply_scope`，因此必须在这里复核引用范围。
    """
    store, _notes, shen, _ahe, chapter, secret = _novel(tmp_path)
    root = tmp_path / "project"
    root.mkdir(parents=True, exist_ok=True)
    save_note(str(root), "章节/0001.md", "# 第1章\n\n灯塔熄了一刻，甲板上只剩风声。\n")
    _two_memories(store, shen, secret)

    plan = [[{"id": "call_ctx_1", "function": {"name": "get_current_context", "arguments": {}}}]]
    with StubProvider(text="接着写。", tool_plan=plan) as stub:
        update_model_settings(
            store, provider="openai", base_url=stub.base_url, model="stub-writer", api_key="sk-stub-test"
        )
        service = AgentService(lambda _pid: store, lambda _pid: root)

        seen: dict = {}

        async def exercise():
            session = service.create_session("alpha")
            seen["session_id"] = session["id"]
            await service.submit_message(
                "alpha",
                session["id"],
                request_id="req-k06-memory",
                content="接着写这一段",
                context={
                    "chapter_id": chapter["id"],
                    "scope": "pov",
                    "context_char_budget": 9_000,
                },
            )
            for _ in range(900):
                turn = service.timeline("alpha", session["id"])["turns"][0]
                if turn["status"] in {"succeeded", "failed", "canceled", "outcome_unknown"}:
                    return turn
                await asyncio.sleep(0.01)
            raise AssertionError("回合没有在预期时间内进入终态")

        turn = asyncio.run(exercise())

    assert turn["status"] == "succeeded", turn
    sent = json.dumps([item["body"] for item in requests_seen()], ensure_ascii=False)
    assert MEMORY_OPEN_TEXT in sent, (
        "允许那条记忆也没发出去：那一格根本没在发记忆，下面那句挡住了不算判据"
    )
    assert SECRET not in sent, "引了视角外事实的那条记忆，正文照样进了模型输入"
    assert "本轮草稿：接着写风声那一段。" not in sent, "旧项目共享工作记忆未经选择进入了新会话"

    # 挡了这件事必须**事后读得到**：与 `history_scope` 那一格同一形状
    events = [
        event
        for event in service.timeline("alpha", seen["session_id"])["events"]
        if event.get("type") == "memory_scope"
    ]
    assert len(events) == 1, f"记忆判定应当正好报一条事件：{events}"
    payload = events[0]["payload"]
    assert [str(row["record_id"]) for row in payload["withheld"]] == [secret["id"]], (
        "挡下的那条要点名它引用的记录，否则没人能复核为什么少了一段"
    )
    assert payload["withheld"][0]["source_id"].startswith("agent-memory:"), payload["withheld"]
    assert SECRET not in json.dumps(payload, ensure_ascii=False), (
        "事件本身不许把被挡的正文再带一份出去（留痕只到身份与理由）"
    )
    assert payload["unjudged_prose"] == 0, "未挂载的旧工作记忆不应混进本回合的记忆判定"
