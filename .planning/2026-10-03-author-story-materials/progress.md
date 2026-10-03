# 执行进度

## 2026-10-03

- 开启的 active goal：作者故事资料结构化、世界归属、自定义关系类型、章节时点与依据呈现。
- 用户补充架构约束：模块职责必须清楚，不能混写。
- 已核对用户提供的仓库规范和 `RTK.md`；确认保留全部工作树 WIP。
- 初步发现记录在 `findings.md`；源码复核发现项目关系目录、世界绑定、人物档案和时点展示均有明确的拆分入口。
- 已保存 `docs/superpowers/specs/2026-10-03-author-story-materials-design.md`、`docs/superpowers/plans/2026-10-03-author-story-materials-plan.md`；索引已链接，`docs/FUTURE_WORK.md` 新增 TODO-016。正式计划自检已明确 profile/owner/timeline/relation 各自的表、规则、仓储、映射与 UI 模块。
- 阶段 A（项目关系类型目录）完成：专责规则、目录仓储、Markdown label mapper 与关系类型管理组件；最终后端 6 项通过。
- 阶段 B（世界规则归属）完成：专责绑定服务、Markdown mapper、owner 表/API 与子组件；后端 5 项通过。
- 阶段 C（人物结构化档案）完成：六字段纯规则、独立 profile repository、sync coordinator、Markdown mapper/API/editor；旧 summary 未自动迁移。后端 7 项通过。
- 阶段 D（时点和依据）完成：独立只读 timeline projection、专用 API 与 `entity-timeline/` 前端子模块；不添加 timeline/evidence 持久化表。后端 3 项、浏览器门 1 项通过。
- 最终前端聚焦套件 61 项通过；typecheck、production build、浏览器窄屏 560px/宽屏 1600px 与键盘时点选择均通过。
- Windows 使用 `.venv/Scripts/python.exe`。完整 `tests/test_story_api.py` 未运行：该环境的 FastAPI TestClient 在创建 Windows asyncio socket pair 时挂起；新 API 以直接路由用例验证。初次 browser gate 在默认沙盒无法绑定回环端口，按 `STORYIDE_PYTHON` 使用 Windows venv 并在获准本机网络环境重跑后通过。
- 用户约束仍作为长期硬门槛：模块职责不得混写；规则、存储、同步、传输、UI 分层，各主页面组件只组合专责功能。
- 独立只读代码审查发现 relationship 校验留在 Store facade、world-rule Markdown 同步留在通用记录模块、非法集合输入会产生 `TypeError`。按红绿测试修正：新增 `story_relationship_validation.py` 与 `story_world_rule_sync.py`，Store/HTTP/通用 Markdown 处理仅委托；关系目录无效集合输入映射为 400。红测 5 项失败如预期，修正后的 focused tests 9 项通过。
- 修正后的领域回归（含拆分合同）171 项通过；前端聚焦 61 项，build/typecheck 与隔离 Playwright 1 项通过。完整 Story API TestClient 仍受 Windows asyncio socketpair 阻塞；8765 已重启，OpenAPI 200 且新 profile/timeline 路由已加载。`.venv\Scripts\python.exe scripts\docs_anchor_check.py` exit 0（715 OK、404 无从判断、1729 上游不可核对）；`git diff --check` exit 0，仅有 LF/CRLF 提示。
