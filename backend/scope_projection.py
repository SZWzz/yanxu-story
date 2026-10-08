"""范围裁后投影的那条**纯规则**：哪些行算"被范围挡下"、模型保留哪级缺口摘要、哪些标量算隐藏数量。

DEC-004（2026-09-27 经 `#DEV-20260927-033` 澄清）把"产出最终可见投影并对它算内容指纹"归给打包层，
而网关还要留一道幂等防御校验 ⇒ 同一份规则有两个消费者。规则写两遍一定会分叉，
分叉的后果就是"送出去的材料"与"材料指纹"不匹配，所以这里只有一份，两边都 import 它。
本模块不含判定、不读库、不碰存储层：它只做"这份清单已经标好的裁后形状"。
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

# 打包层 `#_omitted` 写上去的身份五格：稳定 id、名字/标题、文件路径、段内位置、内容指纹
SCOPE_ROW_IDENTITY_KEYS: tuple[str, ...] = (
    "source_id",
    "label",
    "path",
    "locator",
    "content_fingerprint",
    "revision_id",
)

SCOPE_OMITTED_CODE = "scope"

# 打包层里等于"精确隐藏数量"的那两个标量：`omitted_count` 直接数出藏了几块，
# `candidate_count` 是"含被挡那些的候选池大小"，两者都能被模型用来反推隐藏材料的量
HIDDEN_BUDGET_SCALAR_KEYS: tuple[str, ...] = ("omitted_count", "candidate_count")

_BELIEF_LABELS = {
    "confirmed": "知道",
    "believed": "相信",
    "misbelieved": "误解",
    "doubted": "怀疑",
}


def belief_projection_text(
    canonical_text: str,
    verdict: Mapping[str, Any],
    *,
    record_type: str,
) -> tuple[str, str] | None:
    """Return the POV-safe label and body for an allowed cognition-bearing record.

    An allowed scope verdict is not permission to send its canonical row verbatim:
    a character may have a belief, doubt, or misconception that differs from canon.
    For uncertain stances, an absent projection fails closed instead of falling back
    to the canonical title, summary, or body.
    """

    purpose = str(verdict.get("purpose") or "")
    if purpose and purpose != "pov_generation":
        return None
    epistemic = str(verdict.get("epistemic") or "")
    label = _BELIEF_LABELS.get(epistemic)
    if label is None:
        return None
    belief = str(verdict.get("believed_content") or "").strip()
    if belief:
        body = belief
    elif epistemic == "confirmed":
        body = str(canonical_text or "").strip()
    else:
        return None
    if not body:
        return None
    return f"人物认知（{label}）", f"人物认知状态：{label}（{epistemic}）\n{body}"


def project_cognitive_record(
    payload: Mapping[str, Any],
    verdict: Mapping[str, Any],
    *,
    record_type: str,
    record_id: str,
    canonical_text: str = "",
) -> dict[str, Any] | None:
    """Replace a canonical tool/history row with its minimal POV belief projection."""

    projection = belief_projection_text(canonical_text, verdict, record_type=record_type)
    if projection is None:
        return None
    _label, body = projection
    result = {
        key: payload[key]
        for key in ("id", "project_id", "revision_id")
        if key in payload
    }
    result.update(
        {
            "id": record_id,
            "record_type": record_type,
            "epistemic": str(verdict.get("epistemic") or ""),
            "belief": str(verdict.get("believed_content") or "").strip() or body.split("\n", 1)[-1],
            "content": body,
        }
    )
    return result


def is_scope_omitted(row: Any) -> bool:
    """认行**只按打包层自己那个 `omitted_code` 标记**，不在这里重跑一遍判定。

    范围口径只有一处 owner（`StoryStateStore.record_scope`）；在这儿再判一次就是第二份实现。
    """

    return isinstance(row, Mapping) and str(row.get("omitted_code") or "") == SCOPE_OMITTED_CODE


def trim_scope_rows(rows: Iterable[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    """模型面按类型/理由合并缺口；完整原始行按序交回作者侧审计。"""

    materialized = list(rows)
    scope_source_ids = {
        str(row.get("source_id") or "")
        for row in materialized
        if is_scope_omitted(row) and str(row.get("source_id") or "")
    }
    kept: list[Any] = []
    marked: list[dict[str, Any]] = []
    scope_summaries: dict[tuple[str, str], dict[str, Any]] = {}
    for row in materialized:
        if is_scope_omitted(row):
            marked.append(dict(row))
            # An omitted row is an audit record, not an individually exposed source.
            # Keep only the coarse kind/reason signal and deduplicate equal signals so
            # counts, priority shifts, labels, paths and fingerprints stay author-only.
            group = (str(row.get("type") or ""), str(row.get("omitted_reason") or row.get("reason") or ""))
            scope_summaries.setdefault(
                group,
                {
                    **({"type": row["type"]} if "type" in row else {}),
                    **({"omitted_code": row["omitted_code"]} if "omitted_code" in row else {}),
                    **({"omitted_reason": row["omitted_reason"]} if "omitted_reason" in row else {}),
                    **({"reason": row["reason"]} if "reason" in row and "omitted_reason" not in row else {}),
                },
            )
        elif (
            isinstance(row, Mapping)
            and str(row.get("omitted_code") or "") == "excluded_by_author"
            and str(row.get("source_id") or "") in scope_source_ids
        ):
            # Keep the author's exclusion explanation in the author preview, but do not
            # let it restore the identity of a source already withheld by the POV gate.
            continue
        else:
            kept.append(row)
    return kept + [scope_summaries[key] for key in sorted(scope_summaries)], marked


def visible_projection(rows: Iterable[Any]) -> list[Any]:
    """模型将会看到的那份投影（幂等：对已裁过的结果再裁一次，不该再改任何字段）。"""

    return trim_scope_rows(rows)[0]
