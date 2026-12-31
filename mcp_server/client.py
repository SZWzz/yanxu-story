"""
HTTP client for the StoryIDE API.

Provides a clean interface to all StoryIDE API endpoints
with proper error handling, retries, and timeout management.
"""

import http.client
import json
import time
import urllib.request
import urllib.error
import urllib.parse
from typing import Any, Optional
from dataclasses import dataclass

from .config import MCPConfig


@dataclass
class APIResponse:
    """Represents an API response."""
    success: bool
    data: Any
    error: Optional[str] = None
    status_code: int = 200
    outcome_unknown: bool = False


class StoryIDEClient:
    """
    HTTP client for the StoryIDE API.
    
    Uses only stdlib (urllib) for minimal dependencies.
    Handles authentication, retries, and error formatting.
    """
    
    def __init__(self, config: MCPConfig) -> None:
        """
        Initialize the client.
        
        Args:
            config: MCP configuration object
        """
        self.config = config
        self.base_url = config.base_url
        self.headers = config.headers
        self.timeout = config.timeout
        # Set temporarily by MCPServer for each project-scoped call. Keeping
        # this on the client lets legacy document methods share one isolation
        # boundary without changing every public method signature.
        self.active_project_id: str | None = None
    
    def _request(
        self,
        method: str,
        endpoint: str,
        params: Optional[dict[str, str]] = None,
        data: Optional[dict[str, Any]] = None,
        project_id: str | None = None,
    ) -> APIResponse:
        """
        Make an HTTP request to the API.
        
        Args:
            method: HTTP method (GET, POST, DELETE, etc.)
            endpoint: API endpoint (e.g., "/api/notes")
            params: Query parameters
            data: JSON body data
            
        Returns:
            APIResponse with success status and data/error
        """
        # All project APIs receive the active context unless a method passed
        # an explicit project ID. Health and server metadata stay global.
        request_params = dict(params or {})
        selected_project_id = project_id or self.active_project_id
        if selected_project_id and endpoint.startswith("/api/"):
            request_params.setdefault("project_id", selected_project_id)

        # Build URL with query parameters
        url = f"{self.base_url}{endpoint}"
        if request_params:
            query_string = urllib.parse.urlencode(request_params)
            url = f"{url}?{query_string}"
        
        # Prepare request body
        body = None
        if data is not None:
            body = json.dumps(data).encode("utf-8")
        
        # Create request
        request = urllib.request.Request(
            url,
            data=body,
            headers=self.headers,
            method=method,
        )
        
        # The preview is the only read sent as POST. A lost response from a
        # mutation may mean it already committed, especially on PATCH append.
        read_only = method == "GET" or (method == "POST" and endpoint == "/api/story/context/preview")

        def lost_response(detail: str, status: int = 0) -> APIResponse:
            if not read_only:
                detail = f"outcome_unknown: {detail}. Check project state before retrying."
            return APIResponse(False, None, error=detail, status_code=status, outcome_unknown=not read_only)

        last_error = None
        for attempt in range(self.config.max_retries):
            try:
                with urllib.request.urlopen(request, timeout=self.timeout) as response:
                    try:
                        response_data = response.read().decode("utf-8")
                        payload = json.loads(response_data) if response_data else None
                    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                        return lost_response(f"Invalid JSON response: {exc}", response.status)
                    return APIResponse(
                        success=True,
                        data=payload,
                        status_code=response.status,
                    )
            except urllib.error.HTTPError as e:
                # HTTP error (4xx, 5xx) - don't retry, return immediately
                error_body = ""
                try:
                    error_body = e.read().decode("utf-8")
                    error_detail = json.loads(error_body).get("detail", error_body)
                except Exception:
                    error_detail = error_body or str(e)
                
                return APIResponse(
                    success=False,
                    data=None,
                    error=f"HTTP {e.code}: {error_detail}",
                    status_code=e.code,
                )
            except (OSError, http.client.HTTPException) as exc:
                reason = exc.reason if isinstance(exc, urllib.error.URLError) else exc
                last_error = (
                    f"Request timed out after {self.timeout}s"
                    if isinstance(reason, TimeoutError)
                    else f"Connection error: {reason}"
                )
                if not read_only:
                    return lost_response(last_error)
                if attempt < self.config.max_retries - 1:
                    time.sleep(2 ** attempt * 0.1)  # 0.1s, 0.2s, 0.4s...
        
        # All retries exhausted
        return APIResponse(
            success=False,
            data=None,
            error=last_error or "Unknown error after retries",
            status_code=0,
        )
    
    # =========================================================================
    # Workspace Documents API
    # =========================================================================
    
    def list_notes(
        self,
        limit: int | None = None,
        offset: int = 0
    ) -> APIResponse:
        """
        List all workspace documents with metadata.
        
        Args:
            limit: Maximum number of documents to return (None = no limit)
            offset: Number of documents to skip (default: 0)
        
        Returns:
            APIResponse with notes and folders data
        """
        params: dict[str, str] = {}
        if limit is not None:
            params["limit"] = str(limit)
            params["offset"] = str(offset)
        return self._request("GET", "/api/notes", params=params if params else None)
    
    def get_note(self, path: str) -> APIResponse:
        """
        Get a specific document's content.

        Args:
            path: Document path (e.g., "chapters/opening.md")

        Returns:
            APIResponse with document content and metadata
        """
        # /api/notes/{path} defaults to include_backlinks=True server-side,
        # which scans every document in the workspace. The MCP get_note tool only
        # surfaces content + metadata, so we skip the backlinks computation.
        # Backlinks are still available via the dedicated get_backlinks method.
        encoded_path = urllib.parse.quote(path, safe="")
        return self._request(
            "GET",
            f"/api/notes/{encoded_path}",
            params={"include_backlinks": "false"},
        )
    
    def create_note(self, path: str, content: str) -> APIResponse:
        """
        Create or update a document.
        
        Args:
            path: Document path
            content: Markdown content
            
        Returns:
            APIResponse with creation result
        """
        encoded_path = urllib.parse.quote(path, safe="")
        return self._request("POST", f"/api/notes/{encoded_path}", data={"content": content})
    
    def delete_note(self, path: str) -> APIResponse:
        """
        Delete a document.
        
        Args:
            path: Document path
            
        Returns:
            APIResponse with deletion result
        """
        encoded_path = urllib.parse.quote(path, safe="")
        return self._request("DELETE", f"/api/notes/{encoded_path}")
    
    def append_to_note(self, path: str, content: str, add_timestamp: bool = False) -> APIResponse:
        """
        Append content to an existing document.
        
        Args:
            path: Document path
            content: Content to append
            add_timestamp: Whether to add a timestamp header
            
        Returns:
            APIResponse with append result
        """
        encoded_path = urllib.parse.quote(path, safe="")
        return self._request(
            "PATCH",
            f"/api/notes/{encoded_path}",
            data={"content": content, "add_timestamp": add_timestamp}
        )
    
    def move_note(self, old_path: str, new_path: str) -> APIResponse:
        """
        Move or rename a document.
        
        Args:
            old_path: Current document path
            new_path: New document path
            
        Returns:
            APIResponse with move result
        """
        return self._request(
            "POST",
            "/api/notes/move",
            data={"oldPath": old_path, "newPath": new_path}
        )
    
    def create_note_from_template(
        self,
        template_name: str,
        note_path: str,
    ) -> APIResponse:
        """
        Create a document from a template.

        Built-in placeholders ({{title}}, {{date}}, {{datetime}},
        {{folder}}, {{date:FMT}}, etc.) are substituted server-side
        by apply_template_placeholders. There is no per-call variable
        injection; use update_note after creation for custom content.

        Args:
            template_name: Name of the template
            note_path: Path for the new document

        Returns:
            APIResponse with creation result
        """
        # The /api/templates/create-note endpoint reads `templateName` and `notePath`.
        data = {
            "templateName": template_name,
            "notePath": note_path,
        }
        return self._request("POST", "/api/templates/create-note", data=data)
    
    # =========================================================================
    # Search API
    # =========================================================================
    
    def search(
        self,
        query: str,
        limit: int | None = None,
        offset: int = 0
    ) -> APIResponse:
        """
        Search documents by query.
        
        Args:
            query: Search query string
            limit: Maximum number of results to return (None = no limit)
            offset: Number of results to skip (default: 0)
            
        Returns:
            APIResponse with search results
        """
        params: dict[str, str] = {"q": query}
        if limit is not None:
            params["limit"] = str(limit)
            params["offset"] = str(offset)
        return self._request("GET", "/api/search", params=params)
    
    # =========================================================================
    # Tags API
    # =========================================================================
    
    def list_tags(self) -> APIResponse:
        """
        List all tags with document counts.
        
        Returns:
            APIResponse with tags data
        """
        return self._request("GET", "/api/tags")
    
    def get_notes_by_tag(
        self,
        tag: str,
        limit: int | None = None,
        offset: int = 0
    ) -> APIResponse:
        """
        Get documents with a specific tag.
        
        Args:
            tag: Tag name
            limit: Maximum number of documents to return (None = no limit)
            offset: Number of documents to skip (default: 0)
            
        Returns:
            APIResponse with matching notes
        """
        encoded_tag = urllib.parse.quote(tag, safe="")
        params: dict[str, str] = {}
        if limit is not None:
            params["limit"] = str(limit)
            params["offset"] = str(offset)
        return self._request(
            "GET",
            f"/api/tags/{encoded_tag}",
            params=params if params else None
        )
    
    # =========================================================================
    # Folders API
    # =========================================================================
    
    def create_folder(self, path: str) -> APIResponse:
        """
        Create a new folder.
        
        Args:
            path: Folder path
            
        Returns:
            APIResponse with creation result
        """
        return self._request("POST", "/api/folders", data={"path": path})
    
    # =========================================================================
    # Graph API
    # =========================================================================
    
    def get_graph(self) -> APIResponse:
        """
        Get document relationship graph data.

        Returns:
            APIResponse with graph nodes and links
        """
        return self._request("GET", "/api/graph")

    def get_backlinks(self, path: str) -> APIResponse:
        """
        Get backlinks (reverse links) for a specific document.

        Args:
            path: Document path (e.g., "chapters/opening.md")

        Returns:
            APIResponse with document info and backlinks
        """
        encoded_path = urllib.parse.quote(path, safe="")
        return self._request("GET", f"/api/notes/{encoded_path}", params={"include_backlinks": "true"})

    # =========================================================================
    # Story knowledge API
    # =========================================================================

    def search_story(
        self,
        query: str,
        limit: int = 50,
        project_id: str | None = None,
    ) -> APIResponse:
        """Search confirmed story objects inside one project."""
        return self._request(
            "GET",
            "/api/story/search",
            params={"q": query, "limit": str(limit)},
            project_id=project_id,
        )

    def get_unified_graph(
        self,
        view: str = "unified",
        query: str = "",
        tag: str = "",
        root: str = "",
        depth: int = 1,
        limit: int = 500,
        project_id: str | None = None,
    ) -> APIResponse:
        """Read the project-scoped document/story knowledge graph."""
        params: dict[str, str] = {
            "view": view,
            "depth": str(depth),
            "limit": str(limit),
        }
        if query:
            params["q"] = query
        if tag:
            params["tag"] = tag
        if root:
            params["root"] = root
        return self._request(
            "GET",
            "/api/graph",
            params=params,
            project_id=project_id,
        )

    def preview_story_context(
        self,
        scene: str,
        chapter_id: str | None = None,
        query: str = "",
        tag_filters: list[str] | None = None,
        source_ids: list[str] | None = None,
        max_chars: int = 12000,
        scope: str = "pov",
        project_id: str | None = None,
    ) -> APIResponse:
        """Build a reviewable, bounded context bundle without model calls."""
        data: dict[str, Any] = {
            "scene": scene,
            "query": query,
            "tag_filters": tag_filters or [],
            "source_ids": source_ids or [],
            "max_chars": max_chars,
            "scope": scope,
        }
        if chapter_id:
            data["chapter_id"] = chapter_id
        return self._request(
            "POST",
            "/api/story/context/preview",
            data=data,
            project_id=project_id,
        )
    
    # =========================================================================
    # Templates API
    # =========================================================================
    
    def list_templates(self) -> APIResponse:
        """
        List available document templates.
        
        Returns:
            APIResponse with templates list
        """
        return self._request("GET", "/api/templates")
    
    def get_template(self, name: str) -> APIResponse:
        """
        Get a specific template's content.
        
        Args:
            name: Template name
            
        Returns:
            APIResponse with template content
        """
        encoded_name = urllib.parse.quote(name, safe="")
        return self._request("GET", f"/api/templates/{encoded_name}")
    
    # =========================================================================
    # System API
    # =========================================================================
    
    def health_check(self) -> APIResponse:
        """
        Check if the StoryIDE server is healthy.
        
        Returns:
            APIResponse with health status
        """
        return self._request("GET", "/health")
    
    def get_config(self) -> APIResponse:
        """
        Get StoryIDE configuration.
        
        Returns:
            APIResponse with config data
        """
        return self._request("GET", "/api/config")


# Compatibility alias for integrations written before the 0.2.1 rebrand.
NoteDiscoveryClient = StoryIDEClient
