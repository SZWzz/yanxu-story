# StoryIDE 正文实体语义高亮实施计划

> 状态：已完成（2026-09-18）

## 目标

在不改变 Markdown 正文、不引入第二编辑器内核的前提下，让正文具备低干扰的
IDE 式故事实体语义提示：作者可以看见本项目中已确认的人物、地点、组织、物件、
事件和故事线，区分正常、歧义和已归档状态，并从正文位置回到实体上下文或交给
Agent 继续工作。

## 当前基线

- 正文是原生 `<textarea id="note-editor">`，语法展示使用同步滚动的
  `syntax-overlay`；不能直接在 textarea 内放可点击 span。
- `story-language-service.js` 目前只分析作者明确写入的 `[[...]]` StoryLink，
  普通名称保持纯文本。
- `storySemanticAnalysis` 已随当前章节、revision、项目实体目录刷新，已有
  StoryLink 诊断、跳转到定义和反向引用入口。
- 项目实体必须按 `project_id` 隔离；高亮是显示层，不得把推断名称自动写成
  StoryLink，也不得触发正典变更。

## 产品决策

1. 语义高亮默认只作用于当前章节正文和当前项目的有效实体，默认使用一种克制的
   实体底色/下划线，不使用彩虹色代码风格。
2. 精确匹配实体名或别名可以显示为已识别；同一名称命中多个实体时显示歧义样式，
   不绑定 `entity_id`，不加入已确认上下文。
3. 代码块、行内代码、YAML frontmatter、HTML 注释和显式 StoryLink 内部不做普通
   名称推断，避免高亮结构化文本、示例文本和已有链接。
4. 高亮结果只输出范围、实体 ID、类型、来源和状态；原文仍由 textarea 保存，
   所有跳转使用范围选择，不修改正文。
5. 本阶段先交付可读、可验证的视觉层和实体统计；可点击悬浮卡和 Agent 选中
   上下文联动使用现有故事上下文入口扩展，不引入 Monaco/CodeMirror 大迁移。

## 非目标

- 不自动创建实体、不自动插入 `[[entity_id|label]]`，不改变作者正典。
- 不把普通词语当成 AI 推断事实，不做外部模型实体识别。
- 不替换现有 Markdown 编辑器，不改变输入法、光标、撤销、滚动和导出链路。
- 不在导出 HTML、打印和纯预览正文中泄漏编辑装饰样式。

## Phase 0：契约与 RED 测试

- [x] 为纯函数语义服务增加 `mentions` 协议，覆盖实体名/别名、项目边界、最长
  匹配、同名歧义、归档状态和 UTF-16 范围。
- [x] 覆盖代码块、行内代码、frontmatter、HTML 注释和显式 StoryLink 的排除，
  确保既有 `references`/`tokens` 契约不回归。
- [x] 增加前端高亮筛选/统计的浏览器契约，确认关闭高亮时不生成装饰，过滤类别时
  不改变分析结果。

## Phase 1：语义标注与编辑器显示

- [x] 实现确定性实体 mention 扫描，输出 `mentions` 与 `mention_stats`，只消费
  当前项目实体目录。
- [x] 将 mention 以占位符方式接入既有 overlay，保持 HTML 转义、原文字符数量、
  光标位置和滚动对齐。
- [x] 增加正文语义栏的高亮开关、实体类别筛选和“已识别/歧义/需复核”统计，
  支持本地偏好持久化。
- [x] 增加低对比度、非颜色单一依赖的 CSS，适配现有主题、Zen 模式、窄屏和
  `prefers-reduced-motion`。

## Phase 2：定位与 Agent 上下文闭环

- [x] 从实体列表跳转到正文 mention，并保留现有 revision 边界。
- [x] 在明确的实体操作入口提供“查看设定”和“围绕此实体询问 Agent”，传递
  `entity_id`、章节、正文范围和摘要；不静默写入正文。
- [x] 失败或语义服务未加载时降级为普通 Markdown 编辑，不伪造“已识别”。

## Phase 3：发布收口

- [x] 补齐中英文文案、ARIA 状态、键盘操作和主题对比度检查。
- [x] 增加前端 unit、Python 现有语义回归、typecheck、build、browser gate。
- [x] 更新 `docs/implementation/rebuild-progress.md`，记录实际验证命令、剩余
  外部环境限制和未纳入本阶段的自动实体识别。

## 验收标准

- 普通正文中的“顾宁”“顾源”等已存在实体可稳定显示，实体名和别名均能定位；
  相邻较短名称不会覆盖较长名称。
- 两个项目同名实体不会互相高亮或泄露；同名歧义不会被误认为确定实体。
- Markdown 结构、输入法、光标、滚动、撤销和正文持久化不受影响；关闭高亮后
  正文视觉和保存内容与改动前一致。
- 点击/跳转只改变上下文或选择范围，只有作者显式操作才可能进入 Agent 工具或
  正典写入流程。

## 验证出口

```bash
.venv/bin/python -m pytest -q
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
STORYIDE_BROWSER_URL=http://127.0.0.1:8765 npm --prefix frontend run test:browser -- --reporter=line
git diff --check
```
