# 两种正文审读方法在技能面板中的显示

2026-12-31

「去 AI 味专家」与「文风一致性检查专家」沿用现有内置方法的中文名、启用开关和固定操作。智能体的技能搜索忽略空白和英文大小写。可以把这两种方法一起固定给同一位自定义助手，关闭一种时按服务端结果取消对应固定，另一种继续生效。项目或插件里的同名技能保留自身名称，不显示内置方法的固定按钮。

- 修改前运行 `npm --prefix frontend test -- src/features/agents/ExpertSkills.test.tsx`，新增用例在搜索「去ai味」时找不到「去 AI 味专家」，1 项失败，6 项通过。
- 修改后同一命令 7 项通过。运行 `npm --prefix frontend test -- src/features/agents src/features/settings/SkillsSettingsPanel.test.tsx`，5 个文件共 41 项通过。
- 在 frontend 目录运行 `node_modules/.bin/eslint src/lib/expertSkillLabels.ts src/features/agents/{AgentExtensionsSubPages.tsx,ExpertSkills.test.tsx}` 通过。相关文件的 `git diff --check` 通过。上述测试使用隔离的技能响应，不读取作品或调用模型。

## 本轮协作中的正文审读

打开「作者 → 本轮协作 → 指定协作」时，输入框按项目与会话读取技能目录里的正文审读名单。只显示服务端允许的两位已知专家。普通按需协作、仅主执笔和独立推演不会为此请求名单。折叠后显示已选的中文名，发送只带本轮角色标识。名单读取失败可收起后重试，已经选中但后来停用的专家可手动取消点名。不会代替作者更换专家。

- 先运行 `npm --prefix frontend test -- src/features/agent/Composer.test.tsx src/services/agent.test.ts -t '正文审读|被停用'`，4 项失败。实现后 4 项通过。覆盖列表响应校验、中文点名和提交、换会话迟到结果、同名角色、名单加载失败及已停用的选择。
- `npm --prefix frontend test -- src/features/agent/Composer.test.tsx src/services/agent.test.ts src/features/agents src/features/settings/SkillsSettingsPanel.test.tsx src/design` 共 18 个文件、309 项通过。`npm --prefix frontend run typecheck`、相关文件 ESLint 及 `git diff --check` 通过。
