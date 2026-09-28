"""PydanticAI tool registry for StoryIDE's rebuilt agent.

The model only sees tools registered here.  HTTP handlers and the browser do
not select a StoryIDE function by name or pass through provider-controlled
authority fields.
"""

from __future__ import annotations

import asyncio
import difflib
import hashlib
import inspect
import json
import os
import re
import signal
import shutil
import shlex
import sys
import tempfile
from dataclasses import dataclass, field, replace
from fnmatch import fnmatch
from pathlib import Path
from typing import Any, Awaitable, Callable, Literal, Mapping, Sequence

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .agent_authorization import decide_tool_authorization, normalize_authorization_mode
from .agent_memory import (
    AgentMemoryConflict,
    AgentMemoryStore,
    memory_reference_records,
)
from .agent_tool_outcomes import (
    ToolArgsInvalid,
    ToolCancelled,
    ToolDeferred,
    ToolOutcome,
    ToolRejected,
)
from .context_builder import build_context
from .agent_limits import bounded_value, payload_too_large, serialized_size
from .agent_skills import SkillError, SkillRuntime, project_skill_roots
from .agent_store import AgentConflict
from .story_narrative import NarrativeError, NarrativeStore
from .story_rag import retrieve_story_context
from .scope_projection import (
    HIDDEN_BUDGET_SCALAR_KEYS,
    SCOPE_ROW_IDENTITY_KEYS,
    project_cognitive_record,
    trim_scope_rows,
)
from .story_knowledge import read_story_rule_documents
from .project_text import inside_hidden_path, project_free_text_paths
from .story_review import ReviewError, ReviewService
from .story_semantics import SemanticError, analyze_story_document, find_story_references, preview_refactor
from .story_documents import ChapterDocumentAdapter
from .story_job_worker import StoryJobWorker
from .story_state import (
    CHAPTER_STATUSES,
    COGNITION_BEARING_RECORD_TYPES,
    ENTITY_KINDS,
    FACT_STATUSES,
    RELATION_CONFIDENCES,
    RELATION_SOURCES,
    RELATION_STATUSES,
    RELATION_TYPES,
    RELATION_VISIBILITIES,
    RELATION_TYPE_ALIASES_BY_ID,
    THREAD_STATUSES,
    StoryStateError,
    StoryStateStore,
    canonical_relation_type,
)
from .utils import get_note_content


ToolAccess = Literal["read", "propose", "mutate", "author_action"]
ToolHandler = Callable[["AgentToolContext", BaseModel], Any | Awaitable[Any]]
ToolPreview = Callable[["AgentToolContext", BaseModel], Mapping[str, Any]]
# `asyncio.wait_for` 的超时异常在发布下界上接不住：3.10 里 `asyncio.TimeoutError` 与内置
# `TimeoutError` 是两个类，3.11 才把它们并成一个（`except TimeoutError` 在 3.10 上会让
# `run_bash` 的取消路径直接漏出 asyncio 异常，而不是走 SIGKILL 兜底 —— CI python-floor 3.10 实测）。
# 所有包着 `wait_for` 的 try 都点这个元组，两个版本同一写法。
WAIT_TIMEOUT_ERRORS: tuple[type[BaseException], ...] = (TimeoutError, asyncio.TimeoutError)
MAX_TOOL_ARGS_CHARS = 240_000
# Context and rule documents are already bounded by their own builders, but
# they are intentionally larger than ordinary CRUD responses.  Keeping this
# allowance on the definitions prevents the generic 20k response guard from
# turning valid provider-sized context into a synthetic ``payload_too_large``
# result before it reaches the model.
MAX_CONTEXT_TOOL_RESULT_CHARS = 80_000
MAX_STORY_RULES_TOOL_RESULT_CHARS = 80_000


class AgentLoopCircuitOpen(RuntimeError):
    """A deterministic loop-safety signal that must stop the model run."""

    code = "agent_loop_circuit_open"

    def __init__(self, reason: str, message: str) -> None:
        self.reason = str(reason or "loop_safety")
        self.message = str(message or "Agent loop stopped by the safety circuit")
        super().__init__(self.message)


class AgentPlanBudgetExceeded(RuntimeError):
    """The current execution plan has used its server-owned mutation budget."""

    code = "agent_plan_budget_exhausted"

    def __init__(self, limit: int, completed: int) -> None:
        self.limit = max(0, int(limit))
        self.completed = max(0, int(completed))
        self.message = (
            f"Agent 本轮已完成 {self.completed} 个变更，达到计划变更预算（{self.limit}），"
            "已停止继续写入。请基于当前进度发送更小的后续任务。"
        )
        super().__init__(self.message)


class AgentPlanPhaseViolation(RuntimeError):
    """A model attempted to mutate before the mandatory inspection phase."""

    code = "agent_plan_phase_violation"

    def __init__(self, message: str | None = None) -> None:
        self.message = message or "Agent 在读取当前上下文前尝试写入，已阻止本次变更。"
        super().__init__(self.message)


def _empty_tool_result(value: Any) -> bool:
    """Recognize empty retrieval-like results without treating status objects as empty."""

    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    if isinstance(value, (bytes, bytearray, list, tuple, set, frozenset)):
        return not value
    if isinstance(value, Mapping):
        if not value:
            return True
        for key in ("results", "items", "entities", "matches", "data"):
            if key in value and not value[key]:
                return True
    return False


@dataclass
class ToolLoopGuard:
    """Small deterministic guard for repeated or fruitless tool calls.

    It is intentionally independent of model self-assessment: the hard
    circuit only consumes observable tool-call signatures and return values.
    """

    max_identical_consecutive: int = 2
    max_empty_consecutive: int = 3
    max_identical_state_consecutive: int = 2
    max_mutations: int | None = None
    require_inspection: bool = False
    _last_signature: str = field(default="", init=False, repr=False)
    _identical_consecutive: int = field(default=0, init=False, repr=False)
    _empty_consecutive: int = field(default=0, init=False, repr=False)
    _identical_state_consecutive: int = field(default=0, init=False, repr=False)
    _last_state_fingerprint: str = field(default="", init=False, repr=False)
    _state_history: list[str] = field(default_factory=list, init=False, repr=False)
    _error_consecutive: int = field(default=0, init=False, repr=False)
    _mutation_count: int = field(default=0, init=False, repr=False)
    _inspection_complete: bool = field(default=False, init=False, repr=False)
    _verification_complete: bool = field(default=False, init=False, repr=False)

    def configure_plan(
        self,
        *,
        max_mutations: int | None,
        require_inspection: bool,
        initial_mutations: int = 0,
    ) -> None:
        """Apply a server-created plan envelope to this run's guard."""

        self.max_mutations = (
            max(0, int(max_mutations)) if max_mutations is not None else None
        )
        self.require_inspection = bool(require_inspection)
        self._mutation_count = max(0, int(initial_mutations))
        self._inspection_complete = not self.require_inspection
        self._verification_complete = False

    @property
    def mutation_count(self) -> int:
        return self._mutation_count

    @property
    def inspection_complete(self) -> bool:
        return self._inspection_complete

    @property
    def verification_complete(self) -> bool:
        return self._verification_complete

    def mark_server_inspection(self) -> None:
        """Record a bounded server-side read performed before a safe write."""

        self._inspection_complete = True

    def mark_server_verification(self) -> None:
        """Record a durable server-owned postflight verification.

        A successful operation journal transition is stronger evidence than a
        model repeating a read after the write.  Keep this explicit so an
        unrelated read cannot accidentally satisfy the completion gate.
        """

        self._inspection_complete = True
        self._verification_complete = True

    def before_call(self, tool_name: str, raw_args: Any, *, mutating: bool = False) -> None:
        signature = f"{str(tool_name).strip()}:{_tool_args_hash(raw_args)}"
        if signature == self._last_signature:
            self._identical_consecutive += 1
        else:
            self._last_signature = signature
            self._identical_consecutive = 1
        if self._identical_consecutive >= max(2, int(self.max_identical_consecutive)):
            raise AgentLoopCircuitOpen(
                "duplicate_tool_call",
                f"Agent 已连续重复调用相同工具和参数（{tool_name}），为避免原地循环已停止。",
            )
        if mutating:
            if self.require_inspection and not self._inspection_complete:
                raise AgentPlanPhaseViolation()
            if self.max_mutations is not None and self._mutation_count >= self.max_mutations:
                raise AgentPlanBudgetExceeded(self.max_mutations, self._mutation_count)
            self._mutation_count += 1
            self._verification_complete = False

    def observe_result(
        self,
        result: Any,
        *,
        tool_name: str = "",
        read_only: bool = False,
    ) -> None:
        if read_only:
            self._inspection_complete = True
        elif (
            tool_name == "write_chapter"
            and isinstance(result, Mapping)
            and str(result.get("status") or "").casefold() == "committed"
            and str(result.get("after_hash") or "").strip()
            and isinstance(result.get("chapter"), Mapping)
        ):
            # write_chapter reads the live revision before updating and returns
            # the new revision plus after_hash. That durable result is a
            # server-owned verification for this canonical operation; requiring
            # the model to issue a redundant second read only creates a false
            # failure after an otherwise successful author-approved write.
            self._verification_complete = True
        if _empty_tool_result(result):
            self._empty_consecutive += 1
        else:
            self._empty_consecutive = 0
        if self._empty_consecutive >= max(3, int(self.max_empty_consecutive)):
            raise AgentLoopCircuitOpen(
                "empty_tool_result",
                "Agent 已连续收到空结果，为避免无效循环已停止。",
            )
        error_result = isinstance(result, Mapping) and (
            result.get("error")
            or str(result.get("status") or result.get("outcome") or "").casefold()
            in {"error", "failed", "failure"}
        )
        # A successful mutation can legitimately return the same compact
        # status (for example ``{"applied": true}``) while changing a
        # different record. State-fingerprint convergence is therefore only
        # meaningful for read-only inspection results; exact duplicate calls
        # remain guarded above for all tools.
        if not _empty_tool_result(result) and read_only and not error_result:
            state_fingerprint = _tool_args_hash(result)
            if state_fingerprint == self._last_state_fingerprint:
                self._identical_state_consecutive += 1
            else:
                self._last_state_fingerprint = state_fingerprint
                self._identical_state_consecutive = 1
            self._state_history.append(state_fingerprint)
            self._state_history = self._state_history[-6:]
            if self._identical_state_consecutive >= max(2, int(self.max_identical_state_consecutive)):
                raise AgentLoopCircuitOpen(
                    "no_progress_state",
                    "Agent 连续获得相同的非空状态，未产生可观测进展，已停止。",
                )
            if (
                len(self._state_history) >= 4
                and self._state_history[-1] == self._state_history[-3]
                and self._state_history[-2] == self._state_history[-4]
                and self._state_history[-1] != self._state_history[-2]
            ):
                raise AgentLoopCircuitOpen(
                    "state_oscillation",
                    "Agent 的工具状态在两个结果之间振荡，未产生可观测进展，已停止。",
                )
        if error_result:
            self._error_consecutive += 1
        else:
            self._error_consecutive = 0
        if self._error_consecutive >= 3:
            raise AgentLoopCircuitOpen(
                "repeated_tool_error",
                f"Agent 连续收到 {self._error_consecutive} 次工具错误，已停止以避免发散。",
            )


@dataclass(frozen=True)
class AgentToolContext:
    """Server-owned dependencies available to one model tool call."""

    project_id: str
    session_id: str
    turn_id: str
    run_id: str
    attempt_id: str
    store: StoryStateStore
    notes_root: Path
    workspace_root: Path | None = None
    context_snapshot: Mapping[str, Any] = field(default_factory=dict)
    tool_call_id: str | None = None
    is_cancelled: Callable[[], bool] | None = None
    worker_id: str | None = None
    lease_token: str | None = None
    lease_is_valid: Callable[[], bool] | None = None
    approved_interactions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    # 作者已经拒绝过的那几笔：Python core 侧「等作者」由这座网关说出口，
    # 所以「没批过」与「批过又被拒」必须分得开 —— 把拒绝当成没问过，
    # 等于让作者每按一次「拒绝」就再收到一次同样的审批提示。
    declined_interactions: Mapping[str, Mapping[str, Any]] = field(default_factory=dict)
    operation_journal: Any | None = None
    available_tool_names: frozenset[str] | None = None
    authorization_mode: str = "ask"
    loop_guard: ToolLoopGuard | None = None
    operation_id: str | None = None
    # PydanticAI 有自己的 deferred-tool 通道，未批准的调用在进到网关之前就被挂起；
    # Python core 没有，所以「挂起还是拒绝」必须由调用方说明。默认 False 保持旧路径一字不变。
    defer_unapproved: bool = False


@dataclass(frozen=True)
class ToolDefinition:
    """One model-visible tool and its StoryIDE adapter."""

    name: str
    description: str
    args_model: type[BaseModel]
    category: str
    access: ToolAccess
    handler: ToolHandler
    requires_approval: bool = False
    model_visible: bool = True
    # Compatibility adapters stay registered so persisted calls can be read
    # and migrated, but the current Agent contract must be able to identify
    # them without relying on names or descriptions.
    legacy: bool = False
    sequential: bool = False
    max_result_chars: int = 20_000
    risk_level: Literal["low", "medium", "high"] = "low"
    preview: ToolPreview | None = None
    # Canon mutations are committed immediately after the author approves the
    # tool call. This removes a duplicate post-conversation review click while
    # leaving the tool approval and Story Commit as the audit boundary.
    auto_commit_on_approval: bool = False


def _bounded(value: Any, max_chars: int) -> Any:
    """Keep tool returns useful to the model without leaking huge documents."""

    return bounded_value(value, max_chars)


def _workspace_root(ctx: AgentToolContext) -> Path:
    """Return the project document root used by basic workspace tools."""

    root = Path(ctx.workspace_root or ctx.notes_root).expanduser().resolve()
    if not root.exists() or not root.is_dir():
        raise StoryStateError("project workspace is not available")
    return root


def _workspace_path_text(raw_path: str) -> str:
    """`_workspace_path` 说"不存在"时回显的那一段文本 —— 只有这一份算法。

    被视角隐掉的路径要复用**同一个句子**（DEC-003②：挡住与不存在不许有可分辨的外部状态），
    所以拼接方式不能在各调用点各写一遍。
    """

    return str(raw_path or ".").strip() or "."


def _workspace_path(
    ctx: AgentToolContext,
    raw_path: str,
    *,
    must_exist: bool = False,
    directory: bool | None = None,
) -> tuple[Path, str]:
    """Resolve one user/model path without allowing workspace escape or dotfiles."""

    root = _workspace_root(ctx)
    text = _workspace_path_text(raw_path)
    candidate = Path(text).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    resolved = candidate.resolve(strict=False)
    try:
        relative = resolved.relative_to(root)
    except ValueError as exc:
        raise StoryStateError("workspace path must stay inside the project workspace") from exc
    if any(part.startswith(".") for part in relative.parts):
        raise StoryStateError("hidden workspace paths are not available to the Agent")
    if must_exist and not resolved.exists():
        raise StoryStateError(f"workspace path not found: {text}")
    if directory is True and not resolved.is_dir():
        raise StoryStateError(f"workspace path is not a directory: {text}")
    if directory is False and not resolved.is_file():
        raise StoryStateError(f"workspace path is not a file: {text}")
    display = relative.as_posix() if relative.parts else "."
    return resolved, display


def _reject_direct_chapter_write(ctx: AgentToolContext, path: Path) -> None:
    """Keep registered chapter files on the revisioned canonical-write path."""

    target = path.resolve()
    notes_root = Path(ctx.notes_root).expanduser().resolve()
    for chapter in ctx.store.list_chapters():
        note_path = str(chapter.get("note_path") or "").strip().replace("\\", "/")
        if not note_path:
            continue
        if (notes_root / note_path).resolve() == target:
            raise StoryStateError(
                "chapter content must be written through write_chapter so the revision and Story Commit are recorded"
            )


def _withheld_record(active: Mapping[str, Any], verdict: Mapping[str, Any]) -> dict[str, Any]:
    """挡下的那条只回身份与理由 —— §4.3 要的是"不揭露"，连顺带回声都不该有。"""

    return {
        "record_type": str(verdict.get("record_type") or ""),
        "record_id": str(verdict.get("record_id") or ""),
        "reason": str(verdict.get("reason") or ""),
        "epistemic": str(verdict.get("epistemic") or ""),
        "coverage_gap": bool(verdict.get("coverage_gap")),
        "viewer_entity_id": active["viewer_entity_id"],
    }


def _canonical_record_text(record_type: str, payload: Mapping[str, Any]) -> str:
    fields = {
        "fact": ("predicate", "object_value", "status"),
        "relationship": ("relation_type", "status"),
        "relationship_episode": ("status", "occurrence", "note"),
        "event": ("title", "summary", "occurrence"),
        "thread": ("title", "summary", "status"),
        "thread_node": ("stage", "note", "occurrence"),
    }.get(record_type, ())
    return "\n".join(
        f"{name}: {payload[name]}" for name in fields if str(payload.get(name) or "").strip()
    )


def _scope_partition(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    rows: list[tuple[str, str, Any]],
) -> tuple[list[Any], list[dict[str, Any]]]:
    """一次批量判定把候选切成两堆：`[(类型, id, 负载)]` → (可给, 挡下)。

    两档都要问：`filtered` 说的是"这一趟按视角裁"，不是"可以完全不问判定" ——
    `private` 那一类记录连作者档也不进模型（DEC-007），而作者档那一支的判定只会挡这一道门。
    """

    # 空串、别的项目的 id、已被删掉的引用都不是"本项目的可判记录"：直接送进判定会换来
    # 一句 `record_id is required`，一次清单调用整个炸掉（2026-09-27 实测到不绑章的 setting run 就是这样）
    universe = _judgeable(
        ctx.store, [(record_type, record_id) for record_type, record_id, _payload in rows]
    )
    if not universe:
        return [payload for _type, _id, payload in rows], []
    verdicts = ctx.store.filter_records_for_scope(
        universe,
        viewer_entity_id=active["viewer_entity_id"] or None,
        at_position_id=active["story_position_id"] or None,
        reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
    )
    blocked = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in verdicts["excluded"]
    }
    allowed_verdicts = {
        (str(item["record_type"]), str(item["record_id"])): item
        for item in verdicts["allowed"]
    }
    allowed: list[Any] = []
    withheld: list[dict[str, Any]] = []
    for record_type, record_id, payload in rows:
        verdict = blocked.get((record_type, record_id))
        if verdict is None:
            allow_verdict = allowed_verdicts.get((record_type, record_id))
            if active["filtered"] and record_type in {
                "fact", "relationship", "relationship_episode", "event", "thread", "thread_node"
            } and isinstance(payload, Mapping) and allow_verdict is not None:
                projected = project_cognitive_record(
                    payload,
                    allow_verdict,
                    record_type=record_type,
                    record_id=record_id,
                    canonical_text=_canonical_record_text(record_type, payload),
                )
                if projected is None:
                    withheld.append(
                        {
                            **_withheld_record(active, allow_verdict),
                            "reason": "该视角没有可发送的人物信念投影",
                        }
                    )
                else:
                    # Retain unjudged prose until the gateway boundary so it can
                    # remove it from model history and preserve the author-only audit.
                    if "notes" in payload:
                        projected["notes"] = payload["notes"]
                    allowed.append(projected)
            else:
                allowed.append(payload)
        else:
            withheld.append(_withheld_record(active, verdict))
    if active["filtered"] and allowed:
        # DEC-003（2026-09-27）：**允许给出的那一行不因为自己可见就豁免它的引用。**
        # 名单面过去只裁"哪一行可给"，行里的 `participant_entity_ids` / `entity_ids` 这类
        # 指向别处的 id 原样跟着走 —— 清单表那把尺子（列表元素 + 字典的键）量到过。
        # 现在可给的那些行再过一遍同一份树过滤器，被挡的引用整格抹掉并留痕。
        trimmed, inner = _scope_filter_tree(ctx, active, allowed, judge_rows=False)
        return trimmed, _unique_withheld([*withheld, *inner])
    return allowed, withheld


def _sliced(rows: list[Any]) -> Callable[[int, int], list[Any]]:
    """把"存储层一次就端全的那张表"包成分页接口（章节/事实/关系/伏线/发现/提案都没有 offset）。"""

    def fetch(offset: int, size: int) -> list[Any]:
        return rows[offset : offset + size]

    return fetch


def _scope_window(
    limit: int,
    fetch_page: Callable[[int, int], list[Any]],
    judge: Callable[[list[Any]], tuple[list[Any], list[dict[str, Any]]]],
) -> tuple[list[Any], list[dict[str, Any]]]:
    """**先判后切**：一页判一次，凑满名额就停 —— 被挡的那一行不许占掉可给那一行的名额。

    原来各处写的都是 `store.list_*()[: args.limit]` 之后才判范围，两处不对：
    1. 窗口里被挡的行把名额吃掉，POV 档拿到比 `limit` 少甚至空的列表，而窗口外明明有可给的行 ——
       这些工具没有 offset，模型问不回来，只能把"没读到"当成"没有"。
    2. `withheld` 因此只说窗口内挡下的那些，读起来像"这一趟能问的都问过了"。

    也不是一次把整表判完：`filter_records_for_scope` 逐条要开好几次查询（2026-09-27 本机实测约
    1.2 ms/条），几百行的表会把一次清单调用拖到几百毫秒。判到凑满即停，代价绑在 `limit` 上；
    只有真被挡下行时才继续往下走。走满名额之后剩下的行既不给也不点名，那正是 `limit` 的含义。
    """

    kept: list[Any] = []
    withheld: list[dict[str, Any]] = []
    previous_page: list[Any] | None = None
    offset = 0
    size = max(1, int(limit))
    while len(kept) < size:
        page = fetch_page(offset, size)
        if not page or page == previous_page:
            # 后半个条件不是防御性装饰：2026-09-27 反向抽查里把存储层的 `offset` 忽略掉，
            # 这一圈就成了死循环 —— 取数层没走而窗口永远填不满。一次工具调用挂住比少给几行严重。
            break
        previous_page = page
        allowed, blocked = judge(page)
        kept.extend(allowed[: size - len(kept)])
        withheld.extend(blocked)
        offset += len(page)
        if len(page) < size:
            break
    return kept, _unique_withheld(withheld)


def resolve_turn_scope(store: StoryStateStore, snapshot: Mapping[str, Any]) -> dict[str, Any]:
    """这一趟（一个回合 / 一次工具读）用**谁的钥匙** —— 唯一一处规则。

    §5.2 写得很直白："story search、图扩展、上下文工具与直接读文件都要携带同一任务范围"。
    两条路径各判一次的结果不会一致：包挡住了、search 没挡住，模型换个工具就把秘密读回来。
    提升到作者档必须是快照显式说的，不能是默认值 —— 这一格以前在生成入口里写死 `scope="author"`。
    """

    from .context_prep import resolve_reader

    scope = str(snapshot.get("scope") or "pov").strip().lower()
    if scope not in {"pov", "author", "project"}:
        scope = "pov"
    bound_id = str(snapshot.get("chapter_id") or "").strip()
    chapter = store.get_chapter(bound_id) if bound_id else None
    purpose_applied, viewer, source = resolve_reader(
        store,
        chapter=chapter,
        scope=scope,
        viewer_entity_id=str(snapshot.get("viewer_entity_id") or "").strip() or None,
    )
    position = str(snapshot.get("story_position_id") or "").strip() or None
    reader_position = str(snapshot.get("reader_position_id") or "").strip() or position
    return {
        "scope": scope,
        "purpose_applied": purpose_applied,
        # 只有真的在按视角读才叫 filtered：认不出视角人物时这一格是 False，读得到但要说出来
        "filtered": purpose_applied == "pov_generation",
        "viewer_entity_id": viewer or "",
        "viewer_entity_source": source,
        "story_position_id": position or "",
        "reader_position_id": reader_position or "",
        "missing_viewer": purpose_applied == "pov_missing",
    }


def _tool_scope(
    ctx: AgentToolContext,
    *,
    chapter_id: str | None = None,
    allow_missing_pov: bool = False,
) -> dict[str, Any]:
    active = resolve_turn_scope(
        ctx.store,
        {**ctx.context_snapshot, "chapter_id": chapter_id or ctx.context_snapshot.get("chapter_id")},
    )
    if active.get("missing_viewer") and not allow_missing_pov:
        raise StoryStateError(
            "pov_viewer_required: this task has no POV character; set the chapter POV or explicitly choose author scope"
        )
    return active


# 旧历史里能被重判的身份：只到"哪条记录"这一格，不猜正文里提到了谁
_HISTORY_RECORD_TYPES = {
    "entity",
    "fact",
    "relationship",
    "relationship_episode",
    "event",
    "thread",
    "thread_node",
    "chapter",
}


def _reference(kind: str, ident: str) -> tuple[str, str] | None:
    """把一格指认归一成 `(类型, 纯 id)`。

    实测里 RAG 的条目会同时给 `type="chapter"` 与 `id="chapter:chapter_xxx"`，
    而 `source_id` 还带 `#scene` 这类片段后缀：不归一就会去问一个不存在的记录，
    一次读工具因此整个报错（判据里那条 `scope reference points at a missing record`）。
    """

    clean_kind = str(kind or "").strip()
    clean_id = str(ident or "").strip()
    if not clean_kind or not clean_id or clean_kind not in _HISTORY_RECORD_TYPES:
        return None
    if clean_id.startswith(f"{clean_kind}:"):
        clean_id = clean_id[len(clean_kind) + 1 :]
    clean_id = clean_id.split("#", 1)[0].strip()
    return (clean_kind, clean_id) if clean_id else None


def _embedded_json(raw: Any) -> Any:
    """把"看着是 JSON 的字符串格"解开来：解不出对象/数组就回 None，调用方按原样留着。

    存储层有些列是**整份载荷装在一个字符串里**回来的（`preflight_json`、`payload_json`）。
    通用树过滤器只走 Mapping/list，不解开就看不见里面写着哪一章（片 9、片 22 各实测到一格）。
    """

    if not isinstance(raw, str) or raw.lstrip()[:1] not in ("{", "["):
        return None
    try:
        parsed = json.loads(raw)
    except ValueError:
        return None
    return parsed if isinstance(parsed, (Mapping, list)) else None


def _records_inside(
    node: Any,
    note_index: Mapping[str, str] | None = None,
    bare_types: Mapping[str, str] | None = None,
) -> list[tuple[str, str]]:
    """从一份旧工具回包里抖出"它端过哪些记录"。

    不看它自己声明的档位：上一回合的回包可能早于这一层（根本没有 `scope` 信封），
    信它自报就等于让被审的那一方决定怎么审。

    `note_index`（笔记路径→章节 id）是给"按文件回来的那一类条目"补身份的：
    检索的笔记块只带 `path`，没有 `type/id`，通用过滤器原本认不出它读的是哪一章，
    于是同一份正文 `read_chapter` 挡住了、检索片段却照样端出去。

    `bare_types`（id→记录类型）是给"整行嵌在别人快照里"的那一类补身份的：
    审计报告的 `context.entities` / `.facts` 端的是存储层原始行，只有 `id` 没有 `type`。
    类型由存储层回答，不在这里按 id 前缀猜。
    """

    found: list[tuple[str, str]] = []
    if isinstance(node, Mapping):
        kind = str(node.get("type") or node.get("record_type") or "").strip()
        ident = str(node.get("id") or node.get("record_id") or "").strip()
        reference = _reference(kind, ident)
        if reference is None and not kind and bare_types:
            reference = _reference(bare_types.get(ident, ""), ident)
        if reference is not None:
            found.append(reference)
        source_id = str(node.get("source_id") or "")
        prefix, _, rest = source_id.partition(":")
        reference = _reference(prefix, rest)
        if reference is not None:
            found.append(reference)
        # 有些行不报自己的身份，只报"我这行活在哪一章里"（审计、发现、引用索引都是这形状）
        located = str(node.get("chapter_id") or "").strip()
        if located:
            found.append(("chapter", located))
        # 提案那一类把身份藏在 `payload` 里：键名自己说了它是哪一类记录（`fact_id`、`entity_id`…）
        # —— 这是键名直说，不是按 id 前缀猜
        for kind_name in _HISTORY_RECORD_TYPES - {"chapter"}:
            subject = str(node.get(f"{kind_name}_id") or "").strip()
            if subject:
                found.append((kind_name, subject))
        if note_index:
            for raw in (node.get("path"), node.get("note_path"), rest if prefix == "note" else None):
                chapter_id = note_index.get(str(raw or "").strip().replace("\\", "/"))
                if chapter_id:
                    found.append(("chapter", chapter_id))
        for key, value in node.items():
            if isinstance(value, (Mapping, list, tuple)):
                found.extend(_records_inside(value, note_index, bare_types))
            else:
                # 有些行的身份装在字符串列里（`setting_candidates.payload_json` 写着 `chapter_id`）：
                # 键名直说的这一层要能走进去，否则这一行在判定看来"没有身份"，就免检了
                embedded = _embedded_json(value)
                if embedded is not None:
                    found.extend(_records_inside(embedded, note_index, bare_types))
    elif isinstance(node, (list, tuple)):
        for item in node:
            found.extend(_records_inside(item, note_index, bare_types))
    return found


def _history_payloads_of(message: Mapping[str, Any]) -> list[Any]:
    """一条工具回包里可能带着结果的几个地方，全都当候选读一遍。

    实测形状（会话列里存的中立历史）：`content` 那段文本才是工具回包，而 `details` 是
    `{"kind": "ok"}` 这样的**状态信封**。只看 `details` 会一行都读不到，
    于是"挡下了"其实什么都没挡 —— 端到端那一趟就是这么抓到的。
    """

    payloads: list[Any] = []
    content = message.get("content")
    if isinstance(content, str):
        texts = [content]
    elif isinstance(content, list):
        texts = [str(block.get("text") or "") for block in content if isinstance(block, Mapping)]
    else:
        texts = []
    for text in texts:
        try:
            payloads.append(json.loads(text))
        except (TypeError, json.JSONDecodeError):
            continue
    details = message.get("details")
    if isinstance(details, Mapping):
        payloads.append(details)
    return payloads


def _message_records(message: Mapping[str, Any]) -> list[tuple[str, str]]:
    records: list[tuple[str, str]] = []
    seen: set[tuple[str, str]] = set()
    for payload in _history_payloads_of(message):
        for record in _records_inside(payload):
            if record not in seen:
                seen.add(record)
                records.append(record)
    return records


def scope_history_for_turn(
    store: StoryStateStore,
    history: list[dict[str, Any]],
    *,
    purpose_applied: str,
    viewer_entity_id: str | None,
    story_position_id: str | None,
    reader_position_id: str | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """把上一回合读进来的资料按**本回合**的视角重判一遍（§6 K06：旧历史不许把秘密带回本轮）。

    只动 `toolResult` 那一格，且只动内容：角色序列与 `tool_call_id` 配对原样保留 ——
    provider 把"有结果没调用"或反过来的历史当坏请求拒收，一次净化不该把整回合变成发不出去。

    模型自己复述过的那段话（assistant/user 文本）**不擦**：按关键词改写会造出
    "历史已净化"的假保证，而这一层恰恰给不出那个保证。那一格只报 `history_prose_unbounded`。
    """

    if purpose_applied == "pov_missing":
        return [], [{"kind": "history_withheld", "note": "POV 未设置，本轮不复用历史工具材料"}]
    if purpose_applied != "pov_generation" or not viewer_entity_id:
        return [dict(item) for item in history], []
    kept: list[dict[str, Any]] = []
    actions: list[dict[str, Any]] = []
    position = story_position_id or None
    reader_position = reader_position_id or position
    for index, item in enumerate(history):
        message = dict(item)
        role = str(message.get("role") or "")
        if role == "assistant" and str(_history_text_of(message) or "").strip():
            actions.append(
                {
                    "kind": "history_prose_unbounded",
                    "index": index,
                    "note": "上一回合的模型自述里可能带着本回合视角不该看的内容：这一层不擦，只报",
                }
            )
            kept.append(message)
            continue
        if role not in {"toolResult", "tool"}:
            kept.append(message)
            continue
        records = _message_records(message)
        if not records:
            kept.append(message)
            continue
        try:
            verdicts = store.filter_records_for_scope(
                _judgeable(store, records),
                viewer_entity_id=viewer_entity_id,
                at_position_id=position,
                reader_position_id=reader_position,
            )
        except StoryStateError:
            # 判不动就当没这格？不行：那一格要留下"本轮没能重判历史"这句话
            actions.append({"kind": "history_scope_unverifiable", "index": index})
            kept.append(message)
            continue
        blocked = verdicts["excluded"]
        if not blocked:
            if purpose_applied == "pov_generation":
                allowed = {
                    (str(row.get("record_type") or ""), str(row.get("record_id") or "")): row
                    for row in verdicts["allowed"]
                }
                projected, changed = _project_history_message(store, message, allowed)
                kept.append(projected)
                if changed:
                    actions.append(
                        {
                            "kind": "history_projected",
                            "index": index,
                            "note": "历史中的正典记录已替换为本回合视角的人物认知投影",
                        }
                    )
            else:
                kept.append(message)
            continue
        placeholder = {
            "withheld_by_history_scope": {
                "reason": "；".join(
                    dict.fromkeys(str(row.get("reason") or "") for row in blocked if row.get("reason"))
                )
                or "本回合的视角无权再看这一格",
                "count": len(blocked),
            },
            "tool_name": str(message.get("tool_name") or ""),
            "content": "",
        }
        # 占位里不留任何记录 id：那条 id 本身就是"存在这么一条"的线索
        serialized = json.dumps(placeholder, ensure_ascii=False)
        # provider 对 `role:"tool"` 期望的是**字符串**，对中立 `toolResult` 期望的是块列表：
        # 换内容不许顺手换坏形状（一次净化不该把整回合变成发不出去的坏请求）
        message["content"] = (
            serialized if isinstance(item.get("content"), str) else [{"type": "text", "text": serialized}]
        )
        message["details"] = placeholder
        kept.append(message)
        actions.append(
            {
                "kind": "history_withheld",
                "index": index,
                "tool_name": str(message.get("tool_name") or ""),
                "records": [f"{row['record_type']}:{row['record_id']}" for row in blocked],
                "reason": placeholder["withheld_by_history_scope"]["reason"],
            }
        )
    return kept, actions


def _project_history_tree(
    store: StoryStateStore,
    node: Any,
    allowed: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[Any, bool]:
    """Replace allowed cognition-bearing rows in structured tool history with belief projections."""

    changed = False
    if isinstance(node, Mapping):
        row = dict(node)
        record_type = str(row.get("type") or row.get("record_type") or "").strip()
        record_id = str(row.get("id") or row.get("record_id") or "").strip()
        if not record_type and record_id:
            record_type = str(store.record_types_for_ids([record_id]).get(record_id) or "")
        key = (record_type, record_id)
        if record_type in COGNITION_BEARING_RECORD_TYPES and key in allowed:
            projected = project_cognitive_record(
                row,
                allowed[key],
                record_type=record_type,
                record_id=record_id,
                canonical_text=_canonical_record_text(record_type, row),
            )
            if projected is not None:
                return projected, projected != row
            return {
                "id": record_id,
                "record_type": record_type,
                "epistemic": str(allowed[key].get("epistemic") or "unknown"),
                "withheld_by_history_scope": "人物认知没有可发送的信念投影",
            }, True
        for child_key, value in list(row.items()):
            projected, child_changed = _project_history_tree(store, value, allowed)
            if child_changed:
                row[child_key] = projected
                changed = True
        return row, changed
    if isinstance(node, list):
        output: list[Any] = []
        for value in node:
            projected, child_changed = _project_history_tree(store, value, allowed)
            output.append(projected)
            changed = changed or child_changed
        return output, changed
    return node, False


def _project_history_message(
    store: StoryStateStore,
    message: Mapping[str, Any],
    allowed: Mapping[tuple[str, str], Mapping[str, Any]],
) -> tuple[dict[str, Any], bool]:
    """Project JSON tool payloads while preserving provider message/content shape."""

    output = dict(message)
    changed = False
    content = output.get("content")
    blocks = content if isinstance(content, list) else None
    if blocks is None and isinstance(content, str):
        try:
            payload = json.loads(content)
        except (TypeError, json.JSONDecodeError):
            payload = None
        if payload is not None:
            projected, item_changed = _project_history_tree(store, payload, allowed)
            if item_changed:
                output["content"] = json.dumps(projected, ensure_ascii=False)
                changed = True
    elif blocks is not None:
        projected_blocks: list[Any] = []
        for block in blocks:
            if not isinstance(block, Mapping) or not isinstance(block.get("text"), str):
                projected_blocks.append(block)
                continue
            try:
                payload = json.loads(block["text"])
            except (TypeError, json.JSONDecodeError):
                projected_blocks.append(block)
                continue
            projected, item_changed = _project_history_tree(store, payload, allowed)
            if item_changed:
                projected_blocks.append({**dict(block), "text": json.dumps(projected, ensure_ascii=False)})
                changed = True
            else:
                projected_blocks.append(block)
        if changed:
            output["content"] = projected_blocks
    details = output.get("details")
    if isinstance(details, Mapping):
        projected, item_changed = _project_history_tree(store, details, allowed)
        if item_changed:
            output["details"] = projected
            changed = True
    return output, changed


def _history_text_of(message: Mapping[str, Any]) -> str:
    content = message.get("content")
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            str(block.get("text") or "") for block in content if isinstance(block, Mapping)
        )
    return ""


def _note_chapter_index(store: StoryStateStore) -> dict[str, str]:
    """笔记路径 → 章节 id：规则在存储层那一处（`#StoryStateStore.chapter_id_by_note_path`）。"""

    return store.chapter_id_by_note_path()


def _chapter_for_note(ctx: AgentToolContext, path: Path) -> dict[str, Any] | None:
    """这次文件读读的是不是某一章的正文？是的话它得受和 `read_chapter` 同一道闸管。"""

    target = path.resolve()
    notes_root = Path(ctx.notes_root).expanduser().resolve()
    try:
        relative = target.relative_to(notes_root).as_posix()
    except ValueError:
        return None
    chapter_id = _note_chapter_index(ctx.store).get(relative)
    return ctx.store.get_chapter(chapter_id) if chapter_id else None


def _chapter_verdict(ctx: AgentToolContext, active: Mapping[str, Any], chapter_id: str) -> dict[str, Any] | None:
    """章这一格与其余读路径共用同一处判定（`#_record_verdict`），不再各写一份。"""

    return _record_verdict(ctx, active, "chapter", chapter_id)


def _skill_runtime(ctx: AgentToolContext) -> SkillRuntime:
    return SkillRuntime(
        _workspace_root(ctx),
        available_tools=ctx.available_tool_names,
    )


def _bounded_text(value: str, max_chars: int) -> tuple[str, bool]:
    text = str(value or "")
    if len(text) <= max_chars:
        return text, False
    return text[: max_chars - 1] + "…", True


def _sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _canonical_tool_args(value: Any) -> Any:
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except json.JSONDecodeError:
            return value
    if isinstance(value, Mapping):
        return {str(key): _canonical_tool_args(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_canonical_tool_args(item) for item in value]
    return value


def _tool_args_hash(value: Any) -> str:
    serialized = json.dumps(
        _canonical_tool_args(value),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()


def _operation_result(value: Any) -> Any:
    if not isinstance(value, Mapping):
        return value
    return bounded_value(dict(value), 12_000)


def operation_identity(
    *,
    session_id: str,
    turn_id: str,
    tool_call_id: str,
    args: Mapping[str, Any] | Any,
) -> str:
    """一具 operation 身份，两种授权模式共用（P08 第 1 片）。

    参数指纹必须在里面：`tool_call_id` 由 provider 决定，而同一个回合里出现两个
    复用同一 call id、内容不同的调用是合法形状 —— 少了这一维，第二笔会被幂等短路成
    第一笔的已存结果（既没执行、也没报错）。旧实现里审批模式不带指纹、auto/full 带，
    于是「同一笔写」在两种模式下不是同一个定义。
    """

    return f"{session_id}:{turn_id}:{tool_call_id}:{_tool_args_hash(args)[:16]}"


def _tool_failure_message(exc: Exception) -> str:
    """Expose a stable, non-secret error code to the model after tool failure."""

    message = str(exc).strip() or "工具执行失败"
    code = str(getattr(exc, "code", "") or "").strip()
    if code and code not in message:
        return f"{code}: {message}"
    return message


def _commit_approved_story_proposal(ctx: AgentToolContext, result: Any) -> Any:
    """Turn one author-approved typed proposal into a Story Commit."""
    if not isinstance(result, Mapping) or not result.get("proposal_id"):
        return result
    proposal_id = str(result["proposal_id"])
    proposal = ctx.store.get_proposal(proposal_id)
    if proposal is None:
        raise StoryStateError("approved story proposal not found")
    message = str(proposal.get("commit_message") or "Agent 已确认的故事变更").strip()
    committed = ReviewService(ctx.store, notes_root=ctx.notes_root).commit_agent_proposal(
        proposal_id=proposal_id,
        message=message,
    )
    affected = dict(result.get("affected") or {})
    applied = committed.get("applied") if isinstance(committed, Mapping) else None
    if isinstance(applied, Mapping):
        for resource_key, id_key in (
            ("entity", "entity_id"),
            ("relationship", "relationship_id"),
            ("fact", "fact_id"),
            ("thread", "thread_id"),
            ("chapter", "chapter_id"),
        ):
            resource = applied.get(resource_key)
            if isinstance(resource, Mapping) and resource.get("id"):
                affected[id_key] = resource["id"]
    before_hash = _tool_args_hash(proposal.get("before") or {})
    after_hash = _tool_args_hash(proposal.get("after") or {})
    return {
        **dict(result),
        "affected": affected,
        "status": "committed",
        "commit_id": committed["commit"]["id"],
        "applied": _bounded(committed.get("applied") or {}, 24_000),
        "before_hash": before_hash,
        "after_hash": after_hash,
        "message": "作者已确认，故事正典已更新并记录为 Story Commit。",
    }


def _diff_preview(before: str, after: str, path: str) -> str:
    diff = "".join(
        difflib.unified_diff(
            before.splitlines(keepends=True),
            after.splitlines(keepends=True),
            fromfile=f"{path} (before)",
            tofile=f"{path} (after)",
            n=3,
        )
    )
    return diff[:12_000] + ("\n…" if len(diff) > 12_000 else "")


def _write_text_atomically(path: Path, content: str) -> None:
    """Write beside the destination and replace it in one filesystem operation."""

    parent = path.parent
    parent.mkdir(parents=True, exist_ok=True)
    mode = 0o644
    try:
        mode = path.stat().st_mode & 0o777
    except FileNotFoundError:
        pass
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=parent,
            prefix=f".{path.name}.",
            suffix=".agent-tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except OSError as exc:
        raise StoryStateError("file could not be written atomically") from exc
    finally:
        if temporary is not None and temporary.exists():
            try:
                temporary.unlink()
            except OSError:
                pass


def _read_utf8_file(path: Path) -> str:
    try:
        size = path.stat().st_size
    except OSError as exc:
        raise StoryStateError(f"cannot inspect file: {path.name}") from exc
    if size > 4_000_000:
        raise StoryStateError("file is too large for the Agent file tool")
    try:
        data = path.read_bytes()
        if b"\x00" in data[:4096]:
            raise StoryStateError("binary files are not supported by the Agent file tool")
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise StoryStateError("file is not valid UTF-8 text") from exc
    except OSError as exc:
        raise StoryStateError("file could not be read") from exc


def _decode_process_output(value: bytes, max_chars: int) -> tuple[str, bool]:
    return _bounded_text(value.decode("utf-8", errors="replace"), max_chars)


def _safe_process_environment(root: Path) -> dict[str, str]:
    """Return a small, deterministic environment for an approved command.

    ``run_bash`` used to inherit ``PATH`` and ``VIRTUAL_ENV`` from the host.
    That made command resolution depend on untrusted process state and could
    select a shadow executable.  The command adapter now resolves only from
    these fixed application/system locations and never forwards provider or
    shell configuration from ``os.environ``.
    """

    search_dirs: list[Path] = []
    if sys.prefix != sys.base_prefix:
        virtual_bin = Path(sys.prefix) / ("Scripts" if os.name == "nt" else "bin")
        if virtual_bin.is_dir():
            search_dirs.append(virtual_bin)
    for raw_path in (
        "/usr/local/bin",
        "/opt/homebrew/bin",
        "/usr/bin",
        "/bin",
        "/usr/local/sbin",
        "/usr/sbin",
        "/sbin",
    ):
        path = Path(raw_path)
        if path.is_dir():
            search_dirs.append(path)
    if not search_dirs:
        search_dirs.extend(Path(path) for path in os.defpath.split(os.pathsep) if path)

    unique_paths: list[str] = []
    seen_paths: set[str] = set()
    for path in search_dirs:
        text = str(path)
        if text not in seen_paths:
            seen_paths.add(text)
            unique_paths.append(text)
    environment = {
        "PATH": os.pathsep.join(unique_paths),
        "HOME": str(root),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
        "PYTHONNOUSERSITE": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_EDITOR": "true",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",
        "PAGER": "cat",
    }
    if sys.prefix != sys.base_prefix:
        environment["VIRTUAL_ENV"] = sys.prefix
    return environment


_SAFE_COMMAND_OPTIONS: dict[str, frozenset[str]] = {
    "cat": frozenset({"-n", "-b", "-v", "-E", "-T"}),
    "cmp": frozenset({"-s", "-l"}),
    "diff": frozenset({"-u", "-q", "-r", "-w", "-B"}),
    "echo": frozenset({"-n", "-e", "-E"}),
    "false": frozenset(),
    "grep": frozenset({"-i", "-n", "-F", "-E", "-v", "-w", "-x"}),
    "head": frozenset(),
    "ls": frozenset({"-l", "-1", "-h", "-F", "-r", "-t"}),
    "printf": frozenset(),
    "pwd": frozenset({"-L", "-P"}),
    "rg": frozenset({"-i", "-n", "-F", "-l", "-w", "-v", "--no-heading"}),
    "sleep": frozenset(),
    "sort": frozenset({"-r", "-n", "-f", "-u"}),
    "tail": frozenset(),
    "tr": frozenset({"-d", "-s", "-c"}),
    "true": frozenset(),
    "uniq": frozenset({"-c", "-d", "-u"}),
    "wc": frozenset({"-c", "-l", "-m", "-w"}),
}
_SAFE_COMMANDS = frozenset(_SAFE_COMMAND_OPTIONS) | {"git", "false"}
_SAFE_GIT_SUBCOMMANDS = frozenset({"branch", "diff", "log", "ls-files", "rev-parse", "show", "status"})
_SAFE_GIT_GLOBAL_OPTIONS = frozenset({"--literal-pathspecs", "--no-pager", "--no-optional-locks"})
_SAFE_GIT_SUBCOMMAND_OPTIONS: dict[str, frozenset[str]] = {
    "branch": frozenset({"-a", "-r", "-v", "--all", "--list", "--remotes", "--verbose"}),
    "diff": frozenset({
        "--cached", "--check", "--name-only", "--name-status", "--no-color", "--quiet",
        "--shortstat", "--stat", "--staged",
    }),
    "log": frozenset({"--all", "--decorate", "--oneline", "--stat", "--no-color"}),
    "ls-files": frozenset({"-c", "-d", "-m", "-o", "-s", "--cached", "--deleted", "--modified", "--others", "--stage"}),
    "rev-parse": frozenset({"--abbrev-ref", "--is-inside-work-tree", "--show-toplevel", "--verify"}),
    "show": frozenset({"--no-color", "--stat", "--summary"}),
    "status": frozenset({"--branch", "--long", "--no-ahead-behind", "--no-renames", "--porcelain", "--short", "--untracked-files"}),
}


def _validate_workspace_argument(token: str, workspace: Path) -> None:
    """Prove one command argument cannot resolve outside the workspace."""

    if token == "-" or token.startswith("~") or "\x00" in token:
        raise StoryStateError("workspace path must stay inside the project workspace")
    normalized_token = token.replace("\\", "/")
    sensitive_names = {
        ".git",
        ".storyide",
        ".ssh",
        ".aws",
        ".azure",
        ".config",
        "credentials",
        "credentials.json",
        "id_rsa",
        "id_ed25519",
        "known_hosts",
    }
    for part in normalized_token.replace(":", "/").split("/"):
        part = part.strip()
        if not part or part == ".":
            continue
        lowered = part.casefold()
        if (
            lowered.startswith(".")
            or lowered in sensitive_names
            or lowered.startswith(".env")
            or lowered.endswith((".pem", ".key", ".p12", ".pfx", ".crt"))
        ):
            raise StoryStateError("hidden or sensitive workspace paths are not available to the Agent")
    candidate = Path(token)
    if ".." in candidate.parts:
        raise StoryStateError("workspace path must stay inside the project workspace")
    resolved = candidate.resolve(strict=False) if candidate.is_absolute() else (workspace / candidate).resolve(strict=False)
    if resolved != workspace and workspace not in resolved.parents:
        raise StoryStateError("workspace path must stay inside the project workspace")


def _validate_git_argv(tokens: list[str], workspace: Path) -> None:
    """Allow only read-only Git subcommands without path/config overrides."""

    if len(tokens) < 2:
        raise StoryStateError("git requires an allowlisted read-only subcommand")
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            raise StoryStateError("git pathspecs require an explicit read-only subcommand")
        if token in {"-C", "--exec-path", "--git-dir", "--work-tree", "--upload-pack", "--config-env"}:
            raise StoryStateError("git path and configuration overrides are blocked by the Agent policy")
        if token.startswith(("--config=", "--exec-path=", "--git-dir=", "--upload-pack=", "--work-tree=")):
            raise StoryStateError("git path and configuration overrides are blocked by the Agent policy")
        if token.startswith("-"):
            if token not in _SAFE_GIT_GLOBAL_OPTIONS:
                raise StoryStateError("git option is not in the Agent allowlist")
            index += 1
            continue
        subcommand = token.casefold()
        if subcommand not in _SAFE_GIT_SUBCOMMANDS:
            raise StoryStateError("git subcommand is not in the Agent read-only allowlist")
        index += 1
        break
    else:
        raise StoryStateError("git requires an allowlisted read-only subcommand")

    allowed_options = _SAFE_GIT_SUBCOMMAND_OPTIONS[subcommand]
    path_mode = False
    for token in tokens[index:]:
        if token == "--":
            path_mode = True
            continue
        if not path_mode and token.startswith("-"):
            if token not in allowed_options:
                raise StoryStateError("git option is not in the Agent allowlist")
            continue
        _validate_workspace_argument(token, workspace)


def _reject_high_risk_command(command: str, *, root: Path | None = None) -> list[str]:
    """Parse one approved command into safe argv; never hand a shell a string.

    The historical function name is retained for callers, but the contract is
    now an allowlist parser.  A command must have a bare executable name, a
    read-only/diagnostic command from ``_SAFE_COMMANDS``, and only workspace
    arguments.  Shell composition and interpreters are intentionally absent.
    """

    text = str(command or "").strip()
    if not text:
        raise StoryStateError("command is required")
    if len(text) > 4_000 or "\x00" in text:
        raise StoryStateError("command is too large or contains an invalid character")
    if any(marker in text for marker in (";", "|", "&", "\n", "\r", "$", "`", ">", "<", "(", ")")):
        raise StoryStateError("command blocked by the Agent shell policy")
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as exc:
        raise StoryStateError("command could not be parsed safely") from exc
    if not tokens:
        raise StoryStateError("command is required")
    if len(tokens) > 64 or any(len(token) > 1_000 for token in tokens):
        raise StoryStateError("command arguments exceed the Agent safety limits")

    executable_token = tokens[0]
    if executable_token != Path(executable_token).name or "/" in executable_token or "\\" in executable_token:
        raise StoryStateError("executable must be a bare name from the Agent allowlist")
    executable = executable_token.casefold()
    if executable not in _SAFE_COMMANDS:
        raise StoryStateError("executable is not in the Agent allowlist")
    workspace = Path(root).resolve() if root is not None else None

    if executable == "git":
        if workspace is None:
            raise StoryStateError("git commands require a project workspace")
        _validate_git_argv(tokens, workspace)
        return tokens

    allowed_options = _SAFE_COMMAND_OPTIONS[executable]
    path_mode = False
    for token in tokens[1:]:
        if token == "--":
            path_mode = True
            continue
        if not path_mode and token.startswith("-"):
            if token not in allowed_options:
                raise StoryStateError("command option is not in the Agent allowlist")
            continue
        if workspace is not None:
            _validate_workspace_argument(token, workspace)

    if executable == "sleep":
        if len(tokens) != 2:
            raise StoryStateError("sleep accepts exactly one bounded duration")
        try:
            seconds = float(tokens[1])
        except ValueError as exc:
            raise StoryStateError("sleep duration must be numeric") from exc
        if seconds < 0 or seconds > 30:
            raise StoryStateError("sleep duration exceeds the Agent safety limit")
    return tokens


def _resolve_safe_executable(executable: str, root: Path) -> str:
    """Resolve an allowlisted executable from the deterministic command PATH."""

    environment = _safe_process_environment(root)
    resolved = shutil.which(executable, path=environment["PATH"])
    if not resolved:
        raise StoryStateError(f"allowlisted executable is not available: {executable}")
    path = Path(resolved).resolve(strict=False)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise StoryStateError(f"allowlisted executable is not runnable: {executable}")
    return str(path)


async def _read_limited_output(stream: asyncio.StreamReader | None, max_bytes: int) -> tuple[bytes, bool]:
    """Drain one pipe without retaining more than the configured output cap."""

    if stream is None:
        return b"", False
    chunks: list[bytes] = []
    retained = 0
    total = 0
    while True:
        chunk = await stream.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if retained < max_bytes:
            piece = chunk[: max_bytes - retained]
            chunks.append(piece)
            retained += len(piece)
    return b"".join(chunks), total > max_bytes


async def _execute_process(
    argv: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    max_output_chars: int,
    env: Mapping[str, str],
    is_cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=dict(env),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=(os.name == "posix"),
        )
    except OSError as exc:
        raise StoryStateError(f"could not start command: {argv[0]}") from exc
    timed_out = False

    async def collect_output() -> tuple[bytes, bool, bytes, bool, int | None]:
        stdout_task = asyncio.create_task(_read_limited_output(process.stdout, max_output_chars))
        stderr_task = asyncio.create_task(_read_limited_output(process.stderr, max_output_chars))
        await process.wait()
        (stdout, stdout_truncated), (stderr, stderr_truncated) = await asyncio.gather(
            stdout_task,
            stderr_task,
        )
        return stdout, stdout_truncated, stderr, stderr_truncated, process.returncode

    communication = asyncio.create_task(collect_output())

    async def terminate_process() -> None:
        if process.returncode is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), timeout=1.0)
        except WAIT_TIMEOUT_ERRORS:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while not communication.done():
        if is_cancelled is not None and is_cancelled():
            await terminate_process()
            await communication
            raise ToolCancelled("The Agent command was cancelled.")
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            timed_out = True
            await terminate_process()
            break
        try:
            await asyncio.wait_for(asyncio.shield(communication), min(0.1, remaining))
        except WAIT_TIMEOUT_ERRORS:
            continue
    stdout, stdout_stream_truncated, stderr, stderr_stream_truncated, returncode = await communication
    decoded_stdout, stdout_decode_truncated = _decode_process_output(stdout, max_output_chars)
    decoded_stderr, stderr_decode_truncated = _decode_process_output(stderr, max_output_chars)
    return {
        "exit_code": None if timed_out else returncode,
        "stdout": decoded_stdout,
        "stderr": decoded_stderr,
        "timed_out": timed_out,
        "stdout_truncated": stdout_stream_truncated or stdout_decode_truncated,
        "stderr_truncated": stderr_stream_truncated or stderr_decode_truncated,
    }


def _git_unavailable(
    ctx: AgentToolContext,
    *,
    display_path: str,
    stderr: str,
    stdout: str = "",
) -> dict[str, Any]:
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display_path,
        "available": False,
        "message": (stderr or stdout or "workspace is not a Git repository").strip(),
    }


class AgentToolRegistry:
    """Single source of truth for tools exposed to PydanticAI."""

    def __init__(self, definitions: list[ToolDefinition] | None = None) -> None:
        self._definitions: dict[str, ToolDefinition] = {}
        for definition in definitions or []:
            self.register(definition)

    def register(self, definition: ToolDefinition) -> None:
        name = str(definition.name).strip()
        if not name:
            raise ValueError("tool name is required")
        if name in self._definitions:
            raise ValueError(f"duplicate StoryIDE agent tool: {name}")
        self._definitions[name] = definition

    def get(self, name: str) -> ToolDefinition:
        try:
            return self._definitions[name]
        except KeyError as exc:
            raise KeyError(f"unknown StoryIDE agent tool: {name}") from exc

    def definitions(self) -> tuple[ToolDefinition, ...]:
        return tuple(self._definitions.values())

    def legacy_definitions(self) -> tuple[ToolDefinition, ...]:
        """Return registered compatibility adapters excluded from Agent UI."""

        return tuple(definition for definition in self._definitions.values() if definition.legacy)

    def preview_call(
        self,
        name: str,
        context: AgentToolContext,
        raw_args: Mapping[str, Any] | str | None,
        *,
        operation_id: str,
    ) -> dict[str, Any]:
        """Build a server-owned approval preview without executing a tool."""

        definition = self.get(name)
        if isinstance(raw_args, str):
            try:
                parsed_args = json.loads(raw_args)
            except json.JSONDecodeError as exc:
                raise ValueError("tool arguments are not valid JSON") from exc
        else:
            parsed_args = dict(raw_args or {})
        args = definition.args_model.model_validate(parsed_args)
        preview: Mapping[str, Any]
        if definition.preview is None:
            preview = {
                "operation": definition.name,
                "summary": definition.description,
                "target": definition.name,
                "risk": definition.risk_level,
                "reversible": definition.access == "propose",
            }
        else:
            preview = definition.preview(context, args)
        return {
            "operation_id": operation_id,
            "tool_name": definition.name,
            "category": definition.category,
            "access": definition.access,
            **dict(preview),
        }

    async def invoke_tool_neutral(
        self,
        name: str,
        tool_context: AgentToolContext,
        tool_call_id: str,
        raw_args: Mapping[str, Any],
    ) -> Any:
        """网关的唯一入口：往外只抛 `agent_tool_outcomes` 里的中立结果。

        P07 时这一层还做一次「框架异常 → 中立类型」的翻译；P10 移除旧模型循环之后，
        `_invoke_definition` 自己就只抛中立类型，这里剩下的是**入口职责**：把
        `tool_call_id` 落进处理器看到的 context。处理器看到的 `tool_call_id` 必须由这里带上：
        旧引擎那条路是 `replace(ctx.deps, tool_call_id=ctx.tool_call_id)`，core 那条路以前只把
        id 传给记账、ctx 里留的是 None —— 读 `ctx.tool_call_id` 的处理器会静默拿到空值。
        """

        definition = self.get(name)
        return await self._invoke_definition(
            definition,
            replace(tool_context, tool_call_id=tool_call_id),
            tool_call_id,
            dict(raw_args),
        )

    async def _invoke_definition(
        self,
        _definition: ToolDefinition,
        tool_context: AgentToolContext,
        tool_call_id: str,
        raw_args: Mapping[str, Any],
    ) -> Any:
        """本构建唯一的一段工具网关。

        授权判定、args 指纹与 preview 冻结、operation 幂等、lease/unknown 结算、
        结果大小限制只有一份实现；两遍网关是 0.4.0 之后最先腐坏的形状。
        """
        if serialized_size(raw_args) > MAX_TOOL_ARGS_CHARS:
            raise ToolRejected(f"payload_too_large: tool arguments exceed {MAX_TOOL_ARGS_CHARS} characters")
        try:
            args = _definition.args_model.model_validate(raw_args)
        except ValidationError as exc:
            raise ToolArgsInvalid(f"Invalid arguments for {_definition.name}: {exc}") from exc
        if tool_context.loop_guard is not None:
            # A model can have the current target in a previous turn's
            # history and still skip the fresh read required by the
            # current write plan. Every mutating tool with a bounded
            # preview can perform that inspection server-side. This is
            # a consistency check, not a permission bypass.
            if (
                _definition.access != "read"
                and _definition.preview is not None
                and tool_context.loop_guard.require_inspection
                and not tool_context.loop_guard.inspection_complete
            ):
                try:
                    _definition.preview(tool_context, args)
                except Exception as exc:
                    raise ToolRejected(_tool_failure_message(exc)) from exc
                tool_context.loop_guard.mark_server_inspection()
            if (
                _definition.name in {"ask_story_direction", "draw_cards"}
                and tool_context.loop_guard.require_inspection
                and not tool_context.loop_guard.inspection_complete
            ):
                raise AgentPlanPhaseViolation(
                    "Agent 在读取本章上下文前尝试生成故事走向问题，已阻止本次提问。"
                )
        authorization = decide_tool_authorization(
            _definition,
            normalize_authorization_mode(tool_context.authorization_mode),
        )
        if _definition.access != "read" and tool_context.is_cancelled is not None and tool_context.is_cancelled():
            # 作者按了停止之后，**还没开始**的写不许开始。放在授权判定之后、`create_operation`
            # 之前，而且在 journal 分支之外：这条规则不该只在「要审批」的工具上成立，
            # 也不该由 handler 自觉 —— 今天全仓只有 `run_bash` 自己看了这个标志。
            # 一笔没开始的写不留待对账的 operation 行（那会被恢复报成 unknown）。
            raise ToolCancelled("The Agent run was cancelled before this write started.")
        binding = tool_context.approved_interactions.get(tool_call_id)
        operation_id = ""
        approval_preview: Mapping[str, Any] = {}
        journal = tool_context.operation_journal

        def lease_kwargs() -> dict[str, Any]:
            if tool_context.worker_id and tool_context.lease_token:
                return {
                    "attempt_id": tool_context.attempt_id,
                    "worker_id": tool_context.worker_id,
                    "lease_token": tool_context.lease_token,
                }
            return {}

        def lease_is_valid() -> bool:
            return tool_context.lease_is_valid is None or bool(tool_context.lease_is_valid())

        if journal is not None and _definition.requires_approval:
            expected_args_hash = _tool_args_hash(raw_args)
            if authorization.requires_user_approval:
                if not binding or binding.get("status") != "resolved":
                    if tool_context.defer_unapproved:
                        # Python core 没有框架的 deferred-tool 机制：「等作者」必须由这座网关
                        # 说出口，而不是抛一个让模型自己重试的失败。作者已经拒绝过的那一笔
                        # 绝不再问一次 —— 重新提问等于把作者的拒绝吞掉。
                        declined = tool_context.declined_interactions.get(tool_call_id)
                        if declined is not None:
                            raise ToolRejected(
                                str(declined.get("reason") or "作者拒绝了这个操作。")
                            )
                        raise ToolDeferred(
                            "approved interaction is missing or stale",
                            metadata={"kind": "approval"},
                        )
                    raise ToolRejected("approved interaction is missing or stale")
                approved_args_hash = str(binding.get("args_hash") or "")
                if approved_args_hash != expected_args_hash:
                    raise ToolRejected("approved tool arguments no longer match the preview")
                approval_preview = binding.get("preview") if isinstance(binding.get("preview"), Mapping) else {}
                operation_id = str(approval_preview.get("operation_id") or "")
            else:
                # Auto/full modes retain the same durable operation
                # journal, but the session grant is the authorization
                # boundary and no second review interaction is created.
                operation_id = operation_identity(
                    session_id=tool_context.session_id,
                    turn_id=tool_context.turn_id,
                    tool_call_id=tool_call_id or _definition.name,
                    args=raw_args,
                )
                approval_preview = self.preview_call(
                    _definition.name,
                    tool_context,
                    raw_args,
                    operation_id=operation_id,
                )
                approval_preview = {
                    **dict(approval_preview),
                    "authorization_mode": authorization.mode,
                    "authorization_reason": authorization.reason,
                    "authorization_grant": "session",
                }
            if not operation_id:
                operation_id = operation_identity(
                    session_id=tool_context.session_id,
                    turn_id=tool_context.turn_id,
                    tool_call_id=tool_call_id or _definition.name,
                    args=raw_args,
                )
            if _definition.name in {"write_file", "apply_patch", "manage_skill"}:
                before_hash = approval_preview.get("before_hash")
                supplied_hash = getattr(args, "expected_hash", None)
                if before_hash is not None and supplied_hash is not None and supplied_hash != before_hash:
                    raise ToolRejected("approved file or Skill arguments no longer match the preview")
                if before_hash is not None:
                    args = args.model_copy(update={"expected_hash": before_hash})
            operation = journal.create_operation(
                operation_id=operation_id,
                turn_id=tool_context.turn_id,
                attempt_id=tool_context.attempt_id,
                tool_call_id=tool_call_id,
                tool_name=_definition.name,
                args_hash=expected_args_hash,
                status="planned",
                preview=approval_preview,
            )
            if operation.get("status") == "outcome_unknown":
                raise ToolRejected("previous mutating operation has unknown outcome")
            if operation.get("status") == "stale":
                raise ToolRejected("approval_stale: approved preview is stale; reapproval required")
            if operation.get("status") == "applied":
                if tool_context.loop_guard is not None:
                    tool_context.loop_guard.mark_server_verification()
                return operation.get("result")
            journal.update_operation(
                operation_id,
                status="running",
                expected_statuses=("planned",),
                **lease_kwargs(),
            )
            tool_context = replace(tool_context, operation_id=operation_id)
        if tool_context.loop_guard is not None:
            # 计数放在授权之后：被挂起、被拒、参数不对的那一笔**没有写**。
            # 把它算成一次写，会让「写完必须核对」那道门在一笔根本没发生的写之后拦住收尾。
            tool_context.loop_guard.before_call(
                _definition.name,
                raw_args,
                mutating=_definition.access != "read",
            )
        try:
            if journal is not None and operation_id and not lease_is_valid():
                raise ToolRejected("approved operation lease is no longer active")
            operation_status: str | None = None
            result = _definition.handler(tool_context, args)
            if inspect.isawaitable(result):
                result = await result
            if _definition.auto_commit_on_approval and operation_id:
                result = _commit_approved_story_proposal(tool_context, result)
            if journal is not None and operation_id:
                if not lease_is_valid():
                    raise ToolRejected("approved operation lease is no longer active")
                preview = approval_preview
                expected_after_hash = preview.get("after_hash")
                actual_after_hash = result.get("after_hash") if isinstance(result, Mapping) else None
                if expected_after_hash is not None and actual_after_hash != expected_after_hash:
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown",
                        result=_operation_result(result),
                        error={"code": "after_hash_mismatch"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "outcome_unknown"
                    raise ToolRejected("approved operation result does not match the preview")
                if isinstance(result, Mapping) and result.get("timed_out"):
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown",
                        result=_operation_result(result),
                        error={"code": "command_timeout"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "outcome_unknown"
                else:
                    journal.update_operation(
                        operation_id,
                        status="applied",
                        result=_operation_result(result),
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    operation_status = "applied"
                    if tool_context.loop_guard is not None:
                        tool_context.loop_guard.mark_server_verification()
            if tool_context.loop_guard is not None:
                tool_context.loop_guard.observe_result(
                    result,
                    tool_name=_definition.name,
                    read_only=_definition.access == "read",
                )
            if serialized_size(result) > _definition.max_result_chars:
                return payload_too_large(_definition.max_result_chars)
            return _bounded(result, _definition.max_result_chars)
        except AgentLoopCircuitOpen:
            # This is a harness-level stop signal, not a recoverable
            # tool failure.  Let the service finalize the run with a
            # dedicated code instead of giving the model another retry.
            raise
        except ToolOutcome as exc:
            if journal is not None and operation_id and operation_status is None and lease_is_valid():
                stale = _definition.name in {"write_file", "apply_patch", "manage_skill", "write_chapter"} and any(
                    marker in str(exc).lower()
                    for marker in ("hash", "changed", "preview", "target was not found", "revision")
                )
                if stale:
                    journal.update_operation(
                        operation_id,
                        status="stale",
                        error={"code": "approval_stale", "message": "approved preview is stale"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    if hasattr(journal, "mark_interaction_stale"):
                        try:
                            journal.mark_interaction_stale(
                                turn_id=tool_context.turn_id,
                                tool_call_id=tool_call_id,
                                reason="approved preview is stale; file hash changed; reapproval required",
                            )
                        except (KeyError, AgentConflict):
                            # Direct registry unit tests may not have an
                            # interaction row; the operation journal is
                            # still the authoritative stale fact.
                            pass
                    raise ToolRejected(
                        "approval_stale: approved preview is stale; file hash changed; reapproval required"
                    ) from exc
                else:
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown" if _definition.name == "run_bash" else "failed",
                        error={"code": "tool_execution_failed"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
            raise
        except Exception as exc:
            if journal is not None and operation_id and operation_status is None and lease_is_valid():
                stale = _definition.name in {"write_file", "apply_patch", "manage_skill", "write_chapter"} and any(
                    marker in str(exc).lower()
                    for marker in ("hash", "changed", "preview", "target was not found", "revision")
                )
                if stale:
                    journal.update_operation(
                        operation_id,
                        status="stale",
                        error={"code": "approval_stale", "message": "approved preview is stale"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
                    if hasattr(journal, "mark_interaction_stale"):
                        try:
                            journal.mark_interaction_stale(
                                turn_id=tool_context.turn_id,
                                tool_call_id=tool_call_id,
                                reason="approved preview is stale; file hash changed; reapproval required",
                            )
                        except (KeyError, AgentConflict):
                            pass
                    raise ToolRejected(
                        "approval_stale: approved preview is stale; file hash changed; reapproval required"
                    ) from exc
                else:
                    journal.update_operation(
                        operation_id,
                        status="outcome_unknown" if _definition.name == "run_bash" else "failed",
                        error={"code": "tool_execution_failed"},
                        expected_statuses=("running",),
                        **lease_kwargs(),
                    )
            # Convert adapter failures into a structured terminal tool
            # result so the model can recover and the public stream can
            # truthfully show a failed tool call.  Preserve only the
            # stable domain code and message; never include secrets or
            # raw provider payloads in the tool result.
            raise ToolRejected(_tool_failure_message(exc)) from exc

    def visible_definitions(self, context: AgentToolContext | None = None) -> list[ToolDefinition]:
        """这个会话此刻能给模型用的工具声明，形状与任何引擎无关。

        「模型能看见哪些工具」只有这一处判定：`model_visible` 决定默认露面，`run_bash` 在
        full 模式下由授权结果临时解禁。`agent_runtime.tools.core_tools`、checkpoint 与
        扩展面读的都是这一格 —— 判定一旦有两份，「工具在时间线上出现过却没被授权」这类
        两边各自成立、合起来漏权的形状就没有人负责了。
        """

        visible: list[ToolDefinition] = []
        for definition in self._definitions.values():
            authorization = decide_tool_authorization(
                definition,
                normalize_authorization_mode(getattr(context, "authorization_mode", "ask")),
            ) if context is not None else None
            command_enabled_by_full_access = (
                definition.name == "run_bash"
                and context is not None
                and authorization is not None
                and authorization.mode == "full"
                and authorization.allowed
            )
            if not definition.model_visible and not command_enabled_by_full_access:
                continue
            visible.append(definition)
        return visible


class StrictToolArgs(BaseModel):
    """All model-visible tool arguments reject authority/typo fields."""

    model_config = ConfigDict(extra="forbid")


def _validate_nested_payload(value: Any, *, depth: int = 0) -> None:
    if depth > 8:
        raise ValueError("payload depth exceeds the tool argument limit")
    if isinstance(value, Mapping):
        if len(value) > 256:
            raise ValueError("payload item count exceeds the tool argument limit")
        for key, item in value.items():
            if len(str(key)) > 200:
                raise ValueError("payload key length exceeds the tool argument limit")
            _validate_nested_payload(item, depth=depth + 1)
    elif isinstance(value, (list, tuple)):
        if len(value) > 256:
            raise ValueError("payload item count exceeds the tool argument limit")
        for item in value:
            _validate_nested_payload(item, depth=depth + 1)


class _NoArgs(StrictToolArgs):
    """Schema for tools that need no arguments."""


class ListDirectoryArgs(StrictToolArgs):
    path: str = Field(default=".", max_length=400, description="Directory inside the project workspace")
    recursive: bool = Field(default=False, description="Whether to include nested entries")
    max_entries: int = Field(default=100, ge=1, le=500, description="Maximum entries to return")


class ReadFileArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="File path inside the project workspace")
    max_chars: int = Field(default=40_000, ge=100, le=100_000, description="Maximum characters to return")
    start_line: int | None = Field(default=None, ge=1, description="Optional one-based first line")
    end_line: int | None = Field(default=None, ge=1, description="Optional one-based last line")


class SearchFilesArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Text to find in workspace files")
    path: str = Field(default=".", max_length=400, description="Directory or file subtree to search")
    pattern: str = Field(default="*.md", max_length=120, description="Filename glob, for example *.md")
    max_results: int = Field(default=50, ge=1, le=200, description="Maximum matching lines")
    case_sensitive: bool = Field(default=False, description="Whether matching is case-sensitive")


class WriteFileArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="File path inside the project workspace")
    content: str = Field(max_length=200_000, description="UTF-8 text to write")
    mode: Literal["replace", "append"] = Field(default="replace", description="Write mode")
    expected_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional SHA-256 of the file content previously read by the Agent",
    )


class ApplyPatchArgs(StrictToolArgs):
    path: str = Field(min_length=1, max_length=400, description="File path inside the project workspace")
    find: str = Field(min_length=1, max_length=100_000, description="Exact text to replace")
    replace: str = Field(max_length=100_000, description="Replacement text")
    expected_hash: str | None = Field(
        default=None,
        min_length=64,
        max_length=64,
        description="Optional SHA-256 of the file content previously read by the Agent",
    )
    replace_all: bool = Field(default=False, description="Replace every exact occurrence instead of one occurrence")


class RunBashArgs(StrictToolArgs):
    command: str = Field(min_length=1, max_length=4_000, description="Bash command to run")
    cwd: str = Field(default=".", max_length=400, description="Working directory inside the project workspace")
    timeout_seconds: int = Field(default=15, ge=1, le=30, description="Execution timeout")
    max_output_chars: int = Field(default=20_000, ge=100, le=50_000, description="Output limit")


class ListSkillsArgs(StrictToolArgs):
    query: str = Field(default="", max_length=200, description="Optional name or description filter")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum skills to return")


class ViewSkillArgs(StrictToolArgs):
    name: str = Field(min_length=1, max_length=64, description="Agent Skill name")
    path: str = Field(default="SKILL.md", max_length=400, description="Optional relative file inside the Skill")
    max_chars: int = Field(default=40_000, ge=100, le=100_000, description="Maximum content characters")


class ManageSkillArgs(StrictToolArgs):
    action: Literal["create", "update", "edit", "delete", "write_file", "remove_file"]
    name: str = Field(min_length=1, max_length=64, description="Lowercase kebab-case Agent Skill name")
    content: str = Field(default="", max_length=200_000, description="Complete SKILL.md for create/update/edit")
    path: str = Field(default="", max_length=400, description="Relative supporting file path")
    file_content: str = Field(default="", max_length=100_000, description="Supporting text file content")
    expected_hash: str | None = Field(default=None, min_length=64, max_length=64, description="Expected hash from the approval preview")


class GitStatusArgs(StrictToolArgs):
    path: str = Field(default=".", max_length=400, description="Workspace path to inspect")
    max_output_chars: int = Field(default=20_000, ge=100, le=50_000, description="Output limit")


class GitDiffArgs(StrictToolArgs):
    path: str = Field(default=".", max_length=400, description="Workspace path to diff")
    cached: bool = Field(default=False, description="Read the staged diff instead of the working diff")
    max_output_chars: int = Field(default=30_000, ge=100, le=50_000, description="Output limit")


class SearchStoryArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Text to find in the current story project")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of matches")


class ListChaptersArgs(StrictToolArgs):
    status: str | None = Field(default=None, max_length=80, description="Optional chapter status filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of chapters")


class ListEntitiesArgs(StrictToolArgs):
    kind: str | None = Field(default=None, max_length=80, description="Optional entity kind filter")
    query: str = Field(default="", max_length=500, description="Optional name, alias, or summary search")
    status: str | None = Field(default=None, max_length=80, description="Optional entity status filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of entities")


class ListRelationshipsArgs(StrictToolArgs):
    entity_id: str | None = Field(default=None, max_length=200, description="Match either endpoint entity")
    source_entity_id: str | None = Field(default=None, max_length=200, description="Optional source entity")
    target_entity_id: str | None = Field(default=None, max_length=200, description="Optional target entity")
    relation_type: str | None = Field(default=None, max_length=120, description="Optional relation type")
    status: str | None = Field(default=None, max_length=80, description="Optional relationship status")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum number of relationships")


class ListFactsArgs(StrictToolArgs):
    entity_id: str | None = Field(default=None, max_length=200, description="Match either fact endpoint entity")
    predicate: str | None = Field(default=None, max_length=200, description="Optional fact predicate")
    status: str | None = Field(default=None, max_length=80, description="Optional fact status")
    limit: int = Field(default=50, ge=1, le=200, description="Maximum number of facts")


class ListThreadsArgs(StrictToolArgs):
    status: str | None = Field(default=None, max_length=80, description="Optional story-line status")
    query: str = Field(default="", max_length=500, description="Optional title or summary search")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of story lines")


class ListProposalsArgs(StrictToolArgs):
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of proposals")


class ListCardSetsArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Optional chapter filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of card sets")


class ListNarrativeRunsArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Optional chapter filter")
    kind: str | None = Field(default=None, max_length=120, description="Optional run kind filter")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of narrative runs")


class ListDraftCandidatesArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Optional chapter filter")
    status: str | None = Field(default=None, max_length=80, description="Optional candidate status")
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of candidates")


class ListDeliveriesArgs(StrictToolArgs):
    limit: int = Field(default=20, ge=1, le=100, description="Maximum number of delivery artifacts")


class ReadChapterArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200, description="Chapter id; defaults to the current chapter")


class WriteChapterArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200, description="Chapter id to update")
    content: str = Field(min_length=1, max_length=200_000, description="Complete Markdown content for the chapter")
    expected_revision_id: str = Field(min_length=1, max_length=200, description="Current chapter revision read by the Agent")
    author_message: str = Field(default="", max_length=240, description="Optional Story Commit message")


class StageStoryChangeArgs(StrictToolArgs):
    kind: str = Field(min_length=1, max_length=80, description="Proposal kind")
    payload: dict[str, Any] = Field(description="Reviewable change payload")
    commit_message: str = Field(default="", max_length=240, description="Optional author-facing summary")

    @field_validator("payload")
    @classmethod
    def validate_payload_budget(cls, value: dict[str, Any]) -> dict[str, Any]:
        _validate_nested_payload(value)
        if serialized_size(value) > 40_000:
            raise ValueError("payload exceeds the aggregate tool argument limit")
        return value


class AskUserQuestionArgs(StrictToolArgs):
    question: str = Field(min_length=1, max_length=500, description="The question to show the author")
    options: list[str] = Field(default_factory=list, max_length=8, description="Optional answer options")

    @field_validator("options")
    @classmethod
    def validate_options(cls, value: list[str]) -> list[str]:
        if any(len(item) > 500 for item in value):
            raise ValueError("question option exceeds the tool argument limit")
        return value


class AskStoryDirectionArgs(StrictToolArgs):
    """An Agent-generated story-direction question shown as a card-like pause."""

    chapter_id: str | None = Field(default=None, max_length=200)
    question: str = Field(min_length=8, max_length=500, description="The chapter-specific direction question to show the author")
    options: list[str] = Field(min_length=2, max_length=4, description="Two to four concrete story directions")

    @field_validator("options")
    @classmethod
    def validate_direction_options(cls, value: list[str]) -> list[str]:
        normalized: list[str] = []
        seen: set[str] = set()
        for item in value:
            option = str(item or "").strip()
            if not option:
                raise ValueError("story direction option cannot be empty")
            if len(option) > 500:
                raise ValueError("story direction option exceeds the tool argument limit")
            folded = option.casefold()
            if folded in seen:
                raise ValueError("story direction options must be distinct")
            seen.add(folded)
            normalized.append(option)
        return normalized


# Compatibility name for callers that still construct the pre-Agent-first
# schema directly. The model-visible tool is intentionally named
# ``ask_story_direction`` below; ``draw_cards`` is a hidden legacy alias.
DrawCardsArgs = AskStoryDirectionArgs


class SearchStoryContextArgs(StrictToolArgs):
    query: str = Field(min_length=1, max_length=500, description="Project text or concept to retrieve")
    limit: int = Field(default=20, ge=1, le=50, description="Maximum retrieval results")
    include_story_data: bool = Field(default=True, description="Include structured story-state matches")


class SearchAgentMemoryArgs(StrictToolArgs):
    query: str = Field(default="", max_length=500, description="Agent memory concept to retrieve")
    limit: int = Field(default=8, ge=1, le=20, description="Maximum active memories to return")


class GetAgentMemoryArgs(StrictToolArgs):
    memory_id: str = Field(min_length=1, max_length=200, description="Agent memory identifier")


class ProposeAgentMemoryArgs(StrictToolArgs):
    kind: Literal["preference", "workflow", "lesson", "episode", "constraint", "summary"]
    content: str = Field(min_length=1, max_length=20_000, description="Memory content without secrets or hidden reasoning")
    title: str = Field(default="", max_length=240, description="Short memory title")
    summary: str = Field(default="", max_length=2_000, description="Optional bounded memory summary")
    confidence: float = Field(default=0.5, ge=0, le=1, description="Confidence in the proposed memory")


class ForgetAgentMemoryArgs(StrictToolArgs):
    memory_id: str = Field(min_length=1, max_length=200, description="Agent memory identifier")
    expected_revision: int = Field(ge=1, le=1_000_000, description="Memory revision previously read by the Agent")


class PreviewStoryContextArgs(StrictToolArgs):
    scene: str = Field(default="chapter_generation", max_length=80)
    chapter_id: str | None = Field(default=None, max_length=200)
    query: str = Field(default="", max_length=500)
    scope: Literal["pov", "author", "project"] = "pov"
    max_chars: int = Field(default=12_000, ge=128, le=32_000)
    tag_filters: list[str] = Field(default_factory=list, max_length=20)
    source_ids: list[str] = Field(default_factory=list, max_length=100)
    excluded_source_ids: list[str] = Field(default_factory=list, max_length=100)
    # 没绑本章的 preview 也要能按某个视角读：这时候视角人物只能由调用方给。
    # 故事时点同理 —— 历史阶段过滤（K04 那条轴）没有它就只能报"无从判"。
    viewer_entity_id: str | None = Field(default=None, max_length=200)
    story_position_id: str | None = Field(default=None, max_length=200)
    reader_position_id: str | None = Field(default=None, max_length=200)

    @field_validator("tag_filters", "source_ids", "excluded_source_ids")
    @classmethod
    def validate_context_ids(cls, value: list[str]) -> list[str]:
        if any(len(item) > 200 for item in value):
            raise ValueError("context source identifier exceeds the tool argument limit")
        return value


class StoryIdArgs(StrictToolArgs):
    id: str = Field(min_length=1, max_length=200)


class ChapterSemanticArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200)


class StoryReferenceArgs(StrictToolArgs):
    entity_id: str = Field(min_length=1, max_length=200)
    limit: int = Field(default=100, ge=1, le=300)


class ListAuditsArgs(StrictToolArgs):
    chapter_id: str | None = Field(default=None, max_length=200)
    limit: int = Field(default=20, ge=1, le=100)


class ListFindingsArgs(StrictToolArgs):
    audit_id: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=50, ge=1, le=200)


class CommitListArgs(StrictToolArgs):
    limit: int = Field(default=20, ge=1, le=100)


class CommitDiffArgs(StrictToolArgs):
    commit_id: str = Field(min_length=1, max_length=200)
    target_commit_id: str | None = Field(default=None, max_length=200)


class DeliveryPreviewArgs(StrictToolArgs):
    format: Literal["markdown", "html"] = "markdown"


class DeliveryDetailArgs(StrictToolArgs):
    artifact_id: str = Field(min_length=1, max_length=200)


class CardSetDetailArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)


class NarrativeRunDetailArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


class ListSettingCandidatesArgs(StrictToolArgs):
    run_id: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=40)
    limit: int = Field(default=20, ge=1, le=100)


class StageEntityChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    entity_id: str | None = Field(default=None, max_length=200)
    kind: str | None = Field(default=None, max_length=80)
    name: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=12_000)
    aliases: list[str] | None = Field(default=None, max_length=20)
    status: str | None = Field(default=None, max_length=40)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    expected_updated_at: str | None = Field(default=None, max_length=80)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("metadata")
    @classmethod
    def validate_metadata(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("entity metadata exceeds the aggregate tool argument limit")
        return value


class StageRelationshipChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    relationship_id: str | None = Field(default=None, max_length=200)
    source_entity_id: str | None = Field(default=None, max_length=200)
    target_entity_id: str | None = Field(default=None, max_length=200)
    relation_type: str | None = Field(default=None, max_length=120)
    direction: Literal["directed", "symmetric"] | None = None
    status: str | None = Field(default=None, max_length=40)
    valid_from: str | None = Field(default=None, max_length=80)
    valid_to: str | None = Field(default=None, max_length=80)
    visibility: str | None = Field(default=None, max_length=40)
    source: str | None = Field(default=None, max_length=40)
    confidence: str | None = Field(default=None, max_length=40)
    source_stamp: str | None = Field(default=None, max_length=500)
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    notes: str | None = Field(default=None, max_length=12_000)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("evidence", "metadata")
    @classmethod
    def validate_relationship_payload(cls, value: Any) -> Any:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("relationship payload exceeds the aggregate tool argument limit")
        return value


class StageFactChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    fact_id: str | None = Field(default=None, max_length=200)
    subject_entity_id: str | None = Field(default=None, max_length=200)
    predicate: str | None = Field(default=None, max_length=200)
    object_entity_id: str | None = Field(default=None, max_length=200)
    object_value: str | None = Field(default=None, max_length=12_000)
    status: str | None = Field(default=None, max_length=40)
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=20)
    valid_from: str | None = Field(default=None, max_length=80)
    valid_to: str | None = Field(default=None, max_length=80)
    source: str | None = Field(default=None, max_length=40)
    confidence: str | None = Field(default=None, max_length=40)
    source_stamp: str | None = Field(default=None, max_length=500)
    notes: str | None = Field(default=None, max_length=12_000)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("evidence", "metadata")
    @classmethod
    def validate_fact_payload(cls, value: Any) -> Any:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("fact payload exceeds the aggregate tool argument limit")
        return value


class StageThreadChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "delete"]
    thread_id: str | None = Field(default=None, max_length=200)
    title: str | None = Field(default=None, max_length=300)
    summary: str | None = Field(default=None, max_length=12_000)
    status: str | None = Field(default=None, max_length=40)
    entity_ids: list[str] | None = Field(default=None, max_length=50)
    chapter_ids: list[str] | None = Field(default=None, max_length=50)
    source_stamp: str | None = Field(default=None, max_length=500)
    metadata: dict[str, Any] | None = None
    expected_revision_id: str | None = Field(default=None, max_length=200)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("metadata")
    @classmethod
    def validate_thread_metadata(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 20_000:
                raise ValueError("thread metadata exceeds the aggregate tool argument limit")
        return value


class StageChapterChangeArgs(StrictToolArgs):
    action: Literal["create", "update", "archive"]
    chapter_id: str | None = Field(default=None, max_length=200)
    note_path: str | None = Field(default=None, max_length=400)
    title: str | None = Field(default=None, max_length=300)
    status: str | None = Field(default=None, max_length=40)
    pov_entity_id: str | None = Field(default=None, max_length=200)
    participant_entity_ids: list[str] | None = Field(default=None, max_length=50)
    contract: dict[str, Any] | None = None
    content: str | None = Field(default=None, max_length=100_000)
    expected_revision_id: str | None = Field(default=None, max_length=200)
    expected_updated_at: str | None = Field(default=None, max_length=80)
    commit_message: str = Field(default="", max_length=240)

    @field_validator("contract")
    @classmethod
    def validate_contract(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is not None:
            _validate_nested_payload(value)
            if serialized_size(value) > 30_000:
                raise ValueError("chapter contract exceeds the aggregate tool argument limit")
        return value


class StageSemanticRefactorArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    entity_id: str = Field(min_length=1, max_length=200)
    replacement: str = Field(min_length=1, max_length=300)
    expected_revision_id: str | None = Field(default=None, max_length=200)
    expected_input_fingerprint: str | None = Field(default=None, min_length=64, max_length=64)
    commit_message: str = Field(default="", max_length=240)


class CreateCardSetArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    expected_revision_id: str | None = Field(default=None, max_length=200)
    count: int = Field(default=3, ge=1, le=5)
    seed: int | None = None
    query: str = Field(default="", max_length=500)
    max_chars: int = Field(default=12_000, ge=128, le=32_000)


class UpdateStoryCardArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)
    card_id: str = Field(min_length=1, max_length=200)
    locked: bool | None = None
    author_notes: str | None = Field(default=None, max_length=4_000)


class ReplaceStoryCardArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)
    card_id: str = Field(min_length=1, max_length=200)
    seed: int | None = None


class SelectStoryCardArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)
    card_id: str = Field(min_length=1, max_length=200)


class DiscardCardSetArgs(StrictToolArgs):
    card_set_id: str = Field(min_length=1, max_length=200)


class CreateNarrativeRunArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    kind: Literal["direction", "outline", "draft", "review"]
    card_set_id: str | None = Field(default=None, max_length=200)
    selected_card_id: str | None = Field(default=None, max_length=200)
    author_instruction: str = Field(default="", max_length=8_000)
    query: str = Field(default="", max_length=500)
    max_chars: int = Field(default=12_000, ge=128, le=32_000)
    max_tokens: int | None = Field(default=None, ge=256, le=16_000)


class RunNarrativeArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200, description="Queued narrative run id")


class CreateSettingRunArgs(StrictToolArgs):
    scene: str = Field(default="relationship_analysis", max_length=80)
    scope: Literal["project", "author"] = "project"
    author_instruction: str = Field(default="", max_length=8_000)
    query: str = Field(default="", max_length=500)
    max_chars: int = Field(default=12_000, ge=128, le=32_000)
    max_tokens: int | None = Field(default=None, ge=256, le=16_000)


class StageDraftCandidateArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200)
    title: str = Field(default="", max_length=300)
    content: str | None = Field(default=None, max_length=100_000)
    risks: list[dict[str, Any]] = Field(default_factory=list, max_length=20)

    @field_validator("risks")
    @classmethod
    def validate_risks(cls, value: list[dict[str, Any]]) -> list[dict[str, Any]]:
        _validate_nested_payload(value)
        if serialized_size(value) > 20_000:
            raise ValueError("draft risks exceed the aggregate tool argument limit")
        return value


class StageSettingCandidatesArgs(StrictToolArgs):
    run_id: str = Field(min_length=1, max_length=200)


class CreateAuditArgs(StrictToolArgs):
    chapter_id: str = Field(min_length=1, max_length=200)
    chapter_revision_id: str | None = Field(default=None, max_length=200)
    run_rules: bool = True


class CreateDeliveryArgs(StrictToolArgs):
    format: Literal["markdown", "html"] = "markdown"
    title: str | None = Field(default=None, max_length=300)
    source_story_commit_id: str | None = Field(default=None, max_length=200)


def _preview_reviewed_action(ctx: AgentToolContext, args: BaseModel) -> Mapping[str, Any]:
    """Build a concrete, server-owned preview for approved domain actions."""

    data = args.model_dump(exclude_none=True)
    action = str(data.get("action") or "").strip().lower()

    resource_getter: tuple[str, Callable[[str], Mapping[str, Any] | None]] | None = None
    if isinstance(args, StageEntityChangeArgs):
        resource_getter = ("entity", ctx.store.get_entity)
        reserved = {"action", "entity_id", "expected_revision_id", "expected_updated_at", "commit_message"}
    elif isinstance(args, StageRelationshipChangeArgs):
        resource_getter = ("relationship", ctx.store.get_relationship)
        reserved = {"action", "relationship_id", "expected_revision_id", "commit_message"}
    elif isinstance(args, StageFactChangeArgs):
        resource_getter = ("fact", ctx.store.get_fact)
        reserved = {"action", "fact_id", "expected_revision_id", "commit_message"}
    elif isinstance(args, StageThreadChangeArgs):
        resource_getter = ("thread", ctx.store.get_thread)
        reserved = {"action", "thread_id", "expected_revision_id", "commit_message"}
    elif isinstance(args, StageChapterChangeArgs):
        resource_getter = ("chapter", ctx.store.get_chapter)
        reserved = {"action", "chapter_id", "expected_revision_id", "expected_updated_at", "commit_message"}
    else:
        reserved = set()

    if resource_getter is not None:
        resource_name, getter = resource_getter
        resource_id = next(
            (
                data.get(key)
                for key in (
                    "entity_id",
                    "relationship_id",
                    "fact_id",
                    "thread_id",
                    "chapter_id",
                )
                if data.get(key)
            ),
            None,
        )
        current_resource = getter(str(resource_id)) if resource_id else None
        current = dict(current_resource) if current_resource else {}
        changes = {key: value for key, value in data.items() if key not in reserved}
        normalized_after: Mapping[str, Any] | None = None
        if action != "delete":
            if isinstance(args, StageRelationshipChangeArgs):
                normalized_after = _relationship_values(current or None, args)
                if normalized_after.get("relation_type"):
                    normalized_after = {
                        **normalized_after,
                        "relation_type": canonical_relation_type(normalized_after["relation_type"]),
                    }
            elif isinstance(args, StageFactChangeArgs):
                normalized_after = _fact_values(current or None, args)
            elif isinstance(args, StageThreadChangeArgs):
                normalized_after = _thread_change_values(current or None, args)
            elif isinstance(args, StageChapterChangeArgs):
                normalized_after = _chapter_change_values(ctx, current or None, args)
        if action == "create":
            before: Mapping[str, Any] = {}
            if isinstance(args, StageEntityChangeArgs):
                after = {
                    "kind": str(args.kind or "").strip().lower(),
                    "name": str(args.name or "").strip(),
                    "summary": str(args.summary or "").strip(),
                    "aliases": list(args.aliases or []),
                    "status": args.status or "active",
                    "metadata": dict(args.metadata or {}),
                }
            elif normalized_after is not None:
                after = normalized_after
            else:
                after = changes
            changed_fields = sorted(after)
        elif action in {"delete", "archive"}:
            before = current
            after = {} if action == "delete" else (normalized_after or changes)
            changed_fields = sorted(
                key for key in (set(before) if action == "delete" else set(after))
                if before.get(key) != after.get(key)
            )
        else:
            before = current
            after = normalized_after if normalized_after is not None else changes
            comparison = normalized_after if normalized_after is not None else changes
            changed_fields = sorted(key for key, value in comparison.items() if before.get(key) != value)
        target = str(resource_id or changes.get("name") or changes.get("title") or resource_name)
        operation = f"{resource_name}_{action or 'change'}"
        return {
            "operation": operation,
            "summary": f"{resource_name} {action or 'change'}：审批后写入项目正典并记录 Story Commit",
            "target": target,
            "risk": "medium",
            "before": bounded_value(before, 8_000),
            "after": bounded_value(after, 8_000),
            "changed_fields": changed_fields,
            "before_hash": _tool_args_hash(before),
            "after_hash": _tool_args_hash(after),
            "request": bounded_value(data, 4_000),
            "reversible": True,
            "project_id": ctx.project_id,
        }

    if isinstance(args, StageSemanticRefactorArgs):
        chapter = ctx.store.get_chapter(args.chapter_id)
        content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) if chapter else ""
        preview = preview_refactor(
            ctx.store,
            args.chapter_id,
            content or "",
            entity_id=args.entity_id,
            replacement=args.replacement,
        )
        before = {
            "chapter_id": args.chapter_id,
            "revision_id": chapter.get("current_revision_id") if chapter else None,
            "input_fingerprint": preview["input_fingerprint"],
        }
        after = {"replacement": args.replacement, "changes": preview["changes"]}
        return {
            "operation": "semantic_refactor",
            "summary": "替换章节中的实体引用；审批后写入新的章节修订并记录 Story Commit",
            "target": args.chapter_id,
            "risk": "medium",
            "before": before,
            "after": bounded_value(after, 8_000),
            "changed_fields": ["chapter_content"],
            "change_count": len(preview["changes"]),
            "request": bounded_value(data, 4_000),
            "reversible": True,
            "project_id": ctx.project_id,
        }

    target = next(
        (
            data.get(key)
            for key in (
                "chapter_id",
                "entity_id",
                "relationship_id",
                "fact_id",
                "thread_id",
                "card_set_id",
                "run_id",
                "artifact_id",
            )
            if data.get(key)
        ),
        "story-project",
    )
    return {
        "operation": "storyide_domain_action",
        "summary": "执行一项经过作者审批的 StoryIDE 项目操作",
        "target": str(target),
        "risk": "medium",
        "request": bounded_value(data, 4_000),
        "reversible": True,
        "project_id": ctx.project_id,
    }


def _source_revision(ctx: AgentToolContext, explicit: str | None = None, chapter_id: str | None = None) -> str:
    value = str(explicit or "").strip()
    if value:
        return value
    context = ctx.context_snapshot
    value = str(context.get("chapter_revision_id") or context.get("revision_id") or "").strip()
    if value:
        return value
    if chapter_id:
        chapter = ctx.store.get_chapter(chapter_id)
        if chapter is not None:
            return str(chapter.get("current_revision_id") or "agent-context")
    return "agent-context"


def _stage_typed_proposal(
    ctx: AgentToolContext,
    *,
    kind: str,
    payload: Mapping[str, Any],
    source_revision: str | None = None,
    before: Mapping[str, Any] | None = None,
    after: Mapping[str, Any] | None = None,
    affected: Mapping[str, Any] | None = None,
    risks: list[Mapping[str, Any]] | None = None,
    commit_message: str = "",
) -> dict[str, Any]:
    _validate_nested_payload(payload)
    if serialized_size(payload) > 100_000:
        raise StoryStateError("payload_too_large: proposal exceeds the aggregate tool argument limit")
    proposal = ctx.store.create_proposal(
        kind=kind,
        payload=dict(payload),
        source_revision=_source_revision(ctx, source_revision, str((affected or {}).get("chapter_id") or "") or None),
        before=dict(before or {}),
        after=dict(after or {}),
        affected=dict(affected or {}),
        risks=list(risks or []),
        commit_message=commit_message,
        actor="agent",
        operation_id=f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or kind}",
    )
    return {
        "project_id": ctx.project_id,
        "proposal_id": proposal["id"],
        "kind": proposal["kind"],
        "status": proposal["status"],
        "source_revision": proposal["source_revision"],
        "affected": proposal.get("affected", {}),
        "message": "已生成候选变更，尚未修改正典。需要写入正典时会在授权边界内记录 Story Commit。",
    }


def _arg_or_turn(args: Any, snapshot: Mapping[str, Any], field: str, default: str = "") -> str:
    """这一格是**调用方显式给的**还是模型默认值？显式给的优先，没给就回到这一趟的范围。

    为什么要用 `model_fields_set` 而不是"空串就算没给"：`scope` 的默认值是 `pov`，
    按值判断分不清"调用方说了 pov"与"调用方没说过、这一趟其实是 author 档"，
    于是快照里的 author 档永远传不进打包层（实测：作者档的包也被裁了同一刀）。
    """

    if field in getattr(args, "model_fields_set", set()):
        return str(getattr(args, field, "") or "").strip()
    return str(snapshot.get(field) or "").strip() or str(default)


def _arg_list_or_turn(args: Any, snapshot: Mapping[str, Any], field: str) -> list[Any]:
    if field in getattr(args, "model_fields_set", set()):
        value = getattr(args, field, [])
    else:
        value = snapshot.get(field, [])
    return value if isinstance(value, list) else []


def _context_bundle(ctx: AgentToolContext, args: PreviewStoryContextArgs | CreateCardSetArgs | CreateNarrativeRunArgs | CreateSettingRunArgs) -> dict[str, Any]:
    # 参数没给的那些格回到**这一趟**的范围（`#_tool_scope` 读的就是这份快照）：
    # 只读 args 时，一条 POV 生成回合里的 preview 会因为"模型没重复传视角"而整份降级成作者范围读。
    snapshot = ctx.context_snapshot or {}
    chapter_id = _arg_or_turn(args, snapshot, "chapter_id") or None
    scene = _arg_or_turn(args, snapshot, "scene", "chapter_generation") or "chapter_generation"
    query = _arg_or_turn(args, snapshot, "query")
    scope = _arg_or_turn(args, snapshot, "scope", "pov") or "pov"
    max_chars = int(getattr(args, "max_chars", 12_000) or 12_000)
    tag_filters = _arg_list_or_turn(args, snapshot, "tag_filters")
    source_ids = _arg_list_or_turn(args, snapshot, "source_ids")
    excluded_source_ids = _arg_list_or_turn(args, snapshot, "excluded_source_ids")
    viewer_entity_id = _arg_or_turn(args, snapshot, "viewer_entity_id") or None
    story_position_id = _arg_or_turn(args, snapshot, "story_position_id") or None
    reader_position_id = _arg_or_turn(args, snapshot, "reader_position_id") or story_position_id
    bundle = build_context(
        ctx.notes_root,
        ctx.store,
        scene=scene,
        chapter_id=chapter_id,
        query=query,
        tag_filters=tag_filters,
        source_ids=source_ids,
        excluded_source_ids=excluded_source_ids,
        max_chars=max_chars,
        scope=scope,
        viewer_entity_id=viewer_entity_id,
        story_position_id=story_position_id,
        reader_position_id=reader_position_id,
    )
    return {
        "fingerprint": bundle["fingerprint"],
        "manifest": bounded_value(bundle["manifest"], 12_000),
        "budget": bundle.get("budget", {}),
        "model_input": bounded_value(bundle["model_input"], max_chars),
        "scene": bundle["scene"],
        "scope": bundle["scope"],
        # 这一格必须自己说清：没筛是因为这一档不需要筛，还是因为认不出视角人物
        "viewer_entity_id": bundle.get("viewer_entity_id", ""),
        "viewer_entity_source": bundle.get("viewer_entity_source", ""),
        "viewer_filter_applied": bool(bundle.get("viewer_filter_applied", False)),
        "coverage_gaps": bundle.get("coverage_gaps", []),
    }


def _preview_write_file(ctx: AgentToolContext, args: WriteFileArgs) -> Mapping[str, Any]:
    path, display = _workspace_path(ctx, args.path)
    if path == _workspace_root(ctx):
        raise StoryStateError("a file path is required")
    _reject_direct_chapter_write(ctx, path)
    if path.exists() and path.is_dir():
        raise StoryStateError("cannot write a directory")
    current = _read_utf8_file(path) if path.exists() else ""
    before_hash = _sha256_text(current) if path.exists() else None
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    content = current + args.content if args.mode == "append" else args.content
    return {
        "operation": "write_file",
        "summary": f"将{args.mode}写入 {display}",
        "target": display,
        "risk": "medium",
        "cwd": ".",
        "before_hash": before_hash,
        "after_hash": _sha256_text(content),
        "diff": _diff_preview(current, content, display),
        "reversible": False,
    }


def _preview_write_chapter(ctx: AgentToolContext, args: WriteChapterArgs) -> Mapping[str, Any]:
    adapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store)
    chapter = adapter.get(args.chapter_id, include_content=True)
    if chapter is None:
        raise StoryStateError("chapter not found")
    current_revision_id = str(chapter.get("current_revision_id") or "")
    if args.expected_revision_id != current_revision_id:
        raise StoryStateError("chapter revision changed since it was read")
    current = str(chapter.get("content") or "")
    return {
        "operation": "write_chapter",
        "summary": f"将完整内容写入正典章节「{chapter.get('title') or args.chapter_id}」，并记录 Story Commit",
        "target": str(chapter.get("note_path") or args.chapter_id),
        "chapter_id": args.chapter_id,
        "chapter_title": str(chapter.get("title") or ""),
        "expected_revision_id": current_revision_id,
        "risk": "medium",
        "canonical": True,
        "story_commit": True,
        "before_hash": _sha256_text(current),
        "after_hash": _sha256_text(args.content),
        "diff": _diff_preview(current, args.content, str(chapter.get("note_path") or args.chapter_id)),
        "reversible": True,
    }


def _preview_apply_patch(ctx: AgentToolContext, args: ApplyPatchArgs) -> Mapping[str, Any]:
    path, display = _workspace_path(ctx, args.path, must_exist=True, directory=False)
    _reject_direct_chapter_write(ctx, path)
    current = _read_utf8_file(path)
    before_hash = _sha256_text(current)
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    occurrences = current.count(args.find)
    if occurrences == 0:
        raise StoryStateError("patch target was not found in the current file")
    if not args.replace_all and occurrences != 1:
        raise StoryStateError("patch target occurs more than once; set replace_all to disambiguate")
    content = current.replace(args.find, args.replace, -1 if args.replace_all else 1)
    return {
        "operation": "apply_patch",
        "summary": f"在 {display} 中替换 {occurrences if args.replace_all else 1} 处文本",
        "target": display,
        "risk": "medium",
        "cwd": ".",
        "before_hash": before_hash,
        "after_hash": _sha256_text(content),
        "diff": _diff_preview(current, content, display),
        "reversible": False,
    }


def _project_skill_material_hidden(ctx: AgentToolContext) -> bool:
    """这一趟能不能把**项目自带技能**的文本给模型 —— DEC-005：默认排除。

    作者写进 `<workspace>/skills/` 的指令文本没有任何可判挂点（不在 `SCOPE_RECORD_TYPES`，
    也没有披露/认知），"按视角裁"这件事对它没有答案 ⇒ 按裁决走"判不动就不给"，
    而不是拿一段模型改写的摘要冒充权限判定。平台自带技能不受牵连
    （`source` 那一格是加载时算好的，不按目录前缀猜）。
    """

    active = _tool_scope(ctx, allow_missing_pov=True)
    # An absent viewer has no defensible scope for project-authored free text.
    # Keep it out of the model input instead of treating "not filtered" as author scope.
    return bool(active.get("missing_viewer") or active["filtered"])


def _hidden_skill_roots(ctx: AgentToolContext) -> tuple[Path, ...]:
    """这一趟要隐掉的项目技能根；不隐时回空元组（判定仍只有 `_project_skill_material_hidden` 一处）。

    这一格把那个判定**翻译成路径形状**，供文件遍历与检索语料用 —— 目录清单、`read_file`、
    `search_files`、`search_story_context` 四条入口都问同一处，不各写一遍前缀。
    """

    if not _project_skill_material_hidden(ctx):
        return ()
    return project_skill_roots(_workspace_root(ctx))


def _hidden_project_text_paths(ctx: AgentToolContext) -> tuple[Path, ...]:
    """这一趟不许进模型输入的**判不动项目文本**：项目技能整棵子树 + 四份规则文档（DEC-005）。

    与 `_hidden_skill_roots` 同一个判定，只是多一档形状。路径集合本身只有一份
    （`#backend/project_text.py#project_free_text_paths`）—— 打包层的装行判定问的是同一处，
    两边各写一遍就会分叉成"工具面挡住了、包里照样带着"（片 33 量到的那一格）。
    """

    if not _project_skill_material_hidden(ctx):
        return ()
    return project_free_text_paths(ctx.notes_root, _workspace_root(ctx))


def _inside_hidden_path(path: Path, hidden: Sequence[Path]) -> bool:
    return inside_hidden_path(path, hidden)


def _list_skills(ctx: AgentToolContext, args: ListSkillsArgs) -> dict[str, Any]:
    catalog = _skill_runtime(ctx).list_skills()
    hidden = _project_skill_material_hidden(ctx)

    def authored_by_project(item: Mapping[str, Any]) -> bool:
        return str(item.get("source") or "") == "project"

    # 主列表与 `skipped` 那几行是**两个载体**，都带着名字与路径：只挡前一个等于没挡（片 19 那族老形状）
    visible = [item for item in catalog["skills"] if not (hidden and authored_by_project(item))]
    visible_skipped = [item for item in catalog["skipped"] if not (hidden and authored_by_project(item))]
    excluded_project_skills = (
        sum(1 for item in catalog["skills"] if authored_by_project(item))
        + sum(1 for item in catalog["skipped"] if authored_by_project(item))
        if hidden
        else 0
    )

    query = args.query.strip().casefold()
    skills = [
        item
        for item in visible
        if not query
        or query in str(item.get("name") or "").casefold()
        or query in str(item.get("description") or "").casefold()
        or any(query in str(tag).casefold() for tag in (item.get("metadata") or {}).get("tags", []) if isinstance(item.get("metadata"), Mapping))
    ][: args.limit]
    return {
        "project_id": ctx.project_id,
        "skills": skills,
        "skipped": visible_skipped,
        "count": len(skills),
        # 数目要说：全静默地少一格会让模型读成「这个项目没有技能」，而 §4.3 要的是"未知不等于不存在"
        "excluded": {"project_skills": excluded_project_skills},
        "catalog_fingerprint": catalog["fingerprint"],
    }


def _view_skill(ctx: AgentToolContext, args: ViewSkillArgs) -> dict[str, Any]:
    hidden = _project_skill_material_hidden(ctx)
    try:
        result = _skill_runtime(ctx).view_skill(args.name, args.path)
    except SkillError as exc:
        if not hidden:
            raise
        # 视角档下"根本没有这一份"与"有但不给你"必须是同一句通用文案（DEC-003④）。
        # 直接往上抛会把请求的名字回显出去 —— 那等于把"这个名字有没有"留在探针对里；
        # `from None` 也不留链条，原因消息里带着同一个名字。
        raise SkillError("skill unavailable") from None
    if hidden and str(result.get("source") or "") == "project":
        # DEC-005：项目自带技能的正文与名字都是作者材料，判不动就不给；措辞与不存在同一句的理由见上
        raise SkillError("skill unavailable")
    result["project_id"] = ctx.project_id
    content, truncated = _bounded_text(str(result.get("content") or ""), args.max_chars)
    result["content"] = content
    result["truncated"] = truncated
    return result


def _preview_manage_skill(ctx: AgentToolContext, args: ManageSkillArgs) -> Mapping[str, Any]:
    try:
        return _skill_runtime(ctx).preview_manage(
            action=args.action,
            name=args.name,
            content=args.content,
            relative_path=args.path,
            file_content=args.file_content,
            expected_hash=args.expected_hash,
        )
    except SkillError:
        raise


def _manage_skill(ctx: AgentToolContext, args: ManageSkillArgs) -> dict[str, Any]:
    result = _skill_runtime(ctx).apply_manage(
        action=args.action,
        name=args.name,
        content=args.content,
        relative_path=args.path,
        file_content=args.file_content,
        expected_hash=args.expected_hash,
    )
    return {"project_id": ctx.project_id, **result}


def _preview_run_bash(ctx: AgentToolContext, args: RunBashArgs) -> Mapping[str, Any]:
    argv = _reject_high_risk_command(args.command, root=_workspace_root(ctx))
    _, display = _workspace_path(ctx, args.cwd, must_exist=True, directory=True)
    return {
        "operation": "run_bash",
        "summary": f"在 {display} 执行一个受 allowlist 限制的直接命令",
        "target": args.command,
        "argv": argv,
        "execution": "direct argv; no shell",
        "risk": "high",
        "cwd": display,
        "timeout_seconds": args.timeout_seconds,
        "environment": "clean project environment",
        "reversible": False,
    }


def _preview_stage_story_change(ctx: AgentToolContext, args: StageStoryChangeArgs) -> Mapping[str, Any]:
    del ctx
    return {
        "operation": "stage_story_change",
        "summary": f"生成 {args.kind} 候选提案",
        "target": args.kind,
        "risk": "medium",
        "diff": "该操作只创建候选提案，不直接修改正典。",
        "reversible": True,
    }


def _preview_run_story_narrative(ctx: AgentToolContext, args: RunNarrativeArgs) -> Mapping[str, Any]:
    run = _narrative_store(ctx).get_run(args.run_id)
    job = run.get("job") if isinstance(run, Mapping) else None
    return {
        "operation": "run_story_narrative",
        "summary": "执行已排队的叙事任务并同步持久化状态",
        "target": args.run_id,
        "run_status": run.get("status") if isinstance(run, Mapping) else None,
        "job_id": job.get("id") if isinstance(job, Mapping) else None,
        "job_status": job.get("status") if isinstance(job, Mapping) else None,
        "risk": "high",
        "reversible": False,
        "side_effect": "调用已配置的模型提供方；结果只进入任务记录，不直接修改正典。",
        "project_id": ctx.project_id,
    }


async def _get_current_context(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    # Import lazily to keep the tools module independent from the harness at
    # import time while still sharing the exact runtime budget algorithm.
    from .agent_harness import context_budget_details, context_retrieval_token_budget
    from .context_builder import estimate_context_tokens

    chapter_id = str(ctx.context_snapshot.get("chapter_id") or "").strip() or None
    provider_context_window = int(
        ctx.context_snapshot.get("provider_context_window")
        or ctx.context_snapshot.get("context_window")
        or 0
    ) or None
    max_output_tokens = int(ctx.context_snapshot.get("max_output_tokens") or 0) or None
    runtime_budget = context_budget_details(
        provider_context_window,
        max_output_tokens=max_output_tokens,
    )
    retrieval_token_budget = context_retrieval_token_budget(
        provider_context_window,
        max_output_tokens=max_output_tokens,
    )
    context_char_budget = max(
        128,
        min(50_000, int(ctx.context_snapshot.get("context_char_budget") or 12_000)),
    )
    raw_selection = ctx.context_snapshot.get("selection")
    selection = (
        str(raw_selection.get("text") or "").strip()[:4_000]
        if isinstance(raw_selection, Mapping)
        else str(raw_selection or "").strip()[:4_000]
    )
    # 这一趟用**谁的钥匙**：与 search/read_file/read_chapter 同一个解析（`#_tool_scope`）。
    # 以前这里写死 `scope="author"`，等于给 Agent 的每条 POV 生成路径开了一扇免检门
    # （§5.2 "POV 生成不得经另一条工具路径绕过限制"）。
    active = _tool_scope(ctx, allow_missing_pov=True)
    prepared = ctx.context_snapshot.get("prepared_context_bundle")
    if isinstance(prepared, Mapping):
        # The host already rebuilt and validated this exact bundle before the provider
        # started. Reusing it prevents a later source edit from silently changing the
        # bytes behind the preview during the same run.
        bundle = dict(prepared)
    else:
        bundle = build_context(
            ctx.notes_root,
            ctx.store,
            scene=str(ctx.context_snapshot.get("scene") or "chapter_generation"),
            chapter_id=chapter_id,
            query=str(ctx.context_snapshot.get("query") or ""),
            max_chars=context_char_budget,
            max_tokens=int(ctx.context_snapshot.get("context_token_budget") or retrieval_token_budget),
            scope=active["scope"],
            source_ids=ctx.context_snapshot.get("source_ids") or [],
            excluded_source_ids=ctx.context_snapshot.get("excluded_source_ids") or [],
            viewer_entity_id=active["viewer_entity_id"] or None,
            story_position_id=active["story_position_id"] or None,
            reader_position_id=active["reader_position_id"] or None,
            # 选段进包，而不是拼在包外：交出去的字节必须就是清单与指纹描述的那一份
            editor_selection={"text": selection} if selection else None,
        )
    model_input = str(bundle["model_input"] or "")
    return {
        "project_id": ctx.project_id,
        "chapter_id": chapter_id,
        "fingerprint": bundle["fingerprint"],
        "preparation_id": str(bundle.get("agent_preparation_id") or bundle.get("preparation_id") or ""),
        "scope": active["scope"],
        # 真正用得上的那一档与视角来源：POV 请求被降级时，模型与作者都看得见这一格
        "scope_applied": active["purpose_applied"],
        "viewer_entity_id": active["viewer_entity_id"],
        "viewer_entity_source": active["viewer_entity_source"],
        "sources": bundle["visible_sources"],
        "manifest": bounded_value(bundle.get("manifest", []), 12_000),
        "coverage_gaps": bundle.get("coverage_gaps", []),
        "model_input": model_input,
            "budget": {
                **dict(bundle["budget"] or {}),
                "context_char_budget": context_char_budget,
                "context_token_budget": retrieval_token_budget,
                "bundle_token_budget": retrieval_token_budget,
                "viewer_filter_applied": bool(bundle.get("viewer_filter_applied", False)),
                "used_tokens": estimate_context_tokens(model_input),
                "selection_chars": len(selection),
                "context_window_source": str(ctx.context_snapshot.get("context_window_source") or "unknown"),
                **runtime_budget,
            },
    }


async def _get_agent_runtime(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    """Report the bounded local runtime without exposing provider secrets."""

    root = _workspace_root(ctx)
    process_virtualenv = sys.prefix != sys.base_prefix
    workspace_virtualenv = any(
        (root / candidate).is_file()
        for candidate in (".venv/bin/python", ".venv/Scripts/python.exe", "venv/bin/python", "venv/Scripts/python.exe")
    )
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "python": {
            "available": True,
            "executable_name": Path(sys.executable).name,
            "virtualenv_active": process_virtualenv,
            "workspace_virtualenv_available": workspace_virtualenv,
        },
        "command_runner": {
            "available": any(
                shutil.which(name, path=_safe_process_environment(root)["PATH"])
                for name in _SAFE_COMMANDS
            ),
            "mode": "direct_argv_no_shell",
            "allowlisted_executables": sorted(_SAFE_COMMANDS),
        },
        # Keep the legacy key for older clients, but make the actual contract
        # explicit: host Bash availability is not used by run_bash anymore.
        "bash": {"available": False, "mode": "not used; direct argv only"},
        "git": {"available": bool(shutil.which("git"))},
        "environment_policy": "fixed PATH and isolated Git config; provider secrets are not passed to commands",
    }


async def _list_directory(ctx: AgentToolContext, args: ListDirectoryArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    # A direct list request for a hidden chapter file must have the same external
    # state as a path that does not exist (DEC-003), just like `read_file`.
    if active["filtered"]:
        requested, _requested_display = _workspace_path(ctx, args.path, must_exist=False)
        chapter = _chapter_for_note(ctx, requested)
        if chapter is not None and _chapter_verdict(ctx, active, str(chapter["id"])) is not None:
            raise StoryStateError(f"workspace path not found: {_workspace_path_text(args.path)}")
    target, display = _workspace_path(ctx, args.path, must_exist=True, directory=True)
    candidates = target.rglob("*") if args.recursive else target.iterdir()
    entries: list[dict[str, Any]] = []
    truncated = False
    hidden_roots = _hidden_skill_roots(ctx)
    hidden_text_paths = _hidden_project_text_paths(ctx)
    hidden_skill_entries = 0
    hidden_project_text_entries = 0
    withheld_chapters: list[dict[str, Any]] = []
    for candidate in sorted(candidates, key=lambda item: item.as_posix().casefold()):
        try:
            resolved, relative = _workspace_path(ctx, str(candidate), must_exist=True)
            stat = resolved.stat()
        except (OSError, StoryStateError):
            # Hidden files and symlinks that resolve outside the project are
            # intentionally omitted from a directory listing.
            continue
        # DEC-005：技能的名字也在排除之列 ⇒ 整棵子树按"不存在"处理。跳过发生在 `max_entries`
        # 那一步**之前**，所以隐掉的那些不会占掉可给条目的名额。
        if _inside_hidden_path(resolved, hidden_roots):
            hidden_skill_entries += 1
            continue
        # DEC-005 also excludes rule-document paths from POV free-text carriers.
        # Keep the filename out of the listing just as `read_file` does.
        if _inside_hidden_path(resolved, hidden_text_paths):
            hidden_project_text_entries += 1
            continue
        if active["filtered"] and resolved.is_file():
            chapter = _chapter_for_note(ctx, resolved)
            if chapter is not None:
                blocked = _chapter_verdict(ctx, active, str(chapter["id"]))
                if blocked is not None:
                    withheld_chapters.append(blocked)
                    continue
        if len(entries) >= args.max_entries:
            truncated = True
            break
        entries.append(
            {
                "path": relative,
                "name": resolved.name,
                "type": "directory" if resolved.is_dir() else "file",
                "size": stat.st_size if resolved.is_file() else None,
            }
        )
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display,
        "entries": entries,
        "truncated": truncated,
        "scope": active,
        "withheld": _unique_withheld(withheld_chapters),
        "excluded": {
            "project_skill_entries": hidden_skill_entries,
            "project_text_entries": hidden_project_text_entries,
            "chapter_paths": len(withheld_chapters),
        },
    }


async def _read_file(ctx: AgentToolContext, args: ReadFileArgs) -> dict[str, Any]:
    path, display = _workspace_path(ctx, args.path, must_exist=True, directory=False)
    if _inside_hidden_path(path, _hidden_project_text_paths(ctx)):
        # 与"这个路径根本没有"逐字同句：报错文案若有差别，模型就能拿它当存在性探针（DEC-003②）
        raise StoryStateError(f"workspace path not found: {_workspace_path_text(args.path)}")
    active = _tool_scope(ctx)
    # 同一份正文的第二个入口。`read_chapter` 挡住了、`read_file` 放行，等于没有闸
    if active["filtered"]:
        chapter = _chapter_for_note(ctx, path)
        if chapter is not None:
            blocked = _chapter_verdict(ctx, active, str(chapter["id"]))
            if blocked is not None:
                return {
                    "project_id": ctx.project_id,
                    "path": display,
                    "content": "",
                    "line_start": 0,
                    "line_end": 0,
                    "truncated": False,
                    "scope": active,
                    "withheld": [blocked],
                }
    text = _read_utf8_file(path)
    lines = text.splitlines()
    start = args.start_line or 1
    end = args.end_line or max(1, len(lines))
    if end < start:
        raise StoryStateError("end_line must be greater than or equal to start_line")
    if args.start_line is not None or args.end_line is not None:
        content = "\n".join(lines[start - 1 : end])
    else:
        content = text
    content, truncated = _bounded_text(content, args.max_chars)
    return {
        "project_id": ctx.project_id,
        "path": display,
        "content": content,
        "line_start": start,
        "line_end": min(end, len(lines)) if lines else 0,
        "truncated": truncated,
        "scope": active,
        "withheld": [],
    }


async def _search_files(ctx: AgentToolContext, args: SearchFilesArgs) -> dict[str, Any]:
    target, display = _workspace_path(ctx, args.path, must_exist=True)
    active = _tool_scope(ctx)
    gated: dict[str, dict[str, Any]] = {}
    if active["filtered"]:
        # 一次判定换掉整文件的逐行比对：路径→章的映射只算一遍
        for chapter in ctx.store.list_chapters():
            note_path = str(chapter.get("note_path") or "").strip().replace("\\", "/")
            if not note_path:
                continue
            try:
                resolved = (Path(ctx.notes_root).expanduser().resolve() / note_path).resolve()
            except OSError:
                continue
            blocked = _chapter_verdict(ctx, active, str(chapter["id"]))
            if blocked is not None:
                gated[str(resolved)] = blocked
    query = args.query if args.case_sensitive else args.query.casefold()
    candidates = [target] if target.is_file() else target.rglob("*")
    matches: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    files_scanned = 0
    truncated = False
    hidden_roots = _hidden_project_text_paths(ctx)
    hidden_files = 0
    for candidate in sorted(candidates, key=lambda item: item.as_posix().casefold()):
        if not candidate.is_file() or not fnmatch(candidate.name, args.pattern):
            continue
        try:
            resolved, relative = _workspace_path(ctx, str(candidate), must_exist=True, directory=False)
            if _inside_hidden_path(resolved, hidden_roots):
                # 在 `max_results` 与 `files_scanned` **之前**跳过：挡下的那些不许占可给那一行的名额
                hidden_files += 1
                continue
            if str(resolved.resolve()) in gated:
                # 命中的次数不报，报的是"这一份现在读不了"：命中数本身就是泄漏
                withheld.append(gated[str(resolved.resolve())])
                continue
            if resolved.stat().st_size > 1_000_000:
                continue
            text = _read_utf8_file(resolved)
        except (OSError, StoryStateError):
            continue
        files_scanned += 1
        for line_number, line in enumerate(text.splitlines(), start=1):
            haystack = line if args.case_sensitive else line.casefold()
            if query not in haystack:
                continue
            if len(matches) >= args.max_results:
                truncated = True
                break
            excerpt, _ = _bounded_text(line.strip(), 500)
            matches.append({"path": relative, "line": line_number, "excerpt": excerpt})
        if truncated:
            break
    return {
        "project_id": ctx.project_id,
        "path": display,
        "query": args.query,
        "files_scanned": files_scanned,
        "matches": matches,
        "truncated": truncated,
        "scope": active,
        "withheld": withheld,
        "excluded": {"project_text_files": hidden_files},
    }


async def _write_file(ctx: AgentToolContext, args: WriteFileArgs) -> dict[str, Any]:
    path, display = _workspace_path(ctx, args.path)
    if path == _workspace_root(ctx):
        raise StoryStateError("a file path is required")
    _reject_direct_chapter_write(ctx, path)
    if path.exists() and path.is_dir():
        raise StoryStateError("cannot write a directory")
    parent, _ = _workspace_path(ctx, str(path.parent))
    if parent.exists() and not parent.is_dir():
        raise StoryStateError("file parent is not a directory")
    parent.mkdir(parents=True, exist_ok=True)
    current = _read_utf8_file(path) if path.exists() else ""
    before_hash = _sha256_text(current) if path.exists() else None
    if path.exists() and args.expected_hash is None:
        raise StoryStateError("an expected file hash is required for approved writes")
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    content = current + args.content if args.mode == "append" else args.content
    _write_text_atomically(path, content)
    return {
        "project_id": ctx.project_id,
        "path": display,
        "mode": args.mode,
        "bytes_written": len(args.content.encode("utf-8")),
        "before_hash": before_hash,
        "after_hash": _sha256_text(content),
        "message": "文件已按作者批准的工具调用写入工作区。",
    }


async def _write_chapter(ctx: AgentToolContext, args: WriteChapterArgs) -> dict[str, Any]:
    adapter = ChapterDocumentAdapter(ctx.notes_root, ctx.store)
    chapter = adapter.get(args.chapter_id, include_content=False)
    if chapter is None:
        raise StoryStateError("chapter not found")
    old_content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or ""))
    try:
        with ctx.store.transaction():
            updated = adapter.update(
                args.chapter_id,
                expected_revision_id=args.expected_revision_id,
                content=args.content,
                content_supplied=True,
                author="author via Agent",
            )
            if updated is None:
                raise StoryStateError("chapter not found")
            message = str(args.author_message or f"Agent 写入 {updated.get('title') or '章节'}").strip()
            if ctx.operation_id:
                message = f"{message} [agent-operation:{ctx.operation_id}]"
            commit = ctx.store.create_commit(
                message=message,
                author="author via Agent",
            )
    except BaseException:
        adapter._restore_content(adapter._full_path(str(chapter.get("note_path") or "")), old_content)
        raise
    return {
        "project_id": ctx.project_id,
        "status": "committed",
        "chapter": _bounded(updated, 32_000),
        "commit": _bounded(commit, 24_000),
        "operation_id": ctx.operation_id,
        "before_hash": _sha256_text(str(chapter.get("content") or "")),
        "after_hash": _sha256_text(args.content),
        "message": "作者已确认，章节正文已写入正典并记录 Story Commit。",
    }


async def _apply_patch(ctx: AgentToolContext, args: ApplyPatchArgs) -> dict[str, Any]:
    path, display = _workspace_path(ctx, args.path, must_exist=True, directory=False)
    _reject_direct_chapter_write(ctx, path)
    current = _read_utf8_file(path)
    before_hash = _sha256_text(current)
    if args.expected_hash is None:
        raise StoryStateError("an expected file hash is required for approved patches")
    if args.expected_hash is not None and args.expected_hash != before_hash:
        raise StoryStateError("file changed since it was read (hash mismatch)")
    occurrences = current.count(args.find)
    if occurrences == 0:
        raise StoryStateError("patch target was not found in the current file")
    if not args.replace_all and occurrences != 1:
        raise StoryStateError("patch target occurs more than once; set replace_all to disambiguate")
    content = current.replace(args.find, args.replace, -1 if args.replace_all else 1)
    _write_text_atomically(path, content)
    return {
        "project_id": ctx.project_id,
        "path": display,
        "replacements": occurrences if args.replace_all else 1,
        "before_hash": before_hash,
        "after_hash": _sha256_text(content),
        "preview": _bounded_text(content, 2_000)[0],
        "message": "补丁已按作者批准的工具调用原子写入工作区。",
    }


async def _run_bash(ctx: AgentToolContext, args: RunBashArgs) -> dict[str, Any]:
    root = _workspace_root(ctx)
    argv = _reject_high_risk_command(args.command, root=root)
    cwd, display = _workspace_path(ctx, args.cwd, must_exist=True, directory=True)
    executable = _resolve_safe_executable(argv[0], root)
    process_argv = [executable, *argv[1:]]
    if argv[0].casefold() == "git":
        subcommand = next((token.casefold() for token in argv[1:] if not token.startswith("-")), "")
        process_argv = [
            executable,
            "--no-pager",
            "-c",
            "core.pager=cat",
            "-c",
            "diff.external=",
            *argv[1:],
        ]
        if subcommand == "diff":
            process_argv = [
                executable,
                "--no-pager",
                "-c",
                "core.pager=cat",
                "-c",
                "diff.external=",
                "diff",
                "--no-ext-diff",
                "--no-textconv",
                *argv[2:],
            ]
    result = await _execute_process(
        process_argv,
        cwd=cwd,
        timeout_seconds=args.timeout_seconds,
        max_output_chars=args.max_output_chars,
        env=_safe_process_environment(root),
        is_cancelled=ctx.is_cancelled,
    )
    return {
        "project_id": ctx.project_id,
        "cwd": display,
        "command": args.command,
        "argv": argv,
        "execution": "direct argv; no shell",
        **result,
    }


_GIT_DIFF_HEADER = "diff --git "


def _git_header_paths(line: str) -> tuple[str, ...]:
    """从 `diff --git a/x b/x` 取出两侧相对路径（含 git 的引号与八进制转义）。

    非 ASCII 或带空格的路径会被 git 写成 `"a/\\347\\253\\240\\344\\274\\232/0002.md"` 这种
    **两个都带引号**的形式：先按引号切成 token 再还原转义，不能拿 `" b/"` 去切整行 ——
    那样切出来的是一坨带引号的残片，认不出章节就等于"看着挡住了，其实是没读到"。
    """

    head = line[len(_GIT_DIFF_HEADER) :].strip()
    paths: list[str] = []
    index = 0
    while index < len(head):
        while index < len(head) and head[index] == " ":
            index += 1
        if index >= len(head):
            break
        if head[index] == '"':
            closing = head.find('"', index + 1)
            if closing == -1:
                break
            body = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), head[index + 1 : closing])
            paths.append(body.encode("latin-1", "ignore").decode("utf-8", "replace"))
            index = closing + 1
            continue
        space = head.find(" ", index)
        if space == -1:
            space = len(head)
        paths.append(head[index:space])
        index = space
    cleaned: list[str] = []
    for raw in paths:
        relative = raw.replace("\\", "/")
        for prefix in ("a/", "b/", "./"):
            relative = relative.removeprefix(prefix)
        if relative:
            cleaned.append(relative)
    return tuple(cleaned)


def _chapter_id_for_git_path(ctx: AgentToolContext, relative: str) -> str | None:
    """git 的路径按仓库根算，章节登记的路径按 notes 根算 —— 两处都认一次。"""

    for base in (_workspace_root(ctx), Path(ctx.notes_root)):
        chapter = _chapter_for_note(ctx, base / relative)
        if chapter:
            return str(chapter["id"])
    return None


def _filter_git_diff_by_scope(
    ctx: AgentToolContext, active: Mapping[str, Any], stdout: str
) -> tuple[str, list[dict[str, Any]], int]:
    """`git diff` 是同一段正文的第三条入口：按文件分块，每块问一次"这是哪一章、这一趟读不读得到"。

    读不到的那一章整块换掉 —— 差分里那几行 `+`/`-` 就是正文本身，只留 `withheld` 的身份与理由。
    认不出章节的文件原样留着：这一层不猜内容。
    """

    if not active["filtered"] or not stdout:
        return stdout, [], 0
    blocks: list[tuple[list[str], str | None]] = []
    preamble: list[str] = []
    for line in stdout.splitlines(keepends=True):
        if line.startswith(_GIT_DIFF_HEADER):
            chapter_id = next(
                (
                    found
                    for found in (_chapter_id_for_git_path(ctx, item) for item in _git_header_paths(line))
                    if found
                ),
                None,
            )
            blocks.append(([line], chapter_id))
        elif blocks:
            blocks[-1][0].append(line)
        else:
            preamble.append(line)
    kept: list[str] = list(preamble)
    withheld: list[dict[str, Any]] = []
    hidden = _hidden_project_text_paths(ctx)
    hidden_blocks = 0
    root = _workspace_root(ctx)
    for lines, chapter_id in blocks:
        blocked = None if chapter_id is None else _record_verdict(ctx, active, "chapter", chapter_id)
        if blocked is not None:
            withheld.append(blocked)
            continue
        # 认不出章节不等于不用管：项目技能与规则文档的原文就写在差分里（DEC-005 把这两族都排除了）。
        # 块级丢弃发生在 `kept` 组装时，所以被挡那些不会占掉输出窗口。
        if hidden and any(
            _inside_hidden_path(root / item, hidden) for item in _git_header_paths(lines[0])
        ):
            hidden_blocks += 1
            continue
        kept.extend(lines)
    return "".join(kept), _unique_withheld(withheld), hidden_blocks


def _git_status_paths(line: str) -> tuple[str, ...]:
    """`git status --short` 的一行 → 它点到的相对路径（`## main` 那种分支行没有路径）。

    porcelain 的形状是 `XY <路径>`；重命名写成 `旧 -> 新`；非 ASCII 路径 git 默认加引号并
    把字节写成八进制转义 —— 不解开就认不出章节，"看着是挡下了"其实是没读到（片 7 同一格错法）。
    """

    body = line.rstrip("\n")
    if not body.strip() or body.startswith("## "):
        return ()
    tail = body[3:] if len(body) > 3 else ""
    found: list[str] = []
    for token in tail.split(" -> "):
        clean = token.strip()
        if clean.startswith('"'):
            closing = clean.rfind('"')
            if closing > 0:
                clean = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), clean[1:closing])
                clean = clean.encode("latin-1", "ignore").decode("utf-8", "replace")
        clean = clean.replace("\\", "/")
        if clean:
            found.append(clean)
    return tuple(found)


def _filter_git_status_by_scope(
    ctx: AgentToolContext, active: Mapping[str, Any], stdout: str
) -> tuple[str, list[dict[str, Any]]]:
    """状态面回的是**文件名**：`M 章节/0002.md` 说的是"有这一章，而且改了"。

    与 `git diff` 同一个 owner 认章节：读不到的那一章整行不给，只留 `withheld` 的身份与理由。
    认不出章节的行原样留着 —— 文件名本身算不算披露是 OPEN-019 那句待裁，这一层不替作者定。
    """

    if not active["filtered"] or not stdout:
        return stdout, []
    kept: list[str] = []
    withheld: list[dict[str, Any]] = []
    for line in stdout.splitlines(keepends=True):
        chapter_id = next(
            (
                found
                for found in (_chapter_id_for_git_path(ctx, item) for item in _git_status_paths(line))
                if found
            ),
            None,
        )
        blocked = None if chapter_id is None else _record_verdict(ctx, active, "chapter", chapter_id)
        if blocked is None:
            kept.append(line)
        else:
            withheld.append(blocked)
    return "".join(kept), _unique_withheld(withheld)


async def _git_status(ctx: AgentToolContext, args: GitStatusArgs) -> dict[str, Any]:
    root = _workspace_root(ctx)
    _, display = _workspace_path(ctx, args.path, must_exist=True, directory=True)
    git = shutil.which("git")
    if not git:
        return _git_unavailable(ctx, display_path=display, stderr="git is not available on this host")
    probe = await _execute_process(
        [git, "-C", str(root), "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        timeout_seconds=5,
        max_output_chars=1_000,
        env=_safe_process_environment(root),
    )
    if probe["exit_code"] != 0:
        return _git_unavailable(ctx, display_path=display, stderr=probe["stderr"], stdout=probe["stdout"])
    command = [git, "-C", str(root), "status", "--short", "--branch"]
    if display != ".":
        command.extend(["--", display])
    result = await _execute_process(
        command,
        cwd=root,
        timeout_seconds=10,
        max_output_chars=args.max_output_chars,
        env=_safe_process_environment(root),
    )
    # 状态面此前一格判定都没跑：它回的是文件名，而"有这一章、还改了"本身就是那一章的消息
    active = _tool_scope(ctx)
    stdout, withheld = _filter_git_status_by_scope(ctx, active, str(result.get("stdout") or ""))
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display,
        "available": True,
        **result,
        "stdout": stdout,
        "scope": active,
        "withheld": withheld,
    }


async def _git_diff(ctx: AgentToolContext, args: GitDiffArgs) -> dict[str, Any]:
    root = _workspace_root(ctx)
    _, display = _workspace_path(ctx, args.path, must_exist=True, directory=True)
    git = shutil.which("git")
    if not git:
        return _git_unavailable(ctx, display_path=display, stderr="git is not available on this host")
    probe = await _execute_process(
        [git, "-C", str(root), "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        timeout_seconds=5,
        max_output_chars=1_000,
        env=_safe_process_environment(root),
    )
    if probe["exit_code"] != 0:
        return _git_unavailable(ctx, display_path=display, stderr=probe["stderr"], stdout=probe["stdout"])
    command = [git, "-C", str(root), "diff", "--no-ext-diff"]
    if args.cached:
        command.append("--cached")
    if display != ".":
        command.extend(["--", display])
    result = await _execute_process(
        command,
        cwd=root,
        timeout_seconds=10,
        max_output_chars=args.max_output_chars,
        env=_safe_process_environment(root),
    )
    active = _tool_scope(ctx)
    stdout, withheld, hidden_blocks = _filter_git_diff_by_scope(
        ctx, active, str(result.get("stdout") or "")
    )
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display,
        "cached": args.cached,
        "available": True,
        **{**result, "stdout": stdout},
        "scope": active,
        # 差分里换掉的是整段稿子：少一块就得说得出是哪一章挡下的
        "withheld": withheld,
        # 判不动的那两族（技能、规则文档）不报名字，只报裁掉几块
        "excluded": {"project_text_blocks": hidden_blocks},
    }


async def _search_story(ctx: AgentToolContext, args: SearchStoryArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    allowed, withheld = _scope_window(
        args.limit,
        lambda offset, size: ctx.store.search_story(args.query, limit=size, offset=offset),
        lambda page: _scope_partition(
            ctx,
            active,
            [(str(row.get("type") or ""), str(row.get("id") or ""), row) for row in page],
        ),
    )
    return {
        "project_id": ctx.project_id,
        "query": args.query,
        "scope": active,
        "results": allowed,
        # 空列表与"有但不许给你"是两件事：前者会让模型结论"故事里没有这把钥匙"
        "withheld": withheld,
    }


async def _get_story_project(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    project = ctx.store.get_project(create_if_missing=False)
    if not _project_skill_material_hidden(ctx):
        return {"project_id": ctx.project_id, "project": project}
    # OPEN-028 裁成 B（`#DEV-20260927-033`）：项目行自己写的自由文本判不动 ⇒ 按 DEC-005 默认排除。
    # 只裁这一格自由文本：项目身份与结构化那几格照给，否则"没有基调"会被读成"没有这本书"。
    # 计数只在**真裁掉了字**时才报 1：空描述本来就没东西可挡，报数就成了虚报缺口。
    withheld_text = str(project.get("description") or "").strip()
    safe = dict(project)
    safe["description"] = ""
    return {
        "project_id": ctx.project_id,
        "project": safe,
        "excluded": {"project_description": int(bool(withheld_text))},
        "scope": _tool_scope(ctx),
    }


async def _get_story_rules(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    documents = read_story_rule_documents(ctx.notes_root, ctx.project_id)
    if not _project_skill_material_hidden(ctx):
        return documents
    hidden = _hidden_project_text_paths(ctx)
    workspace = _workspace_root(ctx)
    withheld = [
        module
        for module, document in documents["documents"].items()
        if document.get("exists")
        and _inside_hidden_path(workspace / str(document.get("path") or ""), hidden)
    ]
    # 不留四行空壳：那会被读成"作者还没写规则"。报"这一趟裁掉了 N 份"，不报名字（DEC-003③/DEC-005）
    return {
        "project_id": documents["project_id"],
        "format_version": documents["format_version"],
        "documents": {},
        "summary": {},
        "excluded": {"rule_documents": len(withheld)},
        "scope": _tool_scope(ctx),
    }


def _judgeable(store: StoryStateStore, records: Any) -> list[tuple[str, str]]:
    """只把"确实属于本项目的记录"交给范围判定（规则在存储层那一处）。"""

    return store.judgeable_records(records)


def _unique_withheld(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一条被挡的记录只报一次。

    一条记录往往被一份回包提到好几处（`path`、`graph_evidence`、嵌套格子里的 id），
    逐处报就成了"挡了十条"，而实际只有四条 —— 模型读到的数目与真实缺口不符，还白占包的空间。
    """

    seen: set[tuple[str, str]] = set()
    unique: list[dict[str, Any]] = []
    for row in rows:
        key = (str(row.get("record_type") or ""), str(row.get("record_id") or ""))
        if key in seen:
            continue
        seen.add(key)
        unique.append(row)
    return unique


SCOPE_AUDIT_KEY = "scope_audit"
# 单条直查不得充当“记录是否存在”的探针。POV 下若记录被范围挡住或确实不存在，模型侧使用同一回包；
# 精确 withheld 身份仍走上面的作者审计出口。
_DIRECT_SCOPE_LOOKUP_NOT_FOUND = {
    "read_chapter": "chapter not found",
    "analyze_chapter_semantics": "chapter not found",
    "get_story_entity": "entity not found",
    "get_story_fact": "fact not found",
    "get_story_relationship": "relationship not found",
    "get_story_thread": "thread not found",
    "find_story_semantic_references": "entity not found",
    "get_story_narrative_run": "invalid_payload: narrative run not found",
}
_DIRECT_SCOPE_LOOKUP_UNAVAILABLE = {
    "available": False,
    "message": "requested material unavailable",
}
# 打包层 `#_omitted` 写上去的身份五格：稳定 id、名字/标题、文件路径、段内位置、内容指纹。
# 身份五格的定义已经下沉到 `#backend/scope_projection.py#SCOPE_ROW_IDENTITY_KEYS`（打包层算投影指纹时用同一份）；
# 这个名字留在原地是因为档案记录按 `backend/agent_tools.py#_SCOPE_ROW_IDENTITY_KEYS` 引用过它。
_SCOPE_ROW_IDENTITY_KEYS = SCOPE_ROW_IDENTITY_KEYS


def _row_is_blocked(row: Mapping[str, Any], blocked_ids: set[str]) -> bool:
    """这一行**自己**就是那条被挡记录吗 —— 只看行自己的身份键。"""

    return bool({str(row.get("id") or ""), str(row.get("record_id") or "")} & blocked_ids)


def _drop_blocked_rows(node: Any, blocked_ids: set[str]) -> Any:
    """把被挡记录**自己那份负载**从模型那一份里摘掉：单格换成 null，列表里整条删掉。

    DEC-003② 那句列的是"名字、标题、路径、稳定 id"，而 `#_read_chapter` 挡下时端出的整行元数据
    （含章标题）与单条 getter 那份 `#_scrub` 行（含稳定 id）都住在 `withheld` **之外**，
    换成聚合碰不到它们。

    这里只认行自己的 `id` / `record_id`：`pov_entity_id` 那一类**引用**是①在处理器里裁的
    （`#_filter_record_id_refs` 抹引用不抹行），在这一层再核一遍会把"允许给出的那一行"整个误删。
    两片各管一形，不互相代劳。
    """

    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        for key, value in node.items():
            if isinstance(value, Mapping):
                out[key] = None if _row_is_blocked(value, blocked_ids) else _drop_blocked_rows(value, blocked_ids)
            elif isinstance(value, list):
                out[key] = _drop_blocked_rows(value, blocked_ids)
            else:
                out[key] = value
        return out
    if isinstance(node, list):
        return [
            _drop_blocked_rows(item, blocked_ids)
            for item in node
            if not (isinstance(item, Mapping) and _row_is_blocked(item, blocked_ids))
        ]
    return node


def scope_lookup_unavailable_for_model(
    ctx: AgentToolContext,
    tool_name: str,
    *,
    result: Any = None,
    error: BaseException | None = None,
) -> dict[str, Any] | None:
    """把 POV 单条直查的“被挡”与“不存在”投影成同一外部状态。

    只处理确实带范围判定的单条 getter。混合结果（例如语义引用中仍有可见引用）继续保留可见部分；
    被挡身份由 `withheld_for_model` 先交给作者侧审计，再用这个投影抹去模型侧的存在性差别。
    """

    missing_message = _DIRECT_SCOPE_LOOKUP_NOT_FOUND.get(tool_name)
    if missing_message is None or not _tool_scope(ctx).get("filtered"):
        return None
    if error is not None:
        return dict(_DIRECT_SCOPE_LOOKUP_UNAVAILABLE) if str(error) == missing_message else None
    if not isinstance(result, Mapping):
        return None
    withheld = result.get("withheld")
    if not isinstance(withheld, list) or not withheld:
        return None
    if tool_name == "find_story_semantic_references" and result.get("references"):
        return None
    return dict(_DIRECT_SCOPE_LOOKUP_UNAVAILABLE)


def _exclude_unjudged_notes(node: Any) -> tuple[Any, list[dict[str, Any]]]:
    """Remove free-text `notes` from a POV model projection while retaining an author audit index.

    DEC-005 makes free-text fields independent of their parent record's verdict: a visible
    relationship does not prove that its notes are visible. Preserve the structured row and
    replace only unjudged note text with an empty value. The exact path, record identity and
    length stay on the author-only audit side.
    """

    audit_rows: list[dict[str, Any]] = []
    collection_types = {
        "relationships": "relationship",
        "facts": "fact",
        "entities": "entity",
        "threads": "thread",
        "events": "event",
        "thread_nodes": "thread_node",
        "chapters": "chapter",
    }

    def visit(value: Any, path: str, parent_type: str = "") -> Any:
        if isinstance(value, Mapping):
            own_type = str(value.get("record_type") or value.get("type") or parent_type or "")
            own_id = str(value.get("id") or value.get("record_id") or "")
            projected: dict[str, Any] = {}
            for key, child in value.items():
                child_path = f"{path}.{key}"
                if key == "notes" and child:
                    encoded = child if isinstance(child, str) else json.dumps(child, ensure_ascii=False, default=str)
                    audit_rows.append(
                        {
                            "path": child_path,
                            "record_id": own_id,
                            "record_type": own_type,
                            "characters": len(encoded),
                        }
                    )
                    projected[key] = "" if isinstance(child, str) else [] if isinstance(child, list) else {}
                    continue
                child_type = collection_types.get(str(key), own_type)
                projected[key] = visit(child, child_path, child_type)
            return projected
        if isinstance(value, list):
            return [visit(child, f"{path}[{index}]", parent_type) for index, child in enumerate(value)]
        if isinstance(value, tuple):
            return tuple(visit(child, f"{path}[{index}]", parent_type) for index, child in enumerate(value))
        return value

    return visit(node, "$"), audit_rows


def withheld_for_model(
    result: Any,
) -> tuple[Any, dict[str, list[dict[str, Any]]] | None]:
    """DEC-003（2026-09-27）：把 `withheld` 的逐条身份从"模型那一份"里摘出来，身份另交一份给作者侧。

    为什么要有一个边界函数：处理器返回的 dict 会被网关整份 `json.dumps` 成一段文本喂给模型
    （`backend/agent_runtime/tools.py#_model_text`）。"模型侧不逐条点名"若写在 50 个处理器里，
    就是第二份实现，而且下一个新增的工具一定会漏 —— 所以只在出口改一次。

    摘的是身份，不是"被挡过"这件事：§4.3 那句"未知不等于已知不存在"要求模型仍然读得到挡了
    几条、哪一类、为什么挡，否则一个空 `withheld` 会被读成"书里没有这一条"（`_unique_withheld`
    那条数过 10 条虚报 4 条的真数，也是同一句要求）。

    带身份的那一份只往返回值外面交，交在网关结果的**顶层键**上（`SCOPE_AUDIT_KEY`）：
    core 的 `#_result_message` 与续跑侧的 `#runner` 都只把 content/details/usage 抄进消息，
    消息才会进历史、才会被下一轮重放给模型，所以这三键之外的那一份进不了模型，
    只进 `tool_execution_end` 事件 —— 那正是"作者侧独立审计"读的地方。

    今天交出去的有两族：`withheld` 那些行（③），以及打包清单里 `omitted_code == "scope"` 的那些行
    （② 的打包面那一半 —— 模型面只保留去重后的类型/理由摘要；完整来源身份和精确数量只留作者审计）。
    """

    if not isinstance(result, Mapping):
        return result, None
    safe = dict(result)
    audit: dict[str, list[dict[str, Any]]] = {}

    rows = result.get("withheld")
    if isinstance(rows, list) and rows:
        safe["withheld"] = _withheld_aggregate(rows)
        audit["withheld"] = rows
        blocked_ids = {str(row.get("record_id") or "") for row in rows} - {""}
        if blocked_ids:
            # ②：被挡记录**自己那份负载**（章标题、scrub 行的稳定 id）住在 withheld 之外，聚合盖不到它。
            safe = _drop_blocked_rows(safe, blocked_ids)

    scope = result.get("scope")
    prose_rows: list[dict[str, Any]] = []
    if isinstance(scope, Mapping) and bool(scope.get("filtered")):
        safe, prose_rows = _exclude_unjudged_notes(safe)
        if prose_rows:
            audit["unjudged_prose"] = prose_rows
            safe["excluded"] = {"trimmed_by_scope": True}

    manifest = result.get("manifest")
    if isinstance(manifest, list):
        trimmed, scope_rows = _trim_scope_manifest_rows(manifest)
        if scope_rows:
            safe["manifest"] = trimmed
            audit["omitted_scope"] = scope_rows
            # 同一个被挡的 `source_id` 往往还被这份回包用别的方式端了一遍（实测：`sources` 里那一行
            # 只把 `excerpt` 留空，名字与稳定 id 原样带着）。认"哪些算被挡"仍然只问打包层自己的标记，
            # 不在边界重跑判定。
            blocked_refs = {str(row.get("source_id") or "") for row in scope_rows} - {""}
            if blocked_refs:
                safe = _strip_source_identities(safe, blocked_refs)

    # DEC-004（`#DEV-20260927-033` 的澄清）：处理器们报的那些**真实条数**
    # （`project_skill_entries` / `project_text_files` / `project_text_chunks` / `project_text_blocks` /
    # `rule_documents` / `working_memory` …）不能进模型那一份 —— 数目本身就是隐藏材料的量，
    # 多裁一份就多一个数。模型只知"这一趟按视角裁过"，作者审计保留真数。
    excluded = result.get("excluded")
    if isinstance(excluded, Mapping) and excluded:
        audit["excluded"] = dict(excluded)
        if any(int(value or 0) for value in excluded.values() if isinstance(value, int)):
            safe["excluded"] = {"trimmed_by_scope": True}
        elif not prose_rows:
            safe.pop("excluded", None)

    # DEC-004 同一句的另一半：打包层那两个标量也等于把隐藏数量说给模型听。
    # 模型侧换成的不是"少了几条"而是一个**不随隐藏材料增减变化**的布尔；作者侧那份 payload 一字不动。
    budget = result.get("budget")
    if isinstance(budget, Mapping) and any(key in budget for key in HIDDEN_BUDGET_SCALAR_KEYS):
        audit["budget_hidden"] = {key: budget[key] for key in HIDDEN_BUDGET_SCALAR_KEYS if key in budget}
        visible_budget = {key: value for key, value in budget.items() if key not in HIDDEN_BUDGET_SCALAR_KEYS}
        scope = result.get("scope")
        visible_budget["scope_limited"] = (
            bool(scope.get("filtered")) if isinstance(scope, Mapping) else True
        )
        safe["budget"] = visible_budget

    if not audit:
        return result, None
    return safe, audit


def _withheld_aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """逐条点名 → 「有东西按你的视角被挡、挡的是哪一类、为什么」：身份与**精确条数**都不留。

    DEC-003③/§4.3 要的是"空结果不许被读成『书里没有』"—— 这句由 `scope_limited` 说；
    DEC-004 要的是"不许把随隐藏材料增减的精确条数留在模型面"—— 所以这里**不报 `count`**
    （两句原来互相矛盾，按 `DEC-011` 裁成这一读法）。精确计数与身份都只在 `scope_audit` 那一侧，
    由 `tests/test_agent_tool_scope.py` 里紧跟着的那条断言看着，不许回流到模型面。
    分组仍按 `(类型, 理由, 认知状态, 是否覆盖缺口)`：同型的多条被挡材料折叠成一项，
    模型读到的是"哪一类、为什么"，不是"几条"。
    """

    grouped: dict[tuple[str, str, str, bool], int] = {}
    for row in rows:
        key = (
            str(row.get("record_type") or ""),
            str(row.get("reason") or ""),
            str(row.get("epistemic") or ""),
            bool(row.get("coverage_gap")),
        )
        grouped[key] = grouped.get(key, 0) + 1
    return {
        "scope_limited": True,
        "kinds": [
            {"record_type": t, "reason": r, "epistemic": e, "coverage_gap": g}
            for (t, r, e, g) in sorted(grouped)
        ],
    }


def _trim_scope_manifest_rows(rows: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    """打包清单里"被范围挡下"的那些行：理由与类型留着，身份那几格摘掉（DEC-003② 打包面）。

    认行**只按打包层自己那个 `omitted_code == "scope"` 标记**，不在这里重跑一遍判定 ——
    范围口径只有一处 owner（`StoryStateStore.record_scope`），在这儿再判一次就是第二份实现。
    摘的五格是 `#_omitted` 自己写上去的：`source_id`（`entity:ent_…` 这种"类型:稳定 id"）、
    `label`（人物记录就是人名、章节记录就是章标题）、`path`、`locator`、`content_fingerprint`。
    """

    return trim_scope_rows(rows)


def _strip_source_identities(node: Any, blocked_refs: set[str]) -> Any:
    """凡是**自己写着**某个已标记被挡的 `source_id` 的行，把身份那几格摘掉（其余键原样）。

    与 `#_drop_blocked_rows` 同一条口径：只认行自己的身份键（那里是 `id`/`record_id`，这里是
    `source_id`），不去猜别处的引用；引用那一半在处理器里已经裁过（`#_filter_record_id_refs`）。
    整行留着而不是删掉，是因为这一份清单说的是"这一趟有哪些格子" —— 删了就把缺口也一起抹了。

    **为什么按 `source_id` 等值匹配、不按 `path`/`label` 的值横扫**（实测出来的）：同一份被挡载体上
    还挂着作者亲手交进来的那一格（`selection:` 选段，`path` 与被挡那条 note 相同）。
    按值横扫会把那一格的身份也摘掉 —— 而它不是"别人家的身份"，是作者这一趟主动给的，
    挡它就等于悄悄改掉作者看得见的那份选段。
    """

    if isinstance(node, Mapping):
        row = {key: _strip_source_identities(value, blocked_refs) for key, value in node.items()}
        if str(row.get("source_id") or "") in blocked_refs:
            return {key: value for key, value in row.items() if key not in _SCOPE_ROW_IDENTITY_KEYS}
        return row
    if isinstance(node, list):
        return [_strip_source_identities(item, blocked_refs) for item in node]
    return node


def _bare_record_types(ctx: AgentToolContext, rows: list[Any]) -> dict[str, str] | None:
    """这一批行里那些**只有 `id`、没有 `type`** 的，去存储层问一次它是哪一类记录。

    问而不是猜：id 前缀是实现细节，写进判定就会跟着实现漂。
    只在真遇到这种形状时才查（图、章节列表那些行自己写着类型，不需要这一趟）。
    嵌套在更深层的列表由 `_scope_filter_tree` 自己 recursed 下来，各拿各的索引。
    """

    bare = {
        str(row.get("id") or row.get("record_id") or "").strip()
        for row in rows
        if isinstance(row, Mapping)
        and not str(row.get("type") or row.get("record_type") or "").strip()
    } - {""}
    return ctx.store.record_types_for_ids(sorted(bare)) if bare else None


def _scope_filter_list(
    ctx: AgentToolContext, active: Mapping[str, Any], rows: list[Any]
) -> tuple[list[Any], list[dict[str, Any]]]:
    """一份任意形状的列表，按"这一格端了哪条记录"逐格过范围判定。

    RAG 那类回包的条目形状不止一种（笔记块、结构化记录、图结果），逐格取身份比
    按 key 猜形状可靠：以后多一种条目也不需要有人记得回来改这里。

    与 `_scope_partition` 同一句口径：作者档也要问，只是那一支的判定只挡 `visibility`（DEC-007）。
    """

    note_index = (
        _note_chapter_index(ctx.store)
        # 只有真的带着"文件形状"的条目才值得去查一次章节表（图与实体列表不需要）
        if any(
            isinstance(row, Mapping)
            and ("path" in row or "note_path" in row or str(row.get("id") or "").startswith("note:"))
            for row in rows
        )
        else None
    )
    bare_types = _bare_record_types(ctx, rows)
    per_row = [_records_inside(row, note_index, bare_types) for row in rows]
    universe = _judgeable(
        ctx.store, list(dict.fromkeys(record for records in per_row for record in records))
    )
    if not universe:
        return rows, []
    verdicts = ctx.store.filter_records_for_scope(
        universe,
        viewer_entity_id=active["viewer_entity_id"] or None,
        at_position_id=active["story_position_id"] or None,
        reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
    )
    blocked = {
        (str(row["record_type"]), str(row["record_id"])): row for row in verdicts["excluded"]
    }
    allowed = {
        (str(row["record_type"]), str(row["record_id"])): row for row in verdicts["allowed"]
    }
    kept: list[Any] = []
    withheld: list[dict[str, Any]] = []
    for row, records in zip(rows, per_row):
        hits = [blocked[key] for key in records if key in blocked]
        if not hits:
            if (
                active["filtered"]
                and isinstance(row, Mapping)
                and str(row.get("type") or row.get("record_type") or "")
                in COGNITION_BEARING_RECORD_TYPES
            ):
                record_type = str(row.get("type") or row.get("record_type") or "")
                record_id = str(row.get("id") or row.get("record_id") or "")
                verdict = allowed.get((record_type, record_id))
                if verdict is not None:
                    projected = project_cognitive_record(
                        row,
                        verdict,
                        record_type=record_type,
                        record_id=record_id,
                        canonical_text=_canonical_record_text(record_type, row),
                    )
                    if projected is None:
                        withheld.append(
                            {
                                **_withheld_record(active, verdict),
                                "reason": "该视角没有可发送的人物信念投影",
                            }
                        )
                    else:
                        # Keep free-text notes only until the model boundary. The gateway
                        # removes them from the provider payload and records the author-only
                        # path/length audit; dropping them here would erase that evidence.
                        if "notes" in row:
                            projected["notes"] = row["notes"]
                        kept.append(projected)
                else:
                    kept.append(row)
            else:
                kept.append(row)
            continue
        for verdict in hits:
            withheld.append(_withheld_record(active, verdict))
    return kept, _unique_withheld(withheld)


# 写着**一串笔记路径**的格子：交付物把整份章节文件名清单留在自己行里
# （`preflight.chapter_order`、`manifest.chapter_order`，以及差分行的 `chapter_order_json` 列）。
# 路径说的是"书里有这么一章" —— 树过滤器只裁"列表里的行"，一串字符串它原样留着，
# 2026-09-27 由清单表新加的"被挡记录的路径整条回来"那把尺子量到。
_NOTE_PATH_LIST_KEYS = frozenset({"chapter_order"})


def _filter_note_path_list(
    ctx: AgentToolContext, active: Mapping[str, Any], items: list[Any]
) -> tuple[list[Any], list[dict[str, Any]]]:
    """一串笔记路径也过同一道闸：被挡那一章的那一条整条抹掉，只留 `withheld` 的身份与理由。"""

    if not items or not all(isinstance(item, str) for item in items):
        return items, []
    index = _note_chapter_index(ctx.store)
    kept: list[Any] = []
    withheld: list[dict[str, Any]] = []
    for item in items:
        chapter_id = index.get(item.strip().replace("\\", "/"))
        blocked = None if chapter_id is None else _record_verdict(ctx, active, "chapter", str(chapter_id))
        if blocked is None:
            kept.append(item)
        else:
            withheld.append(blocked)
    return kept, _unique_withheld(withheld)


# DEC-003（2026-09-27，`docs/DEVELOPMENT.md#DEV-20260927-026`）把下面这一层从"按几个键名裁"
# 改成**通用**：回包里任何一段字符串，只要它确实是本项目一条可判记录的 id —— 无论是**一格列表**
# （`participant_entity_ids`、`included_chapter_ids`、`manifest.chapters`）还是**字典的键**
# （`manifest.revisions` = `{章id: 修订号id}`）—— 被挡就整格不给，不留"键名没在表里所以不裁"的免检。
# 片 24 / 片 27 那两份键名白名单（`_RECORD_ID_LIST_KEYS` / `_RECORD_ID_MAP_KEYS`）就此作废。
# 值本身是一个 id 的那种格（`chapter_id`、`entity_id`…）不在这里处理：那由 `_records_inside`
# 那一处按整行判，同一条判据不留两处 owner。一串**笔记路径**也不同路：路径不是 id，
# 它靠 `chapter_id_by_note_path` 换身份（`_NOTE_PATH_LIST_KEYS`）。


def _looks_like_record_id(value: str) -> bool:
    """这一串**有没有必要去问存储层**——它不是判定，只是问之前的粗筛。

    类型仍然只由 `StoryStateStore.record_types_for_ids` 回答：前缀与长度都是实现细节，
    这里用它们只为省掉"把整段中文标题也塞进 SQL 的 IN 列表"。
    """

    text = value.strip()
    return len(text) >= 8 and "_" in text and " " not in text


def _record_id_types(
    ctx: AgentToolContext, candidates: Iterable[str], cache: dict[str, str]
) -> dict[str, str]:
    """这些字符串里哪些是本项目的可判记录、是哪一类（一份缓存走完整棵树，不逐格问库）。"""

    missing = [item for item in {str(value).strip() for value in candidates} if item and item not in cache]
    if missing:
        found = ctx.store.record_types_for_ids(missing)
        for item in missing:
            cache[item] = str(found.get(item) or "")
    return cache


def _filter_record_id_refs(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    key: Any,
    value: Any,
    cache: dict[str, str],
) -> tuple[bool, Any, list[dict[str, Any]]]:
    """这一格（键或列表）里躺着记录 id 吗？被挡的那些整格抹掉，并回留痕。

    返回 `(接管了吗, 新值, 留痕)`：不接管就交回原格让递归继续处理。
    """

    if isinstance(value, Mapping):
        candidates = [str(item) for item in value if _looks_like_record_id(str(item))]
        if not candidates:
            return False, value, []
        types = _record_id_types(ctx, candidates, cache)
        kept: dict[Any, Any] = {}
        withheld: list[dict[str, Any]] = []
        for item_key, item_value in value.items():
            text = str(item_key).strip()
            record_type = str(types.get(text) or "")
            blocked = None if not record_type else _record_verdict(ctx, active, record_type, text)
            if blocked is None:
                kept[item_key] = item_value  # 问不到类型（复合键、别的项目的 id）= 判不动，原样留着
            else:
                withheld.append(blocked)
        return withheld, kept, _unique_withheld(withheld)
    if isinstance(value, (list, tuple)) and value and all(isinstance(item, str) for item in value):
        candidates = [item for item in value if _looks_like_record_id(item)]
        if not candidates:
            return False, value, []
        types = _record_id_types(ctx, candidates, cache)
        kept_items: list[Any] = []
        withheld: list[dict[str, Any]] = []
        for item in value:
            text = item.strip()
            record_type = str(types.get(text) or "")
            blocked = None if not record_type else _record_verdict(ctx, active, record_type, text)
            if blocked is None:
                kept_items.append(item)  # 判不动的原样留着：复合 id 与别的项目的 id 不是"被挡"
            else:
                withheld.append(blocked)
        return withheld, kept_items, _unique_withheld(withheld)
    return False, value, []


def _scope_filter_tree(
    ctx: AgentToolContext,
    active: Mapping[str, Any],
    node: Any,
    cache: dict[str, str] | None = None,
    *,
    judge_rows: bool = True,
) -> tuple[Any, list[dict[str, Any]]]:
    """递归过滤：只裁"整格里带着被挡记录"的那几条，结构本身不动。

    `judge_rows=False` 只用于"这一批行**刚刚**按各自的身份判过一遍"的那一侧（`_scope_partition`）：
    那里再走一遍按行判会把行内引用的记录重新判一次（实测一次清单调用多判 5~10 条），
    而要裁的只是**引用形状**（列表元素与字典的键），不是整行。
    """

    ids = cache if cache is not None else {}

    if isinstance(node, list):
        rows_are_mappings = all(isinstance(item, Mapping) for item in node) if node else False
        kept_items, withheld = (
            _scope_filter_list(ctx, active, node) if rows_are_mappings and judge_rows else (list(node), [])
        )
        nested: list[Any] = []
        for item in kept_items:
            cleaned, inner = _scope_filter_tree(ctx, active, item, ids, judge_rows=judge_rows)
            nested.append(cleaned)
            withheld.extend(inner)
        return nested, _unique_withheld(withheld)
    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        inner_withheld: list[dict[str, Any]] = []
        # 先问"这一格的**键**是不是记录 id"——键不是值，逐格递归看不见它
        taken, kept_map, map_withheld = _filter_record_id_refs(ctx, active, node, node, ids)
        if taken:
            out.update(kept_map)
            inner_withheld.extend(map_withheld)
            node = {k: v for k, v in node.items() if k in kept_map}
        for key, value in node.items():
            if key in _NOTE_PATH_LIST_KEYS and isinstance(value, list):
                kept_paths, inner = _filter_note_path_list(ctx, active, value)
                out[key] = kept_paths
                inner_withheld.extend(inner)
                continue
            taken, kept_value, inner = _filter_record_id_refs(ctx, active, key, value, ids)
            if taken:
                out[key] = kept_value
                inner_withheld.extend(inner)
                continue
            cleaned, inner = _scope_filter_tree(ctx, active, value, ids, judge_rows=judge_rows)
            out[key] = cleaned
            inner_withheld.extend(inner)
        return out, _unique_withheld(inner_withheld)
    return node, []


_DIFF_RECORD_TYPES = {
    # 差分回包里的集合名 → 范围判定认识的记录类型（按"这一行就是某条记录"裁）。
    # 其余集合（audits / findings / jobs / card_sets / narrative_runs / setting_candidates …）
    # 不对应任何可判记录，但不因此免检：那一份份**行里写着**它活在哪一章（含装在字符串列里的
    # `payload_json`，2026-09-27 实测），由下面按内容判的那两遍裁。判不动的原样留着，
    # 这件事由 `tests/test_tool_scope_inventory.py` 那张表点名（OPEN-020），不装作已过。
    "entities": "entity",
    "facts": "fact",
    "relationships": "relationship",
    "relationship_episodes": "relationship_episode",
    "events": "event",
    "threads": "thread",
    "thread_nodes": "thread_node",
    "chapters": "chapter",
}

# 这两族不是"这一行就是某条记录"，而是"**关于**某条记录的注解"：行的 `id` 是注解自己的，
# 被注解的那条写在 `record_type` + `record_id` 里。2026-09-27 片 26 由清单表新加的事件量到：
# `diff.events` 那道闸把被挡事件整行裁了，`diff.cognitions.added[0].record_id` 却还指着它，
# 连注解正文（"他亲耳听过一次"）一起端出去 —— 上一本的映射按行 id 判，对这两族压根不成立。
_DIFF_ANNOTATION_COLLECTIONS = ("cognitions", "disclosures")


def _audit_chapter_map(ctx: AgentToolContext, audit_ids: list[Any]) -> dict[str, str]:
    """发现行只写着"属于哪次审计"：这一跳把它绑回那一章，才谈得上按同一道闸裁。

    审计被删掉的（引用悬空）给一个空串 —— 判不动的原样留着，不假装挡过了。
    """

    service = ReviewService(ctx.store, notes_root=ctx.notes_root)
    mapping: dict[str, str] = {}
    for audit_id in sorted({str(item or "").strip() for item in audit_ids} - {""}):
        audit = service.get_audit(audit_id)
        mapping[audit_id] = str((audit or {}).get("chapter_id") or "")
    return mapping


def _filter_embedded_json(
    ctx: AgentToolContext, active: Mapping[str, Any], node: Any
) -> tuple[Any, list[dict[str, Any]]]:
    """差分行里有些格是**别人回包的字符串**：交付物的 `preflight_json` 把整行章节记录写在里面。

    通用树过滤器只走 Mapping/list，字符串里的正文它看不见 —— 2026-09-26 实测到
    `diff_story_commit` 就是这样把未披露章的标题与 `note_path` 整行端出去的（DEV-20260926-032）。
    这一层把"看着是 JSON 的字符串"解开来按同一道闸过一遍，只有真挡下东西时才重新序列化，
    没挡下就不动那一格的字节。
    """

    if isinstance(node, str):
        if node.lstrip()[:1] not in ("{", "["):
            return node, []
        try:
            parsed = json.loads(node)
        except ValueError:
            return node, []
        if not isinstance(parsed, (Mapping, list)):
            return node, []
        inner_cleaned, _inner_withheld = _filter_embedded_json(ctx, active, parsed)
        filtered, withheld = _scope_filter_tree(ctx, active, inner_cleaned)
        if not withheld:
            return node, []
        return json.dumps(filtered, ensure_ascii=False, default=str, separators=(",", ":")), withheld
    if isinstance(node, Mapping):
        out: dict[str, Any] = {}
        found: list[dict[str, Any]] = []
        for key, value in node.items():
            if key.removesuffix("_json") in _NOTE_PATH_LIST_KEYS and isinstance(value, str):
                # 差分行里那一列 `chapter_order_json` 装的就是那串文件名：解开、裁、只在真挡下时重新序列化
                parsed_paths = _embedded_json(value)
                if isinstance(parsed_paths, list):
                    kept_paths, inner = _filter_note_path_list(ctx, active, parsed_paths)
                    if not inner:
                        out[key] = value  # 没挡下就不动那一格的字节
                        continue
                    out[key] = json.dumps(kept_paths, ensure_ascii=False, separators=(",", ":"))
                    found.extend(inner)
                    continue
            cleaned, inner = _filter_embedded_json(ctx, active, value)
            out[key] = cleaned
            found.extend(inner)
        return out, found
    if isinstance(node, list):
        items: list[Any] = []
        found_items: list[dict[str, Any]] = []
        for item in node:
            cleaned, inner = _filter_embedded_json(ctx, active, item)
            items.append(cleaned)
            found_items.extend(inner)
        return items, found_items
    return node, []


def _scope_filter_diff(
    ctx: AgentToolContext, active: Mapping[str, Any], diff: dict[str, Any]
) -> list[dict[str, Any]]:
    """历史差分读的就是那些记录本身：被挡的那条，改前与改后一起丢，只留身份与理由。"""

    withheld: list[dict[str, Any]] = []
    for collection, record_type in _DIFF_RECORD_TYPES.items():
        block = diff.get(collection)
        if not isinstance(block, dict):
            continue
        for key in ("added", "removed", "changed"):
            rows = block.get(key)
            if not isinstance(rows, list):
                continue
            kept, blocked = _scope_partition(
                ctx,
                active,
                [
                    (record_type, str(row.get("id") or ""), row)
                    for row in rows
                    if isinstance(row, Mapping)
                ],
            )
            block[key] = kept
            withheld.extend(blocked)
    for collection in _DIFF_ANNOTATION_COLLECTIONS:
        # 注解行跟着**被注解的那条记录**走：判定问的是 `record_type` + `record_id`，
        # 不是行自己的 id —— 那会判成"有一条认知/披露记录"，而它永远不在可判类型里。
        block = diff.get(collection)
        if not isinstance(block, dict):
            continue
        for key in ("added", "removed", "changed"):
            rows = block.get(key)
            if not isinstance(rows, list):
                continue
            kept, blocked = _scope_partition(
                ctx,
                active,
                [
                    (str(row.get("record_type") or ""), str(row.get("record_id") or ""), row)
                    for row in rows
                    if isinstance(row, Mapping)
                ],
            )
            block[key] = kept
            withheld.extend(blocked)
    findings_block = diff.get("findings")
    if isinstance(findings_block, dict):
        # 发现行既没有记录身份也没有 `chapter_id`，只写着"属于哪次审计"——
        # 2026-09-26 实测到它的 `message` 里带着未披露章的标题，而两把尺子都指不到那一格
        for key in ("added", "removed", "changed"):
            rows = findings_block.get(key)
            if not isinstance(rows, list):
                continue
            chapter_of = _audit_chapter_map(
                ctx, [row.get("audit_id") for row in rows if isinstance(row, Mapping)]
            )
            kept, blocked = _scope_partition(
                ctx,
                active,
                [
                    ("chapter", chapter_of.get(str(row.get("audit_id") or ""), ""), row)
                    for row in rows
                    if isinstance(row, Mapping)
                ],
            )
            findings_block[key] = kept
            withheld.extend(blocked)
    for block in diff.values():
        # 记录类型认不出的那些集合（`delivery_artifacts` / `audits` 等）不因此免检：
        # 它们可能把可判记录的整行塞在字符串格子里（上面那道够不到），
        # 也可能像审计那样嵌着一份**全项目**的记录快照（下面这一遍走进去裁）
        if not isinstance(block, dict):
            continue
        for key in ("added", "removed", "changed"):
            rows = block.get(key)
            if not isinstance(rows, list):
                continue
            cleaned_rows: list[Any] = []
            for row in rows:
                cleaned, inner = _filter_embedded_json(ctx, active, row)
                cleaned_rows.append(cleaned)
                withheld.extend(inner)
            block[key] = cleaned_rows
    filtered, inner = _scope_filter_tree(ctx, active, diff)
    diff.clear()
    diff.update(filtered)
    withheld.extend(inner)
    return _unique_withheld(withheld)


async def _search_story_context(ctx: AgentToolContext, args: SearchStoryContextArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    result = retrieve_story_context(
        ctx.notes_root,
        ctx.store,
        args.query,
        limit=args.limit,
        include_story_data=args.include_story_data,
        # 语料层排除，不是拿到之后丢掉：被挡的那几块原本会占掉 `limit` 里可给的那一块
        exclude_paths=_hidden_project_text_paths(ctx),
    )
    filtered, withheld = _scope_filter_tree(ctx, active, result)
    filtered["scope"] = active
    # 检索那一档少了几块，也要说"是挡下的"：否则模型会把"没召回"当成"故事里没有"
    filtered["withheld"] = withheld
    return _bounded(filtered, 28_000)


def _memory_gate(
    ctx: AgentToolContext, active: Mapping[str, Any], rows: list[Any]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], int]:
    """按一条记忆**引用的那些记录**判它能不能给本回合看。

    记忆不是正典记录：没有 `visibility`，也没人会给它写认知行，所以能判的只有"它引了什么"。
    判不动的那些（没有引用、或引用全都不可判）自 DEC-005 起**不进模型输入**，
    但仍然单独计数报成 `unjudged_prose` —— 不许让一个空的 `withheld` 被模型或作者读成
    "这一批已按视角核过"，也不许让"没带"被读成"项目里没有"。
    "判不动"的定义与打包层、运行时那两处**同一个口径**：问的是"有没有一条引用是判得出的"，
    不是"引用列表空不空"（工具面此前只看后者，悬空引用那条会被算成已放行 —— 本片按实测统一）。
    """

    if not active["filtered"]:
        return [dict(row) for row in rows if isinstance(row, Mapping)], [], 0
    universe = _judgeable(
        ctx.store,
        [
            record
            for row in rows
            if isinstance(row, Mapping)
            for record in memory_reference_records(row)
        ],
    )
    blocked: set[tuple[str, str]] = set()
    reasons: dict[tuple[str, str], str] = {}
    if universe:
        verdicts = ctx.store.filter_records_for_scope(
            universe,
            viewer_entity_id=active["viewer_entity_id"] or None,
            at_position_id=active["story_position_id"] or None,
            reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
        )
        for row in verdicts["excluded"]:
            key = (str(row["record_type"]), str(row["record_id"]))
            blocked.add(key)
            reasons[key] = str(row.get("reason") or "")
        for row in verdicts["allowed"]:
            key = (str(row["record_type"]), str(row["record_id"]))
            if (
                key[0] in COGNITION_BEARING_RECORD_TYPES
                and str(row.get("epistemic") or "") != "confirmed"
            ):
                blocked.add(key)
                reasons[key] = (
                    "该记忆引用的人物认知与正典不同；记忆正文没有可验证的信念投影，已省略"
                )
    kept: list[dict[str, Any]] = []
    withheld: list[dict[str, Any]] = []
    unjudged = 0
    judgeable_keys = set(universe)
    for row in rows:
        if not isinstance(row, Mapping):
            kept.append(row)
            continue
        item = dict(row)
        references = memory_reference_records(item)
        hits = [record for record in references if record in blocked]
        if hits:
            withheld.append(
                {
                    "record_type": "agent_memory",
                    "record_id": str(item.get("id") or ""),
                    # 只说"引用了不可用的资料"，不把记忆正文、也不把那条被挡记录的名字带出来
                    "reason": "；".join(
                        dict.fromkeys(reasons[key] for key in hits if reasons.get(key))
                    )
                    or "该记忆引用的资料在本回合视角不可用",
                    "epistemic": "unknown",
                    "coverage_gap": False,
                    "viewer_entity_id": active["viewer_entity_id"],
                }
            )
            continue
        if not any(record in judgeable_keys for record in references):
            # DEC-005：判不动 ⇒ 计数之后丢掉（不留行、也不把正文留在回包里）
            unjudged += 1
            continue
        kept.append(item)
    return kept, withheld, unjudged


async def _search_agent_memory(ctx: AgentToolContext, args: SearchAgentMemoryArgs) -> dict[str, Any]:
    """Search the current project's Agent memory without crossing projects."""

    active = _tool_scope(ctx)
    memory = AgentMemoryStore(ctx.store)
    short_term = memory.read_short_term()
    unjudged = 0

    def judge(page: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
        nonlocal unjudged
        kept, blocked, page_unjudged = _memory_gate(ctx, active, page)
        unjudged += page_unjudged
        return kept, blocked

    # 检索列按融合分数排（同分稳定），所以这一格也能"往下走一格"：被挡的那条不许占掉可给那条的名额
    long_term, withheld = _scope_window(
        args.limit,
        lambda offset, size: memory.search(args.query, limit=size, offset=offset),
        judge,
    )
    short_term_content = str(short_term.get("content") or "")
    if active["filtered"] and short_term_content.strip():
        # 工作记忆是一份自由文本，没有任何记录引用可判：它照样能抄进秘密
        unjudged += 1
    return _bounded(
        {
            "project_id": ctx.project_id,
            "agent_id": memory.agent_id,
            "query": args.query,
            "short_term": {
                # DEC-005：工作记忆是一份没有任何引用的自由文本，判定对它没有答案 ⇒
                # 被过滤的那一趟不带正文，只留指纹/修订号与一句"判不动"。
                # 指纹留下是有意的：作者界面与模型都要能确认"那段确实存在、只是这一趟没给"，
                # 而不是被读成"工作记忆是空的"。
                "content": "" if _project_skill_material_hidden(ctx) else short_term_content[:12_000],
                "content_fingerprint": short_term.get("content_fingerprint"),
                "memory_revision": short_term.get("memory_revision"),
                "status": short_term.get("status"),
            },
            "long_term": long_term,
            "withheld": withheld,
            "excluded": {
                # 工作记忆那一段被裁掉时也要报数，不报名字也不报内容
                "working_memory": 1 if short_term_content and _project_skill_material_hidden(ctx) else 0,
            },
            "retrieval": {
                "channels": ["working-memory", "lexical", "dense", "recency"],
                "scope": "project_agent",
            },
            "scope": {**active, "unjudged_prose": unjudged},
        },
        24_000,
    )


async def _get_agent_memory(ctx: AgentToolContext, args: GetAgentMemoryArgs) -> dict[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.get_long_term(args.memory_id)
    if item is None:
        raise StoryStateError("Agent memory not found")
    active = _tool_scope(ctx)
    kept, withheld, unjudged = _memory_gate(ctx, active, [item])
    if not kept and not withheld:
        # 判不动 ⇒ 这一条整条不给。原来那句 `kept[0] if kept else item` 在这里会把整条原文
        # 端回去 —— 那是本片把"判不动"从"照给"改成"裁掉"之后**新造出来的**一条漏，
        # 不是既有缺陷；判据 `test_reading_one_unjudgeable_memory_by_id_does_not_fall_back_to_the_row` 钉住它。
        return {
            "project_id": ctx.project_id,
            "agent_id": memory.agent_id,
            "memory": None,
            "scope": {**active, "unjudged_prose": unjudged},
            "withheld": [],
        }
    if withheld:
        return {
            "project_id": ctx.project_id,
            "agent_id": memory.agent_id,
            "memory": None,
            "scope": {**active, "unjudged_prose": unjudged},
            "withheld": withheld,
        }
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": kept[0] if kept else item,
        "scope": {**active, "unjudged_prose": unjudged},
        "withheld": [],
    }


def _preview_propose_agent_memory(
    ctx: AgentToolContext,
    args: ProposeAgentMemoryArgs,
) -> Mapping[str, Any]:
    del ctx
    return {
        "operation": "propose_agent_memory",
        "summary": f"保存一条待作者确认的 Agent 长期记忆（{args.kind}）",
        "target": "Agent 长期记忆",
        "kind": args.kind,
        "content_preview": str(args.content or "")[:800],
        "canonical": False,
        "risk": "medium",
        "reversible": True,
        "requires_author_confirmation": True,
    }


async def _propose_agent_memory(
    ctx: AgentToolContext,
    args: ProposeAgentMemoryArgs,
) -> dict[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.propose_long_term(
        kind=args.kind,
        content=args.content,
        title=args.title,
        summary=args.summary,
        confidence=args.confidence,
        source_session_id=ctx.session_id,
        source_turn_id=ctx.turn_id,
        source_refs=[
            {
                "type": "agent_turn",
                "session_id": ctx.session_id,
                "turn_id": ctx.turn_id,
            }
        ],
        idempotency_key=_agent_idempotency_key(ctx, "propose_agent_memory"),
    )
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": item,
        "status": "candidate",
        "message": "已保存为 Agent 候选记忆，等待作者确认后才会进入长期记忆。",
    }


def _preview_forget_agent_memory(
    ctx: AgentToolContext,
    args: ForgetAgentMemoryArgs,
) -> Mapping[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.get_long_term(args.memory_id)
    if item is None:
        raise StoryStateError("Agent memory not found")
    if int(item.get("revision") or 0) != int(args.expected_revision):
        raise AgentMemoryConflict("Agent memory revision conflict")
    return {
        "operation": "forget_agent_memory",
        "summary": "删除一条作者确认过的 Agent 长期记忆",
        "target": str(item.get("title") or item.get("kind") or args.memory_id),
        "memory_id": args.memory_id,
        "expected_revision": args.expected_revision,
        "before": str(item.get("content") or "")[:800],
        "canonical": False,
        "risk": "medium",
        "reversible": False,
        "requires_author_confirmation": True,
    }


async def _forget_agent_memory(
    ctx: AgentToolContext,
    args: ForgetAgentMemoryArgs,
) -> dict[str, Any]:
    memory = AgentMemoryStore(ctx.store)
    item = memory.delete_long_term(args.memory_id, expected_revision=args.expected_revision)
    return {
        "project_id": ctx.project_id,
        "agent_id": memory.agent_id,
        "memory": item,
        "status": "deleted",
    }


async def _preview_story_context(ctx: AgentToolContext, args: PreviewStoryContextArgs) -> dict[str, Any]:
    return _bounded(_context_bundle(ctx, args), 32_000)


def _record_verdict(
    ctx: AgentToolContext, active: Mapping[str, Any], record_type: str, record_id: str
) -> dict[str, Any] | None:
    """单条记录的范围判定：None = 可给；否则回挡下的说明（只带身份与理由）。

    拿着 id 再问一次，和从搜索里直接读到正文，是同一条泄漏的两半 —— 只堵前一半
    等于允许模型用历史里那条 id 把秘密换回来。

    两档都要问：作者档那一支的判定只挡 `visibility`（`#StoryStateStore.record_scope` 里
    `clean_viewer is None` 那一段），所以"作者能看到自己全部资料"这句不受影响（DEC-007）。
    """

    verdict = _record_scope_details(ctx, active, record_type, record_id)
    return None if verdict is None or verdict["allowed"] else _withheld_record(active, verdict)


def _record_scope_details(
    ctx: AgentToolContext, active: Mapping[str, Any], record_type: str, record_id: str
) -> dict[str, Any] | None:
    if not str(record_id or "").strip():
        # 没有身份就没有可判的对象：项目级运行不绑章，那一格是空串而不是某条记录，
        # 送去判定只会得到 `record_id is required` —— 让调用方按"这一层判不动"继续往下走
        return None
    return ctx.store.record_scope(
        record_type=record_type,
        record_id=record_id,
        viewer_entity_id=active["viewer_entity_id"] or None,
        at_position_id=active["story_position_id"] or None,
        reader_position_id=active.get("reader_position_id") or active["story_position_id"] or None,
    )


def _project_direct_cognitive_record(
    row: Mapping[str, Any],
    *,
    active: Mapping[str, Any],
    verdict: Mapping[str, Any],
    record_type: str,
) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
    if not active["filtered"] or record_type not in COGNITION_BEARING_RECORD_TYPES:
        return dict(row), None
    projected = project_cognitive_record(
        row,
        verdict,
        record_type=record_type,
        record_id=str(row.get("id") or ""),
        canonical_text=_canonical_record_text(record_type, row),
    )
    if projected is not None:
        return projected, None
    return None, {
        **_withheld_record(active, verdict),
        "reason": "该视角没有可发送的人物信念投影",
    }


def _scrub(row: Mapping[str, Any] | None, *, keep: tuple[str, ...]) -> dict[str, Any]:
    """挡下之后仍要能说出"是哪一条"：只留白名单里的身份字段，正文一律不带。"""

    return {key: value for key, value in (row or {}).items() if key in keep}


async def _get_story_entity(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    entity = ctx.store.get_entity(args.id)
    if entity is None:
        raise StoryStateError("entity not found")
    active = _tool_scope(ctx)
    blocked = _record_verdict(ctx, active, "entity", str(entity["id"]))
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "entity": _scrub(entity, keep=("id", "kind", "status")),
            "scope": active,
            "withheld": [blocked],
        }
    return {"project_id": ctx.project_id, "entity": entity, "scope": active, "withheld": []}


async def _get_story_relationship(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    relationship = ctx.store.get_relationship(args.id)
    if relationship is None:
        raise StoryStateError("relationship not found")
    active = _tool_scope(ctx)
    verdict = _record_scope_details(ctx, active, "relationship", str(relationship["id"]))
    if verdict is None or not verdict["allowed"]:
        return {
            "project_id": ctx.project_id,
            "relationship": _scrub(
                relationship, keep=("id", "source_entity_id", "target_entity_id", "relation_type", "status")
            ),
            "scope": active,
            "withheld": [_withheld_record(active, verdict)] if verdict is not None else [],
        }
    projected, withheld = _project_direct_cognitive_record(
        relationship, active=active, verdict=verdict, record_type="relationship"
    )
    if projected is None:
        return {
            "project_id": ctx.project_id,
            "relationship": _scrub(
                relationship, keep=("id", "source_entity_id", "target_entity_id", "relation_type", "status")
            ),
            "scope": active,
            "withheld": [withheld] if withheld else [],
        }
    return {"project_id": ctx.project_id, "relationship": projected, "scope": active, "withheld": []}


async def _get_story_fact(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    fact = ctx.store.get_fact(args.id)
    if fact is None:
        raise StoryStateError("fact not found")
    active = _tool_scope(ctx)
    verdict = _record_scope_details(ctx, active, "fact", str(fact["id"]))
    if verdict is None or not verdict["allowed"]:
        # 留 id/predicate 让模型知道"这一条被挡了"，但正文与备注一律不带
        return {
            "project_id": ctx.project_id,
            "fact": _scrub(fact, keep=("id", "subject_entity_id", "predicate", "status")),
            "scope": active,
            "withheld": [_withheld_record(active, verdict)] if verdict is not None else [],
        }
    projected, withheld = _project_direct_cognitive_record(fact, active=active, verdict=verdict, record_type="fact")
    if projected is None:
        return {
            "project_id": ctx.project_id,
            "fact": _scrub(fact, keep=("id", "subject_entity_id", "predicate", "status")),
            "scope": active,
            "withheld": [withheld] if withheld else [],
        }
    return {"project_id": ctx.project_id, "fact": projected, "scope": active, "withheld": []}


async def _get_story_thread(ctx: AgentToolContext, args: StoryIdArgs) -> dict[str, Any]:
    thread = ctx.store.get_thread(args.id)
    if thread is None:
        raise StoryStateError("thread not found")
    active = _tool_scope(ctx)
    verdict = _record_scope_details(ctx, active, "thread", str(thread["id"]))
    if verdict is None or not verdict["allowed"]:
        return {
            "project_id": ctx.project_id,
            "thread": _scrub(thread, keep=("id", "title", "status")),
            "scope": active,
            "withheld": [_withheld_record(active, verdict)] if verdict is not None else [],
        }
    projected, withheld = _project_direct_cognitive_record(thread, active=active, verdict=verdict, record_type="thread")
    if projected is None:
        return {
            "project_id": ctx.project_id,
            "thread": _scrub(thread, keep=("id", "title", "status")),
            "scope": active,
            "withheld": [withheld] if withheld else [],
        }
    return {"project_id": ctx.project_id, "thread": projected, "scope": active, "withheld": []}


async def _analyze_chapter_semantics(ctx: AgentToolContext, args: ChapterSemanticArgs) -> dict[str, Any]:
    chapter_id = args.chapter_id or str(ctx.context_snapshot.get("chapter_id") or "").strip()
    if not chapter_id:
        raise SemanticError("chapter_id is required")
    chapter = ctx.store.get_chapter(chapter_id)
    if chapter is None:
        raise SemanticError("chapter not found")
    # 抽索引读的就是那一章的正文，所以它受和 `read_chapter` 同一道闸管；
    # 挡下时连索引都不回，因为"从正文里抽出来的东西"和正文是同一段材料。
    active = _tool_scope(ctx, chapter_id=chapter_id)
    blocked = _chapter_verdict(ctx, active, chapter_id)
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "chapter_id": chapter_id,
            "scope": active,
            "withheld": [blocked],
        }
    result = analyze_story_document(
        ctx.store,
        chapter_id,
        document_revision=str(chapter.get("current_revision_id") or ""),
        notes_root=ctx.notes_root,
    )
    return _bounded(result, 28_000)


async def _find_story_semantic_references(ctx: AgentToolContext, args: StoryReferenceArgs) -> dict[str, Any]:
    """可核引用是**逐章**抽出来的：它自己会读每一章的正文，所以这一格也受同一道闸管。

    两层：问的人物本身这一趟读不到 ⇒ 整条查询挡下（空列表会被模型读成"书里没有"）；
    问的人物读得到 ⇒ 落在未披露那一章里的那几条还是要挡。
    """

    active = _tool_scope(ctx)
    if ctx.store.get_entity(args.entity_id) is None:
        raise SemanticError("entity not found")
    blocked_entity = _record_verdict(ctx, active, "entity", args.entity_id)
    if blocked_entity is not None:
        return {
            "project_id": ctx.project_id,
            "entity_id": args.entity_id,
            "references": [],
            "scope": active,
            "withheld": [blocked_entity],
        }
    kept, withheld = _scope_window(
        args.limit,
        lambda offset, size: find_story_references(
            ctx.store, args.entity_id, limit=size, offset=offset, notes_root=ctx.notes_root
        ),
        lambda page: _scope_partition(
            ctx, active, [("chapter", str(row.get("chapter_id") or ""), row) for row in page]
        ),
    )
    return {
        "project_id": ctx.project_id,
        "entity_id": args.entity_id,
        "references": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_audits(ctx: AgentToolContext, args: ListAuditsArgs) -> dict[str, Any]:
    service = ReviewService(ctx.store, notes_root=ctx.notes_root)
    active = _tool_scope(ctx)
    # 一道通用的树过滤同时管两件事：这一行自己写着它属于哪一章（整行挡下），
    # 以及留下的那一份里嵌着**全项目**的实体/事实快照（那一格里逐条裁）
    kept, withheld = _scope_window(
        args.limit,
        lambda offset, size: service.list_audits(
            chapter_id=args.chapter_id, limit=size, offset=offset
        ),
        lambda page: _scope_filter_tree(ctx, active, page),
    )
    return {
        "project_id": ctx.project_id,
        "audits": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_findings(ctx: AgentToolContext, args: ListFindingsArgs) -> dict[str, Any]:
    service = ReviewService(ctx.store, notes_root=ctx.notes_root)
    findings = service.list_findings(audit_id=args.audit_id, status=args.status)
    active = _tool_scope(ctx)

    def judge(page: list[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
        # 发现行只写着"属于哪次审计"：要经 `audit_id` 跳回那一章才判得动
        chapter_of = _audit_chapter_map(ctx, [row.get("audit_id") for row in page])
        return _scope_partition(
            ctx,
            active,
            [
                ("chapter", chapter_of.get(str(row.get("audit_id") or ""), ""), row)
                for row in page
            ],
        )

    kept, withheld = _scope_window(args.limit, _sliced(findings), judge)
    return {
        "project_id": ctx.project_id,
        "findings": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_commits(ctx: AgentToolContext, args: CommitListArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    commits = _bounded(ctx.store.list_commits(limit=args.limit), 20_000)
    excluded_messages = 0
    if active["filtered"]:
        safe_commits = []
        for commit in commits:
            safe = dict(commit)
            if str(safe.get("message") or "").strip():
                excluded_messages += 1
                safe["message"] = ""
            safe_commits.append(safe)
        commits = safe_commits
    return {
        "project_id": ctx.project_id,
        "commits": commits,
        "scope": active,
        "excluded": {"commit_messages": excluded_messages},
    }


async def _diff_story_commit(ctx: AgentToolContext, args: CommitDiffArgs) -> dict[str, Any]:
    diff = ctx.store.diff_commit(args.commit_id, target_commit_id=args.target_commit_id)
    active = _tool_scope(ctx)
    withheld = _scope_filter_diff(ctx, active, diff)
    return {
        "project_id": ctx.project_id,
        "diff": _bounded(diff, 24_000),
        "scope": active,
        "withheld": withheld,
    }


async def _get_story_card_set(ctx: AgentToolContext, args: CardSetDetailArgs) -> dict[str, Any]:
    return {"project_id": ctx.project_id, **_bounded(NarrativeStore(ctx.store, notes_root=ctx.notes_root).get_card_set(args.card_set_id), 24_000)}


async def _get_story_narrative_run(ctx: AgentToolContext, args: NarrativeRunDetailArgs) -> dict[str, Any]:
    run = NarrativeStore(ctx.store, notes_root=ctx.notes_root).get_run(args.run_id)
    active = _tool_scope(ctx)
    # 详情面没有"清单里裁掉一行"可退：那一章读不到就整条不给，只留身份与理由
    blocked = _record_verdict(ctx, active, "chapter", str(run.get("chapter_id") or ""))
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "run": _scrub(run, keep=("id", "kind", "status")),
            "scope": active,
            "withheld": [blocked],
        }
    # 留下的那一份里嵌着作业负载与运行输入：同一道闸跟着裁到那一格
    payload, withheld = _scope_filter_tree(ctx, active, run)
    return {
        "project_id": ctx.project_id,
        "run": _bounded(payload, 24_000),
        "scope": active,
        "withheld": withheld,
    }


async def _list_story_setting_candidates(ctx: AgentToolContext, args: ListSettingCandidatesArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    # 存储层的 200 是这张表的取数上限：先取满再判范围，被挡的那条候选才占不掉可给那条的名额
    candidates = narrative.list_setting_candidates(run_id=args.run_id, status=args.status, limit=200)
    active = _tool_scope(ctx)
    # 候选行的身份嵌在 `payload` 里（`chapter_id` 与证据引文）：读这一面就等于读那一章的正文
    kept, withheld = _scope_window(
        args.limit, _sliced(candidates), lambda page: _scope_filter_tree(ctx, active, page)
    )
    return {
        "project_id": ctx.project_id,
        "candidates": _bounded(kept, 24_000),
        "scope": active,
        "withheld": withheld,
    }


async def _get_story_delivery(ctx: AgentToolContext, args: DeliveryDetailArgs) -> dict[str, Any]:
    # 已落库的交付物把整行章节记录嵌在 preflight 里：同一道闸要跟着裁到那一格
    payload = NarrativeStore(ctx.store, notes_root=ctx.notes_root).get_delivery(args.artifact_id)
    active = _tool_scope(ctx)
    filtered, withheld = _scope_filter_tree(ctx, active, payload)
    return {
        "project_id": ctx.project_id,
        "delivery": _bounded(filtered, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _preview_story_delivery(ctx: AgentToolContext, args: DeliveryPreviewArgs) -> dict[str, Any]:
    payload = _bounded(
        NarrativeStore(ctx.store, notes_root=ctx.notes_root).preview_delivery(format=args.format), 28_000
    )
    # 预览把整本书的章目按行端出来：这一格读的就是各章的标题与顺序，和 `read_chapter` 是同一段材料
    active = _tool_scope(ctx)
    rows = payload.get("chapters") if isinstance(payload, dict) else None
    chapters = rows if isinstance(rows, list) else []
    kept, withheld = _scope_partition(
        ctx, active, [("chapter", str(row.get("id") or ""), row) for row in chapters if isinstance(row, Mapping)]
    )
    # 片 5 只裁了 `chapters` 这一格，预览其实还把**别的格子**一起端出去：
    # `chapter_order`（一串文件名）与 `manifest.chapters`（嵌着的另一份章目）。
    # 2026-09-27 由清单表第三把尺子（"被挡记录的路径整条回来"）量到 —— 整个回包再过一遍同一道闸。
    filtered, inner = _scope_filter_tree(ctx, active, {**payload, "chapters": kept})
    filtered["scope"] = active
    filtered["withheld"] = _unique_withheld([*withheld, *inner])
    return {"project_id": ctx.project_id, **filtered}


async def _list_story_chapters(ctx: AgentToolContext, args: ListChaptersArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    chapters = ctx.store.list_chapters(status=args.status)
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(chapters),
        lambda page: _scope_partition(
            ctx, active, [("chapter", str(row["id"]), row) for row in page]
        ),
    )
    return {"project_id": ctx.project_id, "chapters": allowed, "scope": active, "withheld": withheld}


async def _list_story_entities(ctx: AgentToolContext, args: ListEntitiesArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    allowed, withheld = _scope_window(
        args.limit,
        lambda offset, size: ctx.store.list_entities(
            kind=args.kind, query=args.query, status=args.status, limit=size, offset=offset
        ),
        lambda page: _scope_partition(
            ctx, active, [("entity", str(row["id"]), row) for row in page]
        ),
    )
    return {"project_id": ctx.project_id, "entities": allowed, "scope": active, "withheld": withheld}


async def _list_story_relationships(
    ctx: AgentToolContext, args: ListRelationshipsArgs
) -> dict[str, Any]:
    active = _tool_scope(ctx)
    relationships = ctx.store.list_relationships(
        entity_id=args.entity_id,
        source_entity_id=args.source_entity_id,
        target_entity_id=args.target_entity_id,
        relation_type=args.relation_type,
        status=args.status,
    )
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(relationships),
        lambda page: _scope_partition(
            ctx, active, [("relationship", str(row["id"]), row) for row in page]
        ),
    )
    return {"project_id": ctx.project_id, "relationships": allowed, "scope": active, "withheld": withheld}


async def _list_story_relation_types(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    """Return the canonical graph relation IDs before a model stages a link."""

    relation_types = []
    for relation_id, definition in RELATION_TYPES.items():
        relation_types.append(
            {
                "id": relation_id,
                **dict(definition),
                "aliases": list(RELATION_TYPE_ALIASES_BY_ID.get(relation_id, ())),
            }
        )
    return {"project_id": ctx.project_id, "relation_types": relation_types}


async def _list_story_facts(ctx: AgentToolContext, args: ListFactsArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    facts = ctx.store.list_facts(
        entity_id=args.entity_id,
        predicate=args.predicate,
        status=args.status,
    )
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(facts),
        lambda page: _scope_partition(ctx, active, [("fact", str(row["id"]), row) for row in page]),
    )
    return {"project_id": ctx.project_id, "facts": allowed, "scope": active, "withheld": withheld}


async def _list_story_threads(ctx: AgentToolContext, args: ListThreadsArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    threads = ctx.store.list_threads(status=args.status)
    needle = args.query.strip().casefold()
    if needle:
        threads = [
            thread
            for thread in threads
            if needle in f"{thread['title']} {thread['summary']}".casefold()
        ]
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(threads),
        lambda page: _scope_partition(ctx, active, [("thread", str(row["id"]), row) for row in page]),
    )
    return {"project_id": ctx.project_id, "threads": allowed, "scope": active, "withheld": withheld}


async def _get_story_graph(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    graph = ctx.store.story_graph_for_scope(
        viewer_entity_id=active.get("viewer_entity_id") or None,
        at_position_id=active.get("story_position_id") or None,
        reader_position_id=active.get("reader_position_id") or active.get("story_position_id") or None,
        node_limit=200,
        edge_limit=400,
    )
    # 视角与本章来源仍由 turn snapshot 决定；图内每个 record 的详细判断
    # 来自同一个 store-level record_scope / filter_records_for_scope。
    graph["scope"] = active
    return graph


async def _list_story_diagnostics(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    active = _tool_scope(ctx)
    rows = ctx.store.list_diagnostics()
    # 诊断行自己写着它说的是哪条记录（`relationship_id` 这类键）：那一格过同一道闸。
    # 2026-09-27 实测：这一面此前一次判定都没跑，被挡那条关系的 id 连同"它缺证据"一起进了模型输入。
    kept, withheld = _scope_window(
        200, _sliced(rows), lambda page: _scope_filter_tree(ctx, active, page)
    )
    return {
        "project_id": ctx.project_id,
        "diagnostics": kept,
        "scope": active,
        "withheld": withheld,
    }


async def _list_pending_proposals(ctx: AgentToolContext, args: ListProposalsArgs) -> dict[str, Any]:
    rows = ctx.store.list_proposals(status="pending")
    active = _tool_scope(ctx)
    # 挂起的提案里就是"将要写进正典的那一份"：正文在被挡那一章的新稿与那条事实的新值上，
    # 绕开这道闸等于让模型先读到还没发生的正典改动
    kept, withheld = _scope_window(
        args.limit, _sliced(rows), lambda page: _scope_filter_tree(ctx, active, page)
    )
    return {
        "project_id": ctx.project_id,
        "proposals": kept,
        "scope": active,
        "withheld": withheld,
    }


def _narrative_store(ctx: AgentToolContext) -> Any:
    """Bind narrative read adapters to the same project-scoped Story store."""

    from .story_narrative import NarrativeStore

    return NarrativeStore(ctx.store, notes_root=ctx.notes_root)


async def _list_story_card_sets(ctx: AgentToolContext, args: ListCardSetsArgs) -> dict[str, Any]:
    card_sets = _narrative_store(ctx).list_card_sets(
        chapter_id=args.chapter_id,
        limit=args.limit,
    )

    def compact_card_set(value: Mapping[str, Any]) -> dict[str, Any]:
        raw_set = value.get("card_set") if isinstance(value.get("card_set"), Mapping) else {}
        raw_cards = value.get("cards") if isinstance(value.get("cards"), list) else []
        card_set = {
            key: raw_set.get(key)
            for key in (
                "id",
                "chapter_id",
                "chapter_revision_id",
                "status",
                "selected_card_id",
                "count",
            )
            if key in raw_set
        }
        cards = [
            {
                key: card.get(key)
                for key in ("id", "position", "type", "title", "premise", "status", "locked")
                if key in card
            }
            for card in raw_cards
            if isinstance(card, Mapping)
        ]
        return {"card_set": card_set, "cards": cards}

    return {
        "project_id": ctx.project_id,
        "selection_contract": {
            "required_for": [],
            "optional_for": ["direction", "outline", "draft"],
            "flow": [
                "Legacy card sets may be inspected when the author explicitly asks for their history.",
                "The default direction flow is Agent-generated ask_story_direction with a chapter-specific question.",
                "A narrative run may continue with author_instruction and no selected card.",
                "Never treat a legacy static card set as a prerequisite for writing.",
            ],
        },
        "card_sets": [compact_card_set(card_set) for card_set in card_sets],
    }


async def _list_story_narrative_runs(
    ctx: AgentToolContext, args: ListNarrativeRunsArgs
) -> dict[str, Any]:
    # Fetch the bounded store maximum before applying the optional kind filter;
    # otherwise an early run of another kind could hide matching results.
    runs = _narrative_store(ctx).list_runs(chapter_id=args.chapter_id, limit=200)
    if args.kind:
        runs = [run for run in runs if run.get("kind") == args.kind]
    active = _tool_scope(ctx)
    # 运行行自己写着它属于哪一章，`input` 里还嵌着那一章的标题与修订号：整行过同一道闸
    allowed, withheld = _scope_window(
        args.limit,
        _sliced(runs),
        lambda page: _scope_partition(
            ctx,
            active,
            [("chapter", str(row.get("chapter_id") or ""), row) for row in page],
        ),
    )
    # 行级判完还要走一遍嵌套：项目级运行不绑章（`chapter_id` 是空串，判不动），
    # 可它的 `result.output.candidates[*].payload` 一格一格写着动了哪一章
    cleaned: list[Any] = []
    for row in allowed:
        payload, inner = _scope_filter_tree(ctx, active, row)
        cleaned.append(payload)
        withheld.extend(inner)
    return {
        "project_id": ctx.project_id,
        "runs": cleaned,
        "scope": active,
        "withheld": _unique_withheld(withheld),
    }


async def _list_story_draft_candidates(
    ctx: AgentToolContext, args: ListDraftCandidatesArgs
) -> dict[str, Any]:
    candidates = _narrative_store(ctx).list_candidates(
        chapter_id=args.chapter_id,
        status=args.status,
    )
    return {"project_id": ctx.project_id, "candidates": candidates[: args.limit]}


async def _list_story_deliveries(ctx: AgentToolContext, args: ListDeliveriesArgs) -> dict[str, Any]:
    # 列表版带着同一份 preflight，闸不能只装在详情那一条上
    rows = _narrative_store(ctx).list_deliveries(limit=args.limit)
    active = _tool_scope(ctx)
    kept, withheld = _scope_filter_tree(ctx, active, rows)
    return {
        "project_id": ctx.project_id,
        "deliveries": _bounded(kept, 20_000),
        "scope": active,
        "withheld": withheld,
    }


async def _read_chapter(ctx: AgentToolContext, args: ReadChapterArgs) -> dict[str, Any]:
    chapter_id = args.chapter_id or str(ctx.context_snapshot.get("chapter_id") or "").strip()
    if not chapter_id:
        return {"project_id": ctx.project_id, "chapter": None, "content": "", "withheld": []}
    chapter = ctx.store.get_chapter(chapter_id)
    if chapter is None:
        raise StoryStateError("chapter not found")
    active = _tool_scope(ctx, chapter_id=chapter_id)
    blocked = _chapter_verdict(ctx, active, chapter_id)
    if blocked is not None:
        # 只回元数据与理由：读者还没读到的那一章，正文不许从这条路径进包
        return {
            "project_id": ctx.project_id,
            "chapter": {key: value for key, value in chapter.items() if key != "note_path"},
            "content": "",
            "scope": active,
            "withheld": [blocked],
        }
    content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
    return {
        "project_id": ctx.project_id,
        "chapter": chapter,
        "content": content,
        "scope": active,
        "withheld": [],
    }


async def _stage_entity_change(ctx: AgentToolContext, args: StageEntityChangeArgs) -> dict[str, Any]:
    action = args.action
    current = ctx.store.get_entity(args.entity_id) if args.entity_id else None
    if action == "create":
        if not args.kind or not args.name:
            raise StoryStateError("entity create requires kind and name")
        kind = args.kind.strip().lower()
        if kind not in ENTITY_KINDS:
            raise StoryStateError(f"unsupported entity kind: {kind}")
        status = args.status or "active"
        if status not in {"active", "archived", "stale"}:
            raise StoryStateError(f"unsupported entity status: {status}")
        entity = {
            "kind": kind,
            "name": args.name.strip(),
            "summary": str(args.summary or "").strip(),
            "aliases": list(args.aliases or []),
            "status": status,
            "metadata": dict(args.metadata or {}),
        }
        return _stage_typed_proposal(
            ctx,
            kind="entity_create",
            payload={"action": action, "entity": entity},
            after=entity,
            affected={"entity_kind": kind, "entity_name": entity["name"]},
            commit_message=args.commit_message,
        )
    if current is None:
        raise StoryStateError("entity not found")
    if action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="entity_delete",
            payload={
                "action": action,
                "entity_id": args.entity_id,
                "expected_revision_id": args.expected_revision_id,
                "expected_updated_at": args.expected_updated_at,
            },
            before=current,
            affected={"entity_id": args.entity_id},
            risks=[{"code": "dependent_records", "message": "删除实体会影响其关联关系和事实。"}],
            commit_message=args.commit_message,
        )
    changes = {
        key: value
        for key, value in {
            "kind": args.kind.strip().lower() if args.kind else None,
            "name": args.name.strip() if args.name else None,
            "summary": args.summary.strip() if args.summary is not None else None,
            "aliases": list(args.aliases) if args.aliases is not None else None,
            "status": args.status,
            "metadata": dict(args.metadata) if args.metadata is not None else None,
        }.items()
        if value is not None
    }
    if not changes:
        raise StoryStateError("entity update requires at least one changed field")
    if "kind" in changes and changes["kind"] not in ENTITY_KINDS:
        raise StoryStateError(f"unsupported entity kind: {changes['kind']}")
    if "status" in changes and changes["status"] not in {"active", "archived", "stale"}:
        raise StoryStateError(f"unsupported entity status: {changes['status']}")
    return _stage_typed_proposal(
        ctx,
        kind="entity_update",
        payload={
            "action": action,
            "entity_id": args.entity_id,
            "changes": changes,
            "expected_revision_id": args.expected_revision_id,
            "expected_updated_at": args.expected_updated_at,
        },
        before=current,
        after=changes,
        affected={"entity_id": args.entity_id},
        commit_message=args.commit_message,
    )


def _relationship_values(current: Mapping[str, Any] | None, args: StageRelationshipChangeArgs) -> dict[str, Any]:
    defaults = {
        "source_entity_id": None,
        "target_entity_id": None,
        "relation_type": None,
        "direction": None,
        "evidence": [],
        "status": "active",
        "valid_from": None,
        "valid_to": None,
        "visibility": "public",
        "source": "ai-proposal",
        "confidence": "probable",
        "source_stamp": "agent-proposal",
        "notes": "",
        "metadata": {},
    }
    if current:
        defaults.update({key: current.get(key) for key in defaults})
    for key in defaults:
        value = getattr(args, key, None)
        if value is not None:
            defaults[key] = value
    return defaults


async def _stage_relationship_change(ctx: AgentToolContext, args: StageRelationshipChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_relationship(args.relationship_id) if args.relationship_id else None
    if args.action in {"update", "delete"} and current is None:
        raise StoryStateError("relationship not found")
    if args.action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="relationship_delete",
            payload={"action": args.action, "relationship_id": args.relationship_id, "expected_revision_id": args.expected_revision_id},
            before=current,
            affected={"relationship_id": args.relationship_id},
            commit_message=args.commit_message,
        )
    values = _relationship_values(current, args)
    required = ("source_entity_id", "target_entity_id", "relation_type")
    if any(not str(values.get(key) or "").strip() for key in required):
        raise StoryStateError("relationship requires source_entity_id, target_entity_id, and relation_type")
    values["relation_type"] = canonical_relation_type(values["relation_type"])
    if values["status"] not in RELATION_STATUSES:
        raise StoryStateError(f"unsupported relationship status: {values['status']}")
    if values["visibility"] not in RELATION_VISIBILITIES:
        raise StoryStateError(f"unsupported relationship visibility: {values['visibility']}")
    if values["source"] not in RELATION_SOURCES:
        raise StoryStateError(f"unsupported relationship source: {values['source']}")
    if values["confidence"] not in RELATION_CONFIDENCES:
        raise StoryStateError(f"unsupported relationship confidence: {values['confidence']}")
    ctx.store.validate_relationship_input(**values)
    kind = "relationship_create" if args.action == "create" else "relationship_update"
    payload = {
        "action": args.action,
        "relationship_id": args.relationship_id,
        "changes": values,
        "expected_revision_id": args.expected_revision_id,
    }
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload=payload,
        before=current or {},
        after=values,
        affected={
            "relationship_id": args.relationship_id,
            "source_entity_id": values["source_entity_id"],
            "target_entity_id": values["target_entity_id"],
        },
        commit_message=args.commit_message,
    )


def _fact_values(current: Mapping[str, Any] | None, args: StageFactChangeArgs) -> dict[str, Any]:
    values = {
        "subject_entity_id": None,
        "predicate": None,
        "object_entity_id": None,
        "object_value": None,
        "status": "active",
        "evidence": [],
        "valid_from": None,
        "valid_to": None,
        "source": "ai-proposal",
        "confidence": "probable",
        "source_stamp": "agent-proposal",
        "notes": "",
        "metadata": {},
    }
    if current:
        values.update({key: current.get(key) for key in values})
    for key in values:
        value = getattr(args, key, None)
        if value is not None:
            values[key] = value
    return values


async def _stage_fact_change(ctx: AgentToolContext, args: StageFactChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_fact(args.fact_id) if args.fact_id else None
    if args.action in {"update", "delete"} and current is None:
        raise StoryStateError("fact not found")
    if args.action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="fact_delete",
            payload={"action": args.action, "fact_id": args.fact_id, "expected_revision_id": args.expected_revision_id},
            before=current,
            affected={"fact_id": args.fact_id},
            commit_message=args.commit_message,
        )
    values = _fact_values(current, args)
    if not values["subject_entity_id"] or not values["predicate"]:
        raise StoryStateError("fact requires subject_entity_id and predicate")
    ctx.store.validate_fact_input(**{key: value for key, value in values.items() if key != "metadata"})
    kind = "fact_create" if args.action == "create" else "fact_update"
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload={"action": args.action, "fact_id": args.fact_id, "changes": values, "expected_revision_id": args.expected_revision_id},
        before=current or {},
        after=values,
        affected={"fact_id": args.fact_id, "subject_entity_id": values["subject_entity_id"]},
        commit_message=args.commit_message,
    )


def _thread_change_values(current: Mapping[str, Any] | None, args: StageThreadChangeArgs) -> dict[str, Any]:
    current = current or {}
    return {
        key: value
        for key, value in {
            "title": args.title.strip() if args.title is not None else current.get("title"),
            "summary": args.summary.strip() if args.summary is not None else current.get("summary", ""),
            "status": args.status or current.get("status", "open"),
            "entity_ids": list(args.entity_ids) if args.entity_ids is not None else current.get("entity_ids", []),
            "chapter_ids": list(args.chapter_ids) if args.chapter_ids is not None else current.get("chapter_ids", []),
            "source_stamp": args.source_stamp or current.get("source_stamp", "agent-proposal"),
            "metadata": dict(args.metadata) if args.metadata is not None else current.get("metadata", {}),
        }.items()
        if value is not None
    }


async def _stage_thread_change(ctx: AgentToolContext, args: StageThreadChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_thread(args.thread_id) if args.thread_id else None
    if args.action in {"update", "delete"} and current is None:
        raise StoryStateError("thread not found")
    if args.action == "delete":
        return _stage_typed_proposal(
            ctx,
            kind="thread_delete",
            payload={"action": args.action, "thread_id": args.thread_id, "expected_revision_id": args.expected_revision_id},
            before=current,
            affected={"thread_id": args.thread_id},
            commit_message=args.commit_message,
        )
    if args.action == "create" and not args.title:
        raise StoryStateError("thread create requires title")
    values = _thread_change_values(current, args)
    if not values.get("title"):
        raise StoryStateError("thread title is required")
    if values["status"] not in THREAD_STATUSES:
        raise StoryStateError(f"unsupported thread status: {values['status']}")
    for entity_id in values["entity_ids"]:
        if ctx.store.get_entity(entity_id) is None:
            raise StoryStateError(f"thread entity not found: {entity_id}")
    for chapter_id in values["chapter_ids"]:
        if ctx.store.get_chapter(chapter_id) is None:
            raise StoryStateError(f"thread chapter not found: {chapter_id}")
    kind = "thread_create" if args.action == "create" else "thread_update"
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload={"action": args.action, "thread_id": args.thread_id, "changes": values, "expected_revision_id": args.expected_revision_id},
        before=current or {},
        after=values,
        affected={"thread_id": args.thread_id, "chapter_ids": values["chapter_ids"], "entity_ids": values["entity_ids"]},
        commit_message=args.commit_message,
    )


def _chapter_change_values(
    ctx: AgentToolContext,
    current: Mapping[str, Any] | None,
    args: StageChapterChangeArgs,
) -> dict[str, Any]:
    current = current or {}
    note_path = args.note_path
    if note_path:
        _path, note_path = _workspace_path(ctx, note_path)
    status = "archived" if args.action == "archive" else (args.status or current.get("status", "planned"))
    entity_ids = list(args.participant_entity_ids) if args.participant_entity_ids is not None else current.get("participant_entity_ids", [])
    values = {
        key: value
        for key, value in {
            "note_path": note_path,
            "title": args.title.strip() if args.title is not None else current.get("title"),
            "status": status,
            "pov_entity_id": args.pov_entity_id if args.pov_entity_id is not None else current.get("pov_entity_id"),
            "participant_entity_ids": entity_ids,
            "contract": dict(args.contract) if args.contract is not None else current.get("contract", {}),
            "content": args.content,
        }.items()
        if value is not None
    }
    return values


async def _stage_chapter_change(ctx: AgentToolContext, args: StageChapterChangeArgs) -> dict[str, Any]:
    current = ctx.store.get_chapter(args.chapter_id) if args.chapter_id else None
    if args.action in {"update", "archive"} and current is None:
        raise StoryStateError("chapter not found")
    if args.action == "create" and (not args.note_path or not args.title):
        raise StoryStateError("chapter create requires note_path and title")
    if args.action == "archive" and args.content is not None:
        raise StoryStateError("archiving a chapter cannot include content")
    values = _chapter_change_values(ctx, current, args)
    note_path = values.get("note_path")
    status = values["status"]
    if status not in CHAPTER_STATUSES:
        raise StoryStateError(f"unsupported chapter status: {status}")
    entity_ids = values.get("participant_entity_ids", [])
    if args.pov_entity_id and ctx.store.get_entity(args.pov_entity_id) is None:
        raise StoryStateError("chapter pov entity not found")
    for entity_id in entity_ids:
        if ctx.store.get_entity(entity_id) is None:
            raise StoryStateError(f"chapter participant entity not found: {entity_id}")
    kind = "chapter_create" if args.action == "create" else "chapter_update"
    return _stage_typed_proposal(
        ctx,
        kind=kind,
        payload={
            "action": args.action,
            "chapter_id": args.chapter_id,
            "changes": values,
            "expected_revision_id": args.expected_revision_id,
            "expected_updated_at": args.expected_updated_at,
        },
        before=current or {},
        after=values,
        affected={"chapter_id": args.chapter_id, "note_path": note_path},
        commit_message=args.commit_message,
    )


async def _stage_semantic_refactor(ctx: AgentToolContext, args: StageSemanticRefactorArgs) -> dict[str, Any]:
    chapter = ctx.store.get_chapter(args.chapter_id)
    if chapter is None:
        raise SemanticError("chapter not found")
    content = get_note_content(str(ctx.notes_root), str(chapter.get("note_path") or "")) or ""
    preview = preview_refactor(
        ctx.store,
        args.chapter_id,
        content,
        entity_id=args.entity_id,
        replacement=args.replacement,
    )
    if args.expected_input_fingerprint and args.expected_input_fingerprint != preview["input_fingerprint"]:
        raise SemanticError("stale semantic preview")
    if not preview["changes"]:
        raise SemanticError("no semantic changes")
    return _stage_typed_proposal(
        ctx,
        kind="semantic_refactor",
        payload={
            "action": "replace_entity_label",
            "chapter_id": args.chapter_id,
            "entity_id": args.entity_id,
            "replacement": args.replacement,
            "changes": preview["changes"],
            "expected_revision_id": args.expected_revision_id or chapter.get("current_revision_id"),
            "expected_input_fingerprint": preview["input_fingerprint"],
        },
        before={"input_fingerprint": preview["input_fingerprint"]},
        after={"changes": preview["changes"]},
        affected={"chapter_id": args.chapter_id, "entity_id": args.entity_id},
        commit_message=args.commit_message,
    )


async def _stage_story_change(ctx: AgentToolContext, args: StageStoryChangeArgs) -> dict[str, Any]:
    source_revision = str(
        ctx.context_snapshot.get("chapter_revision_id")
        or ctx.context_snapshot.get("revision_id")
        or "agent-context"
    )
    proposal = ctx.store.create_proposal(
        kind=args.kind,
        payload=args.payload,
        source_revision=source_revision,
        commit_message=args.commit_message,
        actor="agent",
        operation_id=f"{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or 'tool'}",
    )
    return {
        "proposal_id": proposal["id"],
        "status": proposal["status"],
        "kind": proposal["kind"],
        "message": "已生成候选变更，尚未修改正典。",
    }


def _agent_idempotency_key(ctx: AgentToolContext, suffix: str) -> str:
    return f"agent:{ctx.session_id}:{ctx.turn_id}:{ctx.tool_call_id or suffix}"


def _narrative_draft_text(run: Mapping[str, Any]) -> str:
    result = run.get("result") or {}
    if isinstance(result, Mapping):
        output = result.get("output")
        if isinstance(output, str) and output.strip():
            return output
        if isinstance(result.get("text"), str) and result["text"].strip():
            return str(result["text"])
        if isinstance(output, Mapping):
            for key in ("content", "draft", "text", "markdown"):
                if isinstance(output.get(key), str) and output[key].strip():
                    return str(output[key])
    return ""


async def _create_story_card_set(ctx: AgentToolContext, args: CreateCardSetArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    context = _context_bundle(ctx, args)
    card_set = narrative.create_card_set(
        chapter_id=args.chapter_id,
        expected_revision_id=args.expected_revision_id,
        count=args.count,
        seed=args.seed,
        context_manifest=context,
        idempotency_key=_agent_idempotency_key(ctx, "card-set"),
    )
    return {"project_id": ctx.project_id, **_bounded(card_set, 24_000)}


async def _update_story_card(ctx: AgentToolContext, args: UpdateStoryCardArgs) -> dict[str, Any]:
    card = NarrativeStore(ctx.store, notes_root=ctx.notes_root).update_card(
        args.card_set_id,
        args.card_id,
        locked=args.locked,
        author_notes=args.author_notes,
    )
    return {"project_id": ctx.project_id, "card": _bounded(card, 12_000)}


async def _replace_story_card(ctx: AgentToolContext, args: ReplaceStoryCardArgs) -> dict[str, Any]:
    card = NarrativeStore(ctx.store, notes_root=ctx.notes_root).replace_card(
        args.card_set_id,
        args.card_id,
        seed=args.seed,
    )
    return {"project_id": ctx.project_id, "card": _bounded(card, 12_000)}


async def _select_story_card(ctx: AgentToolContext, args: SelectStoryCardArgs) -> dict[str, Any]:
    card_set = NarrativeStore(ctx.store, notes_root=ctx.notes_root).select_card(args.card_set_id, args.card_id)
    return {"project_id": ctx.project_id, **_bounded(card_set, 24_000)}


async def _discard_story_card_set(ctx: AgentToolContext, args: DiscardCardSetArgs) -> dict[str, Any]:
    card_set = NarrativeStore(ctx.store, notes_root=ctx.notes_root).discard_card_set(args.card_set_id)
    return {"project_id": ctx.project_id, **_bounded(card_set, 24_000)}


async def _create_story_narrative_run(ctx: AgentToolContext, args: CreateNarrativeRunArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    context = _context_bundle(ctx, args)
    run = narrative.create_run(
        chapter_id=args.chapter_id,
        kind=args.kind,
        card_set_id=args.card_set_id,
        selected_card_id=args.selected_card_id,
        author_instruction=args.author_instruction,
        context_manifest=context,
        idempotency_key=_agent_idempotency_key(ctx, "narrative-run"),
        max_tokens=args.max_tokens,
    )
    return {"project_id": ctx.project_id, "provider_execution": "queued_for_author_or_worker", "run": _bounded(run, 24_000)}


async def _run_story_narrative(ctx: AgentToolContext, args: RunNarrativeArgs) -> dict[str, Any]:
    """Execute one queued run through the durable worker boundary.

    The Agent never calls a provider directly.  The worker owns leasing,
    provider error states, and durable result recording; this tool only closes
    the queue-to-status loop for an author-approved run.
    """

    narrative = _narrative_store(ctx)
    run = narrative.get_run(args.run_id)
    job = run.get("job") if isinstance(run, Mapping) else None
    if not isinstance(job, Mapping):
        raise NarrativeError("narrative run job not found")
    job_status = str(job.get("status") or "queued")
    if job_status != "queued":
        synced = narrative.sync_run(args.run_id, job=job)
        return {
            "project_id": ctx.project_id,
            "provider_execution": "not_needed",
            "reason": f"job is already {job_status}",
            "run": _bounded(synced, 24_000),
            "job": _bounded(job, 16_000),
        }
    worker = StoryJobWorker(
        ctx.store,
        worker_id=f"agent-{ctx.session_id}-{ctx.turn_id}"[:120],
        lease_seconds=120,
    )
    result = worker.run_once(str(job["id"]))
    synced = narrative.sync_run(args.run_id)
    if result is None:
        return {
            "project_id": ctx.project_id,
            "provider_execution": "not_started",
            "reason": "queued job could not be claimed; another worker may own the lease",
            "run": _bounded(synced, 24_000),
            "job": _bounded(synced.get("job") if isinstance(synced, Mapping) else job, 16_000),
        }
    return {
        "project_id": ctx.project_id,
        "provider_execution": "executed",
        "run": _bounded(synced, 24_000),
        "job": _bounded(result or synced.get("job"), 16_000),
    }


async def _create_story_setting_run(ctx: AgentToolContext, args: CreateSettingRunArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    context = _context_bundle(ctx, args)
    run = narrative.create_run(
        chapter_id=None,
        kind="setting",
        author_instruction=args.author_instruction,
        context_manifest=context,
        idempotency_key=_agent_idempotency_key(ctx, "setting-run"),
        max_tokens=args.max_tokens,
    )
    return {"project_id": ctx.project_id, "provider_execution": "queued_for_author_or_worker", "run": _bounded(run, 24_000)}


async def _stage_story_draft_candidate(ctx: AgentToolContext, args: StageDraftCandidateArgs) -> dict[str, Any]:
    narrative = NarrativeStore(ctx.store, notes_root=ctx.notes_root)
    run = narrative.get_run(args.run_id)
    content = args.content or _narrative_draft_text(run)
    if not content.strip():
        raise NarrativeError("narrative run has no draft output")
    candidate = narrative.stage_draft_candidate(
        args.run_id,
        title=args.title,
        content=content,
        risks=args.risks,
    )
    return {"project_id": ctx.project_id, "candidate": _bounded(candidate, 24_000)}


async def _stage_story_setting_candidates(ctx: AgentToolContext, args: StageSettingCandidatesArgs) -> dict[str, Any]:
    candidates = NarrativeStore(ctx.store, notes_root=ctx.notes_root).stage_setting_candidates(args.run_id)
    return {"project_id": ctx.project_id, **_bounded(candidates, 24_000)}


async def _create_story_audit(ctx: AgentToolContext, args: CreateAuditArgs) -> dict[str, Any]:
    chapter = ctx.store.get_chapter(args.chapter_id)
    if chapter is None:
        raise ReviewError("chapter_not_found")
    # 审计读的是那一章的正文，还会把结果落成一份长期存在的记录 —— 挡下时**不真的产出**
    active = _tool_scope(ctx, chapter_id=args.chapter_id)
    blocked = _chapter_verdict(ctx, active, args.chapter_id)
    if blocked is not None:
        return {
            "project_id": ctx.project_id,
            "chapter_id": args.chapter_id,
            "scope": active,
            "withheld": [blocked],
        }
    revision_id = args.chapter_revision_id or str(chapter.get("current_revision_id") or "")
    audit = ReviewService(ctx.store, notes_root=ctx.notes_root).create_audit(
        chapter_id=args.chapter_id,
        chapter_revision_id=revision_id,
        run_rules=args.run_rules,
    )
    return {"project_id": ctx.project_id, "audit": _bounded(audit, 28_000), "scope": active, "withheld": []}


async def _create_story_delivery(ctx: AgentToolContext, args: CreateDeliveryArgs) -> dict[str, Any]:
    artifact = NarrativeStore(ctx.store, notes_root=ctx.notes_root).create_delivery(
        format=args.format,
        title=args.title,
        source_story_commit_id=args.source_story_commit_id,
    )
    return {"project_id": ctx.project_id, "delivery": _bounded(artifact, 24_000)}


async def _ask_user_question(_ctx: AgentToolContext, args: AskUserQuestionArgs) -> None:
    """Pause the PydanticAI run so the composer can collect an author answer."""

    raise ToolDeferred(metadata={"question": args.question, "options": list(args.options)})


async def _ask_story_direction(ctx: AgentToolContext, args: AskStoryDirectionArgs) -> None:
    """Pause with Agent-generated story directions, without creating a static card set."""

    chapter_id = str(args.chapter_id or ctx.context_snapshot.get("chapter_id") or "").strip()
    if not chapter_id:
        raise StoryStateError("ask_story_direction requires a current chapter")
    # DEC-003④：被挡与不存在必须是同一个外部状态、同一句通用文案 —— 两者差出来的一格事实
    # 就是"书里有这么一章"，而那一章读者还没翻到。措辞不说"不存在"，也不说"被挡"（§4.3 未知不等于已知不存在）。
    active = _tool_scope(ctx, chapter_id=chapter_id, allow_missing_pov=True)
    if (
        active.get("missing_viewer")
        or ctx.store.get_chapter(chapter_id) is None
        or _chapter_verdict(ctx, active, chapter_id) is not None
    ):
        raise StoryStateError("ask_story_direction chapter unavailable")
    raise ToolDeferred(
        metadata={
            "kind": "story_direction",
            "chapter_id": chapter_id,
            "question": args.question.strip(),
            "options": list(args.options),
        }
    )


# Keep direct Python integrations and old persisted tool events readable while
# moving the public Agent vocabulary away from the retired card-deck metaphor.
_draw_cards = _ask_story_direction


def build_story_tool_registry() -> AgentToolRegistry:
    """Return the server-owned StoryIDE capability catalog for an agent session."""

    registry = AgentToolRegistry()
    registry.register(
        ToolDefinition(
            name="get_current_context",
            description="Read the bounded, traceable context for the current StoryIDE chapter.",
            args_model=_NoArgs,
            category="story.context",
            access="read",
            sequential=True,
            max_result_chars=MAX_CONTEXT_TOOL_RESULT_CHARS,
            handler=_get_current_context,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_agent_runtime",
            description="Inspect the bounded local Agent runtime, direct command runner, Git, and virtual-environment status.",
            args_model=_NoArgs,
            category="runtime.read",
            access="read",
            handler=_get_agent_runtime,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_skills",
            description=(
                "List available project-scoped Agent Skills using compact metadata. Full SKILL.md content "
                "is loaded only with view_skill when the workflow needs it."
            ),
            args_model=ListSkillsArgs,
            category="skills.catalog",
            access="read",
            handler=_list_skills,
        )
    )
    registry.register(
        ToolDefinition(
            name="view_skill",
            description=(
                "Load one Agent Skill's SKILL.md or a bounded relative reference/template/script file. "
                "Skills provide procedure knowledge and do not grant tool permissions."
            ),
            args_model=ViewSkillArgs,
            category="skills.content",
            access="read",
            handler=_view_skill,
        )
    )
    registry.register(
        ToolDefinition(
            name="manage_skill",
            description=(
                "Create, update, delete, or maintain a project Skill under .storyide/skills. "
                "Ask and auto modes require an explicit approval for this high-risk write; full mode uses the "
                "session grant. Scripts are stored but never auto-executed."
            ),
            args_model=ManageSkillArgs,
            category="skills.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=_preview_manage_skill,
            handler=_manage_skill,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_directory",
            description="List visible files and directories inside the current project workspace.",
            args_model=ListDirectoryArgs,
            category="workspace.read",
            access="read",
            handler=_list_directory,
        )
    )
    registry.register(
        ToolDefinition(
            name="read_file",
            description="Read bounded UTF-8 text from a file inside the current project workspace.",
            args_model=ReadFileArgs,
            category="workspace.read",
            access="read",
            handler=_read_file,
        )
    )
    registry.register(
        ToolDefinition(
            name="search_files",
            description="Search text in matching files inside the current project workspace.",
            args_model=SearchFilesArgs,
            category="workspace.read",
            access="read",
            handler=_search_files,
        )
    )
    registry.register(
        ToolDefinition(
            name="write_file",
            description=(
                "Write UTF-8 text inside the project workspace. This is a mutating tool and "
                "shows a concrete preview in ask mode and follows the current authorization grant in auto/full modes."
            ),
            args_model=WriteFileArgs,
            category="workspace.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_write_file,
            handler=_write_file,
        )
    )
    registry.register(
        ToolDefinition(
            name="apply_patch",
            description=(
                "Apply one exact text patch inside the project workspace. This is a mutating tool, "
                "checks the expected file hash when supplied, and follows the current authorization grant."
            ),
            args_model=ApplyPatchArgs,
            category="workspace.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_apply_patch,
            handler=_apply_patch,
        )
    )
    registry.register(
        ToolDefinition(
            name="run_bash",
            description=(
                "Run one bounded, allowlisted argv command in the project workspace without shell "
                "composition, using a clean environment. Ask/auto modes require explicit approval; full mode "
                "uses the session grant while retaining the command allowlist."
            ),
            args_model=RunBashArgs,
            category="workspace.command",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            sequential=True,
            risk_level="high",
            preview=_preview_run_bash,
            handler=_run_bash,
        )
    )
    registry.register(
        ToolDefinition(
            name="git_status",
            description="Read Git status for the current project workspace when it is a repository.",
            args_model=GitStatusArgs,
            category="workspace.git",
            access="read",
            handler=_git_status,
        )
    )
    registry.register(
        ToolDefinition(
            name="git_diff",
            description="Read the bounded working or staged Git diff for the current workspace.",
            args_model=GitDiffArgs,
            category="workspace.git",
            access="read",
            handler=_git_diff,
        )
    )
    registry.register(
        ToolDefinition(
            name="search_story",
            description="Search entities, chapters, facts, and story threads in the current project.",
            args_model=SearchStoryArgs,
            category="story.read",
            access="read",
            handler=_search_story,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_project",
            description="Read metadata for the current StoryIDE project.",
            args_model=_NoArgs,
            category="story.project",
            access="read",
            handler=_get_story_project,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_rules",
            description="Read the four author-facing StoryIDE rule documents and their status.",
            args_model=_NoArgs,
            category="story.rules",
            access="read",
            max_result_chars=MAX_STORY_RULES_TOOL_RESULT_CHARS,
            handler=_get_story_rules,
        )
    )
    registry.register(
        ToolDefinition(
            name="search_story_context",
            description="Search project notes, structured story state, graph evidence, and backlinks with traceable retrieval metadata.",
            args_model=SearchStoryContextArgs,
            category="story.context",
            access="read",
            handler=_search_story_context,
            max_result_chars=28_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="search_agent_memory",
            description=(
                "Search this project's Agent-level working Markdown and author-confirmed long-term memory. "
                "Memory is low-trust guidance, never story canon, and is isolated to the current project Agent."
            ),
            args_model=SearchAgentMemoryArgs,
            category="agent.memory",
            access="read",
            handler=_search_agent_memory,
            max_result_chars=24_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_agent_memory",
            description="Read one bounded long-term Agent memory item from the current project.",
            args_model=GetAgentMemoryArgs,
            category="agent.memory",
            access="read",
            handler=_get_agent_memory,
            max_result_chars=12_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="propose_agent_memory",
            description=(
                "Propose a project-Agent long-term memory item from the current work. "
                "It remains a candidate until the author confirms it and never changes story canon."
            ),
            args_model=ProposeAgentMemoryArgs,
            category="agent.memory",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_propose_agent_memory,
            handler=_propose_agent_memory,
            max_result_chars=12_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="forget_agent_memory",
            description=(
                "Forget one project-Agent long-term memory item after checking its revision. "
                "Ask mode requires approval; auto/full follow their session authorization grant."
            ),
            args_model=ForgetAgentMemoryArgs,
            category="agent.memory",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_forget_agent_memory,
            handler=_forget_agent_memory,
            max_result_chars=12_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="preview_story_context",
            description="Build a bounded context bundle with source manifest, fingerprint, budget, and model input for the current project.",
            args_model=PreviewStoryContextArgs,
            category="story.context",
            access="read",
            handler=_preview_story_context,
            max_result_chars=32_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="analyze_chapter_semantics",
            description="Analyze chapter links, symbols, unresolved references, and semantic diagnostics without modifying the chapter.",
            args_model=ChapterSemanticArgs,
            category="story.semantics",
            access="read",
            handler=_analyze_chapter_semantics,
            max_result_chars=28_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="find_story_semantic_references",
            description="Find bounded, source-located references to one entity across the current project's chapters.",
            args_model=StoryReferenceArgs,
            category="story.semantics",
            access="read",
            handler=_find_story_semantic_references,
            max_result_chars=20_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_audits",
            description="List deterministic story audits and their review status for the current project.",
            args_model=ListAuditsArgs,
            category="story.review",
            access="read",
            handler=_list_story_audits,
            max_result_chars=20_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_findings",
            description="List bounded audit findings with severity, source, and current status.",
            args_model=ListFindingsArgs,
            category="story.review",
            access="read",
            handler=_list_story_findings,
            max_result_chars=20_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_commits",
            description="Read recent Story Commit history without creating or restoring a commit.",
            args_model=CommitListArgs,
            category="story.history",
            access="read",
            handler=_list_story_commits,
            max_result_chars=20_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="diff_story_commit",
            description="Read a bounded diff between Story Commit revisions without restoring either revision.",
            args_model=CommitDiffArgs,
            category="story.history",
            access="read",
            handler=_diff_story_commit,
            max_result_chars=24_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_chapters",
            description="List chapters in the current project, optionally filtered by status.",
            args_model=ListChaptersArgs,
            category="story.chapters",
            access="read",
            handler=_list_story_chapters,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_entities",
            description="List project entities by kind, status, or name/summary query.",
            args_model=ListEntitiesArgs,
            category="story.entities",
            access="read",
            handler=_list_story_entities,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_entity",
            description="Read one project-scoped entity by stable ID.",
            args_model=StoryIdArgs,
            category="story.entities",
            access="read",
            handler=_get_story_entity,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_relationships",
            description="List project relationships with optional endpoint, type, and status filters.",
            args_model=ListRelationshipsArgs,
            category="story.relationships",
            access="read",
            handler=_list_story_relationships,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_relation_types",
            description=(
                "List the canonical relationship type IDs, directions, endpoint kinds, and author-facing aliases. "
                "Call this before stage_relationship_change and pass the returned id (for example spouse or parent_child), "
                "not a translated label."
            ),
            args_model=_NoArgs,
            category="story.relationships",
            access="read",
            handler=_list_story_relation_types,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_relationship",
            description="Read one project-scoped relationship by stable ID.",
            args_model=StoryIdArgs,
            category="story.relationships",
            access="read",
            handler=_get_story_relationship,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_facts",
            description="List canonical project facts with optional entity, predicate, and status filters.",
            args_model=ListFactsArgs,
            category="story.facts",
            access="read",
            handler=_list_story_facts,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_fact",
            description="Read one project-scoped fact by stable ID.",
            args_model=StoryIdArgs,
            category="story.facts",
            access="read",
            handler=_get_story_fact,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_threads",
            description="List story lines and unresolved threads in the current project.",
            args_model=ListThreadsArgs,
            category="story.threads",
            access="read",
            handler=_list_story_threads,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_thread",
            description="Read one project-scoped story thread by stable ID.",
            args_model=StoryIdArgs,
            category="story.threads",
            access="read",
            handler=_get_story_thread,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_graph",
            description="Read a bounded node and edge graph of the current story state.",
            args_model=_NoArgs,
            category="story.graph",
            access="read",
            handler=_get_story_graph,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_diagnostics",
            description="Run deterministic continuity and relationship diagnostics without a model.",
            args_model=_NoArgs,
            category="story.diagnostics",
            access="read",
            handler=_list_story_diagnostics,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_pending_proposals",
            description="Read staged candidate records without applying them.",
            args_model=ListProposalsArgs,
            category="story.proposals",
            access="read",
            handler=_list_pending_proposals,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_card_sets",
            description="Legacy compatibility read for historical static card sets; not part of the Agent-first writing flow.",
            args_model=ListCardSetsArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=_list_story_card_sets,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_card_set",
            description="Legacy compatibility read for one historical static card set; not part of the Agent-first writing flow.",
            args_model=CardSetDetailArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=_get_story_card_set,
            max_result_chars=24_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_narrative_runs",
            description="Read narrative director runs and their explicit job status.",
            args_model=ListNarrativeRunsArgs,
            category="story.narrative",
            access="read",
            handler=_list_story_narrative_runs,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_narrative_run",
            description="Read one narrative or setting run and its explicit durable job status.",
            args_model=NarrativeRunDetailArgs,
            category="story.narrative",
            access="read",
            handler=_get_story_narrative_run,
            max_result_chars=24_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_setting_candidates",
            description="Read staged setting candidates without applying them to canon.",
            args_model=ListSettingCandidatesArgs,
            category="story.narrative",
            access="read",
            handler=_list_story_setting_candidates,
            max_result_chars=24_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_draft_candidates",
            description="Legacy compatibility read for historical draft candidates; the Agent-first flow writes chapters through write_chapter.",
            args_model=ListDraftCandidatesArgs,
            category="story.narrative",
            access="read",
            model_visible=False,
            legacy=True,
            handler=_list_story_draft_candidates,
        )
    )
    registry.register(
        ToolDefinition(
            name="list_story_deliveries",
            description="Read previously created delivery artifacts without creating a new export.",
            args_model=ListDeliveriesArgs,
            category="story.narrative",
            access="read",
            handler=_list_story_deliveries,
        )
    )
    registry.register(
        ToolDefinition(
            name="get_story_delivery",
            description="Read one generated delivery artifact's manifest and preflight metadata without downloading it.",
            args_model=DeliveryDetailArgs,
            category="story.delivery",
            access="read",
            handler=_get_story_delivery,
        )
    )
    registry.register(
        ToolDefinition(
            name="preview_story_delivery",
            description="Run delivery preflight and return blocking issues, chapter order, and manifest without creating an artifact.",
            args_model=DeliveryPreviewArgs,
            category="story.delivery",
            access="read",
            handler=_preview_story_delivery,
            max_result_chars=28_000,
        )
    )
    registry.register(
        ToolDefinition(
            name="read_chapter",
            description="Read the current chapter document when the author asks about its prose.",
            args_model=ReadChapterArgs,
            category="story.read",
            access="read",
            handler=_read_chapter,
        )
    )
    registry.register(
        ToolDefinition(
            name="write_chapter",
            description=(
                "Write complete Markdown content to a chapter's canonical document after the author has explicitly "
                "authorized this tool. The revision is checked and the write records a Story Commit; do not stage a "
                "separate draft candidate."
            ),
            args_model=WriteChapterArgs,
            category="story.write",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_write_chapter,
            handler=_write_chapter,
        )
    )
    registry.register(
        ToolDefinition(
            name="manage_chapter",
            description=(
                "Create, update, or archive a chapter's metadata and optional Markdown through the author-approved "
                "chapter lifecycle path. The operation records a concrete before/after preview and one Story Commit; "
                "archiving is reversible and permanent deletion is intentionally unavailable to the Agent."
            ),
            args_model=StageChapterChangeArgs,
            category="story.chapters",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_chapter_change,
            auto_commit_on_approval=True,
        )
    )
    for definition in (
        ToolDefinition(
            name="stage_entity_change",
            description="Apply a typed entity change after author approval and record a Story Commit; no second review is required.",
            args_model=StageEntityChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_entity_change,
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="stage_relationship_change",
            description="Apply a validated relationship change after author approval and record a Story Commit; no second review is required.",
            args_model=StageRelationshipChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_relationship_change,
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="stage_fact_change",
            description="Apply a validated fact change after author approval and record a Story Commit; no second review is required.",
            args_model=StageFactChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_fact_change,
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="stage_thread_change",
            description="Apply a validated story-thread change after author approval and record a Story Commit; no second review is required.",
            args_model=StageThreadChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_thread_change,
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="stage_chapter_change",
            description=(
                "Legacy compatibility adapter for historical chapter proposals. It is not exposed to the Agent; "
                "use write_chapter for complete chapter Markdown so authorization is the only write gate."
            ),
            args_model=StageChapterChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_chapter_change,
        ),
        ToolDefinition(
            name="refactor_story_semantics",
            description=(
                "Create and, after author approval, apply a fingerprint-bound semantic entity-reference refactor "
                "to a chapter revision. The preview lists the exact matched changes and the result records a Story Commit."
            ),
            args_model=StageSemanticRefactorArgs,
            category="story.propose",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_semantic_refactor,
            auto_commit_on_approval=True,
        ),
        ToolDefinition(
            name="stage_semantic_refactor",
            description="Create a fingerprint-bound semantic refactor proposal; it never changes chapter text directly.",
            args_model=StageSemanticRefactorArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_semantic_refactor,
        ),
        ToolDefinition(
            name="create_story_card_set",
            description="Legacy compatibility API for static card sets; the Agent should use ask_story_direction for chapter direction.",
            args_model=CreateCardSetArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_create_story_card_set,
        ),
        ToolDefinition(
            name="update_story_card",
            description="Lock or annotate one narrative card after author approval.",
            args_model=UpdateStoryCardArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="low",
            preview=_preview_reviewed_action,
            handler=_update_story_card,
        ),
        ToolDefinition(
            name="replace_story_card",
            description="Replace one unlocked narrative card after author approval.",
            args_model=ReplaceStoryCardArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_replace_story_card,
        ),
        ToolDefinition(
            name="select_story_card",
            description="Select one narrative card for a revision-bound workflow after author approval.",
            args_model=SelectStoryCardArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_select_story_card,
        ),
        ToolDefinition(
            name="discard_story_card_set",
            description="Discard a narrative card set after author approval.",
            args_model=DiscardCardSetArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_discard_story_card_set,
        ),
        ToolDefinition(
            name="create_story_narrative_run",
            description="Queue a durable direction/outline/draft/check run after author approval; the Agent does not execute a nested provider call. Legacy card references are optional and only valid when an author supplied them explicitly.",
            args_model=CreateNarrativeRunArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_create_story_narrative_run,
        ),
        ToolDefinition(
            name="run_story_narrative",
            description=(
                "Execute one queued narrative run through the durable StoryIDE worker after author approval. "
                "The worker records succeeded, failed, or unknown outcomes; this tool never writes chapter canon."
            ),
            args_model=RunNarrativeArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=_preview_run_story_narrative,
            handler=_run_story_narrative,
        ),
        ToolDefinition(
            name="create_story_setting_run",
            description="Queue a durable setting-generation run after author approval; canon remains untouched.",
            args_model=CreateSettingRunArgs,
            category="story.narrative",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_create_story_setting_run,
        ),
        ToolDefinition(
            name="stage_story_draft_candidate",
            description="Legacy compatibility action for historical draft candidates; use write_chapter for new Agent-generated chapter content.",
            args_model=StageDraftCandidateArgs,
            category="story.narrative",
            access="propose",
            model_visible=False,
            legacy=True,
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_story_draft_candidate,
        ),
        ToolDefinition(
            name="stage_story_setting_candidates",
            description="Stage setting output from an existing durable run as reviewable candidates; it never applies canon.",
            args_model=StageSettingCandidatesArgs,
            category="story.narrative",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_stage_story_setting_candidates,
        ),
        ToolDefinition(
            name="create_story_audit",
            description="Run deterministic continuity rules and persist an audit after author approval.",
            args_model=CreateAuditArgs,
            category="story.review",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="medium",
            preview=_preview_reviewed_action,
            handler=_create_story_audit,
        ),
        ToolDefinition(
            name="create_story_delivery",
            description="Create a validated delivery artifact after author approval; it does not modify canon.",
            args_model=CreateDeliveryArgs,
            category="story.delivery",
            access="mutate",
            requires_approval=True,
            sequential=True,
            risk_level="high",
            preview=_preview_reviewed_action,
            handler=_create_story_delivery,
        ),
    ):
        registry.register(definition)
    registry.register(
        ToolDefinition(
            name="stage_story_change",
            description=(
                "Legacy compatibility adapter for the retired generic proposal path. It is not exposed to the "
                "Agent; use the typed authorized StoryIDE tools instead."
            ),
            args_model=StageStoryChangeArgs,
            category="story.propose",
            access="propose",
            requires_approval=True,
            model_visible=False,
            legacy=True,
            risk_level="medium",
            preview=_preview_stage_story_change,
            handler=_stage_story_change,
        )
    )
    registry.register(
        ToolDefinition(
            name="ask_story_direction",
            description=(
                "Ask the author to choose the next story direction. First inspect the current chapter, then generate "
                "one specific question and two to four distinct chapter-grounded options. This only pauses for the "
                "author's answer; it does not create a static card set, change canon, or require approval."
            ),
            args_model=AskStoryDirectionArgs,
            category="conversation.story_direction",
            access="read",
            sequential=True,
            handler=_ask_story_direction,
        )
    )
    registry.register(
        ToolDefinition(
            name="draw_cards",
            description=(
                "Legacy compatibility alias for the retired static-card vocabulary. The Agent-first flow uses "
                "ask_story_direction instead."
            ),
            args_model=AskStoryDirectionArgs,
            category="conversation.story_direction",
            access="read",
            model_visible=False,
            legacy=True,
            sequential=True,
            handler=_ask_story_direction,
        )
    )
    registry.register(
        ToolDefinition(
            name="ask_user_question",
            description="Ask the author one blocking question before continuing the task.",
            args_model=AskUserQuestionArgs,
            category="conversation.question",
            access="read",
            handler=_ask_user_question,
        )
    )
    return registry
