"""正典实体、关系、图谱与中文 bigram 检索。

事实源: canon/entities.json, canon/relations.json (以及章节目录)。
检索索引为内存即时构建, 可重建, 不持久化 (增强点 1: bigram 倒排, 零依赖)。
"""
from __future__ import annotations

import re
from pathlib import Path

from .project_store import (
    _atomic_write_json, _read_json, _parse_chapter_text, ProjectError,
)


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


def upsert_entity(root, *, name: str, type: str, definition: str = "",
                  aliases: list | None = None, status: str = "canon") -> dict:
    """按名称幂等写入实体，用于故事骨架重复保存后的正典物化。"""
    name = name.strip()
    if not name:
        raise CanonError("实体名称不能为空")
    if type not in ENTITY_TYPES:
        raise CanonError(f"未知实体类型: {type} (可选: {', '.join(ENTITY_TYPES)})")
    root = Path(root)
    entities = list_entities(root)
    for entity in entities:
        if entity.get("name") != name:
            continue
        entity["type"] = type
        if definition.strip():
            entity["definition"] = definition.strip()
        if aliases is not None:
            entity["aliases"] = [str(alias).strip() for alias in aliases if str(alias).strip()]
        entity["status"] = status
        _save_list(root, "entities.json", "entities", entities)
        return entity
    return add_entity(root, name=name, type=type, definition=definition,
                      aliases=aliases, status=status)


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


def upsert_relation(root, *, from_name: str, to_name: str, type: str,
                    valid_from: int, valid_to: int | None = None,
                    source_ref: str = "", status: str = "canon") -> dict:
    """按起点、终点和关系类型幂等写入关系。"""
    root = Path(root)
    relations = list_relations(root)
    for relation in relations:
        if (relation.get("from"), relation.get("to"), relation.get("type")) != (
                from_name, to_name, type):
            continue
        relation["valid_from"] = min(int(relation.get("valid_from") or valid_from), valid_from)
        relation["valid_to"] = valid_to
        if source_ref:
            relation["source_ref"] = source_ref
        relation["status"] = status
        _save_list(root, "relations.json", "relations", relations)
        return relation
    return add_relation(root, from_name=from_name, to_name=to_name, type=type,
                        valid_from=valid_from, valid_to=valid_to,
                        source_ref=source_ref, status=status)


# ---------- 图谱 ----------

def _chapter_no_of(chapter_id: str) -> int:
    m = re.match(r"^ch-(\d+)$", chapter_id or "")
    return int(m.group(1)) if m else 0


def _chapter_number_from_file(path: Path) -> int:
    try:
        meta, _ = _parse_chapter_text(path.read_text(encoding="utf-8"))
    except (OSError, ProjectError):
        return 0
    return _chapter_no_of(meta.get("id", ""))


def _chapter_text(root: Path, chapter_no: int) -> str:
    path = root / "chapters" / f"{chapter_no:03d}.md"
    if not path.exists():
        return ""
    try:
        meta, body = _parse_chapter_text(path.read_text(encoding="utf-8"))
    except (OSError, ProjectError):
        return ""
    return "\n".join((meta.get("title", ""), meta.get("pov", ""), body))


def _entity_terms(entity: dict) -> list[str]:
    terms = [entity.get("name", ""), *(entity.get("aliases") or [])]
    return sorted({term for term in terms if term}, key=lambda term: (-len(term), term))


def _chapter_mentions(root: Path, chapter_no: int,
                      entities: list[dict]) -> dict[str, int]:
    """Count longest-first, non-overlapping canonical names and aliases."""
    text = _chapter_text(root, chapter_no)
    candidates = []
    for entity in entities:
        for term in _entity_terms(entity):
            start = 0
            while True:
                index = text.find(term, start)
                if index < 0:
                    break
                candidates.append((index, index + len(term), entity["name"], term))
                start = index + max(len(term), 1)
    counts = {entity["name"]: 0 for entity in entities}
    occupied: list[tuple[int, int]] = []
    for start, end, name, _ in sorted(
            candidates, key=lambda item: (item[0], -(item[1] - item[0]), item[3])):
        if any(start < other_end and other_start < end
               for other_start, other_end in occupied):
            continue
        occupied.append((start, end))
        counts[name] += 1
    return counts


def _chapter_alias_mentions(root: Path, chapter_no: int,
                            entities: list[dict]) -> dict[str, list[str]]:
    """Return aliases appearing in a chapter when the canonical name is absent."""
    text = _chapter_text(root, chapter_no)
    out = {}
    for entity in entities:
        canonical = entity.get("name", "")
        if not canonical or canonical in text:
            continue
        aliases = [alias for alias in entity.get("aliases", [])
                   if alias and alias in text]
        if aliases:
            out[canonical] = aliases
    return out


def _last_seen(root: Path, entity: dict) -> int | None:
    """Return the latest chapter containing the canonical name or an alias."""
    last = None
    terms = _entity_terms(entity)
    for path in sorted((Path(root) / "chapters").glob("*.md")):
        chapter_no = _chapter_number_from_file(path)
        if not chapter_no:
            continue
        try:
            text = path.read_text(encoding="utf-8")
            meta, body = _parse_chapter_text(text)
        except (OSError, ProjectError):
            continue
        searchable = "\n".join((meta.get("title", ""), meta.get("pov", ""), body))
        if any(term in searchable for term in terms):
            last = chapter_no
    return last


def _active_relations(root: Path, chapter_no: int) -> list[dict]:
    return [
        relation for relation in list_relations(root)
        if relation.get("status", "canon") == "canon"
        and relation["valid_from"] <= chapter_no
        and (relation["valid_to"] is None or chapter_no <= relation["valid_to"])
    ]


def _relation_signature(relation: dict) -> tuple[str, str, str]:
    return relation["from"], relation["to"], relation["type"]


def _edge_summary(relation: dict) -> dict:
    return {
        "id": relation["id"], "from": relation["from"], "to": relation["to"],
        "type": relation["type"], "valid_from": relation["valid_from"],
        "valid_to": relation["valid_to"],
        "source_ref": relation.get("source_ref", ""),
        "status": relation.get("status", "canon"),
    }


def _graph_changes(root: Path, chapter_no: int) -> dict[str, list[dict]]:
    """Compare canonical relation signatures at chapter_no and chapter_no - 1."""
    current = _active_relations(root, chapter_no)
    previous = _active_relations(root, max(chapter_no - 1, 1))
    current_by_signature = {_relation_signature(r): r for r in current}
    previous_by_signature = {_relation_signature(r): r for r in previous}

    added = [
        _edge_summary(current_by_signature[key])
        for key in sorted(set(current_by_signature) - set(previous_by_signature))
    ]
    ended = [
        _edge_summary(previous_by_signature[key])
        for key in sorted(set(previous_by_signature) - set(current_by_signature))
    ]

    def pair_types(relations: list[dict]) -> dict[tuple[str, str], set[str]]:
        pairs: dict[tuple[str, str], set[str]] = {}
        for relation in relations:
            pair = tuple(sorted((relation["from"], relation["to"])))
            pairs.setdefault(pair, set()).add(relation["type"])
        return pairs

    current_pairs = pair_types(current)
    previous_pairs = pair_types(previous)
    changed = []
    for pair in sorted(set(current_pairs) & set(previous_pairs)):
        before = sorted(previous_pairs[pair])
        after = sorted(current_pairs[pair])
        if before != after:
            changed.append({"from": pair[0], "to": pair[1],
                            "before": before, "after": after})
    return {"added": added, "ended": ended, "changed": changed}


def _insight(kind: str, severity: str, title: str, message: str,
             refs: list[str], action: str) -> dict:
    return {"kind": kind, "severity": severity, "title": title,
            "message": message, "refs": refs, "action": action}


def _graph_insights(nodes: list[dict], edges: list[dict],
                    changes: dict, chapter_no: int,
                    focus: str | None) -> list[dict]:
    """Produce stable, structured rule insights without calling the model."""
    insights = []
    mentioned = [node for node in nodes if node["is_mentioned"]]
    if mentioned:
        names = "、".join(node["name"] for node in mentioned[:6])
        suffix = "等" if len(mentioned) > 6 else ""
        insights.append(_insight(
            "chapter_touchpoints", "info", f"本章触达 {len(mentioned)} 个实体",
            f"第 {chapter_no} 章提及：{names}{suffix}。",
            [node["id"] for node in mentioned], "inspect_nodes"))

    if changes["added"]:
        labels = "、".join(f"{edge['from']} → {edge['to']} · {edge['type']}"
                           for edge in changes["added"][:4])
        insights.append(_insight(
            "relation_added", "info", f"新增 {len(changes['added'])} 条关系",
            f"本章新增：{labels}。", [edge["id"] for edge in changes["added"]],
            "inspect_changes"))
    if changes["ended"]:
        labels = "、".join(f"{edge['from']} → {edge['to']} · {edge['type']}"
                           for edge in changes["ended"][:4])
        insights.append(_insight(
            "relation_ended", "info", f"结束 {len(changes['ended'])} 条关系",
            f"本章不再有效：{labels}。", [edge["id"] for edge in changes["ended"]],
            "inspect_changes"))

    alias_only = [node for node in mentioned if node.get("alias_mentions")]
    if alias_only:
        labels = "、".join(
            f"{node['name']}（{'、'.join(node['alias_mentions'])}）"
            for node in alias_only[:5]
        )
        insights.append(_insight(
            "alias_only_touchpoint", "info", f"有 {len(alias_only)} 个实体仅以别名出现",
            f"本章出现：{labels}。建议确认这是有意称呼，或补充正名引用。",
            [node["id"] for node in alias_only], "inspect_nodes"))

    unreferenced = [edge for edge in edges if not edge.get("source_ref")]
    if unreferenced:
        labels = "、".join(f"{edge['from']} → {edge['to']} · {edge['type']}"
                           for edge in unreferenced[:4])
        insights.append(_insight(
            "unreferenced_relation", "warning",
            f"有 {len(unreferenced)} 条关系缺少来源",
            f"{labels} 没有章节引用，建议补充 source_ref。",
            [edge["id"] for edge in unreferenced], "inspect_source"))

    orphaned = [node for node in mentioned if node["degree"] == 0]
    if orphaned:
        labels = "、".join(node["name"] for node in orphaned[:6])
        insights.append(_insight(
            "orphan_entity", "warning", f"有 {len(orphaned)} 个实体没有当前关系",
            f"本章提及 {labels}，但当前正典中没有有效关系。",
            [node["id"] for node in orphaned], "inspect_nodes"))

    pair_types: dict[tuple[str, str], set[str]] = {}
    pair_refs: dict[tuple[str, str], list[str]] = {}
    for edge in edges:
        pair = tuple(sorted((edge["from"], edge["to"])))
        pair_types.setdefault(pair, set()).add(edge["type"])
        pair_refs.setdefault(pair, []).append(edge["id"])
    multiple = [(pair, types) for pair, types in pair_types.items() if len(types) > 1]
    if multiple:
        pair, types = sorted(multiple)[0]
        insights.append(_insight(
            "multiple_relation", "info", "同一对实体存在多种关系",
            f"{pair[0]} 与 {pair[1]} 同时存在：{'、'.join(sorted(types))}，请确认是否有意。",
            pair_refs[pair], "inspect_nodes"))

    stalled = [node for node in mentioned
               if node["type"] == "thread" and node["degree"] == 0]
    if stalled:
        labels = "、".join(node["name"] for node in stalled[:6])
        insights.append(_insight(
            "stalled_thread", "warning", f"有 {len(stalled)} 个伏笔尚未连接",
            f"本章提及 {labels}，但还没有连接到当前行动关系。",
            [node["id"] for node in stalled], "inspect_nodes"))

    order = {
        "unreferenced_relation": 0, "orphan_entity": 1,
        "stalled_thread": 2, "relation_added": 3,
        "relation_ended": 4, "multiple_relation": 5,
        "chapter_touchpoints": 6, "alias_only_touchpoint": 7,
    }
    return sorted(insights, key=lambda item: (
        0 if item["severity"] == "warning" else 1,
        order.get(item["kind"], 99), item["title"]))


def graph(root, *, chapter_no: int, focus: str | None = None,
          hops: int = 2, types: set[str] | None = None) -> dict:
    """按章节过滤有效关系，并附加触达、变化和规则洞察。"""
    root = Path(root)
    chapter_no = max(int(chapter_no), 1)
    hops = max(0, min(int(hops), 3))
    focus = focus.strip() if isinstance(focus, str) and focus.strip() else None
    entities = list_entities(root)
    entity_by_name = {entity["name"]: entity for entity in entities}
    allowed_types = set(types or ()) & set(ENTITY_TYPES)
    allowed_names = {
        entity["name"] for entity in entities
        if not allowed_types or entity["type"] in allowed_types
    }
    mentions = _chapter_mentions(root, chapter_no, entities)
    alias_mentions = _chapter_alias_mentions(root, chapter_no, entities)
    active_relations = [
        relation for relation in _active_relations(root, chapter_no)
        if relation["from"] in allowed_names and relation["to"] in allowed_names
    ]

    focus_unknown = focus and (focus not in entity_by_name or focus not in allowed_names)
    distances: dict[str, int | None] = {}
    if focus_unknown:
        selected_names = set()
    elif focus:
        adj: dict[str, set[str]] = {}
        for relation in active_relations:
            adj.setdefault(relation["from"], set()).add(relation["to"])
            adj.setdefault(relation["to"], set()).add(relation["from"])
        distances[focus] = 0
        frontier = {focus}
        for distance in range(1, hops + 1):
            frontier = {name for previous in frontier
                        for name in adj.get(previous, set())
                        if name not in distances}
            for name in frontier:
                distances[name] = distance
        selected_names = set(distances)
    else:
        active_names = {relation["from"] for relation in active_relations}
        active_names |= {relation["to"] for relation in active_relations}
        mentioned_names = {name for name, count in mentions.items() if count}
        selected_names = (active_names | mentioned_names) & allowed_names

    active_relations = [
        relation for relation in active_relations
        if relation["from"] in selected_names and relation["to"] in selected_names
    ]
    edge_counts: dict[tuple[str, str, str], int] = {}
    edge_sources: dict[tuple[str, str, str], list[str]] = {}
    for relation in _active_relations(root, chapter_no):
        if relation["from"] in selected_names and relation["to"] in selected_names:
            key = _relation_signature(relation)
            edge_counts[key] = edge_counts.get(key, 0) + 1
            source_ref = relation.get("source_ref", "")
            if source_ref and source_ref not in edge_sources.setdefault(key, []):
                edge_sources[key].append(source_ref)
    edges = []
    for relation in active_relations:
        edge = _edge_summary(relation)
        signature = _relation_signature(relation)
        edge["evidence_count"] = edge_counts[signature]
        edge["source_refs"] = edge_sources.get(signature, [])
        edge["source_count"] = len(edge["source_refs"])
        edge["evidence_status"] = (
            "strong" if edge["source_count"] >= 2 else
            "supported" if edge["source_count"] == 1 else
            "unreferenced"
        )
        edge["state"] = "active"
        edges.append(edge)

    degrees = {name: 0 for name in selected_names}
    for edge in edges:
        degrees[edge["from"]] += 1
        degrees[edge["to"]] += 1
    nodes = []
    for entity in entities:
        if entity["name"] not in selected_names:
            continue
        nodes.append({
            "id": entity["id"], "name": entity["name"], "type": entity["type"],
            "definition": entity.get("definition", ""),
            "aliases": entity.get("aliases", []),
            "status": entity.get("status", "canon"),
            "distance": distances.get(entity["name"]),
            "degree": degrees[entity["name"]],
            "mention_count": mentions.get(entity["name"], 0),
            "alias_mentions": alias_mentions.get(entity["name"], []),
            "last_seen": _last_seen(root, entity),
            "is_mentioned": mentions.get(entity["name"], 0) > 0,
        })

    changes = _graph_changes(root, chapter_no)
    changes["added"] = [edge for edge in changes["added"]
                         if edge["from"] in selected_names and edge["to"] in selected_names]
    changes["ended"] = [edge for edge in changes["ended"]
                         if edge["from"] in selected_names and edge["to"] in selected_names]
    changes["changed"] = [change for change in changes["changed"]
                           if change["from"] in selected_names
                           and change["to"] in selected_names]
    insights = _graph_insights(nodes, edges, changes, chapter_no, focus)
    if focus_unknown:
        insights.insert(0, _insight(
            "focus_not_found", "warning", "找不到这个焦点",
            f"正典中没有可用于图谱的实体「{focus}」。",
            [], "clear_focus"))
    return {
        "chapter_no": chapter_no, "focus": focus, "nodes": nodes, "edges": edges,
        "stats": {
            "node_count": len(nodes), "edge_count": len(edges),
            "mentioned_count": sum(1 for node in nodes if node["is_mentioned"]),
            "unreferenced_edge_count": sum(1 for edge in edges if not edge["source_ref"]),
            "supported_edge_count": sum(1 for edge in edges if edge["source_count"] >= 1),
            "strong_edge_count": sum(1 for edge in edges if edge["evidence_status"] == "strong"),
        },
        "changes": changes,
        "insights": insights,
    }


def thread_tracker(root, *, chapter_no: int) -> list[dict]:
    """返回全部伏笔实体的触达和关系状态，不受图谱焦点/类型筛选影响。"""
    root = Path(root)
    chapter_no = max(int(chapter_no), 1)
    threads = [entity for entity in list_entities(root) if entity.get("type") == "thread"]
    mentions = _chapter_mentions(root, chapter_no, threads)
    active = _active_relations(root, chapter_no)
    degrees = {entity["name"]: 0 for entity in threads}
    for relation in active:
        for name in (relation["from"], relation["to"]):
            if name in degrees:
                degrees[name] += 1
    return sorted([
        {
            "id": entity["id"], "name": entity["name"],
            "definition": entity.get("definition", ""),
            "last_seen": _last_seen(root, entity),
            "mention_count": mentions.get(entity["name"], 0),
            "is_mentioned": mentions.get(entity["name"], 0) > 0,
            "relation_count": degrees[entity["name"]],
        }
        for entity in threads
    ], key=lambda item: (
        not item["is_mentioned"], -(item["last_seen"] or 0), item["name"]))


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
