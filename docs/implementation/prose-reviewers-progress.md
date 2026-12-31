# 正文审读专家

2026-12-31。参见[作者操作](../guide/agent.md#审读本章或选段)、[方法和安装包](prose-expert-methods-progress.md)、[选择与技能开关](prose-expert-ui-progress.md)。

## 分工与权限

- 去 AI 味专家只说明文字给人的读感和可以保留的作者声音，不推断生成来源。文风一致性检查专家优先使用指定样章，必要时查可比前文，要求两处原文和场景依据。文学编辑仍负责一般遣词、对白和节奏。
- 主执笔按需选择，两种方法也能固定到自定义助手。作者可以点名或在指定协作中勾选这两位。发送后选择恢复默认。每人最多三次请求，只能读章节及目录，不参加剧情图自动审查或分别推演。触发多人协作后，两种正文分工优先于泛化的文风、衔接标签。已禁用的专家无法通过旧名单重新启动。
- 点名使用剔除引文和核实过的资料标签后的指令副本，正文保持原样。只在授权的作者或项目视角给这两位传递编辑器选段和核实过的引用章节编号。不带入蓝图、其他成员的结论或无关资料。保留原有子任务领取、取消、追问和只读结算机制，未增加写入或另起模型循环。

## 回归与真实模型

- 内置注册、模型发现和停用复查首次 5 项失败。点名、明确邀请两人、选择入口、引文与章节引用首次 7 项失败。按需调用丢失编辑器选段另有 2 项失败。修复后分组运行 25 项全部通过。
- 使用第二章、第三章和项目数据库的隔离副本，经 AgentService 调用已配置的实际模型。请两位审读第三章，以第二章为样章。去 AI 味专家读取第三章，约 30 秒交付。文风一致性检查专家同轮读两章，约 58 秒交付。各用两次模型请求。主执笔在第 107 秒完成汇总。正文逐字节比对一致，未生成写入或候稿。原工作区不留这次测试对话。
- 对照实际原文时发现一个辅助例句更换了人称。收尾后对本次提供的材料和成功读章的返回值进行短引比对。保留原模型归档，在交付意见中标注「引文待核对」，同时写入现有未核对列表。不回读新稿，不追加模型请求。此提示只检查前 40 处匹配的 4 至 160 字中文短引。使用「」的原句和明确标出来源的双引号短句参加核对，建议改法和一般概念引号尽量排除。不能验证引文的归属、相关性或文学判断。
- 先复现人称错引、点名前后无空格、按专长选择的 6 项失败。回放发现初版还标注了建议和概括，补测 1 项失败，收窄后 4 项通过。重放同一批模型回复，保留两处确实没有逐字对应的提示。补测正在审读的活动提示和否定邀请，2 项先失败，修复后相关分组 6 项通过。
- 命令使用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`。首轮综合检查 392 项通过，未访问原始库。前端 `npm --prefix frontend test -- --maxWorkers=3` 289 个文件 3258 项通过。首次 `npm --prefix frontend run build` 和 `npm --prefix frontend run test:browser -- creative-team.spec.ts -g 正文审读` 通过，模拟供应商仅用于浏览器回归。后续并行工作区更新了草稿对比等组件，旧包被构建检查拒绝，保留并行改动重新构建。ESLint 首次提示浏览器测试未使用会话变量，增加一次会话只有两个子任务且汇总完成的断言后通过。

## 最终复验

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_creative_team.py tests/test_agent_expert_dispatch.py tests/test_expert_skill_*.py tests/agent_runtime/test_expert_profiles.py tests/test_agent_skills.py tests/test_skill_readiness_agent_service.py tests/test_story_skill_consolidation.py tests/test_agent_settings_v2.py tests/test_agent_session_metadata.py tests/test_backend_bootstrap.py tests/test_readme_docs.py tests/test_frontend_api_paths.py tests/test_story_state.py tests/test_story_api.py tests/agent_runtime/test_child_transcript_archive.py tests/agent_runtime/test_child_author_messages.py tests/agent_runtime/test_read_first_batch_readiness.py tests/test_agent_plot_reviewer.py --tb=short` 共 476 项通过，库访问守卫无记录。
- `npm --prefix frontend run build` 和 `npm --prefix frontend run test:browser -- creative-team.spec.ts automatic-experts.spec.ts plot-audit-retry.spec.ts` 完成，5 项通过。包括按需委派、指定两位专家、回看原对话及原剧情图超时后的恢复。相关文件 Ruff、ESLint 和 `git diff --check` 通过。
- `scripts/docs_anchor_check.py` 未识别到代码锚点。另检查 5 份相关文档中的 26 个本地链接，目标文件均存在。当前项目服务确认没有正在执行的任务后重新加载，健康检查就绪，源码未过期。实测默认项目的按需邀请名单包含两位专家。第二、三章与试读前的副本逐字节一致。
