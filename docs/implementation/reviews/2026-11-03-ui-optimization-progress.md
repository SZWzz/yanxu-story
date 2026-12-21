# 2026-11-03 全前端优化实施记录

实施至 2026-11-04。来源：[十二项 UI 评审](2026-11-03-ui-full-review.md)。作者已授权实施全部优化。任务开始时工作树快照位置记在 `/tmp/yanxu-ui-opt-baseline.json`；保留其他改动、不操作 index。所有写入验收使用临时 vault，不调用真实 Provider。

## 十二项修复

| 评审项 | 实施结果与验证 |
| --- | --- |
| UI26-01 设置草稿 | 访问过的设置分组保留组件身份，隐藏分组移出可访问树；切换保留项目名、介绍、模型连接与路由草稿，不把密钥写入浏览器存储。切换项目重新建立组件身份。SettingsPage 25 项通过，手机浏览器验证草稿仍在。 |
| UI26-02 文稿工具栏 | 主操作折行；蓝图、讨论、审阅及状态放入“本章操作”。390px 菜单操作行宽 238px，全部在视口内；点击正文、完成跳转、Escape 可关闭，长提示可换行。DocumentDock 9 项通过。 |
| UI26-03 启用计划 | 控制 schema 已存在但 `project_not_enabled` 时允许作者显式启用，重复启用保持幂等，部署禁用等情况不被绕过。HTTP 反例由 409 转为通过，浏览器从普通会话启用并提交候选通过。 |
| UI26-04 手工完成章节 | 文稿、蓝图、交付接入“确认本章完成 / 恢复写作”。确认框读取保存版本并显示正文节选，未保存或保存待确认时阻止操作。新增项目隔离、版本校验和幂等回执端点。状态、Story Commit、回执同事务，不重写正文或正文 revision。浏览器完成五章、生成交付文件、刷新保留通过。 |
| UI26-05 交付说明 | 窄容器将问题说明与操作分行，长标题可换行；390px 说明宽由 31px 增至 248px，按钮在容器内。 |
| UI26-06 图谱缩放 | 监听画布尺寸，尺寸变化导致选中节点离开可见区时适配；正常可见的平移保持。独立缩屏反例通过，既有真实连线交互也通过。 |
| UI26-07 关系边 | 普通边与箭头使用独立语义变量，浅深色实测对比度约 5.94:1 / 5.64:1。使用浏览器 canvas 转为 sRGB，兼容 oklch 返回值。这里只验证局部图形，不宣称整站可访问性认证。 |
| UI26-08 章节顺序 | 前端文件树与后端章节序列均支持中文及阿拉伯章号自然排序；一、二、三、七、十顺序一致，处理前导零和确定性的重名排序。交付浏览器闭环核对章节顺序。 |
| UI26-09 路由选项 | 四项等分并允许标签换行；390px 控件宽 274px，末项 right=352，控件 right=354，无局部越界。 |
| UI26-10 未启用计划 | 按作者追加决定，普通会话完全隐藏未启用提示与空计划栏；通过 `/plan` 才进入拟定或启用说明，取消后隐藏。已有计划继续显示。首页命令只建立会话，不发送模型请求、不提交候选或自动执行。 |
| UI26-11 错误表达 | 主行显示可换行的人类语言，技术码进入折叠的“错误诊断”；保留配置模型恢复入口及失败、取消、未知状态边界。浏览器验证诊断默认隐藏、展开可查且没有伪造成功。 |
| UI26-12 审批内容 | 计划卡可只读展开“步骤说明与验收”，展示权威候选的 instruction 和验收内容，不必先进入编辑。预算项采用中文标签，原服务端合同不变。 |

## 额外修复与测试维护

核心实现入口：`backend/author_chapter_status.py#change_author_chapter_status`、`frontend/src/features/chapters/ChapterStatusAction.tsx#ChapterStatusAction`、`frontend/src/features/settings/SettingsPage.tsx#SettingsPage`、`frontend/src/shell/DocumentDock.tsx#DocumentDock`、`frontend/src/domain/tree.ts#compareEntries`、`frontend/src/features/graph/StoryGraphWorkspace.tsx#FitGraphOnScope`、`frontend/src/features/agent/plan/PlanPanel.tsx#PlanPanel`。

- 键盘继续编辑创作要求时关闭旧参考浮层，避免遮挡 slash 选项；新增失败单元反例后修复，既有作者模式浏览器用例恢复通过。
- 新增 UI 使用已有间距、字号、圆角和颜色令牌，修复涉及界面的设计守卫违例；六个设计守卫文件共 52 项通过。
- 单元基线为 1742 passed / 25 failed。修正旧文案、异步加载/导航、真实视口夹具与当前工具分组定位；取消动作在实际承载按钮的 Composer 中验证，仍检查只请求取消、不假造终态。没有删除失败测试或将它们改为 skip。
- 浏览器首轮全量为 255 passed / 9 failed。逐项修正旧 Provider 诊断可见性、工作流异步受理、覆盖原生 radio 的可见标签、审批 portal、共享夹具分页与确认框关闭动画时序、预算中文标签和编辑按钮可访问名称。保留审批前不写、审批后只写一次、真实持久化、后端数量和刷新恢复等业务断言。针对九个文件复核为 51 passed。第二轮全量保留 263 passed / 1 failed：分页按钮仍在加载时被重复点击。补等待列表增长或按钮消失，并在测试内建立 22 个会话主动覆盖分页；最终全量 265 passed。

## 作者追加的入口调整

2026-11-04 作者指出“执行计划（未启用）”也不应常驻，应由 `/plan` 进入。新增三个失败反例后实施：未启用及已启用但空计划的普通会话均隐藏；英文命令可匹配，命令本身不残留在待发正文。首页首次建会话的入口意图只保存在内存，按 project/session 匹配并消费，切会话重新建立计划组件身份。未自动授权或调用模型。

## 验证

| 命令 / 范围 | 实测结果 |
| --- | --- |
| `npm --prefix frontend test` | **168 个文件 / 1782 passed**，0 failed，0 skipped；26.47s（含追加入口调整）。 |
| `npm --prefix frontend run build` | 通过，含 typecheck；348 个生产文件通过 source map 检查，摘要记录 394 个源码文件。 |
| `npm --prefix frontend run test:browser --` 九个受影响 spec | **51 passed**，1.3m。 |
| `/plan` 入口、计划、步骤审批、事件恢复、分页五个 spec | **21 passed**，1.3m。 |
| `npm --prefix frontend run test:browser` 最终全量 | **265 passed**，0 failed / 0 skipped；10.7m，包含追加的 `/plan` 首页场景。 |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` + 状态、Plan HTTP/能力、story state/API、章节工作流/API、bootstrap 八个文件 | **140 passed**，19.14s；vaultguard clean；一个既有 Starlette 弃用警告。 |
| 排序及仓储/蓝图等相关回归 | **182 passed**（与上行有交集，不相加）。 |
| 含 `tests/test_release_paths.py` 的回归 | **158 passed / 1 failed**。`test_dockerfile_only_copies_files_a_clean_checkout_has` 检出 Docker COPY 来源内 144 个未跟踪文件，含此前工作与本轮新增文件。这是待纳入版本控制的发行前置条件，不以修改断言、暂存其他改动或剔除失败掩盖。 |
| `tests/test_release_paths.py` 最终单独复跑 | **19 passed / 1 failed**；同一 Docker 来源检查现为 **145 个未跟踪文件**（追加了计划入口内存状态文件），未操作 index。 |
| `git diff --check` | 通过。 |

RED 证据包括设置草稿丢失、Plan 启用 409、手工状态入口缺失、中文章序、参考浮层遮挡以及菜单点外部不关闭。隔离浏览器初始布局为 5 failed / 1 passed，另有图谱缩屏独立失败；修复后的七个原场景及追加的 `/plan` 首页场景共八个浏览器场景均通过。日志与截图索引见[证据目录](../evidence/ui-optimization-2026-11-03/README.md)。

## 范围与限制

当轮本地临时验证服务（端口 8765，非默认端口）已重启加载该轮实现，`http://127.0.0.1:8765/` 可用；健康检查和首页通过，新增状态接口已注册，既有事件流自动重连。重启前确认无活动回合，重启后可见回合状态计数一致，既有未知结果保持。没有在作者项目上测试状态写入或模型执行。

本轮为十二项 UI 问题的实施和相关后端流程修复。没有将完整 Python、安装器、签名/公证、真实 Provider 文学质量或发布验收视为完成。既有 `outcome_unknown` 不被自动改写；人工完成章节仍需作者逐次确认。完整发行仍需将应交付的新增文件审查纳入版本控制后，在干净检出中复跑发布门禁。

最终收口：源码摘要 56 项全部匹配，16 项本地文档链接及 7 项符号锚点通过；工作树空白检查通过。临时验收服务与浏览器已关闭，本地作者服务保留运行。
