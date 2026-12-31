# 章纲、剧情图与手工草稿

## 版本与大纲

全书大纲直接读取现有章纲的走向、目标、摘要、故事线。先读取章纲里的构思摘要，缺失时才展示正文摘要。采用章纲只更新构思摘要，正文摘要仍走原有确认流程。恢复旧版时按当时的内容重建章纲，避免把新版才有的场景和摘要留在旧版。

手工草稿和待选提案共用版本检查。读取和采用时都比对创建时的蓝图摘要值、已采用版本，以及章节当时依据的全书版本。旧稿缺少可核对的记录仍能阅读，须比较后另存。采用前在事务内再核对一次，传入最新版本号也不能让过期草稿覆盖新版本。

先跑新增的场景、聚合与过期草稿用例，8 个失败、1 个通过。实现后蓝图规则、采用、查询和提案的 4 个测试文件共 48 个通过。首次扩大回归时，1 条旧测试把缺少依据的草稿当成可直接采用，另有 3 条分支用例正在开发。更新了前者的有效稿样本，另测缺少依据的情形。随后重跑以下命令，216 个通过，vaultguard 未检测到访问真实资料库。

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blueprint*.py tests/test_story_plot*.py tests/test_cognition_hints_and_beats.py tests/test_chapter_summary_workflow.py tests/test_agent_blueprint_tools.py tests/test_branch_sandbox*.py --tb=short
```

## 场景往返

作者主动建图时，依次使用场景、已有提纲、完整走向。只有走向时留作一场，保留段落。单个剧情图字段上限为 4096 字，更长的走向完整保存在来源快照，可在「更多」中的「蓝图来源」对照。同步时只把所选路线另存成独立草稿。先重新读取剧情图，让服务端核对绑定的版本、原文与前章依赖，来源变化或图在别处更新时先请作者核对。

类型可留空或自行命名。行动、结果、情绪随场景保存，空字段不写入已有版本的数据，老场景的内容摘要值仍与改造前一致。同步带回首位人物、潜台词，并保留对应场景已有的悬念和故事线节点。原图继续保留其余人物、其他路线和连线。场景数量仍以章纲的 16 场为上限，不自动裁剪。

先跑映射和读写组件测试，6 个失败、18 个通过，改造后 24 个通过。再补同步时来源或图本身发生变化的测试，2 个失败、1 个通过，修复后 3 个通过。以下前端回归共 123 个通过。

```sh
npm --prefix frontend test -- src/features/plot src/features/blueprint/ChapterBlueprintFields.beats.test.tsx src/features/blueprint/BlueprintContentView.test.tsx src/lib/authorLabels.test.ts
```

## 复核与补充

- 本章排满 16 场后停止新增，仍可编辑和调整顺序。场景按钮和人物字段改用「场」计数。调整交互前 4 个用例失败，后续两组组件测试 17 个通过。
- 新建独立副本时，服务端也核对客户端明确传入的已采用版本和全书版本。旧客户端可省略版本号。先测同文异版的两个用例均失败，修复后通过，上述 Python 回归再跑共 218 个通过。
- 从已采用的蓝图或草稿建图，及从列表选择草稿重新绑定时，浏览器随请求提交所选内容的摘要值、已采用版本、全书版本和草稿修订号。服务端在写图的事务内检查，冲突时返回 409，图和来源都不改。没有传入版本的旧请求仍按原规则处理，已保存的操作回执可继续核对。手动选择「重新绑定当前蓝图与底稿」仍按作者指令绑定最新版本。
- 助手收到的场景提示和蓝图提案说明现在保留自定义类型、行动、结果和情绪，未分类以普通场景呈现。推演室的独立收敛流程未调整。
- 新增的 HTTP 和助手投影测试先有 2 个失败、旧回执测试通过，修复后 3 个均通过。前端场景来源测试先有 3 个失败、3 个通过，接入版本核对后 6 个均通过。重跑以上前端专项共 127 个通过。改动范围内的 Ruff、ESLint 和 `git diff --check` 通过。

扩大后端专项至助手宿主和原句绑定，281 个通过，vaultguard 未检测到访问真实资料库。此次专项只用隔离数据，不调用真实模型。完整回归和浏览器验收由主任务统一记录。

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_blueprint*.py tests/test_story_plot*.py tests/test_cognition_hints_and_beats.py tests/test_chapter_summary_workflow.py tests/test_agent_blueprint_tools.py tests/test_branch_sandbox*.py tests/test_chapter_plot_host.py tests/test_outline_source_binding.py tests/test_blueprint_source_binding.py --tb=short
```

## 让助手拟定大纲

蓝图工具从当前作品、会话与回合的记录核对作者原话，过滤素材、标题和引文。只有明确限定大纲的请求才启用局部更新。全书大纲仅更新 `structure`，本章大纲仅更新已绑定章节的 `outline`。普通完整蓝图提案保持原有语义。核对不到作者请求、目标不一致、缺失大纲或大纲全空时不暂存。

服务端在原有事务内处理重复调用、内容和采用版本、全书版本校验，然后用当前内容补齐其余字段，再检查合并后大小。角色声音、作者备注、人物和场景等原有内容随提案保留。审批流程不变，生成结果仍须作者审阅和采用。

新增用例最初 9 个失败、1 个通过。修正后原有叙事工具测试有 1 个因未提供可核实的作者回合而失败，改用临时作品中的真实会话与回合。随后增加「不要只更新整体结构」和同时要求改动其他内容的测试，确认 2 个误判后收紧匹配范围。以下专项最终 189 个通过，vaultguard 未检测到访问真实资料库，相关 Ruff 和差异检查通过。

```sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_blueprint_tools.py tests/test_agent_blueprint_intent.py tests/test_agent_narrative_tools.py tests/test_agent_plot_tools.py tests/test_story_seam_review.py tests/test_story_blueprint*.py --tb=short
```
