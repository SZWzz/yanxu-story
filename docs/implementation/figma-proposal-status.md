# Figma 提案 × 实施状态总表（逐帧）

作者指令（2026-10-02）：**完全按照 Figma 的设计实现所有提案；先做没实现的，再逐帧复核已实现的。**

- Figma：文件 `storyIDE` / 页面 `StoryIDE · 界面重建`。**`get_design_context` 是数值与结构的唯一依据**，截图只用于验收。
- 本页是**唯一状态入口**：每帧一行，写清「设计稿要什么 → 现在是什么 → 缺什么 → 怎么验」。检查方式一律是可复现的命令，
  不写"看起来像"。
- 图例：✅ 已实现并有判据 · 🟡 已实现、仍有具名差距 · ❌ 未实现

## 0. 帧清单与状态

| 区 | 帧 | id | 状态 | 判据 / 差距 |
| --- | --- | --- | --- | --- |
| 现状 | 001 文稿工作区 | `15:321` | ✅ | 真机复刻基线，只作对照 |
| 现状 | 002 对话空态 | `15:553` | ✅ | 同上 |
| 首屏 | 101 首次打开 | `17:3514` | ✅ | 轨道（项目切换／对话分组＋计数／搜索 150＋归档下拉 62／项目内容四格／设置）、页头（空/任务名＋文稿＋⋯）、居中空态（48×48 图标底＋还没有对话＋新建对话）、输入卡片一行控制 |
| 首屏 | 102 回到工作（对话+文稿） | `17:3029` | ✅ | 同 101 ＋ 文稿页头（停靠方向／草稿树／编辑⇄预览／保存／返回任务／收起） |
| 首屏 | 103 文稿放大（写作态） | `15:2753` | ✅ | 放大态 + `dockTreeWidth` 216/收起；正文行宽回到 38 字档 |
| 首屏 | 深色 101/102/103 | `17:4376` `17:4524` `17:4762` | ✅ | token 驱动；`.scratch/ux-capture-final/*--dark.png` 逐张对照 |
| 窄屏 | 201 1024×768 | `17:4979` | ✅ | 折叠轨道 36（标记/展开/新建/四目的地/设置，各 28）；仍分栏；控制行一行（`narrow-faces.spec.ts` 量到 send 与任务类型同一 top） |
| 窄屏 | 202 768×1024 | `17:5166` | ✅ | 单栏对话面；控制行一行 |
| 窄屏 | 203 390×844 | `17:5315` | ✅ | 控制行折成两行（send.top > workflow.top）、页面级横溢 0、底栏 44px 切换条（`对话/文稿` 分段） |
| 附录A | 007 项目切换器 | `15:1793` | ✅ | 列表带服务端数的「N 个对话 · M 份文稿」、可恢复项目（认领）、新建入口（`ProjectSwitcher.test.tsx` 6 条） |
| 附录A | 008 新建项目弹窗 | `15:1849` | ✅ | 项目 ID 三态（可用/已被占用/会接手未命名项目）＋名称/说明 |
| 附录A | 009 删除项目确认 | `15:1937` | ✅ | 影响说明＋输入名字的二次确认＋服务端拒收原话 |
| 附录B | 012 停靠方向控件 | `15:2695` | ✅ | `dockSide` 持久化、分隔条左右手、单栏/放大态灰着并说明原因 |
| 附录B | 014 编辑器语法主题记号表 | `15:2970` | ✅ | 标记退 ink-3、正文唯一主角、链接 accent+下划线、行内码 inset 底、机器注释最淡、标题只加粗、当前行行号 accent+2px 标（`editor-syntax.spec.ts` 逐记号量） |
| 附录B | 016 文稿树 · 新建文稿 | `17:3354` | ✅ | 「＋」菜单（新建文稿/新建目录/导入文件…）；建完立刻进重命名态；`document-tree.spec.ts` 验服务端真有那份文稿 |
| 附录B | 017 草稿树宽度 | `17:3485` | ✅ | `dockTreeWidth` 按比例（676→216，原来恒 180）；页头 展开/收起草稿树；收起后宽度还给正文 |
| 工作面 | 204 故事资料统一卡片 | `17:5558` | ✅ | 形象图槽位（V08）＋「关联」四行式（关系/关联章节/事实/故事线）＋可见性/披露（V05）；关联明细（可编辑）保留在摘要下方 |
| 工作面 | 205 交付首屏 | `18:5881` | ✅ | 预检未通过 N 项＋问题清单、生成交付文件、已生成列表按设计列 `文件名 · 格式 · 大小 · 时间 · 下载`（后端新增 `file_name`/`byte_size`，`test_narrative_director` 有判据） |
| 工作面 | 207 文稿预览态 | `17:5801` | ✅ | `MarkdownPreview` ＋ 编辑⇄预览；`.markdown-preview` 走 bg-field 内嵌井、14px/1.625 |
| 工作面 | 208 异常状态三态 | `17:5827` | ✅ | 失败给重试、`unknown` 只给「查这一笔的落盘记录」、断线是事件流连接状态（不是回合结果） |
| 工作面 | 209 下拉展开与连接结论 | `18:6672` | 🟡 | 连接组（含 7 态裁决文案）在；**Provider 仍是文本框** —— 后端没有"列 provider"的路由，作者已裁定「待定」 |
| 工作面 | 210 检索策略 | `18:6738` | ✅ | 启用/方式/条数/故事资料/三路相对权重 ＋ **检索试跑**（方式·索引·重排·手稿/故事资料/图三条，`SettingsPage.test.tsx` 有判据） |
| 工作面 | 211 向量与重排两态 | `18:6987` | ✅ | 内置=服务端覆写的只读三格＋「不需要密钥」；远程=base url/模型/密钥/超时＋清除密钥 |
| 工作面 | 212 Agentic 检索 + 上下文预算 | `18:7100` | ✅ | enabled/provider/base/model/密钥/超时 ＋ 预算四行只读（窗口·最大输出·有效输入/输出·字符数·来源）＋ provider 密钥状态与最多轮数 |
| 工作面 | 213 模型下拉/项目/外观 | `18:7195` | ✅ | Model 真下拉（`POST /story/model-settings/models`）；项目改名（`PUT /story/project`）；外观含主题/侧栏默认折叠/文稿栏宽度/左右互换（`dockSide`） |
| 工作面 | 217 本次参考资料 | `18:8776` | ✅ | 三段式：会进入的（条数·字数·摘录·固定/排除）／被排除的（类型·id·理由，不带正文）／预算（已用/上限·缺口·拒绝引用） |
| 工作面 | 219 形象图槽位 | `18:9370` | ✅ | 四比例（3:4/3:2/1:1/1:1）、空态 72×96、上传与挂靠两步分说、只报数不报名 |
| 图谱 | 214 全项目图谱 | `18:7498` | ✅ | **力导向布图**（确定性，无随机）；节点 pill＋accent 点；边 normal=line-strong / 选中相关=accent；画布 surface/card r10 |
| 图谱 | 215 按视角人物 | `18:7855` | ✅ | `scope.limited` 虚线槽＋「身份未披露」；**指向未披露者的边画虚线**（受限记录也进布图，否则那条边没有另一头） |
| 图谱 | 216 节点侧栏两态 | `18:8058` | ✅ | 正常态：中心度＋它指向/谁指向它＋「以它为焦点看邻域」「打开资料」；受限态：「能看到的只有形态」＋「为什么看不到」＋「切回全项目」，**不给打开资料** |
| 图谱 | 深色 214/215/216 | `18:8171` `18:8426` `18:8629` | ✅ | token 驱动（`--accent`/`--line-strong`/`--color-inset`） |
| 总表 | 218 汇总 | `18:9087` | — | 提案索引本身 |

「六、已发现、这次未画」（一致性审计 / 故事时间轴与语义 / 反向链接 / 分享发布 / 标签 / 资料目录 / 备份 / 提案审核，共 25 条零调用路由）
**在 Figma 里没有设计稿**，因此不在「按 Figma 实现」的范围内；要做先出稿。

## 1. 本轮之后仍存在的具名差距（诚实清单）

1. **209 的 Provider 下拉**：后端没有任何"列出 provider"的路由（`/story/model-settings/models` 只按给定 provider 回模型清单）。
   作者已裁定「待定先」，所以 Provider 保持文本框、Model 用真下拉。
2. **边上的关系名**：设计画的是中文关系名；服务端边的 `type` 是枚举 id（`allied_with`），
   界面用 `/story/relation-types` 的 label 兜底，作者自定义的中文关系类型会显示中文原名。
3. **深色 214 的 14 处未绑定图标填充/描边**：设计侧没绑变量；实现侧一律走 token（`--accent`/`--line-strong`），
   渲染正确但两边不是同一套绑定，属于设计文件侧待收。
4. **207 的 h1/h2 横线来源**（计划 §4 未决第 1 条）：仍未查明；预览态目前没有那条线。
5. ~~未入库~~ —— 已入库：本轮全部改动提交为 **`8e86b1b`**（86 files, +7015/−684），
   `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 随之转绿
   （它量的是"这些文件进了版本库没有"，不是代码缺陷）。工作树只剩 `.agents/`、`.scratch/`、`skills-lock.json`
   三个与本轮无关的未跟踪项；`.scratch/` 是本页引用的截图与量具（证据，故意不入库）。

## 2. 验证（本轮实测，命令即证据）

```bash
npm --prefix frontend run typecheck                 # 通过
npm --prefix frontend test                          # 64 files / 849 passed
npm --prefix frontend run build                     # 通过（147 个 src 文件进摘要）
STORYIDE_PYTHON='E:\coding\StoryIDE\.venv\Scripts\python.exe' \
  npm --prefix frontend run test:browser            # 116 passed
.venv\Scripts\python.exe -m pytest -q               # 1952 passed / 15 failed / 12 skipped
.venv\Scripts\python.exe -m pytest -q tests/test_docs_anchor_check.py   # 44 passed / 12 skipped
git diff --check                                    # 通过
```

### 全量 Python 那 15 红逐条归因（没有一条是产品回归）

- **11 条符号链接特权**（`OSError: [WinError 1314]`）：`test_project_deletion_gates`(4) / `test_attachment_service`(2) /
  `test_document_workspace`(2) / `test_k01_context_baseline`(1) / `test_project_backup_service`(1) —— 非管理员 Windows 建不了符号链接。
- **4 条本机没有 `printf`**：`test_agent_bash_safety`(2) / `test_agent_rebuild`(2)。
- ~~1 条未入库~~：`test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 随 `8e86b1b` 转绿（见上）。

基线对照：动手前 1946 passed / 17 failed（其中 2 条是本轮改动引起的，已修：`story_records` 路由数 69→72、
`diff_commit` 新增 `assets` 后前端 `DIFF_COLLECTIONS` 必须跟上）。入库后 `1953 passed / 14 failed`（剩下 14 条全是本机环境类）。

### 真机截图（对照用）

- `.scratch/ux-capture-final/`：16 张（A–H × 浅深），本轮之后。
- `.scratch/ux-capture-w2/`：`narrow-201/202/203`。
- `.scratch/ux-capture-w5/`：`graph-214/216`。
- `.scratch/figma-capture/`：Figma 帧导出（101/102/002）。
- 采集工具是 `.scratch/ux-instruments/ux-current-capture.mjs`（拷进 `frontend/scripts/` 跑，**用完删**，
  否则 `frontend/` 下的未入库文件会被 Dockerfile 守卫数进去）。
