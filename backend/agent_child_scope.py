"""只读子任务的**资料范围事实**与投影入口（HR01 / R1）。

一个入口、一份判定：委派登记、初始资料投影、孩子自己的读工具、以及新进程恢复，全都从这里拿
「这条引用能不能给模型看、能给到哪一份最小正文」。

* **判定不另造引擎**：本模块调用唯一的 `story_scope_repository.record_scope`（含 AM09 的
  「新普通/自定义资料仅作者可读」闸门与 POV/时点/读者位置三条轴）。这里只做两件别处不该重复的事：
  把 id 归一成「类型 + id」（`StoryStateStore#record_type_of`），以及把结论投影成有界正文。
* **范围事实是服务端算出来的**：`build_scope_fact` 只从父任务已经解析好的快照里取六个键，
  模型参数碰不到它。事实版本化、大小有界、不含凭据与正文，指纹覆盖全部字段。
* **恢复 = 重建同一约束**：`ChildMaterialScope.context_snapshot()` 把同一份 POV/时点还给孩子的
  工具上下文，于是「新进程/迟到结果」按父任务那一刻的范围复核，而不是按会话当前设置。
"""

from __future__ import annotations

import dataclasses
import hashlib
import json
from typing import Any, Callable, Mapping

from .scope_projection import belief_projection_text
from .story_state import StoryStateError
from .story_state_base import COGNITION_BEARING_RECORD_TYPES

#: 事实格式版本。改了取键/含义就要 +1，旧版本事实按「不可核验」处理。
CHILD_SCOPE_FACT_VERSION = 1

#: 允许进事实的快照键：够恢复 POV、知识时点、读者位置与作用域档，且不含任何秘密。
CHILD_SCOPE_FACT_FIELDS: tuple[str, ...] = (
    "scope",
    "chapter_id",
    "viewer_entity_id",
    "viewer_entity_source",
    "story_position_id",
    "reader_position_id",
)

#: 事实里允许出现的键（多一个都算不可核验：不给「顺手夹带」留位置）。
CHILD_SCOPE_FACT_KEYS: frozenset[str] = frozenset(CHILD_SCOPE_FACT_FIELDS) | {
    "version",
    "fingerprint",
}

#: 一份事实的字节上限（超了说明有人在往里夹东西）。
CHILD_SCOPE_FACT_BYTES = 4096

#: 单条资料进子任务上下文的正文上限（未知或小窗口保底值）。
CHILD_MATERIAL_TEXT_LIMIT = 4000
#: 按模型窗口动态缩放时的单条资料正文上限。
CHILD_MATERIAL_TEXT_MAX_LIMIT = 64_000


def material_text_limit(context_window: int | None = None) -> int:
    """按模型 `context_window` 动态计算单条资料投影上限，未知/小窗保底 4,000，大窗封顶 64,000。"""

    if not isinstance(context_window, int) or isinstance(context_window, bool) or context_window <= 16_000:
        return CHILD_MATERIAL_TEXT_LIMIT
    return min(CHILD_MATERIAL_TEXT_MAX_LIMIT, max(CHILD_MATERIAL_TEXT_LIMIT, context_window // 4))

#: POV 档缺视角人物时的拒绝理由（与 `tool_scope` 同一个码）。
POV_VIEWER_REQUIRED = "pov_viewer_required"

#: 孩子拿不到可核验范围事实时的错误码（不按当前默认值/作者档补算）。
CHILD_SCOPE_UNPROVABLE = "child-scope-unprovable"

#: 引用不在本次有效范围内的拒绝码（沿用策略层同一个码）。
CHILD_SCOPE_REFUSED = "material-out-of-scope"

#: 投影白名单：每一类记录只放这些字段的**值**进孩子上下文，别的一律不带。
_PROJECTED_FIELDS: Mapping[str, tuple[str, ...]] = {
    "entity": ("name", "summary"),
    "fact": ("predicate", "object_value"),
    "relationship": ("relation_type",),
    "relationship_episode": ("occurrence", "note"),
    "event": ("title", "summary", "occurrence"),
    "thread": ("title", "summary"),
    "thread_node": ("stage", "note", "occurrence"),
    "chapter": ("title",),
}

#: 版本键（与 `agent_child_runner._material_version` 同一组）。
_VERSION_KEYS: tuple[str, ...] = ("revision_id", "revision", "version", "source_stamp")


def _text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _canonical(payload: Mapping[str, Any]) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def scope_fingerprint(fact: Mapping[str, Any]) -> str:
    """事实指纹：覆盖除指纹本身以外的**全部**字段（改一个键就换指纹）。"""

    body = {key: value for key, value in fact.items() if key != "fingerprint"}
    digest = hashlib.sha256(_canonical(body).encode("utf-8")).hexdigest()
    return f"sha256:{digest}"


def build_scope_fact(
    snapshot: Mapping[str, Any] | None, *, chapter_id: Any = None
) -> dict[str, Any]:
    """从**父任务已解析好的快照**做一份范围事实：只取六个键，缺 `scope` 时保守取 `pov`。"""

    source = snapshot if isinstance(snapshot, Mapping) else {}
    fact: dict[str, Any] = {"version": CHILD_SCOPE_FACT_VERSION}
    for key in CHILD_SCOPE_FACT_FIELDS:
        value = source.get(key)
        if key == "chapter_id" and _text(chapter_id):
            value = chapter_id
        fact[key] = _text(value)
    if fact["scope"] not in {"pov", "author", "project", "reader"}:
        fact["scope"] = "pov"
    fact["fingerprint"] = scope_fingerprint(fact)
    return fact


def verify_scope_fact(raw: Any) -> dict[str, Any] | None:
    """核验一份持久事实：版本、键集合、指纹、大小都对得上才收；否则 `None`（= 不可核验）。"""

    if not isinstance(raw, Mapping) or not raw:
        return None
    fact = {str(key): value for key, value in raw.items()}
    if set(fact) - CHILD_SCOPE_FACT_KEYS:
        return None
    if fact.get("version") != CHILD_SCOPE_FACT_VERSION:
        return None
    if any(not isinstance(fact.get(key), str) for key in CHILD_SCOPE_FACT_FIELDS):
        return None
    if fact.get("scope") not in {"pov", "author", "project", "reader"}:
        return None
    if not _text(fact.get("fingerprint")):
        return None
    if len(_canonical(fact).encode("utf-8")) > CHILD_SCOPE_FACT_BYTES:
        return None
    if scope_fingerprint(fact) != str(fact["fingerprint"]):
        return None
    return fact


@dataclasses.dataclass(frozen=True)
class ChildMaterialScope:
    """一份已核验的范围事实 + 唯一的范围判定：`allowed` / `material` 供宿主直接接线。"""

    store: Any
    fact: Mapping[str, Any]
    context_window: int | None = None
    # Bound only by the host for a chapter review. Never infer a grant from
    # "sequence:..." in a child task's untrusted context snapshot.
    manuscript_reader_chapter_id: str | None = dataclasses.field(default=None, kw_only=True)

    @property
    def fingerprint(self) -> str:
        return _text(self.fact.get("fingerprint"))

    @property
    def scope(self) -> str:
        return _text(self.fact.get("scope")) or "pov"

    @property
    def viewer_entity_id(self) -> str | None:
        return _text(self.fact.get("viewer_entity_id")) or None

    @property
    def at_position_id(self) -> str | None:
        return _text(self.fact.get("story_position_id")) or None

    @property
    def reader_position_id(self) -> str | None:
        return _text(self.fact.get("reader_position_id")) or self.at_position_id

    def context_snapshot(self) -> dict[str, Any]:
        """还给子任务的**同一份**范围（不是会话当前设置，也不带正文/凭据）。"""

        return {key: _text(self.fact.get(key)) for key in CHILD_SCOPE_FACT_FIELDS}

    def _record_type(self, ref: Any) -> str | None:
        resolver = getattr(self.store, "record_type_of", None)
        if callable(resolver):
            try:
                return resolver(str(ref))
            except Exception:  # noqa: BLE001 - 判不动就不给（保守侧）
                return None
        return None

    def decision(self, ref: Any) -> Mapping[str, Any]:
        """这条引用的**完整**判定：`allowed` 与人物认知（`epistemic`/`believed_content`）一起回。

        `verdict()` 只回答「能不能给」，而投影那一支还要用同一份判定把正典值换成人物认知 ——
        两处读同一份结论，不在客户端做第二套过滤。拒绝时回的是一份**不带正文/名称**的答复。
        """

        if self.scope == "reader":
            # 盲读作用域的 fail-closed 隔离墙：拒绝理由里绝不夹带标题、实体名或正文。
            reader_position_id = _text(self.fact.get("reader_position_id"))
            if not reader_position_id:
                return {
                    "allowed": False,
                    "reason": "reader_position_required",
                    "epistemic": "",
                    "believed_content": "",
                }
            if self._record_type(ref) != "chapter":
                return {
                    "allowed": False,
                    "reason": "reader_scope_chapter_only",
                    "epistemic": "",
                    "believed_content": "",
                }
            if self.manuscript_reader_chapter_id and reader_position_id == f"sequence:{self.manuscript_reader_chapter_id}":
                anchor = self.store.get_chapter(self.manuscript_reader_chapter_id)
                reader_position = self._chapter_position(anchor) if anchor else None
                if not (reader_position and reader_position.get("synthetic_sequence")):
                    reader_position = None
            else:
                reader_position = self.store.get_position(reader_position_id)
            if reader_position is None or reader_position.get("ordinal") is None:
                return {
                    "allowed": False,
                    "reason": "reader_position_required",
                    "epistemic": "",
                    "believed_content": "",
                }
            chapter = self.store.get_chapter(str(ref))
            if chapter is None:
                return {
                    "allowed": False,
                    "reason": "reader_scope_chapter_only",
                    "epistemic": "",
                    "believed_content": "",
                }
            chapter_position = self._chapter_position(chapter)
            if chapter_position is None:
                return {
                    "allowed": False,
                    "reason": "reader_scope_future_chapter",
                    "epistemic": "",
                    "believed_content": "",
                }
            if chapter_position.get("synthetic_sequence") or reader_position.get("synthetic_sequence"):
                reader_chapter_id = _text(reader_position.get("chapter_id"))
                if not reader_chapter_id:
                    return {
                        "allowed": False,
                        "reason": "reader_scope_future_chapter",
                        "epistemic": "",
                        "believed_content": "",
                    }
                seq_ids = [str(row.get("id") or "") for row in self.store.chapter_sequence()]
                target_id = str(chapter.get("id") or "")
                if reader_chapter_id not in seq_ids or target_id not in seq_ids:
                    return {
                        "allowed": False,
                        "reason": "reader_scope_future_chapter",
                        "epistemic": "",
                        "believed_content": "",
                    }
                if seq_ids.index(target_id) <= seq_ids.index(reader_chapter_id):
                    return {
                        "allowed": True,
                        "reason": "",
                        "epistemic": "canon",
                        "believed_content": "",
                        "record_type": "chapter",
                    }
                return {
                    "allowed": False,
                    "reason": "reader_scope_future_chapter",
                    "epistemic": "",
                    "believed_content": "",
                }
            try:
                chapter_ordinal = float(chapter_position.get("ordinal"))
                reader_ordinal = float(reader_position["ordinal"])
            except (TypeError, ValueError):
                return {
                    "allowed": False,
                    "reason": "reader_scope_future_chapter",
                    "epistemic": "",
                    "believed_content": "",
                }
            if chapter_ordinal <= reader_ordinal:
                return {
                    "allowed": True,
                    "reason": "",
                    "epistemic": "canon",
                    "believed_content": "",
                    "record_type": "chapter",
                }
            return {
                "allowed": False,
                "reason": "reader_scope_future_chapter",
                "epistemic": "",
                "believed_content": "",
            }

        if self.scope == "pov" and not self.viewer_entity_id:
            # 认不出视角人物时不能把缺值解释成作者/全知范围（`tool_scope` 的 pov_viewer_required
            # 同一条纪律）：不给任何资料，也不给“拒绝理由里夹带内容”的机会。
            return {"allowed": False, "reason": POV_VIEWER_REQUIRED, "epistemic": "", "believed_content": ""}
        record_type = self._record_type(ref)
        if record_type is None:
            return {"allowed": False, "reason": CHILD_SCOPE_REFUSED, "epistemic": "", "believed_content": ""}
        try:
            decided = self.store.record_scope(
                record_type=record_type,
                record_id=str(ref),
                viewer_entity_id=self.viewer_entity_id,
                at_position_id=self.at_position_id,
                reader_position_id=self.reader_position_id,
            )
        except StoryStateError:
            return {"allowed": False, "reason": CHILD_SCOPE_REFUSED, "epistemic": "", "believed_content": ""}
        return {**decided, "record_type": record_type}

    def _chapter_position(self, chapter: Mapping[str, Any]) -> Mapping[str, Any] | None:
        chapter_id = str(chapter.get("id") or "")
        candidates = [
            position
            for position in self.store.list_positions()
            if str(position.get("chapter_id") or "") == chapter_id
        ]
        if candidates:
            return min(
                candidates,
                key=lambda item: (
                    item.get("ordinal") is None,
                    float(item["ordinal"]) if item.get("ordinal") is not None else float("inf"),
                    str(item.get("id") or ""),
                ),
            )
        # Fallback without an explicit position: chapter manuscript order.
        for index, row in enumerate(self.store.chapter_sequence()):
            if str(row.get("id") or "") == chapter_id:
                return {
                    "id": f"sequence:{chapter_id}",
                    "chapter_id": chapter_id,
                    "ordinal": index + 1.0,
                    "synthetic_sequence": True,
                }
        return None

    def reader_chapter_text(self, chapter_id: Any, *, notes_root: Any) -> str | None:
        """Return sanitized reader-facing chapter prose, or ``None`` when not allowed."""

        decision = self.decision(chapter_id)
        if not decision.get("allowed"):
            return None
        from .story_prose_sanitizer import sanitize_prose_for_reader
        from .utils import get_note_content

        chapter = self.store.get_chapter(str(chapter_id))
        if chapter is None:
            return None
        raw = get_note_content(str(notes_root), str(chapter.get("note_path") or "")) or ""
        return sanitize_prose_for_reader(raw).clean_text

    def verdict(self, ref: Any) -> str:
        """`""` = 可给；否则是一条**不带正文/名称**的拒绝理由。"""

        decided = self.decision(ref)
        if decided.get("allowed"):
            return ""
        return _text(decided.get("reason")) or CHILD_SCOPE_REFUSED

    def allowed(self, ref: Any) -> bool:
        """宿主读授权判据（`ReadonlyChildRunner.scope_validator` 的形状）。"""

        return self.verdict(ref) == ""

    def material(self, ref: Any) -> Mapping[str, Any] | None:
        """给模型的那一份最小正文；不在范围内/读不到/投影不出来都回 `None`（按「读不到」处理）。

        POV 档下**允许读**不等于可以读正典正文：人物对这件事的认知可能与正典不同
        （`scope_projection.belief_projection_text` 与工具面/上下文打包层是同一处投影）。
        """

        record_type = self._record_type(ref)
        if record_type is None:
            return None
        decided = self.decision(ref)
        if not decided.get("allowed"):
            return None
        try:
            return self._project(record_type, self._load(record_type, str(ref)), str(ref), decided)
        except Exception:  # noqa: BLE001 - 读不到就当读不到，不把异常正文交给模型
            return None

    def _load(self, record_type: str, record_id: str) -> Mapping[str, Any]:
        from .story_state_base import SCOPE_RECORD_TYPES

        table = SCOPE_RECORD_TYPES[record_type]
        with self.store._connect() as connection:
            row = connection.execute(
                f"SELECT * FROM {table} WHERE id = ? AND project_id = ?",  # noqa: S608 - 白名单表名
                (record_id, self.store.project_id),
            ).fetchone()
        return dict(row) if row is not None else {}

    def _project(
        self,
        record_type: str,
        payload: Mapping[str, Any],
        ref: str,
        decided: Mapping[str, Any] | None = None,
    ) -> Mapping[str, Any] | None:
        fields = _PROJECTED_FIELDS.get(record_type, ())
        limit = material_text_limit(self.context_window)
        canonical = "；".join(
            _text(payload.get(name))
            for name in fields
            if _text(payload.get(name))
        )[:limit]
        belief: tuple[str, str] | None = None
        if self.scope == "pov" and record_type in COGNITION_BEARING_RECORD_TYPES:
            # 允许读 ≠ 读正典：有认知的断言只能给这个人物那一份（投影不出来就失败关闭）。
            belief = belief_projection_text(
                canonical, dict(decided or {}), record_type=record_type
            )
            if belief is None:
                return None
        body = belief[1] if belief is not None else canonical
        version = next(
            (_text(payload.get(key)) for key in _VERSION_KEYS if _text(payload.get(key))),
            "unknown",
        )
        if belief is not None:
            # Never leak canonical title/predicate/name when projecting a character belief.
            name = belief[0] or ref
        else:
            name = (
                _text(payload.get("name"))
                or _text(payload.get("title"))
                or _text(payload.get("predicate"))
                or ref
            )
        result: dict[str, Any] = {
            "ref": ref,
            "record_type": record_type,
            "name": name,
            "summary": body,
            "revision_id": version,
        }
        if belief is not None:
            result["epistemic"] = _text((decided or {}).get("epistemic")) or "believed"
            result["projection"] = "viewer_belief"
        return result


def material_reader(scope: ChildMaterialScope) -> Callable[[str], Mapping[str, Any] | None]:
    """给 `ReadonlyChildRunner` 的资料读取器：与 `scope.allowed` 是**同一份判定**。

    读不回来有两种，性质完全不同，所以这里把**理由**也一起交出去（`explain(ref) -> str`）：

    * 空串 = 这条资料本该能读到，却没读到 → 这是**缺项**，完成度要跟着降级；
    * 非空 = 范围按规则没提供（POV 人物不知道、投影不出来、读不动）→ 这是**范围事实**，
      不是这一跑的缺失，不能拿它把一次完整核查降成 partial。

    不给这个属性时（测试里的 lambda），调用方按「读不到」处理 —— 保守侧。
    """

    def read(ref: str) -> Mapping[str, Any] | None:
        return scope.material(ref)

    read.explain = scope.verdict  # type: ignore[attr-defined]
    return read


def scope_validator(scope: ChildMaterialScope) -> Callable[[str], bool]:
    return scope.allowed


#: 子运行在 `context_snapshot` 里放的引用授权事实键（服务端写，模型参数碰不到）。
CHILD_ARTIFACT_SCOPE_KEY = "_child_artifact_scope"


def child_artifact_scope(context: Any) -> dict[str, Any] | None:
    """从工具调用上下文里读孩子身份（父任务上返回 `None`）。

    它决定一件事：原文落地时给这笔结果签给谁、读回时按谁的授权判。判定依据是**服务端写进快照的
    事实**（`_child_artifact_scope`），不是模型参数，也不是「session 里有没有这份字节」。
    """

    snapshot = getattr(context, "context_snapshot", None)
    if not isinstance(snapshot, Mapping):
        return None
    raw = snapshot.get(CHILD_ARTIFACT_SCOPE_KEY)
    if not isinstance(raw, Mapping):
        return None
    child_run_id = str(raw.get("child_run_id") or "").strip()
    if not child_run_id:
        return None
    return {
        "child_run_id": child_run_id,
        "attempt_id": str(raw.get("attempt_id") or ""),
        "scope_fingerprint": str(raw.get("scope_fingerprint") or ""),
        "call_id": str(raw.get("call_id") or ""),
        "tool_name": str(raw.get("tool_name") or ""),
        "source_version": str(raw.get("source_version") or ""),
    }


__all__ = [
    "CHILD_ARTIFACT_SCOPE_KEY",
    "CHILD_SCOPE_FACT_BYTES",
    "CHILD_SCOPE_FACT_FIELDS",
    "CHILD_SCOPE_FACT_KEYS",
    "CHILD_SCOPE_FACT_VERSION",
    "CHILD_SCOPE_REFUSED",
    "CHILD_SCOPE_UNPROVABLE",
    "POV_VIEWER_REQUIRED",
    "CHILD_MATERIAL_TEXT_LIMIT",
    "CHILD_MATERIAL_TEXT_MAX_LIMIT",
    "ChildMaterialScope",
    "build_scope_fact",
    "child_artifact_scope",
    "material_reader",
    "material_text_limit",
    "scope_fingerprint",
    "scope_validator",
    "verify_scope_fact",
]
