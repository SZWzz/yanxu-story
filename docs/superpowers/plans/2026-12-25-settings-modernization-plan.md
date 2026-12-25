# 设置页现代化改造计划（2026-12-25）

> 状态：已完成（Wave 1 / Wave 2 / Wave 3 全部落地，第 4 项第三方许可文件按计划留待独立 PR）
> 分支：`feat/frontend-polish`

以下是整合了原有 6 项问题、本轮补漏与前后端约束后的**完整改造计划**。按**信息架构 → 第一波（纯前端快赢）→ 第二波（前后端架构收口）→ 第三波（可选增强与收尾）→ 验收门禁**组织，每一波都可独立提测、独立回滚。

---

## 一、目标信息架构（IA 重排）

改造核心原则：**一处入口管一类心智、作用域标清（项目 vs 全局）、零重复维护双份表单**。

| 作用域 | 新分组（侧栏与移动端下拉严格同序） | 承载内容 | 相比现状的变化 |
| :--- | :--- | :--- | :--- |
| **当前项目** | **项目与工作区** | `ProjectGroup`（基本信息/概览/字数目标）+ `WorkspacePanel`（存储位置/备份与恢复/健康状态/桌面切换） | 补「立即备份」→ 二波补「备份列表与恢复」 |
| **当前项目** | **对话与默认智能体** | `DefaultAgentQuickCard` 瘦身摘要卡（带「前往智能体工作区编辑 →」跳转）+ 对话默认行为（新建对话默认智能体 + 默认授权模式） | 不再在设置页重复维护一整套 `SOUL.md` 表单；收编对话默认偏好 |
| **当前项目** | **技能库** | `SkillsSettingsPanel`（项目/全局技能、SkillHub、ZIP 安装、编辑器） | 从原「默认智能体与技能」第三屏拆成独立一级入口 |
| **全局** | **模型供应商** | 单一共享供应商池视图（合并 `ProviderPoolSection` + `SettingsPanel` + `ProviderPoolManager`，明标「全局默认」与单行展开/右侧编辑） | 消除「本地模型已配置」与「离线模式」冲突；补齐超时与脏拦截 |
| **全局** | **知识检索与路由** | `RetrievalGroup`（策略 + **当前项目**索引状态与试跑）+ 折叠高级区（向量 / 重排 / Agentic 检索 / **语义路由**） | 明确标注「策略与模型为全局生效，索引与试跑为当前项目」；语义路由归位 |
| **全局** | **网页搜索与外部工具** | 分段切换：`WebSearchSettingsPanel`（含自动选择状态一览） / `McpSettingsPanel`（明确标注服务为全局、授权绑定按当前项目） | 从「模型供应商」二级 Tab 独立出来，解决名实不符 |
| **全局** | **外观与排版** | 主题、侧栏默认折叠、导航栏紧凑偏好、文稿栏宽度/位置 + **全部 7 项阅读与排版偏好 + 实时示例句预览** | 填满空白页，与编辑器 `ReadingPreferences` 共用同一份 `useWritingPreferences` |
| **全局** | **插件** | `PluginSlotHost` + `PluginsSettingsPanel`（以及动态 `nav: "settings"` 插件页） | 保持不变 |
| **全局** | **关于** | 版本、授权（补清旧目录说明）、第三方许可、更新检查 | 保持在最底 |

> **说明**：不把 MCP 和网页搜索藏在叫「模型供应商」的入口里，独立为「网页搜索与外部工具」分组（内部分段切换）。

---

## 二、第一波（Wave 1：纯前端高体感升级，不改后端协议）

### W1-1. 设置页分组重组、作用域对齐与跨页真实跳转
- `settingsShared.tsx`（更新 `SettingsGroup` 联合类型）
- `SettingsPage.tsx`
- `DefaultAgentQuickCard.tsx`
- `ProviderPoolSection.tsx`
- `ProjectShell.tsx`（透传 `onNavigateSection?: (section: WorkspaceSection) => void`）

具体事项：
1. `ProjectShell` 向 `SettingsPage` 透传 `onNavigateSection`（内部调用 `closeSettings()` + `activateWorkspace(section)`）。
2. 拆分 `技能库` 为独立一级分组；`语义路由` 迁入「知识检索与路由」高级区；`网页搜索` 与 `外部工具（MCP）` 从 `SettingsPanel` 拆出到独立分组「网页搜索与外部工具」。
3. 同步移动端下拉框排序与桌面端「当前项目 / 全局」分组顺序。
4. `DefaultAgentQuickCard` 瘦身为只读摘要卡（名称、头像色、风格、`SOUL.md` 摘要行数）+ 主按钮「前往智能体工作区编辑 →」；同步把 `ProviderPoolSection` 中「请在『智能体 › AI 模型』独立选择」等纯文本提示改成可点击跳转按钮。
5. 在「知识检索与路由」顶部明确标注作用域（策略/模型/路由：全局生效；索引状态与试跑：当前项目）。

### W1-2. 「外观与排版」接入全部 7 项阅读偏好 + 实时预览 + 导航栏偏好
- `SettingsProjectAndAppearance.tsx`
- `writingPreferences.ts`（复用现有 store）
- `layout.ts` & `ProjectShell.tsx`

具体事项：
1. 在 `AppearanceGroup` 新增「阅读与排版」分区，接入 `useWritingPreferences` 全部 7 项（字号 16/18/20、行距 1.7/1.9/2.2、正文宽度 640/768/896、段间距 `none`/`small`/`large`、首行缩进 `indentFirstLine`、打字机模式 `typewriter`、聚焦段落 `focusParagraph`）与「恢复默认排版」按钮。
2. 实时排版预览框（2 段中文示例句），直接应用 `fontSize / lineHeight / maxWidth / paragraphGap / textIndent` 与聚焦态模拟。
3. 在 `useLayoutStore` 新增持久化偏好 `navRailMode: 'auto' | 'expanded' | 'compact'`（默认 `'auto'`），`ProjectShell` 按此决定 `navRailCompact`，在「外观与排版」增加「主导航栏样式：自动 / 展开 / 紧凑」。

### W1-3. `WorkspacePanel` 补齐「立即备份」操作
- 新增 `frontend/src/services/backups.ts`（`POST /api/story/backups`）
- `WorkspacePanel.tsx` & `SettingsPage.tsx`（传入 `projectId`）

具体事项：
1. 新增「立即备份当前项目」按钮。
2. 点击调用 `POST /api/story/backups?project_id=...`（带时间戳路径 `.storyide/backups/<projectId>-YYYYMMDD-HHMMSS.zip`）。
3. 区分加载中 / 成功（显示相对路径并刷新 `/health`）/ 未登录 / 失败错误原话。

### W1-4. `WebSearchSettingsPanel` 补齐「自动选择」状态一览
- 选择 `自动选择` 时展示按优先级排序的状态条（`Tavily → Exa → Brave → SearXNG → DuckDuckGo 兜底`），每项显示「环境变量 / 本机已存 / 未配置」，并标出「当前实际命中的服务」。

### W1-5. 切项目脏状态拦截闭环
- `SettingsPage.tsx` 把 `onDirtyChange` 与 `discardToken` 完整接入 `connection`、`webSearch`、`embedding`、`reranker`、`agentic`、`semantic`、`project`。
- `SettingsPanel.tsx` 新增 `discardToken` 支持。
- `WebSearchSettingsPanel.tsx` 新增 `onDirtyChange` & `discardToken`。

### W1-6. 模块拆分与文案/细节一致性收尾
- 从 `SettingsPage.tsx` 拆出 `SettingsAgenticGroup.tsx` 与 `SettingsSemanticRoutingGroup.tsx`。
- `SettingsRetrievalSection.tsx` 统一为「尚未建立索引」。
- `SettingsDetails.tsx` 统一折叠面板展开指示图标样式。
- `LicensePanel.tsx` 保留 `storyide/license.json` 并补注「（沿用历史配置目录名）」。
- `AccountDialog.tsx` 更新 `「设置 → 连接」` → `「设置 → 模型供应商」`。

---

## 三、第二波（Wave 2：前后端联动架构收口）

### W2-1. 「模型供应商」收口为单一共享供应商池视图
- 抽成共享组件 `frontend/src/features/providers/SharedProviderPool.tsx`。
- `SettingsPanel.tsx` 保留 `setupOnly` 形态；非 `setupOnly` 改为渲染统一供应商池。
- `ProviderPoolSection.tsx` 退役合并；`AgentsWorkspace.tsx` 复用同一共享组件。
- 列表行标明 `已配置 / 未配置 / 已停用` + `全局默认` 徽标；选中就地展开/编辑（API Key 只写不回显 + 清除密钥、Base URL、默认模型拉取/手填、推理强度、上下文窗口覆盖、请求超时 `timeout_seconds`、测试连接、启用/停用、设为全局默认并派发 `SIMULATIONS_CHANGED_EVENT`）。

### W2-2. 检索与路由模型打通「共享供应商池」（前后端联动）
- 后端 `backend/story_rag.py`：`embedding` / `reranker` 支持可选 `pool_provider_id`（未单独传入专用 API Key 时自动读取加密落盘的 `provider_credentials.get_provider_api_key`）。
- 后端 `backend/http/routers/context.py`：返回 `credential_source: "pool" | "override" | "env" | "none"`。
- 前端 `SettingsProviderSection.tsx`、`SettingsAgenticGroup.tsx`、`SettingsSemanticRoutingGroup.tsx`：远程 API 模式增加「从共享供应商池选用」下拉，手动覆盖收进折叠区。

### W2-3. 后端备份列表 + 前端「从备份恢复」完整闭环
- 后端 `backend/project_backup_service.py`：新增 `list_project_backups(runtime, project_id)`（安全扫描 `.storyide/backups/*.zip`，复用 symlink 与越界校验，按修改时间倒序）。
- 后端 `backend/http/routers/story_workflows.py`：新增 `GET /api/story/backups`。
- 前端 `backups.ts`：补 `fetchProjectBackups`、`restoreProjectBackup`。
- 前端 `WorkspacePanel.tsx`：展示最近备份列表与「恢复为新副本…」对话框。

### W2-4. 「对话默认行为」：新建对话默认授权模式 + 默认智能体
- 新建 `frontend/src/state/chatDefaults.ts`，持久化 `defaultAuthorizationMode: 'auto' | 'ask' | 'full'` 与 `defaultNewChatAgent`（兼容现有 `storyide.defaultNewChatAgent.${projectId}`）。
- `state/agent.ts` & `services/agent.ts`：`createSessionRow` 新建会话时读取默认授权模式并传给 `POST /api/agent/sessions`。
- 「对话与默认智能体」分组提供三档分段选择（`帮我批准 / 逐项询问 / 完全访问`）+ 默认新建对话智能体下拉。

---

## 四、第三波（Wave 3：可选增强与债务收尾）

1. 拆分 `SkillsSettingsPanel.tsx`（1,227 行）为 SkillHub 商店、ZIP 导入、本地技能编辑器 3 个子模块，并把 `SettingsPage.tsx` 与 `SkillsSettingsPanel.tsx` 纳入 `module-size-guard.test.ts`。
2. `AccountDialog.tsx` 接入 `syncAccountSettings()`（`pending` 显示「重试同步」）与 `resolveSettingsConflict('local' | 'remote')`（`conflict` 显示「保留本机 / 使用云端」）。
3. 「项目与工作区」底部增加「删除当前项目」危险区（二次输入项目名确认，对接 `DELETE /api/story/projects/{project_id}`）。
4. `docs/licenses/storyide-frontend-third-party-notices.md` 牵涉发版脚本与打包清单，不在本轮混改，后续单独 PR。

---

## 五、规范、测试与验收门禁

1. TDD 先写失败测试再实现。
2. 同步更新 `docs/design/storyide-ui-spec.md` §6.6 及相关测试文件。
3. 每波必跑：`npm --prefix frontend run typecheck`、`npm --prefix frontend test`、`npm --prefix frontend run build`；Wave 2 加跑后端专项 + 全量 `.venv/bin/python -m pytest -q`；收口跑 `npm --prefix frontend run test:browser`。
