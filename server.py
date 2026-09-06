#!/usr/bin/env python3
"""StoryOS Lite 本地 HTTP 服务。

用法:
    python3 server.py --project /path/to/my-novel --port 8765

只用标准库 (http.server)。前端为 web/ 下的零框架单页应用。
"""
from __future__ import annotations

import argparse
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si
from storyos_legacy import graph_assistant
from storyos_legacy import cards as cards_mod
from storyos_legacy import auditor, commits
from storyos_legacy import llm_client, settings
from storyos_legacy import health
from storyos_legacy import summaries
from storyos_legacy import templates

WEB_DIR = Path(__file__).parent / "web"


def _setup_payload(project_root: Path, project: dict | None = None) -> dict:
    """为前端提供向导状态；旧项目只要已有内容就不强制进入向导。"""
    project = project or ps.open_project(project_root)
    setup = project.get("setup") or {}
    chapters = ps.list_chapters(project_root)
    entities = si.list_entities(project_root)
    has_existing_content = bool(chapters or entities)
    status = setup.get("status", "not_started")
    return {
        **setup,
        "needs_onboarding": not has_existing_content and status not in ("completed", "skipped"),
        "has_existing_content": has_existing_content,
    }


def _materialize_setup(project_root: Path, draft: dict) -> dict:
    """将已确认的故事骨架写入现有正典；按名称/三元组幂等。"""
    characters = draft.get("characters") if isinstance(draft, dict) else []
    relations = draft.get("relations") if isinstance(draft, dict) else []
    created_characters = 0
    saved_relations = 0
    for character in characters if isinstance(characters, list) else []:
        if not isinstance(character, dict):
            continue
        name = str(character.get("name") or "").strip()
        if not name:
            continue
        pieces = [
            f"角色定位：{str(character.get('role') or '').strip()}",
            f"核心驱动力：{str(character.get('want') or '').strip()}",
            f"内在缺口：{str(character.get('need') or '').strip()}",
            f"核心信念/缺陷：{str(character.get('belief') or '').strip()}",
            f"公开人设：{str(character.get('public_profile') or '').strip()}",
            f"隐藏秘密：{str(character.get('secret') or '').strip()}",
            f"声线标记：{str(character.get('voice') or '').strip()}",
        ]
        definition = "\n".join(line for line in pieces if line.split("：", 1)[1])
        before = {item.get("name") for item in si.list_entities(project_root)}
        si.upsert_entity(project_root, name=name, type="character", definition=definition)
        if name not in before:
            created_characters += 1

    entity_names = {item.get("name") for item in si.list_entities(project_root)}
    for relation in relations if isinstance(relations, list) else []:
        if not isinstance(relation, dict):
            continue
        from_name = str(relation.get("from") or "").strip()
        to_name = str(relation.get("to") or "").strip()
        relation_type = str(relation.get("type") or "相关").strip()
        if not from_name or not to_name or from_name == to_name:
            continue
        if from_name not in entity_names or to_name not in entity_names:
            continue
        si.upsert_relation(
            project_root, from_name=from_name, to_name=to_name,
            type=relation_type, valid_from=1,
            source_ref="setup",
        )
        saved_relations += 1
    return {"characters": created_characters, "relations": saved_relations}


def make_handler(project_root: Path, demo_mode: bool):
    # LLM 任务函数保持原有调用签名，但每次调用都会从这个项目的设置读取配置。
    llm_client.configure(project_root)

    class Handler(BaseHTTPRequestHandler):
        server_version = "StoryOSLite/0.1"

        # ---- 工具 ----
        def _json(self, data, status=200):
            payload = json.dumps(data, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def _error(self, message, status=400):
            self._json({"error": message}, status=status)

        def _read_body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            if not length:
                return {}
            try:
                return json.loads(self.rfile.read(length).decode("utf-8"))
            except json.JSONDecodeError:
                raise ps.ProjectError("请求体不是合法 JSON")

        def log_message(self, fmt, *args):  # 保持安静
            pass

        # ---- 静态文件 ----
        def _static(self, path: str):
            name = {"": "index.html", "/": "index.html"}.get(path, path.lstrip("/"))
            target = (WEB_DIR / name).resolve()
            if not str(target).startswith(str(WEB_DIR.resolve())) or not target.is_file():
                self._error("not found", 404)
                return
            ctype = {".html": "text/html", ".js": "text/javascript",
                     ".css": "text/css"}.get(target.suffix, "text/plain")
            payload = target.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", f"{ctype}; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        # ---- 路由 ----
        def do_GET(self):
            url = urlparse(self.path)
            try:
                if url.path == "/api/state":
                    project = ps.open_project(project_root)
                    chapters = ps.list_chapters(project_root)
                    entities = si.list_entities(project_root)
                    self._json({
                        "project": project,
                        "chapters": chapters,
                        "entities": entities,
                        "relations": si.list_relations(project_root),
                        "setup": _setup_payload(project_root, project),
                        "demo_mode": not llm_client.configured(),
                    })
                elif url.path == "/api/templates":
                    self._json({"templates": templates.list_templates()})
                elif url.path == "/api/settings":
                    data = settings.public(project_root)
                    data["demo_mode"] = not llm_client.configured()
                    self._json(data)
                elif url.path == "/api/health":
                    self._json(health.check(project_root))
                elif url.path == "/api/summary":
                    chapter_id = parse_qs(url.query).get("id", [""])[0]
                    summary = summaries.get(project_root, chapter_id) if chapter_id else None
                    self._json(summary or {
                        "chapter_id": chapter_id, "summary": "",
                        "key_events": [], "open_threads": [], "demo": False,
                    })
                elif url.path == "/api/chapter":
                    chapter_id = parse_qs(url.query).get("id", [""])[0]
                    self._json(ps.read_chapter(project_root, chapter_id))
                elif url.path == "/api/graph":
                    q = parse_qs(url.query)
                    chapter_no = int(q.get("chapter", ["1"])[0])
                    focus = q.get("focus", [None])[0] or None
                    hops = int(q.get("hops", ["2"])[0])
                    types_raw = q.get("types", [""])[0]
                    types = {value for value in types_raw.split(",") if value}
                    self._json(si.graph(project_root, chapter_no=chapter_no,
                                        focus=focus, hops=hops, types=types))
                elif url.path == "/api/threads":
                    chapter_no = int(parse_qs(url.query).get("chapter", ["1"])[0])
                    self._json({"threads": si.thread_tracker(
                        project_root, chapter_no=chapter_no)})
                elif url.path == "/api/search":
                    q = parse_qs(url.query).get("q", [""])[0]
                    self._json({"query": q, "hits": si.search(project_root, q)})
                elif url.path == "/api/cards":
                    q = parse_qs(url.query)
                    self._json({"cards": cards_mod.list_cards(
                        project_root, q.get("chapter", [None])[0])})
                elif url.path == "/api/snapshots":
                    self._json({"snapshots": commits.list_snapshots(project_root)})
                elif url.path == "/api/facts":
                    self._json({"facts": si.list_facts(project_root)})
                else:
                    self._static(url.path)
            except ps.ProjectError as e:
                self._error(str(e), 404)
            except settings.SettingsError as e:
                self._error(str(e), 500)

        def do_POST(self):
            try:
                body = self._read_body()
                if self.path == "/api/settings":
                    saved = settings.save(
                        project_root,
                        base_url=body.get("base_url"),
                        model=body.get("model"),
                        api_key=body.get("api_key"),
                        clear_api_key=bool(body.get("clear_api_key")),
                    )
                    data = settings.public(project_root)
                    data["demo_mode"] = not bool(saved["api_key"])
                    self._json(data)
                elif self.path == "/api/setup":
                    template_id = str(body.get("template_id") or "light-novel").strip()
                    if not templates.has_template(template_id):
                        self._error(f"未知故事模板: {template_id}")
                        return
                    status = str(body.get("status") or "in_progress").strip()
                    current_step = int(body.get("current_step") or 1)
                    draft = body.get("draft") or {}
                    project = ps.save_setup(
                        project_root, draft=draft, status=status,
                        template_id=template_id, current_step=current_step,
                        title=body.get("project_title"),
                    )
                    materialized = {"characters": 0, "relations": 0}
                    if status == "completed":
                        materialized = _materialize_setup(project_root, project["setup"]["draft"])
                    self._json({
                        "project": project,
                        "setup": _setup_payload(project_root, project),
                        "materialized": materialized,
                    })
                elif self.path == "/api/settings/test":
                    config = settings.resolve(project_root, body)
                    self._json(llm_client.test_connection(config))
                elif self.path == "/api/graph/ask":
                    self._json(graph_assistant.answer_question(
                        project_root,
                        chapter_no=int(body.get("chapter_no", 1)),
                        question=body.get("question", "")))
                elif self.path == "/api/summary":
                    self._json(summaries.generate(
                        project_root, chapter_id=body["chapter_id"]))
                elif self.path == "/api/chapter/new":
                    ch = ps.create_chapter(project_root,
                                           title=body.get("title") or "未命名章节",
                                           pov=body.get("pov", ""),
                                           objective=body.get("objective", ""),
                                           forbidden=body.get("forbidden", ""))
                    self._json(ch)
                elif self.path == "/api/chapter/save":
                    ch = ps.save_chapter(
                        project_root, body["id"],
                        title=body.get("title", ""), pov=body.get("pov", ""),
                        status=body.get("status", "draft"), body=body.get("body", ""),
                        objective=body.get("objective", ""),
                        forbidden=body.get("forbidden", ""))
                    self._json(ch)
                elif self.path == "/api/canon/entity":
                    ent = si.add_entity(
                        project_root, name=body["name"],
                        type=body.get("type", "character"),
                        definition=body.get("definition", ""),
                        aliases=body.get("aliases") or [])
                    self._json(ent)
                elif self.path == "/api/canon/relation":
                    rel = si.add_relation(
                        project_root, from_name=body["from"], to_name=body["to"],
                        type=body.get("type", "相关"),
                        valid_from=int(body.get("valid_from", 1)),
                        valid_to=body.get("valid_to"),
                        source_ref=body.get("source_ref", ""))
                    self._json(rel)
                elif self.path == "/api/canon/fact":
                    fact = si.add_fact(
                        project_root, subject=body["subject"],
                        predicate=body["predicate"], object=body["object"],
                        valid_from=int(body.get("valid_from", 1)),
                        valid_to=body.get("valid_to"),
                        source_ref=body.get("source_ref", ""),
                        status=body.get("status", "proposed"),
                        known_by=body.get("known_by"),
                        learned_at=body.get("learned_at"))
                    self._json(fact)
                elif self.path == "/api/graph/extract":
                    self._json(graph_assistant.extract_candidates(
                        project_root, chapter_id=body["chapter_id"]))
                elif self.path == "/api/cards":
                    result = cards_mod.generate_cards(
                        project_root, chapter_id=body["chapter_id"],
                        pov=body.get("pov", ""), objective=body.get("objective", ""),
                        forbidden=body.get("forbidden") or [],
                        count=int(body.get("count", 3)))
                    self._json(result)
                elif self.path == "/api/cards/action":
                    self._json(cards_mod.card_action(
                        project_root, card_id=body["card_id"], action=body["action"]))
                elif self.path == "/api/draft":
                    self._json(cards_mod.draft_scene(project_root, card_id=body["card_id"]))
                elif self.path == "/api/audit":
                    self._json(auditor.audit(project_root, chapter_id=body["chapter_id"]))
                elif self.path == "/api/audit/dismiss":
                    self._json(auditor.dismiss(
                        project_root, rule_key=body["rule_key"],
                        scope=body["scope"],
                        chapter_id=body.get("chapter_id", "")))
                elif self.path == "/api/commit":
                    report = None
                    latest = project_root / "audits" / "latest.json"
                    if latest.exists():
                        report = json.loads(latest.read_text(encoding="utf-8"))
                    self._json(commits.commit(
                        project_root, chapter_id=body["chapter_id"],
                        audit_report=report))
                elif self.path == "/api/rollback":
                    self._json(commits.rollback(project_root, snapshot_id=body["snapshot_id"]))
                elif self.path == "/api/export":
                    self._json(commits.export_zip(project_root))
                else:
                    self._error("not found", 404)
            except ps.ProjectError as e:
                self._error(str(e))
            except (settings.SettingsError, llm_client.LLMError) as e:
                self._error(str(e))
            except KeyError as e:
                self._error(f"缺少字段: {e}")

    return Handler


def main():
    parser = argparse.ArgumentParser(description="StoryOS Lite 本地服务")
    parser.add_argument("--project", required=True, help="小说项目目录, 不存在则创建")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()

    root = Path(args.project).expanduser().resolve()
    ps.create_project(root)

    llm_client.configure(root)
    demo_mode = not llm_client.configured()
    handler = make_handler(root, demo_mode)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    print(f"StoryOS Lite 已启动: http://127.0.0.1:{args.port}  项目: {root}")
    if demo_mode:
        print("未配置 STORYOS_API_KEY, 当前为演示模式 (AI 功能不可用)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
