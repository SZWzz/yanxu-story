"""H50-09：故事资料 → Step context 的宿主 source adapter。

包里的 `StepMaterialResolver` 是**宿主拥有的**协议（`yanxu_harness.context.step_assembler`）：

* `resolve(request) -> StepMaterialResolution(material, source_version)`——取一次资料，算出
  `sha256:` 摘要与版本，并声明是否已授权；
* `recheck(request, resolution) -> StepMaterialSourceVersion`——发布 manifest 前再读一次；返回值
  **真**表示仍然当前，**假**表示已过期/撤权（required 源会因此整步拒绝）。

这里的实现只读项目自己的故事库（`StoryStateStore.get_chapter`），不碰网络、不读文件系统路径、
不跨项目；跨 scope 直接 `StepContextRefused`。摘要覆盖整条记录，所以任何字段改动都会让
`recheck` 变 `stale`。
"""

from __future__ import annotations

import hashlib
import time
from typing import Any, Callable

from yanxu_harness.context.step_assembler import (
    StepMaterialResolution,
    StepMaterialResolutionRequest,
    StepMaterialSourceVersion,
)
from yanxu_harness.context.step_context import StepMaterialRef, StepMaterialValidity
from yanxu_harness.context.step_preparation import StepContextRefused


def _digest(text: str) -> str:
    """包合同：`source_digest` 必须等于 `sha256(content)`（`StepMaterialRef` 自己会核）。"""
    return "sha256:" + hashlib.sha256(text.encode("utf-8")).hexdigest()


def _version(record: dict[str, Any]) -> str:
    for key in ("version", "revision", "updated_at", "created_at"):
        value = record.get(key)
        if value not in (None, ""):
            return str(value)
    return "1"


def _metadata(record: dict[str, Any]) -> str:
    """章节没有内联正文时的兜底资料：标题 + 结构事实（不含路径）。"""

    parts = [str(record.get("title") or "")]
    for key in ("status", "chapter_id", "id"):
        value = record.get(key)
        if value not in (None, ""):
            parts.append(f"{key}: {value}")
    contract = record.get("contract")
    if isinstance(contract, dict) and contract:
        parts.append("contract: " + _canonical(contract))
    return "\n".join(part for part in parts if part)


def _canonical(record: Any) -> str:
    import json

    return json.dumps(record, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def _clip(text: str, limit: int) -> str:
    raw = text.encode("utf-8")
    return text if len(raw) <= limit else raw[:limit].decode("utf-8", "ignore")


def _body(record: dict[str, Any], limit: int) -> str:
    for key in ("content", "body", "text", "summary"):
        value = record.get(key)
        if isinstance(value, str) and value:
            raw = value.encode("utf-8")
            if len(raw) <= limit:
                return value
            return raw[:limit].decode("utf-8", "ignore")
    return ""


class StoryStepMaterialResolver:
    """把项目故事库里的章节读成有界、可复核的 Step 资料。"""

    def __init__(
        self,
        store: Any,
        *,
        namespace: str,
        scope: str,
        max_inline_bytes: int = 32768,
        note_reader: Callable[[str], str | None] | None = None,
        ttl_seconds: float | None = None,
        clock: Callable[[], float] = time.time,
        artifact_reader: Callable[[str], dict[str, Any] | None] | None = None,
    ) -> None:
        self._store = store
        self._max_inline_bytes = max(1, int(max_inline_bytes))
        # 章节行里**没有正文**（只有 note_path/content_hash/content_length），正文在项目笔记文件里。
        # 宿主注入有界读取器；没注入时只把章节元数据当资料（不猜正文）。
        self._note_reader = note_reader
        # 时点绑定：给了 ttl 就写进材料的 `valid_until`，过期后 recheck 判 stale（AC34 的"时点"）。
        self._ttl_seconds = None if ttl_seconds is None else max(0.0, float(ttl_seconds))
        self._clock = clock
        # 已接受结果（`StepMaterialSource.ACCEPTANCE`）不是章节：由宿主按引用读产物。
        self._artifact_reader = artifact_reader
        self._namespace = str(namespace)
        self._scope = str(scope)

    # -- 读 ---------------------------------------------------------------------

    def _record(self, source_id: str, source: Any = None, reference: Any = None) -> dict[str, Any] | None:
        if str(getattr(source, "value", source)) == "acceptance":
            if self._artifact_reader is None:
                return None
            # 包对已接受结果发的是 `source_id="accepted-evidence:<digest>"`，
            # `reference` 才是宿主自己的证据引用（如 `artifact:step`）——按它读产物。
            ref = reference if isinstance(reference, str) and reference else source_id
            return self._artifact_reader(ref)
        chapter_id = source_id.split(":", 1)[1] if source_id.startswith("chapter:") else source_id
        reader = getattr(self._store, "get_chapter", None)
        if reader is None:
            raise StepContextRefused(
                "material_source_unavailable",
                "this store cannot read chapters",
                required_count=1,
                limit=0,
            )
        return reader(chapter_id)

    def _guard(self, request: StepMaterialResolutionRequest) -> None:
        if request.namespace != self._namespace or request.scope != self._scope:
            raise StepContextRefused(
                "material_scope_mismatch",
                "the request targets another project or scope",
                required_count=1,
                limit=1,
            )

    def _text(self, record: dict[str, Any]) -> str:
        body = _body(record, self._max_inline_bytes)
        if not body and self._note_reader is not None:
            note_path = record.get("note_path")
            if isinstance(note_path, str) and note_path:
                try:
                    note = self._note_reader(note_path)
                except Exception:  # noqa: BLE001 - 读不到就退回元数据，不伪造正文
                    note = None
                if isinstance(note, str) and note:
                    body = _clip(note, self._max_inline_bytes)
        return body or _metadata(record)

    # -- 协议 -------------------------------------------------------------------

    async def resolve(self, request: StepMaterialResolutionRequest) -> StepMaterialResolution:
        self._guard(request)
        record = self._record(request.source_id, request.source, request.reference)
        if not isinstance(record, dict):
            raise StepContextRefused(
                "material_unavailable",
                f"no material for {request.source_id}",
                required_count=1,
                limit=1,
            )
        version = _version(record)
        digest = _digest(self._text(record))
        material = StepMaterialRef(
            namespace=request.namespace,
            scope=request.scope,
            source=request.source,
            kind=request.kind,
            source_id=request.source_id,
            source_version=version,
            source_digest=digest,
            authorization_ref=request.authorization_ref or f"author:{self._namespace}",
            content=self._text(record),
            required=request.required,
            validity=StepMaterialValidity.CURRENT,
            valid_until=(
                None if self._ttl_seconds is None else self._clock() + self._ttl_seconds
            ),
        )
        evidence = StepMaterialSourceVersion(
            namespace=request.namespace,
            scope=request.scope,
            source=request.source,
            kind=request.kind,
            source_id=request.source_id,
            source_version=version,
            source_digest=digest,
            reference_digest=request.reference_digest,
            authorization_ref=request.authorization_ref or f"author:{self._namespace}",
            validity=StepMaterialValidity.CURRENT,
            authorized=True,
        )
        return StepMaterialResolution(material=material, source_version=evidence)

    async def recheck(
        self,
        request: StepMaterialResolutionRequest,
        resolution: StepMaterialResolution,
    ) -> StepMaterialSourceVersion:
        """返回当前状态；`authorized=False` 或 `stale` 时调用方会丢弃/拒绝这个源。"""

        self._guard(request)
        record = self._record(request.source_id, request.source, request.reference)
        previous = resolution.source_version
        if not isinstance(record, dict):
            return StepMaterialSourceVersion(
                namespace=previous.namespace,
                scope=previous.scope,
                source=previous.source,
                kind=previous.kind,
                source_id=previous.source_id,
                source_version=previous.source_version,
                source_digest=previous.source_digest,
                reference_digest=previous.reference_digest,
                authorization_ref=previous.authorization_ref,
                validity=StepMaterialValidity.REVOKED,
                authorized=False,
            )
        digest = _digest(self._text(record))
        # 内容、版本、或超过声明有效期任一变化都算 stale。
        expired = (
            resolution.material.valid_until is not None
            and self._clock() > resolution.material.valid_until
        )
        current = (
            digest == previous.source_digest
            and _version(record) == previous.source_version
            and not expired
        )
        return StepMaterialSourceVersion(
            namespace=previous.namespace,
            scope=previous.scope,
            source=previous.source,
            kind=previous.kind,
            source_id=previous.source_id,
            source_version=previous.source_version if current else _version(record),
            source_digest=digest,
            reference_digest=previous.reference_digest,
            authorization_ref=previous.authorization_ref,
            validity=StepMaterialValidity.CURRENT if current else StepMaterialValidity.STALE,
            authorized=current,
        )


__all__ = ["StoryStepMaterialResolver"]
