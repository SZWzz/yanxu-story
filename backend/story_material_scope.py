"""新普通资料与自定义资料的默认模型范围（AM09）。

默认**仅作者查阅**：`generic` 条目与自定义类型条目一律不进模型输入，而且**不因为“作者档”放行**
（与 DEC-007 的 `private` 同一纪律：作者能在界面里读，模型不能读）。

判定不另立引擎：这里只给出一个**固定结论**（allowed/reason），由唯一范围判定
（`story_scope_repository.record_scope`）消费；工具、历史、上下文打包与检索资格都走那一条路，
所以不会有第二处“谁知道这条能不能给模型看”的答案。

结论里**不带**名字、正文、标签，也不报“隐藏了多少条” —— 一旦带上，这些数字本身就成了
模型可以读到的信号（`tests/test_story_material_scope.py` 拿 sentinel 钉住这一点）。
"""

from __future__ import annotations

from typing import Any

#: 结论里的固定理由：一句话，不随条目内容变化（也正因此不泄露任何东西）。
MATERIAL_MODEL_EXCLUSION_REASON = "author-only material is excluded from model input by default"

#: 作者资料的四个文档（AM12 会落地它们的读写映射；这里先把名字定死，
#: 免得“统一文本 owner”到时候各自拼一份）。
AUTHOR_MATERIAL_DOCUMENTS: tuple[str, ...] = (
    "自定义资料.md",
    "资料类型.md",
    "资料扩展.md",
    "资料模板.md",
)

#: 自定义类型绑定表（AM10 落地）。表不在时这里跳过，落地后自动生效——不留“等以后再接”的坑。
BINDINGS_TABLE = "story_material_bindings"


def is_author_material_document(name: str) -> bool:
    """这份文档是不是作者资料（默认不进模型输入）。按路径的最后一段比名字。"""

    clean = str(name or "").replace("\\", "/").strip()
    if not clean:
        return False
    return clean.rsplit("/", 1)[-1] in AUTHOR_MATERIAL_DOCUMENTS


def _table_exists(connection: Any, table: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def is_model_excluded_entity(kind: Any, *, has_binding: bool) -> bool:
    """Return the shared author-only model gate for a material entity."""

    return str(kind or "").strip().lower() == "generic" or has_binding


def material_model_decision(store: Any, record_type: str, record_id: str) -> dict[str, Any] | None:
    """只处理 `generic` 条目与自定义绑定；其余返回 `None`，交给既有范围规则。

    返回的结论刻意只有两个字段：`allowed` 与 `reason`。
    """

    clean_type = str(record_type or "").strip().lower()
    if clean_type != "entity":
        return None
    clean_id = str(record_id or "").strip()
    if not clean_id:
        return None
    with store._connect() as connection:
        row = connection.execute(
            "SELECT kind FROM entities WHERE id = ? AND project_id = ?",
            (clean_id, store.project_id),
        ).fetchone()
        if row is None:
            return None
        kind = str(row["kind"] or "").strip().lower()
        if is_model_excluded_entity(kind, has_binding=False):
            # 缺绑定也拒绝：默认安全的一支不能靠“有绑定行”才成立。
            return {"allowed": False, "reason": MATERIAL_MODEL_EXCLUSION_REASON}
        if not _table_exists(connection, BINDINGS_TABLE):
            return None
        binding = connection.execute(
            f"SELECT type_id, model_policy FROM {BINDINGS_TABLE}"  # noqa: S608 - 常量表名
            " WHERE project_id = ? AND entity_id = ?",
            (store.project_id, clean_id),
        ).fetchone()
        if is_model_excluded_entity(kind, has_binding=binding is not None):
            policy = str(binding["model_policy"] or "").strip().lower()
            if policy != "author_only":
                # 首版只有 author_only 一种绑定策略；出现别的值也不默认放行。
                return {"allowed": False, "reason": MATERIAL_MODEL_EXCLUSION_REASON}
            return {"allowed": False, "reason": MATERIAL_MODEL_EXCLUSION_REASON}
        return None


MATERIAL_DOCUMENT_MODEL_EXCLUSION_REASON = (
    "author-material documents are excluded from model input by default"
)


def model_input_exclusion(relative: str) -> str | None:
    """模型输入的笔记资格：作者资料文档返回**固定理由**，其余返回 `None`。

    检索层该调它（两行接入，见 D 阶段验收 §2.2）：名单与理由只有一份，且理由里
    没有文档名/正文/计数 —— 与 `material_model_decision` 同一套纪律。
    """

    if is_author_material_document(relative):
        return MATERIAL_DOCUMENT_MODEL_EXCLUSION_REASON
    return None
