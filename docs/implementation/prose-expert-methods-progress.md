# 两位正文审读专家

2026-12-31。两份方法和示例均为项目原创，附项目自有技能所用的 MIT 许可和出处说明。方法可以直接用于已提供的片段，只声明读章和列章节两项工具。没有新增写入权限。

| 方法 | 具体判断 |
| --- | --- |
| [去 AI 味专家](../../skills/expert-deai/SKILL.md) | 信封封好又揭开，读者已能看出迟疑。试着停在抽出合照的动作上，比较删去解释会损失什么。避免误删故意的重复。只问原因时只做诊断，不鉴定作者身份。 |
| [文风一致性检查专家](../../skills/expert-style-consistency/SKILL.md) | 祖母忽然用上客套话，可能是在学孙女的新上司。对照指定样章或可比的前文，各引一处原句，先看人物、视角和情境。缺原文时指出还需要什么。 |

## 目录与打包

1. 先跑 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_expert_skill_{content,notices,packaging}.py tests/test_story_skill_consolidation.py --tb=line`，8 项因目录、路由、许可和打包清单缺失失败，另 37 项通过。技能加入目录后 45 项通过。加测注册表与内置目录精确对应，复现了技能已能阅读但角色尚未登记的问题。登记完成再跑全部 47 项通过，作品库保护检查无异常。
2. 只有选中的方法进入技能索引。测试现在比较完整标识，确保能区分 `expert-style` 与 `expert-style-consistency`。两份正文按入口文件剥去头部和首尾空白，含来源链接分别为 516 和 543 个字符。
3. 用 `.venv/bin/python scripts/skill_package_install_proof.py --evidence "$tmp_report"` 在仓库外打包、安装和加载，两次均通过。22 个内置技能均可读取，37 份专家资源通过应用接口核对。131 个资源文件与源码一致，没有漏装或多装。实测报告使用临时文件，未覆盖仓库里的历史验收结果。

## 技能与执行回归

在 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard` 下运行 `tests/agent_runtime/test_read_first_batch_readiness.py tests/test_agent_skills.py tests/test_agent_tool_skills.py tests/test_skill*.py tests/test_expert_skill_execution.py`，手选功能开发中有 1 项未明确提示技能停用，其他 169 项通过。待分派逻辑接入后分组复跑，首批工具与技能 148 项、专家执行 22 项全部通过。覆盖 7500 上下文预算、项目同名技能、隔离调用与停用复查。使用隔离环境和测试模型流，未访问真实作品库或调用线上模型。相关测试和打包脚本的 Ruff 检查通过。
