"""Server-owned capability metadata for bounded Agent tool routing.

This module describes workflows and tool ownership only. It does not grant
authorization; every tool still passes through ``AgentToolRegistry`` and the
existing author approval, project-scope, and operation-journal checks.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, replace
from typing import Iterable, Sequence

from .agent_blueprint_intent import direct_blueprint_request, without_blueprint_material
from .agent_limits import MAX_AGENT_PROMPT_CHARS
from .agent_tool_contracts import EXTERNAL_PREFETCH_LIMIT, ToolDefinition

__all__ = [
    "ROUTING_CAPABILITIES",
    "ROUTING_PROFILES",
    "ALWAYS_ON_TOOL_NAMES",
    "bound_author_intent_text",
    "RoutingDecision",
    "ToolCapability",
    "WorkflowProfile",
    "RoutingRuleAnalysis",
    "analyze_agent_tool_routing",
    "build_tool_capability_index",
    "capability_catalog_text",
    "discoverable_capability_ids",
    "discoverable_capability_members",
    "route_agent_tools",
    "validate_routing_catalog",
]

ALWAYS_ON_TOOL_NAMES = (
    "ask_user_question",
    "request_tool_capabilities",
    "tool_search",
    "web_search",
    "web_fetch",
    "calculate",
    "list_skills",
    "view_skill",
    "artifact.read",
)
MAX_SEMANTIC_PROFILE_CANDIDATES = 8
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

    def visible_members(self, registered: set[str], visible: set[str]) -> tuple[str, ...]:
        """A deployment must register the group. A session can restrict its members."""
        if not registered.issuperset(self.tool_names):
            return ()
        return tuple(name for name in self.tool_names if name in visible)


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
class RoutingRuleEvidence:
    rule_id: str
    profile_id: str
    clause_index: int
    object_domain: str
    operation: str
    evidence_level: str
    rejected_reason: str = ""
    source: str = "deterministic_rule"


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
    explicit_profile_ids: tuple[str, ...] = ()
    weak_profile_ids: tuple[str, ...] = ()
    rule_match_evidence: tuple[RoutingRuleEvidence, ...] = ()
    semantic_rejections: tuple[tuple[str, str], ...] = ()
    replaced_weak_profile_ids: tuple[str, ...] = ()
    author_constraints: tuple[str, ...] = ()


@dataclass(frozen=True)
class _RoutingRule:
    id: str
    profile_id: str
    phrases: tuple[str, ...]
    # 具体短语仍是主要证据；带实体名/口语量词的表述（例如「把 story-review
    # 这个技能改一下」）无法穷举，用有边界的正则补充，命中后仍走同一套
    # 否定/历史/假设/问法守卫。
    patterns: tuple[str, ...] = ()


@dataclass(frozen=True)
class RoutingRuleAnalysis:
    """One normalized, reusable rule pass for scheduling and route assembly."""

    text: str
    prompt_digest: bytes
    context_reader_slot: str
    profile_ids: tuple[str, ...]
    matched_rules: tuple[_RoutingRule, ...]
    rule_match_evidence: tuple[RoutingRuleEvidence, ...]
    object_domains: tuple[tuple[str, str], ...]
    has_uncovered_action: bool
    # Author-declared boundaries in the current message. They travel to the
    # execution gateway as server-owned facts so an already-discovered tool
    # still cannot cross them; they are never an approval by themselves.
    author_constraints: tuple[str, ...] = ()
    workflow_hint: str = ""

    @property
    def phase(self) -> str:
        return _routing_phase(self.profile_ids)

    def semantic_dispatch_reason(self, priority: str) -> str:
        """Use the same dispatch policy for local and remote classifiers."""
        if priority in {"off", "rules_only"}:
            return "strategy_disabled"
        if priority == "decision_first":
            return "decision_first"
        if self.workflow_hint:
            return "rules_covered"
        if not self.profile_ids:
            return "no_rule_match"
        explicit = {
            row.profile_id for row in self.rule_match_evidence
            if row.evidence_level == "explicit" and not row.rejected_reason
        }
        if any(
            row.evidence_level == "weak" and not row.rejected_reason and row.profile_id not in explicit
            for row in self.rule_match_evidence
        ):
            return "weak_rule_match"
        return "uncovered_action" if self.has_uncovered_action else "rules_covered"


_BLUEPRINT_FOR_REVIEW = r"(?:作为|暂存为|保存为)(?:全书|章节)蓝图提案(?:暂存)?供我审阅"

_ROUTING_RULES: tuple[_RoutingRule, ...] = (
    _RoutingRule("project.orientation.v1", "project_orientation",
                 ("项目概览", "项目情况", "当前项目", "故事进展", "当前上下文", "先看一下项目")),
    _RoutingRule("context.compare.v1", "context_compare",
                 ("比较当前与预览上下文", "对比当前和预览上下文", "比较当前上下文与预览", "对比两个上下文")),
    _RoutingRule("story.direction.v1", "story_direction",
                 ("后续方向", "故事走向", "怎么发展", "接下来该怎么做", "下一步怎么走")),
    _RoutingRule("semantics.v1", "semantics",
                 ("人物引用", "实体引用", "语义分析", "语义问题", "所有称呼", "别名引用", "称呼与别名问题")),
    _RoutingRule("semantics.apply.v1", "semantics_apply",
                 ("替换章节中的旧称呼", "旧称呼替换成", "改正人物引用", "把旧称呼改成", "应用语义重构")),
    _RoutingRule("review.v1", "review",
                 ("连续性问题", "做一次审阅", "审阅一下", "审阅报告", "做一次审计", "全书审计", "进行审计", "检查全书", "审阅我选定的这份修稿候选", "盲读", "盲读审稿", "盲读检查", "接缝审稿", "接缝检查", "章界接缝")),
    _RoutingRule("history.v1", "history",
                 ("提交记录", "最近的创作提交", "story commit", "版本差异", "比较这两个版本", "提交差异", "创作历史")),
    _RoutingRule("diagnostics.v1", "diagnostics",
                 ("连续性诊断", "结构诊断", "诊断结果", "诊断问题", "列出当前项目的问题", "项目问题清单")),
    _RoutingRule("narrative.catalog.v1", "narrative_catalog",
                 ("有哪些正文工作流", "先告诉我有哪些正文工作流", "列出正文工作流")),
    _RoutingRule("narrative.run.v1", "narrative_run",
                 ("用正文工作流续写", "运行正文创作", "审阅我选定的这份修稿候选"),
                 patterns=(r"生成\s*第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章的下一段",)),
    _RoutingRule("setting.catalog.v1", "setting_catalog",
                 ("已经有哪些设定候选", "有哪些设定候选", "查看设定候选")),
    _RoutingRule("setting.run.v1", "setting_run",
                 ("生成一个城市设定", "生成宗门设定", "生成设定候选", "设定工作流补全")),
    _RoutingRule("delivery.v1", "delivery",
                 ("交付", "导出预检", "预检导出", "准备导出")),
    _RoutingRule("plot.read.v1", "plot_read",
                 ("查看剧情图", "读取剧情图", "检查剧情图", "看看剧情图", "剧情图改动", "查看剧情走向图")),
    _RoutingRule("plot.propose.v1", "plot_propose",
                 ("生成剧情图", "编排剧情", "生成剧情走向图", "重推局部剧情", "重新推演局部剧情", "修改剧情图")),
    _RoutingRule("blueprint.read.v1", "blueprint",
                 ("看看蓝图", "本章蓝图", "这一章的蓝图", "查看蓝图", "读取蓝图", "参考当前蓝图", "蓝图是什么", "章节蓝图", "全书蓝图"),
                 patterns=(r"(?:读取|查看|看看)\s*第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章(?:的)?蓝图",)),
    _RoutingRule("blueprint.propose.v1", "blueprint_propose",
                 ("规划本章", "提出章节目标", "提出章节蓝图候选", "章节蓝图调整提案", "蓝图调整提案", "提出一个目标", "新的目标与冲突候选", "可审阅的调整提案", "建立章节蓝图", "新建蓝图", "拟定一份完整的全书蓝图提案", "拟定一份完整的章节蓝图提案", "章节结算", "正文结算", "补结算", "结算章节", "核对正典", "同步正典", "正典同步"),
                 patterns=(
                     _BLUEPRINT_FOR_REVIEW,
                     r"(?:帮我|请)?(?:把|为|对)?[^，,。；;！？!?\n]{0,16}(?:结算|核对正典|正典同步)",
                 )),
    _RoutingRule("style.read.v1", "style_analysis",
                 ("检查文风", "检查 ai 腔", "检查ai腔", "文风检查", "文风检测", "文风节奏", "分析文风", "分析样本", "编译文风", "查看文风", "句长", "对话占比"),
                 patterns=(
                     r"(?:检查|检测|审视|分析|评估|提取|编译|查看)[^，,。；;！？!?\n]{0,20}(?:文风|ai\s*腔|ai味|节奏|句长|对话占比|语感|隔离词)",
                 )),
    _RoutingRule("style.propose.v1", "style_propose",
                 ("暂存文风", "修改文风配置", "更新文风配置", "配文风", "配置文风", "加入禁用词", "添加禁用词", "暂存到文风配置"),
                 patterns=(
                     r"(?:暂存|配置|调整|修改|更新|补充|加入|添加)[^，,。；;！？!?\n]{0,24}(?:文风|禁用词|隔离词|语感样本|纠偏对照)",
                 )),
    _RoutingRule("workspace.research.v1", "workspace_research",
                 ("python 文件", "typescript 文件", "readme", "代码实现", "搜索文件", "检索文件",
                  "读取文件", "查看文件", "阅读文件", "读一下文件", "读取文档", "查看文档", "阅读文档",
                  "读取 pdf", "查看 pdf", "pdf 文件", ".pdf", "读取 word", "word 文档", ".docx",
                  "提取文档文字", "本地文档")),
    _RoutingRule("workspace.change.v1", "workspace_change",
                 ("修改代码", "修复代码", "修改页面", "修改设置页", "修复函数", "修复这个 python 函数", "修改文件", "应用补丁", "改一下代码")),
    _RoutingRule("workspace.runtime.v1", "workspace_runtime",
                 ("运行环境", "python 环境", "当前 python", "当前环境是否支持本地命令", "检查当前环境能力", "能不能执行本地命令", "能执行本地命令", "你能运行命令吗")),
    _RoutingRule("workspace.command.v1", "workspace_command",
                 ("运行 pytest", "执行 pytest", "运行 npm", "执行 npm", "运行 python ", "执行 python ",
                  "运行 bash", "执行 bash")),
    _RoutingRule("memory.recall.v1", "memory_recall",
                 ("记得我", "回忆一下", "回忆这个项目", "写作偏好", "项目约定", "之前的偏好")),
    _RoutingRule("memory.propose.v1", "memory_propose",
                 ("记住我", "以后偏好", "记一下我的偏好", "记一下我的格式偏好", "记一条记忆", "记一条偏好")),
    _RoutingRule("memory.forget.v1", "memory_forget",
                 ("忘掉之前", "忘记之前", "删除这条记忆", "忘记这条偏好")),
    _RoutingRule("author.clarification.v1", "author_clarification",
                 ("目标章节不明确", "需要先问作者")),
    _RoutingRule("skills.use.v1", "skill_use",
                 ("找一个技能", "找一个 figma", "查找技能", "读取技能", "skill.md", "技能说明",
                  "skillhub", "skill hub", "技能商店", "技能市场", "拆小说的技能", "拆小说技能", "写小说的技能")),
    _RoutingRule("skills.maintenance.v1", "skill_maintenance",
                 ("创建一个新的技能", "创建一个新的项目技能", "创建技能文件", "更新项目技能", "更新项目的 figma-codegen", "维护这个技能", "安装技能", "安装这个 skill", "安装这个skill", "skill 压缩包", "skill zip", "上传 skill", "修改技能说明", "更新技能说明",
                  "装个技能", "装一个技能", "装个 skill", "帮我装技能", "帮我装一个技能", "帮我安装技能", "帮我装个技能", "帮我找个技能", "帮我找一个技能", "帮我下载技能", "帮我下载一个技能")),
    _RoutingRule("skills.maintenance.verbs.v1", "skill_maintenance", (), patterns=(
        # 创建：帮我写个技能 / 新建一个技能 / 创建一个 skill / 撰写一个技能
        r"(?:新建|创建|新增|撰写|写)\s*(?:一个|个|一份|份)?\s*(?:新的?|项目)?\s*(?:skill|技能)",
        # 安装/上传：帮我安装这个技能 / 上传一个技能 zip / 上传一个 skill
        r"(?:安装|上传|导入|装入)\s*(?:一个|个|一份|份|这个|那个)?\s*(?:新的?|项目)?\s*(?:skill|技能)",
        # 更新/修改：修改技能说明 / 更新技能 / 修改这个技能（不误伤游戏里的技能树）
        r"(?:更新|修改|编辑|修订|完善|调整|改写)\s*(?:一下)?\s*(?:这个|那个|当前|项目)?\s*(?:skill|技能)(?!树|点|栏|面板|系统|等级|值)(?:\s*(?:说明|文件|内容|提示))?",
        # 装/找一个 SkillHub 商店里的技能：帮我安装这个技能 / 用 skillhub 找一个 xxx 技能。
        # A plain search/browse ("在 SkillHub 上搜索…") stays read-only; it does not
        # carry an install verb, so it falls into the read-only skill_use route.
        r"(?:装|安装)[^，。；;\n]{0,24}(?:技能|skill)",
        r"(?:帮我|请|你)(?:找|搜索|搜|查找|下载)[^，。；;\n]{0,20}(?:技能|skill)(?!.*说明)",
        r"(?:skillhub|skill hub|技能商店|技能市场)[^，。；;\n]{0,24}(?:安装|装|下载)(?:一个|个|一下)?[^，。；;\n]{0,12}(?:技能|skill)",
        # 具名技能的更新：更新 story-write 技能 / 修改 story-review 技能
        r"(?:更新|修改|编辑|修订|调整|改一下|改写)\s*(?:一下)?\s*[a-z0-9][a-z0-9_.\-/]{0,63}\s*(?:这个|那个)?\s*技能",
        # 把字句：把 story-review 这个技能改一下 / 把技能 story-review 更新了
        r"把\s*(?:技能\s*)?[a-z0-9][a-z0-9_.\-/]{0,63}\s*(?:这个|那个)?\s*技能\s*(?:更新|修改|改一下|改改|改|编辑|修订|调整)",
        r"把\s*(?:技能\s*)?[a-z0-9][a-z0-9_.\-/]{0,63}\s*(?:更新|修改|改一下|改改|改|编辑|修订|调整)(?:了|一下)?",
    )),
    _RoutingRule("skills.maintenance.edits.v1", "skill_maintenance", (), patterns=(
        # 无具名的口语：你帮我改一下技能吧 / 把技能改一下 / 更新一下技能（「技能树/技能栏」等不是）。
        r"(?:帮我|请你|你帮我|请帮我|麻烦)?\s*(?:把|将)?\s*(?:这个|那个|当前|项目)?\s*(?:skill|技能)(?!树|点|栏|面板|系统|等级|值)(?:说明|文件|内容)?\s*(?:更新|修改|改一下|改改|改|编辑|修订|调整)(?:一下|了|吧)?",
        r"(?:帮我|请你|你帮我|请帮我|麻烦)\s*(?:更新|修改|改一下|改改|改|编辑|修订|调整)\s*(?:一下|一个|个)?\s*(?:这个|那个|当前|项目)?\s*(?:skill|技能)(?!树|点|栏|面板|系统|等级|值)",
    )),
    # 附件存在时由 analyze 直接追加；phrases 为空，不参与文本匹配。
    _RoutingRule("skills.maintenance.attachment.v1", "skill_maintenance", ()),
    _RoutingRule("goal.read.v1", "goal_read",
                 ("查看当前会话目标", "查看当前目标", "读取当前目标", "读取会话目标", "查看会话目标",
                  "当前目标状态", "目标进度", "get_goal", "persistent goal"),
                 patterns=(
                     r"(?:查看|读取|看(?:一下|看看)?|检查|显示|了解)\s*(?:一下)?\s*(?:这个|当前|本)?\s*(?:会话的?|持久目标|会话目标)?\s*(?:目标(?:状态|进度|详情|情况|是什么)?|goal)",
                 )),
    _RoutingRule("goal.control.v1", "goal_control",
                 ("创建一个会话目标", "新建一个会话目标", "新建一个会话目标", "新建一个目标", "创建一个目标",
                  "更新会话目标", "修改会话目标", "更新当前目标", "修改当前目标", "暂停当前目标", "恢复当前目标",
                  "完成当前目标", "取消当前目标", "把当前目标", "暂停目标", "恢复目标", "完成目标", "取消目标",
                  "更新目标", "修改目标", "创建目标", "新建目标", "update_goal", "create_goal"),
                 patterns=(
                     r"(?:创建|新建|建立|设定|开启|开始)\s*(?:一个|个|一份|份)?\s*(?:新的?|长期的?|持久的?|会话的?|当前的?)?\s*(?:会话|持久|长期)?\s*目标",
                     r"(?:更新|修改|编辑|调整|暂停|恢复|继续|推进|完成|结束|取消|清除|标记)[^，,。；;！？!?\n]{0,12}?(?:会话目标|持久目标|长期目标|当前目标|目标模式|目标状态|目标进度)",
                 )),
)

_NEGATIONS = ("不要", "不需要", "无需", "暂不", "先不", "不必", "不用", "别", "不是", "取消")
_PAST_REPORTED_ACTION = re.compile(
    r"(?:昨天|前天|之前|上次|上回|以前|曾经|当时|早先|刚才)[^，,。；;！？!?\n]{0,80}"
    r"(?:说|提到|提过|要求|让你|打算|计划|准备|想要|决定|已经|曾经|做过|改过|写过|"
    r"讨论过|问过|看过|查过|读过|审阅过|回顾过)"
)
_APPLY_EFFECTS = frozenset({"canon_write", "document_write", "workspace_write", "external_process", "workspace_mutation"})
_DIRECT_MATERIAL_INSERT_CUES = ("直接进库", "直接入库", "写入", "写进", "保存到资料库", "提交到正典")
# An approval phrase in the same clause as an insert cue is an *adoption*
# instruction, not a new direct write ("批准后把这些故事资料写入正典").
_MATERIAL_APPROVAL_CUES = ("批准", "通过", "确认采用", "确认采纳", "同意入库", "同意进库")
# Unreviewed bulk content (a pasted list/dossier) stays a reviewable candidate
# even when the author says "直接入库": the author has not seen the generated
# fields yet. Behaviour contract: DEV-20261010-038.
_BULK_MATERIAL_LIST_CUES = ("档案清单", "清单", "列表")
_MATERIALS_APPLY_QUESTION_CUES = ("是不是", "是否", "会不会", "能不能", "可不可以", "要不要", "该不该")
_EXPLICIT_MATERIALS_APPLY_COUNT = re.compile(
    r"(?:采用|采纳|批准|通过)\s*(?:(?:这|那|上面|上述|刚才|其中|全部)\s*)?"
    r"(?:[0-9]{1,3}|[一二三四五六七八九十百]+)\s*(?:条|项)"
)
_EXPLICIT_STORY_APPLY_TARGET = re.compile(
    r"(?:写入|写进|更新(?:到)?|应用(?:到)?|保存(?:到)?|替换(?:到)?|换成|换为)\s*"
    r"(?:第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章|当前正文|现有正文|正文|章节|本章|这一章|这章|这一段|当前章节)|"
    r"(?:应用|更新|保存|写入|写进|写回)\s*[^，,。；;！？!?\n]{0,24}?(?:到|进|回)?\s*"
    r"(?:第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章|当前正文|现有正文|正文|章节|本章|这一章|这章|这一段|当前章节)|"
    r"(?:替换|换成|换为)\s*(?:当前正文|现有正文|正文|章节|本章|这一章|这章|这一段|当前章节)|"
    r"(?:替换|换成|换为)\s*第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章(?:开头|正文|段落?)?|"
    r"(?:第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章|当前正文|现有正文|正文|章节|本章|这一章|这章|这一段|当前章节)"
    r"[^，,。；;！？!?\n]{0,16}(?:替换|换成|换为)"
)
_WORKSPACE_APPLY_CUES = (
    "修改代码", "修复代码", "修改页面", "修复函数", "修改文件", "应用补丁", "改一下代码"
)
_PREVIEW_CONTEXT_CUES = ("预览另一个", "预览上下文", "试算另一个", "试算上下文", "不同的上下文", "另一个 pov", "different context")
_COMPARE_CONTEXT_CUES = ("比较当前与预览上下文", "对比当前和预览上下文", "比较当前上下文与预览", "对比两个上下文")
_CANDIDATE_FORBID_CUES = (
    "不要存候选", "不要保存候选", "不要生成候选", "不生成候选", "别生成候选", "不建候选",
    "不要创建提案", "不要生成提案", "不存提案", "不要存提案", "禁止生成候选", "禁止存候选", "不要暂存", "不要提案",
    "不需要候选", "无需候选", "不要候选", "别存候选",
)
_CANON_WRITE_FORBID_CUES = (
    "不要动正典", "不要修改正典", "不要动正文", "不要修改正文", "不要写入正文", "不改正文",
    "不要动设定本体", "不要修改设定本体", "不动设定本体", "不要写入设定本体",
    "不要写入正典", "不要写进正典", "不写入正典", "不写进正典", "先别写入正典",
    # 「不入库」一族：作者要求先审阅，而不是写正典。
    "不要入库", "不要进库", "不要落库", "不要写入资料库", "不要直接入库",
    "不直接入库", "不入库", "不进库", "不落库", "先别入库", "先别进库", "先别落库",
)
_CHAPTER_GENERATE_CUES = ("续写", "扩写", "扩成", "起草", "写一段", "生成", "补写", "改写", "润色")
_FICTION_GENERATE_CUE = re.compile(
    r"(?:续写|扩写|扩成|补写|改写|润色|写|创作|生成|起草|编写|撰写)"
    r"\s*(?:(?:一篇|一部|一个|一则|一|篇|部|个)\s*)?"
    r"[^，,。；;！？!?\n]{0,48}?"
    r"(?P<work>网络小说|长篇小说|短篇小说|小说|故事)"
    r"(?:的?(?:下一段|后续|后面|开头|结尾|正文|章节|段落))?(?:吧|呀|呢)?"
    r"(?=$|[\s，,。；;！？!?])"
)
_HYPOTHETICAL_INTENT_CUE = re.compile(r"(?:假设|假如|如果|若|倘若|举例|例如|比如)")
_META_QUOTE_CUES = (
    "翻译", "改写", "改得更礼貌", "改成疑问句", "改写成疑问句", "改写为疑问句",
    "分析", "解释", "说明", "指出", "判断", "评价", "比较", "总结",
)
_ALL_WRITE_FORBID_CUES = (
    "禁止任何写入", "不要进行任何写入", "禁止写入", "不要写入任何东西", "不允许任何写入",
    # 「不要写入任何资料/任何内容」：整句禁写，不是只禁正文。
    "不要写入任何", "不要写任何", "不要添加任何资料",
)
# Only match complete instructions. "只读第三章" selects an object, and
# "只要提案通过" states a condition, neither is a turn-wide write boundary.
_CANDIDATE_ONLY_INSTRUCTION = re.compile(
    r"(?:只|仅)(?:需|要|限|给我?|提供|生成|创建|保存|暂存|做|出)?"
    r"(?:[一二三四五六七八九十几\d]+[条份个项])?(?:可审阅的?|待审的?)?"
    r"(?:候选(?:稿|方案)?|提案|待审变更)(?:即可|就好|就行)?\s*$"
    r"|提案只(?:会)?作为待选版本保存\s*$"
    rf"|{_BLUEPRINT_FOR_REVIEW}\s*$"
)
_NO_WRITE_INSTRUCTION = re.compile(
    r"(?:只读(?:模式|分析|检查)?|(?:不要|先别|别|暂不|先不)写入?)(?=\s*(?:[：:]|$))"
    r"|不要写入资料(?!库)"
    r"|(?:只|仅)在对话(?:中|里)(?:给我看|给我候选(?:稿|方案)?|讨论|回复|展示)(?:即可|就好)?\s*$"
)
_PLANNING_CHAT_ONLY = re.compile(
    r"\s*(?:请)?(?:(?:先|暂时)?(?:别|不|不要|不用)(?:保存|提交|暂存|存)(?:为)?(?:蓝图)?(?:提案|草稿)?"
    r"|(?:只|仅)在对话(?:中|里)(?:看|聊聊)|(?:先|只)讨论)\s*"
)
_AUTHOR_LIMITS = ("candidate_only", "no_candidate", "no_write")
# Standalone mode labels and commands only. A target like "read only chapter 3"
# is a request to read that chapter, not a boundary for the entire task.
_LIMIT_COMMAND = re.compile(
    r"(?:please\s+)?(?:"
    r"(?P<candidate_only>(?:only (?:create|stage|prepare|give me) (?:a )?(?:proposal|candidate|draft)"
    r"|(?:proposals?|candidates?|drafts?) only|(?:do not|don't|never) (?:write to|modify|update) (?:the )?canon))"
    r"|(?P<no_candidate>no (?:proposals?|candidates?|drafts?)|(?:do not|don't|never) "
    r"(?:stage(?: any changes)?|(?:create|save|generate) (?:any |a )?(?:proposals?|candidates?|drafts?)))"
    r"|(?P<no_write>read[ -]only(?: mode)?|no (?:writes?|changes|edits)|"
    r"(?:do not|don't|never) (?:write|edit|change|modify|save)(?: anything| any files?| the text)?"
    r"|nur lesen|solo lectura|lecture seule|csak olvasás|sola lettura|読み取り専用|tylko do odczytu|только чтение|samo za branje)"
    r")"
)


# Keep this table explicit. A new visible tool must be reviewed and assigned a
# primary capability instead of silently becoming part of every model request.
ROUTING_CAPABILITIES: tuple[ToolCapability, ...] = (
    ToolCapability("math.calculate", "数值计算", "默认可用的确定性算术计算；不执行代码。",
                   ("calculate",), context_priority=4),
    ToolCapability("web.search", "网页资料", "默认可用的只读网页搜索与公开网页阅读；无需申请能力。",
                   ("web_search", "web_fetch"), context_priority=5),
    ToolCapability("story.context", "当前故事上下文", "读取当前章节与可追溯的项目上下文。",
                   ("get_current_context", "search_story_context", "open_story_knowledge"),
                   context_priority=10),
    ToolCapability("story.context.preview", "预览故事上下文", "预览指定 POV 或替代上下文，不与当前上下文并行读取。",
                   ("preview_story_context",), context_priority=11),
    ToolCapability("chapter.read", "章节阅读", "列出并读取正文，不修改正文。",
                   ("list_story_chapters", "read_chapter"), context_priority=12),
    ToolCapability("chapter.draft", "章节分段草稿", "将长章节分段暂存为会话候选；汇总后仍由 write_chapter 展示预览并等待作者审批。",
                   ("stage_chapter_draft_segment", "finalize_chapter_draft"),
                   phases=("generate", "apply"), context_priority=29,
                   effect_tags=("reviewable_candidate", "candidate_write"),
                   requires=("chapter.read", "story.context"),
                   mutation_domains=("agent.chapter.drafts",)),
    ToolCapability("chapter.edit", "章节编辑", "创建可审阅的章节修改或执行已授权的正文操作。",
                   ("write_chapter", "manage_chapter"), phases=("generate", "apply"),
                   context_priority=30, effect_tags=("candidate_generation", "document_write", "canon_write"),
                   requires=("chapter.read", "story.context"),
                   mutation_domains=("story.chapter.canon",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("story.direction", "故事走向", "提出故事方向問題，保持作者控制。",
                   ("ask_story_direction",), phases=("read", "generate"), context_priority=18,
                   effect_tags=("author_question",)),
    ToolCapability("materials.read", "故事资料基础阅读", "搜索故事资料，读取项目规则、资料结构与指定资料详情。",
                   ("search_story", "get_story_project", "get_story_rules", "get_material_schema",
                    "get_material_detail", "get_material_extension_properties", "list_pending_proposals"),
                   context_priority=20),
    ToolCapability("materials.read.entities", "人物与实体阅读", "按需列出或读取故事实体和实体关系图。",
                   ("list_story_entities", "get_story_entity", "get_story_graph"),
                   context_priority=21, requires=("materials.read",)),
    ToolCapability("materials.read.relationships", "人物关系阅读", "读取关系类型、关系清单与指定关系详情。",
                   ("list_story_relationships", "list_story_relation_types", "get_story_relationship"),
                   context_priority=22, requires=("materials.read.entities",)),
    ToolCapability("materials.read.timeline", "故事时间线阅读", "读取项目时间模型、指定位置资料状态与事件先后查询。",
                   ("get_story_time_model", "get_material_state_at_position", "query_story_state"),
                   context_priority=23, requires=("materials.read",)),
    ToolCapability("materials.read.plot", "故事线与伏笔阅读", "读取事实、故事线、伏笔及其证据。",
                   ("list_story_facts", "get_story_fact", "list_story_threads", "get_story_thread",
                    "trace_story_evidence", "analyze_story_change"),
                   context_priority=24, requires=("materials.read",)),
    ToolCapability("materials.read.resources", "角色资源与道具账本阅读", "按需读取指定实体在章节或当前位置的资源、道具与伤势账本。",
                   ("get_entity_resources",),
                   context_priority=25, requires=("materials.read",)),
    ToolCapability("materials.propose", "资料提案", "创建等待作者审阅的资料变更候选。",
                   ("stage_entity_change", "stage_relationship_change", "stage_fact_change",
                    "stage_material_change", "stage_thread_change", "stage_story_changeset",
                    "validate_story_changeset"),
                   phases=("propose",), context_priority=35,
                   effect_tags=("reviewable_candidate", "candidate_write"),
                   requires=("materials.read", "materials.read.entities"),
                   mutation_domains=("story.material.proposals",),
                   forbidden_substitutes=("workspace.command", "workspace.write", "chapter.edit")),
    ToolCapability("materials.proposal.reject", "驳回故事资料提案", "只将当前项目中精确指定的待审故事资料提案标记为已驳回，不修改正典。",
                   ("reject_story_proposals",), phases=("propose",), context_priority=36,
                   effect_tags=("candidate_write",), requires=("materials.read",),
                   mutation_domains=("story.material.proposal_status",),
                   forbidden_substitutes=("workspace.command", "workspace.write", "chapter.edit")),
    ToolCapability("materials.write", "故事资料与类型写入", "按作者指令维护故事资料及项目时间约定、故事位置和显式先后关系；整理或补全关系时可按需新增关系类型，先查目录并复用已有类型；扩展字段定义仍须单独高风险授权。",
                   ("write_entity_change", "write_relationship_change", "create_story_relation_type",
                    "create_material_extension_field", "write_fact_change",
                    "write_material_change", "write_thread_change", "write_story_time_model",
                    "create_story_position", "add_story_position_precedence"),
                   phases=("apply",), context_priority=35,
                   effect_tags=("canon_write", "schema_write"), requires=("materials.read.relationships",),
                   mutation_domains=("story.material.canon", "story.material.schema"),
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
                   ("list_story_audits", "list_story_findings", "create_story_audit", "run_chapter_seam_review",
                    "run_blind_reader_review"),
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
    ToolCapability("story.plot", "剧情图阅读", "核对场景、走向、作者改动和结构。",
                   ("read_plot_graph", "read_plot_node", "get_plot_changes", "validate_plot_graph"),
                   context_priority=28, requires=("story.context",)),
    ToolCapability("story.plot.propose", "剧情编排", "分批建图、提交待审图或局部修改建议。",
                   ("stage_plot_graph", "propose_plot_patch", "request_plot_confirmation"),
                   phases=("propose",), context_priority=29,
                   effect_tags=("reviewable_candidate", "candidate_write"),
                   requires=("story.plot", "story.blueprint", "chapter.read"),
                   mutation_domains=("story.plot.proposals",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("story.blueprint", "蓝图阅读", "读取章节蓝图与连续性结算。",
                   ("read_blueprint", "read_chapter_settlement"),
                   context_priority=28, requires=("story.context",)),
    ToolCapability("story.blueprint.propose", "蓝图提案", "创建待作者审阅的蓝图提案或生成连续性结算观察。",
                   ("stage_blueprint_proposal", "run_chapter_settlement", "propose_canon_from_settlement"), phases=("propose",), context_priority=29,
                   effect_tags=("reviewable_candidate", "candidate_write"), requires=("story.blueprint", "chapter.read"),
                   mutation_domains=("story.blueprint.proposals",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("story.style", "文风编译与检测", "按场景编译文风规则，检测稿件 AI 腔、专名泄漏与节奏指标，并分析样本节奏。",
                   ("compile_scene_style", "check_prose_style", "analyze_style_sample"),
                   context_priority=27, requires=("story.context",)),
    ToolCapability("story.style.propose", "文风配置提案", "轻量暂存文风参数、禁用词、示范样稿与拆书隔离的修改提案（等待作者采用）。",
                   ("stage_style_profile",), phases=("propose",), context_priority=29,
                   effect_tags=("reviewable_candidate", "candidate_write"), requires=("story.style",),
                   mutation_domains=("story.blueprint.proposals",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("workspace.read", "工作区阅读", "列出、读取、提取或搜索当前项目工作区文件。",
                   ("list_directory", "read_file", "read_document", "search_files"), context_priority=48),
    ToolCapability("workspace.write", "工作区修改", "写入或应用补丁到项目工作区。",
                   ("write_file", "apply_patch"), phases=("apply",), context_priority=52,
                   effect_tags=("workspace_write",), requires=("workspace.read",),
                   mutation_domains=("workspace.files",),
                   forbidden_substitutes=("workspace.command",)),
    ToolCapability("workspace.git", "Git 状态", "读取当前工作区 Git 状态与差异。",
                   ("git_status", "git_diff"), context_priority=56),
    ToolCapability("workspace.runtime", "运行环境", "读取本地 Agent、命令执行器和运行环境状态。",
                   ("get_agent_runtime",), context_priority=58),
    # C4：超限工具结果的原文落在 `agent_v2_tool_outputs`，模型凭 artifact_ref 分步读回。
    # 它只读**本会话**已经给出过的内容（同一批结果的另一段），不新增任何可读范围。
    ToolCapability("context.artifact", "读回被截断的工具结果", "按视图里给出的 artifact_ref 分步读回同一次工具结果的原文；"
                   "引用按项目与会话隔离，读不到别处的原文。",
                   ("artifact.read",), context_priority=59),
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
                   ("list_skills", "view_skill", "inspect_attached_skill_archive"), context_priority=68),
    ToolCapability("skills.store", "技能商店", "搜索/下载 SkillHub 候选包到私有暂存区供检查，不安装不执行。",
                   ("skill_store_search", "skill_store_inspect"), context_priority=69),
    ToolCapability("skills.write", "技能维护", "维护项目级技能文件，脚本保存后不会自动执行。",
                   ("manage_skill", "install_attached_skill_archive"), phases=("apply",), context_priority=72,
                   effect_tags=("project_skill_write",), requires=("skills.read",),
                   mutation_domains=("project.skills",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("goal.read", "会话目标读取", "读取当前会话的持久目标、阶段与轮次记录。",
                   ("get_goal",), context_priority=63),
    ToolCapability("goal.control", "会话目标控制", "创建或控制当前会话的持久目标；仍按写工具审批边界执行。",
                   ("create_goal", "update_goal"), phases=("apply",), context_priority=73,
                   effect_tags=("agent_goal_write",), requires=("goal.read",),
                   mutation_domains=("agent.goal",),
                   forbidden_substitutes=("workspace.command", "workspace.write")),
    ToolCapability("conversation", "对话控制", "向作者提出一个澄清问题。",
                   ("ask_user_question",), phases=("read", "generate"), context_priority=2,
                   effect_tags=("author_question",)),
    ToolCapability("routing.discovery", "工具能力发现", "按当前任务申请额外工具声明，不执行工具或授予权限。",
                   ("request_tool_capabilities", "tool_search"), phases=("read", "propose", "generate", "apply"),
                   context_priority=1, effect_tags=("declaration_only",)),
    ToolCapability("agent.delegation", "只读子任务",
                   "在当前任务范围内委派一次只读分析、定义会话级可复用子代理角色、向子代理发送补充指令、管理会话子代理，或受控续跑一条已终态子任务；子任务不能写正典、改权限、执行命令或再委派。",
                   ("delegate_readonly_analysis", "continue_child_run", "define_subagent", "send_subagent_message", "manage_subagents"),
                   phases=("read", "propose", "generate"),
                   context_priority=50, effect_tags=("delegation",)),
    ToolCapability("agent.delegation.staged", "协作子任务",
                   "在当前任务范围内委派一次协作子代理（仅可使用只读工具与当前授权模式下无需额外审批的安全暂存/起草工具）；产物保持暂存待审，不能写正典、改权限、执行命令或再委派。",
                   ("delegate_staged_task",), phases=("propose", "generate"),
                   context_priority=51, effect_tags=("delegation", "candidate_write")),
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
        ("chapter.read", "story.context", "narrative.run", "chapter.draft"),
        optional_capabilities=("materials.read", "story.blueprint", "story.style"),
        memory_subjects=("chapter", "voice", "character", "author_preference"), source_pipeline=("chapter_read", "draft_candidate"),
        context_priority=18, effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "chapter_apply", "应用正文修改", "只有作者明确要求写入或替换目标正文时才走应用阶段。",
        ("把刚才的版本写入第三章", "按这个修改直接更新这一段"),
        ("写一段开场", "你觉得哪里需要改", "我想先看看方案"), "apply",
        ("chapter.edit", "chapter.draft"),
        optional_capabilities=("chapter.read", "story.context", "story.blueprint", "story.blueprint.propose"),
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
        optional_capabilities=("materials.read.entities", "materials.read.relationships",
                               "materials.read.timeline", "materials.read.plot",
                               "materials.read.resources", "story.context", "story.semantics"),
        memory_subjects=("character", "relationship", "world"), source_pipeline=("material_search",),
        context_priority=22,
    ),
    WorkflowProfile(
        "materials_read_relationships", "核对人物关系", "读取相关章节与结构化关系记录，核对人物之间的关联。",
        ("查第三章人物关系", "看看第三章里几个人是什么关系", "核对第三章人物之间的关联",
         "第三章涉及的人物彼此有什么关系"),
        ("把两人的关系改成敌对", "新增一条人物关系"), "read",
        ("chapter.read", "materials.read.relationships"),
        memory_subjects=("chapter", "character", "relationship"),
        source_pipeline=("chapter_read", "relationship_list", "relationship_detail"), context_priority=20,
    ),
    WorkflowProfile(
        "materials_read_timeline", "核对事件顺序", "读取章节正文与项目时间状态，核对事件的先后顺序。",
        ("查第三章事件的时间顺序", "核对事件先后", "梳理故事时序"),
        ("调整事件顺序", "创建新的故事位置"), "read",
        ("chapter.read", "materials.read.timeline"),
        memory_subjects=("chapter", "timeline"),
        source_pipeline=("chapter_read", "time_model", "story_state_query"), context_priority=21,
    ),
    WorkflowProfile(
        "materials_read_foreshadowing", "查阅伏笔与故事线", "读取章节正文、故事线和证据记录，核对伏笔及前后照应。",
        ("检查第三章的伏笔及其前后照应", "查线索回收", "查看故事线"),
        ("新增一条伏笔", "修改故事线"), "read",
        ("chapter.read", "materials.read.plot"),
        memory_subjects=("chapter", "plot", "foreshadowing"),
        source_pipeline=("chapter_read", "story_thread_list", "story_thread_detail"), context_priority=22,
    ),
    WorkflowProfile(
        "materials_read_resources", "查阅角色资源与道具账本", "按需读取指定实体的资源、道具、伤势与消耗品账本。",
        ("查看沈清当前的道具与资源账本", "查询随身物品清单"),
        ("修改资源账本", "扣除道具"), "read",
        ("materials.read.resources",),
        memory_subjects=("character", "inventory"),
        source_pipeline=("resource_ledger",), context_priority=23,
    ),
    WorkflowProfile(
        "materials_propose", "提出资料变更", "对故事资料简介、人物档案、世界档案、关系、事实或故事线提出作者可审阅的变更。",
        ("提出一条顾宁的童年经历候选", "把世界设定整理成待审提案"),
        ("顾宁的资料是什么", "完善世界档案并直接写入"), "propose",
        ("materials.propose",), optional_capabilities=("materials.read", "story.context"),
        memory_subjects=("character", "relationship", "world", "plot"),
        source_pipeline=("material_read", "reviewable_proposal"), context_priority=30,
        effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "materials_reject", "驳回故事资料提案", "按作者当前明确要求，驳回当前项目待审清单中指定的故事资料提案；正典不变。",
        ("驳回这两条待审故事线提案", "拒绝刚才的故事线候选", "丢弃这一条故事线提案", "驳回这两项待审提案"),
        ("是否应该驳回这条故事线", "保留这条故事线提案", "查看人物资料提案"), "propose",
        ("materials.proposal.reject",), optional_capabilities=("materials.propose",),
        memory_subjects=("plot",), source_pipeline=("pending_story_material_proposal", "author_rejection", "optional_reproposal"),
        context_priority=31, effect_tags=("reviewable_candidate", "candidate_write"),
    ),
    WorkflowProfile(
        "materials_write", "直接修改故事资料", "作者要求新增、修改、整理或补全资料时按当前授权写入；普通正典资料写入记录 Story Commit，关系整理所需的新类型可随任务新增并在结果说明，优先复用目录；扩展字段定义仍需单独高风险授权。只有明确要求提案、候选或待审时才暂存。",
        ("完善本书的世界设定以及地点设定", "更新已有地点档案", "整理并补全人物关系", "给两个人物建立关系", "新建侄子关系类型", "给人物新建一个修为扩展属性", "更新人物的修为扩展属性"),
        ("把这份修改整理成待审提案", "讨论是否应该修改这条事实"), "apply",
        ("materials.write",), optional_capabilities=("materials.read",),
        memory_subjects=("character", "relationship", "world", "plot"),
        source_pipeline=("material_read", "current_author_write_instruction", "direct_story_commit_or_schema_authorization"),
        context_priority=30, effect_tags=("explicit_author_apply", "canon_write", "schema_write"),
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
        optional_capabilities=("chapter.read", "story.context", "story.diagnostics", "story.style"),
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
        "plot_read", "读取剧情图", "查看已保存的场景、路线、锁和变动。",
        ("查看剧情图", "检查剧情图"), ("生成剧情图", "重推局部剧情"), "read", ("story.plot",),
        optional_capabilities=("chapter.read", "story.blueprint"),
        memory_subjects=("chapter", "plot"), source_pipeline=("plot_read",), context_priority=28,
    ),
    WorkflowProfile(
        "plot_propose", "编排剧情图", "根据本章蓝图建图交审或提出局部修改建议。",
        ("生成剧情走向图", "重推局部剧情"), ("查看剧情图", "看看蓝图"),
        "propose", ("story.plot.propose",),
        optional_capabilities=("story.plot", "chapter.read", "story.blueprint", "story.context"),
        memory_subjects=("chapter", "plot"), source_pipeline=("plot_read", "plot_proposal"),
        context_priority=29, effect_tags=("reviewable_candidate",),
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
        optional_capabilities=("story.blueprint", "chapter.read", "chapter.edit", "story.context", "materials.read"),
        memory_subjects=("chapter", "plot"), source_pipeline=("blueprint_read", "blueprint_proposal"),
        context_priority=29, effect_tags=("reviewable_candidate",),
    ),
    WorkflowProfile(
        "style_analysis", "文风编译与检测", "按场景编译文风规则、检查草稿 AI 腔与节奏指标，或提取样本节奏参数。",
        ("检查第1章正文的 AI 腔与文风节奏", "分析这段样本文风的句长与对话占比"),
        ("把这段文风写进正典", "直接修改第1章正文"), "read", ("story.style",),
        optional_capabilities=("chapter.read", "story.blueprint", "story.context"),
        memory_subjects=("voice", "author_preference"), source_pipeline=("style_compile", "style_check"),
        context_priority=27,
    ),
    WorkflowProfile(
        "style_propose", "暂存文风配置提案", "轻量暂存全书或章节文风参数、禁用词、语感样本与隔离词表的修改提案。",
        ("把禁用词空气凝固和短句节奏暂存到文风配置", "调整全书文风为冷峻动作写实"),
        ("检查第1章正文", "直接改写正典"), "propose", ("story.style.propose",),
        optional_capabilities=("story.style", "story.blueprint", "story.context"),
        memory_subjects=("voice", "author_preference"), source_pipeline=("style_proposal",),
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
        optional_capabilities=("skills.store",),
        memory_subjects=("skill_catalog",), source_pipeline=("skill_discovery", "bounded_skill_read"),
        context_priority=68,
    ),
    WorkflowProfile(
        "skill_maintenance", "维护项目技能", "创建或维护项目技能文件，保存的脚本不会自动运行。",
        ("更新项目的 figma-codegen 技能", "创建一个新的项目技能"),
        ("找一个现有技能", "运行技能里的脚本"), "apply", ("skills.write",),
        optional_capabilities=("skills.read", "skills.store", "workspace.git"), memory_subjects=("skill_catalog",),
        source_pipeline=("skill_read", "skill_preview", "author_apply"), context_priority=72,
        effect_tags=("project_skill_write", "explicit_author_apply"),
    ),
    WorkflowProfile(
        "goal_read", "查看会话目标", "读取当前会话的持久目标、阶段与轮次记录。",
        ("查看当前会话目标", "读取当前目标状态"),
        ("为第二章提出一个目标与冲突", "规划这一章的目标"), "read", ("goal.read",),
        memory_subjects=("session_goal",), source_pipeline=("goal_snapshot",),
        context_priority=63,
    ),
    WorkflowProfile(
        "goal_control", "控制会话目标", "创建、暂停、恢复、更新或完成当前会话的持久目标；仍受写工具审批边界约束。",
        ("新建一个会话目标", "更新会话目标"),
        ("为第二章提出一个目标与冲突", "规划这一章的目标", "把顾宁的目标和经历加入人物资料"), "apply", ("goal.control",),
        optional_capabilities=("goal.read",), memory_subjects=("session_goal",),
        source_pipeline=("goal_snapshot", "goal_create", "goal_update"),
        context_priority=73, effect_tags=("agent_goal_write", "explicit_author_apply"),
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
    "materials_read_relationships": ("story.material", "story.chapter.canon"),
    "materials_read_timeline": ("story.material", "story.chapter.canon"),
    "materials_read_foreshadowing": ("story.material", "story.chapter.canon"),
    "materials_read_resources": ("story.material",),
    "materials_propose": ("story.material",),
    "materials_write": ("story.material",),
    "materials_apply": ("story.material",),
    "materials_reject": ("story.material",),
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
    "plot_read": ("story.plot",),
    "plot_propose": ("story.plot",),
    "blueprint": ("story.blueprint",),
    "blueprint_propose": ("story.blueprint",),
    "style_analysis": ("story.style",),
    "style_propose": ("story.style",),
    "workspace_research": ("workspace.files",),
    "workspace_change": ("workspace.files",),
    "workspace_runtime": ("workspace.runtime",),
    "workspace_command": ("workspace.process",),
    "memory_recall": ("project.memory",),
    "memory_propose": ("project.memory",),
    "memory_forget": ("project.memory",),
    "skill_use": ("project.skills",),
    "skill_maintenance": ("project.skills",),
    "goal_read": ("agent.goal",),
    "goal_control": ("agent.goal",),
    "author_clarification": ("story.chapter.canon",),
    "context_compare": ("story.context",),
}
ROUTING_PROFILES = tuple(
    replace(
        profile,
        object_domains=_PROFILE_OBJECT_DOMAINS[profile.id],
        # 委派是**跳任务**的能力：任何 `read`/`propose`/`generate` 阶段可委派只读分析或续跑已终态子任务，
        # 任何 `propose`/`generate` 阶段可委派暂存草案/提案协作（`apply` 阶段不开放）。
        optional_capabilities=tuple(
            dict.fromkeys(
                (
                    *profile.optional_capabilities,
                    *(("agent.delegation",) if profile.phase in {"read", "propose", "generate"} else ()),
                    *(("agent.delegation.staged",) if profile.phase in {"propose", "generate"} else ()),
                )
            )
        ),
    )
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


def capability_catalog_text(
    *,
    discoverable_ids: Iterable[str],
    declared_tool_names: Iterable[str],
    declared_capability_ids: set[str] | None = None,
    capacity_limited_ids: Iterable[str] = (),
    limit_chars: int = 6_000,
    legacy_resume: bool = False,
    compact: bool = False,
) -> str:
    """Render the compact deployment catalog the model may ask for.

    Stable id, one short description, and a read/candidate/write class. No
    schemas, no provider data, no secrets. When the catalog would exceed
    ``limit_chars`` the rows are dropped from the end and the header states how
    many are missing - ids are never silently dropped, so the model is told to
    ask for the ones it needs instead of guessing.
    """

    discoverable = {str(item) for item in discoverable_ids}
    declared = {str(name) for name in declared_tool_names}
    capacity_limited = {str(item) for item in capacity_limited_ids}
    searchable = "tool_search" in declared and not legacy_resume
    rows: list[str] = []
    for capability in sorted(ROUTING_CAPABILITIES, key=lambda item: item.id):
        if capability.id not in discoverable:
            continue
        effects = set(capability.effect_tags)
        if effects <= {"read_only", "declaration_only", "author_question"}:
            kind = "read"
        elif effects & {"canon_write", "document_write", "workspace_write", "workspace_mutation", "external_process"}:
            kind = "write"
        elif effects & {"candidate_write", "reviewable_candidate", "reviewable_artifact"}:
            kind = "candidate"
        else:
            kind = "action"
        if declared_capability_ids is not None:
            active = capability.id in declared_capability_ids
        else:
            # Keep the historical catalog byte-for-byte for paused approvals.
            active = set(capability.tool_names) <= declared or (
                capability.id == "routing.discovery" and "request_tool_capabilities" in declared
            )
        state = "declared" if active else "available"
        if capability.id in capacity_limited:
            state = "capacity_limited"
        if compact and searchable and state == "available":
            continue
        summary = capability.title
        if legacy_resume:
            boundaries = "; ".join(capability.mutation_domains) or "-"
            summary = f"{capability.description} (touches: {boundaries})"
        rows.append(f"- {capability.id} [{kind}, {state}] {summary}")

    header = (
        "Deployable tool capabilities (request_tool_capabilities). declared=now, available=next batch, "
        "capacity_limited=window capacity limit. Discovery grants no approval. "
        "For yx_ tools set op to the named operation and supply its fields directly."
    )
    if searchable:
        header += " Find deferred operations by task or name with tool_search, then request their group IDs."
    if legacy_resume:
        # Reproduce the old text solely to verify an existing paused checkpoint.
        header = (
            "Deployable tool capabilities (server catalog; ask for a group with request_tool_capabilities). "
            "`declared` means those tools are already in this request; `available` means they are declared from "
            "the next batch; `capacity_limited` means this model's window could not hold them this turn, and a "
            "request for them will report the same capacity limit. The catalog grants no permission: every write "
            "still follows the current authorization mode, and asking for a group never approves an operation."
        )
    elif any(name.startswith("external.") for name in discoverable):
        header += (" For MCP/plugins use request_tool_capabilities(groups=['external.find'], query='...')"
                   " then request the returned group ID.")

    def render(items: list[str], omitted: int) -> str:
        note = f"\n({omitted} further groups omitted from this prompt; ask for the ids you need.)" if omitted else ""
        return header + note + "\n" + "\n".join(items)

    rendered = render(rows, 0)
    total = len(rows)
    while rows and len(rendered) > limit_chars:
        rows.pop()
        rendered = render(rows, total - len(rows))
    return rendered


def discoverable_capability_members(
    *,
    registered_names: Iterable[str],
    candidate_names: Iterable[str],
    context_reader_slot: str = "compare",
    scoped_reads: bool = True,
) -> dict[str, tuple[str, ...]]:
    """Project direct grants independently of profile matching.

    A partial read grant can be requested by itself. A write group must be
    complete. DeclarationPlan separately verifies every required dependency.
    """
    if context_reader_slot not in {"current", "preview", "compare"}:
        raise ValueError("context reader slot must be current, preview, or compare")
    registered = set(registered_names)
    visible = set(candidate_names)
    members = {}
    for capability in ROUTING_CAPABILITIES:
        if capability.id == "story.context.preview" and context_reader_slot == "current":
            continue
        names = capability.visible_members(registered, visible)
        if not names:
            continue
        if names != capability.tool_names and not (scoped_reads and capability.effect_tags == ("read_only",)):
            continue
        members[capability.id] = names
    return members


def discoverable_capability_ids(
    *,
    registered_names: Iterable[str],
    candidate_names: Iterable[str],
    context_reader_slot: str = "compare",
) -> tuple[str, ...]:
    """Ordered IDs of the deployment's direct grants."""
    return tuple(sorted(discoverable_capability_members(
        registered_names=registered_names, candidate_names=candidate_names,
        context_reader_slot=context_reader_slot,
    )))


_OBJECT_DOMAIN_CUES: dict[str, tuple[str, ...]] = {
    "story.project": ("项目", "故事进展", "全书", "当前故事"),
    "story.chapter.canon": ("章节", "本章", "这一章", "这章", "正文", "这一段", "这段", "下一段", "段落", "一段", "对白", "小说"),
    "story.plot": (
        "后续方向", "故事走向", "怎么发展", "下一步怎么走", "接下来该怎么做", "接下来怎么",
        "剧情图", "剧情走向图", "剧情编排", "局部剧情",
    ),
    "story.material": (
        "资料", "关系", "事实", "设定", "故事线", "主角", "身份", "档案", "可审阅候选",
        "世界观", "魔法规则", "地点", "档案清单", "新增人物", "新建人物", "创建人物", "童年经历", "性格", "背景", "动机",
        "当前提案", "这份提案", "资源账本", "道具", "随身物品", "伤势", "消耗品", "携带资产",
    ),
    "story.entity.references": ("引用", "称呼", "别名", "实体"),
    "story.commit": ("提交", "story commit", "版本差异", "创作历史"),
    "story.narrative_workflow": ("正文工作流", "正文创作流程", "正文创作"),
    "story.setting": ("设定", "世界观", "宗门", "城市"),
    "story.delivery": ("交付", "导出", "预检"),
    "story.blueprint": ("蓝图", "章节目标", "章节规划"),
    "story.style": ("文风", "ai 腔", "ai腔", "ai味", "禁用词", "语感", "句式节奏", "对话占比", "拆书隔离", "隔离词"),
    "workspace.files": ("文件", "readme", "python", "typescript", "代码", "页面", "设置页", "函数", "工作区", "补丁", ".py", ".ts", ".md"),
    "workspace.runtime": ("运行环境", "python 环境", "当前 python", "本地命令", "agent 环境"),
    "workspace.process": ("pytest", "npm", "bash", "运行 python", "执行 python", "运行命令", "执行命令"),
    "project.memory": ("记忆", "偏好", "写作约定"),
    "project.skills": ("技能", "skill", "skill.md"),
    # 只认会话/持久目标及目标工具名，不把「章节目标」「人物目标」当作会话目标。
    "agent.goal": (
        "会话目标", "持久目标", "长期目标", "当前目标", "目标进度", "目标状态", "目标模式",
        "get_goal", "create_goal", "update_goal", "persistent goal",
        "创建一个目标", "新建一个目标", "建立目标", "更新目标", "修改目标", "查看目标", "读取目标",
        "暂停目标", "恢复目标", "完成目标", "取消目标",
    ),
    "story.context": ("上下文", "pov"),
}
_CHAPTER_NUMBER_CUE = re.compile(
    r"(?:第\s*(?:[0-9]+|[一二三四五六七八九十百]+)\s*章|"
    r"[一二三四五六七八九十百]+章|章节\s*(?:[0-9]+|[一二三四五六七八九十百]+))"
)


def _present_object_domains(text: str) -> dict[str, str]:
    evidence: dict[str, str] = {}
    for domain, cues in _OBJECT_DOMAIN_CUES.items():
        cue = next((item for item in cues if item.casefold() in text), None)
        if cue:
            evidence[domain] = cue
    chapter_match = _CHAPTER_NUMBER_CUE.search(text)
    if chapter_match:
        evidence["story.chapter.canon"] = chapter_match.group(0)
    fiction_match = _FICTION_GENERATE_CUE.search(text)
    if fiction_match:
        evidence.setdefault("story.chapter.canon", fiction_match.group("work"))
    return evidence


def _first_matching_phrase(text: str, phrases: Iterable[str]) -> str:
    return next((phrase for phrase in phrases if phrase.casefold() in text), "")


def _contains_explicit_story_apply_target(text: str) -> bool:
    for match in _EXPLICIT_STORY_APPLY_TARGET.finditer(text):
        prefix = text[max(0, match.start() - 100) : match.start()]
        if not _intent_action_rejection(prefix, len(prefix)):
            return True
    return False


_WORKFLOW_PROFILES = {
    "plot_plan": ("plot_propose", "blueprint_propose"),
    "plot_edit": ("plot_propose",),
    "continue_chapter": ("chapter_generate", "blueprint"),
    "rewrite_selection": ("chapter_generate",),
    "continuity_check": ("review", "chapter_read", "blueprint"),
    "canon_completion": ("materials_read", "materials_propose"),
}
_MANAGED_INTENT_PROFILES = frozenset({
    "chapter_read", "chapter_generate", "chapter_apply", "materials_read", "materials_propose", "materials_write",
    "materials_apply", "materials_reject", "materials_read_relationships", "materials_read_timeline",
    "materials_read_foreshadowing", "materials_read_resources",
})
_MATERIAL_TOPIC = re.compile(
    r"(?:人物|角色)[^，,。；;！？!?\n]{0,20}(?:设定|资料|档案|关系|关联|联系|经历|性格|目标)|"
    r"(?:人物之间|角色之间|彼此)[^，,。；;！？!?\n]{0,20}(?:关系|关联|联系)|"
    r"(?:人物|角色)[^，,。；;！？!?\n]{0,20}(?:扩展属性|扩展字段|自定义属性|资料字段)|"
    r"(?:主角|人物|角色)[^，,。；;！？!?\n]{0,12}(?:背景|动机|经历|性格|目标)|"
    r"(?:世界观|世界设定|世界档案|世界规则|故事资料|故事线|地点资料|地点档案|地点设定|"
    r"人物资料|人物档案|人物关系|人物设定|角色资料|角色档案|角色关系|角色设定|"
    r"童年经历|人物背景|魔法规则|人物提案|角色提案|新增人物|新建人物|创建人物|经历|性格|关系|关联|联系|事实|资料库|正典资料|当前提案|这份提案|"
    r"时间线|时间顺序|先后顺序|事件先后|时序|时间模型|伏笔|前后照应|线索回收|故事线|线索|"
    r"资源账本|道具账本|道具清单|资源清单|随身物品|伤势|携带资产)"
)
_RELATIONSHIP_READ_CUES = ("人物关系", "角色关系", "人物之间", "角色之间", "彼此", "关联", "关系", "联系")
_TIMELINE_READ_CUES = ("时间线", "时间顺序", "先后顺序", "事件先后", "时序", "时间模型", "时间约定")
_FORESHADOWING_READ_CUES = ("伏笔", "前后照应", "线索回收", "故事线", "线索")
_RESOURCE_READ_CUES = ("资源账本", "道具账本", "道具清单", "资源清单", "随身物品", "伤势", "携带资产")


def _specialized_material_read_profile(clause: str) -> str:
    """Choose a narrow read chain for requests whose subject has a dedicated schema."""

    if any(cue in clause for cue in _RELATIONSHIP_READ_CUES):
        return "materials_read_relationships"
    if any(cue in clause for cue in _TIMELINE_READ_CUES):
        return "materials_read_timeline"
    if any(cue in clause for cue in _FORESHADOWING_READ_CUES):
        return "materials_read_foreshadowing"
    if any(cue in clause for cue in _RESOURCE_READ_CUES):
        return "materials_read_resources"
    return ""


_MATERIAL_CHANGE_CUES = (
    "补充", "补上", "补全", "补齐", "完善", "新增", "新建", "创建", "建立", "添加", "增加",
    "修改", "更新", "调整", "改成", "改为", "加入", "加进", "记录", "记下", "重新提出", "提出", "重提", "整理", "生成", "删除", "移除",
    "挂上", "挂", "补",
)
_MATERIAL_REJECT_CUES = ("驳回", "拒绝", "丢弃")
_MATERIAL_CANDIDATE_REQUEST = re.compile(
    r"(?:给我|提|提出|整理成|做成|形成)\s*(?:一条|一项|一个)?"
    r"[^，,。；;！？!?\n]{0,24}(?:可审阅)?(?:候选|提案|待审变更)"
)
_MATERIAL_ADOPTION_CUES = (
    "确认采用", "确认采纳", "全部采用", "全部采纳", "采用", "采纳", "批准", "通过", "应用",
    "入库", "进库", "落库", "写入", "写进", "保存到资料库", "提交到正典",
)
_MATERIAL_READ_CUES = (
    "读取", "阅读", "读", "查看", "查一下", "查询", "查", "看看", "看一下", "看", "了解",
    "检索", "分析", "讨论", "说明", "解释", "总结", "介绍", "审阅", "比较", "对照", "对比",
    "告诉我", "有哪些问题", "有什么问题", "有哪些", "是什么身份", "是什么关系", "有什么关系", "关系是什么", "核对", "梳理", "现在是什么", "当前是什么", "现状", "区别",
    "什么影响", "有什么影响",
    "怎么", "如何",
)
_CHAPTER_READ_CUES = (
    "读取", "阅读", "读", "查看", "查一下", "查询", "查", "看看", "看一下", "看", "打开",
    "比较", "对照", "对比", "检查", "核对", "总结", "分析已有正文",
)
_MATERIAL_QUESTION_CUES = (
    *_MATERIALS_APPLY_QUESTION_CUES, "如果", "假如", "如何", "怎么", "会怎样", "有什么影响", "有什么关系", "区别",
)
_MATERIAL_REFERENCE_CUES = ("刚才", "上面", "上述", "已批准", "批准的", "确认的", "同意的", "这批", "提案", "候选", "草案", "待审变更")
_INTENT_ACTION_LOOKAHEAD = "|".join(
    re.escape(item)
    for item in sorted(
        (*_MATERIAL_READ_CUES, *_MATERIAL_CHANGE_CUES, *_MATERIAL_ADOPTION_CUES, *_MATERIAL_REJECT_CUES),
        key=len,
        reverse=True,
    )
)
_INTENT_CLAUSE_SEPARATOR = re.compile(
    r"[，,。；;！\n]+|(?<=[？!?])|\.(?=\s|$)|(?:然后|随后|接着|之后|同时)|"
    rf"(?:并|再)(?=(?:{_INTENT_ACTION_LOOKAHEAD}))"
)
_HISTORICAL_INTENT_CUE = re.compile(r"昨天|前天|之前|上次|上回|以前|曾经|当时|早先")
_CURRENT_INTENT_CUE = re.compile(r"今天|现在|本次|这次|当前")


def _find_intent_cue(clause: str, cues: Iterable[str]) -> tuple[str, int]:
    # Only the first occurrence of a literal can win. Prefer a longer cue on a tie.
    start, _, cue = min(
        ((pos, -len(cue), cue) for cue in cues if (pos := clause.find(cue)) >= 0),
        default=(-1, 0, ""),
    )
    return cue, start


def _intent_action_rejection(clause: str, start: int, *, question: bool = False) -> str:
    prefix = clause[:start]
    if _negated(prefix):
        return "negated_action"
    past = _HISTORICAL_INTENT_CUE.search(prefix)
    current = _CURRENT_INTENT_CUE.search(prefix)
    if _past_reported_action(prefix) or (past is not None and (current is None or current.start() < past.start())):
        return "historical_action"
    if _HYPOTHETICAL_INTENT_CUE.search(prefix):
        return "hypothetical_action"
    if question:
        return "question_or_hypothetical"
    return ""


def _rule_match_spans(text: str, rule: _RoutingRule) -> Iterable[tuple[int, int]]:
    """Yield bounded match spans from literal phrases and optional patterns."""

    for phrase in rule.phrases:
        literal = phrase.casefold()
        offset = 0
        while literal and (start := text.find(literal, offset)) != -1:
            offset = start + len(literal)
            yield start, offset
    for pattern in rule.patterns:
        for match in re.finditer(pattern, text, flags=re.IGNORECASE):
            if match.end() > match.start():
                yield match.start(), match.end()


def _asks_how_to_or_definition(clause: str) -> bool:
    """A how-to/what-is question asks for explanation, not a write operation."""

    stripped = clause.strip()
    probe = re.sub(
        r"^(?:请问|请|我想问一下|我想问|我想知道|想请教一下|请教一下|麻烦问一下|麻烦问下|问一下|问下)\s*",
        "", stripped,
    )
    if re.match(r"^(?:(?:我|我们|你)?\s*(?:应该|该|要|需要)?\s*)?(?:怎么|如何|怎样|为什么|为何)", probe):
        return True
    return any(
        cue in clause
        for cue in (
            "是什么意思", "是什么含义", "是什么", "什么区别", "有什么区别", "有何区别",
            "有什么不同", "有哪些步骤", "有哪些方法", "有什么方法", "有何方法", "哪些步骤",
        )
    )


def _rule_matches_current_instruction(text: str, rule: _RoutingRule) -> bool:
    profile = _PROFILE_BY_ID[rule.profile_id]
    for start, end in _rule_match_spans(text, rule):
        separators = "，,。；;！？!?\n"
        left = max((text.rfind(separator, 0, start) for separator in separators), default=-1) + 1
        right_candidates = [text.find(separator, end) for separator in separators]
        right = min((position for position in right_candidates if position >= 0), default=len(text))
        clause = text[left:right]
        local_start = start - left
        if _intent_action_rejection(clause, local_start):
            continue
        if (
            rule.profile_id in {"skill_maintenance", "goal_control", "goal_read"}
            and _asks_how_to_or_definition(clause)
        ):
            continue
        if profile.id != "story_direction" and (
            profile.phase in {"propose", "generate", "apply"}
            or "reviewable_candidate" in profile.effect_tags
        ):
            if re.match(r"^\s*(?:请)?(?:解释|说明|总结|讨论|假设|如果|假如|若)", clause):
                continue
            if profile.phase in {"propose", "apply"} or "reviewable_candidate" in profile.effect_tags:
                if (
                    clause.rstrip().endswith(("吗", "么", "呢", "?", "？"))
                    or any(cue in clause for cue in ("是否", "能不能", "可不可以", "会不会", "要不要", "该不该", "会怎样"))
                ):
                    continue
        return True
    return False


def _is_material_question(clause: str) -> bool:
    return (
        clause.rstrip().endswith(("吗", "么", "呢", "?", "？"))
        or any(cue in clause for cue in _MATERIAL_QUESTION_CUES)
    )


def _intent_rule(profile_id: str, operation: str) -> _RoutingRule:
    # These profiles already have operation/object evidence. Keep stable trace
    # identifiers without maintaining a second, unused list of example sentences.
    if profile_id in _MANAGED_INTENT_PROFILES and not profile_id.startswith("materials_read_"):
        return _RoutingRule(profile_id.replace("_", ".") + ".v1", profile_id, ())
    return _RoutingRule(f"{profile_id}.{operation}.v1", profile_id, (operation,))


def _author_write_constraints(text: str, explicit: Sequence[str] = ()) -> tuple[str, ...]:
    """Use the same explicit limits for initial routing and later tool execution."""

    clauses = re.split(r"[，,。；;！!\n]|[.:](?=\s|$)", text.casefold().replace("’", "'"))

    def current_instruction(pattern: re.Pattern[str]) -> bool:
        return any(
            not _intent_action_rejection(clause, match.start())
            for clause in clauses
            for match in pattern.finditer(clause)
        )

    constraints = set(explicit)
    direct_plan = direct_blueprint_request(text)
    for clause in clauses:
        command = _LIMIT_COMMAND.fullmatch(" ".join(clause.split()))
        if command:
            constraints.add(command.lastgroup)
        if direct_plan and _PLANNING_CHAT_ONLY.fullmatch(clause):
            constraints.add("no_write")
    if (
        direct_plan or _contains_any(text, _CANON_WRITE_FORBID_CUES)
        or current_instruction(_CANDIDATE_ONLY_INSTRUCTION)
    ):
        constraints.add("candidate_only")
    if _contains_any(text, _CANDIDATE_FORBID_CUES):
        constraints.add("no_candidate")
    if _contains_any(text, _ALL_WRITE_FORBID_CUES) or current_instruction(_NO_WRITE_INSTRUCTION):
        constraints.add("no_write")
    return tuple(item for item in _AUTHOR_LIMITS if item in constraints)


def _profile_blocked(profile: WorkflowProfile, limits: Sequence[str]) -> bool:
    """Avoid prefetching disallowed operations, regardless of which router suggested them."""
    candidate = "reviewable_candidate" in profile.effect_tags
    if "no_write" in limits and (profile.phase in {"propose", "apply"} or candidate):
        return True
    if "no_candidate" in limits and profile.id != "materials_reject" and (
        profile.phase == "propose" or candidate
    ):
        return True
    return "candidate_only" in limits and (profile.phase == "apply" or profile.id == "materials_reject")


def _routing_phase(profile_ids: Sequence[str]) -> str:
    phases = {_PROFILE_BY_ID[item].phase for item in profile_ids}
    return next((phase for phase in ("apply", "generate", "propose") if phase in phases), "read")


# Keep fallback commands to unambiguous reads and drafting. All language
# variants can use the structured workflow without adding verb × noun lists.
_EN_COMMAND = re.compile(
    r"^(?:please\s+)?(?P<verb>read|open|show|list|summarize|check|review|continue|draft|rewrite|revise)"
    r"\s+(?:(?:the|this|my|next|current|last|previous|a)\s+){0,2}"
    r"(?P<target>chapters?|passage|scene|(?:character )?relationships?|characters?|timeline|blueprint|continuity)\b"
)
_EN_READ_PROFILES = {
    "character": "materials_read",
    "relationship": "materials_read_relationships",
    "timeline": "materials_read_timeline",
    "blueprint": "blueprint",
    "continuity": "review",
}


def _english_prefetch(clause: str) -> str:
    command = _EN_COMMAND.match(clause)
    if not command:
        return ""
    target = command["target"].split()[-1].removesuffix("s")
    if command["verb"] in {"continue", "draft", "rewrite", "revise"}:
        return "chapter_generate" if target in {"chapter", "passage", "scene"} else ""
    if command["verb"] == "review" or "continuity" in clause:
        return "review"
    return _EN_READ_PROFILES.get(target, "chapter_read")


@dataclass(frozen=True)
class _AuthorInstruction:
    text: str
    constraints: tuple[str, ...]


def _analyze_author_intents(
    instruction: _AuthorInstruction,
) -> tuple[tuple[str, ...], tuple[_RoutingRule, ...], tuple[RoutingRuleEvidence, ...], dict[str, str]]:
    """Pair current operations with nearby story objects, retaining bounded evidence only."""
    text, constraints = instruction.text, instruction.constraints
    accepted: set[str] = set()
    rules: dict[str, _RoutingRule] = {}
    evidence: list[RoutingRuleEvidence] = []
    object_domains = _present_object_domains(text)
    candidate_forbidden = "no_candidate" in constraints
    all_writes_forbidden = "no_write" in constraints
    canon_write_forbidden = "candidate_only" in constraints
    # 「提案/候选/待审/暂存」出现在句子的另一小句里（「补充X，先存成待审变更」）时，
    # 整句的意图仍是先暂存，所以作为整句级证据参与判定。
    message_proposal_reference = any(
        cue in text for cue in ("提案", "候选", "待审", "暂存", "可审阅")
    )
    previous_material_object = False

    def record(profile_id: str, clause_index: int, domain: str, operation: str, level: str, reason: str = "") -> None:
        rule = _intent_rule(profile_id, operation)
        evidence.append(RoutingRuleEvidence(
            rule.id, profile_id, clause_index, domain, operation, level, reason,
        ))
        if not reason:
            accepted.add(profile_id)
            rules[rule.id] = rule

    for clause_index, raw_clause in enumerate(_INTENT_CLAUSE_SEPARATOR.split(text)):
        clause = raw_clause.strip()
        if not clause:
            continue
        if clause_index == 0 and direct_blueprint_request(text):
            object_domains.setdefault("story.blueprint", "蓝图")
            for profile_id in ("blueprint", "blueprint_propose"):
                record(profile_id, clause_index, "story.blueprint", "plan", "explicit")
            continue
        english = _english_prefetch(clause)
        if english:
            profile = _PROFILE_BY_ID[english]
            domain = profile.object_domains[0]
            object_domains.setdefault(domain, "command")
            record(english, clause_index, domain, "command", "explicit")
        domains = _present_object_domains(clause)
        has_chapter = "story.chapter.canon" in domains
        question = _is_material_question(clause)
        selected_outline_cues = (
            "按选定的这份提纲起草", "按选定提纲起草", "按这份提纲起草",
            "我选定的这份提纲继续起草",
        )
        selected_outline_starts = [
            match.start()
            for cue in selected_outline_cues
            for match in re.finditer(re.escape(cue), clause)
        ]
        selected_outline_draft = bool(selected_outline_starts) and not _intent_action_rejection(
            clause, min(selected_outline_starts), question=question
        ) and not re.match(r"^(?:请)?(?:解释|说明|总结|讨论)", clause)
        has_material = (
            "story.material" in domains
            or _MATERIAL_TOPIC.search(clause) is not None
            or _EXPLICIT_MATERIALS_APPLY_COUNT.search(clause) is not None
        )
        analysis_only = (
            "补充说明" in clause
            or ("的区别" in clause and any(cue in clause for cue in ("补充", "完善", "修改", "关系")))
        )
        recap_only = "确认讨论内容" in clause or "复述" in clause
        local_canon_forbid = any(cue in clause for cue in _CANON_WRITE_FORBID_CUES)
        material_apply, apply_start = _find_intent_cue(clause, _MATERIAL_ADOPTION_CUES)
        material_change, change_start = _find_intent_cue(clause, _MATERIAL_CHANGE_CUES)
        material_reject, reject_start = _find_intent_cue(clause, _MATERIAL_REJECT_CUES)
        material_read, read_start = _find_intent_cue(clause, _MATERIAL_READ_CUES)
        candidate_request = _MATERIAL_CANDIDATE_REQUEST.search(clause)
        inherited_material_object = not has_material and not has_chapter and previous_material_object
        proposal_adoption_reference = (
            material_apply
            and "提案" in clause
            and any(cue in clause for cue in ("批准", "通过", "采用", "采纳", "应用", "入库", "进库", "落库"))
            and "story.blueprint" not in object_domains
        )
        material_target_present = (
            has_material
            or "story.setting" in domains
            or inherited_material_object
            or bool(proposal_adoption_reference)
        )
        change_rejection = _intent_action_rejection(clause, change_start, question=question or analysis_only)
        apply_rejection = _intent_action_rejection(clause, apply_start, question=question)
        accepted_proposal = False
        accepted_write = False
        accepted_apply = False
        accepted_reject = False
        accepted_chapter_apply = False

        rejection_target_present = any(cue in clause for cue in ("故事线", "提案", "候选", "待审"))
        if material_reject and rejection_target_present:
            rejection = _intent_action_rejection(clause, reject_start, question=question)
            record(
                "materials_reject",
                clause_index,
                "story.material",
                material_reject,
                "conflict" if rejection else "explicit",
                rejection,
            )
            accepted_reject = not rejection

        if material_target_present and (material_change or candidate_request):
            explicit_proposal = (
                bool(candidate_request)
                or material_change in {"提出", "重新提出", "重提"}
                or message_proposal_reference
            )
            deletion = material_change in {"删除", "移除"}
            rejection = change_rejection
            if explicit_proposal or deletion:
                if not rejection and candidate_forbidden:
                    rejection = "candidate_forbidden"
                if not rejection and all_writes_forbidden:
                    rejection = "all_writes_forbidden"
                record(
                    "materials_propose", clause_index, "story.material", material_change or "candidate_request",
                    "conflict" if rejection else "explicit", rejection,
                )
                accepted_proposal = not rejection
            else:
                if not rejection and (local_canon_forbid or canon_write_forbidden):
                    rejection = "canon_write_forbidden"
                if not rejection and all_writes_forbidden:
                    rejection = "all_writes_forbidden"
                if rejection == "canon_write_forbidden":
                    # The author asked for the change but forbade canon writes:
                    # that is a request for a reviewable candidate, not a write.
                    record(
                        "materials_propose", clause_index, "story.material", material_change or "write",
                        "explicit", "",
                    )
                    accepted_proposal = True
                else:
                    record(
                        "materials_write", clause_index, "story.material", material_change or "write",
                        "conflict" if rejection else "explicit", rejection,
                    )
                    accepted_write = not rejection

        direct_insert_without_proposal_reference = (
            any(cue in clause for cue in _DIRECT_MATERIAL_INSERT_CUES)
            and not any(cue in clause for cue in _MATERIAL_REFERENCE_CUES)
            # 同一句里的批准语把直插变成采用（D2：「批准后把这些故事资料写入正典」）。
            and not any(cue in clause for cue in _MATERIAL_APPROVAL_CUES)
        )
        if (
            material_target_present
            and material_apply
            and direct_insert_without_proposal_reference
            and not material_change
        ):
            rejection = apply_rejection
            if not rejection and local_canon_forbid:
                rejection = "canon_write_forbidden"
            if not rejection and all_writes_forbidden:
                rejection = "all_writes_forbidden"
            if (
                any(cue in clause for cue in _BULK_MATERIAL_LIST_CUES)
                or canon_write_forbidden
                or local_canon_forbid
            ):
                # 未审阅的批量内容 / 作者明说先不要写正典：先暂存，不直接落正典。
                record(
                    "materials_propose", clause_index, "story.material", material_apply or "bulk_import",
                    "conflict" if rejection else "explicit", rejection,
                )
                accepted_proposal = not rejection
            else:
                record(
                    "materials_write", clause_index, "story.material", material_apply,
                    "conflict" if rejection else "explicit", rejection,
                )
                accepted_write = not rejection

        elif material_target_present and material_apply and not accepted_write and not accepted_proposal:
            rejection = apply_rejection
            if not rejection and local_canon_forbid:
                rejection = "canon_write_forbidden"
            if not rejection and all_writes_forbidden:
                rejection = "all_writes_forbidden"
            record(
                "materials_apply", clause_index, "story.material", material_apply,
                "conflict" if rejection else "explicit", rejection,
            )
            accepted_apply = not rejection

        if has_chapter and _contains_explicit_story_apply_target(clause):
            chapter_write, write_start = _find_intent_cue(
                clause, ("写入", "写进", "写回", "更新", "应用", "保存", "替换", "换成", "换为")
            )
            rejection = _intent_action_rejection(clause, write_start, question=question)
            if not rejection and local_canon_forbid:
                rejection = "canon_write_forbidden"
            if not rejection and all_writes_forbidden:
                rejection = "all_writes_forbidden"
            record(
                "chapter_apply", clause_index, "story.chapter.canon", chapter_write or "write",
                "conflict" if rejection else "explicit", rejection,
            )
            accepted_chapter_apply = not rejection

        if (has_chapter or selected_outline_draft) and not accepted_chapter_apply:
            chapter_generate, generate_start = _find_intent_cue(clause, _CHAPTER_GENERATE_CUES)
            if domains.get("story.chapter.canon") in {"小说", "故事"}:
                fiction_match = _FICTION_GENERATE_CUE.search(clause)
                chapter_generate = fiction_match.group(0) if fiction_match else ""
                generate_start = fiction_match.start() if fiction_match else -1
            if chapter_generate:
                rejection = _intent_action_rejection(clause, generate_start, question=question or analysis_only)
                if not rejection and candidate_forbidden:
                    rejection = "candidate_forbidden"
                if not rejection and all_writes_forbidden:
                    rejection = "all_writes_forbidden"
                record(
                    "chapter_generate", clause_index, "story.chapter.canon", chapter_generate,
                    "conflict" if rejection else "explicit", rejection,
                )

        if (
            material_target_present
            and not accepted_proposal
            and not accepted_write
            and not accepted_apply
            and not accepted_reject
        ):
            specialized_read_profile = _specialized_material_read_profile(clause)
            if material_read:
                rejection = _intent_action_rejection(clause, read_start, question=recap_only)
                record(
                    specialized_read_profile or "materials_read", clause_index, "story.material", material_read,
                    "conflict" if rejection else "explicit", rejection,
                )
            elif (
                not material_change
                and not material_apply
                and _MATERIAL_TOPIC.search(clause) is not None
                and _HISTORICAL_INTENT_CUE.search(clause) is None
                and _HYPOTHETICAL_INTENT_CUE.search(clause) is None
            ):
                record(specialized_read_profile or "materials_read", clause_index, "story.material", "topic", "weak")

        chapter_read, chapter_read_start = _find_intent_cue(clause, _CHAPTER_READ_CUES)
        static_chapter_read = "章节正文" in clause
        chapter_body_target = any(cue in clause for cue in ("正文", "段落", "章节内容", "章节文本"))
        blueprint_without_body = "story.blueprint" in domains and not chapter_body_target
        specialized_chapter_read = (
            has_chapter and bool(_specialized_material_read_profile(clause))
        )
        if (
            has_chapter
            and (chapter_read or static_chapter_read or specialized_chapter_read)
            and not accepted_chapter_apply
            and not blueprint_without_body
        ):
            operation = chapter_read or "chapter_content"
            rejection = _intent_action_rejection(clause, chapter_read_start) if chapter_read else ""
            record(
                "chapter_read", clause_index, "story.chapter.canon", operation,
                "conflict" if rejection else "explicit", rejection,
            )

        for domain, cue in domains.items():
            object_domains.setdefault(domain, cue)
        previous_material_object = has_material

    ordered_profiles = tuple(
        profile.id
        for profile in sorted(ROUTING_PROFILES, key=lambda row: (row.context_priority, row.id))
        if profile.id in accepted
    )
    return ordered_profiles, tuple(rules.values()), tuple(evidence[:128]), object_domains


_ROUTING_ACTION_CUES = (
    "读取", "阅读", "读一下", "查看", "查一下", "查询", "搜索", "打开", "预览", "比较", "对比",
    "补充", "补全", "完善", "新增", "新建", "创建", "建立", "提出", "更新", "修改", "改写", "改",
    "续写", "扩写", "起草", "写一段", "生成", "润色", "替换", "应用", "采用", "采纳", "入库",
    "进库", "写入", "写进", "驳回", "拒绝", "丢弃", "运行", "执行", "审阅", "审计", "检查", "诊断", "分析", "设计", "整理", "处理",
)


_ATTACHMENT_INSTALL_NEGATIONS = (
    "不要安装", "别安装", "不安装", "不需要安装", "不用安装", "暂不安装", "先不安装",
    "不要导入", "别导入", "不导入", "不要上传", "不上传",
    "不要更新技能", "不要修改技能", "不要创建技能", "不更新技能", "不修改技能", "不创建技能",
)
_ATTACHMENT_RULE = next(rule for rule in _ROUTING_RULES if rule.id == "skills.maintenance.attachment.v1")


def _prompt_digest(prompt: str) -> bytes:
    return hashlib.sha256(str(prompt or "").encode("utf-8", errors="surrogatepass")).digest()


def analyze_agent_tool_routing(
    prompt: str,
    *,
    skill_archive_attached: bool = False,
    confirmed_profile_ids: Sequence[str] = (),
    workflow_hint: str = "",
    author_constraints: Sequence[str] = (),
) -> RoutingRuleAnalysis:
    """Normalize and analyze current author intent once for route scheduling/merge.

    ``skill_archive_attached`` is a server-side fact from the current message's
    validated attachment snapshot. An attached Skill archive is itself an
    installation intent, so it adds the maintenance route even when the author's
    caption does not repeat the word "技能". Explicit refusal to install keeps
    the write tools closed.
    """

    instruction = without_blueprint_material(str(prompt or ""))
    text = _author_intent_text(instruction)
    # Tool selection has a head/tail budget. Write limits apply to the entire
    # validated message, including instructions outside those two windows.
    workflow_profiles = _WORKFLOW_PROFILES.get(workflow_hint, ())
    explicit = (*author_constraints, "candidate_only") if workflow_hint == "canon_completion" else author_constraints
    constraints = _author_write_constraints(
        _without_quoted_instructions(instruction[:MAX_AGENT_PROMPT_CHARS]), explicit,
    )
    intent_profile_ids, intent_rules, rule_match_evidence, object_domains = _analyze_author_intents(
        _AuthorInstruction(text, constraints)
    )
    context_reader_slot = "compare" if _contains_any(text, _COMPARE_CONTEXT_CUES) else (
        "preview" if _contains_any(text, _PREVIEW_CONTEXT_CUES) else "current"
    )
    text_rules = tuple(
        rule for rule in _ROUTING_RULES
        if rule.id != _ATTACHMENT_RULE.id
        and rule.profile_id not in _MANAGED_INTENT_PROFILES
        and _rule_matches_current_instruction(text, rule)
    )
    attachment_rules: tuple[_RoutingRule, ...] = ()
    attachment_evidence: tuple[RoutingRuleEvidence, ...] = ()
    if skill_archive_attached and not any(cue in text for cue in _ATTACHMENT_INSTALL_NEGATIONS):
        attachment_rules = (_ATTACHMENT_RULE,)
        attachment_evidence = (
            RoutingRuleEvidence(
                rule_id=_ATTACHMENT_RULE.id,
                profile_id=_ATTACHMENT_RULE.profile_id,
                clause_index=0,
                object_domain="project.skills",
                operation="install_attached_skill_archive",
                evidence_level="explicit",
            ),
        )
    # Workflow and confirmation are structured hints, never authorizations.
    confirmed = set(confirmed_profile_ids or ()) & {"materials_propose", "materials_apply"}
    structured = tuple(
        RoutingRuleEvidence(
            rule_id=f"{source}.{pid}.v1", profile_id=pid, clause_index=0,
            object_domain=_PROFILE_BY_ID[pid].object_domains[0],
            operation=pid, evidence_level="explicit", source=source,
        )
        for source, profiles in (("workflow", workflow_profiles), ("confirmation", sorted(confirmed)))
        for pid in profiles
        if not _profile_blocked(_PROFILE_BY_ID[pid], constraints)
    )
    matched_rules = text_rules + intent_rules + attachment_rules
    rule_match_evidence = (*rule_match_evidence, *attachment_evidence, *structured)
    requested = set(intent_profile_ids) | confirmed | set(workflow_profiles)
    requested.update(rule.profile_id for rule in matched_rules)
    profile_ids = tuple(
        profile.id
        for profile in sorted(ROUTING_PROFILES, key=lambda row: (row.context_priority, row.id))
        if profile.id in requested and not _profile_blocked(profile, constraints)
    )
    matched_rules = tuple(rule for rule in matched_rules if rule.profile_id in profile_ids)

    evidence_by_clause: dict[int, list[RoutingRuleEvidence]] = {}
    for item in rule_match_evidence:
        evidence_by_clause.setdefault(item.clause_index, []).append(item)
    non_managed_rules = tuple(
        rule for rule in matched_rules if rule.profile_id not in _MANAGED_INTENT_PROFILES
    )
    has_uncovered_action = False
    for clause_index, raw_clause in enumerate(_INTENT_CLAUSE_SEPARATOR.split(text)):
        clause = raw_clause.strip()
        if not clause or not _contains_any(clause, _ROUTING_ACTION_CUES):
            continue
        rule_covered = any(
            _rule_matches_current_instruction(clause, rule)
            for rule in non_managed_rules
            if rule.profile_id in profile_ids
        )
        if not evidence_by_clause.get(clause_index) and not rule_covered:
            has_uncovered_action = True
            break

    return RoutingRuleAnalysis(
        text=text,
        prompt_digest=_prompt_digest(prompt),
        context_reader_slot=context_reader_slot,
        profile_ids=profile_ids,
        matched_rules=matched_rules,
        rule_match_evidence=rule_match_evidence,
        object_domains=tuple(sorted(object_domains.items())),
        has_uncovered_action=has_uncovered_action,
        author_constraints=constraints,
        workflow_hint=workflow_hint if workflow_profiles else "",
    )


def route_agent_tools(
    prompt: str,
    definitions: Iterable[ToolDefinition],
    *,
    authorization_mode: str = "auto",
    mode: str = "routed",
    semantic_profile_ids: Iterable[str] = (),
    semantic_priority: str = "supplement",
    semantic_status: str = "not_configured",
    semantic_backend_revision: str = "",
    semantic_fallback_reason: str = "",
    rule_analysis: RoutingRuleAnalysis | None = None,
    registered_definitions: Iterable[ToolDefinition] | None = None,
    visible_tool_names: Iterable[str] | None = None,
    skill_archive_attached: bool = False,
    confirmed_profile_ids: Sequence[str] = (),
    workflow_hint: str = "",
    author_constraints: Sequence[str] = (),
) -> RoutingDecision:
    """Select workflow capabilities from author text, never from model output.

    ``off`` preserves the existing declaration set. ``shadow`` computes the
    route but also preserves that set. ``routed`` exposes only required groups
    and the small permanent conversation/discovery/web-research surface. Tool authorization
    remains exclusively in ``AgentToolRegistry``.
    """

    if mode not in {"off", "shadow", "routed"}:
        raise ValueError("routing mode must be off, shadow, or routed")
    if semantic_priority not in {"supplement", "rules_first", "decision_first"}:
        raise ValueError("semantic priority must be supplement, rules_first, or decision_first")
    definition_rows = tuple(definitions)
    authorization = str(authorization_mode or "auto").strip().lower()
    analysis = rule_analysis or analyze_agent_tool_routing(
        prompt,
        skill_archive_attached=skill_archive_attached,
        confirmed_profile_ids=confirmed_profile_ids,
        workflow_hint=workflow_hint,
        author_constraints=author_constraints,
    )
    if rule_analysis is not None and (
        analysis.prompt_digest != _prompt_digest(prompt)
        or (workflow_hint and analysis.workflow_hint != workflow_hint)
        or not set(author_constraints).issubset(analysis.author_constraints)
    ):
        raise ValueError("routing rule analysis does not match the author prompt")
    text = analysis.text
    context_reader_slot = analysis.context_reader_slot
    matched_rules = analysis.matched_rules
    rule_match_evidence = analysis.rule_match_evidence
    object_domains = dict(analysis.object_domains)
    profile_ids = analysis.profile_ids
    profile_by_id = _PROFILE_BY_ID

    # Semantic selection can fill any catalog phase under the priority policies;
    # authorization remains enforced by the tool registry.
    rule_profile_ids = set(profile_ids)
    weak_profile_domains: dict[str, set[str]] = {}
    explicit_rule_profiles = {
        item.profile_id for item in rule_match_evidence
        if item.evidence_level == "explicit" and not item.rejected_reason
    }
    rejected_rule_profiles = {
        item.profile_id for item in rule_match_evidence if item.rejected_reason
    }
    for item in rule_match_evidence:
        if (
            item.profile_id in rule_profile_ids
            and item.profile_id not in explicit_rule_profiles
            and item.evidence_level == "weak"
            and not item.rejected_reason
        ):
            weak_profile_domains.setdefault(item.profile_id, set()).add(item.object_domain)
    accepted_semantic_profiles: list[str] = []
    replaced_weak_profiles: set[str] = set()
    semantic_rejections: list[tuple[str, str]] = []
    submitted_semantic_ids = {str(item) for item in semantic_profile_ids}
    for _unknown in sorted(submitted_semantic_ids - set(profile_by_id))[:16]:
        semantic_rejections.append(("<unknown>", "unknown_profile"))
    for candidate_id in sorted(
        submitted_semantic_ids & set(profile_by_id),
        key=lambda item: (profile_by_id[item].context_priority, item),
    ):
        if len(accepted_semantic_profiles) >= MAX_SEMANTIC_PROFILE_CANDIDATES:
            break
        candidate = profile_by_id[candidate_id]
        matching_weak = {
            profile_id
            for profile_id, domains in weak_profile_domains.items()
            if domains & set(candidate.object_domains)
        }
        rejection = ""
        if semantic_status not in {"ready", "partial"}:
            rejection = "semantic_status_not_selectable"
        elif _profile_blocked(candidate, analysis.author_constraints):
            rejection = "author_constraint"
        elif candidate_id in rejected_rule_profiles and candidate_id not in rule_profile_ids:
            rejection = "explicit_rule_rejected"
        elif candidate_id in rule_profile_ids and semantic_priority == "supplement":
            rejection = "rule_already_selected"
        elif candidate_id in rule_profile_ids and candidate_id not in matching_weak:
            rejection = "explicit_rule_preserved"
        if candidate.phase not in {"read", "generate", "propose", "apply"}:
            # Catalog sanity only: an unknown phase is not a routable profile.
            # TA03 removed the previous phase/object-domain mutual exclusion
            # (`phase_forbidden`, `phase_mismatch`, `object_domain_mismatch`):
            # a recommendation only shapes the first batch, and authorization
            # is decided by the execution gateway, so a wrong pick costs a
            # first-batch lookup, not a permission.
            rejection = rejection or "phase_forbidden"
        if rejection:
            if len(semantic_rejections) < 32:
                semantic_rejections.append((candidate_id, rejection))
            continue
        if semantic_priority in {"rules_first", "decision_first"} and matching_weak:
            replaced_weak_profiles.update(matching_weak)
        accepted_semantic_profiles.append(candidate_id)

    if semantic_priority in {"rules_first", "decision_first"} and semantic_status == "none":
        replaced_weak_profiles.update(weak_profile_domains)
    if replaced_weak_profiles:
        profile_ids = tuple(item for item in profile_ids if item not in replaced_weak_profiles)
        matched_rules = tuple(
            rule for rule in matched_rules
            if rule.profile_id not in replaced_weak_profiles
        )
    profile_ids = tuple(dict.fromkeys((*profile_ids, *accepted_semantic_profiles)))
    phase = _routing_phase(profile_ids)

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
    # 只读委派与受控续跑是**跳任务**能力：`read`/`propose`/`generate` 阶段的任务都可能想把核查交给
    # 子任务或续跑已终态子任务。直接纳入 closure；`apply` 的写路径仍然拿不到它。
    if profile_ids and phase in {"read", "propose", "generate"}:
        include("agent.delegation", phase)
    if profile_ids and phase in {"propose", "generate"}:
        include("agent.delegation.staged", phase)
    if context_reader_slot == "preview":
        include("story.context.preview", "read")
    # Optional capabilities are normally available only as substitutes. The
    # skill store group is an explicit reading/材料 path of skill maintenance:
    # browsing and staging a candidate package must be declared together with
    # the install tools, while installing still needs the approval gateway.
    for profile_id in profile_ids:
        profile = profile_by_id[profile_id]
        if "skills.store" in profile.optional_capabilities:
            include("skills.store", profile.phase)
        if profile.id == "chapter_apply":
            if "story.blueprint" in profile.optional_capabilities:
                include("story.blueprint", "read")
            if "story.blueprint.propose" in profile.optional_capabilities:
                include("story.blueprint.propose", "propose")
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
        intent_rows = [
            item for item in rule_match_evidence
            if item.profile_id == profile_id and not item.rejected_reason
        ]
        if intent_rows:
            seen_evidence: set[tuple[str, str]] = set()
            for item in intent_rows:
                key = (item.object_domain, item.rule_id)
                if key in seen_evidence:
                    continue
                seen_evidence.add(key)
                object_evidence_rows.append(ObjectEvidence(
                    profile_id,
                    item.object_domain,
                    f"{item.rule_id}:clause:{item.clause_index}:{item.operation}:{item.evidence_level}",
                ))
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
            elif not capability.visible_members(registered_names, visible_names):
                reason = "authorization_hidden" if authorization != "full" and hidden_names <= {"run_bash"} else "not_visible"
                capability_states.append(replace(capability, available=False, absence_reason=reason))
            else:
                capability_states.append(replace(capability, available=True, absence_reason=""))
    availability_by_id = {item.id: item for item in capability_states}
    # These groups describe gaps in the proposed preload, including optional
    # capabilities. They are diagnostic only, never a condition for starting a turn.
    unregistered_groups = tuple(
        item.id for item in capability_states if item.absence_reason == "not_registered"
    )
    has_hidden_groups = any(
        item.absence_reason in {"authorization_hidden", "not_visible"} for item in capability_states
    )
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

    if mode == "routed":
        # Defer large external catalogs as a unit. Keep small grants and
        # custom agents that explicitly exclude discovery directly usable.
        external = [row.name for row in rows_by_name.values() if getattr(row, "bound_external", False)]
        if len(external) <= EXTERNAL_PREFETCH_LIMIT or "request_tool_capabilities" not in selected_names:
            selected_names.extend(name for name in external if name not in selected_names)
        if not selected_names or (not profile_ids and "request_tool_capabilities" not in selected_names):
            # Custom agents may have a question/skills surface but no way to
            # load deferred tools. Preserve their direct, side-effect-free reads.
            selected_names.extend(
                row.name for row in rows_by_name.values()
                if row.name not in selected_names
                and row.access == "read" and not row.requires_approval and not row.side_effects
                and row.category not in {"mcp.external", "plugin", "agent.delegation"}
                and row.name != "run_bash"
                and not (row.name == "preview_story_context" and context_reader_slot == "current")
                and not (row.name == "get_current_context" and context_reader_slot == "preview")
            )

    reason = (
        "task_capability_unavailable"
        if unregistered_groups
        else ("authorization_hidden_capability" if has_hidden_groups else ("" if profile_ids else "no_rule_match"))
    )
    # Specialized profiles narrow the actual capability closure, but retain
    # the long-standing read intent label in the public decision for existing
    # traces and consumers. This alias is reporting-only; it must not re-expand
    # the optional groups from the former broad profile.
    reported_profile_ids = profile_ids
    legacy_read_alias = False
    if any(
        item in profile_ids
        for item in (
            "materials_read_relationships",
            "materials_read_timeline",
            "materials_read_foreshadowing",
            "materials_read_resources",
        )
    ) and "materials_read" not in profile_ids:
        reported_profile_ids = (*profile_ids, "materials_read")
        legacy_read_alias = True
    reported_object_evidence = list(object_evidence_rows)
    if legacy_read_alias:
        source_evidence = next(
            (
                item for item in object_evidence_rows
                if item.profile_id in {
                    "materials_read_relationships", "materials_read_timeline",
                    "materials_read_foreshadowing", "materials_read_resources",
                }
            ),
            None,
        )
        if source_evidence is not None:
            reported_object_evidence.append(ObjectEvidence(
                "materials_read",
                source_evidence.object_domain,
                f"legacy_alias:{source_evidence.evidence_ref}",
            ))
    explicit_profile_ids = {
        item.profile_id for item in rule_match_evidence
        if item.evidence_level == "explicit" and not item.rejected_reason
    }
    weak_profile_ids = {
        item.profile_id for item in rule_match_evidence
        if item.evidence_level == "weak" and not item.rejected_reason
    }
    if legacy_read_alias:
        specialized_read_profiles = {
            "materials_read_relationships", "materials_read_timeline",
            "materials_read_foreshadowing", "materials_read_resources",
        }
        if explicit_profile_ids & specialized_read_profiles:
            explicit_profile_ids.add("materials_read")
        if weak_profile_ids & specialized_read_profiles:
            weak_profile_ids.add("materials_read")
    return RoutingDecision(
        mode=mode,
        phase=phase,
        profile_ids=reported_profile_ids,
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
        unavailable_capability_ids=unregistered_groups,
        capability_states=tuple(capability_states),
        object_evidence=tuple(reported_object_evidence),
        explicit_profile_ids=tuple(
            profile_id for profile_id in reported_profile_ids if profile_id in explicit_profile_ids
        ),
        weak_profile_ids=tuple(
            profile_id for profile_id in reported_profile_ids if profile_id in weak_profile_ids
        ),
        rule_match_evidence=rule_match_evidence,
        semantic_rejections=tuple(semantic_rejections),
        replaced_weak_profile_ids=tuple(sorted(replaced_weak_profiles)),
        author_constraints=tuple(analysis.author_constraints),
    )


def _author_intent_text(value: str) -> str:
    """Keep quoted targets for an outer action, but never import quoted commands."""

    text = str(value or "")
    if len(text) > MAX_ROUTING_TEXT_CHARS:
        pieces = (text[:4_096], text[-4_096:])
        text = "\n".join(piece for index, piece in enumerate(pieces) if piece and piece not in pieces[:index])
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"(?m)^\s*>.*$", " ", text)
    text = re.sub(r"引号中的[^，,。；;！？!?\n]{0,40}(?:请求|句子|命令)", " ", text)
    operation_cues = (
        *_MATERIAL_CHANGE_CUES, *_MATERIAL_ADOPTION_CUES, *_MATERIAL_REJECT_CUES, *_WORKSPACE_APPLY_CUES,
        "读取", "阅读", "读", "查看", "看看", "查一下", "查询", "搜索", "查找", "打开",
        "运行", "执行", "续写", "扩写", "起草", "生成", "润色", "替换", "换成", "换为", "写一段",
    )

    def has_operation(candidate: str) -> bool:
        folded = candidate.casefold()
        return any(cue.casefold() in folded for cue in operation_cues)

    quoted = re.compile(r"“[^”]*”|‘[^’]*’|「[^」]*」|『[^』]*』|\"[^\"]*\"|'[^']*'|`[^`]*`")

    def keep_target(match: re.Match[str]) -> str:
        inner = match.group(0)[1:-1]
        outside = text[:match.start()] + text[match.end():]
        meta_request = any(cue.casefold() in outside.casefold() for cue in _META_QUOTE_CUES)
        return f" {inner} " if has_operation(outside) and not has_operation(inner) and not meta_request else " "

    return quoted.sub(keep_target, text).casefold()


def bound_author_intent_text(value: str) -> str:
    """Return a bounded author-only route copy with quotes and code removed."""

    text = without_blueprint_material(str(value or ""))
    if len(text) > MAX_ROUTING_TEXT_CHARS:
        pieces = (text[:4_096], text[-4_096:])
        text = "\n".join(piece for index, piece in enumerate(pieces) if piece and piece not in pieces[:index])
    return _without_quoted_instructions(text)


def _without_quoted_instructions(text: str) -> str:
    text = re.sub(r"```[\s\S]*?```", " ", text)
    text = re.sub(r"`[^`]*`", " ", text)
    text = re.sub(r"(?m)^\s*>.*$", " ", text)
    text = re.sub(r"(?<=[a-zA-Z])'(?=[a-zA-Z])", "’", text)
    for opening, closing in (("“", "”"), ("‘", "’"), ("「", "」"), ("『", "』"), ('"', '"'), ("'", "'")):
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
