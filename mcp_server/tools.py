"""
MCP Tool definitions for Yanxu Story.

Defines all available tools, their schemas, and descriptions.
Following MCP specification for tool definitions.
"""

from typing import Any

# Tool definitions following MCP schema specification
TOOLS: list[dict[str, Any]] = [
    # =========================================================================
    # Document Search & Discovery
    # =========================================================================
    {
        "name": "search_notes",
        "description": "Search workspace documents using full-text search. Returns matching documents with snippets showing where the match was found. Use this to find story material, project documents, or phrases.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search query. Can be keywords, phrases, or natural language."
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of results to return. Useful for large vaults. If not specified, returns all matches."
                },
                "offset": {
                    "type": "integer",
                    "description": "Number of results to skip. Use with limit for pagination."
                }
            },
            "required": ["query"]
        }
    },
    {
        "name": "list_notes",
        "description": "List workspace documents with their metadata (title, path, last modified date, size). Use this to get an overview of the Yanxu Story writing workspace or browse its documents.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of documents to return. Useful for large workspaces. If not specified, returns all documents."
                },
                "offset": {
                    "type": "integer",
                    "description": "Number of documents to skip. Use with limit for pagination."
                }
            },
            "required": []
        }
    },
    {
        "name": "get_note",
        "description": "Read the full content of a specific document by its path. Returns the complete markdown content along with metadata. Use this after finding a document via search or list.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the document (e.g., 'chapters/opening.md' or 'ideas.md')"
                }
            },
            "required": ["path"]
        }
    },
    
    # =========================================================================
    # Tags & Organization
    # =========================================================================
    {
        "name": "list_tags",
        "description": "List all tags used across workspace documents with the count of documents for each tag. Use this to organize story material and find topics.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "get_notes_by_tag",
        "description": "Get all documents that have a specific tag. Use this to find related story material or project documents.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "tag": {
                    "type": "string",
                    "description": "Tag name (without the # symbol)"
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of documents to return. Useful for large workspaces. If not specified, returns all matches."
                },
                "offset": {
                    "type": "integer",
                    "description": "Number of documents to skip. Use with limit for pagination."
                }
            },
            "required": ["tag"]
        }
    },
    
    # =========================================================================
    # Document Relationships
    # =========================================================================
    {
        "name": "get_graph",
        "description": "Get the Yanxu Story document graph showing relationships between workspace documents. Returns nodes and edges for links between them.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "get_backlinks",
        "description": "Get all workspace documents that link to a specific document (backlinks/reverse links). Use this to discover references and document relationships in the Yanxu Story workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the document to find backlinks for (e.g., 'chapters/opening.md' or 'ideas.md')"
                }
            },
            "required": ["path"]
        }
    },
    
    # =========================================================================
    # Document Management (Write Operations)
    # =========================================================================
    {
        "name": "create_note",
        "description": "Create a new document or update an existing one. The document is saved as a Markdown file in the Yanxu Story workspace.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path for the document (e.g., 'chapters/opening.md'). Include the .md extension."
                },
                "content": {
                    "type": "string",
                    "description": "Markdown content for the document"
                }
            },
            "required": ["path", "content"]
        }
    },
    {
        "name": "delete_note",
        "description": (
            "Move a document into the project trash. The text and its identity are "
            "kept and can be restored from the workspace, but readers and links lose "
            "access immediately, so this still needs explicit authorization."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the document to delete"
                }
            },
            "required": ["path"]
        }
    },
    {
        "name": "create_folder",
        "description": "Create a new folder for organizing project documents.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path for the new folder (e.g., 'projects/2024')"
                }
            },
            "required": ["path"]
        }
    },
    {
        "name": "append_to_note",
        "description": "Append content to an existing document without overwriting. Useful for drafts, logs, research, or collecting ideas incrementally.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "path": {
                    "type": "string",
                    "description": "Path to the existing document"
                },
                "content": {
                    "type": "string",
                    "description": "Content to append to the document"
                },
                "add_timestamp": {
                    "type": "boolean",
                    "description": "Whether to add a timestamp header before the appended content (default: false)"
                }
            },
            "required": ["path", "content"]
        }
    },
    {
        "name": "move_note",
        "description": "Move or rename a document to a different path. Use this to reorganize project material.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "old_path": {
                    "type": "string",
                    "description": "Current path of the document"
                },
                "new_path": {
                    "type": "string",
                    "description": "New path for the document (can be in a different folder)"
                }
            },
            "required": ["old_path", "new_path"]
        }
    },
    {
        "name": "get_recent_notes",
        "description": "Get recently modified documents. Useful for finding the story material you were working on recently.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "days": {
                    "type": "integer",
                    "description": "Get documents modified in the last N days (default: 7)"
                },
                "limit": {
                    "type": "integer",
                    "description": "Maximum number of documents to return (default: 10)"
                }
            },
            "required": []
        }
    },
    {
        "name": "create_note_from_template",
        "description": (
            "Create a new document from a template. Built-in placeholders like "
            "{{title}}, {{date}}, {{datetime}}, {{folder}}, {{date:FMT}} are "
            "substituted automatically (FMT is a Python strftime string). "
            "Use update_note afterwards if you need to inject custom content."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "template_name": {
                    "type": "string",
                    "description": "Name of the template to use (e.g., 'chapter-draft', 'daily-log')"
                },
                "note_path": {
                    "type": "string",
                    "description": "Path for the new document (e.g., 'chapters/2024-03-13.md')"
                }
            },
            "required": ["template_name", "note_path"]
        }
    },
    
    # =========================================================================
    # Templates
    # =========================================================================
    {
        "name": "list_templates",
        "description": "List available document templates. Templates provide pre-formatted structures for common writing tasks.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "get_template",
        "description": "Get the content of a specific template. Use this to see what a template contains before using it.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "name": {
                    "type": "string",
                    "description": "Template name"
                }
            },
            "required": ["name"]
        }
    },
    
    # =========================================================================
    # System
    # =========================================================================
    {
        "name": "health_check",
        "description": "Check if the Yanxu Story server is running and healthy. Use this to verify connectivity.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "get_config",
        "description": (
            "Get Yanxu Story server configuration: app name, version, "
            "whether search is enabled, authentication mode, autosave delay. "
            "Useful for confirming what server you're connected to and what "
            "features are available before calling other tools."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
]


# Every document or Story operation must identify the project it is allowed
# to read or mutate. Health and server metadata are intentionally global.
PROJECT_SCOPED_TOOLS = {
    "search_notes",
    "list_notes",
    "get_note",
    "list_tags",
    "get_notes_by_tag",
    "get_graph",
    "get_backlinks",
    "create_note",
    "delete_note",
    "create_folder",
    "append_to_note",
    "move_note",
    "get_recent_notes",
    "create_note_from_template",
    "list_templates",
    "get_template",
    "search_story",
    "get_unified_graph",
    "preview_story_context",
}


TOOLS.extend([
    {
        "name": "search_story",
        "description": "Search confirmed Yanxu Story story objects in one project. This is read-only and returns stable entity, chapter, fact, or thread references.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Yanxu Story project ID. Required to prevent cross-project reads."},
                "query": {"type": "string", "description": "Text to search in story objects."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Maximum results."},
            },
            "required": ["project_id", "query"],
        },
    },
    {
        "name": "get_unified_graph",
        "description": "Read the project-scoped Yanxu Story graph combining documents, tags, chapters, entities, facts, relationships, threads, and optional RAG neighborhoods.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Yanxu Story project ID."},
                "view": {"type": "string", "enum": ["documents", "story", "unified", "rag"], "description": "Graph projection to return."},
                "query": {"type": "string", "description": "Optional label or RAG query."},
                "tag": {"type": "string", "description": "Optional tag filter."},
                "root": {"type": "string", "description": "Optional node ID or note path to focus."},
                "depth": {"type": "integer", "minimum": 0, "maximum": 8, "description": "Neighborhood depth when root is supplied."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 1000, "description": "Maximum nodes."},
            },
            "required": ["project_id"],
        },
    },
    {
        "name": "preview_story_context",
        "description": "Build a bounded, source-traceable Yanxu Story context bundle for review. It never changes notes or canon and does not call an AI provider.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "project_id": {"type": "string", "description": "Yanxu Story project ID."},
                "scene": {"type": "string", "enum": ["chapter_generation", "relationship_analysis", "continuity_review", "outline_direction"], "description": "Context assembly scene."},
                "chapter_id": {"type": "string", "description": "Optional current chapter stable ID."},
                "query": {"type": "string", "description": "Optional lexical/RAG query."},
                "tag_filters": {"type": "array", "items": {"type": "string"}, "description": "Optional source tags."},
                "source_ids": {"type": "array", "items": {"type": "string"}, "description": "Optional author-pinned source IDs."},
                "max_chars": {"type": "integer", "minimum": 128, "maximum": 50000, "description": "Context character budget."},
                "scope": {"type": "string", "enum": ["pov", "author", "project"], "description": "Visibility scope."},
            },
            "required": ["project_id", "scene"],
        },
    },
])


for _tool in TOOLS:
    _name = _tool.get("name")
    if _name in PROJECT_SCOPED_TOOLS:
        _properties = _tool.setdefault("inputSchema", {}).setdefault("properties", {})
        _properties.setdefault(
            "project_id",
            {
                "type": "string",
                "description": "Yanxu Story project ID. Required to prevent cross-project reads or writes.",
            },
        )
        _required = _tool["inputSchema"].setdefault("required", [])
        if "project_id" not in _required:
            _required.append("project_id")

if (delete_tool := next((item for item in TOOLS if item.get("name") == "delete_note"), None)):
    delete_tool["inputSchema"].setdefault("properties", {})["confirm"] = {
        "type": "boolean",
        "description": "Must be true to authorize moving the document into the project trash.",
    }
    if "confirm" not in delete_tool["inputSchema"].setdefault("required", []):
        delete_tool["inputSchema"]["required"].append("confirm")


def get_tool_names() -> list[str]:
    """Get list of all tool names."""
    return [tool["name"] for tool in TOOLS]


def get_tool_by_name(name: str) -> dict[str, Any] | None:
    """Get tool definition by name."""
    for tool in TOOLS:
        if tool["name"] == name:
            return tool
    return None
