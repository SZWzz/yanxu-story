# 蓝图 Figma 实现（2026-10-07）

作者要求将蓝图改为当前 Figma 的样子。当前页面为 `StoryIDE · 前端精修 2026-10-06`，
全书稿 `19:2248`，章节稿 `20:2645`，状态条三态说明 `19:2472`。

## 设计依据

按 sectionPlan 读取工作面 `19:2354` / `20:2751`，再完整读取页头 `19:2355`、
目录 `20:2522` / `20:2756`、标题 `20:2591` / `20:2882`、全书三组
`20:2603` / `20:2614` / `20:2625`、章节三组 `20:2896` / `20:2907` /
`20:2915`、章节元信息 `20:2892` 与状态条 `20:2638` / `20:2925`。
外层与内容卡本身的样式另行读取，未从截图估算尺寸。

- 工作面留白 20px、主体间距 16px，目录 280px。
- 全书项 44px、章行 36px，选中 surface 底色和 2px 左侧 accent 边线。
- 内容卡 surface、10px 圆角、24px 内边距；三组间距 20px、组头间距 8px、字段间距 12px。
- 字段 field 底色、10px 圆角、纵向留白 14px、横向 16px、标签与正文 6px。
- 全书分「立意／故事／执行」，执行两列；章节分「本章目标／怎么写／备注」。
- 底部状态条 44px，版本与提案默认收起；目录 2px、搜索/建章控件与字段 6px 间距
  是该稿明确的半格例外，scale guard 限定文件、类名和次数。

`component_map` 确认 React/TypeScript/Tailwind v4，设计没有组件实例。复用 Button、
BlueprintEditor、BlueprintReferences、ProposalReview、History 与既有成果/审稿 owner。
`token_map` 从 `src/design/globals.css` 读取，复用语义颜色/圆角/字阶与双主题 page-v2。
忽略字号→字体族、控件高度→圆角等语义错配；间距使用 Tailwind 刻度。
Figma 正文为 14px，项目正文保留已批准的 15px/1.75；色板的已有数值漂移保留。
主动作浅色使用 accent-ink 底、深色 accent/canvas，与资料页修正一致。
`icon_map` 无本地 SVG 命中，继续使用已安装 Iconoir 的 Plus/Search/Page/箭头。
两根 motion coverage complete，分别 236/232 节点，均没有动画；没有图片资产需要导出。

没有对应窄屏画板。根据当前产品合同推导：以工作面可用宽度 768px 为两栏门槛，
使用容器查询，避免文稿挤压或折叠侧栏改变布局判据；窄屏显示原生选择器，目录/建章
按需展开，字段单列、整块内容可滚动。窄屏数值与行为是项目适配，不声明来自 Figma 手机稿。

## 行为边界

内容仍来自真实当前蓝图；填写计数由六个全书字段推导。目的、目标清单、情节节拍和
作者备注均完整保留，不因设计示例没有目标/提纲而丢弃现有内容。章节元信息仅显示
现有 DTO 提供的人物、故事线和引用数，不伪造示例的字数或上次采用时间。
目录搜索只筛已加载章节，分页未完时使用「已读」并保留加载更多入口。

编辑后阅读字段被工作副本表单替换；保存入口只在编辑时出现。保存与采用仍是分开的
原有动作。章节阅读态按设计仅显示编辑与打开正文，采用动作在编辑态可见。
引用为空时收起空引用提示；缺失引用和真实引用继续显示并使用原有核验/移除流程。
创作来源、成果和审稿收进版本与提案，沿用原有数据读取与操作。

提案状态由已有 ProposalReview 的实际读取汇报，不增加一套请求。只计 proposed，
分页未读完保留 hasMore；读取中与失败显式显示，不把失败显示为 0。摘要按项目/作用域
限定，其他章的迟到结果不成为当前摘要。长版本显示前后片段，完整值保留在 title。
没有修改后端、实际 vault、模型配置或作者现有资料，未运行真实 provider canary。

## 验证

目录搜索/返回全书的新聚焦测试先 RED；状态条读取失败的新测试限定 summary 后先 RED，
修复后 GREEN。最终相关单元测试、构建与浏览器结果记在进度文件；截图由临时 vault
中的独立测试项目生成。已对照 Figma 检查 1440×900 全书/章节与 390×844 浅深色画面。

首次浏览器批次 17 passed / 1 failed / 1 interrupted：新视觉测试误用共享默认项目，
使后续空态验收读到已采用内容；完整来源链仍在等旧的未展开入口时主动中止。
视觉测试改为独立项目，空态断言改为当前设计的真实填写计数，来源与 Provider 恢复
用例显式展开版本区后重跑。中止后核对仅原来的 8765 临时验证服务（非默认端口）存活，无测试服务残留。

不声明逐像素一比一或全项目测试通过。保留用户先前修改；未暂存、提交或推送。

最终结果：

- `npm --prefix frontend test -- --run src/features/blueprint src/design/scale-guard.test.ts src/design/typography.test.ts`：14 文件 **109 passed**。
- `npm --prefix frontend run build`：exit0（包含 typecheck），仍有已有大 chunk warning。
- `npm --prefix frontend run test:browser -- blueprint-layout.spec.ts blueprint-recovery.spec.ts blueprint-provider-recovery.spec.ts blueprint-workflow.spec.ts`：18 passed / 1 failed。
  失败为视觉用例刷新后未重选独立测试项目；恢复/工作流全部 18 项通过，完整来源链 8.9s。
  修正用例后 `npm --prefix frontend run test:browser -- blueprint-layout.spec.ts`：**1 passed**。
  最终累计 19 项蓝图浏览器用例全部通过；各批均使用临时 vault，本地 stub Provider。
- `git diff --check`：通过。没有运行后端或全量前端测试；本轮不涉及后端。

13 个设计 section 基线保存到 `.figwright/snapshots/`；经渲染确认的 page→page-v2
按值映射记入 `docs/figma-token-map.md`。日志及最终截图复制到
`/tmp/blueprint-figma-20261007/`，为临时证据，不入库。实际项目 719px 蓝图入口已刷新
并检查，仅导航和只读核对，没有保存或采用任何作者内容。

## 章节三点菜单与可恢复删除（2026-10-07）

按作者浏览器批注，在每条真实章节右侧增加常显三点入口，提供「打开正文」与
「删除章节」。选中底色与边线覆盖整行及按钮；菜单使用 portal 避开目录滚动裁切，
支持方向键、Home/End、Escape 返回触发按钮及外部点击关闭。

删除使用原有 `trashPath` 文稿回收接口。原生模态确认说明正文、蓝图及历史的影响；
取消/Escape 先关闭原生模态，再恢复三点按钮焦点。尚有本章蓝图/正文未保存内容、
in-flight/unknown/sync hold 或本地恢复稿时拒绝提交，不丢弃任何作者输入。
干净且已回收的正文关闭其现有编辑面；当前章删除成功后返回全书并刷新目录。

后端目录只过滤同项目里已明确回收且没有同路径 live 文稿的路径，保留章节、规划、
修订和提交记录。恢复后相同章节 ID 与蓝图重新出现；外部丢失文件仍可核对。
回收过滤在生成分页 fingerprint 前执行，所以回收/恢复使旧游标失效。
只读 helper 不初始化文稿表，旧 vault 缺表/缺回收列时仍能读目录。

网络中断、408、5xx 和损坏的成功回执都报告未知，禁止重复删除。待核对 operation
在本地 sessionStorage（项目、章节、路径分键）及会话内缓存保留；关闭确认再打开，
只能读取原 operation。查询 running/unknown/not-found 时继续待核对，明确 failed 后
才允许新尝试，applied 后刷新目录。没有新增删除端点或数据库迁移。

菜单入口、目录回收过滤与不可靠删除回执均先 RED 后修复。最终验证：

- `npm --prefix frontend test -- --run src/features/blueprint src/services/documents.test.ts src/state/tree.test.ts src/components/tree/DocumentTree.test.tsx src/design/scale-guard.test.ts`：**208 passed**。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blueprint_service.py tests/test_story_blueprint_api.py tests/test_document_workspace.py tests/test_http_documents_router.py tests/test_backend_bootstrap.py`：**173 passed**；vaultguard clean，无测试触碰实际 `data/.storyide`。仅已有 AnyIO 弃用提示。
- `npm --prefix frontend run build`：exit0（typecheck + production bundle），已有大 chunk warning 保留。
- `npm --prefix frontend run test:browser -- blueprint-chapter-actions.spec.ts blueprint-layout.spec.ts blueprint-recovery.spec.ts blueprint-workflow.spec.ts`：**20 passed**，临时 vault / 本地 stub。覆盖确认与取消、1149px/390px 菜单与弹窗、回收/恢复不改历史、丢回执不重发、本地稿保护、原有恢复及完整来源工作流。
- `git diff --check`：通过。

中途浏览器启动发现 document_store 与 story_state 的冷启动循环导入，改为运行时
局部导入后通过 bootstrap 与独立服务启动。新增单测后的第一批浏览器被源码摘要守卫
拒绝，重新构建后执行。浏览器还复现原生 dialog 未关闭时无法恢复焦点，以及旧章名
模糊匹配同时命中三点按钮；分别修复关闭顺序和章按钮 exact 定位，最终重跑通过。

证据 `/tmp/blueprint-chapter-actions-20261007/`。当前项目会话列表的 attention 为
unknown、failed 与空，未显示执行中；按原命令重启当轮本地 8765 临时验证服务（非默认端口），health 与蓝图目录
均 HTTP 200；当前项目仍有原来一章，
仅刷新、选择章节和展开三点菜单，没有删除实际项目内容。未运行真实 provider canary，
未暂存、提交或推送。
