# StoryIDE Agent Skills Runtime 实施计划

日期：2026-09-15  
状态：已完成（确定性门禁通过；真实 provider canary 未执行）  
范围：项目级 Skill Runtime、Agent Skills `SKILL.md` 兼容、PydanticAI registry/harness 接入。

## 目标

让 StoryIDE Agent 能发现、按需读取和作者审批地维护通用 Agent Skills，同时保持 StoryIDE 的项目隔离、工具权限、文件边界和 staged/reviewable 不变量。

兼容目标以 Agent Skills 规范为准：Skill 是包含 `SKILL.md` 的目录；必须支持 `name`、`description` frontmatter，兼容 `license`、`compatibility`、`metadata`、`allowed-tools`，以及 `references/`、`scripts/`、`assets/` 等附属目录。主文档按渐进式 disclosure 加载，不把所有 Skill 正文塞入每轮上下文。

## 不变量

- Markdown Skill 只提供程序性知识，不授予新的服务器权限；实际动作仍只能通过 StoryIDE Tool Registry。
- 只扫描服务端确定的项目目录；Skill 名称、路径、内容和引用文件不能跨 `project_id` 或 workspace 边界。
- 读取有总字符/文件数预算；路径拒绝绝对路径、`..`、符号链接逃逸和目录穿越。
- Skill 创建、更新、删除和支持文件修改走现有 deferred approval/operation journal；不允许模型无审批直接写入。
- `allowed-tools` 作为兼容元数据和审计信息暴露，不能扩大 registry 中实际可用工具，也不能绕过工具审批。
- 外部 Skill 的 `scripts/` 初版只读展示，不由 Runtime 自动执行。

## Phase 0：RED

新增聚焦测试覆盖：

1. 标准 frontmatter 解析、name/目录一致性、description/兼容字段和未知 metadata 保留。
2. `skills/`、`.agents/skills/`、`.storyide/skills/` 扫描及项目隔离、重复名称优先级。
3. 平台/工具依赖过滤和 metadata-only index。
4. `view_skill` 主文档、references/templates/scripts/assets 按需读取及路径/大小边界。
5. Skill tools 进入 model-visible registry；写入工具拥有 approval metadata。
6. 运行时 instructions 只注入 compact index，不预载 Skill 正文。

RED 命令：

```bash
.venv/bin/python -m pytest -q tests/test_agent_skills.py
```

## Phase 1：兼容 Skill Store/Parser

新增 `backend/agent_skills.py`：

- `SkillRuntime.list_skills()` 返回 bounded descriptors；
- `SkillRuntime.view_skill(name, relative_path=None)` 返回正文或受控引用文件；
- PyYAML frontmatter parser 兼容标准字段和 Hermes 常用 `platforms`/`metadata.hermes.requires_tools` 扩展；
- canonical writes 进入 `.storyide/skills/<name>/`，读取兼容 `skills/`、`.agents/skills/`、`.claude/skills/` 和项目内其它配置的只读 skill roots；
- 内容 fingerprint、source、warnings、truncation 状态可审计。

## Phase 2：Agent 接入

- 增加 `list_skills`、`view_skill` 只读工具。
- 增加经审批的 `manage_skill`：create/update/delete/write_file/remove_file；只写 canonical `.storyide/skills/`。
- preview 返回目标、before/after hash、diff、skill name 和 risk；复用现有 operation journal。
- Agent Harness 在 instructions 中注入 compact skill index；模型需要时通过 `view_skill` 加载正文。

## Phase 3：验证与文档

执行 focused、Agent 回归、Python full、前端 type/unit/build/browser、py_compile、Compose 和 diff gates，并记录真实结果。补充 Skill Runtime 使用文档和首批 StoryIDE skill 示例，但不把示例内容当作权限配置。

## 完成条件

- 通用 Agent Skills `SKILL.md` 示例可以被 StoryIDE 发现并按需读取。
- 不兼容平台、缺失依赖、非法路径和超预算内容明确隐藏/失败，不伪造可用。
- Skill 写入必须可预览、可批准、可恢复，模型不能绕过 Tool Registry。
- 现有 Python 和前端回归不退化，新增测试及执行命令写入 `rebuild-progress.md`。

## 实施结果

- 新增 `backend/agent_skills.py` 与 `docs/agent-skills.md`；兼容标准 `SKILL.md` frontmatter、项目级常见 Skill roots、引用文件和 metadata-only progressive disclosure。
- 新增 `list_skills`、`view_skill`、`manage_skill`；写入只落 `.storyide/skills/`，经过 preview/diff/hash/author approval，Skill 内容不能扩大 Tool Registry 权限。
- Harness 注入 bounded Skill index；正文和引用通过 `view_skill` 按需加载；平台/工具依赖不满足时进入 skipped 状态。
- Skill focused **6 passed**；Agent integration **52 passed**；Python full **209 passed**，仅 1 个既有 Starlette deprecation warning。
- 前端 typecheck/build、unit **3 passed**、browser **38 passed**；py_compile、Compose config、`git diff --check` 全部通过。
