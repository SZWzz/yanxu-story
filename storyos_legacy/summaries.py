"""章节摘要与伏笔线索的轻量存储。"""
from __future__ import annotations

import re
import time
from pathlib import Path

from . import llm_client
from .project_store import ProjectError, _atomic_write_json, _read_json, read_chapter


def _summary_path(root: Path, chapter_id: str) -> Path:
    return root / "summaries" / f"{chapter_id}.json"


def _local_summary(body: str) -> dict:
    text = " ".join((body or "").split())
    if not text:
        return {"summary": "本章暂无正文。", "key_events": [], "open_threads": []}
    sentences = [part.strip() for part in re.split(r"(?<=[。！？!?])", text) if part.strip()]
    summary = "".join(sentences[:3])[:240]
    return {
        "summary": summary,
        "key_events": [sentence[:100] for sentence in sentences[:3]],
        "open_threads": [],
    }


def get(root, chapter_id: str) -> dict | None:
    path = _summary_path(Path(root), chapter_id)
    if not path.exists():
        return None
    return _read_json(path)


def generate(root, *, chapter_id: str) -> dict:
    root = Path(root)
    chapter = read_chapter(root, chapter_id)
    fallback = False
    error = ""
    if not llm_client.configured():
        data = _local_summary(chapter["body"])
        demo = True
    else:
        system = (
            "你是小说章节摘要助手。只输出合法 JSON 对象，必须包含 summary、key_events、open_threads。"
            "summary 是 1 到 3 句中文概括，key_events 是不超过 5 条关键事件，"
            "open_threads 是本章尚未解决的伏笔或问题，不要添加正文中不存在的信息。"
        )
        user = (
            f"章节：{chapter_id}\n标题：{chapter['title']}\nPOV：{chapter['pov']}\n"
            f"正文：\n{chapter['body'][:8000]}"
        )
        try:
            result = llm_client.run_task(
                "summary", system, user, llm_client.validate_summary)
            if result["ok"]:
                data = result["data"]
                demo = False
            else:
                data = _local_summary(chapter["body"])
                demo, fallback, error = False, True, result.get("error", "模型输出未通过校验")
        except llm_client.LLMError as exc:
            data = _local_summary(chapter["body"])
            demo, fallback, error = False, True, str(exc)

    record = {
        "chapter_id": chapter_id,
        "summary": data["summary"],
        "key_events": data.get("key_events", []),
        "open_threads": data.get("open_threads", []),
        "demo": demo,
        "fallback": fallback,
        "error": error,
        "created_at": int(time.time()),
    }
    _atomic_write_json(_summary_path(root, chapter_id), record)
    return record
