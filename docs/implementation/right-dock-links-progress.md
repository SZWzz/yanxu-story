# 对话与右栏的定位和审阅

## 资料定位与待审草稿

- 作者点击资料入口才请求打开对应资料。懒加载完成前切换项目、会话或页面，旧请求失效。外部 `yanxu://` 白名单保持不变。
- 选中待审草稿后，等待编辑保护放行与会话成果加载。以项目、会话、回合、成果四项标识校验，并排除非草稿、非待审、未完成和本地已写入的修稿。开始页最多读取 40 条，会话每页 20 条，定位时至多追加一页。找不到时给出提示。沿用已有对照和审阅流程，定位不会写入正文。
- 正文对照按钮补齐 `data-artifact`。普通回到原对话只滚动和聚焦指定回合的成果，不主动打开审阅。
- 首轮 RED 使用 `npm --prefix frontend test -- src/shell/useAppLinkNavigation.test.tsx src/domain/appLinks.test.ts src/features/agent/Timeline.test.tsx src/features/agent/Artifacts.test.tsx --testTimeout=15000`，4 个文件有 12 项失败。追加 `npm --prefix frontend test -- src/shell/useAppLinkNavigation.test.tsx -t '跨项目的缓存会话'`，复现旧项目缓存会话被接受。
- 第一阶段 GREEN 使用 `npm --prefix frontend test -- src/shell/useAppLinkNavigation.test.tsx src/domain/appLinks.test.ts src/features/agent/Artifacts.test.tsx`，3 个文件共 45 项通过。

## 答复下的右栏入口

- 仅根据已完成回合的作者引用和成功工具返回值生成按钮，不从对话文字或工具参数推测目标。单章引用沿用剧情图。人物、地点、设定及全书或章节蓝图按稳定标识定位。现有提案入口额外排除明确属于其他项目的结果。
- 创建审阅和列出审阅时，校验项目、章节与工具返回的工作流链接。仅当目标章节唯一时打开章节工作流的审阅步骤。失效标记诊断只打开项目内明确给出的 Markdown 文稿。受限、身份不符或位置不明的结果不提供新入口。去重后每条答复最多提供四个快捷入口，已有提案和成果不占此名额。
- 补充 RED 使用 `npm --prefix frontend test -- src/features/agent/Timeline.test.tsx -t '纯文字、越界|失效标记诊断'` 及同文件的 `-t '作者引用蓝图'`，分别复现跨项目入口、缺失失效标记定位与蓝图入口。原剧情草稿回归改为断言对话中只有对应的定位按钮，完整对照仍在右栏。
- 补查 RED 使用 `npm --prefix frontend test -- src/shell/useAppLinkNavigation.test.tsx`，复现作者手动打开其他草稿后被迟到的分页覆盖。现已验证翻页期间的新选择优先，同时覆盖切项目、编辑保护、资料懒加载过期和已写入修稿。
- 重复首轮 4 文件命令，173 项全部通过。联查开始页时，使用 `npm --prefix frontend test -- src/shell/useAppLinkNavigation.test.tsx -t '起始页提供的非 ASCII'` 复现本地草稿标识误用 URL 校验。改为与会话成果中的原始标识精确匹配，不扩展外部 URL 语法。最终使用 `npm --prefix frontend test -- src/shell/useAppLinkNavigation.test.tsx src/domain/appLinks.test.ts src/features/agent/Timeline.test.tsx src/features/agent/Artifacts.test.tsx src/shell/DocumentStartGuide.test.tsx --testTimeout=15000` 验证，5 个文件 184 项全部通过。对修改的 11 个前端文件运行 `frontend/node_modules/.bin/eslint`，并运行 `git diff --check`，无报错。
- 外层回归使用 `npm --prefix frontend test -- src/shell/ProjectShell.test.tsx --testTimeout=15000`，116 项全部通过。单独加筛选 `-t '窄屏正文对照|正文对照只接收|从全屏文稿查故事资料|文稿审阅切到已有本章任务|作者已离开时'` 时，首个同步获取编辑器的用例曾遇到 `Unable to find a label with the text of: 文档正文`。该用例在单文件正常顺序中通过。

## 390 像素窄栏复查

- 根据 390 × 844 的版本管理、交付实测截图，右栏中的版本管理标题改为仅供读屏，四个标签保留完整名称，窄栏隐藏图标，使用栏宽调整间距。焦点环绘制在标签内部，键盘导航保留首尾循环和 Home 定位。
- 交付窄栏把字数与章节范围放在同一组，预检状态与草稿选项相邻，复盘和交付按钮保持同组。预检标题单独一行，待处理数量与重新检查按钮分列。章节操作按钮文字不拆行。只调整布局，检查、生成、写入条件不变。
- RED 使用 `npm --prefix frontend test -- src/features/version/VersionWorkspace.test.tsx src/features/delivery/DeliveryPanel.test.tsx -t '右栏保留读屏标题|窄栏内复盘和交付'`，两项均在修改前失败。补充字数和预检操作分组断言后再次单跑交付窄栏用例，确认失败。
- GREEN 使用 `npm --prefix frontend test -- src/features/version/VersionWorkspace.test.tsx src/features/delivery/DeliveryPanel.test.tsx`，2 个文件共 75 项通过。上述四个源码及测试文件的 ESLint 与 `git diff --check` 通过。本次局部验证仅检查元素、样式约束和键盘行为，未重新构建或运行浏览器。
