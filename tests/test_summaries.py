import json
import threading
import urllib.request

from http.server import ThreadingHTTPServer

from server import make_handler
from storyos_legacy import llm_client
from storyos_legacy import project_store as ps
from storyos_legacy import summaries


def test_demo_summary_is_local_and_persisted(tmp_path, monkeypatch):
    monkeypatch.delenv("STORYOS_API_KEY", raising=False)
    root = tmp_path / "novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜", pov="林昭")
    ps.save_chapter(root, "ch-001", title="雨夜", pov="林昭", status="draft",
                    body="林昭推开旧宅的门。顾宁从暗处走出来。")

    result = summaries.generate(root, chapter_id="ch-001")

    assert result["demo"] is True
    assert result["summary"]
    assert "林昭" in result["summary"]
    saved = summaries.get(root, "ch-001")
    assert saved["summary"] == result["summary"]


def test_summary_model_failure_falls_back_without_losing_summary(tmp_path, monkeypatch):
    monkeypatch.setenv("STORYOS_API_KEY", "sk-test")
    root = tmp_path / "novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜", pov="林昭")
    ps.save_chapter(root, "ch-001", title="雨夜", pov="林昭", status="draft",
                    body="林昭推开旧宅的门。顾宁从暗处走出来。")

    def fail(*args, **kwargs):
        raise llm_client.LLMError("服务不可用")

    monkeypatch.setattr(llm_client, "run_task", fail)
    result = summaries.generate(root, chapter_id="ch-001")

    assert result["demo"] is False
    assert result["fallback"] is True
    assert result["error"] == "服务不可用"
    assert result["summary"]


def test_summary_endpoint_returns_saved_summary(tmp_path, monkeypatch):
    monkeypatch.delenv("STORYOS_API_KEY", raising=False)
    root = tmp_path / "novel"
    ps.create_project(root)
    ps.create_chapter(root, title="雨夜", pov="林昭")
    ps.save_chapter(root, "ch-001", title="雨夜", pov="林昭", status="draft",
                    body="林昭推开旧宅的门。")
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(root, True))
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        request = urllib.request.Request(
            f"http://127.0.0.1:{httpd.server_port}/api/summary",
            data=json.dumps({"chapter_id": "ch-001"}).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(request) as response:
            result = json.loads(response.read().decode("utf-8"))
        assert result["summary"]

        with urllib.request.urlopen(
                f"http://127.0.0.1:{httpd.server_port}/api/summary?id=ch-001") as response:
            saved = json.loads(response.read().decode("utf-8"))
        assert saved["summary"] == result["summary"]
    finally:
        httpd.shutdown()
        thread.join(timeout=2)
