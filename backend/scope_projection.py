"""范围裁后投影的那条**纯规则**：哪些行算"被范围挡下"、摘哪几格、哪些标量算隐藏数量。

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
)

SCOPE_OMITTED_CODE = "scope"

# 打包层里等于"精确隐藏数量"的那两个标量：`omitted_count` 直接数出藏了几块，
# `candidate_count` 是"含被挡那些的候选池大小"，两者都能被模型用来反推隐藏材料的量
HIDDEN_BUDGET_SCALAR_KEYS: tuple[str, ...] = ("omitted_count", "candidate_count")


def is_scope_omitted(row: Any) -> bool:
    """认行**只按打包层自己那个 `omitted_code` 标记**，不在这里重跑一遍判定。

    范围口径只有一处 owner（`StoryStateStore.record_scope`）；在这儿再判一次就是第二份实现。
    """

    return isinstance(row, Mapping) and str(row.get("omitted_code") or "") == SCOPE_OMITTED_CODE


def trim_scope_rows(rows: Iterable[Any]) -> tuple[list[Any], list[dict[str, Any]]]:
    """摘身份、留理由；被摘下来的原始行按序交回去（作者侧审计读的就是那一份）。"""

    kept: list[Any] = []
    marked: list[dict[str, Any]] = []
    for row in rows:
        if is_scope_omitted(row):
            marked.append(dict(row))
            kept.append({key: value for key, value in row.items() if key not in SCOPE_ROW_IDENTITY_KEYS})
        else:
            kept.append(row)
    return kept, marked


def visible_projection(rows: Iterable[Any]) -> list[Any]:
    """模型将会看到的那份投影（幂等：对已裁过的结果再裁一次，不该再改任何字段）。"""

    return trim_scope_rows(rows)[0]
