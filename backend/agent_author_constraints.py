"""Host-owned write vetoes. No routing label or model-provided value grants permission."""

from __future__ import annotations

import re
from typing import Any, Iterable, Mapping, Sequence

from .agent_blueprint_intent import direct_blueprint_request, without_blueprint_material
from .agent_limits import MAX_AGENT_PROMPT_CHARS

ANSWER_LIMITS_KEY = "_agent_answer_constraints"
ANSWER_LIMITS_VERSION = 1

_BLUEPRINT_FOR_REVIEW = r"(?:作为|暂存为|保存为)(?:全书|章节)蓝图提案(?:暂存)?供我审阅"
_NEGATIONS = ("不要", "不需要", "无需", "暂不", "先不", "不必", "不用", "别", "不是", "取消")
_PAST_REPORTED_ACTION = re.compile(
    r"(?:昨天|前天|之前|上次|上回|以前|曾经|当时|早先|刚才)[^，,。；;！？!?\n]{0,80}"
    r"(?:说|提到|提过|要求|让你|打算|计划|准备|想要|决定|已经|曾经|做过|改过|写过|"
    r"讨论过|问过|看过|查过|读过|审阅过|回顾过)"
)
_CANDIDATE_FORBID_CUES = (
    "不要存候选", "不要保存候选", "不要生成候选", "不生成候选", "别生成候选", "不建候选",
    "不要创建提案", "不要生成提案", "不存提案", "不要存提案", "禁止生成候选", "禁止存候选", "不要暂存", "不要提案",
    "不要建候选", "不要创建候选", "不要保存提案", "别建候选", "不需要候选", "无需候选", "不要候选", "别存候选",
)
_CANON_WRITE_FORBID_CUES = (
    "不要动正典", "不要修改正典",
    "不要动设定本体", "不要修改设定本体", "不动设定本体", "不要写入设定本体",
    "不要写入正典", "不要写进正典", "不写入正典", "不写进正典", "先别写入正典",
    # 「不入库」一族：作者要求先审阅，而不是写正典。
    "不要入库", "不要进库", "不要落库", "不要写入资料库", "不要直接入库",
    "不直接入库", "不入库", "不进库", "不落库", "先别入库", "先别进库", "先别落库",
)
_HYPOTHETICAL_INTENT_CUE = re.compile(r"(?:假设|假如|如果|若|倘若|举例|例如|比如)")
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
    r"(?:只读(?:模式|分析|检查)?|(?:不要|先别|别|暂时?不|先不|不用|不必)(?:写入?|保存|修改|提交|改动?|落笔)|(?:只|仅)(?:讨论|聊聊))(?=\s*(?:[：:]|$))"
    r"|(?:只|仅)在对话(?:中|里)(?:给我看|给我候选(?:稿|方案)?|讨论|回复|展示)(?:即可|就好)?\s*$"
)
_PLANNING_CHAT_ONLY = re.compile(
    r"\s*(?:请)?(?:(?:先|暂时)?(?:别|不|不要|不用)(?:保存|提交|暂存|存)(?:为)?(?:蓝图)?(?:提案|草稿)?"
    r"|(?:只|仅)在对话(?:中|里)(?:看|聊聊)|(?:先|只)讨论)\s*"
)
AUTHOR_LIMITS = (
    "candidate_only", "no_candidate", "no_write",
    "no_manuscript_write", "no_material_write", "no_blueprint_write",
)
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
_HISTORICAL_INTENT_CUE = re.compile(r"昨天|前天|之前|上次|上回|以前|曾经|当时|早先")
_CURRENT_INTENT_CUE = re.compile(r"今天|现在|本次|这次|当前")
_OBJECT_VETO = re.compile(
    r"(?:不要|先别|别|暂不|先不|不用|不必|不|禁止)(?:再|直接)?(?:写入?|更新|保存|修改|改动?|动|续写|创建|生成|暂存)"
)
_VETO_TARGET = re.compile(
    r"\s*(?:这|那)?(?:个|些|份|段|条|一份|一个|一段)?(?:现有|当前|正式|已有|全书|章节|本章)?"
    r"(?:(?P<no_manuscript_write>正文|章节|文稿)"
    r"|(?P<no_material_write>(?:人物|角色|世界观|项目)?(?:资料(?!库)|设定(?!本体)|档案))"
    r"|(?P<no_blueprint_write>蓝图|大纲|章纲))"
)
_VETO_JOIN = re.compile(r"\s*(?:、|或者?|和|以及|及|与|/)")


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


def unquoted_author_text(prompt: str) -> str:
    """Remove passages, titles, quotations and code before looking for commands."""
    text = without_blueprint_material(str(prompt or "")[:MAX_AGENT_PROMPT_CHARS])
    return _without_quoted_instructions(text)


def author_write_constraints(prompt: str, explicit: Sequence[str] = ()) -> tuple[str, ...]:
    """Use the same explicit limits for initial routing and later tool execution."""

    text = unquoted_author_text(prompt)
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
        for veto in _OBJECT_VETO.finditer(clause):
            if _intent_action_rejection(clause, veto.start()):
                continue
            # A single prohibition can govern several adjacent objects. Never
            # carry it through a new verb or a following positive instruction.
            position = veto.end()
            while target := _VETO_TARGET.match(clause, position):
                constraints.add(target.lastgroup)
                join = _VETO_JOIN.match(clause, target.end())
                if not join:
                    break
                position = join.end()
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
    return tuple(item for item in AUTHOR_LIMITS if item in constraints)


def snapshot_constraints(snapshot: Mapping[str, Any]) -> frozenset[str]:
    """Take the intersection of allowed actions without mutating either manifest."""
    limits = {str(snapshot.get("write_policy") or "")}
    if snapshot.get("workflow") == "canon_completion":
        limits.add("candidate_only")
    for key in ("tool_exposure_manifest", "_agent_tool_exposure_manifest"):
        manifest = snapshot.get(key)
        values = manifest.get("author_constraints") if isinstance(manifest, Mapping) else None
        if isinstance(values, (list, tuple)):
            limits.update(str(item) for item in values)
    sources = snapshot.get(ANSWER_LIMITS_KEY, {})
    if not isinstance(sources, Mapping) or not set(sources).issubset(AUTHOR_LIMITS):
        return frozenset({"no_write"})
    limits.update(sources)
    return frozenset(limits.intersection(AUTHOR_LIMITS))


def answer_constraint_sources(interactions: Iterable[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    """Keep only the first evidence for each veto. Older databases need no migration."""
    sources = {}
    for item in interactions:
        if item.get("kind") != "question" or item.get("status") != "resolved":
            continue
        decision = item.get("decision")
        answer = decision.get("answer") if isinstance(decision, Mapping) else None
        if not isinstance(answer, str) or not item.get("id") or not item.get("version"):
            raise ValueError("incomplete resolved question")
        for limit in author_write_constraints(answer):
            sources.setdefault(limit, {
                "interaction_id": item["id"], "version": item["version"],
                "policy_version": ANSWER_LIMITS_VERSION,
            })
    return sources


def synthetic_turn(snapshot: Mapping[str, Any]) -> bool:
    """Only an ordinary author message may count as a direct adoption decision."""
    return (
        snapshot.get("_intent_source") == "dispatch"
        or snapshot.get("kind") == "planstep" or "goal_id" in snapshot or "goal_round" in snapshot
        or bool(snapshot.get("_plot_phase") or snapshot.get("_child_artifact_scope"))
        or bool(snapshot.get("recovery_continuation") or snapshot.get("resume_recovery_mode"))
    )
