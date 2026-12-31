"""Inline plot declaration details shared by ordinary and compact tool requests."""

from .story_plot_rules import CONTENT_KEYS, ROUTE_KEYS


def is_plot_argument_error(tool_name: str, text: str) -> bool:
    """Match only host validation prefixes. Field names can resemble control signals."""
    return tool_name in {"stage_plot_graph", "propose_plot_patch"} and text.startswith(
        (f"Invalid arguments for {tool_name}:", "plot_invalid:", "plot_too_large:")
    )


SCENE_TEXT_FIELDS = (
    "title", "action", "outcome", "goal", "obstacle", "location", "time_anchor", "emotion",
    "knowledge_delta", "subtext", "notes", "source_beat_id", "thread", "reason",
)
SCENES_SCHEMA = {
    "items": {
        "type": "object",
        "additionalProperties": False,
        "required": ["title"],
        "dependentRequired": {"link": ["reason"], "from_scene": ["reason"]},
        "properties": {
            **{key: {"type": "string"} for key in SCENE_TEXT_FIELDS},
            "title": {"type": "string", "minLength": 1},
            "actors": {"type": "array", "items": {"type": "string"}},
            "link": {"type": "string", "enum": ["cause", "echo", "contrast"]},
            "from_scene": {"type": "integer", "minimum": 1},
        },
    },
}
SNAPSHOT_SCHEMA = {
    "additionalProperties": False,
    "required": list(CONTENT_KEYS),
    "properties": {
        "nodes": {"type": "array", "items": {"type": "object"}},
        "edges": {"type": "array", "items": {"type": "object"}},
        "routes": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": sorted(ROUTE_KEYS),
                "properties": {
                    "id": {"type": "string"},
                    "title": {"type": "string"},
                    "node_ids": {"type": "array", "items": {"type": "string"}},
                },
            },
        },
        "selected_route_id": {"type": "string"},
    },
}
