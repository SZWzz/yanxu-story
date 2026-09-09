"""
MCP Tool definitions for StoryIDE.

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
        "description": "List workspace documents with their metadata (title, path, last modified date, size). Use this to get an overview of the StoryIDE writing workspace or browse its documents.",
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
        "description": "Get the StoryIDE document graph showing relationships between workspace documents. Returns nodes and edges for links between them.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "get_backlinks",
        "description": "Get all workspace documents that link to a specific document (backlinks/reverse links). Use this to discover references and document relationships in the StoryIDE workspace.",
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
        "description": "Create a new document or update an existing one. The document is saved as a Markdown file in the StoryIDE workspace.",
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
        "description": "Delete a document permanently. Use with caution - this cannot be undone.",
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
        "description": "Check if the StoryIDE server is running and healthy. Use this to verify connectivity.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "required": []
        }
    },
    {
        "name": "get_config",
        "description": (
            "Get StoryIDE server configuration: app name, version, "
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


def get_tool_names() -> list[str]:
    """Get list of all tool names."""
    return [tool["name"] for tool in TOOLS]


def get_tool_by_name(name: str) -> dict[str, Any] | None:
    """Get tool definition by name."""
    for tool in TOOLS:
        if tool["name"] == name:
            return tool
    return None
