from mcp_server.config import MCPConfig
from mcp_server.server import MCPServer
from mcp_server.tools import PROJECT_SCOPED_TOOLS, TOOLS, get_tool_by_name


def test_project_scoped_mcp_tools_require_project_id_and_delete_confirmation():
    for name in PROJECT_SCOPED_TOOLS:
        tool = get_tool_by_name(name)
        assert tool is not None
        assert "project_id" in tool["inputSchema"]["required"]

    delete_tool = get_tool_by_name("delete_note")
    assert delete_tool is not None
    assert "confirm" in delete_tool["inputSchema"]["required"]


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
