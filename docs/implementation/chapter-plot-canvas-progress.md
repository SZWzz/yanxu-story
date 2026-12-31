# 章节剧情图前端实施记录

本页记录右栏编排器及其接口的聚焦测试。工作区导航、服务端权限、任务派发与整体验收另由集成记录覆盖。

## P10 · 顺读、全章和关系图（2026-12-31）

- `PlotEditor` 只记录当前读法与定位。三种读法从同一个 `PlotBuffer` 读取选用路线，沿用原来的场景编辑、撤销、保存、锁定、局部重推和起草操作。顺读和全章共用 `PlotReading`，没有新的持久化字段。点击建议数才打开相应批注。
- 默认按讲述顺序读行动和结果。展开可核对目标、难处、因果和呼应。普通相邻关系不显示成因果。全章按结果、行动、目标依次取已有文字，点击标题回到顺读，点击场次可多选和调序。空场可对照前后场和定位补写。键盘跳场后焦点在目标场景，收起保留滚动位置。移出与复制专属场景不会留下错误定位。
- 关系图沿用 React Flow、原有布局存储与「适配」。初次打开按选中场景或章首聚焦，画面先保证字能读清。只点实线加号才插场。相邻章沿用原有承接卡和来源，摘取章末、章首各至多 60 字，去掉重复标题，完整核对入口保留。
- `npm --prefix frontend test -- src/features/plot/PlotWorkspace.test.tsx src/features/plot/PlotAudit.test.tsx --maxWorkers=2` 改前 14 项失败。承接卡与关系图各有 3 项新增检查先失败。追加滚动位置、空场与重复章名共 3 项，再补跳转焦点、移出与专属场景共 4 项，均先复现后修复。`npm --prefix frontend test -- src/features/plot --maxWorkers=3` 最终 98 项通过。
- `npm --prefix frontend test -- --maxWorkers=3` 首轮两个样式约束失败。统一使用现有 15 像素正文字级和四点间距后，`npm --prefix frontend test -- src/design/scale-guard.test.ts` 15 项通过，全量 270 个文件、2,884 项通过。涉及的前端源码、测试与浏览器脚本均通过 ESLint。详见[联调记录](chapter-plot-host-progress.md)。

## P1 · 编辑、保存与恢复

- `npm --prefix frontend test -- src/features/plot/editor.test.ts` 初次运行因缺少编辑模块失败。恢复测试先复现剧情图副本被识别成文稿。补齐纯函数及副本类型后，`npm --prefix frontend test -- src/features/plot/editor.test.ts src/domain/recovery.test.ts` 通过 22 项。
- `npm --prefix frontend test -- src/features/plot/services.test.ts` 先因缺少服务模块失败，再通过 11 项，覆盖项目与章节校验、冲突、结果未知、确认参数和发送前冲刷。
- `npm --prefix frontend test -- src/features/plot/buffer.test.ts` 先因缺少编辑缓冲模块失败，再通过 4 项，覆盖在途修改、操作号核对、恢复冲突、输入法与确认互斥。

## P2 至 P4 · 实时画布、局部推演与版本确认

- `npm --prefix frontend test -- src/features/plot/PlotWorkspace.test.tsx` 先因入口缺失失败，再通过 6 项。覆盖定位节点、保存后引用、输入法、列表编辑、实时批次保留视图、不同会话另存、建议与确认分离。
- `npm --prefix frontend test -- src/features/plot src/domain/recovery.test.ts src/design` 首轮集成通过 141 项。类型检查期间，平行改动中的会话标签和对话输入框曾出现重复声明，已交集成负责人处理。
- 补充回归 `npm --prefix frontend test -- src/shell/useDraftRecovery.test.tsx src/features/plot`，先观察到 5 处失败，分别是其他标签清除副本、断网无法按原号重试、冲突未提供比较、已删除节点仍能引用、文稿栏混入非文稿草稿。修复后通过 41 项。
- 浏览器反馈首次定位留白不足、关系线遮挡顺序加号，待审卡未及时刷新。补充 `npm --prefix frontend test -- src/features/plot/PlotCanvas.test.tsx` 先验证初始适配缺失，后通过 1 项。增加首帧适配和回折连线，改图、新建和处理建议后通知对话更新。

## P5 · 备选路线与沙盒

- `npm --prefix frontend test -- src/features/plot/projection.test.ts` 初次因缺少投影模块失败，补齐后通过 3 项。只从选用路线映射蓝图节拍，超过 16 场拒绝同步，导入沙盒使用独立节点和路线，设备布局剔除非坐标数据。
- 增加新建时断网、跨项目切换和关闭面板后继续引用两项用例。首次验证缺少原操作重试、面板关闭后返回旧版。修复后 `npm --prefix frontend test -- src/features/plot/PlotWorkspace.test.tsx` 共通过 9 项。

## P6 · 作者说明与回归范围

- [剧情图作者指南](../guide/chapter-plot.md) 按实际界面写明人工编排、局部推演、候选应用、版本恢复、重试和逐章连写。这里的前端测试不调用外部模型，不代替集成负责人记录的全量检查与真实浏览器验收。
- 补测起草结果未知时，首次发现界面仍允许改图。补齐只读限制、原回合核对和重新关联后的恢复路径。并行高负载下列表操作测试曾超过默认 5 秒，改用精确的按钮文字定位，补充组件交互测试时限。独立模块调整前，聚焦验证通过 160 项、类型检查与修改文件的静态检查。

## 作者追加要求 · 独立模块与简化画布

- `npm --prefix frontend test -- src/features/plot/PlotWorkspace.test.tsx src/services/projects.test.ts` 先复现首屏长表单、缺少收纳入口和删除项目后本地副本残留。调整后，初始视图只显示图名与状态、主要画布、场景标题、常用动作和常驻确认栏。通过「详情」「更多」、底部路线名分别展开场景字段、版本与来源、分支操作。连写和选章由独立模块提供。
- 仅在服务器删除成功且回执对应同一项目时清理该项目的剧情布局、视口、操作号和恢复草稿。失败、缺少有效回执或同名前缀的其他项目保留副本。删除成功后旧编辑器不能再次保存。浏览器禁用本地存储时，项目的服务器删除结果照实返回。
- 新组件的首轮验证期间，独立宿主还未创建，目录用例出现缺少模块。拆开运行后，画布、编辑和项目生命周期用例共 43 项通过。修改文件的静态检查通过。集成检查曾发现宿主对话工作区超出行数预算，已反馈给宿主负责人。
- 宿主完成收拢后，`npm --prefix frontend test -- --maxWorkers=2 src/features/plot src/services/projects.test.ts src/shell/useDraftRecovery.test.tsx src/domain/recovery.test.ts src/design` 通过 23 个文件共 168 项，`npm --prefix frontend run typecheck` 通过。

## 作者选定来源与会话切换

- 先用 `npm --prefix frontend test -- src/state/agent.test.ts src/features/agent/Composer.test.tsx -t '选定来源|原始来源快照'` 复现 6 项失败。另补测预览中重选来源、同一会话编号跨项目切换、原请求重试及待发送消息隔离。复现了旧请求能在错误项目重发，以及待发送内容在另一个项目显示的问题。
- 提纲、采用蓝图和修稿候选按项目与会话保存，预览和发送读取同一份来源、目标章节和工作范围。切换会话再返回会恢复该选择。手动移除只清除来源，作者的输入保留。预览期间换来源需重新发送，重试仍使用原请求，旧请求成功只清理自身的选择。
- `npm --prefix frontend test -- --maxWorkers=2 src/state/agent.test.ts src/features/agent/Composer.test.tsx src/features/agent/Timeline.test.tsx src/features/blueprint/BlueprintWorkspace.test.tsx src/features/blueprint/WorkflowSourceSelection.test.tsx src/features/plot src/design` 通过 413 项，另外 1 项等待斜杠菜单技能加载超时。单独执行 `npm --prefix frontend test -- --maxWorkers=1 src/features/agent/Composer.test.tsx` 全部 84 项通过。补齐待发送消息的项目字段后 `npm --prefix frontend run typecheck` 通过。修改文件静态检查无错误，消息列表原有两处钩子依赖提示仍在。
