"""Server-owned capability metadata for bounded Agent tool routing.

This module describes workflows and tool ownership only. It does not grant
authorization; every tool still passes through ``AgentToolRegistry`` and the
existing author approval, project-scope, and operation-journal checks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from typing import Iterable, Mapping

from .agent_tool_contracts import ToolDefinition

__all__ = [
    "ROUTING_CAPABILITIES",
    "ROUTING_PROFILES",
    "ALWAYS_ON_TOOL_NAMES",
    "bound_author_intent_text",
    "RoutingDecision",
    "ToolCapability",
    "WorkflowProfile",
    "build_tool_capability_index",
    "eligible_discovery_capability_ids",
    "route_agent_tools",
    "validate_routing_catalog",
]

ALWAYS_ON_TOOL_NAMES = ("ask_user_question", "request_tool_capabilities")
MAX_SEMANTIC_PROFILE_CANDIDATES = 3
MAX_ROUTING_TEXT_CHARS = 8_193


@dataclass(frozen=True)
class ToolCapability:
    """A named tool group with one primary owner per executable tool."""

    id: str
    title: str
    description: str
    tool_names: tuple[str, ...]
    phases: tuple[str, ...] = ("read",)
    context_priority: int = 50
    effect_tags: tuple[str, ...] = ("read_only",)
    requires: tuple[str, ...] = ()
    mutation_domains: tuple[str, ...] = ()
    forbidden_substitutes: tuple[str, ...] = ()
    available: bool | None = None
    absence_reason: str = ""


@dataclass(frozen=True)
class WorkflowProfile:
    """Intent examples and metadata used by the deterministic/semantic router."""

    id: str
    title: str
    description: str
    positive_examples: tuple[str, ...]
    negative_examples: tuple[str, ...]
    phase: str
    required_capabilities: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    optional_capabilities: tuple[str, ...] = ()
    memory_subjects: tuple[str, ...] = ()
    source_pipeline: tuple[str, ...] = ()
    context_priority: int = 50
    effect_tags: tuple[str, ...] = ("read_only",)
    depends_on: tuple[str, ...] = ()
    object_domains: tuple[str, ...] = ()


@dataclass(frozen=True)
class ObjectEvidence:
    profile_id: str
    object_domain: str
    evidence_ref: str


@dataclass(frozen=True)
class RoutingDecision:
    """A bounded route result; capability selection never changes authorization."""

    mode: str
    phase: str
    profile_ids: tuple[str, ...]
    capability_ids: tuple[str, ...]
    optional_capability_ids: tuple[str, ...]
    tool_names: tuple[str, ...]
    rule_ids: tuple[str, ...]
    fallback_reason: str = ""
    semantic_profile_ids: tuple[str, ...] = ()
    semantic_status: str = "not_configured"
    semantic_backend_revision: str = ""
    semantic_fallback_reason: str = ""
    context_reader_slot: str = "current"
    unavailable_capability_ids: tuple[str, ...] = ()
    capability_states: tuple[ToolCapability, ...] = ()
    object_evidence: tuple[ObjectEvidence, ...] = ()


@dataclass(frozen=True)
class _RoutingRule:
    id: str
    profile_id: str
    phrases: tuple[str, ...]


_ROUTING_RULES: tuple[_RoutingRule, ...] = (
    _RoutingRule("project.orientation.v1", "project_orientation",
                 ("项目概览", "项目情况", "当前项目", "故事进展", "当前上下文", "先看一下项目")),
    _RoutingRule("chapter.read.v1", "chapter_read",
                 ("读一下", "读取章节", "看一下第", "比较这一章", "章节正文", "读第三章")),
    _RoutingRule("chapter.generate.v1", "chapter_generate",
                 ("续写", "扩写", "扩成一个章节", "起草", "写一段", "生成正文", "补写正文", "改写成")),
    _RoutingRule("chapter.apply.v1", "chapter_apply",
                 ("写入", "写进正文", "替换正文", "更新到正文", "更新第三章", "按这个修改直接更新", "应用到正文", "保存到正文")),
    _RoutingRule("context.compare.v1", "context_compare",
                 ("比较当前与预览上下文", "对比当前和预览上下文", "比较当前上下文与预览", "对比两个上下文")),
    _RoutingRule("story.direction.v1", "story_direction",
                 ("后续方向", "故事走向", "怎么发展", "接下来该怎么做", "下一步怎么走")),
    _RoutingRule("materials.read.v1", "materials_read",
                 ("人物资料", "人物档案", "世界档案", "世界设定", "角色设定", "人物关系", "是什么身份", "是什么关系", "关系是什么", "故事线", "查一下设定", "正典资料")),
    _RoutingRule("materials.propose.v1", "materials_propose",
                 ("新增人物", "新增人物档案", "新建人物", "新建人物档案", "创建人物并设定", "新增顾宁", "建立关系", "新增设定", "提出资料变更", "把设定记下来", "人物设定记下来", "创建人物资料",
                  "新建世界档案", "创建世界档案", "新增地点档案", "新建地点档案",
                  "更新人物档案", "修改人物档案", "补充人物档案", "完善人物设定", "补充人物设定",
                  "改一下人物的设定", "修改人物的设定", "补充人物的设定", "更新人物的设定", "写入人物的设定",
                  "更新人物资料", "修改人物资料", "补充人物资料", "写入人物档案", "把人物档案写进去",
                  "更新世界档案", "修改世界档案", "补充世界档案", "完善世界设定", "补充世界设定",
                  "把世界档案写进去", "写入世界档案", "更新世界观", "补充世界观设定",
                  "更新地点档案", "补充地点设定", "更新故事资料", "修改故事资料", "补充故事资料",
                  "把人物设定写进资料", "把世界设定写进资料", "为人物补充经历", "记录人物性格与目标")),
    _RoutingRule("materials.apply.v1", "materials_apply",
                 ("全部采用", "全部采纳", "全部进库", "全部入库", "采用刚才的提案", "采纳刚才的提案",
                  "采用这些资料", "采纳这些资料", "采用这些提案", "采纳这些提案", "确认采用", "确认采纳",
                  "批准这些提案", "批准刚才的提案", "通过这些提案", "通过刚才的提案",
                  "采用上面的提案", "采纳上面的提案", "采用吧", "采纳吧", "进库吧", "入库吧",
                  "直接进库", "直接入库", "提交到正典", "写入正典", "批准并入库", "按批准结果进库")),
    _RoutingRule("semantics.v1", "semantics",
                 ("人物引用", "实体引用", "语义分析", "语义问题", "所有称呼", "别名引用")),
    _RoutingRule("semantics.apply.v1", "semantics_apply",
                 ("替换章节中的旧称呼", "旧称呼替换成", "改正人物引用", "把旧称呼改成", "应用语义重构")),
    _RoutingRule("review.v1", "review",
                 ("连续性问题", "做一次审阅", "审阅一下", "全书审计", "进行审计", "检查全书")),
    _RoutingRule("history.v1", "history",
                 ("提交记录", "最近的创作提交", "story commit", "版本差异", "比较这两个版本", "提交差异", "创作历史")),
    _RoutingRule("diagnostics.v1", "diagnostics",
                 ("连续性诊断", "结构诊断", "诊断结果", "诊断问题", "列出当前项目的问题")),
    _RoutingRule("narrative.catalog.v1", "narrative_catalog",
                 ("有哪些正文工作流", "先告诉我有哪些正文工作流", "列出正文工作流")),
    _RoutingRule("narrative.run.v1", "narrative_run",
                 ("用正文工作流续写", "运行正文创作", "生成第三章的下一段")),
    _RoutingRule("setting.catalog.v1", "setting_catalog",
                 ("已经有哪些设定候选", "有哪些设定候选", "查看设定候选")),
    _RoutingRule("setting.run.v1", "setting_run",
                 ("生成一个城市设定", "生成宗门设定", "生成设定候选", "设定工作流补全")),
    _RoutingRule("delivery.v1", "delivery",
                 ("交付", "导出预检", "预检导出", "准备导出")),
    _RoutingRule("blueprint.read.v1", "blueprint",
                 ("看看蓝图", "这一章的蓝图", "查看蓝图", "读取蓝图", "读取第二章蓝图", "蓝图是什么", "章节蓝图")),
    _RoutingRule("blueprint.propose.v1", "blueprint_propose",
                 ("规划本章", "提出章节目标", "提出章节蓝图候选", "提出一个目标", "建立章节蓝图", "新建蓝图")),
    _RoutingRule("workspace.research.v1", "workspace_research",
                 ("python 文件", "typescript 文件", "readme", "代码实现", "搜索文件", "检索文件")),
    _RoutingRule("workspace.change.v1", "workspace_change",
                 ("修改代码", "修复代码", "修改页面", "修改设置页", "修复函数", "修复这个 python 函数", "修改文件", "应用补丁", "改一下代码")),
    _RoutingRule("workspace.runtime.v1", "workspace_runtime",
                 ("运行环境", "python 环境", "当前 python", "能不能执行本地命令", "能执行本地命令", "你能运行命令吗")),
    _RoutingRule("workspace.command.v1", "workspace_command",
                 ("运行 pytest", "执行 pytest", "运行 npm", "执行 npm", "运行 python ", "执行 python ",
                  "运行 bash", "执行 bash")),
    _RoutingRule("memory.recall.v1", "memory_recall",
                 ("记得我", "回忆一下", "回忆这个项目", "写作偏好", "项目约定", "之前的偏好")),
    _RoutingRule("memory.propose.v1", "memory_propose",
                 ("记住我", "以后偏好", "记一下我的偏好", "记一下我的格式偏好")),
    _RoutingRule("memory.forget.v1", "memory_forget",
                 ("忘掉之前", "忘记之前", "删除这条记忆", "忘记这条偏好")),
    _RoutingRule("author.clarification.v1", "author_clarification",
                 ("目标章节不明确", "需要先问作者")),
    _RoutingRule("skills.use.v1", "skill_use",
                 ("找一个技能", "找一个 figma", "查找技能", "读取技能", "skill.md", "技能说明")),
    _RoutingRule("skills.maintenance.v1", "skill_maintenance",
                 ("创建一个新的技能", "创建一个新的项目技能", "创建技能文件", "更新项目技能", "更新项目的 figma-codegen", "维护这个技能")),
)

_NEGATIONS = ("不要", "不需要", "无需", "暂不", "先不", "不必", "不用", "别", "不是")
_PAST_REPORTED_ACTION = re.compile(
    r"(?:昨天|前天|之前|上次|以前|曾经|当时|早先)[^，,。；;！？!?\n]{0,80}"
    r"(?:说|提到|提过|要求|打算|计划|准备|想要|决定|已经|曾经|做过|改过|写过)"
)
_APPLY_EFFECTS = frozenset({"canon_write", "document_write", "workspace_write", "external_process", "workspace_mutation"})
_STORY_APPLY_CUES = (
    "写进正文", "替换正文", "更新到正文", "更新第三章", "应用到正文", "保存到正文"
)
_MATERIALS_APPLY_CUES = (
    "全部采用", "全部采纳", "全部进库", "全部入库", "采用刚才的提案", "采纳刚才的提案",
    "采用这些资料", "采纳这些资料", "采用这些提案", "采纳这些提案", "确认采用", "确认采纳",
    "批准这些提案", "批准刚才的提案", "通过这些提案", "通过刚才的提案",
    "采用上面的提案", "采纳上面的提案", "采用吧", "采纳吧", "进库吧", "入库吧",
    "直接进库", "直接入库", "提交到正典", "写入正典", "批准并入库", "按批准结果进库",
)
_MATERIALS_APPLY_QUESTION_CUES = ("是不是", "是否", "会不会", "能不能", "可不可以", "要不要", "该不该")
_EXPLICIT_MATERIALS_APPLY_COUNT = re.compile(
    r"(?:采用|采纳|批准|通过)\s*(?:(?:这|那|上面|上述|刚才|其中|全部)\s*)?"
    r"(?:[0-9]{1,3}|[一二三四五六七八九十百]+)\s*(?:条|项)"
)
_EXPLICIT_STORY_APPLY_TARGET = re.compile(
    r"(?:写入|写进|更新(?:到)?|应用(?:到)?|保存(?:到)?)\s*"
    r"(?:第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章|正文|章节|本章|这一章|这章|这一段|当前章节)"
)
_WORKSPACE_APPLY_CUES = (
    "修改代码", "修复代码", "修改页面", "修复函数", "修改文件", "应用补丁", "改一下代码"
)
_STORY_OBJECT_CUES = (
    "正文", "章节", "本章", "这一章", "这章", "这一段", "段落", "第1章", "第2章", "第3章",
    "第一章", "第二章", "第三章", "第四章", "第五章", "第六章", "第七章", "第八章", "第九章", "第十章",
)
_PREVIEW_CONTEXT_CUES = ("预览另一个", "预览上下文", "试算另一个", "试算上下文", "不同的上下文", "另一个 pov", "different context")
_COMPARE_CONTEXT_CUES = ("比较当前与预览上下文", "对比当前和预览上下文", "比较当前上下文与预览", "对比两个上下文")
_CANDIDATE_FORBID_CUES = (
    "不要存候选", "不要保存候选", "不要生成候选", "不生成候选", "别生成候选", "不建候选",
    "不要创建提案", "不存提案", "不要存提案", "禁止生成候选", "禁止存候选", "不要暂存", "不要提案",
    "不需要候选", "无需候选", "不要候选", "别存候选",
)
_CANON_WRITE_FORBID_CUES = (
    "不要动正典", "不要修改正典", "不要动正文", "不要修改正文", "不要写入正文", "不改正文",
    "不要动设定本体", "不要修改设定本体", "不动设定本体", "不要写入设定本体",
)
_ALL_WRITE_FORBID_CUES = ("禁止任何写入", "不要进行任何写入", "禁止写入", "不要写入任何东西", "不允许任何写入")
_OUTPUT_CAP_KEYS = frozenset({"max_tokens", "max_completion_tokens", "max_output_tokens"})


# Keep this table explicit. A new visible tool must be reviewed and assigned a
# primary capability instead of silently becoming part of every model request.
ROUTING_CAPABILITIES: tuple[ToolCapability, ...] = (
    ToolCapability("story.context", "当前故事上下文", "读取当前章节与可追溯的项目上下文。",
                   ("get_current_context", "search_story_context", "open_story_knowledge"),
                   context_priority=10),
    ToolCapability("story.context.preview", "预览故事上下文", "预览指定 POV 或替代上下文，不与当前上下文并行读取。",
                   ("preview_story_context",), context_priority=11),
    ToolCapability("chapter.read", "章节阅读", "列出并读取正文，不修改正文。",
                   ("list_story_chapters", "read_chapter"), context_priority=12),
    ToolCapability("chapter.edit", "章节编辑", "创建可审阅的章节修改或执行已授权的正文操作。",
                   ("write_chapter", "manage_chapter"), phases=("generate", "apply"),
                   context_priority=30, effect_tags=("candidate_generation", "document_write", "canon_write"),
                   requires=("chapter.read", "story.context"),
                   mutation_domains=("story.chapter.canon",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("story.direction", "故事走向", "提出故事方向問題，保持作者控制。",
                   ("ask_story_direction",), phases=("read", "generate"), context_priority=18,
                   effect_tags=("author_question",)),
    ToolCapability("materials.read", "故事资料阅读", "读取人物、关系、事实、故事线、规则及待审提案。",
                   ("search_story", "get_story_project", "get_story_rules", "get_material_schema",
                    "get_material_detail",
                    "list_story_entities",
                    "get_story_entity", "list_story_relationships", "list_story_relation_types",
                    "get_story_relationship", "list_story_facts", "get_story_fact", "list_story_threads",
                    "get_story_thread", "get_story_graph", "list_pending_proposals"),
                   context_priority=20),
    ToolCapability("materials.propose", "资料提案", "创建等待作者审阅的资料变更候选。",
                   ("stage_entity_change", "stage_relationship_change", "stage_fact_change",
                    "stage_material_change", "stage_thread_change"),
                   phases=("propose",), context_priority=35,
                   effect_tags=("reviewable_candidate", "candidate_write"), requires=("materials.read",),
                   mutation_domains=("story.material.proposals",),
                   forbidden_substitutes=("workspace.command", "workspace.write", "chapter.edit")),
    ToolCapability("materials.apply", "采用故事资料提案", "将作者在当前对话中明确批准的正典资料提案写入故事资料库。",
                   ("apply_story_proposals",), phases=("apply",), context_priority=36,
                   effect_tags=("canon_write",), requires=("materials.read",),
                   mutation_domains=("story.material.canon",),
                   forbidden_substitutes=("workspace.command", "workspace.write", "chapter.edit")),
    ToolCapability("story.semantics", "语义与引用", "读取章节语义和实体引用。",
                   ("analyze_chapter_semantics", "find_story_semantic_references"),
                   context_priority=24, requires=("story.context",)),
    ToolCapability("story.semantics.apply", "语义引用修改", "按作者明确要求重构章节中的实体引用。",
                   ("refactor_story_semantics",), phases=("apply",), context_priority=25,
                   effect_tags=("document_write", "canon_write"), requires=("story.context", "chapter.read"),
                   mutation_domains=("story.chapter.canon",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("story.review", "审阅与审计", "查看发现或生成审计报告，不自动修复问题。",
                   ("list_story_audits", "list_story_findings", "create_story_audit"),
                   phases=("read", "generate"), context_priority=26,
                   effect_tags=("review_report",), requires=("story.context",)),
    ToolCapability("story.history", "提交历史", "读取 Story Commit 历史与差异。",
                   ("list_story_commits", "diff_story_commit"), context_priority=60),
    ToolCapability("story.diagnostics", "连续性诊断", "读取结构与连续性诊断结果。",
                   ("list_story_diagnostics",), context_priority=22, requires=("story.context",)),
    ToolCapability("narrative.catalog", "正文流程目录", "列出或查看既有正文创作流程。",
                   ("list_story_narrative_runs", "get_story_narrative_run"), context_priority=31),
    ToolCapability("narrative.run", "正文生成流程", "创建或运行正文流程，产物保持为可审阅候选。",
                   ("create_story_narrative_run", "run_story_narrative"), phases=("generate",), context_priority=32,
                   effect_tags=("reviewable_candidate", "candidate_write", "generation"),
                   requires=("chapter.read", "story.context")),
    ToolCapability("setting.catalog", "设定候选目录", "列出既有设定候选。",
                   ("list_story_setting_candidates",), context_priority=33),
    ToolCapability("setting.run", "设定生成流程", "生成设定候选，等待作者审阅。",
                   ("create_story_setting_run",), phases=("generate",), context_priority=34,
                   effect_tags=("reviewable_candidate", "generation"), requires=("materials.read",)),
    ToolCapability("story.delivery", "交付", "预检、查看或生成交付预览与产物。",
                   ("list_story_deliveries", "get_story_delivery", "preview_story_delivery", "create_story_delivery"),
                   phases=("read", "generate"), context_priority=45,
                   effect_tags=("review_report", "reviewable_artifact"),
                   requires=("chapter.read", "story.review")),
    ToolCapability("story.blueprint", "蓝图阅读", "读取章节蓝图。",
                   ("read_blueprint",), context_priority=28, requires=("story.context",)),
    ToolCapability("story.blueprint.propose", "蓝图提案", "创建待作者审阅的蓝图提案。",
                   ("stage_blueprint_proposal",), phases=("propose",), context_priority=29,
                   effect_tags=("reviewable_candidate", "candidate_write"), requires=("story.blueprint",),
                   mutation_domains=("story.blueprint.proposals",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("workspace.read", "工作区阅读", "列出、读取或搜索当前项目工作区文件。",
                   ("list_directory", "read_file", "search_files"), context_priority=48),
    ToolCapability("workspace.write", "工作区修改", "写入或应用补丁到项目工作区。",
                   ("write_file", "apply_patch"), phases=("apply",), context_priority=52,
                   effect_tags=("workspace_write",), requires=("workspace.read",),
                   mutation_domains=("workspace.files",),
                   forbidden_substitutes=("workspace.command",)),
    ToolCapability("workspace.git", "Git 状态", "读取当前工作区 Git 状态与差异。",
                   ("git_status", "git_diff"), context_priority=56),
    ToolCapability("workspace.runtime", "运行环境", "读取本地 Agent、命令执行器和运行环境状态。",
                   ("get_agent_runtime",), context_priority=58),
    ToolCapability("workspace.command", "本地命令", "通过既有审批与命令执行边界运行本地命令。",
                   ("run_bash",), phases=("apply",), context_priority=70,
                   effect_tags=("external_process", "workspace_mutation"),
                   requires=("workspace.runtime", "workspace.git"),
                   mutation_domains=("workspace.files", "workspace.process")),
    ToolCapability("memory.read", "项目记忆读取", "检索当前项目隔离的工作记忆、作者确认记忆与历史会话。",
                   ("search_agent_memory", "get_agent_memory", "search_agent_history", "open_agent_history"),
                   context_priority=62),
    ToolCapability("memory.write", "项目记忆提案", "提出当前项目的 Agent 记忆变更候选。",
                   ("propose_agent_memory",), phases=("propose",),
                   context_priority=66, effect_tags=("project_memory_write", "candidate_write"), requires=("memory.read",),
                   mutation_domains=("project.memory.candidates",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("memory.forget", "移除项目记忆", "按作者明确请求移除当前项目的 Agent 记忆。",
                   ("forget_agent_memory",), phases=("apply",),
                   context_priority=67, effect_tags=("project_memory_write",), requires=("memory.read",),
                   mutation_domains=("project.memory",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("skills.read", "技能阅读", "按需发现和读取项目级技能说明。",
                   ("list_skills", "view_skill"), context_priority=68),
    ToolCapability("skills.write", "技能维护", "维护项目级技能文件，脚本保存后不会自动执行。",
                   ("manage_skill",), phases=("apply",), context_priority=72,
                   effect_tags=("project_skill_write",), requires=("skills.read",),
                   mutation_domains=("project.skills",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("conversation", "对话控制", "向作者提出一个澄清问题。",
                   ("ask_user_question",), phases=("read", "generate"), context_priority=2,
                   effect_tags=("author_question",)),
    ToolCapability("routing.discovery", "工具能力发现", "按当前任务申请额外工具声明，不执行工具或授予权限。",
                   ("request_tool_capabilities",), phases=("read", "propose", "generate", "apply"),
                   context_priority=1, effect_tags=("declaration_only",)),
)


ROUTING_PROFILES: tuple[WorkflowProfile, ...] = (
    WorkflowProfile(
        "project_orientation", "了解项目", "先建立当前项目和章节上下文，再回答作者的问题。",
        ("先看一下项目和当前章节", "总结目前的故事进展"),
        ("直接改写第三章", "只搜索工作区里的 Python 文件"),
        "read", ("story.context",), aliases=("项目概览", "当前情况", "上下文"),
        optional_capabilities=("chapter.read", "materials.read", "story.blueprint", "story.history"),
        memory_subjects=("project", "current_chapter"), source_pipeline=("story_context", "chapter_context"),
        context_priority=10,
    ),
    WorkflowProfile(
        "chapter_read", "阅读章节", "读取章节正文和紧邻上下文。",
        ("读一下第三章", "比较这一章和上一章"),
        ("把第三章改成第一人称", "查找人物关系"), "read", ("chapter.read",),
        optional_capabilities=("story.context", "materials.read", "story.semantics"),
        memory_subjects=("chapter",), source_pipeline=("chapter_read", "story_context"), context_priority=12,
    ),
    WorkflowProfile(
        "chapter_generate", "生成正文候选", "根据明确方向生成可审阅正文，不直接替作者提交正典。",
        ("续写第三章", "把这段扩成一个章节", "起草一段顾宁的对白"),
        ("我想討論一下第三章怎么发展", "检查第三章有哪些问题"), "generate",
        ("chapter.read", "story.context"), optional_capabilities=("materials.read", "story.blueprint"),
        memory_subjects=("chapter", "voice", "character", "author_preference"), source_pipeline=("chapter_read", "draft_candidate"),
        context_priority=18, effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "chapter_apply", "应用正文修改", "只有作者明确要求写入或替换目标正文时才走应用阶段。",
        ("把刚才的版本写入第三章", "按这个修改直接更新这一段"),
        ("写一段开场", "你觉得哪里需要改", "我想先看看方案"), "apply",
        ("chapter.edit",), optional_capabilities=("chapter.read", "story.context"),
        memory_subjects=("chapter", "author_preference"), source_pipeline=("chapter_read", "author_decision", "document_write"),
        context_priority=20, effect_tags=("explicit_author_apply", "document_write"),
    ),
    WorkflowProfile(
        "story_direction", "讨论故事走向", "讨论选择或向作者提问；不能把讨论误作正文写入授权。",
        ("这一章可以怎么发展", "给我几个后续方向", "顾宁接下来该怎么做"),
        ("把顾宁的选择写进正文", "把这个决定记到人物资料"), "generate",
        ("story.direction", "story.context"), optional_capabilities=("chapter.read", "materials.read"),
        memory_subjects=("current_chapter", "character", "plot"), source_pipeline=("story_context", "direction_options"),
        context_priority=16, effect_tags=("author_question", "no_document_write"),
    ),
    WorkflowProfile(
        "materials_read", "查询故事资料", "查询故事资料与人物、关系、事实、故事线等结构化信息。",
        ("顾宁是什么身份", "顾宁和林舟是什么关系", "查一下这条故事线"),
        ("新增一个人物", "把两人的关系改成敌对"), "read", ("materials.read",),
        optional_capabilities=("story.context", "story.semantics"),
        memory_subjects=("character", "relationship", "world"), source_pipeline=("material_search",),
        context_priority=22,
    ),
    WorkflowProfile(
        "materials_propose", "提出资料变更", "对故事资料简介、人物档案、世界档案、关系、事实或故事线提出作者可审阅的变更。",
        ("新增顾宁的童年经历", "补充这个人物的性格和目标", "完善世界档案", "为这两人建立关系"),
        ("顾宁的资料是什么", "把刚才的结果立即合并到正典"), "propose",
        ("materials.propose",), optional_capabilities=("materials.read", "story.context"),
        memory_subjects=("character", "relationship", "world", "plot"),
        source_pipeline=("material_read", "reviewable_proposal"), context_priority=30,
        effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "materials_apply", "采用故事资料提案", "只在作者当前消息明确采用或批准时，将当前会话的正典资料提案写入资料库。",
        ("全部采用刚才的人物资料提案", "批准后把这些故事资料写入正典"),
        ("这些资料是否应该进库", "讨论是否采用这份提案"), "apply", ("materials.apply",),
        optional_capabilities=("materials.read",),
        memory_subjects=("character", "relationship", "world", "plot"),
        source_pipeline=("pending_material_proposal", "current_author_approval", "story_commit"),
        context_priority=31, effect_tags=("explicit_author_apply", "canon_write"),
    ),
    WorkflowProfile(
        "semantics", "语义与引用检查", "检查章节中引用、别名与语义问题，不修改正文。",
        ("检查这一章的人物引用", "找一下顾宁的所有称呼", "分析这段的语义问题"),
        ("写一段新的正文", "列出所有人物资料"), "read", ("story.semantics",),
        optional_capabilities=("chapter.read", "story.context", "materials.read"),
        memory_subjects=("chapter", "character", "references"), source_pipeline=("chapter_read", "semantic_analysis"),
        context_priority=24,
    ),
    WorkflowProfile(
        "semantics_apply", "重构语义引用", "按作者明确要求修改章节实体引用。",
        ("把这章里的旧称呼替换成顾宁", "应用语义重构修正引用"),
        ("列出顾宁的所有称呼", "检查这一章的人物引用"), "apply", ("story.semantics.apply",),
        optional_capabilities=("story.semantics", "chapter.read", "story.context"),
        memory_subjects=("chapter", "character", "references"),
        source_pipeline=("semantic_analysis", "author_apply", "chapter_revision"), context_priority=25,
        effect_tags=("document_write", "explicit_author_apply"),
    ),
    WorkflowProfile(
        "review", "审阅与审计", "查阅问题清单或生成审计报告，不自动应用建议。",
        ("检查全书有哪些连续性问题", "对这一章做一次审阅"),
        ("直接修改有问题的地方", "查看上一次提交的差异"), "generate", ("story.review",),
        optional_capabilities=("chapter.read", "story.context", "story.diagnostics"),
        memory_subjects=("chapter", "continuity", "author_preference"), source_pipeline=("story_read", "review_report"),
        context_priority=26, effect_tags=("review_report",),
    ),
    WorkflowProfile(
        "history", "查看创作历史", "读取提交记录或比较两个 Story Commit。",
        ("看一下最近的创作提交", "比较这两个版本有什么不同"),
        ("把这一版正文写进去", "检查连续性问题"), "read", ("story.history",),
        memory_subjects=("history",), source_pipeline=("story_history",), context_priority=60,
    ),
    WorkflowProfile(
        "diagnostics", "读取连续性诊断", "读取已有诊断，不将诊断本身当成修复授权。",
        ("有哪些连续性诊断", "列出当前项目的问题"),
        ("修复这些问题", "审计第一章"), "read", ("story.diagnostics",),
        optional_capabilities=("chapter.read", "story.context"),
        memory_subjects=("continuity",), source_pipeline=("diagnostic_list",), context_priority=22,
    ),
    WorkflowProfile(
        "narrative_catalog", "查看正文流程", "列出可用或既有的正文创作流程，不启动生成。",
        ("先告诉我有哪些正文工作流", "列出正文工作流"),
        ("用正文工作流续写这一章", "生成第三章的下一段"), "read", ("narrative.catalog",),
        memory_subjects=("chapter",), source_pipeline=("narrative_catalog",), context_priority=31,
    ),
    WorkflowProfile(
        "narrative_run", "运行正文创作流程", "生成章节正文或正文候选，结果留待作者审阅。",
        ("用正文工作流续写这一章", "生成第三章的下一段"),
        ("先告诉我有哪些正文工作流", "为世界观生成设定"), "generate", ("narrative.run",),
        optional_capabilities=("chapter.read", "story.context", "materials.read"),
        memory_subjects=("chapter", "voice", "character", "author_preference"), source_pipeline=("narrative_run", "candidate_review"),
        context_priority=32, effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "setting_catalog", "查看设定候选", "列出既有设定候选，不启动设定生成。",
        ("查一下已经有哪些设定候选", "查看设定候选"),
        ("生成一个城市设定候选", "用设定工作流补全宗门资料"), "read", ("setting.catalog",),
        memory_subjects=("world", "place", "faction"), source_pipeline=("setting_catalog",), context_priority=33,
    ),
    WorkflowProfile(
        "setting_run", "运行设定创作流程", "生成世界设定候选，保留作者审阅步骤。",
        ("生成一个城市设定候选", "用设定工作流补全宗门资料"),
        ("查一下已经有哪些设定候选", "续写这一章"), "generate", ("setting.run",),
        optional_capabilities=("materials.read", "story.context"),
        memory_subjects=("world", "place", "faction"), source_pipeline=("setting_run", "candidate_review"),
        context_priority=34, effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "delivery", "准备交付", "查看预检、交付历史或生成交付产物。",
        ("准备一份全书交付", "预检导出是否有问题"),
        ("修改第三章", "查看创作历史"), "generate", ("story.delivery",),
        optional_capabilities=("chapter.read", "story.review", "story.history"),
        memory_subjects=("delivery",), source_pipeline=("delivery_precheck", "delivery_artifact"),
        context_priority=45, effect_tags=("reviewable_artifact",),
    ),
    WorkflowProfile(
        "blueprint", "读取章节蓝图", "读取章节蓝图和目标。",
        ("看看这一章的蓝图", "读取第二章蓝图"),
        ("为第二章提出一个目标和冲突", "把蓝图直接同步进正文"), "read", ("story.blueprint",),
        optional_capabilities=("chapter.read", "story.context", "materials.read"),
        memory_subjects=("chapter", "plot"), source_pipeline=("blueprint_read",), context_priority=28,
    ),
    WorkflowProfile(
        "blueprint_propose", "提出蓝图提案", "提出章节目标和冲突等可审阅蓝图变更。",
        ("为第二章提出一个目标和冲突", "规划本章目标", "提出章节蓝图候选"),
        ("看看这一章的蓝图", "把蓝图直接同步进正文"), "propose", ("story.blueprint.propose",),
        optional_capabilities=("story.blueprint", "chapter.read", "story.context", "materials.read"),
        memory_subjects=("chapter", "plot"), source_pipeline=("blueprint_read", "blueprint_proposal"),
        context_priority=29, effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "workspace_research", "检索项目文件", "在当前项目工作区检索代码和文件。",
        ("搜索 Python 文件里的路由实现", "读取 README"),
        ("查一下顾宁的人物资料", "修改前端页面"), "read", ("workspace.read",),
        optional_capabilities=("workspace.git",), memory_subjects=("workspace",),
        source_pipeline=("workspace_search", "bounded_file_read"), context_priority=48,
    ),
    WorkflowProfile(
        "workspace_change", "修改项目文件", "按作者要求修改工作区文件，保留现有审批和 diff 预览。",
        ("修改设置页的按钮样式", "修复这个 Python 函数"),
        ("告诉我 Git 当前状态", "只搜索相关文件"), "apply", ("workspace.write",),
        optional_capabilities=("workspace.read", "workspace.git"), memory_subjects=("workspace",),
        source_pipeline=("workspace_read", "patch_preview", "author_apply"), context_priority=52,
        effect_tags=("workspace_write", "explicit_author_apply"),
    ),
    WorkflowProfile(
        "workspace_runtime", "检查运行环境", "读取 Agent 环境和 Git 状态以解释运行能力。",
        ("你能执行本地命令吗", "看看当前 Python 环境"),
        ("运行这个删除命令", "查一下人物设定"), "read",
        ("workspace.runtime",), optional_capabilities=("workspace.git",),
        memory_subjects=("workspace",), source_pipeline=("runtime_inspection",), context_priority=58,
    ),
    WorkflowProfile(
        "workspace_command", "执行本地命令", "只有明确的运行命令意图与既有授权同时满足时才开放命令工具。",
        ("运行 pytest 检查", "执行 npm run build"),
        ("你能不能运行命令", "帮我检查一下代码", "读取构建脚本"), "apply",
        ("workspace.command",), optional_capabilities=("workspace.runtime", "workspace.git", "workspace.read"),
        memory_subjects=("workspace",), source_pipeline=("runtime_inspection", "explicit_command", "approval"),
        context_priority=70, effect_tags=("external_process", "explicit_author_apply"),
    ),
    WorkflowProfile(
        "memory_recall", "回忆项目记忆", "按主题读取本项目 Agent 记忆；记忆不是故事正典。",
        ("记得我偏好的叙述语气吗", "回忆这个项目的写作约定"),
        ("顾宁的正典身份是什么", "把这个写进人物资料"), "read", ("memory.read",),
        memory_subjects=("author_preference", "project_working_notes"),
        source_pipeline=("memory_search", "low_trust_context"), context_priority=62,
    ),
    WorkflowProfile(
        "memory_propose", "提出记忆变更", "提出项目隔离的 Agent 记忆变更；不写入故事正典。",
        ("记住我以后偏好短句", "记一下我的格式偏好"),
        ("忘掉之前的格式偏好", "把这个人物设定记下来", "永久写入第三章"), "propose", ("memory.write",),
        optional_capabilities=("memory.read",), memory_subjects=("author_preference", "project_working_notes"),
        source_pipeline=("memory_read", "reviewable_memory_change"), context_priority=66,
        effect_tags=("project_memory_write",),
    ),
    WorkflowProfile(
        "memory_forget", "移除项目记忆", "按作者明确请求移除一条项目隔离的 Agent 记忆。",
        ("忘掉之前的格式偏好", "删除这条记忆"),
        ("记住我以后偏好短句", "查询当前记忆"), "apply", ("memory.forget",),
        optional_capabilities=("memory.read",), memory_subjects=("author_preference", "project_working_notes"),
        source_pipeline=("memory_read", "author_forget"), context_priority=67,
        effect_tags=("project_memory_write", "explicit_author_apply"),
    ),
    WorkflowProfile(
        "skill_use", "发现和使用技能", "按需发现技能并只读取当前流程所需的说明。",
        ("找一个 Figma 转代码技能", "读取技能的使用说明"),
        ("创建新的技能文件", "读取普通项目文件"), "read", ("skills.read",),
        memory_subjects=("skill_catalog",), source_pipeline=("skill_discovery", "bounded_skill_read"),
        context_priority=68,
    ),
    WorkflowProfile(
        "skill_maintenance", "维护项目技能", "创建或维护项目技能文件，保存的脚本不会自动运行。",
        ("更新项目的 figma-codegen 技能", "创建一个新的项目技能"),
        ("找一个现有技能", "运行技能里的脚本"), "apply", ("skills.write",),
        optional_capabilities=("skills.read", "workspace.git"), memory_subjects=("skill_catalog",),
        source_pipeline=("skill_read", "skill_preview", "author_apply"), context_priority=72,
        effect_tags=("project_skill_write", "explicit_author_apply"),
    ),
    WorkflowProfile(
        "author_clarification", "向作者澄清", "必要时提出简短问题，不能把提问工具当作通用执行工具。",
        ("目标章节不明确，需要先问作者",),
        ("直接完成明确任务", "查一下当前章节"), "generate", ("conversation",),
        memory_subjects=("clarification",), context_priority=2, effect_tags=("author_question",),
    ),
    WorkflowProfile(
        "context_compare", "比较故事上下文", "只有明确要求比较时才同时读取当前与预览上下文。",
        ("比较当前与预览上下文", "对比两个上下文"),
        ("只看当前章节", "预览另一个 POV"), "read",
        ("story.context", "story.context.preview"),
        memory_subjects=("current_chapter",), source_pipeline=("current_context", "preview_context", "comparison"),
        context_priority=11,
    ),
)


_PROFILE_OBJECT_DOMAINS: dict[str, tuple[str, ...]] = {
    "project_orientation": ("story.project", "story.chapter.canon"),
    "chapter_read": ("story.chapter.canon",),
    "chapter_generate": ("story.chapter.canon",),
    "chapter_apply": ("story.chapter.canon",),
    "story_direction": ("story.plot",),
    "materials_read": ("story.material",),
    "materials_propose": ("story.material",),
    "materials_apply": ("story.material",),
    "semantics": ("story.chapter.canon", "story.entity.references"),
    "semantics_apply": ("story.chapter.canon", "story.entity.references"),
    "review": ("story.project", "story.chapter.canon"),
    "history": ("story.commit",),
    "diagnostics": ("story.project", "story.chapter.canon"),
    "narrative_catalog": ("story.narrative_workflow",),
    "narrative_run": ("story.chapter.canon", "story.narrative_workflow"),
    "setting_catalog": ("story.setting",),
    "setting_run": ("story.setting",),
    "delivery": ("story.delivery",),
    "blueprint": ("story.blueprint",),
    "blueprint_propose": ("story.blueprint",),
    "workspace_research": ("workspace.files",),
    "workspace_change": ("workspace.files",),
    "workspace_runtime": ("workspace.runtime",),
    "workspace_command": ("workspace.process",),
    "memory_recall": ("project.memory",),
    "memory_propose": ("project.memory",),
    "memory_forget": ("project.memory",),
    "skill_use": ("project.skills",),
    "skill_maintenance": ("project.skills",),
    "author_clarification": ("story.chapter.canon",),
    "context_compare": ("story.context",),
}
ROUTING_PROFILES = tuple(
    replace(profile, object_domains=_PROFILE_OBJECT_DOMAINS[profile.id])
    for profile in ROUTING_PROFILES
)


_CAPABILITY_BY_ID = {item.id: item for item in ROUTING_CAPABILITIES}
_PROFILE_BY_ID = {item.id: item for item in ROUTING_PROFILES}
_TOOL_CAPABILITY_ID = {
    name: capability.id
    for capability in ROUTING_CAPABILITIES
    for name in capability.tool_names
}


def _blocked_capability_substitutes(
    capability_ids: Iterable[str], explicitly_requested: Iterable[str]
) -> set[str]:
    """Apply the same mutation-domain/substitute guard in route and discovery."""

    selected = set(capability_ids)
    direct = set(explicitly_requested)
    blocked: set[str] = set()
    for capability_id in selected:
        capability = _CAPABILITY_BY_ID.get(capability_id)
        if capability is None:
            continue
        blocked.update(item for item in capability.forbidden_substitutes if item not in direct)
        for domain in capability.mutation_domains:
            blocked.update(
                peer.id
                for peer in ROUTING_CAPABILITIES
                if peer.id != capability_id
                and domain in peer.mutation_domains
                and peer.id not in direct
            )
    return blocked


def eligible_discovery_capability_ids(
    profile_ids: Iterable[str], *, context_reader_slot: str = "current"
) -> tuple[str, ...]:
    """Return the profile-authorized discovery surface, including safe dependencies.

    A model may ask for a group, but this function derives eligibility only from
    the already-classified author profiles. Read capabilities can support a
    generate/apply workflow; effectful capabilities must match that profile's
    exact phase. Unknown profiles fail closed.
    """

    profile_ids = tuple(str(item) for item in profile_ids)
    if context_reader_slot not in {"current", "preview", "compare"}:
        raise ValueError("context reader slot must be current, preview, or compare")
    eligible: set[str] = set()
    independently_requested: set[str] = set()

    def include(capability_id: str, phase: str, *, dependency: bool = False) -> None:
        capability = _CAPABILITY_BY_ID.get(capability_id)
        if capability is None:
            return
        effectful = bool(set(capability.effect_tags) & _APPLY_EFFECTS)
        phase_allowed = phase in capability.phases or (
            phase != "read" and "read" in capability.phases and not effectful
        )
        if effectful and phase != "apply":
            return
        if not phase_allowed and not (dependency and not effectful):
            return
        if capability_id in eligible:
            return
        eligible.add(capability_id)
        for required in capability.requires:
            include(required, phase, dependency=True)

    for profile_id in profile_ids:
        profile = _PROFILE_BY_ID.get(profile_id)
        if profile is None:
            continue
        for capability_id in (*profile.required_capabilities, *profile.optional_capabilities):
            independently_requested.add(capability_id)
            include(capability_id, profile.phase)
    if context_reader_slot == "preview":
        include("story.context.preview", "read", dependency=True)
    elif context_reader_slot == "compare" and "context_compare" not in profile_ids:
        # A caller cannot create a comparison workflow just by changing a slot.
        context_reader_slot = "current"
    if context_reader_slot == "current":
        eligible.discard("story.context.preview")
    elif context_reader_slot == "preview":
        # Current and preview readers are mutually exclusive for discovery too.
        # The ordinary context group may still expose its search tool, but its
        # current-context reader is filtered by the runner's slot projection.
        pass
    eligible.difference_update(_blocked_capability_substitutes(eligible, independently_requested))
    if not profile_ids:
        # Unknown intent is allowed to recover a missing read-only group, but
        # it cannot bootstrap candidate creation, generation, canon edits, or
        # command execution. A non-empty unknown profile list stays closed.
        for capability in ROUTING_CAPABILITIES:
            if "read" in capability.phases and set(capability.effect_tags) <= {"read_only"}:
                include(capability.id, "read")
    # The discovery tool is already present in routed mode and can report its
    # own bounded status without granting any additional capability.
    eligible.add("routing.discovery")
    return tuple(sorted(eligible))


_OBJECT_DOMAIN_CUES: dict[str, tuple[str, ...]] = {
    "story.project": ("项目", "故事进展", "全书", "当前故事"),
    "story.chapter.canon": ("章节", "本章", "这一章", "这章", "正文", "这一段", "这段", "段落", "一段"),
    "story.plot": ("后续方向", "故事走向", "怎么发展", "下一步怎么走", "顾宁接下来"),
    "story.material": ("资料", "人物", "角色", "关系", "事实", "设定", "故事线", "顾宁", "林舟"),
    "story.entity.references": ("引用", "称呼", "别名", "实体"),
    "story.commit": ("提交", "story commit", "版本差异", "创作历史"),
    "story.narrative_workflow": ("正文工作流", "正文创作流程", "正文创作"),
    "story.setting": ("设定", "世界观", "宗门", "城市"),
    "story.delivery": ("交付", "导出", "预检"),
    "story.blueprint": ("蓝图", "章节目标", "章节规划"),
    "workspace.files": ("文件", "readme", "python", "typescript", "代码", "页面", "函数", "工作区", "补丁", ".py", ".ts", ".md"),
    "workspace.runtime": ("运行环境", "python 环境", "当前 python", "本地命令", "agent 环境"),
    "workspace.process": ("pytest", "npm", "bash", "运行 python", "执行 python", "运行命令", "执行命令"),
    "project.memory": ("记忆", "偏好", "写作约定"),
    "project.skills": ("技能", "skill", "skill.md"),
    "story.context": ("上下文", "pov"),
}
_CHAPTER_NUMBER_CUE = re.compile(r"第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章")


def _present_object_domains(text: str) -> dict[str, str]:
    evidence: dict[str, str] = {}
    for domain, cues in _OBJECT_DOMAIN_CUES.items():
        cue = next((item for item in cues if item.casefold() in text), None)
        if cue:
            evidence[domain] = cue
    chapter_match = _CHAPTER_NUMBER_CUE.search(text)
    if chapter_match:
        evidence["story.chapter.canon"] = chapter_match.group(0)
    return evidence


def _first_matching_phrase(text: str, phrases: Iterable[str]) -> str:
    return next((phrase for phrase in phrases if phrase.casefold() in text), "")


def _contains_explicit_story_apply_target(text: str) -> bool:
    for match in _EXPLICIT_STORY_APPLY_TARGET.finditer(text):
        prefix = text[max(0, match.start() - 100) : match.start()]
        if not _negated(prefix) and not _past_reported_action(prefix):
            return True
    return False


def _contains_explicit_materials_apply(text: str) -> bool:
    """Only route direct story-material writes for a clear, current adoption instruction."""

    clauses = re.split(r"[，,。；;！？!?\n]", text)
    for clause in clauses:
        current = clause.strip()
        if not current or any(cue in current for cue in _MATERIALS_APPLY_QUESTION_CUES):
            continue
        if current.endswith(("吗", "么", "呢")):
            continue
        if _contains_any(current, _MATERIALS_APPLY_CUES) or _EXPLICIT_MATERIALS_APPLY_COUNT.search(current):
            return True
    return False


def route_agent_tools(
    prompt: str,
    definitions: Iterable[ToolDefinition],
    *,
    authorization_mode: str = "ask",
    mode: str = "routed",
    semantic_profile_ids: Iterable[str] = (),
    semantic_priority: str = "supplement",
    semantic_status: str = "not_configured",
    semantic_backend_revision: str = "",
    semantic_fallback_reason: str = "",
    registered_definitions: Iterable[ToolDefinition] | None = None,
    visible_tool_names: Iterable[str] | None = None,
) -> RoutingDecision:
    """Select workflow capabilities from author text, never from model output.

    ``off`` preserves the existing declaration set. ``shadow`` computes the
    route but also preserves that set. ``routed`` exposes only required groups
    and the small permanent conversation/discovery surface. Tool authorization
    remains exclusively in ``AgentToolRegistry``.
    """

    if mode not in {"off", "shadow", "routed"}:
        raise ValueError("routing mode must be off, shadow, or routed")
    if semantic_priority not in {"supplement", "decision_first"}:
        raise ValueError("semantic priority must be supplement or decision_first")
    definition_rows = tuple(definitions)
    authorization = str(authorization_mode or "ask").strip().lower()
    text = _author_intent_text(prompt)
    object_domains = _present_object_domains(text)
    context_reader_slot = "compare" if _contains_any(text, _COMPARE_CONTEXT_CUES) else (
        "preview" if _contains_any(text, _PREVIEW_CONTEXT_CUES) else "current"
    )
    matched_rules = tuple(rule for rule in _ROUTING_RULES if _contains_any(text, rule.phrases))
    if _contains_explicit_materials_apply(text) and not any(
        rule.profile_id == "materials_apply" for rule in matched_rules
    ):
        # Numbered author selections such as “采用这 7 条” are explicit
        # adoption requests even though they cannot be represented by a
        # fixed phrase in the routing catalog.
        matched_rules = (
            *matched_rules,
            next(rule for rule in _ROUTING_RULES if rule.profile_id == "materials_apply"),
        )
    profile_ids = tuple(
        profile.id
        for profile in sorted(ROUTING_PROFILES, key=lambda row: (row.context_priority, row.id))
        if any(rule.profile_id == profile.id for rule in matched_rules)
    )
    profile_by_id = _PROFILE_BY_ID

    if not _contains_explicit_materials_apply(text):
        profile_ids = tuple(item for item in profile_ids if item != "materials_apply")
        matched_rules = tuple(rule for rule in matched_rules if rule.profile_id != "materials_apply")

    if _contains_any(text, _CANDIDATE_FORBID_CUES):
        profile_ids = tuple(
            item for item in profile_ids
            if not (
                profile_by_id[item].phase == "propose"
                or ("reviewable_candidate" in profile_by_id[item].effect_tags and profile_by_id[item].phase == "generate")
            )
        )
        kept_profiles = set(profile_ids)
        matched_rules = tuple(rule for rule in matched_rules if rule.profile_id in kept_profiles)
    if _contains_any(text, _CANON_WRITE_FORBID_CUES):
        profile_ids = tuple(
            item for item in profile_ids
            if not (
                profile_by_id[item].phase == "apply"
                and set(profile_by_id[item].object_domains)
                & {"story.chapter.canon", "story.material", "story.setting"}
            )
        )
        kept_profiles = set(profile_ids)
        matched_rules = tuple(rule for rule in matched_rules if rule.profile_id in kept_profiles)
    if _contains_any(text, _ALL_WRITE_FORBID_CUES):
        profile_ids = tuple(
            item for item in profile_ids
            if profile_by_id[item].phase not in {"propose", "apply"}
            and "reviewable_candidate" not in profile_by_id[item].effect_tags
        )
        kept_profiles = set(profile_ids)
        matched_rules = tuple(rule for rule in matched_rules if rule.profile_id in kept_profiles)

    story_apply_present = (
        "story.chapter.canon" in object_domains
        and (
            _contains_any(text, _STORY_APPLY_CUES)
            or _contains_explicit_story_apply_target(text)
        )
        and not _contains_any(text, _CANON_WRITE_FORBID_CUES)
    )
    explicit_apply_profile = any(profile_by_id[item].phase == "apply" for item in profile_ids)
    if "chapter_apply" in profile_ids and not story_apply_present:
        profile_ids = tuple(item for item in profile_ids if item != "chapter_apply")
        matched_rules = tuple(rule for rule in matched_rules if rule.profile_id != "chapter_apply")

    phase = "apply" if story_apply_present or explicit_apply_profile else "read"
    if phase != "apply" and any(profile_by_id[item].phase == "generate" for item in profile_ids):
        phase = "generate"
    elif phase != "apply" and any(profile_by_id[item].phase == "propose" for item in profile_ids):
        phase = "propose"

    # A semantic backend can recover a read workflow missed by surface rules,
    # or supplement a generate route already established by those rules. It
    # cannot establish an apply phase or open any write/command capability.
    rule_profile_ids = set(profile_ids)
    accepted_semantic_profiles: list[str] = []
    for candidate_id in sorted(
        {str(item) for item in semantic_profile_ids if str(item) in profile_by_id},
        key=lambda item: (profile_by_id[item].context_priority, item),
    ):
        if len(accepted_semantic_profiles) >= MAX_SEMANTIC_PROFILE_CANDIDATES:
            break
        candidate = profile_by_id[candidate_id]
        if (
            candidate.phase == "apply"
            or (candidate_id in rule_profile_ids and semantic_priority != "decision_first")
        ):
            continue
        if not set(candidate.object_domains) & set(object_domains):
            continue
        if candidate.phase == "generate" and phase != "generate":
            continue
        if candidate.phase not in {"read", "generate"}:
            continue
        accepted_semantic_profiles.append(candidate_id)

    if accepted_semantic_profiles and semantic_priority == "decision_first":
        # The decision model can replace only the deterministic read selection.
        # Non-read phases stay rule-owned so model output cannot create proposals,
        # writes, approvals, or command execution.
        profile_ids = tuple(item for item in profile_ids if profile_by_id[item].phase != "read")
        matched_rules = tuple(
            rule for rule in matched_rules
            if profile_by_id[rule.profile_id].phase != "read"
        )
    profile_ids = (*profile_ids, *accepted_semantic_profiles)

    required: set[str] = set()
    optional: set[str] = set()
    capability_phases: dict[str, set[str]] = {}
    for profile_id in profile_ids:
        profile = profile_by_id[profile_id]
        required.update(profile.required_capabilities)
        optional.update(profile.optional_capabilities)
    closure: set[str] = set()
    expanded_phase_pairs: set[tuple[str, str]] = set()

    def include(capability_id: str, profile_phase: str) -> None:
        pair = (capability_id, profile_phase)
        if pair in expanded_phase_pairs:
            return
        expanded_phase_pairs.add(pair)
        capability = _CAPABILITY_BY_ID.get(capability_id)
        if capability is None:
            raise ValueError(f"routing profile references unknown capability: {capability_id}")
        closure.add(capability_id)
        capability_phases.setdefault(capability_id, set()).add(profile_phase)
        for dependency in capability.requires:
            include(dependency, profile_phase)

    for profile_id in profile_ids:
        profile = profile_by_id[profile_id]
        for capability_id in profile.required_capabilities:
            include(capability_id, profile.phase)
    if context_reader_slot == "preview":
        include("story.context.preview", "read")
    direct_capabilities = required | optional
    blocked_capabilities = _blocked_capability_substitutes(closure, direct_capabilities)
    closure.difference_update(blocked_capabilities)
    for capability_id in blocked_capabilities:
        capability_phases.pop(capability_id, None)

    object_evidence_rows: list[ObjectEvidence] = []
    semantic_profile_set = set(accepted_semantic_profiles)
    for profile_id in profile_ids:
        profile = profile_by_id[profile_id]
        if profile_id in semantic_profile_set:
            for domain in sorted(set(profile.object_domains) & set(object_domains)):
                object_evidence_rows.append(
                    ObjectEvidence(profile_id, domain, f"semantic:{domain}:{object_domains[domain]}")
                )
            continue
        matching_profile_rules = [rule for rule in matched_rules if rule.profile_id == profile_id]
        if matching_profile_rules:
            rule = matching_profile_rules[0]
            phrase = _first_matching_phrase(text, rule.phrases) or rule.id
            evidence_domain = next(
                (domain for domain in profile.object_domains if domain in object_domains),
                profile.object_domains[0] if profile.object_domains else "",
            )
            if evidence_domain:
                object_evidence_rows.append(
                    ObjectEvidence(profile_id, evidence_domain, f"{rule.id}:{phrase}")
                )

    rows_by_name = {
        item.name: item
        for item in definition_rows
        if not item.legacy and (item.model_visible or item.name == "run_bash")
    }
    visible_names = set(visible_tool_names) if visible_tool_names is not None else set(rows_by_name)
    if authorization != "full":
        visible_names.discard("run_bash")
    rows_by_name = {name: row for name, row in rows_by_name.items() if name in visible_names}
    registered_rows = tuple(registered_definitions) if registered_definitions is not None else definition_rows
    registered_names = {item.name for item in registered_rows if not item.legacy}
    capability_states: list[ToolCapability] = []
    if mode == "routed":
        for capability_id in sorted(closure):
            capability = _CAPABILITY_BY_ID[capability_id]
            missing_names = set(capability.tool_names) - registered_names
            hidden_names = set(capability.tool_names) - visible_names
            if missing_names:
                capability_states.append(replace(capability, available=False, absence_reason="not_registered"))
            elif hidden_names:
                reason = "authorization_hidden" if authorization != "full" and hidden_names <= {"run_bash"} else "not_visible"
                capability_states.append(replace(capability, available=False, absence_reason=reason))
            else:
                capability_states.append(replace(capability, available=True, absence_reason=""))
    availability_by_id = {item.id: item for item in capability_states}
    unavailable_required = tuple(
        item.id for item in capability_states if item.absence_reason == "not_registered"
    ) if mode == "routed" else ()
    hidden_required = tuple(
        item.id for item in capability_states if item.absence_reason in {"authorization_hidden", "not_visible"}
    ) if mode == "routed" else ()
    selected_names: list[str] = []
    if mode != "routed":
        selected_names = [name for name in rows_by_name]
    else:
        selected_names.extend(name for name in ALWAYS_ON_TOOL_NAMES if name in rows_by_name)
        for definition in definition_rows:
            if definition.name not in rows_by_name:
                continue
            capability_id = _TOOL_CAPABILITY_ID.get(definition.name)
            if capability_id not in closure:
                continue
            state = availability_by_id.get(capability_id)
            if state is not None and not state.available:
                continue
            if capability_id == "story.context" and (
                (context_reader_slot == "preview" and definition.name == "get_current_context")
                or (context_reader_slot == "current" and definition.name == "preview_story_context")
            ):
                continue
            if definition.name == "preview_story_context" and context_reader_slot == "current":
                continue
            if definition.name == "get_current_context" and context_reader_slot == "preview":
                continue
            capability = _CAPABILITY_BY_ID[capability_id]
            supported_phases = capability_phases.get(capability_id, set())
            if definition.access != "read" and not supported_phases & {"propose", "generate", "apply"}:
                continue
            effects = set(definition.side_effects)
            if "candidate_write" in effects and "propose" not in supported_phases and "generate" not in supported_phases:
                continue
            if "canon_write" in effects and "apply" not in supported_phases:
                continue
            if set(capability.effect_tags) & _APPLY_EFFECTS and "apply" not in supported_phases:
                continue
            if definition.name == "run_bash" and not (
                authorization == "full" and "workspace_command" in profile_ids
            ):
                continue
            if definition.name not in selected_names:
                selected_names.append(definition.name)

    reason = (
        "task_capability_unavailable"
        if unavailable_required
        else ("authorization_hidden_capability" if hidden_required else ("" if profile_ids else "no_rule_match"))
    )
    return RoutingDecision(
        mode=mode,
        phase=phase,
        profile_ids=profile_ids,
        capability_ids=tuple(sorted(closure)),
        optional_capability_ids=tuple(sorted(optional - closure)),
        tool_names=tuple(selected_names),
        rule_ids=tuple(rule.id for rule in matched_rules),
        fallback_reason=reason,
        semantic_profile_ids=tuple(accepted_semantic_profiles),
        semantic_status=str(semantic_status or "not_configured")[:80],
        semantic_backend_revision=str(semantic_backend_revision or "")[:240],
        semantic_fallback_reason=str(semantic_fallback_reason or "")[:240],
        context_reader_slot=context_reader_slot,
        unavailable_capability_ids=unavailable_required,
        capability_states=tuple(capability_states),
        object_evidence=tuple(object_evidence_rows),
    )


def _author_intent_text(value: str) -> str:
    """Bound routing evidence and remove quoted/code samples before matching."""

    return bound_author_intent_text(value).casefold()


def bound_author_intent_text(value: str) -> str:
    """Return a bounded author-only route copy with quotes and code removed."""

    text = str(value or "")
    if len(text) > MAX_ROUTING_TEXT_CHARS:
        pieces = (text[:4_096], text[-4_096:])
        text = "\n".join(piece for index, piece in enumerate(pieces) if piece and piece not in pieces[:index])
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`[^`]*`", " ", text)
    text = re.sub(r"(?m)^\s*>.*$", " ", text)
    for opening, closing in (("“", "”"), ("「", "」"), ("『", "』"), ('"', '"'), ("'", "'")):
        text = re.sub(re.escape(opening) + r"[^" + re.escape(closing) + r"]*" + re.escape(closing), " ", text)
    return text


def _contains_any(text: str, phrases: Iterable[str]) -> bool:
    for phrase in phrases:
        start = 0
        normalized = phrase.casefold()
        while True:
            index = text.find(normalized, start)
            if index < 0:
                break
            prefix = text[max(0, index - 20) : index]
            if not _negated(prefix) and not _past_reported_action(prefix):
                return True
            start = index + max(1, len(normalized))
    return False


def _negated(prefix: str) -> bool:
    # Check only the current clause so a later request after a comma can still
    # be routed independently of an earlier negation.
    clause = re.split(r"[，,。；;！？!?\n]", prefix)[-1]
    return any(clause.rstrip().endswith(negation) or negation in clause[-8:] for negation in _NEGATIONS)


def _past_reported_action(prefix: str) -> bool:
    """Do not treat a reported past intention as the current author's instruction."""
    clause = re.split(r"[，,。；;！？!?\n]", prefix)[-1]
    return bool(_PAST_REPORTED_ACTION.search(clause))


def build_tool_capability_index(
    definitions: Iterable[ToolDefinition],
) -> dict[str, ToolCapability]:
    """Return the primary capability for each visible definition, failing closed."""

    result: dict[str, ToolCapability] = {}
    for definition in definitions:
        if definition.legacy or not definition.model_visible:
            continue
        capability_id = _TOOL_CAPABILITY_ID.get(definition.name)
        if capability_id is None:
            raise ValueError(f"unclassified model-visible tool: {definition.name}")
        capability = _CAPABILITY_BY_ID.get(capability_id)
        if capability is None or definition.name not in capability.tool_names:
            raise ValueError(f"invalid primary capability for tool: {definition.name}")
        if definition.name in result:
            raise ValueError(f"tool has multiple primary capabilities: {definition.name}")
        result[definition.name] = capability
    return result


def validate_routing_catalog(
    capabilities: Iterable[ToolCapability] = ROUTING_CAPABILITIES,
    profiles: Iterable[WorkflowProfile] = ROUTING_PROFILES,
    definitions: Iterable[ToolDefinition] | None = None,
) -> tuple[str, ...]:
    """Validate IDs, references, and capability dependency acyclicity."""

    errors: list[str] = []
    capability_rows = tuple(capabilities)
    profile_rows = tuple(profiles)
    capability_by_id = {item.id: item for item in capability_rows}
    profile_by_id = {item.id: item for item in profile_rows}
    definition_by_name = {item.name: item for item in definitions} if definitions is not None else {}
    if len(capability_by_id) != len(capability_rows):
        errors.append("duplicate capability id")
    if len(profile_by_id) != len(profile_rows):
        errors.append("duplicate profile id")
    tool_owners: dict[str, str] = {}
    for item in capability_rows:
        if not item.id.strip() or not item.tool_names:
            errors.append(f"capability {item.id!r} must have an id and at least one tool")
        if not item.phases or any(phase not in {"read", "propose", "generate", "apply"} for phase in item.phases):
            errors.append(f"capability {item.id} has an invalid phase")
        for name in item.tool_names:
            previous = tool_owners.setdefault(name, item.id)
            if previous != item.id:
                errors.append(f"tool {name} has multiple primary capabilities")
        for dependency in item.requires:
            if dependency not in capability_by_id:
                errors.append(f"capability {item.id} references unknown dependency {dependency}")
        for substitute in item.forbidden_substitutes:
            if substitute not in capability_by_id:
                errors.append(f"capability {item.id} forbids unknown substitute {substitute}")
        if "propose" in item.phases and set(item.effect_tags) & {"canon_change", "canon_write", "document_write"}:
            errors.append(f"proposal capability {item.id} claims a canon effect")
    for item in profile_rows:
        if not item.positive_examples or not item.negative_examples:
            errors.append(f"profile {item.id} must have positive and negative examples")
        referenced = (*item.required_capabilities, *item.optional_capabilities)
        if any(capability not in capability_by_id for capability in referenced):
            errors.append(f"profile {item.id} references an unknown capability")
        if item.phase not in {"read", "propose", "generate", "apply"}:
            errors.append(f"profile {item.id} has an invalid phase")
        if not item.memory_subjects:
            errors.append(f"profile {item.id} must declare memory subjects")
        if not item.object_domains:
            errors.append(f"profile {item.id} must declare object domains")
        if item.phase == "read" and definitions is not None:
            for capability_id in referenced:
                capability = capability_by_id.get(capability_id)
                if capability is None:
                    continue
                non_read = sorted(
                    name
                    for name in capability.tool_names
                    if name in definition_by_name and definition_by_name[name].access != "read"
                )
                if non_read:
                    errors.append(
                        f"read profile {item.id} references non-read tools through {capability_id}: "
                        + ", ".join(non_read)
                    )
    if definitions is not None:
        for definition in definition_by_name.values():
            capability_id = _TOOL_CAPABILITY_ID.get(definition.name)
            capability = capability_by_id.get(capability_id or "")
            if not definition.legacy and definition.access != "read" and not definition.side_effects:
                errors.append(f"non-read tool {definition.name} must declare side effects")
            if not definition.legacy and definition.access == "propose" and definition.auto_commit_on_approval:
                errors.append(f"proposal tool {definition.name} auto-adopts after approval")
            if not definition.legacy and "candidate_write" in definition.side_effects and (
                capability is None or "candidate_write" not in capability.effect_tags
            ):
                errors.append(f"candidate tool {definition.name} is missing a candidate capability effect")
            if not definition.legacy and "canon_write" in definition.side_effects and (
                capability is None or "apply" not in capability.phases
            ):
                errors.append(f"canon-writing tool {definition.name} is not owned by an apply capability")
            if definition.legacy or not definition.model_visible:
                continue
            if capability is None or definition.name not in capability.tool_names:
                errors.append(f"model-visible tool {definition.name} has an invalid primary capability")
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(capability_id: str) -> None:
        if capability_id in visiting:
            errors.append(f"capability dependency cycle at {capability_id}")
            return
        if capability_id in visited:
            return
        visiting.add(capability_id)
        for dependency in capability_by_id[capability_id].requires:
            if dependency in capability_by_id:
                visit(dependency)
        visiting.remove(capability_id)
        visited.add(capability_id)

    for capability_id in capability_by_id:
        visit(capability_id)
    return tuple(dict.fromkeys(errors))
