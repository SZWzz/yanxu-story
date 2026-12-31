"""Validate durable approvals, restore checkpoints and resume or retry a turn."""

from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import Mapping
from dataclasses import replace
from typing import Any, Sequence

from .agent_core.messages import content_text
from .agent_core.types import AssistantMessage, SystemMessage, ToolCall, ToolResultMessage
from .agent_harness import instructions_for
from .agent_interaction_host import matches_interaction, resolve_pending_decision
from .agent_limits import MAX_AGENT_PROMPT_CHARS, serialized_size
from .agent_runtime.checkpoint import (
    as_record,
    checkpoint_from_legacy_batch,
    checkpoint_from_pause,
    fingerprint_value,
    load_checkpoint,
)
from .agent_runtime.history import (
    MigrationBlocked,
    core_history_objects,
    looks_like_legacy_wire_history,
    migrate_history,
    migrate_sessions,
)
from .agent_runtime.selection import decide_engine
from .agent_service_run_state import (
    AgentEngineBlocked,
)
from .agent_store import AGENT_CORE_ENGINE, LEGACY_ENGINE, MAX_CHECKPOINT_CHARS, AgentConflict, AgentExpired, AgentStore
from .agent_store_util import operation_call_key, operation_effect
from .agent_tool_provenance import policy_fingerprint, policy_for_context
from .agent_tools import AgentToolContext, AgentToolRegistry, _tool_args_hash, operation_identity


class AgentResumeServiceMixin:
    @staticmethod
    def _resume_config_fingerprint(config: Mapping[str, Any]) -> str:
        """Fingerprint the server config fields that affect a resumed request; never hash credentials."""

        # 2026-11-27：`authorization_mode` **不在**这里。它是「这一刻的许可」，
        # 不是历史事实 —— 作者在对话中改了模式，恢复时不该因为「指纹变了」被拒。
        # 模型/超时那类字段才是「半途不许偷偷换」的东西。
        fields = (
            "provider", "model", "reasoning_effort", "context_window", "context_window_override",
            "context_window_source", "max_output_tokens", "temperature", "top_p",
            "frequency_penalty", "presence_penalty", "base_url",
        )
        return fingerprint_value({key: config[key] for key in fields if key in config})


    @staticmethod
    def _question_resume_prompt(
        original_prompt: str,
        interactions: Sequence[Mapping[str, Any]],
        decisions: Mapping[str, Any],
    ) -> str | None:
        """Build a fresh continuation when a question checkpoint was lost."""

        question_items = [
            item
            for item in interactions
            if str(item.get("status") or "") == "resolved"
            and str(item.get("kind") or "") == "question"
            and str(item.get("tool_call_id") or "") in decisions
        ]
        if not question_items or len(question_items) != len(decisions):
            return None

        answers: list[str] = []
        for item in question_items:
            call_id = str(item.get("tool_call_id") or "")
            decision = decisions.get(call_id)
            decision = decision if isinstance(decision, Mapping) else {}
            answer = str(decision.get("answer") or "").strip() or "（作者未补充内容）"
            args = item.get("args")
            question = ""
            if isinstance(args, Mapping):
                question = str(args.get("question") or "").strip()
            label = f"问题：{question}\n" if question else ""
            answers.append(f"{label}作者回答：{answer}")

        prompt = (
            "继续执行原任务。上一轮 Agent 提问的暂停点没有被 provider 完整保存，"
            "因此这次使用作者答案恢复，而不是重新提交同一个提问工具。\n"
            "请把下面的作者回答视为本轮已经确认的输入：\n"
            + "\n\n".join(answers)
            + "\n\n原任务："
            + str(original_prompt or "").strip()
            + "\n请直接从当前故事上下文继续执行，不要再次询问同一个问题。"
        )
        return prompt[:MAX_AGENT_PROMPT_CHARS]

    @staticmethod
    def _tool_preview(
        registry: AgentToolRegistry,
        context: AgentToolContext,
        tool_name: str,
        args: Mapping[str, Any] | str | None,
        tool_call_id: str,
    ) -> dict[str, Any]:
        operation_id = operation_identity(
            session_id=context.session_id,
            turn_id=context.turn_id,
            tool_call_id=tool_call_id,
            args=args or {},
        )
        try:
            return registry.preview_call(
                tool_name,
                context,
                args,
                operation_id=operation_id,
            )
        except Exception as exc:
            return {
                "operation_id": operation_id,
                "tool_name": tool_name,
                "risk": "high",
                "valid": False,
                "summary": "审批预览无法生成，执行前需要重新检查参数。",
                "error": str(exc) or "preview failed",
            }

    def _require_core_engine(self, store: AgentStore, session_id: str) -> None:
        """确认这一回合能在 Python core 上跑，并把该绑的绑定、该迁的迁掉；跑不动就抛阻塞。

        判据只有 3a 那一份，这里不复制规则，也不留「换一个引擎再试一次」的出口。

        绑定发生在派单**之前**：跑完再绑会留下「这一回合到底属于哪个引擎」无人记账的窗口，
        而那个窗口正是失败后能被换引擎重跑的地方。`bind_session_engine` 写一次即锁，
        并发里谁先绑谁赢 —— 后到的判断只能沿用，这正是「不换引擎重跑」的意思。

        P10 起判据可能答 `migrate`：本构建只有一个模型循环，带旧原文的会话先迁、迁完再问。
        迁移不是后台任务 —— 放到后台就等于「这一回合用一份读不出来的历史开跑」。
        """
        decision = decide_engine(store, session_id)
        if decision.action == "migrate":
            migrate_sessions(store, only=session_id)
            if store.bound_engine(session_id) == LEGACY_ENGINE:
                # 0.6.0 期间绑在旧引擎上的会话：换绑需要 envelope 里那份已验证的迁移记录，
                # 拿不到就留着让下面的重新判定给出阻塞理由，而不是「看起来迁好了」就改口。
                try:
                    store.rebind_session_engine_after_migration(
                        session_id, from_engine=LEGACY_ENGINE, to_engine=AGENT_CORE_ENGINE
                    )
                except AgentConflict:
                    pass
            decision = decide_engine(store, session_id)
        if decision.action == "blocked":
            raise AgentEngineBlocked(decision.reason, decision.detail)
        if decision.bind:
            try:
                store.bind_session_engine(session_id, engine=decision.bind)
            except AgentConflict:
                bound = store.bound_engine(session_id)
                if bound != decision.bind:
                    raise AgentEngineBlocked(
                        "engine_already_bound",
                        f"会话已绑定 {bound}，判据却建议 {decision.bind}：换引擎重跑会把一次失败变成两次副作用",
                    )
        if decision.engine != AGENT_CORE_ENGINE:
            # 判据只剩一个可跑的引擎；给出别的值说明它被改坏了或库里有一个本构建不认识的引擎。
            raise AgentEngineBlocked(
                "engine_not_available",
                f"判据给出引擎 {decision.engine!r}（{decision.reason}），本构建只能跑 {AGENT_CORE_ENGINE}",
            )

    def _core_resume_ready(self, store: AgentStore, turn_id: str) -> bool:
        """checkpoint 中每一项交互都有 durable 决定时，统一走 core 恢复消息组装。

        只看「有没有 checkpoint」会把批完之后的第三次尝试也带回恢复路径；判据必须落在
        checkpoint 自己声明的那些 `tool_call_id` 上。
        """
        checkpoint = load_checkpoint(store, turn_id)
        if checkpoint is None:
            return False
        if (
            checkpoint.outcome.status in {"failed", "canceled"}
            and checkpoint.tool_calls
            and not checkpoint.pending_interactions
        ):
            return True
        if not checkpoint.pending_interactions:
            return False
        declared = {item.tool_call_id for item in checkpoint.pending_interactions}
        rows = [
            item for item in store.list_interactions(turn_id) if str(item.get("tool_call_id") or "") in declared
        ]
        if len(rows) != len(declared) or {str(item.get("tool_call_id") or "") for item in rows} != declared:
            return False
        # `child_wait` 也走恢复组装：父任务等的是**只读子任务**的结果，那一笔的终态结果由
        # `assemble_resume_messages#_child_wait_result` 从服务端写回的交互决定里取出。
        # 漏掉它的话，恢复会退回 `harness.run` —— checkpoint 里那条挂起占位文本会留在历史里，
        # 模型看到的是「等待作者回答后继续。」而不是孩子的结论（本轮实测）。
        if any(str(item.get("kind") or "") not in {"question", "approval", "child_wait"} for item in rows):
            return False
        resolved = {
            str(item.get("tool_call_id") or "")
            for item in rows
            if item.get("status") == "resolved"
        }
        return all(item.tool_call_id in resolved for item in checkpoint.pending_interactions)

    def _readable_history(
        self, store: AgentStore, session_id: str, raw: list[Any], source: str
    ) -> list[Any]:
        """一格历史能不能交给 core：认得就交给它，认不得要说得出名字。

        只有一种「读不懂」可以换来源：0.6.0 之前那份 wire JSON（`kind`/`parts`，没有 `role`），
        它的权威在 envelope 里。其它形状一律停下来 —— 把读不懂当成「这会话没说过话」，作者看见的
        是一次成功的回合，看不见的是他之前那几轮被忘掉了。换来源也不许把忘历史当通过：envelope
        不在或为空就是没迁成，宁可停下来报原因。
        """
        try:
            core_history_objects(raw)
        except MigrationBlocked as blocked:
            if not looks_like_legacy_wire_history(raw):
                raise AgentEngineBlocked(
                    "history_shape_unsupported",
                    f"{source}本构建读不懂（{blocked.detail}）；没有可换的来源时不猜，这一回合不跑",
                )
            migrated = self._migrated_envelope_or_none(store, session_id)
            if migrated is None:
                # 「没有可换的来源」才拦。envelope 在、状态是 migrated 而 messages 为空，
                # 那是这个会话**确实没跑完过任何回合**（挂起这回合是第一条），不是忘掉历史。
                raise AgentEngineBlocked(
                    "legacy_history_not_migrated",
                    f"{source}是 0.6.0 之前的 wire JSON，可迁移记录（envelope）读不出来；"
                    "这一回合不跑，而不是当作没有历史",
                )
            return migrated
        return raw

    def _require_approved_batch_is_resumable(
        self, store: AgentStore, turn_id: str, interactions: list[Any]
    ) -> None:
        """作者批准了、可这一批没有可恢复的事实 —— 不许顺着把它跑成一次成功的回合。

        没有 checkpoint 时走的是「重开一跑」：批准记录（interaction 行）还在，可那一笔被批准的
        调用不在任何待发批次里，模型答完正文这一回合就 succeeded —— 作者看到「已写好」，文件一个
        字没动。旧库留下的挂起回合正是这个形状（0.6.0 之前不写 checkpoint），实测见
        `scripts/p10_legacy_vault_proof.py` 的读侧报告：批准之后 `tool_finished` 0 次。

        判据落在「批了、且台账里没有这一笔落地的写」上：已落地的（旧引擎执行过、或重复批准过）
        不欠执行，因此不该被这条挡住。
        """
        approved = {
            operation_call_key(item)
            for item in interactions
            if item.get("status") == "resolved"
            and str(item.get("kind") or "") == "approval"
            and isinstance(item.get("decision"), Mapping)
            and item["decision"].get("approved") is True
        }
        if not approved or load_checkpoint(store, turn_id) is not None:
            return
        landed = {
            operation_call_key(row)
            for row in store.list_operations(turn_id)
            if operation_effect(row) == "applied"
        }
        owed = sorted(approved - landed)
        if not owed:
            return
        raise AgentEngineBlocked(
            "approved_batch_without_checkpoint",
            f"这 {len(owed)} 笔批准没有可恢复的执行事实（挂起发生在 0.6.0 之前，或恢复记录已丢）："
            "重开一跑不会把它们再执行一次，也不会把它们记成已落地；请重新发起这次修改",
        )

    def _materialize_legacy_checkpoint(
        self,
        store: AgentStore,
        session_id: str,
        turn_id: str,
        attempt: Mapping[str, Any],
        turn: Mapping[str, Any],
    ) -> None:
        """旧库挂起的那一批批准，重建成一份能恢复的 checkpoint —— 补一次就不再多写。

        0.6.0 之前挂起的回合不写 checkpoint 表，所以作者批准之后新引擎既不能续跑（没有恢复事实），
        也不该「重开一跑当作没事」（那一笔被批准的写没人执行，而回合会成功收尾 —— §21 那条伪成功）。
        迁移记录（envelope 的 `pending`）里有全部需要的东西：调用、参数、参数指纹、预览与已落地情况。

        这里**不执行任何写**：它只是把事实补回原处，执行仍由恢复路径那三道闸管（journal applied、
        网关比 `args_hash`、handler 比 CAS `expected_hash`）。判据不满足就静默返回 ——
        让 §21 那条拦阻继续负责说「不能续跑」，而不是在这里造一份自己都不确信的恢复事实。
        """
        if load_checkpoint(store, turn_id) is not None:
            return
        envelope = store.load_history_envelope(session_id)
        if not envelope or str(envelope.get("status") or "") != "migrated":
            return
        payload = json.loads(envelope.get("payload_json") or "{}")
        batch = payload.get("pending")
        if not isinstance(batch, Mapping) or not (batch.get("items") or []):
            return
        # 批次必须**属于这一回合**：envelope 的 pending 是迁移那一刻的快照，会话里后起的
        # 另一回合拿它补 checkpoint，等于把上一回合的批准接到这一回合的执行上。
        mine = [item for item in (batch.get("items") or ())
                if isinstance(item, Mapping) and str(item.get("turn_id") or "") == turn_id]
        if not mine:
            return
        batch = {**batch, "items": mine}
        transcript = self._legacy_turn_transcript(turn, attempt, payload)
        if not transcript:
            return
        run_id = str(attempt.get("run_id") or "")
        if not run_id:
            return
        checkpoint = checkpoint_from_legacy_batch(
            run_id=run_id,
            batch=batch,
            transcript=transcript,
            config_fingerprint=str(attempt.get("config_fingerprint") or ""),
        )
        store.save_checkpoint(
            as_record(checkpoint),
            session_id=session_id,
            turn_id=turn_id,
            attempt_id=str(attempt.get("id") or ""),
            run_id=run_id,
        )

    def _legacy_turn_transcript(
        self, turn: Mapping[str, Any], attempt: Mapping[str, Any], payload: Mapping[str, Any]
    ) -> list[Any]:
        """挂起那一回合自己的现场，转成 core 能读的中立消息。

        顺序是「谁离这一回合更近」：回合列 → 本次尝试列 → envelope。续跑拿到的是**新建的**尝试行，
        它的 `result_history` 是空的（实测），旧引擎留下的那几行在 `turns.message_history_json` 上；
        而会话列只记跑完的回合，挂起这一回合不在里面（envelope 因此可能是空的）。
        转不动就交空 —— 交空让上面那条不补 checkpoint，比按猜的形状续跑好。
        """
        raw = turn.get("message_history") or turn.get("message_history_json") or attempt.get("result_history") or []
        if isinstance(raw, str):
            try:
                raw = json.loads(raw or "[]")
            except json.JSONDecodeError:
                raw = []
        if isinstance(raw, str):
            try:
                raw = json.loads(raw or "[]")
            except json.JSONDecodeError:
                raw = []
        if isinstance(raw, list) and looks_like_legacy_wire_history(raw):
            try:
                converted = migrate_history(session={"message_history_json": json.dumps(raw, ensure_ascii=False)})
            except MigrationBlocked:
                return []
            messages = [dict(message) for message in converted.messages]
        else:
            messages = [dict(message) for message in (payload.get("messages") or []) if isinstance(message, Mapping)]
        return [message for message in messages if str(message.get("role") or "") != "system"]

    def _core_history_payload(
        self,
        store: AgentStore,
        session_id: str,
        attempt: Mapping[str, Any],
        turn: Mapping[str, Any],
        session: Mapping[str, Any],
    ) -> list[Any]:
        """core 会话读历史的那份来源：本次尝试/回合自己的现场 → 会话列 → 迁移出来的 envelope。

        顺序按「谁离这一回合更近」排。会话列在每一次成功回合后被重写成完整的中立 transcript，
        所以它在「已经在 core 上跑过」之后就是权威；只有迁好了但还没跑过任何 core 回合的会话
        才仍然带着旧引擎的 wire JSON —— 那种时候 envelope 才是权威，把旧形状当中立历史读会
        把整段上下文读空（这一条就是那么被读空的）。
        """
        stored = (
            attempt.get("result_history")
            or attempt.get("base_history")
            or turn.get("message_history")
            or []
        )
        payload: list[Any] = []
        if stored:
            payload = self._readable_history(store, session_id, list(stored), "本次尝试/回合留下的历史")
        else:
            column = list(session.get("message_history") or [])
            if column:
                payload = self._readable_history(store, session_id, column, "会话列里的历史")
            else:
                payload = self._migrated_envelope_payload(store, session_id)
        # 开头那条 system 是**上一个回合**按当时的授权模式与记忆块写出来的指令。带着它进新回合，
        # 等于作者改了模式之后引擎还照着旧措辞办 —— 指令由本回合重新生成，历史只带问答。
        def role_of(item: Any) -> str:
            if isinstance(item, Mapping):
                return str(item.get("role") or "")
            return str(getattr(item, "role", "") or "")

        return [item for item in payload if role_of(item) != "system"]

    def _migrated_envelope_or_none(self, store: AgentStore, session_id: str) -> list[Any] | None:
        """迁移记录里那份中立历史；`None` = 根本没有可用的迁移记录（没迁、或迁被阻塞）。"""
        envelope = store.load_history_envelope(session_id)
        if not envelope:
            return None
        payload = json.loads(envelope.get("payload_json") or "{}")
        if str(envelope.get("status") or "") == "migrated":
            return list(payload.get("messages") or [])
        return None

    def _migrated_envelope_payload(self, store: AgentStore, session_id: str) -> list[Any]:
        return self._migrated_envelope_or_none(store, session_id) or []

    def _pending_with_previews(
        self,
        pending: Mapping[str, Any] | None,
        *,
        registry: AgentToolRegistry,
        context: AgentToolContext,
    ) -> dict[str, Any] | None:
        """core 交回的挂起批次补上 preview —— 作者批准的那张卡必须有可核对的预览。

        作者批准时必须看到那笔写到底改什么，所以预览在服务侧算，而不是信模型给的回执。
        """
        if not pending:
            return None
        items: list[dict[str, Any]] = []
        for raw in pending.get("items") or []:
            item = dict(raw)
            if str(item.get("kind") or "") == "approval":
                item["preview"] = self._tool_preview(
                    registry,
                    context,
                    str(item.get("tool_name") or ""),
                    item.get("args") or {},
                    str(item.get("tool_call_id") or ""),
                )
            items.append(item)
        if not items:
            return None
        kinds = {str(item.get("kind") or "") for item in items}
        return {"kind": next(iter(kinds)) if len(kinds) == 1 else "mixed", "items": items}

    def _core_checkpoint(
        self,
        *,
        registry: AgentToolRegistry,
        context: AgentToolContext,
        run_id: str,
        messages: Sequence[Any],
        pending: Mapping[str, Any],
        exposure_manifest: Mapping[str, Any] | None = None,
        outcome_status: str = "suspended",
        deadline_at: float | None = None,
    ) -> dict[str, Any]:
        """把 core 暂停那一刻的批次打包成 P08#2 的恢复凭据（同事务写进 checkpoint 表）。"""
        batch: list[ToolCall] = []
        for message in reversed(list(messages)):
            if isinstance(message, AssistantMessage):
                calls = [block for block in message.content or [] if isinstance(block, ToolCall)]
                if calls:
                    batch = calls
                    break
        suspended = {str(item.get("tool_call_id") or "") for item in pending.get("items") or []}
        landed = {
            message.tool_call_id
            for message in messages
            if isinstance(message, ToolResultMessage) and not (message.details or {}).get("storyide_suspend")
        }
        stable_context_snapshot = dict(context.context_snapshot)
        stable_context_snapshot.pop("resume_recovery_mode", None)
        stable_context = replace(context, context_snapshot=stable_context_snapshot)
        transcript_instructions = next(
            (message for message in messages if isinstance(message, SystemMessage)),
            None,
        )
        instruction_text = ""
        if transcript_instructions is not None:
            instruction_parts = [content_text(transcript_instructions.content)]
            instruction_parts.extend(
                str(value)
                for key, value in (transcript_instructions.sections or {}).items()
                # 2026-11-28：**授权指引不进指纹**。它是「这一刻的许可」的说明，
                # 模式一变它就变 —— 算进指纹会让「卡挂着时改模式」在批准后
                # 恢复失败（`checkpoint 的指令指纹已变化`）。
                # 指令指纹该钉的是「模型被告知要做什么」，不是「当前允许它做什么」。
                if value is not None and key != "_authorization_mode_guidance"
            )
            instruction_text = "\n\n".join(part for part in instruction_parts if part)
        from .agent_harness import canonical_instructions_for_fingerprint

        return as_record(
            checkpoint_from_pause(
                run_id=run_id,
                tool_calls=batch,
                executed_tool_call_ids=[call.id for call in batch if call.id in landed],
                pending_tool_call_ids=[call.id for call in batch if call.id in suspended],
                transcript=list(messages),
                context=context,
                registry=registry,
                instructions_fingerprint=(
                    str(context.context_snapshot.get("instructions_fingerprint") or "")
                    or (
                        fingerprint_value(canonical_instructions_for_fingerprint(instruction_text))
                        if instruction_text
                        else ""
                    )
                    or fingerprint_value(canonical_instructions_for_fingerprint(instructions_for(stable_context)))
                ),
                exposure_manifest=exposure_manifest,
                outcome_status=outcome_status,
                config_fingerprint=(
                    str(context.context_snapshot.get("resume_config_fingerprint") or "")
                    or str(context.context_snapshot.get("config_fingerprint") or "")
                ),
                policy_fingerprint=policy_fingerprint(policy_for_context(stable_context)),
                deadline_at=deadline_at,
            )
        )

    def _failed_continuation_checkpoint(
        self,
        *,
        registry: AgentToolRegistry,
        context: AgentToolContext,
        run_id: str,
        messages: Sequence[Any],
        outcome_status: str,
        exposure_manifest: Mapping[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """Freeze a fully settled last tool batch so an explicit retry can use P08's assembler."""
        source = list(messages)
        batch_index = -1
        batch: list[ToolCall] = []
        for index in range(len(source) - 1, -1, -1):
            message = source[index]
            if not isinstance(message, AssistantMessage):
                continue
            candidate = [block for block in message.content or [] if isinstance(block, ToolCall)]
            if candidate:
                batch_index = index
                batch = candidate
                break
        if not batch:
            return None
        result_indexes: dict[str, int] = {}
        for index, message in enumerate(source[batch_index + 1 :], start=batch_index + 1):
            if (
                isinstance(message, ToolResultMessage)
                and not (message.details or {}).get("storyide_suspend")
            ):
                result_indexes[message.tool_call_id] = index
        if any(call.id not in result_indexes for call in batch):
            return None
        transcript = source[: max(result_indexes[call.id] for call in batch) + 1]
        checkpoint = self._core_checkpoint(
            registry=registry,
            context=context,
            run_id=run_id,
            messages=transcript,
            pending={"items": []},
            outcome_status=outcome_status,
            exposure_manifest=exposure_manifest,
        )
        payload_json = json.dumps(
            checkpoint.get("payload") or {}, ensure_ascii=False, separators=(",", ":"), default=str
        )
        if serialized_size(payload_json) > MAX_CHECKPOINT_CHARS:
            return None
        return checkpoint

    async def resolve_interaction(
        self,
        project_id: str,
        session_id: str,
        turn_id: str,
        *,
        approved: bool | None = None,
        answer: str | None = None,
        reason: str = "",
        interaction_id: str | None = None,
        tool_call_id: str | None = None,
        version: int | None = None,
    ) -> dict[str, Any]:
        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise KeyError("agent turn not found")
        pending = turn.get("pending_interaction")
        turn_context = turn.get("context") if isinstance(turn.get("context"), Mapping) else {}
        planstep = str(turn_context.get("kind") or "") == "planstep"
        planstep_plan = str(turn_context.get("plan_id") or "")
        items = list((pending or {}).get("items") or [])
        # An idempotent replay can arrive while a later batch is waiting.
        # Consult its own receipt without applying it to the current card.
        targets_another_batch = bool(interaction_id or tool_call_id) and not any(
            matches_interaction(item, interaction_id, tool_call_id) for item in items
        )
        if turn["status"] != "waiting_user" or not pending or targets_another_batch:
            candidate = store.get_interaction(interaction_id) if interaction_id else None
            if interaction_id is None and tool_call_id:
                candidate = next(
                    (item for item in store.list_interactions(turn_id) if item.get("tool_call_id") == tool_call_id),
                    None,
                )
            if candidate is not None and (
                candidate.get("turn_id") != turn_id or candidate.get("session_id") != session_id
                or not matches_interaction(candidate, interaction_id, tool_call_id)
            ):
                raise KeyError("agent interaction not found")
            if candidate is not None and candidate.get("status") == "expired":
                raise AgentExpired("agent interaction has expired")
            if candidate is not None and candidate.get("status") == "stale":
                raise AgentConflict("agent interaction is stale and requires a new preview")
            if candidate is not None and candidate.get("status") == "resolved":
                saved = candidate.get("decision") if isinstance(candidate.get("decision"), Mapping) else {}
                replay = resolve_pending_decision(
                    [candidate], pending_kind=str(candidate["kind"]),
                    interaction_id=interaction_id, tool_call_id=tool_call_id,
                    approved=approved, answer=answer, reason=reason, version=version,
                )
                if replay.kind == "approval":
                    # Legacy decisions omitted an empty reason.
                    saved = {"reason": "", **saved}
                if replay.decision == saved:
                    return store.public_turn(turn) or {}
                raise AgentConflict("agent interaction already has a conflicting decision")
            raise ValueError("agent turn is not waiting for user input")
        resolution = resolve_pending_decision(
            items,
            pending_kind=str(pending.get("kind") or ""),
            interaction_id=interaction_id,
            tool_call_id=tool_call_id,
            approved=approved,
            answer=answer,
            reason=reason,
            version=version,
        )
        selected = resolution.selected
        if resolution.kind == "approval" and not interaction_id and not tool_call_id:
            # Keep the legacy single-card shortcut only where a duplicate
            # decision cannot silently approve a different operation.
            if any(
                item["kind"] == "approval" and item["id"] != selected.get("interaction_id")
                for item in store.list_interactions(turn_id)
            ):
                raise ValueError("provide interaction_id or tool_call_id for this turn's next approval")
        resolved = store.resolve_interaction(
            turn_id=turn_id,
            interaction_id=interaction_id or selected.get("interaction_id"),
            tool_call_id=tool_call_id or resolution.tool_call_id,
            version=version or selected.get("version"),
            decision=resolution.decision,
        )
        resume_attempt = resolved.get("resume_attempt")
        if resolved.get("idempotent"):
            # A replay can wake a pending resume, but cannot emit a second decision.
            if not resume_attempt:
                return store.public_turn(store.get_turn(turn_id) or turn) or {}
        else:
            attempt = store.get_attempt(str(turn.get("current_attempt_id") or ""))
            run_id = str((attempt or {}).get("run_id") or f"agent_run_{uuid.uuid4().hex}")
            attempt_id = str((attempt or {}).get("id") or turn.get("current_attempt_id") or "")
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=run_id,
                attempt_id=attempt_id,
                event_type=resolution.event_type,
                status="queued" if resume_attempt else "waiting_user",
                payload=resolution.event_payload,
            )
        if resume_attempt:
            turn = store.get_turn(turn_id) or turn
            if planstep and planstep_plan:
                # AC20：具体工具批准后由计划驱动从同一 checkpoint 续跑，
                # 不再把 planstep 回合交给普通 `_run_turn`。
                self.start_plan_execution(project_id, planstep_plan)
            else:
                self._schedule_turn(
                    project_id,
                    session_id,
                    turn,
                    attempt_id=str(resume_attempt["id"]),
                    run_id=str(resume_attempt.get("run_id") or ""),
                )
        await self._notify_session(project_id, session_id)
        return store.public_turn(store.get_turn(turn_id) or turn) or {}

    async def retry(self, project_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        """Queue an explicit retry without creating a second user message."""

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise KeyError("agent turn not found")
        if turn["status"] not in {"failed", "canceled", "expired", "outcome_unknown"}:
            raise ValueError("only failed, canceled, expired, or unknown turns can be retried")
        if store.has_reconciled_applied_operation(turn_id):
            raise AgentConflict(
                "retry_requires_reconciliation: a mutating operation was proven applied; "
                "review its recorded result and start a new request instead of replaying it"
            )
        if store.has_unknown_mutating_operation(turn_id):
            raise AgentConflict(
                "retry_requires_reconciliation: mutating Agent operation outcome is unknown; "
                "reconcile before retry after checking the workspace effect"
            )
        current_attempt = store.get_attempt(str(turn.get("current_attempt_id") or ""))
        operations = store.list_operations(turn_id)
        applied_operations = [item for item in operations if str(item.get("status") or "") == "applied"]
        retry_trigger = "retry"
        if applied_operations:
            history = (
                current_attempt.get("result_history")
                if current_attempt is not None
                else None
            ) or turn.get("message_history") or []
            assistant_calls: set[tuple[str, str, str]] = set()
            terminal_results: set[tuple[str, str]] = set()
            for message in history if isinstance(history, list) else ():
                if not isinstance(message, Mapping):
                    continue
                role = str(message.get("role") or "")
                if role == "assistant":
                    for block in message.get("content") or ():
                        if not isinstance(block, Mapping) or str(block.get("type") or "") != "toolCall":
                            continue
                        call_id = str(block.get("id") or "")
                        name = str(block.get("name") or "")
                        args = block.get("arguments") if isinstance(block.get("arguments"), Mapping) else {}
                        if call_id and name:
                            assistant_calls.add((call_id, name, _tool_args_hash(args)))
                elif role == "toolResult" and not bool(message.get("is_error")):
                    call_id = str(message.get("tool_call_id") or "")
                    name = str(message.get("tool_name") or "")
                    if call_id and name:
                        terminal_results.add((call_id, name))
            covered = all(
                (
                    str(operation.get("tool_call_id") or ""),
                    str(operation.get("tool_name") or ""),
                    str(operation.get("args_hash") or ""),
                ) in assistant_calls
                and (
                    str(operation.get("tool_call_id") or ""),
                    str(operation.get("tool_name") or ""),
                ) in terminal_results
                for operation in applied_operations
            )
            if not covered:
                raise AgentConflict(
                    "retry_requires_reconciliation: an earlier write is already applied but this attempt "
                    "has no matching durable tool result; review the applied result and start a new request"
                )
            try:
                checkpoint = load_checkpoint(store, turn_id)
            except AgentConflict as exc:
                raise AgentConflict(
                    "retry_requires_reconciliation: the saved applied result has no compatible recovery checkpoint; "
                    "review the recorded result and start a new request"
                ) from exc
            if checkpoint is None:
                raise AgentConflict(
                    "retry_requires_reconciliation: this older attempt has no recovery checkpoint; "
                    "review the recorded applied result and start a new request"
                )
            checkpoint_calls: set[tuple[str, str, str]] = set()
            for message in checkpoint.messages:
                if not isinstance(message, AssistantMessage):
                    continue
                for call in message.content or []:
                    if isinstance(call, ToolCall) and call.id and call.name:
                        checkpoint_calls.add(
                            (call.id, call.name, _tool_args_hash(dict(call.arguments)))
                        )
            if not all(
                (
                    str(operation.get("tool_call_id") or ""),
                    str(operation.get("tool_name") or ""),
                    str(operation.get("args_hash") or ""),
                ) in checkpoint_calls
                for operation in applied_operations
            ):
                raise AgentConflict(
                    "retry_requires_reconciliation: the recovery checkpoint does not cover every applied write; "
                    "review the recorded result and start a new request"
                )
            retry_trigger = "retry_continue"
        previous_task = self._tasks.get((project_id, turn_id))
        if previous_task is not None and not previous_task.done() and previous_task is not asyncio.current_task():
            previous_token = self._tokens.get((project_id, turn_id))
            if previous_token is not None:
                previous_token.cancel()
            await self._notify_session(project_id, session_id)
            await asyncio.gather(previous_task, return_exceptions=True)
        turn = store.get_turn(turn_id) or turn
        # 作者按「重试」就是此刻的动作：拿**现在**的配置再跑一次，而不是重放那份已经
        # 退休的快照。不刷新的话，改过设置之后每一次重试都会被 `resolve_agent_endpoint`
        # 的配置漂移闸拒掉，而它回的那句「please retry」正是重试这条路径永远做不到的事。
        retry_attempt = store.create_retry_attempt(
            turn_id,
            trigger=retry_trigger,
            retry_config=self._provider_snapshot(project_id),
        )
        retry = store.get_turn(turn_id) or turn
        if retry_trigger == "retry":
            retry_context = dict(retry.get("context") or {})
            if "_agent_tool_exposure_manifest" in retry_context:
                retry_context.pop("_agent_tool_exposure_manifest", None)
                store.update_turn(turn_id, context=retry_context)
                retry = store.get_turn(turn_id) or retry
        self._append(
            project_id,
            session_id,
            turn_id=turn_id,
            run_id=str(retry_attempt.get("run_id") or f"agent_run_{uuid.uuid4().hex}"),
            attempt_id=str(retry_attempt["id"]),
            event_type="run_retry",
            status="queued",
            payload={
                "trigger": retry_trigger,
                "previous_status": turn["status"],
                "attempt_no": retry_attempt.get("attempt_no"),
                "retry_of_attempt_id": retry_attempt.get("retry_of_attempt_id"),
            },
        )
        self._schedule_turn(
            project_id,
            session_id,
            retry,
            attempt_id=str(retry_attempt["id"]),
            run_id=str(retry_attempt.get("run_id") or ""),
        )
        await self._notify_session(project_id, session_id)
        return store.public_turn(retry) or {}

    async def regenerate(self, project_id: str, session_id: str, turn_id: str) -> dict[str, Any]:
        """Regenerate a safe plain answer as a new attempt on the same turn."""

        store = self._store(project_id)
        turn = store.get_turn(turn_id)
        if turn is None or turn["session_id"] != session_id:
            raise KeyError("agent turn not found")
        current_attempt = store.get_attempt(str(turn.get("current_attempt_id") or ""))
        if (
            turn["status"] in {"queued", "running", "waiting_user"}
            and current_attempt is not None
            and str(current_attempt.get("trigger") or "") == "regenerate"
        ):
            # A repeated HTTP request after a lost response returns the already
            # accepted regeneration instead of creating or scheduling a second one.
            if turn["status"] == "queued":
                self._schedule_turn(
                    project_id,
                    session_id,
                    turn,
                    attempt_id=str(current_attempt["id"]),
                    run_id=str(current_attempt.get("run_id") or ""),
                )
            return store.public_turn(turn) or {}
        if turn["status"] != "succeeded":
            raise AgentConflict("only a completed answer can be regenerated")
        if not store.can_regenerate_turn(turn_id):
            raise AgentConflict(
                "regenerate_not_safe: only the latest plain successful answer without tools, "
                "artifacts, or task bindings can be regenerated"
            )

        previous_task = self._tasks.get((project_id, turn_id))
        if previous_task is not None and not previous_task.done() and previous_task is not asyncio.current_task():
            previous_token = self._tokens.get((project_id, turn_id))
            if previous_token is not None:
                previous_token.cancel()
            await asyncio.gather(previous_task, return_exceptions=True)
        turn = store.get_turn(turn_id) or turn
        attempt = store.create_retry_attempt(
            turn_id,
            trigger="regenerate",
            retry_config=self._provider_snapshot(project_id),
            return_created=True,
        )
        regenerated = store.get_turn(turn_id) or turn
        if attempt.get("_created"):
            self._append(
                project_id,
                session_id,
                turn_id=turn_id,
                run_id=str(attempt.get("run_id") or f"agent_run_{uuid.uuid4().hex}"),
                attempt_id=str(attempt["id"]),
                event_type="run_retry",
                status="queued",
                payload={
                    "trigger": "regenerate",
                    "previous_status": "succeeded",
                    "attempt_no": attempt.get("attempt_no"),
                    "retry_of_attempt_id": attempt.get("retry_of_attempt_id"),
                },
            )
        self._schedule_turn(
            project_id,
            session_id,
            regenerated,
            attempt_id=str(attempt["id"]),
            run_id=str(attempt.get("run_id") or ""),
        )
        await self._notify_session(project_id, session_id)
        return store.public_turn(regenerated) or {}
