"""Schema versions that must be checked before any store initializer writes."""

# 11: project first-use metadata; existing project rows migrate conservatively.
STORY_SCHEMA_VERSION = 12
#: 33：项目级 MCP grant 表（`agent_v2_mcp_bindings`，YMC01）。纯增量表，不改既有列。
AGENT_MCP_BINDING_SCHEMA_VERSION = 33
AGENT_SCHEMA_VERSION = 33
