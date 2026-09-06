"""候选卡生成与状态流转。

状态机: candidate → accepted / partially_applied / branched / rejected
红线: 任何卡片操作都不修改正典; 正典只能经提交 (commits) 改变。
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import llm_client, story_index as si
from .project_store import (
    ProjectError, _atomic_write_json, _read_json,
    list_chapters, read_chapter,
)

CARD_ACTIONS = ("accepted", "partially_applied", "branched", "rejected")


class CardError(ProjectError):
    pass


# ---------- 契约 ----------

def contract_hash(contract: dict) -> str:
    payload = json.dumps(contract, ensure_ascii=False, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def save_contract(root, *, chapter_id: str, pov: str, objective: str,
                  forbidden: list | None = None) -> dict:
    root = Path(root)
    contract = {
        "chapter_id": chapter_id,
        "pov": pov,
        "objective": objective,
        "forbidden": forbidden or [],
    }
    contract["hash"] = contract_hash(contract)
    _atomic_write_json(root / "contracts" / f"ct-{chapter_id}.json", contract)
    return contract


def load_contract(root, chapter_id: str) -> dict | None:
    f = Path(root) / "contracts" / f"ct-{chapter_id}.json"
    return _read_json(f) if f.exists() else None


# ---------- 卡片存储 ----------

def _cards_file(root) -> Path:
    return Path(root) / "candidates" / "cards.json"


def list_cards(root, chapter_id: str | None = None) -> list:
    root = Path(root)
    if not _cards_file(root).exists():
        return []
    cards = _read_json(_cards_file(root)).get("cards", [])
    if chapter_id:
        cards = [c for c in cards if c["chapter_id"] == chapter_id]
    return cards


def _save_cards(root, cards: list) -> None:
    _atomic_write_json(_cards_file(Path(root)), {"cards": cards})


# ---------- 上下文 ----------

def _canon_summary(root, chapter_no: int) -> str:
    lines = []
    for f in si.list_facts(root):
        if f["valid_from"] <= chapter_no and (f["valid_to"] is None or chapter_no <= f["valid_to"]):
            lines.append(f"[{f['status']}] {f['subject']} · {f['predicate']} = {f['object']}")
    g = si.graph(root, chapter_no=chapter_no)
    for e in g["edges"]:
        lines.append(f"关系: {e['from']} --{e['type']}--> {e['to']}")
    return "\n".join(lines) or "(暂无正典)"


def _knowledge_summary(root, pov: str, chapter_no: int) -> str:
    knowledge = {k["fact_id"]: k for k in si.list_knowledge(root)}
    secrets = []
    for f in si.list_facts(root):
        k = knowledge.get(f["id"])
        if k and pov not in k["known_by"] and k["learned_at"] > chapter_no:
            secrets.append(f"{f['subject']}·{f['predicate']} (POV 此时不可知)")
    return "\n".join(secrets) or "(无知识边界限制)"


# ---------- 生成与流转 ----------

def generate_cards(root, *, chapter_id: str, pov: str, objective: str,
                   forbidden: list | None = None, count: int = 3) -> dict:
    """基于同一正典快照与契约生成 count 张候选卡, 绑定同一上下文。"""
    root = Path(root)
    chapter_no = int(chapter_id.split("-")[1])
    contract = save_contract(root, chapter_id=chapter_id, pov=pov,
                             objective=objective, forbidden=forbidden)
    project = _read_json(root / "project.json")
    snapshot = project.get("head_snapshot", "working")

    system = "你是小说剧情策划。只输出 JSON 数组, 每个元素含 title, variation_axis, plot, consequences, risks。"
    user = (
        f"章节: {chapter_id}\nPOV: {pov}\n章节目标: {objective}\n"
        f"禁止事项: {json.dumps(forbidden or [], ensure_ascii=False)}\n\n"
        f"当前正典:\n{_canon_summary(root, chapter_no)}\n\n"
        f"POV 知识边界:\n{_knowledge_summary(root, pov, chapter_no)}\n\n"
        f"请给出 {count} 张走向不同的剧情候选卡。"
    )
    result = llm_client.run_task("plan", system, user, llm_client.validate_cards)

    cards = list_cards(root)
    base = len(list_cards(root))
    new_cards = []
    if result["ok"]:
        for i, c in enumerate(result["data"][:count]):
            new_cards.append({
                "id": f"card-{base + i + 1:03d}",
                "chapter_id": chapter_id,
                "canon_snapshot": snapshot,
                "contract_hash": contract["hash"],
                "variation_axis": c.get("variation_axis", "plot"),
                "title": c["title"],
                "plot": c["plot"],
                "consequences": c.get("consequences", []),
                "risks": c.get("risks", []),
                "source_refs": [chapter_id],
                "status": "candidate",
                "demo": result["demo"],
            })
    else:
        # 增强点 4: 校验失败 → 原始文本降级为「未通过校验」草稿候选
        new_cards.append({
            "id": f"card-{base + 1:03d}",
            "chapter_id": chapter_id,
            "canon_snapshot": snapshot,
            "contract_hash": contract["hash"],
            "variation_axis": "unknown",
            "title": "未通过校验的模型输出",
            "plot": result["raw"][:2000],
            "consequences": [], "risks": ["模型输出未通过 JSON 校验"],
            "source_refs": [chapter_id],
            "status": "candidate",
            "demo": False, "unverified": True,
        })
    cards.extend(new_cards)
    _save_cards(root, cards)
    return {"contract": contract, "cards": new_cards, "demo": result["demo"]}


def card_action(root, *, card_id: str, action: str) -> dict:
    """流转卡片状态。只改卡片, 绝不动正典。"""
    if action not in CARD_ACTIONS:
        raise CardError(f"非法操作: {action} (可选: {', '.join(CARD_ACTIONS)})")
    root = Path(root)
    cards = list_cards(root)
    for c in cards:
        if c["id"] == card_id:
            if c["status"] != "candidate":
                raise CardError(f"卡片 {card_id} 已是 {c['status']}, 不能重复流转")
            c["status"] = action
            _save_cards(root, cards)
            return c
    raise CardError(f"卡片不存在: {card_id}")


def draft_scene(root, *, card_id: str) -> dict:
    """根据已选卡生成场景草稿 (不写入章节文件, 由作者复制/采纳)。"""
    root = Path(root)
    card = next((c for c in list_cards(root) if c["id"] == card_id), None)
    if not card:
        raise CardError(f"卡片不存在: {card_id}")
    contract = load_contract(root, card["chapter_id"]) or {}
    chapter_no = int(card["chapter_id"].split("-")[1])
    system = "你是小说作者。根据候选卡写一段场景草稿, 直接输出正文。"
    user = (
        f"章节目标: {contract.get('objective', '')}\nPOV: {contract.get('pov', '')}\n"
        f"候选卡: {card['title']} — {card['plot']}\n\n"
        f"当前正典:\n{_canon_summary(root, chapter_no)}"
    )
    result = llm_client.run_task("draft", system, user, lambda d: None)
    text = result["data"] if result["ok"] and isinstance(result["data"], str) else result["raw"]
    return {"card_id": card_id, "draft": text, "demo": result["demo"],
            "ok": result["ok"]}
