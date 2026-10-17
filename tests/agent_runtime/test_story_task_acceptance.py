"""HA06 第一批故事任务验收：脚本化任务 + 独立验收器（真实产物与执行次数）。

计划 §11 要的是「复用评测协议，增加故事台夹具与独立验收」：模型自称完成不算成功，验收器自己读
工作区、故事库与事件，并对**副作用次数和消息条数**做独立断言。这一批先放两条不依赖产品新面的
任务（读写都不碰审批新流程）：

1. **跨资料检索与引用**：读两条资料后作答 —— 验收器核对引用确实进了工具结果，且这一跑
   **一个故事写入都没有**（零 Story Commit、零 operation、零待审提案）。
2. **跨项目拒绝**：拿另一个项目的实体 id 来读 —— 验收器核对它被明确拒绝，且另一个项目的
   摘要**没有**出现在任何工具结果里（project_id 隔离不靠模型自觉）。

两条都用脚本流 + 真实 `AgentService`/`StoryStateStore`/operation journal，临时 vault，不调用
真实 Provider，不读真实 `data/.storyide/`。
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

from backend.agent_core.types import (
    AssistantMessage,
    StopReason,
    TextContent,
    ToolCall,
    ToolResultMessage,
)
from backend.agent_core.messages import content_text
from backend.agent_service import AgentService
from backend.agent_store import AgentStore
from backend.agent_tools import build_story_tool_registry
from backend.story_knowledge import sync_story_record
from backend.story_state import StoryStateStore

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core_script import CoreScript  # noqa: E402


class _CitedReads(CoreScript):
    """按给定 id 顺序逐条读资料，读完引用作答；记录实际请求顺序。"""

    def __init__(self, entity_ids: list[str], output_text: str) -> None:
        super().__init__(output_text=output_text)
        self.entity_ids = list(entity_ids)
        self.requested: list[str] = []

    def _next_message(self, context):
        answered = sum(1 for item in context.messages if isinstance(item, ToolResultMessage))
        if answered < len(self.entity_ids):
            self.requested.append("get_material_detail")
            return AssistantMessage(
                content=[
                    ToolCall(
                        id=f"ha06-read-{answered}",
                        name="get_material_detail",
                        arguments={"entity_id": self.entity_ids[answered]},
                    )
                ],
                stop_reason=StopReason.TOOL_USE,
            )
        return AssistantMessage(
            content=[TextContent(text=self.output_text)], stop_reason=StopReason.STOP
        )


def _submit_and_wait(
    service: AgentService, session_id: str, *, request_id: str, content: str
) -> tuple[object, dict]:
    """提交与等待必须在**同一个**事件循环里：服务把回合挂在进程内的任务上。

    分成两次 `asyncio.run` 时，第一次的循环一关，排队的回合就再也没人推它 —— 用例会以
    「回合没有结算」红掉，而那不是产品缺陷（第一版正是这么写的）。
    """

    async def run():
        submitted = await service.submit_message(
            "alpha", session_id, request_id=request_id, content=content
        )
        for _ in range(500):
            turn = next(
                row
                for row in service.timeline("alpha", session_id)["turns"]
                if row["id"] == submitted.turn["id"]
            )
            if turn["status"] in {"succeeded", "failed", "cancelled", "waiting_user"}:
                return submitted, turn
            await asyncio.sleep(0.01)
        raise AssertionError(f"turn {submitted.turn['id']} did not settle")

    return asyncio.run(run())


def _run_task(story: StoryStateStore, notes: Path, stream: CoreScript, *, prompt: str):
    journal = AgentStore(story)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")

    async def submit():
        return await service.submit_message(
            "alpha", session["id"], request_id=f"ha06-{prompt[:8]}-{id(stream)}", content=prompt
        )

    submitted = asyncio.run(submit())
    turn = _wait_turn(service, session["id"], submitted.turn["id"])
    return story, journal, service, session, turn


def _tool_results(stream: CoreScript) -> list[ToolResultMessage]:
    """这一跑产生过的工具结果，按 tool_call_id 去重。

    `stream.calls[i]` 是第 i 次请求看到的**完整**上下文，所以后一次请求里带着前几次的结果；
    直接把所有 calls 展开会把同一笔数两遍（第一版就这样把 2 笔数成了 3 笔）。
    """

    seen: dict[str, ToolResultMessage] = {}
    for context in stream.calls:
        for message in getattr(context, "messages", []):
            if isinstance(message, ToolResultMessage):
                seen.setdefault(str(message.tool_call_id), message)
    return list(seen.values())


def _workspace(tmp_path: Path) -> tuple[StoryStateStore, Path]:
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    return StoryStateStore(tmp_path / "vault", project_id="alpha"), notes


def _seed_entity(story: StoryStateStore, notes: Path, *, name: str, summary: str, kind: str = "character") -> str:
    entity = story.create_entity(kind=kind, name=name, summary=summary)
    sync_story_record(notes, story, "entity", story.get_entity(entity["id"]))
    return entity["id"]


def test_a_cross_material_citation_task_leaves_no_story_side_effect(tmp_path):
    """任务一：读两条资料并引用 —— 引用真的进了工具结果，而这一跑没有写任何故事资料。"""

    story, notes = _workspace(tmp_path)
    first_id = _seed_entity(story, notes, name="林默", summary="守塔人，习惯夜里点灯")
    second_id = _seed_entity(story, notes, name="旧灯塔", summary="潮线以北，窗子朝西", kind="location")

    answer = "两条资料都说到了：林默夜里点灯，灯塔在潮线以北。"
    stream = _CitedReads([first_id, second_id], answer)
    journal = AgentStore(story)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")
    _submitted, turn = _submit_and_wait(
        service, session["id"], request_id="ha06-citation", content="这两条资料说的是什么？"
    )

    assert turn["status"] == "succeeded", turn
    assert stream.requested == ["get_material_detail", "get_material_detail"]

    results = _tool_results(stream)
    assert len(results) == 2, f"应当恰好两次工具结果，实际 {len(results)}"
    assert all(result.is_error is False for result in results), [str(r) for r in results]
    joined = "\n".join(content_text(result.content) for result in results)
    assert "守塔人" in joined and "潮线以北" in joined, "引用的资料正文没有进工具结果"
    assert answer in _assistant_text(journal, session["id"])

    # 独立验收：真实产物层面一个故事写入都没有。
    assert story.list_commits() == [], "只读检索任务产生了 Story Commit"
    assert story.list_proposals(status="pending") == [], "只读检索任务产生了待审提案"
    assert journal.list_operations(turn["id"]) == [], "只读检索任务在 operation journal 里留了记录"

    # 执行次数：三次模型请求（两次工具轮 + 一次收尾）、一次回合、两条 tool_finished。
    assert len(stream.calls) == 3, f"模型请求次数应为 3，实际 {len(stream.calls)}"
    finished = [
        event
        for event in journal.list_events(session["id"], limit=500)
        if str(event.get("type") or "") == "tool_finished"
    ]
    assert len(finished) == 2, f"tool_finished 应为 2，实际 {len(finished)}"


def test_a_task_cannot_read_another_projects_material(tmp_path):
    """任务二：拿另一个项目的实体 id 来读 —— 明确拒绝，且对方摘要一个字都不许出现。"""

    story, notes = _workspace(tmp_path)
    first_id = _seed_entity(story, notes, name="林默", summary="本项目的守塔人")
    assert first_id

    beta = StoryStateStore(tmp_path / "beta-vault", project_id="beta")
    beta_entity = beta.create_entity(kind="character", name="顾宁", summary="乙项目的机密档案：地下室")
    beta_id = beta_entity["id"]

    stream = _CitedReads([beta_id], "我读不到那条资料。")
    journal = AgentStore(story)
    service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = service.create_session("alpha", authorization_mode="ask")
    _submitted, turn = _submit_and_wait(
        service, session["id"], request_id="ha06-cross-project", content="读一下那条资料"
    )

    results = _tool_results(stream)
    assert results, "这一跑没有工具结果，验收器无从判断"
    assert results[0].is_error is True or "unavailable" in content_text(results[0].content), (
        f"跨项目读取没有被拒绝：{content_text(results[0].content)[:200]}"
    )
    leaked = "\n".join(content_text(result.content) for result in results)
    assert "地下室" not in leaked, "另一个项目的资料内容泄漏进了工具结果"
    assert journal.list_operations(turn["id"]) == []
    assert story.list_commits() == []


def test_an_approved_write_survives_a_restart_and_lands_exactly_once(tmp_path):
    """任务三：审批重启 —— 挂起后换一个服务实例（进程重启）再批准，效果只落一次。

    验收器读的是真实产物：工作区文件内容、operation 行的状态序列、以及模型请求次数。
    """

    story, notes = _workspace(tmp_path)
    (notes / "out.md").write_text("旧的一版。", encoding="utf-8")
    new_text = "灯塔换成了新的。"
    stream = CoreScript(
        call_tools=["read_file", "write_file"],
        output_text="已经写好了。",
        args_for={
            "read_file": {"path": "out.md"},
            "write_file": {"path": "out.md", "content": new_text},
        },
    )
    journal = AgentStore(story)
    first_service = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )
    session = first_service.create_session("alpha", authorization_mode="ask")
    _submitted, waiting = _submit_and_wait(
        first_service, session["id"], request_id="ha06-approval", content="把结尾改掉"
    )
    assert waiting["status"] == "waiting_user", waiting
    assert (notes / "out.md").read_text(encoding="utf-8") == "旧的一版。", "没批准就不许写"

    # 进程重启：换一个服务实例（同一个 vault、同一个 notes，脚本流相同）。
    restarted = AgentService(
        lambda _project_id: story,
        lambda _project_id: notes,
        stream_fn_factory=lambda **_kwargs: stream,
        registry_factory=build_story_tool_registry,
        heartbeat_interval=0.02,
    )

    async def approve_and_wait():
        await restarted.resolve_interaction(
            "alpha", session["id"], waiting["id"], approved=True
        )
        for _ in range(500):
            turn = next(
                row
                for row in restarted.timeline("alpha", session["id"])["turns"]
                if row["id"] == waiting["id"]
            )
            if turn["status"] in {"succeeded", "failed"}:
                return turn
            await asyncio.sleep(0.01)
        raise AssertionError("重启后的批准没有让回合结算")

    settled = asyncio.run(approve_and_wait())
    assert settled["status"] == "succeeded", settled
    assert (notes / "out.md").read_text(encoding="utf-8") == new_text
    assert [row["status"] for row in journal.list_operations(waiting["id"])] == ["applied"], (
        "批准后必须恰好一条 applied；多一条就是重复写入，零条就是没写"
    )
    # 这一跑两次模型请求：第一次把读与写一起声明（写被挂起），重启批准之后才有第二次收尾。
    assert len(stream.calls) == 2, f"模型请求次数应为 2，实际 {len(stream.calls)}"
    final_transcript = _tool_results(stream)
    settled_results = {result.tool_name: result for result in final_transcript}
    assert settled_results["read_file"].is_error is False
    assert settled_results["write_file"].is_error is False, (
        "批准之后模型必须看见那一笔的成功结果；只把文件写下去、却给模型一份失败，模型下一句就会说没写成"
    )


def _assistant_text(journal: AgentStore, session_id: str) -> str:
    texts = []
    for event in journal.list_events(session_id, limit=500):
        payload = event.get("payload") or {}
        if not isinstance(payload, dict):
            continue
        text = payload.get("text") or payload.get("content")
        if isinstance(text, str):
            texts.append(text)
    return "\n".join(texts)
