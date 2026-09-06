"""连续性审查。

分层:
1. 确定性规则 (不用大模型): 事实冲突 / 知识越界 / 死亡角色 / 别名 / POV 存在性
2. LLM 语义检查 (配置模型时): 动机、情绪、声线、目标完成度、重复

每个 finding 含: finding_type, severity, message, source_span, canon_refs, suggestion。
豁免记录绑定项目与规则, 存 audits/dismissals.json, 不影响全局模型行为。
"""
from __future__ import annotations

import time
from pathlib import Path

from . import llm_client, story_index as si
from .project_store import (
    ProjectError, _atomic_write_json, _read_json, read_chapter,
)

DISMISS_SCOPES = ("once", "chapter", "intent", "whitelist")


class AuditError(ProjectError):
    pass


# ---------- 豁免 ----------

def _dismissals_file(root) -> Path:
    return Path(root) / "audits" / "dismissals.json"


def list_dismissals(root) -> list:
    f = _dismissals_file(Path(root))
    return _read_json(f).get("dismissals", []) if f.exists() else []


def dismiss(root, *, rule_key: str, scope: str, chapter_id: str = "") -> dict:
    if scope not in DISMISS_SCOPES:
        raise AuditError(f"非法豁免范围: {scope} (可选: {', '.join(DISMISS_SCOPES)})")
    root = Path(root)
    items = list_dismissals(root)
    rec = {"rule_key": rule_key, "scope": scope, "chapter_id": chapter_id,
           "created_at": int(time.time())}
    items.append(rec)
    _atomic_write_json(_dismissals_file(root), {"dismissals": items})
    return rec


def _is_dismissed(dismissals: list, rule_key: str, chapter_id: str) -> bool:
    for d in dismissals:
        if d["rule_key"] != rule_key:
            continue
        if d["scope"] in ("intent", "whitelist"):
            return True
        if d["scope"] in ("once", "chapter") and d["chapter_id"] == chapter_id:
            return True
    return False


# ---------- 工具 ----------

def _overlaps(a: dict, b: dict, chapter_no: int) -> bool:
    """两条事实在 chapter_no 处是否同时有效。"""
    for f in (a, b):
        if f["valid_from"] > chapter_no:
            return False
        if f["valid_to"] is not None and chapter_no > f["valid_to"]:
            return False
    return True


def _finding(ftype, severity, message, span, refs, suggestion, key) -> dict:
    return {
        "finding_type": ftype, "severity": severity, "message": message,
        "source_span": span, "canon_refs": refs, "suggestion": suggestion,
        "rule_key": f"{ftype}:{key}",
    }


# ---------- 确定性规则 ----------

def check_fact_conflicts(root, chapter_no: int) -> list:
    """同一 (subject, predicate) 在同一时点出现不同 object。"""
    facts = [f for f in si.list_facts(root) if f["status"] == "canon"]
    out = []
    for i, a in enumerate(facts):
        for b in facts[i + 1:]:
            if (a["subject"], a["predicate"]) != (b["subject"], b["predicate"]):
                continue
            if a["object"] == b["object"]:
                continue
            if _overlaps(a, b, chapter_no):
                out.append(_finding(
                    "fact_conflict", "error",
                    f"{a['subject']} 的「{a['predicate']}」冲突: 「{a['object']}」({a['source_ref'] or a['id']}) "
                    f"与「{b['object']}」({b['source_ref'] or b['id']}) 同时有效",
                    "", [a["id"], b["id"]],
                    "修正其中一条事实, 或调整其生效区间",
                    f"{a['subject']}|{a['predicate']}|{a['object']}|{b['object']}"))
    return out


def check_knowledge_boundary(root, chapter_id: str, body: str, pov: str) -> list:
    """正文出现某秘密关键词, 而当前 POV 不在 known_by 中。"""
    chapter_no = int(chapter_id.split("-")[1])
    knowledge = {k["fact_id"]: k for k in si.list_knowledge(root)}
    out = []
    for f in si.list_facts(root):
        k = knowledge.get(f["id"])
        if not k or pov in k["known_by"] or k["learned_at"] <= chapter_no:
            continue
        for word in si.fact_keywords(f):
            pos = body.find(word)
            if pos >= 0:
                span = body[max(0, pos - 15):pos + len(word) + 15]
                out.append(_finding(
                    "knowledge_violation", "warning",
                    f"知识越界: 「{pov}」此时不应知道「{f['subject']}·{f['predicate']}={f['object']}」, "
                    f"要到第 {k['learned_at']} 章才获知",
                    f"…{span}…", [f["id"]],
                    "删除或改写该细节, 或标记「作者有意」",
                    f"{chapter_id}|{f['id']}|{word}"))
    return out


def check_dead_characters(root, chapter_no: int, body: str) -> list:
    """已死亡角色再次在正文中出现。"""
    dead = {}
    for f in si.list_facts(root):
        if (f["status"] == "canon" and f["predicate"] in ("状态", "生死")
                and f["object"] in ("死亡", "身亡", "已故")
                and f["valid_from"] <= chapter_no
                and (f["valid_to"] is None or chapter_no <= f["valid_to"])):
            dead[f["subject"]] = f
    out = []
    for name, f in dead.items():
        if name in body:
            out.append(_finding(
                "dead_character", "error",
                f"角色「{name}」已于第 {f['valid_from']} 章死亡 ({f['source_ref'] or f['id']}), 本章再次出现",
                name, [f["id"]],
                "确认是回忆/提及还是笔误; 如是笔误请改正文或正典",
                f"dead|{name}"))
    return out


def check_pov_exists(root, pov: str) -> list:
    if not pov:
        return []
    names = {e["name"] for e in si.list_entities(root)}
    if pov not in names:
        return [_finding(
            "pov_missing", "error",
            f"本章 POV「{pov}」不在正典人物中", pov, [],
            "在正典中登记该人物, 或修正章节 POV", f"pov|{pov}")]
    return []


def check_aliases(root, body: str) -> list:
    """正文中出现实体别名而正名未出现, 提示统一。"""
    out = []
    for e in si.list_entities(root):
        for alias in e.get("aliases", []):
            if alias and alias in body and e["name"] not in body:
                out.append(_finding(
                    "alias_inconsistent", "info",
                    f"正文使用别名「{alias}」而非正名「{e['name']}」",
                    alias, [e["id"]],
                    "确认是否有意为之; 建议同一章内称呼统一",
                    f"alias|{alias}"))
    return out


# ---------- 主入口 ----------

def audit(root, *, chapter_id: str, use_llm: bool = True) -> dict:
    root = Path(root)
    chapter = read_chapter(root, chapter_id)
    chapter_no = int(chapter_id.split("-")[1])
    body, pov = chapter["body"], chapter["pov"]

    findings = []
    findings += check_fact_conflicts(root, chapter_no)
    findings += check_knowledge_boundary(root, chapter_id, body, pov)
    findings += check_dead_characters(root, chapter_no, body)
    findings += check_pov_exists(root, pov)
    findings += check_aliases(root, body)

    demo = not llm_client.configured()
    if use_llm and not demo:
        system = ("你是小说连续性审查员。只输出 JSON 数组, 每条含 "
                  "finding_type, severity, message, source_span, canon_refs, suggestion。")
        user = (f"章节 {chapter_id} (POV: {pov}, 目标见契约):\n{body[:6000]}\n\n"
                f"请检查: 行为是否符合人物动机 / 情绪是否突兀 / 对白声线 / 是否完成章节目标 / 明显重复。")
        result = llm_client.run_task("audit", system, user, llm_client.validate_audit)
        if result["ok"]:
            for f in result["data"]:
                f.setdefault("severity", "warning")
                f.setdefault("source_span", "")
                f.setdefault("canon_refs", [])
                f.setdefault("suggestion", "")
                f["rule_key"] = f"{f['finding_type']}:llm|{f['message'][:30]}"
                findings.append(f)

    dismissals = list_dismissals(root)
    active = [f for f in findings
              if not _is_dismissed(dismissals, f["rule_key"], chapter_id)]

    report = {
        "chapter_id": chapter_id,
        "created_at": int(time.time()),
        "demo": demo,
        "findings": active,
        "suppressed": len(findings) - len(active),
    }
    audits_dir = root / "audits"
    _atomic_write_json(audits_dir / f"audit-{chapter_id}-{report['created_at']}.json", report)
    _atomic_write_json(audits_dir / "latest.json", report)
    return report
