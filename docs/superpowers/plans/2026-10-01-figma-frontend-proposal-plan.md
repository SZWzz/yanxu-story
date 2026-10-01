# V01–V08：Figma 前端提案落实计划

编制：2026-10-01。依据：Figma 文件 `storyIDE` / 页面 `StoryIDE · 界面重建` / 总表帧 `StoryIDE · 218 下一步改前端 · 汇总总表`（node `18:9087`，section `18:9086`）。作者已定稿并授权在 M07 结束后执行。

实施状态（2026-10-01）：V01–V05、V08 已落地，V06/V07 复核确认已在 M01–M07 期间落地；逐片证据、实测命令、未做项（`dockSide`）与环境阻塞见 [V 实施进度](../../implementation/figma-frontend-proposal-progress.md)。

前置事实：M01–M07 已实施并合入 `main`（`07208a4`），OPEN-038/039 已关闭（[M 验收](../../implementation/m-acceptance.md)）。本计划不改 schema 以外的既有契约；唯一需要后端新增的是 V08 的 `story_assets`。

## 1. 范围与硬边界

- 沿用现有唯一 SPA（`frontend/src` + `frontend/dist`），不新建第二工作台、不恢复旧页面。
- 数值与结构以 `get_design_context` 为准，截图只用于验收；先跑 `component_map` / `token_map` / `icon_map` 复用既有组件与变量。
- M07 已关闭的预算继续有效：故事资料结果视图每页最多 **50 张结果卡**；结构化写请求 ≤ 480 KiB、JSON 响应 ≤ 512 KiB；超限不截断持久数据。
- `scope.limited` 的受限节点必须留在图上（画成虚线环＋「身份未披露」），不得隐藏；名单是作者侧数据，模型只拿 `visibility` 与计数。
- 「结果未知」回合不提供重试，只提供查看落盘记录。
- 三路权重是相对权重，不做「合计 100%」。
- 全量图不分页；`node_limit` / `edge_limit` 只在焦点图生效。

## 2. 切片

| 片 | 内容 | 退出条件 |
| --- | --- | --- |
| V01 | 图谱工作面骨架：`WorkspaceSection` 增加 `graph`；轨道加「图谱」目的地并给「设置」补 active；页头（标题＋`N 个节点 · M 条关系 · 范围`＋搜索节点）；工具条（范围分段、只看类型计数标记、上限说明）；图布；侧栏 · 选中节点；`fetchStoryGraph` 支持三模式（无参全量 / `viewer_entity_id` POV / `focus_id` 邻域） | 三模式请求形状有单测；全项目图与节点侧栏有组件测试；既有前端套件与 typecheck 不退步 |
| V02 | POV 范围：切到「按视角人物」后按 `story_graph_for_scope` 渲染 `scope.limited`，受限节点虚线环、侧栏给「能看到的只有形态 / 为什么看不到」，`切回全项目` 出口 | 受限态有单测＋可读文本；不把受限节点藏起来 |
| V03 | 焦点邻域：从侧栏「以它为焦点看邻域」进入、深度 1/2、「切回全项目」返回；`page.truncated` 时的显式说明与重聚焦出口 | 焦点/全量往返有测试；上限文案与后端 `page` 字段一致 |
| V04 | 设置：弹层 → 独立页 7 组（连接 / 检索 / 向量 / 重排 / Agentic 检索 / 模型与连接→模型 / 项目 / 外观）；推理强度保持真 `<select>`（选项来自 `settings.reasoningEffortOptions`）；补「清除已存的密钥」；Provider/Model 改真下拉（`POST /story/model-settings/models`）；项目名可改（`PUT /story/project`）；接 `state/layout.ts` 的 `railCollapsed` / `dockWidthPx` / `dockSide`；`context_budget_details` 只读事实 | 每组都有测试；不发明后端没有的入口；409/413 与未知结果有出口 |
| V05 | 资料详情卡尾部加「可见性」「披露」两段（照「关联」四行的行式），数据来自 `visibility-grants` / `disclosures` / `scope` / `scope/check` | 两段有测试；受限时给文本理由 |
| V06 | 输入区「本次参考资料」：接入已定义但零导入的 `previewStoryContext`，展开成面板（会进入的 / 被排除的 / 预算），排除项只带类型/id/理由 | 面板有测试；不发正文摘要作为理由 |
| V07 | 文稿面板 编辑 ⇄ 预览（`MarkdownPreview.tsx` + `.markdown-preview` 标尺，14px/1.625，`bg-field` 内嵌井）；时间线异常三态（`failed` 给重试、`unknown` 只给「查落盘记录」、事件流连接状态独立） | 预览态与三态各有测试；`unknown` 不出现重试入口 |
| V08 | 形象图槽位：后端 `story_assets` 表 + `POST/GET/DELETE /story/assets`（照 `visibility-grants` 那一族形状，含备份/删除覆盖）；前端四种比例槽位（人物 3:4 / 地点 3:2 / 世界设定 1:1 / 组织 1:1），空态一律 72×96 虚线槽；上传复用 `POST /upload-media`；上下文只报「有 1 张形象图」 | schema 增量可升级；备份/删除覆盖新表；不进 prompt 有测试 |

## 3. 明确不做

快捷键 / 通知 / 语言 / 账号（后端零路由）；文稿多标签（作者明确不要）；全量图的关系类型筛选与分页（接口不许传 limit）；三路权重堆叠条；`unknown` 回合重试；隐藏受限节点。

## 4. 待核实（实现前先查明，否则不得凭猜写）

1. 207 预览态 h1/h2 下的横线来源（`globals.css` 无 `border-bottom`）。
2. 深色 214 里 14 处未绑定变量的图标填充/描边为何仍然正确（严格做应钉 token）。
3. `context_budget_details` 派生值是否实时计算（`agent_harness` 要求 settings UI / queued-run snapshot / model factory 三处不漂移）。
4. 211 带两行说明的行轻微压下一段（「名」列高度未逐行复检）。

## 5. 未画、留待后续（25 条零调用路由）

一致性审计（7）· 故事时间轴与语义（11）· 文稿反向链接（1）· 分享发布（6）· 标签（6）· 资料目录（6）· 备份（2）· 提案审核（5）。

## 6. 验证矩阵

```bash
npm --prefix frontend run typecheck
npm --prefix frontend test
npm --prefix frontend run build
$env:STORYIDE_PYTHON='E:\coding\StoryIDE\.venv\Scripts\python.exe'; npm --prefix frontend run test:browser
git diff --check
```

V08 另加：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_api.py tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py`。

前端套件基线：M07 收口时 59 files / 807 passed；生产 Browser 111 passed。
