"""Run one author-selected creative consultation through the existing child ledger."""

from __future__ import annotations

import asyncio
from dataclasses import replace
import json
from types import SimpleNamespace

from . import licensing_gate
from .agent_child_policy import (
    CHILD_PROFILE_READONLY, DEFAULT_CHILD_CONCURRENCY, READONLY_DELEGATION_TOOL,
    READER_SCOPE_ALLOWED_TOOLS, verified_child_scope,
)
from .agent_child_runner import (
    CHILD_STATUS_TERMINAL, CREATIVE_CHILD_PREFIX, STOP_DEADLINE, STOP_DEADLINE_NEAR, _deadline_remaining_seconds,
)
from .agent_creative_team import (
    UNKNOWN_INVITEE, choose_team, collaboration_prompt, keep_session_delegation, restrict_parent,
)
from .agent_environment import filter_visible_tools_for_agent
from .agent_experts import EXPERTS, PROSE_REVIEWERS
from .agent_plot_reviewer import _read_result
from .agent_service_run_state import AgentEngineBlocked
from .agent_simulations import list_story_custom_agents
from .agent_store import AgentConflict
from .agent_tool_routing import bound_author_intent_text
from .story_canonical import canonical_hash


_READS = frozenset({"read_chapter", "list_story_chapters", "read_blueprint", "get_story_rules",
                    "get_material_detail", "get_material_state_at_position", "get_story_entity"})
_PER_MEMBER = 3
_PARENT_RESERVE = 2
_ERRORS = {
    "timed_out": "请求超时", "cancelled": "已取消", "unavailable": "助手或模型不可用",
    "failed": "未完成本次任务", "outcome_unknown": "结果未知，请核对记录后再试",
    "invalid_output": "回复缺少可用的方案",
}


def _active(context):
    return (not context.is_cancelled() and context.lease_is_valid()
            and not licensing_gate.capability_denied("agent.child_runs"))


def _tools(context, agent, definition):
    scope = context.child_delegator.scope_fact["scope"]
    allowed = _READS.intersection(context.child_delegator.visible_tool_names)
    if scope == "reader":
        allowed &= READER_SCOPE_ALLOWED_TOOLS
    elif scope == "pov":
        allowed -= {"read_blueprint", "get_story_rules"}
    allowed = filter_visible_tools_for_agent(allowed, agent.get("allowed_tools"))
    if definition.get("tools"):
        allowed &= set(definition["tools"])
    if not allowed:
        raise ValueError("现有权限不允许助手查阅这次需要的材料。请调整邀请或仅用主执笔。")
    return sorted(allowed)


def _branch(text):
    try:
        value = json.loads(text.removeprefix("```json").removeprefix("```").removesuffix("```").strip())
    except (ValueError, RecursionError):
        return None
    if isinstance(value, dict) and isinstance(value.get("branch"), dict):
        value = value["branch"]
    if isinstance(value, dict) and isinstance(value.get("branches"), list) and len(value["branches"]) == 1:
        value = value["branches"][0]
    from .story_branch_sandbox import valid_branch_shape
    if not valid_branch_shape(value):
        return None
    return {key: value[key] for key in ("title", "summary", "suggested_direction", "suggested_beats",
                                        "downstream_impact", "consistency_risks") if key in value}


async def _read(host, context, row, member, independent):
    if row["status"] == "failed" and row.get("error_code") == STOP_DEADLINE_NEAR:
        member.update(status="failed", error="接近时限，协作助手已提前收尾。请查看协作记录中的待核对内容。")
        return None
    result = await _read_result(host, context.project_id, context.session_id, row)
    status = {"completed": "succeeded", "canceled": "cancelled"}.get(result["status"], result["status"])
    text = result.get("text", "")
    if independent and status == "succeeded":
        member["branch"] = _branch(text)
        if not member["branch"]:
            status = "invalid_output"
    member.update(status=status, error=_ERRORS.get(status, ""))
    return {"role": member["role"], "text": text[:4000]} if status == "succeeded" else None


async def _cancel(host, context, store, members):
    for member in members:
        cid = member["child_run_id"]
        row = store.get_child_run(cid)
        if row and row["status"] not in CHILD_STATUS_TERMINAL:
            await host.cancel_child_run(context.project_id, context.session_id, context.turn_id, cid)


async def _execute(host, context, store, member, material, semaphore, independent):
    cid, pid, sid = member["child_run_id"], context.project_id, context.session_id
    row = store.get_child_run(cid)
    remaining = _deadline_remaining_seconds(row)
    try:
        async with asyncio.timeout(remaining) as timer, semaphore:
            while row["status"] not in CHILD_STATUS_TERMINAL:
                if not _active(context):
                    await _cancel(host, context, store, [member])
                    break
                claimed = store.claim_child_attempt(cid, worker_id=host.worker_id) if row["status"] == "planned" else None
                if not claimed:
                    await asyncio.sleep(0.05)
                    row = store.get_child_run(cid)
                    continue
                attempt = claimed["attempt"]
                activity = "正在审读正文" if member["subagent_type"] in PROSE_REVIEWERS else "正在独立构思"
                host._emit_child_progress(pid, row, activity=activity)
                await host._notify_session(pid, sid)
                try:
                    report = await host._run_one_child_run(
                        pid, store, claimed["run"], worker_id=host.worker_id, attempt=attempt,
                        creative_material=material, dispatch_allowed=lambda: _active(context),
                        host_timeout_expired=timer.expired,
                    )
                    member.update(provider=report.get("provider", ""), model=report.get("model", ""))
                except Exception:
                    # A failed provider setup must settle its grant. A charged request with
                    # no trustworthy receipt cannot be retried or counted as successful.
                    charged = store.child_charged_requests(cid)
                    try:
                        terminal = store.complete_child_attempt(
                            attempt["attempt_id"], worker_id=host.worker_id, lease_token=attempt["lease_token"],
                            status="outcome_unknown" if charged else "failed",
                            error_code="child_outcome_unknown" if charged else "provider_unavailable",
                        )
                    except AgentConflict:
                        pass  # A concurrent cancellation or a terminal result wins.
                    else:
                        await host._settle_terminal_child_run(pid, store, terminal)
                row = store.get_child_run(cid)
    except TimeoutError:
        # A queued task can time out before a runner takes its grant. Never
        # overwrite a concurrent cancellation or publication with a synthetic receipt.
        latest = store.get_child_run(cid)
        if latest and latest["status"] not in CHILD_STATUS_TERMINAL:
            latest = store.cancel_child_run(cid, error_code=STOP_DEADLINE)
            await host._settle_child_grant_for_row(store, latest, latest)
    finally:
        latest = store.get_child_run(cid)
        if latest and latest["status"] in CHILD_STATUS_TERMINAL:
            extra = {"status": latest["status"]}
            code = str(latest.get("error_code") or "").replace("-", "_")
            if code in (STOP_DEADLINE, "provider_timeout"):
                extra.update(error_code=code, activity="协作任务超时")
            host._emit_child_progress(pid, latest, extra=extra)
        await host._notify_session(pid, sid)
    # Reading the durable report is outside the model's execution deadline.
    if not latest:
        member.update(status="outcome_unknown", error=_ERRORS["outcome_unknown"])
        return None
    return await _read(host, context, latest, member, independent)


def _snapshot(context, turn, preferences, participants):
    scope = verified_child_scope(context.child_delegator.scope_fact)
    if not scope:
        raise ValueError("无法核对资料范围，请重新选择视角。")
    chapter = scope.get("chapter_id")
    prompt = turn["prompt"]
    if scope["scope"] == "reader":
        prompt = "只根据截至当前进度可读的正文，说明你的阅读体验、疑问和依据。"
    elif scope["scope"] == "pov":
        prompt = "仅从当前人物已知的事实出发，讨论人物可以做出的选择和仍未知的事。"
    author = scope["scope"] in {"author", "project"} and not scope.get("story_position_id")
    everyone_can_plan = author and all("read_blueprint" in p["tools"] for p in participants)
    if preferences.get("independent_branches") and chapter:
        # The shared snapshot also describes restricted resources and what each
        # character knows. Permission to see the outline alone isn't sufficient.
        required = {"get_material_detail", "get_material_state_at_position"}
        if not everyone_can_plan or not all(required.issubset(p["tools"]) for p in participants):
            raise ValueError("分别推演需要作者视角和蓝图、资料及角色认知读取权限。请重新选择策划助手。")
        from .story_branch_sandbox import prepare_team_sandbox

        prepared = prepare_team_sandbox(
            context.store, chapter_id=chapter, prompt_hint=prompt, notes_root=context.notes_root,
            graph_ref=preferences.get("graph_ref"),
        )
        return prepared, prepared["model_prompt"]
    if preferences.get("graph_ref"):
        raise ValueError("请先选择剧情图所属章节。")
    parts = [prompt]
    if everyone_can_plan:
        from .agent_tool_blueprints import read_blueprint

        target = "book" if not chapter or "全书" in bound_author_intent_text(prompt) else f"chapter:{chapter}"
        blueprint = read_blueprint(context, SimpleNamespace(scope_key=target))
        if blueprint.get("content"):
            body = json.dumps(blueprint["content"], ensure_ascii=False)
            parts.append(f"本轮蓝图 {blueprint['content_hash']}\n{body[:8000]}")
    return None, "\n\n".join(parts)


def _public(member):
    return {key: value for key, value in member.items() if key not in {"branch", "focus", "tools", "budget"}}


def _selection(context, store, turn, preferences, request):
    session = store.get_session(context.session_id)
    if not session or session.get("archived") or turn.get("session_id") != context.session_id:
        raise ValueError("请回到当前项目的原对话。")
    agents = list_story_custom_agents(context.store)
    definitions = store.list_session_subagent_definitions(context.session_id)
    members = choose_team(preferences, request, agents, definitions,
                          str((session.get("context") or {}).get("custom_agent_id") or ""))
    return agents, definitions, members


async def _dispatch(host, context, store, turn, request, preferences, result):
    agents, definitions, members = _selection(context, store, turn, preferences, request)
    if not members:
        result.update(status="solo", note="本轮由主执笔完成。")
        return []
    runner = context.child_delegator
    if (not runner or READONLY_DELEGATION_TOOL not in runner.visible_tool_names or not _active(context)):
        raise ValueError("当前对话不能委派协作助手。可切换为仅主执笔。")
    independent = bool(preferences.get("independent_branches"))
    by_id = {agent["agent_id"]: agent for agent in agents}
    by_name = {definition["name"]: definition for definition in definitions}
    by_name.update({key: EXPERTS[key] for key in PROSE_REVIEWERS})
    for idx, member in enumerate(members):
        agent = by_id.get(member["custom_agent_id"], {})
        definition = by_name.get(member["subagent_type"], {})
        cid = CREATIVE_CHILD_PREFIX + canonical_hash([context.project_id, context.session_id, context.turn_id, idx])
        member.update(child_run_id=cid, provider="", model="", status="unavailable", error="",
                      tools=_tools(context, agent, definition), budget=min(_PER_MEMBER, int(agent.get("max_requests") or 3)))
    if any(store.get_child_run(m["child_run_id"]) for m in members):
        result.update(status="outcome_unknown")
        raise ValueError("这次协作已有任务记录，请先查看原结果，避免重复请求。")
    # available_requests already accounts for one parent request. Reserve one more.
    if (await runner.available_requests()) < sum(p["budget"] for p in members) + _PARENT_RESERVE - 1:
        raise ValueError("剩余请求次数不足以完成全部指定意见并汇总。请减少人数或仅用主执笔。")
    prepared, material = _snapshot(context, turn, preferences, members)
    admitted = []
    try:
        for member in members:
            cid = member["child_run_id"]
            child = replace(runner, auto_enable_team=False, child_run_id_factory=lambda cid=cid: cid)
            assignment = ("独立推演一条走向，只返回一个 JSON 对象，字段为 title、summary、suggested_direction、"
                          "downstream_impact、suggested_beats。不要输出多案。" if independent else
                          "给出独立意见、可核实的依据和未知之处，保留作者原句。不暂存提案。")
            started = await child.start({
                "call_id": cid, "model_action_id": f"creative:{context.turn_id}",
                "profile": CHILD_PROFILE_READONLY, "instruction": member["focus"] + "。" + assignment,
                "role": member["role"], "tools": member["tools"], "budget": member["budget"],
                "custom_agent_id": member["custom_agent_id"], "subagent_type": member["subagent_type"],
            })
            if started.get("status") != "waiting" or started.get("child_run_id") != cid:
                raise ValueError(started.get("reason") or "无法登记指定协作者，请核对权限和额度。")
            admitted.append(member)
            if started["budget"]["reserved"] != member["budget"]:
                raise ValueError("剩余额度已变化，请减少人数或仅用主执笔。")
        semaphore = asyncio.Semaphore(DEFAULT_CHILD_CONCURRENCY)
        async with asyncio.TaskGroup() as group:
            tasks = [group.create_task(_execute(host, context, store, member, material, semaphore, independent))
                     for member in members]
        findings = [task.result() for task in tasks if task.result()]
    finally:
        await _cancel(host, context, store, admitted)
    result["members"] = [_public(member) for member in members]
    if not _active(context):
        raise ValueError("任务已取消或授权失效，未保存推演。")
    missing = len(members) - len(findings)
    unknown = any(member["status"] == "outcome_unknown" for member in members)
    status = "outcome_unknown" if unknown else "complete" if not missing else "partial" if findings else "failed"
    result.update(status=status, note=f"{len(findings)} 份意见 · {missing} 位未完成")
    if not findings or unknown:
        raise ValueError(result["note"] + "。请查看协作记录，核实结果后再决定是否重试。")
    if prepared is not None:
        from .story_branch_sandbox import save_team_sandbox

        try:
            saved = save_team_sandbox(context.store, chapter_id=result["chapter_id"], request_id=turn["id"],
                                     prepared=prepared, results=members)
            result["sandbox_id"] = saved["sandbox_id"]
        except Exception as exc:
            result["status"] = "outcome_unknown"
            raise ValueError("无法确认这轮推演是否保存，请先查看推演历史并核对来源版本。") from exc
    return findings


async def consult(host, context, store, turn, registry):
    preferences = context.context_snapshot["creative_team"]
    existing = (turn.get("context") or {}).get("creative_team_result")
    request = collaboration_prompt(context.store, turn)
    # Older clients sent bare auto alongside material mentions. Only an explicit
    # retry may retire that mistaken refusal, and never replay any child work.
    if (existing and existing.get("status") == "failed" and existing.get("members") == []
            and existing.get("note") == UNKNOWN_INVITEE and request != turn["prompt"]
            and keep_session_delegation(preferences, request)
            and (store.get_attempt(context.attempt_id) or {}).get("trigger") == "retry"
            and not store.list_child_runs(context.turn_id)):
        try:
            _, _, members = _selection(context, store, turn, preferences, request)
        except ValueError as exc:
            raise AgentEngineBlocked("creative_team_unavailable", existing["note"]) from exc
        if not members:
            turn["context"] = dict(turn["context"])
            turn["context"].pop("creative_team_result")
            store.update_turn(context.turn_id, context=turn["context"], attempt_id=context.attempt_id,
                              worker_id=context.worker_id, lease_token=context.lease_token)
            snapshot = dict(context.context_snapshot)
            snapshot.pop("creative_team_result", None)
            snapshot.pop("creative_team")
            return replace(context, context_snapshot=snapshot)
    if existing:
        # A resume (e.g. tool approval) must not send the same material to the experts again.
        findings = []
        for member in existing.get("members", []):
            row = store.get_child_run(member["child_run_id"])
            if (member.get("status") == "succeeded" and row and row["parent_turn_id"] == context.turn_id
                    and row["scope_fingerprint"] == context.child_delegator.scope_fact["fingerprint"]):
                finding = await _read(host, context, row, dict(member), False)
                if finding:
                    findings.append(finding)
        if existing["status"] in {"failed", "outcome_unknown"} or (existing["members"] and not findings):
            raise AgentEngineBlocked("creative_team_unavailable", existing["note"])
        return restrict_parent(context, registry, turn["prompt"], existing, findings)
    result = {"status": "failed", "members": [], "chapter_id": turn.get("chapter_id") or "", "note": ""}
    if preferences.get("graph_ref"):
        result["graph_ref"] = preferences["graph_ref"]
    try:
        findings = await _dispatch(host, context, store, turn, request, preferences, result)
    except Exception as exc:
        if result["status"] != "outcome_unknown":
            result["status"] = "failed"
        result["note"] = str(exc)[:300] if isinstance(exc, ValueError) else "无法核实协作资料或权限，请检查原任务。"
        findings = []
    if result["status"] == "solo" and keep_session_delegation(preferences, request):
        snapshot = dict(context.context_snapshot)
        snapshot.pop("creative_team")
        return replace(context, context_snapshot=snapshot)
    if result["status"] == "solo" and preferences["mode"] == "auto":
        from .agent_creative_team import author_requests_solo

        if not author_requests_solo(request):
            # The model can now call the ordinary delegation tool. No synthetic
            # team receipt is written, even when the parent resumes a child wait.
            return restrict_parent(context, registry, turn["prompt"])
    turn["context"] = {**turn.get("context", {}), "creative_team_result": result}
    store.update_turn(context.turn_id, context=turn["context"], attempt_id=context.attempt_id,
                      worker_id=context.worker_id, lease_token=context.lease_token)
    if result["status"] != "solo":
        host._append(context.project_id, context.session_id, turn_id=context.turn_id, run_id=context.run_id,
                     attempt_id=context.attempt_id, event_type="creative_team_settled", status=result["status"],
                     payload={"creative_team_result": result}, worker_id=context.worker_id,
                     lease_token=context.lease_token, store=store)
    if result["status"] in {"failed", "outcome_unknown"}:
        raise AgentEngineBlocked("creative_team_unavailable", result["note"])
    return restrict_parent(context, registry, turn["prompt"], result, findings)
