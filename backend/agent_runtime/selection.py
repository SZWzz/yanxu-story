"""0.6.0 P09 第 3 片（3a）：给定会话形状，判出这一回合交给哪个引擎。

§5.3 的五条要求全都落在这里，因为它们一旦散进服务层的分支里，「失败后不许换引擎重跑」
就成了谁都能顺手改掉的一句话。本模块**只读不写**：它给 `bind`，写库由调用方做，
所以同一个会话可以被反复问而不改变任何状态。

「这会话有没有旧状态」直接问 `history.has_legacy_state` —— 迁移器与判据必须用同一把尺子，
否则会出现「迁移器跳过它、判据却当它是新会话」这种两边各自成立、合起来丢历史的情形。

依赖方向：判据读 store 的公开面（`bound_engine` / `load_history_envelope`），store 不认识判据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from backend.agent_runtime.history import HISTORY_SCHEMA_VERSION, has_legacy_state
from backend.agent_store import AGENT_CORE_ENGINE

# 本构建能读的 envelope 版本。只列一个：没有「顺手兼容下一版」这回事 ——
# 出现更高版本就走阻塞，让数据等着被显式处理（§5.3 倒数第 1 条）。
SUPPORTED_HISTORY_SCHEMA_VERSIONS: tuple[int, ...] = (HISTORY_SCHEMA_VERSION,)


@dataclass(frozen=True)
class EngineDecision:
    """`run` 给引擎；`migrate` 谁都不给，先迁再说；`blocked` 停下来并带原因。"""

    engine: str | None
    action: str
    reason: str
    detail: str = ""
    bind: str | None = None


def decide_engine(
    store: Any,
    session_id: str,
    *,
    supported_schema_versions: tuple[int, ...] = SUPPORTED_HISTORY_SCHEMA_VERSIONS,
) -> EngineDecision:
    """会话引擎判定。

    顺序是有意的：**读不动的 schema 优先于绑定**。绑定挡得住「失败后换引擎重跑」，
    挡不住「这份历史根本读不了」—— 后者只能停下来，换个引擎也读不动。

    P10 起本构建只有一个模型循环，所以「跑不了」不再有一个兜底引擎可退：
    带旧原文的会话得到 `migrate`（先迁，迁完才谈绑定），迁不动的得到 `blocked`。
    """
    bound = store.bound_engine(session_id)  # 别的项目的会话在这一行就 KeyError
    envelope = store.load_history_envelope(session_id)
    if envelope is not None:
        schema_version = int(envelope.get("schema_version") or 0)
        if schema_version not in supported_schema_versions:
            return EngineDecision(
                engine=None,
                action="blocked",
                reason="unsupported_schema_version",
                detail=(
                    f"envelope schema_version={schema_version}，本构建只读 "
                    f"{sorted(supported_schema_versions)}：保数据不降级，也不换引擎绕过去"
                ),
            )
    if bound == AGENT_CORE_ENGINE:
        return EngineDecision(engine=bound, action="run", reason="bound")
    if bound:
        # 绑在一个本构建已经没有的引擎上：那不是「另一个可跑的引擎」，而是一个不存在的执行体。
        # 换掉这格绑定需要 envelope 里那份已验证的迁移记录，所以先要迁移。
        return EngineDecision(
            engine=None,
            action="migrate",
            reason="bound_to_removed_engine",
            detail=f"会话绑在 {bound}，本构建没有这个引擎；迁成之后由 store 的审计门重绑",
        )
    if envelope is None:
        if not has_legacy_state(store.migration_inputs(session_id)):
            return EngineDecision(
                engine=AGENT_CORE_ENGINE, action="run", reason="new_session", bind=AGENT_CORE_ENGINE
            )
        return EngineDecision(engine=None, action="migrate", reason="not_migrated")
    if str(envelope.get("status") or "") == "migrated":
        return EngineDecision(
            engine=AGENT_CORE_ENGINE, action="run", reason="migrated", bind=AGENT_CORE_ENGINE
        )
    return EngineDecision(
        engine=None,
        action="blocked",
        reason="migration_blocked",
        detail=str(envelope.get("reason") or ""),
    )
