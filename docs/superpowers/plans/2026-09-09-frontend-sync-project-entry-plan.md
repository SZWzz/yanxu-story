# StoryIDE 前端同步与项目入口实施方案

- 分支：`rebuild/0.2.1`
- 基座：`backend.main:app` + 当前 `/` 工作区
- 对应 Spec：[`2026-09-09-frontend-sync-project-entry-spec.md`](../specs/2026-09-09-frontend-sync-project-entry-spec.md)

## 实施顺序

### Phase 1：修正项目目录与首屏状态

1. 先为 HTTP 项目目录增加“读取不创建”的回归测试。
2. 让 `list_projects` 支持非创建读取，启动恢复不再凭空创建默认项目。
3. 前端启动只加载项目目录；没有项目时进入 `project-gate`，不加载故事状态。
4. 把创建表单从右侧长栏移到中央 `project-setup` 工作区。
5. 为无项目、创建成功、项目切换各补一个浏览器/静态契约断言。

### Phase 1.5：统一全局创建入口

1. 将文件侧栏“新建”改为故事入口与文档入口两组，故事组提供新建章节、新建项目和新建
   绘图，保留原有笔记、文件夹和模板动作。
2. 让新建项目菜单项与故事上下文无项目兜底按钮共同调用中央项目创建工作区，不维护第二
   套表单或提交逻辑。
3. 新建章节在已有项目时定位到章节表单；无项目时记录待执行动作，项目创建成功后回到
   章节表单；右栏活动项目状态只保留摘要和检测入口。
4. 为全局菜单、同一项目创建处理器、无项目兜底和章节定位补 focused RED → GREEN 断言。

### Phase 2：收敛故事上下文栏

1. 右栏改为项目摘要、数量、当前章节语义状态和快捷入口。
2. 所有快捷入口以当前项目为前提，项目为空时只保留新建/打开。
3. 中央工作区增加工具导航和稳定面板容器，保持单一 `/` 工作区。
4. 用当前主题 token、表单组件、toast、drawer 和 locale，不引入并行设计系统。

### Phase 3：补齐 0.2.4 能力入口

1. 模型设置读取/保存/测试，API key 只显示“已设置”。
2. RAG 查询和结果来源列表，明确 offline/provider 状态。
3. Job 创建、列表、刷新详情/事件、run、cancel、retry，按状态展示动作。
4. 所有动作在 `storyError` 和任务结果中保留真实失败状态。

### Phase 4：补齐 0.2.5 能力入口

1. 以当前章节和 revision 创建审计并读取 findings。
2. Finding 豁免表单强制填写原因。
3. 勾选待审阅 proposal 并提交 review commit，服务端拒绝时显示门禁原因。
4. 创建 ZIP 备份和恢复到新目录，显示路径/计数/错误。

### Phase 5：补齐故事数据读取入口与回归

1. 事实、故事线的最小创建和列表。
2. Story 图谱和 Story search 的当前项目读取入口。
3. 补齐中英文 locale、新状态的静态契约测试和真实浏览器 smoke。
4. 更新 `docs/implementation/rebuild-progress.md`，记录命令、限制和未验证的平台能力。

## 设计检查点

- 右栏在 320px 宽度内只显示摘要，不出现不可读的连续长表单。
- 无项目时不存在可见 `Untitled Story` 或故事数量假数据。
- 工具面板不会覆盖编辑器的 textarea、撤销/重做、IME 和 StoryLink overlay。
- 所有跨项目请求使用当前 `project_id`；切换项目先清空旧派生状态。
- AI/审阅/恢复动作可取消或失败，不把网络响应当作成功意图。

## RED → GREEN 记录要求

每个 Phase 先运行对应 focused test，记录预期失败；实现后运行 focused suite，再运行完整
Python、frontend、browser gates。若 Docker daemon、Tauri 工程或真实 Provider 不可用，
记录确切错误，不调整验收标准。
