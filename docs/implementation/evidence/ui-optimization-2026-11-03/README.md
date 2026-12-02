# 十二项 UI 优化验收证据

实施 2026-11-03—2026-11-04。全部截图为隔离临时 vault 的合成故事，未调用真实 Provider；人工操作只写临时资料。作者资料未用于写入测试。

- [实施结果、范围和完整命令](../../reviews/2026-11-03-ui-optimization-progress.md)
- [测量与键盘检查](observations.json)：390px 工具栏/交付/路由边界、浅深色关系边对比、确认框焦点及关闭恢复。
- [本轮源码变化清单](source-changes.json)：对任务开始时 1248 个源文件快照逐字比较得到的 56 个新增/修改文件及最终 sha256，不以原来已脏的 Git diff 冒充本轮变化。
- [既有改动保护检查](preservation-check.json)：47 个既有文件发生本轮修改，9 个新增，另 1201 个基线源文件逐字保持；56 个最终摘要均匹配。
- [门禁结果](gate-results.txt)：最终结果及保留的失败事实。
- [完整复验命令](verification-commands.json)：前端、后端、发布路径及文档门禁的原命令。
- [本地服务检查](local-service-check.json)：重启加载新接口后健康、首页及事件重连正常；可见回合状态计数与既有未知结果保持。

## 截图

| 文件 | 检查 |
| --- | --- |
| [手机文稿](ui-opt-doc-mobile-light.png) | 390px 工具栏折行、菜单完整点击区和正文宽度 |
| [章节确认框](ui-opt-chapter-confirm-mobile.png) | 保存版本、正文节选、作者显式确认；此图拍于菜单行宽统一前 |
| [手机路由](ui-opt-routing-mobile-light.png) | 四个标签完整落入控件 |
| [深色交付](ui-opt-delivery-mobile-dark.png) | 章节问题与操作分行 |
| [深色手机图谱](ui-opt-graph-mobile-dark.png) | 缩屏后节点可见、边可辨认 |
| [浅色图谱](ui-opt-graph-wide-light.png) | 普通关系边与箭头 |
| [计划审阅](ui-opt-plan-review-wide.png) | 无需编辑即可读步骤说明与验收 |

## 本机原始日志索引

下列 `/tmp` 日志为本次实际运行输出，生命周期限本机；汇总结果保存在此目录，不把包含临时路径与运行身份的整份浏览器 trace 当作可提交夹具。

- RED：`/tmp/yanxu-ui-opt-menu-red.log`、`/tmp/yanxu-ui-opt-browser-red.log`，以及本轮设置、Plan、排序、参考层聚焦日志。
- 最终单元（含 `/plan` 调整）：`/tmp/yanxu-ui-opt-unit-plan-entry-final.log`（1782 passed）。
- 最终构建：`/tmp/yanxu-ui-opt-build-plan-entry-final.log`。
- 九个浏览器文件：`/tmp/yanxu-ui-opt-browser-focused-final.log`。
- 首轮全量：`/tmp/yanxu-ui-opt-browser-full.log`（255 passed / 9 failed，失败节点保留于门禁汇总）。
- 第二轮全量：`/tmp/yanxu-ui-opt-browser-full-final.log`（263 passed / 1 failed，分页重复点击，已修并独立复核）。
- `/plan` 入口及计划/审批/流恢复/分页：`/tmp/yanxu-ui-opt-plan-entry-browser.log`（21 passed）。
- 最终全量：`/tmp/yanxu-ui-opt-browser-completion.log`。
- 后端相关回归：`/tmp/yanxu-ui-opt-backend-final.log`（140 passed，vaultguard clean）。
- 最终发布路径复跑：`/tmp/yanxu-ui-opt-release-final.log`（19 passed / 1 failed，同一检查为 145 个未跟踪文件）。
- 含发布检查的回归：`/tmp/yanxu-ui-opt-backend-regression.log`（158 passed / 1 failed，144 个未跟踪源文件触发发行前置条件）。

无完整 Python、安装器、签名/公证或真实模型质量结论。不通过的发布检查没有用 deselect 或修改断言消除。
