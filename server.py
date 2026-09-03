#!/usr/bin/env python3
"""StoryOS Lite 本地 HTTP 服务。

用法:
    python3 server.py --project /path/to/my-novel --port 8765

只用标准库 (http.server)。前端为 web/ 下的零框架单页应用。
"""
from __future__ import annotations

import argparse
import json
import os
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs

from storyos import project_store as ps
from storyos import story_index as si
from storyos import graph_assistant
from storyos import cards as cards_mod
from storyos import auditor, commits

WEB_DIR = Path(__file__).parent / "web"


def make_handler(project_root: Path, demo_mode: bool):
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
                    self._json({
                        "project": ps.open_project(project_root),
                        "chapters": ps.list_chapters(project_root),
                        "entities": si.list_entities(project_root),
                        "relations": si.list_relations(project_root),
                        "demo_mode": demo_mode,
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

        def do_POST(self):
            try:
                body = self._read_body()
                if self.path == "/api/chapter/new":
                    ch = ps.create_chapter(project_root,
                                           title=body.get("title") or "未命名章节",
                                           pov=body.get("pov", ""))
                    self._json(ch)
                elif self.path == "/api/chapter/save":
                    ch = ps.save_chapter(
                        project_root, body["id"],
                        title=body.get("title", ""), pov=body.get("pov", ""),
                        status=body.get("status", "draft"), body=body.get("body", ""))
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

    demo_mode = not os.environ.get("STORYOS_API_KEY")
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
