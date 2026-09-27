"""DEC-005 那一族"判不动的项目自由文本"在磁盘上的形状：项目技能整棵子树 + 四份作者规则文档。

两条口径各自已有 owner（`#backend/agent_skills.py#project_skill_roots` 与
`#backend/story_knowledge.py#story_rule_document_paths`），本模块只把它们**合成一份**给两个消费者：
网关的工具面（`#backend/agent_tools.py#_hidden_project_text_paths`）与打包层的装行判定
（`#backend/context_prep.py#_apply_scope`）。写两遍一定会分叉，片 33 量到的分叉就是
"工具面挡住了原文、包里照样整份带着"。
本模块不判"这一趟算不算被过滤"（那一格在 `_project_skill_material_hidden`），只答"被过滤时哪些路径算项目自由文本"。
"""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from .agent_skills import project_skill_roots
from .story_knowledge import story_rule_document_paths


def project_free_text_paths(notes_root: str | Path, workspace_root: str | Path | None = None) -> tuple[Path, ...]:
    """这一趟要隐掉的路径集合：技能根按**工作区根**，规则文档按**笔记根**。

    规则文档的读取口径本来就是 `read_story_rule_documents(notes_root)` ⇒ 隐的基准必须跟着它走，
    否则两根分开的部署下"要隐的那四份"与"实际端出去的那四份"不是同一批文件。
    技能则住在作者工作区那一侧（`#backend/agent_tools.py#_workspace_root` 同一个回退：没给就按笔记根）。
    """

    notes = Path(notes_root).expanduser().resolve(strict=False)
    workspace = Path(workspace_root).expanduser().resolve(strict=False) if workspace_root else notes
    return project_skill_roots(workspace) + story_rule_document_paths(notes)


def inside_hidden_path(path: str | Path, hidden: Sequence[Path]) -> bool:
    """一个路径是不是落在被隐掉的那几棵子树/那几份文件里（只有这一份前缀算法）。"""

    target = Path(path).expanduser().resolve(strict=False)
    return any(target == root or target.is_relative_to(root) for root in hidden)
