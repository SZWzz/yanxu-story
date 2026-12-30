"""Deterministic advisory rules for the male system-flow / suspense pack.

Pure Python, no third-party imports: this module is imported both inside the
sandboxed worker and directly by tests. It only reads the host-provided
snapshot and returns advisory findings; it never edits prose or canon.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

_ACTIVE_TRIGGERS = ("系统面板", "金手指", "激活系统", "面板觉醒", "签到成功", "副本结算")
_REVERSAL_REVEAL = ("揭示", "揭晓", "真相大白", "反转落地")


def _plugin_fields(snapshot: Mapping[str, Any]) -> Mapping[str, Any]:
    blueprint = snapshot.get("blueprint")
    if not isinstance(blueprint, Mapping):
        return {}
    plugin_fields = blueprint.get("plugin_fields")
    if not isinstance(plugin_fields, Mapping):
        return {}
    fields = plugin_fields.get("genre_male_system_mystery")
    return fields if isinstance(fields, Mapping) else {}


def _field(material: Mapping[str, Any], label: str) -> str:
    fields = material.get("fields")
    if not isinstance(fields, Mapping):
        return ""
    value = fields.get(label)
    if value is None:
        return ""
    return str(value).strip()


def _materials(snapshot: Mapping[str, Any], materials: Any) -> list[Mapping[str, Any]]:
    if isinstance(materials, list):
        source = materials
    else:
        source = snapshot.get("materials")
    if isinstance(source, Mapping):
        source = list(source.values())
    return [item for item in (source or []) if isinstance(item, Mapping)]


def _goldfinger_materials(items: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [
        item for item in items
        if str(item.get("type_key") or "") == "goldfinger_rules"
        or "金手指" in str(item.get("type_label") or "")
    ]


def _reversal_materials(items: list[Mapping[str, Any]]) -> list[Mapping[str, Any]]:
    return [
        item for item in items
        if str(item.get("type_key") or "") == "reversal_ledger"
        or "反转" in str(item.get("type_label") or "")
    ]


def audit_chapter(snapshot: Mapping[str, Any], materials: Any = None) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    if not isinstance(snapshot, Mapping):
        return findings
    prose = str(snapshot.get("prose") or "")
    fields = _plugin_fields(snapshot)
    usage = str(fields.get("goldfinger_usage") or "").strip()
    items = _materials(snapshot, materials)
    gold = _goldfinger_materials(items)
    reversal_cards = _reversal_materials(items)
    chapter_id = str(snapshot.get("chapter_id") or "")

    triggers = bool(usage) or any(token in prose for token in _ACTIVE_TRIGGERS)
    if triggers:
        has_cost = any(_field(card, "代价") for card in gold)
        if not has_cost:
            findings.append({
                "rule_id": "goldfinger_cost_missing",
                "severity": "warning",
                "message": "本章触发了金手指，但金手指规则台账未登记“代价”。请在对应资料中补写代价，或在驳回理由中说明豁免原因。",
                "source": {"chapter_id": chapter_id, "field": "cost", "goldfinger_usage": usage},
            })
        if gold:
            has_cooldown = any(_field(card, "冷却") for card in gold)
            if not has_cooldown:
                findings.append({
                    "rule_id": "goldfinger_cooldown_missing",
                    "severity": "info",
                    "message": "金手指规则台账未填写“冷却”。建议明确触发间隔或说明无冷却条件。",
                    "source": {"chapter_id": chapter_id, "field": "cooldown"},
                })

    reversal_stage = str(fields.get("reversal_stage") or "").strip()
    reveal_in_prose = any(token in prose for token in _REVERSAL_REVEAL)
    if reversal_stage or reveal_in_prose:
        has_setup = any(
            _field(card, "表层误导") or _field(card, "真实因果") or _field(card, "揭示章")
            for card in reversal_cards
        )
        if not has_setup:
            findings.append({
                "rule_id": "reversal_setup_missing",
                "severity": "warning",
                "message": "本章涉及反转/揭示，但悬疑反转台账未登记“表层误导 / 真实因果 / 揭示章”。请补齐前置铺垫登记。",
                "source": {"chapter_id": chapter_id, "field": "reversal_ledger", "reversal_stage": reversal_stage},
            })
    return findings
