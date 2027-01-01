"""Schema versions that must be checked before any store initializer writes."""

# 11: project first-use metadata; existing project rows migrate conservatively.
# 12: chapter revisions keep their content.
# 13: project-scoped notification inbox (read/dismiss state).
# 14: chapter plot graphs, revisions, author decisions and dispatch requests.
# 15: revision-bound chapter plot audits and their delivery status.
# 16: adopted voices move from immutable book revisions to character profiles.
STORY_SCHEMA_VERSION = 16
#: 33：项目级 MCP grant 表（`agent_v2_mcp_bindings`，YMC01）。纯增量表，不改既有列。
AGENT_MCP_BINDING_SCHEMA_VERSION = 33
#: 34：会话级智能体团队协作状态（`team_collaboration_enabled`/`team_collaboration_source`）
#: 并下线 8 张历史多目标任务表（`agent_v2_task*`）。
AGENT_TEAM_COLLABORATION_SCHEMA_VERSION = 34
AGENT_SCHEMA_VERSION = 34
