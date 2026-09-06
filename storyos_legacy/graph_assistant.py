"""关系图谱的模型辅助能力。

模型只返回候选事实、关系和伏笔，不在这里写入正典或其他项目文件。
"""
from __future__ import annotations

import json
from pathlib import Path

from . import llm_client, story_index as si
from .project_store import ProjectError, read_chapter


_EMPTY_PROPOSALS = {"facts": [], "relations": [], "threads": []}


def _empty_proposals() -> dict:
    return {key: [] for key in _EMPTY_PROPOSALS}


def _canon_context(root: Path, chapter_no: int) -> dict:
    facts = [
        {
            "id": fact["id"], "subject": fact["subject"],
            "predicate": fact["predicate"], "object": fact["object"],
            "source_ref": fact.get("source_ref", ""),
        }
        for fact in si.list_facts(root)
        if fact.get("status", "canon") == "canon"
        and fact["valid_from"] <= chapter_no
        and (fact["valid_to"] is None or chapter_no <= fact["valid_to"])
    ]
    graph = si.graph(root, chapter_no=chapter_no)
    relations = [
        {"from": edge["from"], "to": edge["to"], "type": edge["type"],
         "source_ref": edge.get("source_ref", "")}
        for edge in graph["edges"]
    ]
    return {"facts": facts, "relations": relations}


def _normalize_proposals(data: dict) -> dict:
    fields = {
        "facts": ("subject", "predicate", "object", "source_span",
                   "confidence", "rationale"),
        "relations": ("from", "to", "type", "source_span", "confidence",
                      "rationale"),
        "threads": ("name", "type", "source_span", "confidence", "rationale"),
    }
    normalized = _empty_proposals()
    for kind, keys in fields.items():
        for item in data.get(kind, []):
            candidate = {key: item[key] for key in keys if key in item}
            candidate.setdefault("confidence", None)
            normalized[kind].append(candidate)
    return normalized


def extract_candidates(root, *, chapter_id: str) -> dict:
    """提取本章候选内容，失败时保留可用的空结果且不写项目文件。"""
    root = Path(root)
    chapter = read_chapter(root, chapter_id)
    chapter_no = int(chapter_id.split("-")[1])
    context = _canon_context(root, chapter_no)
    system = (
        "你是小说正典抽取助手。只输出合法 JSON 对象，必须包含 facts、relations、threads 三个数组。"
        "只提取正文有证据支持的内容，每条候选必须包含 source_span；不要把推测写成确定事实。"
    )
    user = (
        f"章节: {chapter_id}\nPOV: {chapter['pov']}\n"
        f"正文:\n{chapter['body'][:6000]}\n\n"
        f"当前正典上下文:\n{json.dumps(context, ensure_ascii=False)}\n\n"
        "请分别提取本章明确出现或有充分行为证据支持的事实、人物关系和伏笔候选。"
        "候选仅供作者确认，不要输出未在正文中找到依据的内容。"
    )
    try:
        result = llm_client.run_task(
            "extract", system, user, llm_client.validate_extract)
    except llm_client.LLMError as exc:
        return {
            "chapter_id": chapter_id, "demo": False, "ok": False,
            "proposals": _empty_proposals(), "error": str(exc),
        }

    if not result["ok"]:
        return {
            "chapter_id": chapter_id, "demo": bool(result.get("demo")),
            "ok": False, "proposals": _empty_proposals(),
            "error": result.get("error", "模型输出未通过校验"),
        }
    return {
        "chapter_id": chapter_id, "demo": bool(result.get("demo")),
        "ok": True, "proposals": _normalize_proposals(result["data"]),
    }


def _question_entities(root: Path, question: str) -> list[str]:
    """按问题中首次出现的位置，将别名归一到正典实体名。"""
    matches = []
    for entity in si.list_entities(root):
        terms = [entity["name"], *(entity.get("aliases") or [])]
        for term in terms:
            if term and term in question:
                matches.append((question.index(term), -len(term), entity["name"]))
                break
    return [name for _, _, name in sorted(matches) if name]


def answer_question(root, *, chapter_no: int, question: str) -> dict:
    """用当前章节的正典图谱回答关系问题，不让模型编造关系。"""
    root = Path(root)
    question = (question or "").strip()
    entities = _question_entities(root, question)
    if not entities:
        return {
            "ok": False,
            "answer": "请在问题中提到至少一个正典实体名称或别名。",
            "entities": [], "refs": [],
        }

    graph = si.graph(root, chapter_no=chapter_no)
    if len(entities) >= 2:
        selected = set(entities[:2])
        edges = [edge for edge in graph["edges"]
                 if {edge["from"], edge["to"]} <= selected]
    else:
        selected = set(entities)
        edges = [edge for edge in graph["edges"]
                 if edge["from"] in selected or edge["to"] in selected]

    refs = []
    for edge in edges:
        for source_ref in edge.get("source_refs", []) or [edge.get("source_ref", "")]:
            if source_ref and source_ref not in refs:
                refs.append(source_ref)
    if edges:
        descriptions = []
        seen = set()
        for edge in edges:
            label = f"{edge['from']} → {edge['to']}：{edge['type']}"
            if label in seen:
                continue
            seen.add(label)
            evidence = "、".join(edge.get("source_refs", [])) or "暂无章节来源"
            descriptions.append(f"{label}（{evidence}）")
        answer = f"第 {chapter_no} 章当前有效关系：" + "；".join(descriptions) + "。"
    elif len(entities) >= 2:
        answer = f"第 {chapter_no} 章中，{entities[0]} 与 {entities[1]} 没有有效关系记录。"
    else:
        answer = f"第 {chapter_no} 章中，{entities[0]} 没有有效关系记录。"
    return {"ok": True, "answer": answer, "entities": entities[:2], "refs": refs}
