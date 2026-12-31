import urllib.error

import pytest

from mcp_server.client import APIResponse, StoryIDEClient
from mcp_server.config import MCPConfig
from mcp_server.server import MCPServer
from mcp_server.tools import PROJECT_SCOPED_TOOLS, TOOLS, get_tool_by_name


def test_project_scoped_mcp_tools_require_project_id_and_delete_confirmation():
    assert PROJECT_SCOPED_TOOLS == {tool["name"] for tool in TOOLS} - {"health_check", "get_config"}
    for name in PROJECT_SCOPED_TOOLS:
        tool = get_tool_by_name(name)
        assert tool is not None
        assert "project_id" in tool["inputSchema"]["required"]

    delete_tool = get_tool_by_name("delete_note")
    assert delete_tool is not None
    assert "confirm" in delete_tool["inputSchema"]["required"]


@pytest.mark.parametrize("name", [tool["name"] for tool in TOOLS])
def test_each_api_failure_is_an_mcp_error_and_restores_the_project(monkeypatch, name):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))
    server.client.active_project_id = "previous"
    arguments = {
        "project_id": "alpha", "query": "chapter", "scene": "chapter_generation",
        "name": "chapter", "tag": "tag", "path": "chapter.md", "confirm": True,
        "old_path": "old.md", "new_path": "new.md", "content": "text",
        "template_name": "chapter", "note_path": "created.md",
    }

    def fail(*args, **kwargs):
        return APIResponse(False, None, "server rejected request", 409)

    monkeypatch.setattr(server.client, "_request", fail)
    result = server.handle_call_tool({"name": name, "arguments": arguments})
    assert "server rejected request" in result["content"][0]["text"]
    assert result.get("isError") is True
    assert server.client.active_project_id == "previous"


@pytest.mark.parametrize("project_id", [None, False, 123, "  "])
def test_non_string_or_blank_project_is_rejected_before_dispatch(monkeypatch, project_id):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))
    monkeypatch.setattr(server.client, "_request", lambda *a, **kw: pytest.fail("unexpected call"))
    result = server.handle_call_tool({"name": "list_notes", "arguments": {"project_id": project_id}})
    assert result["isError"] is True
    assert "project_id" in result["content"][0]["text"]


def test_mcp_does_not_infer_error_status_from_text(monkeypatch):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))
    monkeypatch.setattr(server, "_tool_list_notes", lambda args: "Error: a document title")
    result = server.handle_call_tool({"name": "list_notes", "arguments": {"project_id": "alpha"}})
    assert not result.get("isError")
    missing = server.handle_call_tool({"name": "search_notes", "arguments": {"project_id": "alpha"}})
    assert missing["isError"] is True


def test_undeclared_handler_cannot_bypass_tool_scope(monkeypatch):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))
    monkeypatch.setattr(server, "_tool_private", lambda args: pytest.fail("undeclared tool ran"), raising=False)
    result = server.handle_call_tool({"name": "private"})
    assert result["isError"] is True
    assert "Unknown tool" in result["content"][0]["text"]


@pytest.mark.parametrize(("name", "arguments"), [
    ("get_note", {"path": "../sibling.md"}),
    ("move_note", {"old_path": "a.md", "new_path": "/b.md"}),
    ("get_template", {"name": "C:/template.md"}),
    ("create_note_from_template", {"template_name": "chapter", "note_path": "book\x00.md"}),
    ("delete_note", {"path": "book.md", "confirm": 1}),
])
def test_rejected_paths_and_invalid_confirmation_never_reach_the_api(monkeypatch, name, arguments):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))
    monkeypatch.setattr(server.client, "_request", lambda *a, **kw: pytest.fail("unexpected call"))
    result = server.handle_call_tool({"name": name, "arguments": {"project_id": "alpha", **arguments}})
    assert result["isError"] is True
    assert server.client.active_project_id is None


@pytest.mark.parametrize("ready", [False, True])
def test_mcp_health_honors_a_degraded_http_200(monkeypatch, ready):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))
    response = APIResponse(True, {"status": "degraded", "ready": ready})
    monkeypatch.setattr(server.client, "health_check", lambda: response)
    result = server.handle_call_tool({"name": "health_check"})
    assert result.get("isError") is True
    assert "degraded" in result["content"][0]["text"]


@pytest.mark.parametrize("name", ["append_to_note", "create_note", "delete_note"])
@pytest.mark.parametrize("error", [TimeoutError(), urllib.error.URLError("connection lost")])
def test_mcp_does_not_replay_writes_after_losing_the_response(monkeypatch, name, error):
    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 3))
    calls = []

    def lost_response(request, **kwargs):
        calls.append(request.full_url)
        raise error

    monkeypatch.setattr("urllib.request.urlopen", lost_response)
    monkeypatch.setattr("time.sleep", lambda _: None)
    result = server.handle_call_tool({
        "name": name,
        "arguments": {"project_id": "alpha", "path": "chapter.md", "content": "text", "confirm": True},
    })
    assert len(calls) == 1
    assert "project_id=alpha" in calls[0]
    assert result["isError"] is True
    assert "outcome_unknown" in result["content"][0]["text"]
    assert server.client.active_project_id is None


@pytest.mark.parametrize("read", ["list_notes", "preview_story_context"])
def test_mcp_invalid_write_response_is_unknown_but_reads_can_retry(monkeypatch, read):
    from io import BytesIO

    client = StoryIDEClient(MCPConfig("http://localhost:8765", None, 1, 3))
    responses = iter([TimeoutError(), urllib.error.URLError("reset"), b'{"notes":[]}', b'{'])
    delays = []

    def urlopen(request, **kwargs):
        response = next(responses)
        if isinstance(response, Exception):
            raise response
        stream = BytesIO(response)
        stream.status = 200
        return stream

    monkeypatch.setattr("urllib.request.urlopen", urlopen)
    monkeypatch.setattr("time.sleep", delays.append)
    result = client.list_notes() if read == "list_notes" else client.preview_story_context("chapter_generation")
    assert result.data == {"notes": []}
    assert delays == [0.1, 0.2]
    write = client.append_to_note("chapter.md", "text")
    assert not write.success and write.outcome_unknown
    assert "outcome_unknown" in write.error


def test_mcp_server_keeps_project_context_on_document_and_story_tools():
    server = MCPServer(
        MCPConfig(
            base_url="http://localhost:8765",
            api_key=None,
            timeout=1,
            max_retries=1,
        )
    )

    class FakeClient:
        active_project_id = None

        def list_notes(self, **kwargs):
            assert self.active_project_id == "alpha"
            return type("Response", (), {"success": True, "data": {"notes": [], "folders": []}})()

        def search_story(self, query, limit=50, project_id=None):
            assert project_id == "alpha"
            return type("Response", (), {"success": True, "data": {"project_id": "alpha", "results": []}})()

    server.client = FakeClient()
    server._initialized = True
    result = server.handle_call_tool(
        {"name": "list_notes", "arguments": {"project_id": "alpha"}}
    )
    assert result.get("isError") is not True

    missing = server.handle_call_tool({"name": "list_notes", "arguments": {}})
    assert missing["isError"] is True
    assert "project_id" in missing["content"][0]["text"]

    denied = server.handle_call_tool(
        {
            "name": "delete_note",
            "arguments": {"project_id": "alpha", "path": "故事.md"},
        }
    )
    assert denied["isError"] is True
    assert "confirm" in denied["content"][0]["text"]


def test_delete_note_tool_describes_the_trash_rather_than_a_permanent_delete():
    """The endpoint moves a document to the project trash, so the tool may not say otherwise.

    An Agent decides how careful to be from this text. Telling it the write is
    irreversible is both false and, worse, a reason to be *less* careful.
    """
    description = get_tool_by_name("delete_note")["description"].lower()
    confirm = get_tool_by_name("delete_note")["inputSchema"]["properties"]["confirm"]["description"].lower()

    assert "permanent" not in description
    assert "cannot be undone" not in description
    assert "permanent" not in confirm
    assert "trash" in description


def test_mcp_display_identity_uses_yanxu_story_and_keeps_tool_contracts():
    health = get_tool_by_name("health_check")
    config = get_tool_by_name("get_config")
    assert health is not None and "Yanxu Story server" in health["description"]
    assert config is not None and "Yanxu Story server configuration" in config["description"]

    server = MCPServer(MCPConfig("http://localhost:8765", None, 1, 1))

    class FakeClient:
        def health_check(self):
            return type("Response", (), {"success": True, "data": None})()

        def get_config(self):
            return type("Response", (), {"success": True, "data": {"name": "Yanxu Story"}})()

    server.client = FakeClient()
    assert "Yanxu Story is healthy" in server._tool_health_check({})
    assert "Yanxu Story Server Configuration" in server._tool_get_config({})
