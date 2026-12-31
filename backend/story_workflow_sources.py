"""作者选定来源的验证、冻结与当前性核对（B10）。

作者在蓝图里说「按这份提纲起草 / 审这个候选 / 按采用蓝图起草」时，服务端必须把**那一份**
内容冻结下来，而不是让 worker 在排队之后自己去挑「最近一次成功」。这个模块就是那一次冻结
和随后每一次核对的唯一 owner：

* ``validate_author_workflow_source`` —— 纯形状校验（白名单字段、预算、64 位小写 hex）。
  额外权限/provider/tool 字段一律拒绝：作者引用里没有这些位置。
* ``freeze_workflow_source`` —— 按引用去**真正的 owner** 读内容（候选读候选、提纲读 run、
  蓝图读**已采用版本**），核对 hash 与状态后把内容与指纹一起冻结。读的是服务端的正文，
  不是浏览器发来的文本。
* ``assert_workflow_source_current`` —— 派发前后各核一次：来源被改/被删/不再成功/基础正文
  变了，就报 stale，绝不回退到最新成功（那正是方案里禁止的 latest fallback）。
* ``workflow_result_hash`` —— 结果指纹，走同一个 canonical helper。

冻结内容只进**私有** run/job/turn JSON（worker 的输入），不进面向作者的汇总 DTO。
"""

from __future__ import annotations

import re
from typing import Any, Mapping

from .story_canonical import canonical_bytes, canonical_hash
from .story_documents import content_fingerprint

SCHEMA_VERSION = 1
ID_MAX = 200
REF_BYTES_MAX = 2 * 1024
_HASH_RE = re.compile(r"^[0-9a-f]{64}$")

SOURCE_KINDS = ("candidate_review", "outline_draft", "blueprint_draft")

_ALLOWED_FIELDS: dict[str, tuple[str, ...]] = {
    "candidate_review": ("kind", "chapter_id", "candidate_id", "candidate_hash", "base_revision_id"),
    "outline_draft": ("kind", "chapter_id", "run_id", "result_hash", "base_revision_id"),
    "blueprint_draft": (
        "kind",
        "chapter_id",
        "blueprint_revision_id",
        "blueprint_hash",
        "base_revision_id",
        "book_revision_id",
        "book_hash",
    ),
}


class WorkflowSourceError(Exception):
    """来源引用/冻结/核对失败。``code`` 是稳定的，``status`` 供 HTTP 映射。"""

    code = "workflow_source_invalid"
    status = 400

    def __init__(self, code: str | None = None, message: str = "") -> None:
        super().__init__(message or code or self.code)
        if code:
            self.code = code
        self.message = message or self.code


class WorkflowSourceStale(WorkflowSourceError):
    """来源在排队/派发之后变了：历史结果保留，但不能再当成当前来源。"""

    code = "workflow_source_stale"
    status = 409


class WorkflowSourceUnavailable(WorkflowSourceError):
    """来源不存在、不属于本章、或还没成功。"""

    code = "workflow_source_unavailable"
    status = 409


def workflow_result_hash(result: Mapping[str, Any] | Any) -> str:
    """一次运行结果的内容指纹（同一 canonical helper）。"""

    return canonical_hash(result)


def workflow_outline_text(result: Mapping[str, Any] | Any) -> str:
    """Return the outline from either a legacy result or a worker result envelope."""

    if not isinstance(result, Mapping):
        return ""
    output = result.get("output")
    payload = output if isinstance(output, Mapping) else result
    return str(payload.get("outline") or "")


# --- 形状校验 ------------------------------------------------------------------------


def _text(raw: Any, field: str, *, limit: int = ID_MAX) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise WorkflowSourceError("workflow_source_invalid", f"{field} 缺失或不是文本。")
    value = raw.strip()
    if len(value) > limit:
        raise WorkflowSourceError("workflow_source_invalid", f"{field} 超出长度预算。")
    return value


def _hash(raw: Any, field: str) -> str:
    value = _text(raw, field, limit=64)
    if not _HASH_RE.match(value):
        raise WorkflowSourceError("workflow_source_invalid", f"{field} 必须是 64 位小写十六进制。")
    return value


def _optional_hash(raw: Any, field: str) -> str | None:
    if raw in (None, ""):
        return None
    return _hash(raw, field)


def validate_author_workflow_source(value: Any) -> dict[str, Any]:
    """把浏览器带来的引用规范化；不认识/多余/超预算的字段一律拒绝。"""

    if not isinstance(value, Mapping):
        raise WorkflowSourceError("workflow_source_invalid", "来源引用必须是对象。")
    if len(canonical_bytes(dict(value))) > REF_BYTES_MAX:
        raise WorkflowSourceError("workflow_source_invalid", f"来源引用超过 {REF_BYTES_MAX} 字节预算。")
    kind = _text(value.get("kind"), "kind")
    if kind not in SOURCE_KINDS:
        raise WorkflowSourceError("workflow_source_invalid", "不支持的来源类型。")
    extra = set(value) - set(_ALLOWED_FIELDS[kind])
    if extra:
        # 权限/provider/工具字段没有位置：多给就整份拒绝，而不是静默忽略。
        raise WorkflowSourceError(
            "workflow_source_invalid", f"来源引用含多余字段：{', '.join(sorted(extra))}。"
        )
    normalized: dict[str, Any] = {
        "kind": kind,
        "chapter_id": _text(value.get("chapter_id"), "chapter_id"),
        "base_revision_id": _text(value.get("base_revision_id"), "base_revision_id"),
    }
    if kind == "candidate_review":
        normalized["candidate_id"] = _text(value.get("candidate_id"), "candidate_id")
        normalized["candidate_hash"] = _hash(value.get("candidate_hash"), "candidate_hash")
    elif kind == "outline_draft":
        normalized["run_id"] = _text(value.get("run_id"), "run_id")
        normalized["result_hash"] = _hash(value.get("result_hash"), "result_hash")
    else:
        normalized["blueprint_revision_id"] = _text(
            value.get("blueprint_revision_id"), "blueprint_revision_id"
        )
        normalized["blueprint_hash"] = _hash(value.get("blueprint_hash"), "blueprint_hash")
        normalized["book_revision_id"] = (
            _text(value.get("book_revision_id"), "book_revision_id")
            if value.get("book_revision_id") not in (None, "")
            else None
        )
        normalized["book_hash"] = _optional_hash(value.get("book_hash"), "book_hash")
    return normalized


# --- 冻结 ----------------------------------------------------------------------------


def _chapter(store: Any, chapter_id: str) -> Mapping[str, Any]:
    chapter = store.get_chapter(chapter_id)
    if chapter is None:
        raise WorkflowSourceUnavailable("workflow_source_unavailable", "来源章节不存在或不可见。")
    return chapter


def _goals_fingerprint(chapter: Mapping[str, Any]) -> str:
    contract = chapter.get("contract")
    contract = contract if isinstance(contract, Mapping) else {}
    return canonical_hash({"goals": contract.get("goals") or []})


def _diagnose(chapter: Mapping[str, Any]) -> dict[str, Any]:
    chapter_id = str(chapter.get("id") or "")
    chapter_key = chapter_id or "chapter"
    return {
        "chapter_id": chapter_id,
        "base_revision_id": str(chapter.get("current_revision_id") or ""),
        "base_body_hash": str(chapter.get("content_hash") or ""),
        "goals_fingerprint": _goals_fingerprint(chapter),
    }


def freeze_workflow_source(store: Any, notes_root: Any, ref: Mapping[str, Any]) -> dict[str, Any]:
    """把作者选定的那一份内容读出来并冻结；读的永远是服务端的真实来源。"""

    normalized = validate_author_workflow_source(ref)
    chapter = _chapter(store, str(normalized["chapter_id"]))
    base = _diagnose(chapter)
    if normalized["base_revision_id"] != base["base_revision_id"]:
        raise WorkflowSourceStale(
            "workflow_source_stale", "章节正文已经不是这条来源所基于的版本；请重新选择来源。"
        )
    snapshot: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "source_kind": normalized["kind"],
        "project_id": store.project_id,
        **base,
    }

    if normalized["kind"] == "candidate_review":
        from .story_narrative import NarrativeStore

        candidate = NarrativeStore(store, notes_root=notes_root).get_candidate(str(normalized["candidate_id"]))
        if str(candidate.get("chapter_id") or "") != base["chapter_id"]:
            raise WorkflowSourceUnavailable("workflow_source_unavailable", "候选不属于本章。")
        if candidate.get("status") != "staged" or (candidate.get("freshness") or {}).get("state") == "stale":
            raise WorkflowSourceStale("workflow_source_stale", "候选或其生成依据已变化，请重新选择待审稿。")
        current_hash = str(candidate.get("content_hash") or content_fingerprint(str(candidate.get("content") or "")))
        if current_hash != normalized["candidate_hash"]:
            raise WorkflowSourceStale("workflow_source_stale", "候选内容已变化；请重新选择来源。")
        snapshot.update({
            "source_id": str(candidate["id"]),
            "source_hash": current_hash,
            "candidate_status": str(candidate.get("status") or ""),
            "source_body": str(candidate.get("content") or ""),
        })
        return snapshot

    if normalized["kind"] == "outline_draft":
        from .story_narrative import NarrativeStore

        run = NarrativeStore(store).get_run(str(normalized["run_id"]), sync_job=False)
        if str(run.get("chapter_id") or "") != base["chapter_id"]:
            raise WorkflowSourceUnavailable("workflow_source_unavailable", "提纲运行不属于本章。")
        if str(run.get("kind") or "") != "outline" or str(run.get("status") or "") != "succeeded":
            raise WorkflowSourceUnavailable("workflow_source_unavailable", "这条运行不是成功的提纲成果。")
        result = run.get("result")
        result = result if isinstance(result, Mapping) else {}
        result_hash = workflow_result_hash(result)
        if result_hash != normalized["result_hash"]:
            raise WorkflowSourceStale("workflow_source_stale", "提纲结果已变化；请重新选择来源。")
        snapshot.update({
            "source_id": str(run["id"]),
            "source_hash": result_hash,
            "source_outline": workflow_outline_text(result),
        })
        return snapshot

    from .story_blueprint_service import BlueprintService

    service = BlueprintService(store)
    scope_key = f"chapter:{base['chapter_id']}"
    current = service.current(scope_key)
    if current.get("adopted_revision_id") != normalized["blueprint_revision_id"]:
        raise WorkflowSourceStale(
            "workflow_source_stale", "本章采用蓝图已变化；请重新选择来源（工作副本不能当采用版本）。"
        )
    if current.get("alignment") != "adopted" or current.get("content_hash") != normalized["blueprint_hash"]:
        raise WorkflowSourceStale("workflow_source_stale", "采用蓝图与引用不一致；请重新选择来源。")
    book_revision_id = current["target_ref"].get("book_revision_id")
    if str(normalized.get("book_revision_id") or "") != str(book_revision_id or ""):
        raise WorkflowSourceStale("workflow_source_stale", "全书蓝图依赖已变化；请重新选择来源。")
    book_current = service.current("book")
    snapshot.update({
        "source_id": str(current["adopted_revision_id"]),
        "source_hash": str(current["content_hash"]),
        "source_blueprint": current["content"],
        # 全书计划作为**参考层**随冻结一起存：生成时不再回头读「现在」的全书版本。
        "source_book_plan": None if book_current["alignment"] == "empty" else book_current["content"],
        "book_revision_id": book_revision_id,
        "book_hash": current["target_ref"].get("book_hash"),
    })
    return snapshot


# --- 当前性核对 ----------------------------------------------------------------------


def assert_workflow_source_current(store: Any, notes_root: Any, snapshot: Mapping[str, Any]) -> None:
    """派发前核对一遍：任何一项对不上就 stale，不回退、不换源。"""

    if not snapshot:
        return
    if int(snapshot.get("schema_version") or 0) != SCHEMA_VERSION:
        raise WorkflowSourceStale("workflow_source_stale", "冻结来源的协议版本不受支持。")
    chapter = _chapter(store, str(snapshot.get("chapter_id") or ""))
    base = _diagnose(chapter)
    for field in ("base_revision_id", "base_body_hash", "goals_fingerprint"):
        if str(snapshot.get(field) or "") != str(base[field] or ""):
            raise WorkflowSourceStale("workflow_source_stale", f"{field} 已变化；请重新选择来源。")

    kind = str(snapshot.get("source_kind") or "")
    try:
        current = freeze_workflow_source(store, notes_root, {
            "kind": kind,
            "chapter_id": snapshot.get("chapter_id"),
            "base_revision_id": snapshot.get("base_revision_id"),
            **(
                {"candidate_id": snapshot.get("source_id"), "candidate_hash": snapshot.get("source_hash")}
                if kind == "candidate_review"
                else {"run_id": snapshot.get("source_id"), "result_hash": snapshot.get("source_hash")}
                if kind == "outline_draft"
                else {
                    "blueprint_revision_id": snapshot.get("source_id"),
                    "blueprint_hash": snapshot.get("source_hash"),
                    "book_revision_id": snapshot.get("book_revision_id"),
                    "book_hash": snapshot.get("book_hash"),
                }
            ),
        })
    except WorkflowSourceError:
        raise
    if str(current.get("source_hash") or "") != str(snapshot.get("source_hash") or ""):
        raise WorkflowSourceStale("workflow_source_stale", "来源内容已变化；请重新选择来源。")


__all__ = [
    "SCHEMA_VERSION",
    "SOURCE_KINDS",
    "WorkflowSourceError",
    "WorkflowSourceStale",
    "WorkflowSourceUnavailable",
    "validate_author_workflow_source",
    "freeze_workflow_source",
    "assert_workflow_source_current",
    "workflow_result_hash",
    "workflow_outline_text",
]
