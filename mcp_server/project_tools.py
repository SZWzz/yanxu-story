"""Project-scoped document and story handlers for the stdio MCP server."""

import json
import re
from typing import Any

from .client import APIResponse, StoryIDEClient


class ToolError(Exception):
    """An expected failure to return as an MCP tool error."""


def response_data(response: APIResponse, context: str = "Error") -> Any:
    if not response.success:
        raise ToolError(f"{context}: {response.error}")
    return response.data


def require_path(args: dict, key: str) -> str:
    path = args.get(key)
    if not isinstance(path, str) or not path:
        raise ToolError(f"Error: {key} is required")
    if ".." in path:
        raise ToolError(f"Error: {key} cannot contain '..'")
    if path.startswith(("/", "\\")) or (len(path) >= 2 and path[1] == ":"):
        raise ToolError(f"Error: {key} cannot be absolute")
    if "\x00" in path:
        raise ToolError(f"Error: {key} contains invalid characters")
    return path


class ProjectTools:
    """The server binds the selected project to this client for one invocation."""

    client: StoryIDEClient

    @staticmethod
    def _format_response(response: APIResponse) -> str:
        data = response_data(response)
        if data is None:
            return "Success (no data)"
        return json.dumps(data, indent=2, ensure_ascii=False)

    def _tool_search_notes(self, args: dict) -> str:
        """Search workspace documents by query."""
        query = args.get("query", "").strip()
        limit = args.get("limit")
        offset = args.get("offset", 0)

        if not query:
            raise ToolError("No search term provided. Please specify a query.")

        # Use server-side pagination if limit is specified
        data = response_data(self.client.search(query, limit=limit, offset=offset), "Search failed") or {}
        results = data.get("results", [])
        pagination = data.get("pagination")

        if not results:
            return f"No documents found matching '{query}'"

        # Build header with pagination info if available
        if pagination:
            total = pagination.get("total", len(results))
            output = [f"Found {total} result(s) for '{query}' (showing {len(results)}):\n"]
        else:
            output = [f"Found {len(results)} result(s) for '{query}':\n"]

        # Format search results
        for i, result in enumerate(results, 1):
            path = result.get("path", "unknown")
            matches = result.get("matches", [])
            output.append(f"{i}. **{path}**")

            # Show snippets with line numbers
            for match in matches[:2]:  # Limit to 2 snippets per note
                line_num = match.get("line_number", "?")
                context = match.get("context", "")
                # Strip HTML tags for cleaner AI output
                clean_context = re.sub(r'<[^>]+>', '', context)
                if clean_context:
                    output.append(f"   Line {line_num}: {clean_context[:150]}")
            output.append("")

        # Add pagination hint if there are more results
        if pagination and pagination.get("has_more"):
            output.append("... more results available (use limit and offset to paginate)")

        return "\n".join(output)

    def _tool_list_notes(self, args: dict) -> str:
        """List all workspace documents."""
        limit = args.get("limit")
        offset = args.get("offset", 0)

        # Use server-side pagination if limit is specified
        data = response_data(self.client.list_notes(limit=limit, offset=offset), "Failed to list documents") or {}
        notes = data.get("notes", [])
        folders = data.get("folders", [])
        pagination = data.get("pagination")

        # Build header with pagination info if available
        if pagination:
            total = pagination.get("total", len(notes))
            output = [f"Found {total} document(s) in {len(folders)} folder(s) (showing {len(notes)}):\n"]
        else:
            output = [f"Found {len(notes)} document(s) in {len(folders)} folder(s):\n"]

        # Group notes by folder
        notes_by_folder: dict[str, list] = {}
        for note in notes:
            path = note.get("path", "")
            folder = "/".join(path.split("/")[:-1]) or "(root)"
            notes_by_folder.setdefault(folder, []).append(note)

        for folder in sorted(notes_by_folder.keys()):
            output.append(f"📁 {folder}/")
            for note in notes_by_folder[folder]:
                name = note.get("name", "unknown")
                modified = note.get("modified", "")
                output.append(f"   📄 {name} (modified: {modified})")
            output.append("")

        # Add pagination hint if there are more results
        if pagination and pagination.get("has_more"):
            output.append("... more documents available (use limit and offset to paginate)")

        return "\n".join(output)

    def _tool_get_note(self, args: dict) -> str:
        """Get document content."""
        path = require_path(args, "path")

        data = response_data(self.client.get_note(path), "Failed to get document") or {}
        content = data.get("content", "")
        metadata = data.get("metadata", {})

        output = [f"# {path}\n"]
        if metadata:
            output.append(f"Modified: {metadata.get('modified', 'unknown')}")
            output.append(f"Size: {metadata.get('size', 0)} bytes\n")
        output.append("---\n")
        output.append(content)

        return "\n".join(output)

    def _tool_list_tags(self, args: dict) -> str:
        """List all tags."""
        data = response_data(self.client.list_tags(), "Failed to list tags") or {}
        tags = data.get("tags", {})

        if not tags:
            return "No tags found in any documents."

        output = [f"Found {len(tags)} tag(s):\n"]
        # tags is a dict: {"tag_name": count, ...}
        for name, count in sorted(tags.items(), key=lambda x: x[1], reverse=True):
            output.append(f"  #{name} ({count} note{'s' if count != 1 else ''})")

        return "\n".join(output)

    def _tool_get_notes_by_tag(self, args: dict) -> str:
        """Get documents with a specific tag."""
        tag = args.get("tag", "")
        limit = args.get("limit")
        offset = args.get("offset", 0)

        if not tag:
            raise ToolError("Error: tag is required")

        # Use server-side pagination if limit is specified
        data = response_data(self.client.get_notes_by_tag(tag, limit=limit, offset=offset), "Failed to get documents by tag") or {}
        notes = data.get("notes", [])
        count = data.get("count", len(notes))
        pagination = data.get("pagination")

        if not notes:
            return f"No documents found with tag '#{tag}'"

        # Build header with pagination info if available
        if pagination:
            output = [f"Documents with tag #{tag} ({count} total, showing {len(notes)}):\n"]
        else:
            output = [f"Documents with tag #{tag} ({count} total):\n"]

        for note in notes:
            path = note.get("path", "unknown")
            output.append(f"  📝 {path}")

        # Add pagination hint if there are more results
        if pagination and pagination.get("has_more"):
            output.append("\n... more documents available (use limit and offset to paginate)")

        return "\n".join(output)

    def _tool_get_graph(self, args: dict) -> str:
        """Get document relationship graph data."""
        data = response_data(self.client.get_graph(), "Failed to get graph") or {}
        nodes = data.get("nodes", [])
        edges = data.get("edges", [])

        output = [f"Document Graph: {len(nodes)} nodes, {len(edges)} connections\n"]

        # Find the most connected documents
        connection_count: dict[str, int] = {}
        for edge in edges:
            source = edge.get("source", "")
            target = edge.get("target", "")
            connection_count[source] = connection_count.get(source, 0) + 1
            connection_count[target] = connection_count.get(target, 0) + 1

        if connection_count:
            output.append("Most connected documents:")
            sorted_notes = sorted(connection_count.items(), key=lambda x: x[1], reverse=True)[:10]
            for note, count in sorted_notes:
                output.append(f"  {note}: {count} connections")

        return "\n".join(output)

    def _tool_get_backlinks(self, args: dict) -> str:
        """Get backlinks (reverse links) for a document."""
        path = require_path(args, "path")

        data = response_data(self.client.get_backlinks(path), "Failed to get backlinks") or {}
        backlinks = data.get("backlinks", [])
        note_path = data.get("path", path)

        if not backlinks:
            return f"No backlinks found for '{note_path}'. No other documents link to this document."

        output = [f"Backlinks for '{note_path}': {len(backlinks)} document(s) link to this document\n"]

        for bl in backlinks:
            bl_path = bl.get("path", "unknown")
            bl_name = bl.get("name", bl_path)
            references = bl.get("references", [])

            output.append(f"📄 {bl_name} ({bl_path})")
            for ref in references:
                line_num = ref.get("line_number", "?")
                context = ref.get("context", "")
                link_type = ref.get("type", "link")
                output.append(f"   Line {line_num} [{link_type}]: {context}")

        return "\n".join(output)

    def _tool_create_note(self, args: dict) -> str:
        """Create or update a document."""
        path = require_path(args, "path")
        content = args.get("content", "")

        if not content:
            raise ToolError("Error: content is required")

        response_data(self.client.create_note(path, content), "Failed to create document")

        return f"✅ Document created/updated: {path}"

    def _tool_delete_note(self, args: dict) -> str:
        """Delete a document."""
        if args.get("confirm") is not True:
            raise ToolError("Error: confirm must be true before deleting a document.")
        path = require_path(args, "path")

        response_data(self.client.delete_note(path), "Failed to delete document")

        return f"🗑️ Document deleted: {path}"

    def _tool_search_story(self, args: dict) -> str:
        """Search confirmed story objects in the selected project."""
        query = str(args.get("query", "")).strip()
        if not query:
            raise ToolError("Error: query is required")
        response = self.client.search_story(
            query,
            limit=args.get("limit", 50),
            project_id=str(args.get("project_id", "")).strip() or None,
        )
        return self._format_response(response)

    def _tool_get_unified_graph(self, args: dict) -> str:
        """Read the combined document/story graph for one project."""
        response = self.client.get_unified_graph(
            view=args.get("view", "unified"),
            query=str(args.get("query", "")).strip(),
            tag=str(args.get("tag", "")).strip(),
            root=str(args.get("root", "")).strip(),
            depth=args.get("depth", 1),
            limit=args.get("limit", 500),
            project_id=str(args.get("project_id", "")).strip() or None,
        )
        return self._format_response(response)

    def _tool_preview_story_context(self, args: dict) -> str:
        """Build a bounded context preview without changing project state."""
        scene = str(args.get("scene", "")).strip()
        if not scene:
            raise ToolError("Error: scene is required")
        response = self.client.preview_story_context(
            scene=scene,
            chapter_id=args.get("chapter_id"),
            query=str(args.get("query", "")).strip(),
            tag_filters=args.get("tag_filters") or [],
            source_ids=args.get("source_ids") or [],
            max_chars=args.get("max_chars", 12_000),
            scope=args.get("scope", "pov"),
            project_id=str(args.get("project_id", "")).strip() or None,
        )
        return self._format_response(response)

    def _tool_create_folder(self, args: dict) -> str:
        """Create a folder."""
        path = require_path(args, "path")

        response_data(self.client.create_folder(path), "Failed to create folder")

        return f"📁 Document folder created: {path}"

    def _tool_list_templates(self, args: dict) -> str:
        """List templates."""
        data = response_data(self.client.list_templates(), "Failed to list templates") or {}
        templates = data.get("templates", [])

        if not templates:
            return "No templates available."

        output = ["Available templates:\n"]
        for template in templates:
            name = template.get("name", "unknown")
            output.append(f"  📄 {name}")

        return "\n".join(output)

    def _tool_get_template(self, args: dict) -> str:
        """Get template content."""
        name = require_path(args, "name")

        data = response_data(self.client.get_template(name), "Failed to get template") or {}
        content = data.get("content", "")

        return f"Template: {name}\n---\n{content}"

    def _tool_append_to_note(self, args: dict) -> str:
        """Append content to an existing document."""
        path = require_path(args, "path")
        content = args.get("content", "")
        add_timestamp = args.get("add_timestamp", False)

        if not content:
            raise ToolError("Error: content is required")

        response_data(self.client.append_to_note(path, content, add_timestamp), "Failed to append to document")

        return f"✅ Content appended to document: {path}"

    def _tool_move_note(self, args: dict) -> str:
        """Move or rename a document."""
        old_path = require_path(args, "old_path")
        new_path = require_path(args, "new_path")

        response_data(self.client.move_note(old_path, new_path), "Failed to move document")

        return f"✅ Document moved: {old_path} → {new_path}"

    def _tool_get_recent_notes(self, args: dict) -> str:
        """Get recently modified documents."""
        days = args.get("days", 7)
        limit = args.get("limit", 10)

        # Get all notes
        data = response_data(self.client.list_notes(), "Failed to get documents") or {}
        notes = data.get("notes", [])

        if not notes:
            return "No documents found."

        # Filter by date
        from datetime import datetime, timedelta
        cutoff = datetime.now() - timedelta(days=days)

        recent_notes = []
        for note in notes:
            modified_str = note.get("modified", "")
            if modified_str:
                try:
                    # Parse ISO format datetime
                    modified = datetime.fromisoformat(modified_str.replace("Z", "+00:00"))
                    if modified.replace(tzinfo=None) >= cutoff:
                        recent_notes.append(note)
                except (ValueError, TypeError):
                    continue

        # Sort by modified date (most recent first) and limit
        recent_notes.sort(key=lambda x: x.get("modified", ""), reverse=True)
        recent_notes = recent_notes[:limit]

        if not recent_notes:
            return f"No documents modified in the last {days} day(s)."

        output = [f"📅 Documents modified in the last {days} day(s) (showing {len(recent_notes)}):\n"]
        for note in recent_notes:
            path = note.get("path", "unknown")
            modified = note.get("modified", "")[:10]  # Just the date part
            output.append(f"  📝 {path} (modified: {modified})")

        return "\n".join(output)

    def _tool_create_note_from_template(self, args: dict) -> str:
        """Create a document from a template."""
        template_name = args.get("template_name", "")
        if not template_name:
            raise ToolError("Error: template_name is required")
        note_path = require_path(args, "note_path")

        response_data(self.client.create_note_from_template(template_name, note_path), "Failed to create document from template")

        return f"✅ Document created from template '{template_name}': {note_path}"
