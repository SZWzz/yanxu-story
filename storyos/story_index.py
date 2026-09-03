"""正典实体、关系、图谱与中文 bigram 检索。

事实源: canon/entities.json, canon/relations.json (以及章节目录)。
检索索引为内存即时构建, 可重建, 不持久化 (增强点 1: bigram 倒排, 零依赖)。
"""
from __future__ import annotations

import re
from pathlib import Path

from .project_store import _atomic_write_json, _read_json, ProjectError


class CanonError(ProjectError):
    """正典数据相关错误。"""


ENTITY_TYPES = ("character", "location", "item", "event", "thread")


# ---------- 存储 ----------

def _canon_file(root: Path, name: str) -> Path:
    return Path(root) / "canon" / name


def _load_list(root: Path, name: str, key: str) -> list:
    f = _canon_file(root, name)
    if not f.exists():
        return []
    return _read_json(f).get(key, [])


def _save_list(root: Path, name: str, key: str, items: list) -> None:
    _atomic_write_json(_canon_file(root, name), {key: items})


def list_entities(root) -> list:
    return _load_list(Path(root), "entities.json", "entities")


def list_relations(root) -> list:
    return _load_list(Path(root), "relations.json", "relations")


def list_facts(root) -> list:
    return _load_list(Path(root), "facts.json", "facts")


def list_knowledge(root) -> list:
    return _load_list(Path(root), "knowledge.json", "knowledge")


def add_fact(root, *, subject: str, predicate: str, object: str,
             valid_from: int, valid_to: int | None = None,
             source_ref: str = "", status: str = "proposed",
             known_by: list | None = None, learned_at: int | None = None) -> dict:
    """新增事实。AI 抽取的事实必须 proposed, 作者确认提交后才 canon。

    known_by 提供时写入知识边界: 只有名单内角色知道该事实。
    """
    root = Path(root)
    facts = list_facts(root)
    fact = {
        "id": f"fact-{len(facts) + 1:03d}",
        "subject": subject,
        "predicate": predicate,
        "object": object,
        "source_ref": source_ref,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "status": status,
    }
    facts.append(fact)
    _save_list(root, "facts.json", "facts", facts)
    if known_by is not None:
        knowledge = list_knowledge(root)
        knowledge.append({
            "fact_id": fact["id"],
            "known_by": known_by,
            "learned_at": learned_at if learned_at is not None else valid_from,
            "status": "canon",
        })
        _save_list(root, "knowledge.json", "knowledge", knowledge)
    return fact


def promote_facts(root) -> int:
    """提交正典时把所有 proposed 事实提升为 canon, 返回提升数量。"""
    root = Path(root)
    facts = list_facts(root)
    n = 0
    for f in facts:
        if f["status"] == "proposed":
            f["status"] = "canon"
            n += 1
    if n:
        _save_list(root, "facts.json", "facts", facts)
    return n


def fact_keywords(fact: dict) -> list[str]:
    """用于知识越界检测的秘密关键词: 只取 object (事实内容本身)。

    不用 subject: POV 知道某人存在不等于知道其秘密。
    """
    obj = (fact.get("object") or "").strip()
    return [obj] if len(obj) >= 2 else []



def add_entity(root, *, name: str, type: str, definition: str = "",
               aliases: list | None = None, status: str = "canon") -> dict:
    root = Path(root)
    if type not in ENTITY_TYPES:
        raise CanonError(f"未知实体类型: {type} (可选: {', '.join(ENTITY_TYPES)})")
    entities = list_entities(root)
    if any(e["name"] == name for e in entities):
        raise CanonError(f"实体已存在: {name}")
    entity = {
        "id": f"ent-{len(entities) + 1:03d}",
        "name": name,
        "type": type,
        "definition": definition,
        "aliases": aliases or [],
        "status": status,
    }
    entities.append(entity)
    _save_list(root, "entities.json", "entities", entities)
    return entity


def add_relation(root, *, from_name: str, to_name: str, type: str,
                 valid_from: int, valid_to: int | None = None,
                 source_ref: str = "", status: str = "canon") -> dict:
    root = Path(root)
    names = {e["name"] for e in list_entities(root)}
    for n in (from_name, to_name):
        if n not in names:
            raise CanonError(f"实体不存在: {n}")
    relations = list_relations(root)
    rel = {
        "id": f"rel-{len(relations) + 1:03d}",
        "from": from_name,
        "to": to_name,
        "type": type,
        "valid_from": valid_from,
        "valid_to": valid_to,
        "source_ref": source_ref,
        "status": status,
    }
    relations.append(rel)
    _save_list(root, "relations.json", "relations", relations)
    return rel


# ---------- 图谱 ----------

def _chapter_no_of(chapter_id: str) -> int:
    m = re.match(r"^ch-(\d+)$", chapter_id or "")
    return int(m.group(1)) if m else 0


def graph(root, *, chapter_no: int, focus: str | None = None, hops: int = 2) -> dict:
    """按章节过滤有效关系; focus 存在时只保留 hops 跳内节点。"""
    entities = list_entities(root)
    relations = [
        r for r in list_relations(root)
        if r["valid_from"] <= chapter_no
        and (r["valid_to"] is None or chapter_no <= r["valid_to"])
    ]
    active = {r["from"] for r in relations} | {r["to"] for r in relations}

    if focus:
        adj: dict[str, set[str]] = {}
        for r in relations:
            adj.setdefault(r["from"], set()).add(r["to"])
            adj.setdefault(r["to"], set()).add(r["from"])
        keep = {focus}
        frontier = {focus}
        for _ in range(hops):
            frontier = {n for f in frontier for n in adj.get(f, ())} - keep
            keep |= frontier
        relations = [r for r in relations if r["from"] in keep and r["to"] in keep]
        nodes = [e for e in entities if e["name"] in keep]
    else:
        nodes = [e for e in entities if e["name"] in active or focus is None]

    edges = [{
        "id": r["id"], "from": r["from"], "to": r["to"], "type": r["type"],
        "valid_from": r["valid_from"], "valid_to": r["valid_to"],
        "source_ref": r["source_ref"], "status": r["status"],
    } for r in relations]
    return {
        "chapter_no": chapter_no,
        "focus": focus,
        "nodes": [{
            "id": e["id"], "name": e["name"], "type": e["type"],
            "definition": e["definition"], "aliases": e["aliases"],
            "status": e["status"],
        } for e in nodes],
        "edges": edges,
    }


# ---------- bigram 中文检索 ----------

_BIGRAM_RE = re.compile(r"[一-鿿A-Za-z0-9]+")


def _bigrams(text: str) -> set[str]:
    grams: set[str] = set()
    for token in _BIGRAM_RE.findall(text.lower()):
        if len(token) == 1:
            grams.add(token)
        else:
            grams.update(token[i:i + 2] for i in range(len(token) - 1))
    return grams


def search(root, query: str, limit: int = 20) -> list[dict]:
    """对章节正文与正典定义做 bigram 倒排检索, 按命中 bigram 比例排序。"""
    root = Path(root)
    qgrams = _bigrams(query)
    if not qgrams:
        return []

    docs: list[dict] = []
    from .project_store import _parse_chapter_text
    for md in sorted((root / "chapters").glob("*.md")):
        meta, body = _parse_chapter_text(md.read_text(encoding="utf-8"))
        docs.append({"source": f"{meta['id']} ({meta.get('title', '')})",
                     "text": meta.get("title", "") + "\n" + body})
    for e in list_entities(root):
        docs.append({"source": f"entity:{e['name']} ({e['type']})",
                     "text": e["name"] + "\n" + e.get("definition", "")})

    # 倒排: bigram -> doc 索引集合
    inverted: dict[str, set[int]] = {}
    for i, d in enumerate(docs):
        for g in _bigrams(d["text"]):
            inverted.setdefault(g, set()).add(i)

    scores: dict[int, int] = {}
    for g in qgrams:
        for i in inverted.get(g, ()):  # 未命中的 gram 自然得 0
            scores[i] = scores.get(i, 0) + 1

    hits = []
    for i, hit in sorted(scores.items(), key=lambda kv: -kv[1]):
        text = docs[i]["text"]
        pos = text.find(query)
        snippet = text[max(0, pos - 20):pos + len(query) + 40] if pos >= 0 else text[:60]
        hits.append({
            "source": docs[i]["source"],
            "score": round(hit / len(qgrams), 3),
            "snippet": snippet.replace("\n", " "),
        })
        if len(hits) >= limit:
            break
    return hits
