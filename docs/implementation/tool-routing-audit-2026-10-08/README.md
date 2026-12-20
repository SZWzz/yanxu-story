# 工具目录跨树核对（2026-10-08）

本会话与路由方案目标树为 `<REPO>`，main，HEAD `2d7d9c7`。这是源码工作树身份，不代表已核实某个启动中的服务。TR01 只能使用同树定义；切换工作树后先重跑 TR00。

| 文件 | 源树 / HEAD | 注册 | ask/auto 可见 | full 可见 | novel 可见 |
| --- | --- | ---: | ---: | ---: | ---: |
| [current-main.json](current-main.json) | StoryIDE / 2d7d9c7 | 79 | 64 | 65 | 48 |
| [story-graph-canvas.json](story-graph-canvas.json) | story-graph-canvas / 931e623 | 81 | 66 | 67 | 50 |
| [agent-author-workflow.json](agent-author-workflow.json) | agent-author-workflow / 7b9772f | 81 | 66 | 67 | 50 |

每个 JSON 包含绝对源根、完整 HEAD、关键源码 SHA-256、各授权模式实际可见名称、原生描述/schema 及注册/授权元数据。分类按真实 extension_of 计算，不按人工大类相加。工具 handler 为不执行 stub，不启动 app、不打开项目库、不调 Provider；仅写本目录的核对证据。

## 程序化差分

[catalog-diff.json](catalog-diff.json) 的 reference 为 current-main，compared 为 story-graph-canvas：

- 新增：get_material_detail、get_material_schema，均为 story.materials / novel / read / model_visible=True。
- 删除：无。
- 同名变化：stage_material_change 的 requires_approval、auto_commit_on_approval、risk_level、description、parameters；write_chapter 的 parameters。
- story-graph-canvas 与 agent-author-workflow 的 definitions 完全相同。
- 三棵均注册 run_bash；ask/auto 隐藏，full 可见。“66 可见中没有它”不能推出“注册表不存在它”。

source count=46 的用户清单未作输入；用户已要求忽略该文件定位。本报告不能替未提供的清单解释缺哪几个工具，不把这里确认的 A/B 两项差分当成 46→48 的差分。

current-main 的 stage_material_change 虽 handler 仅存候选，目录仍 auto_commit_on_approval=True；网关的自动提交分支使它不满足纯 propose 全链路合同。不能把另一树的 staged-only 配置直接当成当前事实，也不在本次核对中修改运行时。

## 重跑方法

每棵树在独立 Python 进程中运行 [export_catalog.py](export_catalog.py)，以免模块缓存串树。用项目 venv，cwd 必须切到被测源码根；输出目录和 label 是仅有的脚本参数。例如在 current-main 根执行：

```bash
PYTHONDONTWRITEBYTECODE=1 .venv/bin/python docs/implementation/tool-routing-audit-2026-10-08/export_catalog.py /tmp/storyide-routing-audit current-main
```

其他两棵在各自源码 cwd 下，使用同一解释器 `<REPO>/.venv/bin/python` 与脚本的绝对路径，并给不同 label。比较 JSON 的 definitions 名称集合及同名字段即可，不需要运行模型或应用服务。schema token 使用同树 estimate_context_tokens、紧凑原生 function JSON，标为 estimated，不是账单。

本次三个采集进程均 exit0。代码只读导出完成，不声明 TR00 功能实施或 Provider/产品质量验收；源码 hash 变化后本快照失效。

同次复核 current-main 有未跟踪的 backend/agent_runtime/request_budget.py 与 tool_exposure.py，早期方案所写“预算模块不存在”已被同期 WIP 改变。此次只记录存在性与当前源码，不把 HEAD 身份当成包含这些未提交文件的完整快照，不声明每次请求预算/恢复接线已验收。
