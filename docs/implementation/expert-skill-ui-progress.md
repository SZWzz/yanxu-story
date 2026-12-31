# 自定义助手的专家技能

2026-12-31 · [专家方法来源](expert-skill-references.md)

## 开关和固定

智能体的「技能」页使用现有的个人配置。启用控制这位助手可用的技能，固定会在主笔和受邀协作时带上选中的方法，最多两种。取消固定不关闭技能。禁用后按服务端返回的名单清除固定，重新启用时不自动固定。默认主执笔保留开关，项目或插件同名技能、同名专属副本不提供固定入口。

八种方法在设置和助手技能页都显示中文名。可按中文或原技能名搜索。固定按钮占用原来「另存为专属技能」的位置，查看方法后可以另存副本。固定期间提供取消说明，避免专属副本接管已固定的内容。读者体验的这一入口只复用读感方法，另提示盲读入口。对话输入框未增加控件。

## 首轮验证

- 使用 `npm --prefix frontend test -- src/features/agents/ExpertSkills.test.tsx src/features/settings/SkillsSettingsPanel.test.tsx src/features/agent/ChildRuns.test.tsx` 复现 7 项失败。旧版没有固定入口或中文标题，子任务无法加载专家技能时只显示未知原因。
- 接入后同组 71 项通过，`npm --prefix frontend run typecheck` 通过。

## 保存失败与项目隔离

用真实的错误响应格式和延迟的保存结果复现两项失败。修复前，服务拒绝的详情在界面显示原始 JSON，切换项目后旧助手的请求还会覆盖新页面。改成只显示服务返回的错误说明，并在加载、预览和提交配置时核对助手页是否仍有效。两项复测通过，失败不会标记为已固定。

在主树执行 `npm --prefix frontend test -- src/features/agents src/features/settings/SkillsSettingsPanel.test.tsx src/features/agent/ChildRuns.test.tsx src/services/skills.test.ts src/design --maxWorkers=3`，共 18 个文件，184 项通过。含浏览器用例的类型检查、所改文件的 ESLint 和 `git diff --check -- frontend/src` 均通过。

## 浏览器验收

在临时副本执行 `npm --prefix frontend run build` 和 `npm --prefix frontend run test:browser -- expert-skills.spec.ts`。初次副本漏带根目录 VERSION，启动报错 `FileNotFoundError: VERSION file not found`。补齐后，使用单独的 Playwright 端口和独立后端临时作品库，1 项通过。未访问真实模型。

在助手「晚风」的「技能」页通过中文名查找并固定人物心理专家。刷新页面，打开「写作指令 → 查看生效提示词」确认带入了人物审读方法，未带入世界观方法。切换至 390 像素窄屏，使用技能原名定位同一项目，关闭后核对后端固定名单为空，提示词中不再包含该方法。页面及助手区域均无横向溢出。已检查 1440 和 390 像素截图。
