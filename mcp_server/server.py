"""
MCP Server implementation for StoryIDE.

Implements the Model Context Protocol (MCP) over stdio,
enabling AI assistants to interact with StoryIDE projects.

This implementation uses only Python stdlib for minimal dependencies.
"""

import json
import sys
import traceback
from typing import Any, Optional

from . import __version__
from .config import load_config, MCPConfig
from .client import StoryIDEClient
from .project_tools import ProjectTools, ToolError, response_data
from .tools import PROJECT_SCOPED_TOOLS, TOOLS, get_tool_names


# MCP Protocol version
MCP_VERSION = "2024-11-05"

# Server info: version comes from the package (resolved against the VERSION
# file at repo root, or importlib.metadata when pip-installed).
SERVER_INFO = {
    "name": "storyide-mcp",
    "version": __version__,
}


class MCPServer(ProjectTools):
    """
    MCP Server that bridges AI assistants with StoryIDE.
    
    Implements the MCP protocol over stdio (JSON-RPC 2.0).
    """
    
    def __init__(self, config: MCPConfig) -> None:
        """
        Initialize the MCP server.
        
        Args:
            config: MCP configuration
        """
        self.config = config
        self.client = StoryIDEClient(config)
        self._initialized = False
    
    def _log(self, message: str) -> None:
        """Log message to stderr (not stdout which is for MCP protocol)."""
        print(f"[storyide-mcp] {message}", file=sys.stderr)
    
    def _send_response(self, id: Any, result: Any = None, error: Optional[dict] = None) -> None:
        """
        Send a JSON-RPC response.
        
        Args:
            id: Request ID
            result: Result data (for success)
            error: Error object (for failure)
        """
        response: dict[str, Any] = {
            "jsonrpc": "2.0",
            "id": id,
        }
        
        if error is not None:
            response["error"] = error
        else:
            response["result"] = result
        
        # Write to stdout with newline
        print(json.dumps(response), flush=True)
    
    def _send_notification(self, method: str, params: Optional[dict] = None) -> None:
        """
        Send a JSON-RPC notification (no response expected).
        
        Args:
            method: Notification method
            params: Optional parameters
        """
        notification: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
        }
        if params is not None:
            notification["params"] = params
        
        print(json.dumps(notification), flush=True)
    
    def _error(self, code: int, message: str, data: Any = None) -> dict:
        """Create a JSON-RPC error object."""
        error = {"code": code, "message": message}
        if data is not None:
            error["data"] = data
        return error
    
    # =========================================================================
    # MCP Protocol Handlers
    # =========================================================================
    
    def handle_initialize(self, params: dict) -> dict:
        """Handle initialize request."""
        self._initialized = True
        self._log(f"Initialized with client: {params.get('clientInfo', {}).get('name', 'unknown')}")
        
        return {
            "protocolVersion": MCP_VERSION,
            "serverInfo": SERVER_INFO,
            "capabilities": {
                "tools": {},  # We support tools
            },
        }
    
    def handle_initialized(self, params: dict) -> None:
        """Handle initialized notification."""
        self._log(f"Connected to Yanxu Story at {self.config.base_url}")
    
    def handle_list_tools(self, params: dict) -> dict:
        """Handle tools/list request."""
        return {"tools": TOOLS}
    
    @staticmethod
    def _tool_result(text: str, *, error: bool = False) -> dict:
        response = {"content": [{"type": "text", "text": text}]}
        if error:
            response["isError"] = True
        return response

    def handle_call_tool(self, params: dict) -> dict:
        """Dispatch a declared tool, binding its project only for this call."""
        name = params.get("name", "")
        arguments = params.get("arguments", {})
        self._log(f"Calling tool: {name}")
        names = get_tool_names()
        handler = getattr(self, f"_tool_{name}", None) if name in names else None
        if handler is None:
            return self._tool_result(
                f"Unknown tool: {name}. Available tools: {', '.join(names)}", error=True
            )
        if arguments is None:
            arguments = {}
        if not isinstance(arguments, dict):
            return self._tool_result("Error: arguments must be an object.", error=True)

        project_scoped = name in PROJECT_SCOPED_TOOLS
        previous_project_id = getattr(self.client, "active_project_id", None)
        if project_scoped:
            project_id = arguments.get("project_id")
            if not isinstance(project_id, str) or not project_id.strip():
                return self._tool_result(
                    f"Error: project_id is required for project-scoped tool '{name}'.", error=True
                )
            self.client.active_project_id = project_id.strip()

        try:
            return self._tool_result(handler(arguments))
        except ToolError as exc:
            return self._tool_result(str(exc), error=True)
        except Exception as exc:
            self._log(f"Tool error: {exc}")
            return self._tool_result(f"Error executing {name}: {exc}", error=True)
        finally:
            if project_scoped:
                self.client.active_project_id = previous_project_id

    def _tool_health_check(self, args: dict) -> str:
        """The health endpoint can be reachable but report degraded readiness."""
        data = response_data(self.client.health_check(), "❌ Yanxu Story is not reachable")
        if isinstance(data, dict):
            status = data.get("status", "healthy")
            if status != "healthy" or data.get("ready") is False or data.get("alive") is False:
                raise ToolError(f"❌ Yanxu Story is degraded at {self.config.base_url}")
        return f"✅ Yanxu Story is healthy at {self.config.base_url}"

    def _tool_get_config(self, args: dict) -> str:
        """Get Yanxu Story server configuration."""
        data = response_data(self.client.get_config(), "Failed to get config") or {}
        if not data:
            return "Server returned empty configuration."

        output = ["Yanxu Story Server Configuration:\n"]
        for key in sorted(data.keys()):
            value = data[key]
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False)
            output.append(f"  {key}: {value}")

        return "\n".join(output)
    
    # =========================================================================
    # Main Loop
    # =========================================================================
    
    def handle_request(self, request: dict) -> None:
        """
        Handle a single JSON-RPC request.
        
        Args:
            request: Parsed JSON-RPC request
        """
        request_id = request.get("id")
        method = request.get("method", "")
        params = request.get("params", {})
        
        try:
            # Route to handler
            if method == "initialize":
                result = self.handle_initialize(params)
                self._send_response(request_id, result)
            
            elif method == "notifications/initialized":
                self.handle_initialized(params)
                # Notifications don't get responses
            
            elif method == "tools/list":
                if not self._initialized:
                    self._send_response(
                        request_id,
                        error=self._error(-32002, "Server not initialized")
                    )
                    return
                result = self.handle_list_tools(params)
                self._send_response(request_id, result)
            
            elif method == "tools/call":
                if not self._initialized:
                    self._send_response(
                        request_id,
                        error=self._error(-32002, "Server not initialized")
                    )
                    return
                result = self.handle_call_tool(params)
                self._send_response(request_id, result)
            
            elif method == "ping":
                self._send_response(request_id, {})
            
            else:
                # Unknown method
                if request_id is not None:
                    self._send_response(
                        request_id,
                        error=self._error(-32601, f"Method not found: {method}")
                    )
        
        except Exception as e:
            self._log(f"Error handling {method}: {e}")
            traceback.print_exc(file=sys.stderr)
            if request_id is not None:
                self._send_response(
                    request_id,
                    error=self._error(-32603, f"Internal error: {str(e)}")
                )
    
    def run(self) -> None:
        """
        Run the MCP server, reading requests from stdin.
        
        This is the main event loop that processes JSON-RPC messages.
        """
        self._log("Starting MCP server...")
        self._log(f"Yanxu Story URL: {self.config.base_url}")
        
        for line in sys.stdin:
            line = line.strip()
            if not line:
                continue
            
            try:
                request = json.loads(line)
                self.handle_request(request)
            except json.JSONDecodeError as e:
                self._log(f"Invalid JSON: {e}")
                # Send parse error
                self._send_response(
                    None,
                    error=self._error(-32700, f"Parse error: {str(e)}")
                )
        
        self._log("Server shutting down")


def main() -> None:
    """
    Main entry point for the MCP server.
    
    Loads configuration from environment variables and starts the server.
    """
    try:
        config = load_config()
    except ValueError as e:
        print(f"Configuration error: {e}", file=sys.stderr)
        sys.exit(1)
    
    server = MCPServer(config)
    
    try:
        server.run()
    except KeyboardInterrupt:
        print("\n[storyide-mcp] Interrupted", file=sys.stderr)
        sys.exit(0)
    except Exception as e:
        print(f"[storyide-mcp] Fatal error: {e}", file=sys.stderr)
        traceback.print_exc(file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
