"""Per-message collaboration decisions. The ordinary tool-driven workflow stays independent."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import replace
from pathlib import Path
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from .agent_author_constraints import author_write_constraints
from .agent_blueprint_intent import author_can_propose_blueprint
from .agent_child_policy import CHILD_PROFILE_READONLY, DELEGATION_TOOLS, DEFAULT_CHILD_POLICY, READONLY_DELEGATION_TOOL
from .agent_experts import EXPERTS, PROSE_REVIEWERS
from .agent_tool_routing import analyze_agent_tool_routing, bound_author_intent_text


class _GraphRef(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    graph_id: str = Field(min_length=1, max_length=200)
    revision: int = Field(ge=1)
    route_id: str = Field(min_length=1, max_length=200)
    node_ids: list[str] = Field(max_length=256)


class _Preference(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)
    mode: Literal["solo", "auto", "selected"]
    custom_agent_ids: list[str] = Field(default_factory=list, max_length=12)
    subagent_types: list[str] = Field(default_factory=list, max_length=12)
    exclude_agent_ids: list[str] = Field(default_factory=list, max_length=128)
    count: int | None = Field(default=None, ge=1, le=12)
    independent_branches: bool = False
    graph_ref: _GraphRef | None = None

    @model_validator(mode="after")
    def check(self):
        self.subagent_types = [item.lower() for item in self.subagent_types]
        for items in (self.custom_agent_ids, self.subagent_types, self.exclude_agent_ids,
                      self.graph_ref.node_ids if self.graph_ref else []):
            if len(set(items)) != len(items) or any(not item or len(item) > 200 for item in items):
                raise ValueError("请核对协作成员或剧情图选段。")
        named = len(self.custom_agent_ids) + len(self.subagent_types)
        if set(self.custom_agent_ids) & set(self.exclude_agent_ids):
            raise ValueError("同一人不能同时指定和排除。")
        if self.mode == "solo" and (named or self.count or self.independent_branches):
            raise ValueError("仅主执笔不能同时邀请协作者。")
        if named > (self.count or DEFAULT_CHILD_POLICY.max_children_per_parent):
            raise ValueError("指定人数超过本轮协作人数。")
        if self.independent_branches and (named > 3 or self.count is not None and self.count not in (2, 3)):
            raise ValueError("请选择两至三位助手分别推演。")
        if self.graph_ref and not self.independent_branches:
            raise ValueError("仅独立推演能引用这段剧情图。")
        return self


def validate_preference(value: Any) -> dict[str, Any]:
    return _Preference.model_validate(value).model_dump(exclude_defaults=True, exclude_none=True)


_DOMAINS = {
    "文风": ("文风", "语气", "用词"),
    "人物": ("人物", "动机", "角色", "对话", "关系", "感情", "对白", "情感"),
    "悬疑": ("悬疑", "线索", "伏笔", "铺垫", "推理"),
    "节奏": ("节奏", "阅读体验", "张力", "读者"),
    "设定": ("设定", "世界观", "规则", "代价"),
    "衔接": ("跨章", "衔接", "时间线", "前后文", "连续性", "一致性"),
    "结构": ("结构", "情节", "剧情", "大纲", "布局", "蓝图"),
}
_FOCUS = {
    "人物": "从人物的意愿和动作入手", "悬疑": "沿着未解的线索推想", "节奏": "从读者何时知道什么入手",
    "设定": "想一想既有规则会产生什么影响", "衔接": "核对前文的铺垫和后续影响", "结构": "寻找另一种事件顺序和后果",
}
_MULTIPLE = re.compile(
    r"(?:[两二三四五六七八九十2-9]位|多人|多位|几个)(?:不同的?)?(?:助手|专家|智能体|编辑|顾问)"
    r"|(?:不同|多位)(?:助手|专家|智能体)|分别推演|各想一种走向|独立意见|多视角|多角度|分头(?:想|看|分析)"
)
_SOLO = re.compile(r"仅主执笔|只(?:要|用|让)?主执笔|只(?:要|用|让)?你(?:来|自己|一人|一个人)|你自己来|(?:(?<![分特])别|不要|不用|禁止)(?:再)?(?:分工|协作|委派|派发|找其他|请其他|邀请)")
_NUMBERS = {"两": 2, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}
UNKNOWN_INVITEE = "找不到点名的助手，请核对名称或选择其他人。"


def collaboration_prompt(story, turn):
    """Remove verified material tokens only from the copy used to resolve invitations."""
    prompt = turn["prompt"]
    refs = (turn.get("context") or {}).get("mentioned_references")
    if not refs or not re.search(r"[@＠]", prompt):
        return prompt
    labels = set()
    documents = chapter_labels = None
    for ref in refs:
        if not isinstance(ref, Mapping):
            continue
        label = ref.get("label")
        if not label or label not in prompt:
            continue
        source, _, key = str(ref.get("source_id") or "").partition(":")
        kind = ref.get("kind")
        if not key:
            continue
        if source == kind == "chapter":
            chapter = story.get_chapter(key)
            if chapter and label == (chapter["title"] or key):
                labels.add(label)
        elif source == "entity" and kind in {"character", "place", "world", "world_rule", "entity"}:
            entity = story.get_entity(key)
            if entity and entity["status"] == "active" and label == (entity["name"] or key):
                labels.add(label)
        elif source == kind == "document":
            from .document_store import DocumentStore

            documents = documents or DocumentStore(story)
            row = documents.get(key)
            if row and not row.get("trashed_at") and not row.get("needs_reassociation") and Path(row["path"]).stem == label:
                labels.add(label)
        elif source == kind == "blueprint":
            if key.startswith("chapter:") and chapter_labels is None:
                chapter_labels = {
                    f"chapter:{row['id']}": f"第{i}章蓝图 · {row['title'] or row['id']}"
                    for i, row in enumerate(story.chapter_sequence(), 1)
                }
            expected = "本书蓝图" if key == "book" else (chapter_labels or {}).get(key)
            if label == expected and story.blueprint_service().current(key).get("alignment") != "empty":
                labels.add(label)
    if not labels:
        return prompt
    choices = "|".join(re.escape(label) for label in sorted(labels, key=len, reverse=True))
    # A separator prevents "请@资料 小雪" from turning into "请 小雪".
    return re.sub(rf"[@＠](?:{choices})(?=$|[\s@＠，,、。！？!?：:；;]|作为|作样章|[和与][@＠])", "，", prompt)


def author_requests_solo(prompt):
    return bool(_SOLO.search(bound_author_intent_text(prompt)))


def keep_session_delegation(pref, prompt):
    """Only after resolving all invitations. Bare auto isn't an implicit solo veto."""
    if pref != {"mode": "auto"}:
        return False
    request = bound_author_intent_text(prompt)
    return not (_SOLO.search(request)
                or re.search(r"蓝图|大纲|章纲|卷纲|构思|走向|试写|推演|只讨论两种可能", request))


def _normalize_prose_name(text):
    return re.sub(r"去[ \t　]*ai[ \t　]*味专家", "去AI味专家", text, flags=re.I)


_PROSE_NAMES = {_normalize_prose_name(EXPERTS[key]["name"]): key for key in PROSE_REVIEWERS}
_OTHER_BUILTINS = [(row["name"], "session", key) for key, row in EXPERTS.items() if key not in PROSE_REVIEWERS]
_INVITE = re.compile(
    r"(?P<decline>(?<![分特])别|不要|不用|无需|禁止|不必|勿|不(?=请|邀请|让|叫|再请))"
    r"(?:再)?\s*(?:(?:请|邀请|叫|让|找)\s*)?|(?:请|邀请|叫|让)\s*|(?=[@＠])"
)
_NAME_END = re.compile(r"(?:来|帮|参与|参加|看|分析|检查|核对|和|与|、|一起|分别|各看|各自|\s|$)")
_PROSE_ACTION = re.compile(r"(?:审|对照|对比|比较|给|以|按|从|读|把|先|各|[，,。！？：:])")
_AT_BOUNDARY = re.compile(r"[\s@＠，,、。！？!?：:；;]|$")
_SEPARATOR = re.compile(r"\s*(?:和|与|、)\s*")
_STYLE_CHECK = re.compile(r"文风(?:是否)?一致性?|文风偏移")


def _invitations(text, agents, definitions, *, declines_only=False):
    """Parse names and vetoes together. A veto cannot later qualify as a positive mention."""
    text = _normalize_prose_name(text)
    known = [(_normalize_prose_name(str(a.get("name") or "")), "agent", a.get("agent_id")) for a in agents]
    known += [(str(d.get("name") or ""), "session", d.get("name")) for d in definitions]
    known += [(name, "session", key) for name, key in _PROSE_NAMES.items()]
    names = sorted({name for name, _, _ in known if name}, key=len, reverse=True)
    aliases = sorted({*names, *(key for _, _, key in known if key)}, key=len, reverse=True)
    # The picker directly invites only the two prose reviewers. An author can
    # still ask the main model not to use any of the other built-in experts.
    all_roles = [*known, *_OTHER_BUILTINS]
    veto_aliases = sorted({token for name, _, key in all_roles for token in (name, key) if token},
                          key=len, reverse=True)
    invited, declined, unmasked = [], set(), []
    end = copied = 0
    for invitation in _INVITE.finditer(text):
        if invitation.start() < end:
            continue
        veto = invitation["decline"] is not None
        if declines_only and not veto:
            continue
        pos = invitation.end()
        group = _MULTIPLE.match(text, pos) if veto else None
        if group:
            end = group.end()
        while not group and pos < len(text):
            marked = text[pos] in "@＠"
            if marked:
                pos += 1
            names_here = veto_aliases if veto else aliases if marked else names
            name = next((n for n in names_here if text.startswith(n, pos)), "")
            stop = pos + len(name)
            separator = _SEPARATOR.match(text, stop)
            if marked and not veto and name not in _PROSE_NAMES:
                # An unverified title such as @晚风看海 must not grant access to 晚风.
                boundary = _AT_BOUNDARY.match(text, stop) or (
                    separator and text.startswith(("@", "＠", *names), separator.end()))
            else:
                boundary = (_NAME_END.match(text, stop) or name in _PROSE_NAMES and _PROSE_ACTION.match(text, stop)
                            or (marked or veto) and _AT_BOUNDARY.match(text, stop))
            if not name or not boundary:
                if marked and not veto:
                    raise ValueError(UNKNOWN_INVITEE)
                break
            hits = [(kind, key) for label, kind, key in (all_roles if veto else known)
                    if name == label or (marked or veto) and name == key]
            if veto:
                declined.update(hits)
            elif len(hits) > 1:
                raise ValueError("有同名助手，请在指定协作里选择具体成员。")
            elif hits[0] not in invited:
                invited.append(hits[0])
            end = stop
            if not separator:
                break
            pos = separator.end()
        if veto and end > invitation.start():
            unmasked.append(text[copied:invitation.start()])
            copied = end
    unmasked.append(text[copied:])
    return "，".join(unmasked), invited, declined


def declined_invitees(store, context, agents=None):
    """Use the original instruction for the availability check and the final dispatch."""
    turn = store.get_turn(context.turn_id)
    if not turn or turn["session_id"] != context.session_id:
        return set()
    preference = (turn.get("context") or {}).get("creative_team") or {}
    excluded = {("agent", key) for key in preference.get("exclude_agent_ids") or ()}
    if not any(m["decline"] for m in _INVITE.finditer(turn.get("prompt") or "")):
        return excluded
    instruction = bound_author_intent_text(collaboration_prompt(store.story_store, turn))
    if agents is None:
        from .agent_simulations import list_story_custom_agents

        agents = list_story_custom_agents(store.story_store)
    roles = store.list_session_subagent_definitions(context.session_id)
    _, _, declined = _invitations(instruction, agents, roles, declines_only=True)
    return excluded | declined


def explicit_agent_ids(store, context, agents):
    """Resolve opt-outs only from the saved author request, never a model's tool arguments."""
    if not any(a.get("auto_participate") is False for a in agents):
        return set()
    turn = store.get_turn(context.turn_id)
    if not turn or turn["session_id"] != context.session_id:
        return set()
    preference = (turn.get("context") or {}).get("creative_team") or {}
    instruction = bound_author_intent_text(collaboration_prompt(store.story_store, turn))
    if preference.get("mode") == "solo":
        return set()
    selected = set(preference.get("custom_agent_ids") or ())
    try:
        roles = store.list_session_subagent_definitions(context.session_id)
        instruction, invited, declined = _invitations(instruction, agents, roles)
        selected.update(key for kind, key in invited if kind == "agent")
        selected.difference_update(key for kind, key in declined if kind == "agent")
    except ValueError:
        pass  # An ambiguous name grants no permission.
    if _SOLO.search(instruction):
        return set()
    return selected.difference(preference.get("exclude_agent_ids") or ())


def eligible_expert(row, main_id, excluded):
    # A role player belongs in the theatre. Its private knowledge cannot be merged with an author snapshot.
    return bool(row and row.get("agent_id") not in {"default", main_id, *excluded}
                and row.get("enabled", True) and not row.get("entity_id")
                and row.get("role_kind") not in {"actor", "character"})


def _matches(text, domain):
    if domain == "AI 味":
        return bool(re.search(r"ai\s*味", text, re.I))
    if domain == "文风一致性":
        return bool(_STYLE_CHECK.search(text))
    return any(word in text for word in _DOMAINS.get(domain, (domain,)))


def _member(role, reason, *, agent="", definition="", focus=""):
    return {"role": role[:80], "custom_agent_id": agent, "subagent_type": definition,
            "reason": reason, "focus": _FOCUS.get(focus, focus)}


def choose_team(pref, prompt, agents, definitions, main_id):
    """Return distinct roles in display order, without reserving work or widening access."""
    text = bound_author_intent_text(prompt)
    if pref["mode"] == "solo":
        return []
    explicit = [("agent", aid) for aid in pref.get("custom_agent_ids", [])]
    explicit += [("session", name) for name in pref.get("subagent_types", [])]
    text, invited, declined = _invitations(text, agents, definitions)
    for named in invited:
        if named not in explicit:
            explicit.append(named)
    if declined.intersection(explicit):
        raise ValueError("同一人不能同时指定和排除。")
    independent = pref.get("independent_branches")
    if _SOLO.search(text):
        if explicit or pref["mode"] == "selected" or independent:
            raise ValueError("这次同时要求了单人和多人，请先确定参与方式。")
        return []
    request = _MULTIPLE.search(text)
    # Pre-allocate only when the author requested particular people or parallel work.
    # A topic such as "全书核对" does not commit a number of experts or spend their budget.
    if not (explicit or pref.get("count") or pref["mode"] == "selected" or independent or request):
        return []
    number = re.search(r"([两二三四五六七八九十]|\d+)位(?:不同的?)?(?:助手|专家|智能体|编辑|顾问)", text)
    wanted = (_NUMBERS.get(number[1]) or int(number[1])) if number else 0
    count = pref.get("count") or wanted or max(2 if independent or request or not explicit else 1, len(explicit))
    if count < len(explicit) or count > (3 if independent else 12) or (wanted and count != wanted):
        raise ValueError("请核对这次需要的协作人数。")
    excluded = set(pref.get("exclude_agent_ids", []))
    excluded.update(key for kind, key in declined if kind == "agent")
    available = {a["agent_id"]: a for a in agents if eligible_expert(a, main_id, excluded)}
    defined = {d["name"]: d for d in definitions if d.get("profile", CHILD_PROFILE_READONLY) == CHILD_PROFILE_READONLY}
    for kind, key in declined:
        if kind == "session":
            defined.pop(key, None)
    members = []
    named_specialties = {}
    for kind, key in explicit:
        if kind == "session" and key in PROSE_REVIEWERS:
            if independent:
                raise ValueError("正文审读专家只提供审读意见，请在独立推演时另选助手。")
            members.append(_member(EXPERTS[key]["name"], "作者点名", definition=key, focus=EXPERTS[key]["description"]))
            continue
        row = (available if kind == "agent" else defined).pop(key, None)
        if not row:
            raise ValueError("点名的助手不可用、已被排除或不适合同一份资料。请重新选择。")
        named_specialties[len(members)] = row.get("specialties") or [row.get("description") or ""]
        members.append(_member(row["name"], "作者点名", agent=key if kind == "agent" else "",
                               definition=key if kind == "session" else ""))
    # Only after the author requested a team. A single writing question never
    # reserves a reviewer just because it contains a style keyword.
    reviewers = {} if independent else {"AI 味": "expert_deai", "文风一致性": "expert_style_consistency"}
    covered = {m["subagent_type"] for m in members}
    domains = [d for d, key in reviewers.items() if key not in covered and _matches(text, d)]
    # A compound topic like 文风一致性 must not also reserve 文风 and 衔接 slots.
    other_topics = _STYLE_CHECK.sub("", text) if reviewers else text
    domains.extend(d for d in _DOMAINS if _matches(other_topics, d))
    for row in sorted(available.values(), key=lambda item: item["agent_id"]):
        for tag in row.get("specialties") or ():
            if tag and tag in text and not any(_matches(tag, d) for d in domains):
                domains.append(tag)
    # Named experts keep their place. Match the remaining positions independently.
    requested_domains = set(domains)
    for index, item in enumerate(members):
        tags = named_specialties.get(index, ())
        if not item["focus"] and (domain := next((d for d in domains if any(_matches(t, d) for t in tags)), None)):
            domains.remove(domain)
            item["focus"] = _FOCUS.get(domain, domain)
    domains.extend(d for d in dict.fromkeys(("人物", "结构", *_DOMAINS)) if d not in requested_domains)
    if not domains:
        domains = list(_DOMAINS)
    next_focus = 0
    for item in members:
        if not item["focus"]:
            domain = domains[next_focus % len(domains)]
            item["focus"] = _FOCUS.get(domain, domain)
            next_focus += 1
    for _ in range(len(members), count):
        domain = domains[next_focus % len(domains)]
        next_focus += 1
        candidates = []
        for aid, row in available.items():
            if not row.get("auto_participate", True):
                continue
            specialty = any(_matches(tag, domain) for tag in row.get("specialties", []))
            bio = " ".join(str(row.get(key, "")) for key in ("name", "role_kind", "persona_prompt"))
            if specialty or _matches(bio, domain):
                candidates.append((0 if specialty else 1, aid))
        if candidates:
            priority, aid = min(candidates)
            row = available.pop(aid)
            members.append(_member(row["name"], f"{'擅长' if priority == 0 else '角色匹配'}{domain}",
                                   agent=aid, focus=domain))
            continue
        name = next((key for key, row in sorted(defined.items())
                     if _matches(f"{key} {row.get('description', '')}", domain)), "")
        if name:
            defined.pop(name)
            members.append(_member(name, f"本次对话的{domain}助手", definition=name, focus=domain))
        elif (key := reviewers.get(domain)) and ("session", key) not in declined and not any(m["subagent_type"] == key for m in members):
            members.append(_member(EXPERTS[key]["name"], f"擅长{domain}", definition=key, focus=EXPERTS[key]["description"]))
        else:
            members.append(_member(f"{domain}顾问", f"本轮临时分工 · {domain}", focus=domain))
    return members


def restrict_parent(context, registry, prompt, result=None, findings=()):
    """Restrict both the initial tool set and later dynamic discovery for this turn only."""
    snapshot = dict(context.context_snapshot)
    automatic = result is None
    runner = None
    if automatic and snapshot.get("_team_collaboration_licensed") and context.child_delegator:
        snapshot["_creative_consultation"] = True
        runner = replace(context.child_delegator, auto_enable_team=False)
    else:
        snapshot["_team_collaboration_enabled"] = False
        snapshot["_team_collaboration_licensed"] = False
        snapshot.pop("_available_custom_agents", None)
        snapshot.pop("_defined_subagents", None)
    if result is not None:
        snapshot["creative_team_result"] = result
        snapshot["_creative_team_findings"] = findings
    independent = snapshot["creative_team"].get("independent_branches")
    legacy = "_intent_policy_version" not in snapshot
    if legacy:
        # Reproduce the declaration for pre-policy turns, including suspended approvals.
        route = analyze_agent_tool_routing(prompt)
        planning = "blueprint_propose" in route.profile_ids
        limits = route.author_constraints
        permitted = snapshot.get("write_policy") not in {"no_candidate", "no_write"}
    else:
        planning = isinstance(snapshot.get("_blueprint_request"), Mapping)
        limits = author_write_constraints(prompt, (snapshot.get("write_policy", ""),))
        permitted = (snapshot.get("_intent_policy_version") == 1 and author_can_propose_blueprint(snapshot)
                     and not {"no_write", "no_candidate", "no_blueprint_write"}.intersection(limits))
    restricted = (automatic or independent or result["members"] or planning or "no_write" in limits)
    proposal = (planning and permitted and not independent and (automatic or result["status"] in {"complete", "solo"}))
    names = set()
    for definition in registry.visible_definitions(context):
        if definition.name in DELEGATION_TOOLS:
            if runner and definition.name == READONLY_DELEGATION_TOOL:
                names.add(definition.name)
            continue
        if restricted and (definition.bound_external or definition.name == "run_bash"):
            continue
        if not legacy and definition.name == "stage_blueprint_proposal" and not proposal:
            continue
        if restricted and definition.access != "read":
            if definition.name not in {"ask_user_question", "ask_story_direction", "request_tool_capabilities", "tool_search"}:
                if not proposal or definition.name != "stage_blueprint_proposal":
                    continue
        names.add(definition.name)
    snapshot["_creative_team_proposal"] = bool(proposal)
    snapshot["_creative_team_restricted"] = bool(restricted)
    return replace(context, context_snapshot=snapshot, allowed_tool_names=frozenset(names),
                   available_tool_names=frozenset(names), child_delegator=runner)


def check_creative_tool(context, definition):
    """Enforce one-off delegation and writing limits even across resumed tool batches."""
    from .agent_tool_outcomes import ToolRejected

    snapshot = context.context_snapshot
    if definition.name in DELEGATION_TOOLS:
        if (definition.name == READONLY_DELEGATION_TOOL and snapshot.get("_creative_consultation")
                and context.child_delegator and snapshot["creative_team"].get("mode") == "auto"):
            return
        raise ToolRejected("本轮协作已按作者选择安排，不能另行邀请或修改成员。")
    if (snapshot.get("_creative_team_restricted") or snapshot["creative_team"].get("independent_branches")):
        if definition.access == "read" and not definition.bound_external and definition.name != "run_bash":
            return
        if definition.name in {"ask_user_question", "ask_story_direction", "request_tool_capabilities", "tool_search"}:
            return
        if definition.name == "stage_blueprint_proposal" and snapshot.get("_creative_team_proposal"):
            return
        raise ToolRejected("本轮只允许讨论或已明确请求的一份待审蓝图。")
