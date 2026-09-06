import json
import threading
import urllib.request

import pytest

from http.server import ThreadingHTTPServer

from server import make_handler
from storyos_legacy import llm_client
from storyos_legacy import project_store as ps
from storyos_legacy import story_index as si


def test_validate_extract_accepts_empty_and_valid_candidates():
    llm_client.validate_extract({"facts": [], "relations": [], "threads": []})
    llm_client.validate_extract({
        "facts": [{"subject": "顾宁", "predicate": "伤势", "object": "左臂",
                   "source_span": "她捂住了左臂", "confidence": 0.9}],
        "relations": [{"from": "林昭", "to": "顾宁", "type": "怀疑",
                        "source_span": "林昭盯着她", "confidence": 0.6}],
        "threads": [{"name": "红线", "type": "thread",
                      "source_span": "桌上的红线动了一下", "confidence": None}],
    })


@pytest.mark.parametrize("bad", [
    {"facts": "not-a-list", "relations": [], "threads": []},
    {"facts": [{"subject": "顾宁"}], "relations": [], "threads": []},
    {"facts": [{"subject": "顾宁", "predicate": "伤势", "object": "左臂",
                 "source_span": "x", "confidence": 1.2}],
     "relations": [], "threads": []},
])
def test_validate_extract_rejects_invalid_candidates(bad):
    with pytest.raises(ValueError):
        llm_client.validate_extract(bad)


def test_demo_extraction_does_not_change_canon(tmp_path):
    from storyos_legacy import graph_assistant

    root = tmp_path / "novel"
    ps.create_project(root, title="测试")
    ps.create_chapter(root, title="试探", pov="林昭")
    before = si.list_relations(root)

    result = graph_assistant.extract_candidates(root, chapter_id="ch-001")

    assert result["demo"] is True
    assert result["ok"] is True
    assert result["proposals"] == {"facts": [], "relations": [], "threads": []}
    assert si.list_relations(root) == before


def test_model_extraction_returns_candidates_without_writing_canon(tmp_path, monkeypatch):
    from storyos_legacy import graph_assistant

    root = tmp_path / "novel"
    ps.create_project(root, title="测试")
    ps.create_chapter(root, title="试探", pov="林昭")
    ps.save_chapter(root, "ch-001", title="试探", pov="林昭",
                    status="draft", body="林昭盯着顾宁，没有接过药碗。")
    proposal = {
        "facts": [],
        "relations": [{"from": "林昭", "to": "顾宁", "type": "怀疑",
                        "source_span": "林昭盯着顾宁", "confidence": 0.6}],
        "threads": [],
    }

    def fake_run_task(task, system, user, validate):
        assert task == "extract"
        validate(proposal)
        return {"ok": True, "data": proposal, "raw": "", "demo": False}

    monkeypatch.setattr(llm_client, "run_task", fake_run_task)
    before = si.list_relations(root)

    result = graph_assistant.extract_candidates(root, chapter_id="ch-001")

    assert result["ok"] is True
    assert result["proposals"] == proposal
    assert si.list_relations(root) == before


def test_model_extraction_failure_is_non_destructive(tmp_path, monkeypatch):
    from storyos_legacy import graph_assistant

    root = tmp_path / "novel"
    ps.create_project(root, title="测试")
    ps.create_chapter(root, title="试探", pov="林昭")

    def failed_run_task(*args, **kwargs):
        raise llm_client.LLMError("服务不可用")

    monkeypatch.setattr(llm_client, "run_task", failed_run_task)

    result = graph_assistant.extract_candidates(root, chapter_id="ch-001")

    assert result["ok"] is False
    assert result["demo"] is False
    assert result["error"]
    assert result["proposals"] == {"facts": [], "relations": [], "threads": []}


def test_extract_endpoint_returns_demo_preview(tmp_path):
    root = tmp_path / "novel"
    ps.create_project(root, title="测试")
    ps.create_chapter(root, title="试探", pov="林昭")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, True))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{httpd.server_port}/api/graph/extract",
            data=json.dumps({"chapter_id": "ch-001"}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request) as response:
            payload = json.loads(response.read().decode("utf-8"))
        assert payload["ok"] is True
        assert payload["demo"] is True
        assert set(payload["proposals"]) == {"facts", "relations", "threads"}
    finally:
        httpd.shutdown()
        thread.join(timeout=2)
