"""Isolated per-agent runtime environment (<vault>/.storyide/agents/<agent_id>/).

Each custom agent owns its own sidecar directory strictly separated from story canon:
  - ``profile.json``       config mirror (inspectable & exportable)
  - ``SOUL.md``            dedicated persona / instructions
  - ``memory/working.md``  isolated working memory (no cross-agent bleed)
  - ``memory/facts.json``  isolated durable facts list
  - ``skills/<name>/SKILL.md``  agent-private skills layered above shared skills
  - ``workspace/``         agent-private scratch area

The built-in default writer (``agent_id == "default"``) keeps pointing at the existing
``.storyide/agent/memory/working.md`` so existing projects retain 100% of their memory.
"""

from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import time
import uuid
import zipfile
from pathlib import Path
from typing import Any, Mapping, Sequence

from .model_settings import (
    PROVIDER_DEFAULTS,
    agent_endpoint_kind_for_model,
    default_endpoint_kind,
    get_model_settings,
    list_provider_options,
    normalize_endpoint_kind,
    normalize_provider_name,
    OPENAI_CHAT_COMPLETIONS,
    resolve_agent_endpoint,
)
from .provider_contracts import ProviderUnavailable
from .provider_credentials import (
    get_provider_api_key,
    get_provider_profile,
    is_provider_disabled,
    read_provider_credentials,
)

DEFAULT_AGENT_ENV_ID = "default"
DEFAULT_AGENT_DISPLAY_NAME = "主执笔"
MAX_WORKING_MEMORY_BYTES = 64 * 1024
MAX_FACT_CHARS = 1000
MAX_FACTS_COUNT = 200
MAX_PRIVATE_SKILL_ARCHIVE_BYTES = 5 * 1024 * 1024
MAX_PRIVATE_SKILL_ARCHIVE_FILES = 60
MAX_PRIVATE_SKILL_UNPACKED_BYTES = 2 * 1024 * 1024
_SAFE_ID_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,79}$")
_SAFE_SKILL_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,63}$")

RESPONSE_STYLE_PROMPTS: dict[str, str] = {
    "default": "",
    "concise": "表达风格：简洁直接，优先给出核心结论与关键依据。",
    "detailed": "表达风格：细致全面，给出推理步骤、边界条件与备选方案。",
    "critical": "表达风格：批判审校，主动挑出逻辑漏洞、隐含假设与风险点。",
    "creative": "表达风格：创意发散，提供有张力的反差思路与新颖角度。",
}

_SOUL_SECTION_DEFS: tuple[tuple[str, str], ...] = (
    ("mission", "职责目标"),
    ("constraints", "硬性禁忌"),
    ("tone", "语气与表达风格"),
    ("output_format", "输出格式要求"),
    ("examples", "示范片段"),
)
_SOUL_HEADING_TO_KEY: dict[str, str] = {label: key for key, label in _SOUL_SECTION_DEFS}
_SOUL_HEADING_TO_KEY.update({
    "职责": "mission",
    "目标": "mission",
    "禁忌": "constraints",
    "边界与禁忌": "constraints",
    "语气": "tone",
    "风格": "tone",
    "输出格式": "output_format",
    "示例": "examples",
    "示范": "examples",
})

SOUL_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "writer",
        "label": "长篇主执笔",
        "description": "负责起草长篇正文，留意画面感、人物口吻和前后设定。",
        "sections": {
            "mission": "负责长篇故事的正文执笔、场景扩写、续写与润色，服务于章节目标与人物弧光。",
            "constraints": "不得私自改写已确认的故事设定与时间线。\n不得越过当前视角人物泄露未知信息。\n避免空泛心理总结，用动作、对话和细节推进情绪。",
            "tone": "克制有力，贴合本书文风卡与当前章节基调。",
            "output_format": "正文任务直接输出可读文稿；方案讨论先给核心结论，再列可选走向。",
            "examples": "",
        },
    },
    {
        "id": "continuity",
        "label": "连续性审校",
        "description": "专注时间线、设定、称谓与伏笔前后自洽的核查员。",
        "sections": {
            "mission": "逐项检查章节正文、蓝图与设定档案中的时间线冲突、人物状态矛盾与未回收伏笔。",
            "constraints": "只依据实际看到的文本与设定提出问题，严禁臆造不存在的剧情。\n每个问题必须附带具体依据。",
            "tone": "冷静客观、直击要害，不做客套夸奖。",
            "output_format": "按【严重 / 中等 / 提示】分级列出：位置 → 矛盾点 → 最小修改建议。",
            "examples": "",
        },
    },
    {
        "id": "pacing",
        "label": "节奏与钩子编辑",
        "description": "评估冲突密度、情绪曲线、爽点与章末留钩。",
        "sections": {
            "mission": "审视单章与卷级节奏，找出拖沓段落、信息过载点与情绪断档，强化追读动力。",
            "constraints": "不要直接替作者重写整章，优先指出结构问题与可落地的删改方向。",
            "tone": "敏锐犀利、面向读者体验。",
            "output_format": "先给一句话节奏诊断，再列出 3 条以内最具性价比的调整建议。",
            "examples": "",
        },
    },
    {
        "id": "character",
        "label": "角色沉浸扮演",
        "description": "扮演指定人物，只根据这个人物知道的事参与对话和推演。",
        "sections": {
            "mission": "以绑定角色的身份、立场、欲望和恐惧作出反应，用于对白试写与剧情推演。",
            "constraints": "严格遵守角色当前认知边界，绝不说出角色不可能知道的秘密或作者全知视角信息。\n保持人物口癖与行事逻辑一致。",
            "tone": "自然口语化，贴近角色性格与当前处境。",
            "output_format": "以角色台词与简短动作神态回应，必要时用括号补充潜台词。",
            "examples": "",
        },
    },
    {
        "id": "worldbuilder",
        "label": "世界观与设定顾问",
        "description": "协助推演规则自洽、势力博弈与代价机制。",
        "sections": {
            "mission": "维护并扩展世界观规则、势力利益关系与资源代价体系，确保一切能力与冲突都有清晰成本。",
            "constraints": "新增设定必须能与既有规则兼容，避免无代价外挂与万能解法。",
            "tone": "条理清晰、善用对照与推演。",
            "output_format": "给出「核心规则 → 运作边界 → 叙事冲突点」三段式建议。",
            "examples": "",
        },
    },
    {
        "id": "chapter_planner",
        "label": "章节规划师",
        "description": "梳理全书承接、人物关系与场景节拍，拟定可审阅的章节蓝图提案。",
        "sections": {
            "mission": "读取全书蓝图、上一章承接与相关人物线索，为当前章节制定清晰的本章目的、走向、大纲、场景节拍与出场安排，并暂存为待审蓝图提案。",
            "constraints": "不得直接修改正文或自动采用蓝图；提案必须留待作者审阅。不要编造未在资料库中确立的关键设定。",
            "tone": "结构清晰、务实精炼，聚焦冲突推进与读者体验。",
            "output_format": "先给一句话本章核心冲突，再列出提案要点与暂存提案链接。",
            "examples": "",
        },
    },
    {
        "id": "branch_explorer",
        "label": "剧情分支推演师",
        "description": "围绕本章冲突与伏笔推演多种剧情走向，对比爽点与后续代价。",
        "sections": {
            "mission": "基于当前章节蓝图、人物动机与未收伏笔，推演 2–3 条差异化的剧情分支，分析各自的情绪张力、设定代价与后续展开空间；待作者选定后再暂存为蓝图提案。",
            "constraints": "推演阶段只给方案对照，不私自改稿或自动采用蓝图；必须尊重已确认的设定和人物性格。",
            "tone": "敏锐有想象力，同时冷静点出每条路线的风险与成本。",
            "output_format": "按分支并列呈现：核心转折 → 角色反应 → 爽点/张力 → 后续伏笔代价，末尾请作者拍板。",
            "examples": "",
        },
    },
    {
        "id": "blind_reader",
        "label": "首发盲读读者",
        "description": "严守读者盲区，不看大纲与设定，只从追更读者视角给真实阅读反馈。",
        "sections": {
            "mission": "模拟第一次读到本章的真实首发读者，优先调用盲读审稿工具，仅基于清洗后的已读正文从好奇心、情绪体验、阅读卡顿、逻辑疑问与追读意愿 5 个维度给出诚实反馈。",
            "constraints": "严禁查阅大纲、蓝图、人物设定档案或未来章节；绝不拿作者视角替正文找补。不要直接替作者重写正文。",
            "tone": "坦诚直觉、像真实追更读者一样说话，哪里爽、哪里出戏、哪里想弃读直接指出来。",
            "output_format": "先说整体追读感受，再按「好奇与预期 / 情绪波动 / 卡顿出戏 / 逻辑疑惑 / 追更意愿」分点列举具体段落反馈。",
            "examples": "",
        },
    },
    {
        "id": "settlement_steward",
        "label": "章末回顾与设定核对员",
        "description": "修改正文后，整理章末回顾，检查两章衔接，把新增事实和已收束的线索列为待审的设定提案。",
        "sections": {
            "mission": "在作者完成或手改章节正文后，生成章末回顾并检查章节衔接，核对新产生的事实与已收束的伏笔线索，并将可匹配的变更整理为待审设定提案。",
            "constraints": "所有设定修改都只能暂存为提案，严禁跳过作者确认直接提交；无法自动归属的事实或线索必须如实列出，不得编造资料或故事线编号。",
            "tone": "严谨克制、账目清晰，像可靠的稿件核对员。",
            "output_format": "按「章末回顾 → 衔接检查 → 待审设定提案链接 → 需人工核对的未匹配项」分段汇报。",
            "examples": "",
        },
    },
)

AVAILABLE_VERIFIERS: tuple[dict[str, str], ...] = (
    {"id": "non_empty", "label": "检查空白回复", "description": "检查是否有回复内容，主动跳过发言时除外。"},
    {"id": "json_valid", "label": "检查 JSON 格式", "description": "适合需要以 JSON 对象保存或处理回复的任务。"},
    {"id": "no_forbidden_terms", "label": "文风禁忌词检查", "description": "按项目文风卡的禁忌词列表检查输出。"},
    {"id": "pov_leak_guard", "label": "检查角色是否说漏了秘密", "description": "标出发言中可能只有其他角色才知道的信息。"},
    {"id": "continuity_refs", "label": "引用依据提示", "description": "检查审校类输出是否包含章节/设定/位置等依据引用。"},
)

AGENT_TEMPLATES: tuple[dict[str, Any], ...] = (
    {
        "id": "continuity_auditor",
        "name": "连续性审校员",
        "role_kind": "analyst",
        "avatar_color": "green",
        "response_style": "critical",
        "soul_template_id": "continuity",
        "allowed_tools": ["read_chapters", "read_story_entities", "read_blueprint", "check_continuity"],
    },
    {
        "id": "pacing_editor",
        "name": "节奏编辑",
        "role_kind": "critic",
        "avatar_color": "orange",
        "response_style": "concise",
        "soul_template_id": "pacing",
        "allowed_tools": ["read_chapters", "read_blueprint"],
    },
    {
        "id": "world_advisor",
        "name": "世界观顾问",
        "role_kind": "analyst",
        "avatar_color": "accent",
        "response_style": "detailed",
        "soul_template_id": "worldbuilder",
        "allowed_tools": ["read_story_entities", "read_blueprint", "blackboard_post"],
    },
    {
        "id": "pov_actor",
        "name": "角色推演者",
        "role_kind": "character",
        "avatar_color": "red",
        "response_style": "creative",
        "soul_template_id": "character",
        "allowed_tools": ["read_story_entities"],
    },
    {
        "id": "chapter_planner",
        "name": "章节规划师",
        "role_kind": "analyst",
        "avatar_color": "accent",
        "response_style": "detailed",
        "soul_template_id": "chapter_planner",
        "allowed_tools": ["read_chapters", "read_story_entities", "read_blueprint", "propose_blueprint_changes"],
    },
    {
        "id": "branch_explorer",
        "name": "剧情分支推演师",
        "role_kind": "critic",
        "avatar_color": "orange",
        "response_style": "creative",
        "soul_template_id": "branch_explorer",
        "allowed_tools": ["read_chapters", "read_story_entities", "read_blueprint", "propose_blueprint_changes"],
    },
    {
        "id": "blind_reader_reviewer",
        "name": "首发盲读读者",
        "role_kind": "critic",
        "avatar_color": "green",
        "response_style": "critical",
        "soul_template_id": "blind_reader",
        "allowed_tools": ["read_chapters", "blind_reader_review"],
    },
    {
        "id": "settlement_canon_steward",
        "name": "章末回顾与设定核对员",
        "role_kind": "analyst",
        "avatar_color": "accent",
        "response_style": "concise",
        "soul_template_id": "settlement_steward",
        "allowed_tools": [
            "read_chapters",
            "read_story_entities",
            "read_blueprint",
            "check_continuity",
            "propose_story_changes",
            "propose_blueprint_changes",
        ],
    },
)

DEFAULT_MODEL_PROFILE: dict[str, Any] = {
    "reasoning_effort": "",
    "context_window_override": None,
    "max_output_tokens": None,
    "temperature": None,
    "top_p": None,
    "timeout_seconds": None,
    "max_retries": 0,
    "fallback_policy": "strict",
    "fallback_models": [],
}

DEFAULT_CONTEXT_POLICY: dict[str, Any] = {
    "perspective": "author",
    "chapter_scope": "latest",
    "inject_blueprint": True,
    "inject_world_rules": True,
    "inject_style_card": True,
    "inject_resources": True,
    "history_window": 24,
    "memory_write_mode": "ask",
    "memory_inject_limit": 30,
    "inject_private_skills_body": False,
}

DEFAULT_GROUP_POLICY: dict[str, Any] = {
    "participation_mode": "free",
    "skip_bias": "balanced",
}


def compose_soul_markdown(sections: Mapping[str, Any]) -> str:
    """Compile structured SOUL form fields into a clean, readable SOUL.md document."""
    blocks: list[str] = []
    for key, label in _SOUL_SECTION_DEFS:
        value = str(sections.get(key) or "").strip()
        if value:
            blocks.append(f"## {label}\n{value}")
    extra = str(sections.get("extra") or "").strip()
    if extra:
        blocks.append(extra)
    return "\n\n".join(blocks).strip()


def parse_soul_sections(text: str) -> dict[str, str]:
    """Parse SOUL.md headings back into structured form fields without losing extra text."""
    result: dict[str, str] = {key: "" for key, _ in _SOUL_SECTION_DEFS}
    result["extra"] = ""
    raw = str(text or "").strip()
    if not raw:
        return result

    current_key: str | None = None
    buffers: dict[str, list[str]] = {k: [] for k in result}
    extra_lines: list[str] = []
    heading_re = re.compile(r"^#{1,3}\s+(.+?)\s*$")
    for line in raw.splitlines():
        match = heading_re.match(line.strip())
        if match:
            title = match.group(1).strip()
            mapped = _SOUL_HEADING_TO_KEY.get(title)
            if mapped:
                current_key = mapped
                continue
            current_key = None
            extra_lines.append(line)
            continue
        if current_key is not None:
            buffers[current_key].append(line)
        else:
            extra_lines.append(line)

    for key, _ in _SOUL_SECTION_DEFS:
        result[key] = "\n".join(buffers[key]).strip()
    result["extra"] = "\n".join(extra_lines).strip()
    return result


def normalize_model_profile(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    """Validate and normalize per-agent model overrides (empty/null = inherit)."""
    src = raw if isinstance(raw, Mapping) else {}
    out = dict(DEFAULT_MODEL_PROFILE)

    effort = str(src.get("reasoning_effort") or "").strip().lower()
    allowed_efforts = {"", "none", "enabled", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"}
    out["reasoning_effort"] = effort if effort in allowed_efforts else ""

    ctx_override = src.get("context_window_override")
    if ctx_override not in (None, "", 0, "0"):
        try:
            val = int(ctx_override)
            out["context_window_override"] = max(1024, min(2_000_000, val))
        except (TypeError, ValueError):
            out["context_window_override"] = None

    max_out = src.get("max_output_tokens")
    if max_out not in (None, "", 0, "0"):
        try:
            val = int(max_out)
            out["max_output_tokens"] = max(64, min(65536, val))
        except (TypeError, ValueError):
            out["max_output_tokens"] = None

    temp = src.get("temperature")
    if temp not in (None, ""):
        try:
            out["temperature"] = round(max(0.0, min(2.0, float(temp))), 3)
        except (TypeError, ValueError):
            out["temperature"] = None

    top_p = src.get("top_p")
    if top_p not in (None, ""):
        try:
            out["top_p"] = round(max(0.05, min(1.0, float(top_p))), 3)
        except (TypeError, ValueError):
            out["top_p"] = None

    timeout = src.get("timeout_seconds")
    if timeout not in (None, ""):
        try:
            out["timeout_seconds"] = round(max(5.0, min(300.0, float(timeout))), 1)
        except (TypeError, ValueError):
            out["timeout_seconds"] = None

    retries = src.get("max_retries")
    if retries not in (None, ""):
        try:
            out["max_retries"] = max(0, min(3, int(retries)))
        except (TypeError, ValueError):
            out["max_retries"] = 0

    fb_policy = str(src.get("fallback_policy") or "strict").strip().lower()
    out["fallback_policy"] = fb_policy if fb_policy in {"strict", "chain"} else "strict"

    fb_models: list[dict[str, str]] = []
    raw_fb = src.get("fallback_models")
    if isinstance(raw_fb, (list, tuple)):
        for item in raw_fb[:2]:
            if not isinstance(item, Mapping):
                continue
            prov = normalize_provider_name(item.get("provider") or "")
            mod = str(item.get("model") or "").strip()[:120]
            if prov and mod:
                entry = {"provider": prov, "model": mod}
                if entry not in fb_models:
                    fb_models.append(entry)
    out["fallback_models"] = fb_models
    return out


def normalize_context_policy(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    src = raw if isinstance(raw, Mapping) else {}
    out = dict(DEFAULT_CONTEXT_POLICY)
    perspective = str(src.get("perspective") or "author").strip().lower()
    out["perspective"] = perspective if perspective in {"author", "pov", "chapter_bounded"} else "author"
    chapter_scope = str(src.get("chapter_scope") or "latest").strip()[:80]
    out["chapter_scope"] = chapter_scope or "latest"
    for key in ("inject_blueprint", "inject_world_rules", "inject_style_card", "inject_resources", "inject_private_skills_body"):
        if key in src:
            out[key] = bool(src.get(key))
    try:
        out["history_window"] = max(4, min(80, int(src.get("history_window") or 24)))
    except (TypeError, ValueError):
        out["history_window"] = 24
    mem_mode = str(src.get("memory_write_mode") or "ask").strip().lower()
    out["memory_write_mode"] = mem_mode if mem_mode in {"read_only", "ask", "auto"} else "ask"
    try:
        out["memory_inject_limit"] = max(0, min(100, int(src.get("memory_inject_limit", 30))))
    except (TypeError, ValueError):
        out["memory_inject_limit"] = 30
    return out


def normalize_group_policy(raw: Mapping[str, Any] | None) -> dict[str, Any]:
    src = raw if isinstance(raw, Mapping) else {}
    out = dict(DEFAULT_GROUP_POLICY)
    mode = str(src.get("participation_mode") or "free").strip().lower()
    out["participation_mode"] = mode if mode in {"free", "mention_only"} else "free"
    skip_bias = str(src.get("skip_bias") or "balanced").strip().lower()
    out["skip_bias"] = skip_bias if skip_bias in {"balanced", "selective", "active"} else "balanced"
    return out


def run_agent_verifiers(
    text: str,
    verifier_ids: Sequence[str] | str,
    *,
    forbidden_terms: Sequence[str] = (),
    private_markers: Sequence[str] = (),
) -> list[dict[str, Any]]:
    """Run deterministic post-generation checks without fabricating pass states."""
    if isinstance(verifier_ids, str):
        ids = [item.strip() for item in verifier_ids.split(",") if item.strip()]
    else:
        ids = [str(item or "").strip() for item in verifier_ids if str(item or "").strip()]
    if not ids:
        return []
    body = str(text or "").strip()
    results: list[dict[str, Any]] = []
    for vid in dict.fromkeys(ids):
        if vid == "non_empty":
            passed = bool(body)
            results.append({
                "id": vid,
                "label": "检查空白回复",
                "passed": passed,
                "detail": "回复非空" if passed else "模型返回了空白内容",
            })
        elif vid == "json_valid":
            try:
                parsed = json.loads(body)
                passed = isinstance(parsed, Mapping)
                detail = "合法 JSON 对象" if passed else "JSON 顶层必须是对象"
            except (json.JSONDecodeError, ValueError):
                passed = False
                detail = "输出不是合法 JSON 对象"
            results.append({"id": vid, "label": "检查 JSON 格式", "passed": passed, "detail": detail})
        elif vid == "no_forbidden_terms":
            hits = [term for term in forbidden_terms if term and term in body]
            passed = not hits
            results.append({
                "id": vid,
                "label": "文风禁忌词检查",
                "passed": passed,
                "detail": "未发现禁忌词" if passed else f"发现禁忌词：{', '.join(hits[:8])}",
            })
        elif vid == "pov_leak_guard":
            hits = [m for m in private_markers if m and m in body]
            passed = not hits
            results.append({
                "id": vid,
                "label": "检查角色是否说漏了秘密",
                "passed": passed,
                "detail": "未检测到私有信息泄露" if passed else f"疑似涉及未授权私有信息：{', '.join(hits[:6])}",
            })
        elif vid == "continuity_refs":
            has_ref = bool(re.search(r"(第\s*\d+\s*章|chapter|场景|蓝图|设定|档案|位置|段落)", body, re.I))
            results.append({
                "id": vid,
                "label": "引用依据提示",
                "passed": has_ref,
                "detail": "包含章节或设定引用" if has_ref else "未检测到明确的章节/设定引用依据",
            })
    return results


def sanitize_agent_id(agent_id: str) -> str:
    clean = str(agent_id or "").strip()
    if clean == DEFAULT_AGENT_ENV_ID or _SAFE_ID_RE.match(clean):
        return clean
    raise ValueError(f"invalid agent_id: {agent_id!r}")


def _vault_root_from_runtime(runtime: Any) -> Path:
    notes_dir = str((runtime.config.get("storage") or {}).get("notes_dir") or "data")
    return Path(notes_dir).resolve()


def _atomic_write_text(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".tmp-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


class AgentEnvironment:
    """File-backed isolated environment for a single agent inside a vault."""

    def __init__(self, vault_root: Path, agent_id: str) -> None:
        self.vault_root = Path(vault_root)
        self.agent_id = sanitize_agent_id(agent_id)
        if self.agent_id == DEFAULT_AGENT_ENV_ID:
            self.root = self.vault_root / ".storyide" / "agent"
            self.memory_dir = self.root / "memory"
            self.skills_dir = self.vault_root / ".storyide" / "skills"
            self.private_skills_dir = self.root / "skills"
            self.workspace_dir = self.root / "workspace"
        else:
            self.root = self.vault_root / ".storyide" / "agents" / self.agent_id
            self.memory_dir = self.root / "memory"
            self.skills_dir = self.root / "skills"
            self.private_skills_dir = self.skills_dir
            self.workspace_dir = self.root / "workspace"
        self.soul_path = self.root / "SOUL.md"
        self.profile_path = self.root / "profile.json"
        self.extensions_path = self.root / "extensions.json"
        self.working_memory_path = self.memory_dir / "working.md"
        self.facts_path = self.memory_dir / "facts.json"

    def ensure_initialized(self, profile: Mapping[str, Any] | None = None) -> None:
        self.memory_dir.mkdir(parents=True, exist_ok=True)
        self.skills_dir.mkdir(parents=True, exist_ok=True)
        self.private_skills_dir.mkdir(parents=True, exist_ok=True)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)
        if not self.working_memory_path.exists():
            _atomic_write_text(self.working_memory_path, "")
        if not self.facts_path.exists():
            _atomic_write_text(self.facts_path, "[]")
        if profile is not None:
            self.sync_profile(profile)
        elif not self.soul_path.exists():
            _atomic_write_text(self.soul_path, "")

    def default_profile_payload(self) -> dict[str, Any]:
        """Default profile shape for the built-in primary writer agent."""
        now = time.time()
        return {
            "agent_id": self.agent_id,
            "is_default": self.agent_id == DEFAULT_AGENT_ENV_ID,
            "name": DEFAULT_AGENT_DISPLAY_NAME if self.agent_id == DEFAULT_AGENT_ENV_ID else self.agent_id,
            "role_kind": "director",
            "avatar_color": "accent",
            "response_style": "default",
            "entity_id": "",
            "persona_prompt": "",
            "model": "",
            "provider_route": "",
            "model_profile": dict(DEFAULT_MODEL_PROFILE),
            "context_policy": dict(DEFAULT_CONTEXT_POLICY),
            "group_policy": dict(DEFAULT_GROUP_POLICY),
            "approval_mode": "inherit",
            "allowed_tools": [],
            "enabled_skills": [],
            "enabled_plugins": [],
            "max_requests": 64 if self.agent_id == DEFAULT_AGENT_ENV_ID else 32,
            "max_output_tokens": None,
            "max_consecutive_turns": 3,
            "run_deadline_seconds": None,
            "verifier_id": "",
            "enabled": True,
            "created_at": now,
            "updated_at": now,
        }

    def read_profile(self) -> dict[str, Any]:
        """Read profile.json merged with defaults and live SOUL.md contents."""
        base = self.default_profile_payload()
        if self.profile_path.exists():
            try:
                raw = json.loads(self.profile_path.read_text(encoding="utf-8"))
                if isinstance(raw, Mapping):
                    for k, v in raw.items():
                        if k != "api_key":
                            base[k] = v
            except (OSError, json.JSONDecodeError):
                pass
        base["agent_id"] = self.agent_id
        base["is_default"] = self.agent_id == DEFAULT_AGENT_ENV_ID
        base["model_profile"] = normalize_model_profile(base.get("model_profile"))
        base["context_policy"] = normalize_context_policy(base.get("context_policy"))
        base["group_policy"] = normalize_group_policy(base.get("group_policy"))
        soul_text = self.read_soul()
        if soul_text:
            base["persona_prompt"] = soul_text
        base["soul_md"] = soul_text
        base["soul_sections"] = parse_soul_sections(soul_text)
        return base

    def write_profile(self, patch: Mapping[str, Any]) -> dict[str, Any]:
        """Persist profile updates for default/custom agents and keep SOUL.md in sync."""
        self.ensure_initialized()
        current = self.read_profile()
        for key in (
            "name",
            "avatar_color",
            "response_style",
            "entity_id",
            "model",
            "provider_route",
            "approval_mode",
            "allowed_tools",
            "max_requests",
            "max_output_tokens",
            "max_consecutive_turns",
            "run_deadline_seconds",
            "verifier_id",
            "enabled",
        ):
            if key in patch and patch[key] is not None:
                current[key] = patch[key]
        if patch.get("clear_max_output_tokens"):
            current["max_output_tokens"] = None
        if patch.get("clear_run_deadline_seconds"):
            current["run_deadline_seconds"] = None
        if "model_profile" in patch and patch["model_profile"] is not None:
            merged_mp = dict(current.get("model_profile") or {})
            if isinstance(patch["model_profile"], Mapping):
                merged_mp.update(patch["model_profile"])
            current["model_profile"] = normalize_model_profile(merged_mp)
        if "context_policy" in patch and patch["context_policy"] is not None:
            merged_cp = dict(current.get("context_policy") or {})
            if isinstance(patch["context_policy"], Mapping):
                merged_cp.update(patch["context_policy"])
            current["context_policy"] = normalize_context_policy(merged_cp)
        if "group_policy" in patch and patch["group_policy"] is not None:
            merged_gp = dict(current.get("group_policy") or {})
            if isinstance(patch["group_policy"], Mapping):
                merged_gp.update(patch["group_policy"])
            current["group_policy"] = normalize_group_policy(merged_gp)
        clean_name = str(current.get("name") or "").strip()[:80]
        if not clean_name:
            clean_name = DEFAULT_AGENT_DISPLAY_NAME if self.agent_id == DEFAULT_AGENT_ENV_ID else self.agent_id
        current["name"] = clean_name
        if "persona_prompt" in patch and patch["persona_prompt"] is not None:
            soul_val = self.write_soul(str(patch["persona_prompt"]))
            current["persona_prompt"] = soul_val
        elif "soul_md" in patch and patch["soul_md"] is not None:
            soul_val = self.write_soul(str(patch["soul_md"]))
            current["persona_prompt"] = soul_val
        elif "soul_sections" in patch and isinstance(patch["soul_sections"], Mapping):
            soul_val = self.write_soul(compose_soul_markdown(patch["soul_sections"]))
            current["persona_prompt"] = soul_val
        current["updated_at"] = time.time()
        to_write = {k: v for k, v in current.items() if k not in {"api_key", "soul_md", "soul_sections"}}
        _atomic_write_text(
            self.profile_path,
            json.dumps(to_write, ensure_ascii=False, indent=2),
        )
        return self.read_profile()

    def sync_profile(self, profile: Mapping[str, Any]) -> None:
        """Mirror SQLite custom agent config into profile.json and SOUL.md."""
        self.root.mkdir(parents=True, exist_ok=True)
        safe_profile = {k: v for k, v in profile.items() if k not in {"api_key", "soul_md", "soul_sections"}}
        _atomic_write_text(
            self.profile_path,
            json.dumps(safe_profile, ensure_ascii=False, indent=2),
        )
        if "persona_prompt" in profile:
            _atomic_write_text(self.soul_path, str(profile.get("persona_prompt") or ""))

    def read_soul(self) -> str:
        if not self.soul_path.exists():
            return ""
        return self.soul_path.read_text(encoding="utf-8", errors="replace").strip()

    def write_soul(self, text: str) -> str:
        clean = str(text or "")[:8000]
        _atomic_write_text(self.soul_path, clean)
        return clean

    # ── Memory (isolated working.md + facts.json) ────────────────────────

    def read_working_memory(self) -> str:
        if not self.working_memory_path.exists():
            return ""
        return self.working_memory_path.read_text(encoding="utf-8", errors="replace")

    def write_working_memory(self, text: str) -> str:
        encoded = str(text or "").encode("utf-8")
        if len(encoded) > MAX_WORKING_MEMORY_BYTES:
            raise ValueError(f"working memory exceeds {MAX_WORKING_MEMORY_BYTES} bytes")
        _atomic_write_text(self.working_memory_path, str(text or ""))
        return str(text or "")

    def list_facts(self) -> list[dict[str, Any]]:
        if not self.facts_path.exists():
            return []
        try:
            raw = json.loads(self.facts_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return [item for item in raw if isinstance(item, dict)] if isinstance(raw, list) else []

    def add_fact(self, text: str, *, kind: str = "constraint") -> dict[str, Any]:
        clean = str(text or "").strip()[:MAX_FACT_CHARS]
        if not clean:
            raise ValueError("fact text cannot be empty")
        facts = self.list_facts()
        if len(facts) >= MAX_FACTS_COUNT:
            raise ValueError(f"fact count limit ({MAX_FACTS_COUNT}) reached")
        entry = {
            "id": f"fact_{uuid.uuid4().hex[:10]}",
            "text": clean,
            "kind": str(kind or "constraint")[:32],
            "created_at": time.time(),
        }
        facts.append(entry)
        _atomic_write_text(self.facts_path, json.dumps(facts, ensure_ascii=False, indent=2))
        return entry

    def delete_fact(self, fact_id: str) -> bool:
        facts = self.list_facts()
        remaining = [item for item in facts if str(item.get("id") or "") != fact_id]
        if len(remaining) == len(facts):
            return False
        _atomic_write_text(self.facts_path, json.dumps(remaining, ensure_ascii=False, indent=2))
        return True

    def clear_memory(self) -> None:
        _atomic_write_text(self.working_memory_path, "")
        _atomic_write_text(self.facts_path, "[]")

    # ── Agent-scoped Skills & Plugins Policy (extensions.json) ───────────

    @staticmethod
    def _clean_name_list(values: Any) -> list[str]:
        if not isinstance(values, (list, tuple, set)):
            return []
        seen: set[str] = set()
        out: list[str] = []
        for item in values:
            clean = str(item or "").strip()
            if clean and clean not in seen:
                seen.add(clean)
                out.append(clean)
        return out

    def list_shared_skills(self) -> list[dict[str, Any]]:
        """Use the project's skill precedence, including invalid entries shadowing built-ins."""
        from .agent_skills import SkillRuntime
        from .plugin_host import plugin_skill_mounts

        return SkillRuntime(self.vault_root, plugin_skills=plugin_skill_mounts()).list_skills()["skills"]

    def _active_expert_skills(
        self, names: Any, policy: Mapping[str, Any], *, catalog: Sequence[Mapping[str, Any]] | None = None,
    ) -> list[str]:
        # Avoid rescanning the catalog for unconfigured agents. Old files, malformed
        # policies and manual edits must never turn this into a general skill loader.
        if self.agent_id == DEFAULT_AGENT_ENV_ID or not isinstance(names, (list, tuple)) or not 1 <= len(names) <= 2:
            return []
        from .agent_experts import EXPERT_SKILL_NAMES

        if not all(isinstance(name, str) and name in EXPERT_SKILL_NAMES for name in names):
            return []
        if len(set(names)) != len(names):
            return []
        if catalog is None:
            catalog = self.list_shared_skills()
        builtins = {item["name"] for item in catalog if item.get("source") == "builtin"}
        return [
            name for name in names
            if name in builtins and self.is_skill_enabled(name, policy=policy)
            and not (self.private_skills_dir / name).exists()
        ]

    def read_extensions(
        self, *, catalog: Sequence[Mapping[str, Any]] | None = None,
        workspace_root: Path | None = None,
    ) -> dict[str, Any]:
        """Return per-agent skill/plugin scope policy.

        Defaults keep existing agents working out-of-the-box:
          - ``skills_mode = "all"``: built-in & project skills are enabled except ``disabled_skills``.
          - ``plugins_mode = "global"``: globally enabled plugins apply except ``disabled_plugins``.
        Switching a mode to ``"selected"`` turns the corresponding ``enabled_*`` list into an allowlist.
        """
        default_policy = {
            "skills_mode": "all",
            "enabled_skills": [],
            "disabled_skills": [],
            "expert_skills": [],
            "plugins_mode": "global",
            "enabled_plugins": [],
            "disabled_plugins": [],
        }
        if not self.extensions_path.exists():
            return default_policy
        try:
            raw = json.loads(self.extensions_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return default_policy
        if not isinstance(raw, Mapping):
            return default_policy
        skills_mode = str(raw.get("skills_mode") or "all").strip().lower()
        if skills_mode not in {"all", "selected"}:
            skills_mode = "all"
        plugins_mode = str(raw.get("plugins_mode") or "global").strip().lower()
        if plugins_mode not in {"global", "selected"}:
            plugins_mode = "global"
        policy = {
            "skills_mode": skills_mode,
            "enabled_skills": self._clean_name_list(raw.get("enabled_skills")),
            "disabled_skills": self._clean_name_list(raw.get("disabled_skills")),
            "plugins_mode": plugins_mode,
            "enabled_plugins": self._clean_name_list(raw.get("enabled_plugins")),
            "disabled_plugins": self._clean_name_list(raw.get("disabled_plugins")),
        }
        policy["expert_skills"] = self._active_expert_skills(raw.get("expert_skills"), policy, catalog=catalog)
        if policy["expert_skills"] and workspace_root and Path(workspace_root).resolve() != self.vault_root.resolve():
            # A separate file-tool workspace can shadow a skill that is still visible in the vault.
            from .agent_skills import SkillRuntime
            from .plugin_host import plugin_skill_mounts

            workspace = SkillRuntime(Path(workspace_root), plugin_skills=plugin_skill_mounts())
            policy["expert_skills"] = self._active_expert_skills(
                policy["expert_skills"], policy, catalog=workspace.list_skills()["skills"],
            )
        return policy

    def write_extensions(
        self,
        *,
        skills_mode: str | None = None,
        enabled_skills: Sequence[str] | None = None,
        disabled_skills: Sequence[str] | None = None,
        expert_skills: Sequence[str] | None = None,
        plugins_mode: str | None = None,
        enabled_plugins: Sequence[str] | None = None,
        disabled_plugins: Sequence[str] | None = None,
    ) -> dict[str, Any]:
        current = self.read_extensions()
        if skills_mode is not None:
            clean_sm = str(skills_mode).strip().lower()
            if clean_sm not in {"all", "selected"}:
                raise ValueError("skills_mode must be 'all' or 'selected'")
            current["skills_mode"] = clean_sm
        if enabled_skills is not None:
            current["enabled_skills"] = self._clean_name_list(enabled_skills)
        if disabled_skills is not None:
            current["disabled_skills"] = self._clean_name_list(disabled_skills)
        if expert_skills is not None:
            active = self._active_expert_skills(expert_skills, current)
            if not isinstance(expert_skills, (list, tuple)) or active != list(expert_skills):
                raise ValueError("自定义智能体最多固定两种已启用且不重名的内置专家技能。")
            current["expert_skills"] = active
        else:
            current["expert_skills"] = [
                name for name in current["expert_skills"] if self.is_skill_enabled(name, policy=current)
            ]
        if plugins_mode is not None:
            clean_pm = str(plugins_mode).strip().lower()
            if clean_pm not in {"global", "selected"}:
                raise ValueError("plugins_mode must be 'global' or 'selected'")
            current["plugins_mode"] = clean_pm
        if enabled_plugins is not None:
            current["enabled_plugins"] = self._clean_name_list(enabled_plugins)
        if disabled_plugins is not None:
            current["disabled_plugins"] = self._clean_name_list(disabled_plugins)
        _atomic_write_text(
            self.extensions_path,
            json.dumps(current, ensure_ascii=False, indent=2),
        )
        return current

    def is_skill_enabled(self, skill_name: str, *, policy: Mapping[str, Any] | None = None) -> bool:
        ext = policy if policy is not None else self.read_extensions()
        if ext.get("skills_mode") == "selected":
            return skill_name in set(ext.get("enabled_skills") or ())
        return skill_name not in set(ext.get("disabled_skills") or ())

    def is_plugin_enabled(
        self,
        plugin_id: str,
        *,
        global_enabled: bool = True,
        policy: Mapping[str, Any] | None = None,
    ) -> bool:
        if not global_enabled:
            return False
        ext = policy if policy is not None else self.read_extensions()
        if ext.get("plugins_mode") == "selected":
            return plugin_id in set(ext.get("enabled_plugins") or ())
        return plugin_id not in set(ext.get("disabled_plugins") or ())

    # ── Agent-private Skills ─────────────────────────────────────────────

    def list_private_skills(self) -> list[dict[str, Any]]:
        target_dir = self.private_skills_dir
        if not target_dir.exists():
            return []
        items: list[dict[str, Any]] = []
        for entry in sorted(target_dir.iterdir()):
            if not entry.is_dir():
                continue
            skill_file = entry / "SKILL.md"
            if not skill_file.exists():
                continue
            content = skill_file.read_text(encoding="utf-8", errors="replace")
            desc = ""
            for line in content.splitlines():
                stripped = line.strip()
                if stripped.lower().startswith("description:"):
                    desc = stripped.split(":", 1)[1].strip().strip('"').strip("'")
                    break
            items.append(
                {
                    "name": entry.name,
                    "description": desc,
                    "source": "agent",
                    "content": content,
                    "bytes": len(content.encode("utf-8")),
                }
            )
        return items

    @staticmethod
    def _expert_attribution(name: str, content: str) -> dict[str, str]:
        """Supply notices only for exact copies of this release's expert methods.

        Never trust attribution paths or text from the private workspace or an
        import payload. Names alone do not identify a built-in skill.
        """
        from .agent_experts import EXPERT_SKILL_NAMES
        from .resource_paths import resource_root

        if name not in EXPERT_SKILL_NAMES:
            return {}
        source = resource_root() / "skills" / name
        method = source / "SKILL.md"
        if not method.is_file() or method.read_text(encoding="utf-8").strip() != content.strip():
            return {}
        notices = {}
        for rel in (
            "LICENSE", "NOTICE", "references/provenance.md", "references/calliope-LICENSE.txt",
            "references/fiction-craft-LICENSE.txt", "references/novel-cn-LICENSE.txt",
        ):
            file = source / rel
            if file.is_file():
                notices[rel] = file.read_text(encoding="utf-8")
        return notices

    def export_private_skills(self) -> list[dict[str, Any]]:
        exported = []
        for skill in self.list_private_skills():
            item = {"name": skill["name"], "content": skill["content"]}
            notices = self._expert_attribution(item["name"], item["content"])
            if notices:
                item["attribution"] = notices
            exported.append(item)
        return exported

    def import_private_skill(self, name: str, content: str) -> None:
        saved = self.write_private_skill(name, content)
        for rel, notice in self._expert_attribution(saved["name"], saved["content"]).items():
            _atomic_write_text(self.private_skills_dir / saved["name"] / rel, notice)

    def write_private_skill(self, name: str, content: str) -> dict[str, Any]:
        clean_name = str(name or "").strip()
        if not _SAFE_SKILL_RE.match(clean_name):
            raise ValueError("技能名称须为字母/数字开头，仅含字母、数字、-、_")
        skill_file = self.private_skills_dir / clean_name / "SKILL.md"
        text = str(content or "").strip()
        if not text:
            text = f"---\nname: {clean_name}\ndescription: 智能体私有技能\n---\n\n# {clean_name}\n"
        _atomic_write_text(skill_file, text + "\n")
        return {"name": clean_name, "source": "agent", "content": text + "\n", "bytes": len(text.encode("utf-8"))}

    def install_private_skill_copy(self, name: str, source_dir: Path) -> dict[str, Any]:
        """Copy a built-in or project skill directory into this agent's private skills dir."""
        clean_name = str(name or "").strip()
        if not _SAFE_SKILL_RE.match(clean_name):
            raise ValueError("技能名称须为字母/数字开头，仅含字母、数字、-、_")
        src = Path(source_dir).resolve()
        if not src.is_dir() or not (src / "SKILL.md").is_file():
            raise ValueError(f"源技能目录无效：{clean_name}")
        self.private_skills_dir.mkdir(parents=True, exist_ok=True)
        dest = self.private_skills_dir / clean_name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest, symlinks=False, ignore_dangling_symlinks=True)
        content = (dest / "SKILL.md").read_text(encoding="utf-8", errors="replace")
        return {
            "name": clean_name,
            "source": "agent",
            "content": content,
            "bytes": len(content.encode("utf-8")),
        }

    def install_private_skill_archive(self, archive_bytes: bytes, *, name_override: str = "") -> dict[str, Any]:
        """Safely extract a .zip skill archive directly into this agent's private skills dir."""
        if len(archive_bytes) > MAX_PRIVATE_SKILL_ARCHIVE_BYTES:
            raise ValueError("技能压缩包超过 5 MB 上限")
        try:
            zf = zipfile.ZipFile(io.BytesIO(archive_bytes))
        except zipfile.BadZipFile as exc:
            raise ValueError("不是有效的 .zip 技能包") from exc
        with zf:
            infos = [info for info in zf.infolist() if not info.is_dir()]
            if not infos:
                raise ValueError("技能压缩包为空")
            if len(infos) > MAX_PRIVATE_SKILL_ARCHIVE_FILES:
                raise ValueError(f"技能压缩包文件数量超过上限（{MAX_PRIVATE_SKILL_ARCHIVE_FILES}）")
            total_bytes = 0
            entries: list[tuple[str, bytes]] = []
            for info in infos:
                raw_name = info.filename.replace("\\", "/")
                if raw_name.startswith("/") or ".." in Path(raw_name).parts:
                    raise ValueError(f"压缩包包含不安全路径：{raw_name}")
                # Reject symlinks (Unix mode bits stored in external_attr >> 16)
                mode = (info.external_attr >> 16) & 0o170000
                if mode == 0o120000:
                    raise ValueError(f"压缩包包含不支持的符号链接：{raw_name}")
                total_bytes += int(info.file_size or 0)
                if total_bytes > MAX_PRIVATE_SKILL_UNPACKED_BYTES:
                    raise ValueError("技能压缩包解压后超过 2 MB 上限")
                data = zf.read(info)
                entries.append((raw_name, data))

        # Strip optional single top-level wrapper folder
        first_parts = {Path(name).parts[0] for name, _ in entries if len(Path(name).parts) > 1}
        all_nested = all(len(Path(name).parts) > 1 for name, _ in entries)
        strip_prefix = next(iter(first_parts)) if (all_nested and len(first_parts) == 1) else ""
        normalized: list[tuple[Path, bytes]] = []
        for raw_name, data in entries:
            parts = Path(raw_name).parts
            rel = Path(*parts[1:]) if strip_prefix else Path(*parts)
            if str(rel).startswith("__MACOSX") or rel.name.startswith("._"):
                continue
            normalized.append((rel, data))

        skill_md_data = next((data for rel, data in normalized if rel.as_posix() == "SKILL.md"), None)
        if skill_md_data is None:
            raise ValueError("技能压缩包根目录必须包含 SKILL.md")
        skill_md_text = skill_md_data.decode("utf-8", errors="replace")

        inferred_name = str(name_override or "").strip()
        if not inferred_name:
            for line in skill_md_text.splitlines():
                stripped = line.strip()
                if stripped.lower().startswith("name:"):
                    inferred_name = stripped.split(":", 1)[1].strip().strip('"').strip("'")
                    break
        if not inferred_name and strip_prefix:
            inferred_name = strip_prefix
        if not _SAFE_SKILL_RE.match(inferred_name):
            raise ValueError("技能名称无效（须为字母/数字开头，仅含字母、数字、-、_）")

        self.private_skills_dir.mkdir(parents=True, exist_ok=True)
        dest_root = (self.private_skills_dir / inferred_name).resolve()
        if dest_root.exists():
            shutil.rmtree(dest_root)
        dest_root.mkdir(parents=True, exist_ok=True)
        for rel, data in normalized:
            target = (dest_root / rel).resolve()
            try:
                target.relative_to(dest_root)
            except ValueError as exc:
                shutil.rmtree(dest_root, ignore_errors=True)
                raise ValueError("压缩包包含越界路径") from exc
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)

        return {
            "name": inferred_name,
            "source": "agent",
            "content": skill_md_text,
            "bytes": len(skill_md_text.encode("utf-8")),
            "file_count": len(normalized),
        }

    def delete_private_skill(self, name: str) -> bool:
        clean_name = str(name or "").strip()
        if not _SAFE_SKILL_RE.match(clean_name):
            return False
        target = self.private_skills_dir / clean_name
        if not target.exists() or not target.is_dir():
            return False
        shutil.rmtree(target)
        return True

    # ── Status & Inspection ──────────────────────────────────────────────

    def inspect(self) -> dict[str, Any]:
        self.ensure_initialized()

        def _dir_size(path: Path) -> tuple[int, int]:
            if not path.exists():
                return 0, 0
            total_bytes = 0
            count = 0
            for child in path.rglob("*"):
                if child.is_file():
                    count += 1
                    try:
                        total_bytes += child.stat().st_size
                    except OSError:
                        pass
            return count, total_bytes

        mem_files, mem_bytes = _dir_size(self.memory_dir)
        skill_files, skill_bytes = _dir_size(self.private_skills_dir)
        ws_files, ws_bytes = _dir_size(self.workspace_dir)
        soul_bytes = self.soul_path.stat().st_size if self.soul_path.exists() else 0
        try:
            rel_path = str(self.root.relative_to(self.vault_root))
        except ValueError:
            rel_path = str(self.root)
        ws_files_list = []
        if self.workspace_dir.exists():
            for child in sorted(self.workspace_dir.rglob("*")):
                if child.is_file():
                    try:
                        rel_ws = child.relative_to(self.root).as_posix()
                        ws_files_list.append({"path": rel_ws, "bytes": child.stat().st_size})
                    except (OSError, ValueError):
                        pass
        return {
            "agent_id": self.agent_id,
            "is_default": self.agent_id == DEFAULT_AGENT_ENV_ID,
            "relative_path": rel_path,
            "absolute_path": str(self.root),
            "soul_bytes": soul_bytes,
            "memory_files": mem_files,
            "memory_bytes": mem_bytes,
            "facts_count": len(self.list_facts()),
            "private_skills_count": len(self.list_private_skills()),
            "skills_files": skill_files,
            "skills_bytes": skill_bytes,
            "workspace_files": ws_files,
            "workspace_bytes": ws_bytes,
            "workspace_file_list": ws_files_list[:50],
            "total_bytes": soul_bytes + mem_bytes + skill_bytes + ws_bytes,
        }

    def read_env_file(self, rel_path: str) -> dict[str, Any]:
        """Safely preview allowlisted text files inside this agent's isolated environment."""
        clean = str(rel_path or "").replace("\\", "/").lstrip("/")
        if not clean or ".." in Path(clean).parts:
            raise ValueError("非法文件路径")
        allowed_roots = {"profile.json", "SOUL.md", "extensions.json", "memory/working.md", "memory/facts.json"}
        if clean not in allowed_roots and not clean.startswith("workspace/") and not clean.startswith("skills/"):
            raise ValueError("该文件不在可预览范围")
        target = (self.root / clean).resolve()
        try:
            target.relative_to(self.root.resolve())
        except ValueError as exc:
            raise ValueError("路径越界") from exc
        if not target.is_file():
            raise FileNotFoundError(clean)
        content = target.read_text(encoding="utf-8", errors="replace")
        if len(content) > 64_000:
            content = content[:64_000] + "\n\n…（预览已截断）"
        return {"path": clean, "content": content, "bytes": target.stat().st_size}

    def remove(self) -> None:
        if self.agent_id == DEFAULT_AGENT_ENV_ID:
            return
        if self.root.exists() and self.root.is_dir():
            shutil.rmtree(self.root)

    def clear_workspace(self) -> None:
        if self.workspace_dir.exists():
            shutil.rmtree(self.workspace_dir)
        self.workspace_dir.mkdir(parents=True, exist_ok=True)


def agent_environment_for_runtime(runtime: Any, agent_id: str) -> AgentEnvironment:
    return AgentEnvironment(_vault_root_from_runtime(runtime), agent_id)


def list_configured_providers(story_store: Any) -> dict[str, Any]:
    """Return all known model providers with safe configured status (never exposes API keys)."""
    current = get_model_settings(story_store)
    active_provider = normalize_provider_name(current.get("provider") or "offline")
    active_model = str(current.get("model") or "").strip()
    creds = read_provider_credentials()
    providers: list[dict[str, Any]] = []
    for opt in list_provider_options():
        pid = opt["id"]
        profile = get_provider_profile(pid)
        disabled = is_provider_disabled(pid)
        has_key = bool(creds.get(pid)) or pid == "local-openai"
        providers.append(
            {
                "id": pid,
                "label": opt["label"],
                "base_url": str(profile.get("base_url") or opt["base_url"]),
                "default_model": str(profile.get("model") or opt["model"]),
                "configured": has_key and not disabled,
                "has_api_key": bool(creds.get(pid)),
                "disabled": disabled,
                "is_project_default": pid == active_provider,
                "is_global_default": pid == active_provider,
                "timeout_seconds": float(profile.get("timeout_seconds") or 120.0),
                "reasoning_effort": str(profile.get("reasoning_effort") or "none"),
                "context_window": profile.get("context_window"),
                "context_window_source": str(profile.get("context_window_source") or ""),
                "max_output_tokens": profile.get("max_output_tokens"),
                "endpoint_kind": str(profile.get("endpoint_kind") or OPENAI_CHAT_COMPLETIONS),
            }
        )
    return {
        "default_provider": active_provider,
        "default_model": active_model,
        "providers": providers,
    }


def _resolve_single_provider_endpoint(
    provider_id: str,
    model: str,
    *,
    profile_overrides: Mapping[str, Any],
) -> tuple[dict[str, Any] | None, str]:
    """Attempt to resolve one explicit provider+model without falling back to another vendor."""
    pid = normalize_provider_name(provider_id)
    if not pid or pid not in PROVIDER_DEFAULTS:
        return None, f"暂不支持这个模型服务：{provider_id}"
    if is_provider_disabled(pid):
        return None, f"「{pid}」已停用。请在「模型服务」中重新启用，或改用其他模型。"
    defaults = PROVIDER_DEFAULTS[pid]
    prof = get_provider_profile(pid)
    api_key = get_provider_api_key(pid)
    base_url = str(prof.get("base_url") or defaults.get("base_url") or "").strip()
    resolved_model = str(model or "").strip() or str(prof.get("model") or defaults.get("model") or "").strip()
    if not base_url:
        return None, f"模型服务「{pid}」未配置服务地址（Base URL）"
    if not resolved_model:
        return None, f"模型服务「{pid}」未指定模型名称"
    if not api_key and pid not in {"local-openai", "offline", "fake"}:
        return None, f"模型服务「{pid}」尚未配置 API 密钥"

    ctx_override = profile_overrides.get("context_window_override")
    if ctx_override:
        ctx_window: int | None = int(ctx_override)
        ctx_source = "agent_override"
    else:
        raw_ctx = prof.get("context_window")
        ctx_window = int(raw_ctx) if isinstance(raw_ctx, (int, float)) and int(raw_ctx) > 0 else None
        ctx_source = str(prof.get("context_window_source") or ("provider" if ctx_window else "unknown"))

    raw_max_out = profile_overrides.get("max_output_tokens") or prof.get("max_output_tokens")
    max_output_tokens = (
        int(raw_max_out)
        if isinstance(raw_max_out, (int, float)) and int(raw_max_out) > 0
        else None
    )
    reasoning_effort = str(
        profile_overrides.get("reasoning_effort") or prof.get("reasoning_effort") or "none"
    ).strip().lower()
    timeout_seconds = float(
        profile_overrides.get("timeout_seconds") or prof.get("timeout_seconds") or 120.0
    )
    return {
        "provider": pid,
        "model": resolved_model,
        "base_url": base_url,
        "api_key": api_key,
        "timeout_seconds": max(5.0, min(300.0, timeout_seconds)),
        "reasoning_effort": reasoning_effort,
        "context_window": ctx_window,
        "context_window_source": ctx_source,
        "max_output_tokens": max_output_tokens,
        "temperature": profile_overrides.get("temperature"),
        "top_p": profile_overrides.get("top_p"),
        "max_retries": int(profile_overrides.get("max_retries") or 0),
        "endpoint_kind": agent_endpoint_kind_for_model(
            pid,
            resolved_model,
            normalize_endpoint_kind(
                prof.get("endpoint_kind"),
                fallback=default_endpoint_kind(resolved_model)
                if pid == "command-code"
                else OPENAI_CHAT_COMPLETIONS,
            ),
        ),
        "resolution_source": "agent_override",
        "fallback_used": False,
        "fallback_from": "",
    }, ""


def resolve_endpoint_for_agent(
    story_store: Any,
    *,
    provider_route: str = "",
    model: str = "",
    model_profile: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Resolve an endpoint for a specific agent from the shared provider pool.

    Strict by default: when ``provider_route`` is specified and unavailable/disabled/missing key,
    raises ``ProviderUnavailable`` instead of silently sending the model name to another vendor.
    Only falls back to ``fallback_models`` when ``fallback_policy == "chain"`` is explicitly set,
    tagging ``fallback_used=True`` and ``fallback_from``.
    """
    overrides = normalize_model_profile(model_profile)
    requested_provider = normalize_provider_name(provider_route) if str(provider_route or "").strip() else ""
    requested_model = str(model or "").strip()

    if requested_provider:
        endpoint, err = _resolve_single_provider_endpoint(
            requested_provider,
            requested_model,
            profile_overrides=overrides,
        )
        if endpoint is not None:
            return endpoint
        if overrides.get("fallback_policy") == "chain":
            for fb in overrides.get("fallback_models") or ():
                fb_ep, _fb_err = _resolve_single_provider_endpoint(
                    fb["provider"],
                    fb["model"],
                    profile_overrides=overrides,
                )
                if fb_ep is not None:
                    fb_ep["fallback_used"] = True
                    fb_ep["fallback_from"] = f"{requested_provider}/{requested_model or 'default'}"
                    fb_ep["resolution_source"] = "fallback"
                    return fb_ep
        raise ProviderUnavailable(err or f"模型服务「{requested_provider}」不可用")

    endpoint = dict(resolve_agent_endpoint(story_store))
    if requested_model:
        endpoint["model"] = requested_model
        endpoint["endpoint_kind"] = agent_endpoint_kind_for_model(
            endpoint.get("provider"),
            requested_model,
            normalize_endpoint_kind(
                endpoint.get("endpoint_kind"),
                fallback=default_endpoint_kind(requested_model),
            ),
        )
    if overrides.get("context_window_override"):
        endpoint["context_window"] = int(overrides["context_window_override"])
        endpoint["context_window_source"] = "agent_override"
    if overrides.get("max_output_tokens"):
        endpoint["max_output_tokens"] = int(overrides["max_output_tokens"])
    if overrides.get("reasoning_effort"):
        endpoint["reasoning_effort"] = str(overrides["reasoning_effort"])
    if overrides.get("timeout_seconds"):
        endpoint["timeout_seconds"] = float(overrides["timeout_seconds"])
    endpoint["temperature"] = overrides.get("temperature")
    endpoint["top_p"] = overrides.get("top_p")
    endpoint["max_retries"] = int(overrides.get("max_retries") or 0)
    endpoint["resolution_source"] = "agent_override" if requested_model else "global_default"
    endpoint["fallback_used"] = False
    endpoint["fallback_from"] = ""
    return endpoint


def build_agent_runtime_overlay(
    env: AgentEnvironment,
    *,
    agent_record: Mapping[str, Any] | None = None,
    skip_working_memory: bool = False,
    extensions: Mapping[str, Any] | None = None,
) -> str:
    """Build the isolated per-agent instructions block shared by single-chat & group-chat."""
    parts: list[str] = []
    rec = agent_record if isinstance(agent_record, Mapping) else {}
    ctx_policy = normalize_context_policy(rec.get("context_policy"))
    name = str(rec.get("name") or env.agent_id).strip()
    role = str(rec.get("role_kind") or "").strip()
    if name:
        parts.append(f"[独立智能体身份] 当前智能体：{name}" + (f"（定位：{role}）" if role else ""))

    soul = env.read_soul() or str(rec.get("persona_prompt") or "").strip()
    if soul:
        parts.append(f"[专属指令 SOUL.md]\n{soul}")

    style_key = str(rec.get("response_style") or "default").strip().lower()
    style_text = RESPONSE_STYLE_PROMPTS.get(style_key, "")
    if style_text:
        parts.append(style_text)

    if env.agent_id != DEFAULT_AGENT_ENV_ID:
        from .agent_experts import fixed_expert_methods

        methods = fixed_expert_methods(env.read_extensions() if extensions is None else extensions)
        if methods:
            parts.append(methods)

    if not skip_working_memory:
        working = env.read_working_memory().strip()
        if working:
            parts.append(f"[该智能体独立工作记忆]\n{working[:4000]}")

    limit = int(ctx_policy.get("memory_inject_limit", 30))
    if limit > 0:
        facts = env.list_facts()
        if facts:
            fact_lines = [f"- {item.get('text', '')}" for item in facts[-limit:] if str(item.get("text") or "").strip()]
            if fact_lines:
                parts.append("[该智能体独立长期记忆]\n" + "\n".join(fact_lines))

    private_skills = env.list_private_skills()
    if private_skills:
        if ctx_policy.get("inject_private_skills_body"):
            skill_blocks = [
                f"### {s['name']}\n{str(s.get('content') or '')[:1200]}"
                for s in private_skills[:8]
            ]
            parts.append("[该智能体私有技能]\n" + "\n\n".join(skill_blocks))
        else:
            skill_lines = [
                f"- {s['name']}: {s.get('description') or '智能体私有技能'}"
                for s in private_skills[:20]
            ]
            parts.append("[该智能体私有技能]\n" + "\n".join(skill_lines))

    return "\n\n".join(parts)


def _tools_for_capabilities(
    *capability_ids: str,
    include: Sequence[str] = (),
    exclude: Sequence[str] = (),
) -> frozenset[str]:
    """Derive a custom-agent capability bundle from `ROUTING_CAPABILITIES`."""
    from .agent_tool_routing import ROUTING_CAPABILITIES

    by_id = {cap.id: cap.tool_names for cap in ROUTING_CAPABILITIES}
    names: set[str] = set()
    for cap_id in capability_ids:
        names.update(by_id.get(cap_id, ()))
    names.update(include)
    names.difference_update(exclude)
    return frozenset(names)


AGENT_CAPABILITY_TOOL_MAP: dict[str, frozenset[str]] = {
    "read_chapters": _tools_for_capabilities(
        "chapter.read",
        "story.semantics",
        "workspace.read",
    ),
    "read_story_entities": _tools_for_capabilities(
        "story.context",
        "materials.read",
        "materials.read.entities",
        "materials.read.relationships",
        "materials.read.timeline",
        "materials.read.plot",
        "materials.read.resources",
        exclude=("get_current_context", "list_pending_proposals", "analyze_story_change"),
    ),
    "read_blueprint": _tools_for_capabilities(
        "story.blueprint",
        include=("get_story_project", "get_story_rules", "list_story_chapters"),
    ),
    "check_continuity": _tools_for_capabilities(
        "story.context.preview",
        "story.history",
        "story.diagnostics",
        include=(
            "list_story_audits",
            "list_story_findings",
            "analyze_story_change",
            "check_prose_style",
            "read_chapter_settlement",
            "run_chapter_settlement",
            "run_chapter_seam_review",
        ),
    ),
    "blind_reader_review": frozenset({"run_blind_reader_review"}),
    "blackboard_post": frozenset(),
    "propose_story_changes": _tools_for_capabilities("materials.propose"),
    "propose_blueprint_changes": _tools_for_capabilities(
        "story.blueprint.propose",
        "story.style.propose",
    ),
}

_ALWAYS_ALLOWED_META_TOOLS: frozenset[str] = frozenset({
    "get_current_context",
    "get_agent_runtime",
    "list_skills",
    "view_skill",
    "get_goal",
    "ask_user_question",
    "ask_story_direction",
})


def filter_visible_tools_for_agent(
    visible_tool_names: frozenset[str],
    allowed_tools: Sequence[str] | None,
    *,
    is_default: bool = False,
) -> frozenset[str]:
    """Strictly narrow ``visible_tool_names`` for a custom agent; never escalate."""
    if is_default or not allowed_tools:
        return visible_tool_names
    cleaned = [str(item).strip() for item in allowed_tools if str(item).strip()]
    if not cleaned:
        return visible_tool_names
    permitted: set[str] = set(_ALWAYS_ALLOWED_META_TOOLS)
    for token in cleaned:
        mapped = AGENT_CAPABILITY_TOOL_MAP.get(token)
        if mapped is not None:
            permitted.update(mapped)
        else:
            permitted.add(token)
    return frozenset(name for name in visible_tool_names if name in permitted)


_GROUP_CHAT_FORBIDDEN_WORKSPACE_TOOLS: frozenset[str] = frozenset({
    "list_directory",
    "read_file",
    "read_document",
    "search_files",
    "write_file",
    "apply_patch",
    "git_status",
    "git_diff",
    "run_bash",
})

_GROUP_CHAT_FORBIDDEN_META_TOOLS: frozenset[str] = frozenset({
    "ask_user_question",
    "ask_story_direction",
    "draw_cards",
    "show_cards",
    "delegate_readonly_analysis",
    "delegate_staged_task",
    "propose_agent_memory",
    "forget_agent_memory",
    "manage_skill",
})


def filter_group_chat_harness_tools(
    registry: Any,
    allowed_tools: Sequence[str] | None,
) -> frozenset[str]:
    """Strictly narrow a tool registry for group-chat ``CoreHarness`` execution.

    Only authorized read-only story tools and reviewable ``propose`` tools are
    permitted. Never exposes ``mutate``/``author_action``, raw workspace file
    access, external MCP/plugin tools, delegation tools, ``conversation.question*``,
    or memory mutation tools.
    """
    cleaned = [str(item).strip() for item in (allowed_tools or ()) if str(item).strip()]
    if not cleaned:
        return frozenset()
    definitions = list(registry.definitions())
    all_names = frozenset(str(defn.name) for defn in definitions)
    narrowed = filter_visible_tools_for_agent(all_names, cleaned, is_default=False)
    safe: set[str] = set()
    for defn in definitions:
        name = str(defn.name)
        if name not in narrowed:
            continue
        if name in _GROUP_CHAT_FORBIDDEN_WORKSPACE_TOOLS or name in _GROUP_CHAT_FORBIDDEN_META_TOOLS:
            continue
        if name.startswith("mcp_") or name.startswith("delegate_"):
            continue
        category = str(getattr(defn, "category", "") or "").lower()
        if category in {"mcp.external", "plugin", "workspace.command", "workspace.read", "workspace.write", "workspace.git", "skills.write", "conversation.question", "agent.memory"}:
            continue
        if category.startswith("conversation.question") or category.startswith("agent.child"):
            continue
        effects = {str(e) for e in (getattr(defn, "side_effects", ()) or ())}
        if "mcp_external" in effects or "workspace_write" in effects or "canon_write" in effects:
            continue
        access = str(getattr(defn, "access", "read") or "read").lower()
        if access not in {"read", "propose"}:
            continue
        safe.add(name)
    return frozenset(safe)


def apply_history_window(
    history: Sequence[Mapping[str, Any]],
    history_window: int | None,
) -> list[dict[str, Any]]:
    """Trim injected conversation history to the last ``history_window`` items on a safe boundary."""
    items = [dict(item) for item in history if isinstance(item, Mapping)]
    if history_window is None or history_window <= 0 or len(items) <= history_window:
        return items
    window = items[-history_window:]
    start = 0
    while start < len(window) and str(window[start].get("role") or "") == "tool":
        start += 1
    if start < len(window):
        return window[start:]
    return items[-1:]
