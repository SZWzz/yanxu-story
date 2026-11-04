"""Schema versions that must be checked before any store initializer writes."""

STORY_SCHEMA_VERSION = 10
#: 33：项目级 MCP grant 表（`agent_v2_mcp_bindings`，YMC01）。纯增量表，不改既有列。
AGENT_MCP_BINDING_SCHEMA_VERSION = 33
AGENT_SCHEMA_VERSION = 33
