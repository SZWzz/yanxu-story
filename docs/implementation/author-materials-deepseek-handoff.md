# DeepSeek实施交接：面向作者的故事资料库

日期：2026-10-05。状态：**实施指令模板已编制，AM00–AM23全部未执行。**

实施依据：[完整实施方案](../superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md)；产品语义：[设计方案](../superpowers/specs/2026-10-05-author-materials-experience-design.md)。

将下面整段复制给能访问StoryIDE仓库的DeepSeek执行器。若执行器不在当前机器，将两份方案、本文和仓库工程说明一并提供；未提交的方案不会随远端checkout自动出现。

```text
请实施StoryIDE面向作者的故事资料库改造，完整执行AM00–AM23。

仓库当前工作目录：<REPO>。若你的执行环境路径不同，以实际checkout为准。

先完整阅读：
1. AGENTS.md及其引用的RTK.md。
2. docs/DEVELOPMENT.md，特别是当前状态与最近记录。
3. docs/superpowers/specs/2026-10-05-author-materials-experience-design.md。
4. docs/superpowers/plans/2026-10-05-author-materials-experience-deepseek-plan.md。

目标是作者日常查阅与轻量维护。范围包含人物、地点、组织、势力、物件、世界、世界规则、术语八类预设，以及项目自定义资料类型、属性、模板、复制与可选AI候选。列表重点可以是任何类型，不预设男女主角。详情先阅读，已填字段清楚可见，空字段隐藏但可补充，关系/剧情/知情在需要时进入。

默认单实施者，按计划依赖顺序推进。先AM00建立最新基线；AM01–08完成预设资料体验；AM09–19完成默认仅作者查阅的自定义类型/字段/模板；AM20–23完成复制、候选采用和整体验收。不要跳过范围与生命周期门先发布自定义类型UI。不要每完成一项就停下来询问是否继续；只有无法从代码和明确合同解决的实质冲突才报告证据并请求作者决定。

当前共享树包含其他专项未提交修改。先检查分支、HEAD、状态及适合的隔离checkout；不reset/clean、不覆盖作者或其他实施者WIP。若采用worktree，准确携带本专项尚未提交的设计/计划，并核对来源；不要把本任务未授权的运行时WIP猜补进新树。编制时HEAD 94d0523仅是历史定位信息，不要求回退。

.codegraph存在时先用CodeGraph定位/读取代码。复用当前backend.main:app和frontend/src，不恢复旧运行时，不重建第二个产品。

每个行为任务先写真实RED测试、运行并确认目标行为失败，再最小实现并运行GREEN与受影响回归。环境错误不算RED。临时SQLite和完整替换runtime/config/context的TestClient夹具必须位于临时vault；使用TestClient、启动或配置的任务运行vaultguard。浏览器使用现有Playwright临时vault配置，先build，禁止连真实作者项目。Python使用项目venv；Windows与POSIX等价命令见计划第8节。

自定义类型用稳定type_id，默认generic承载；选择预设档案方式须明确。类型显示名不能进入kind枚举。类型改名保ID，使用中类型/选项只停用；新建、属性、关系端点、列表、备份/恢复和Markdown全部project_id隔离。标签/重点有独立版本，不改变正典和AI优先级。

保留简介、人物目标和经历、旧kind/实体ID与来源。世界规则继续专属档案；地点/组织/物件等有自己的查阅内容。关系有唯一权威来源，参考属性不自动创建成员/持有关系。读者揭示、人物知情、模型范围分别维护，不能用一个首次出现章节替代全部语义。

新增普通资料、自定义类型条目和扩展属性首版仅作者查阅。保护必须覆盖全文Markdown、read_file、搜索、RAG、历史、摘要、引用和缓存指纹；不能只过滤DTO。新表必须在能力开放前登记迁移、项目删除、显式删除、tombstone、快照差分和真备份恢复。新数据不要塞进metadata绕过领域规则。

AI阶段复用现有Agent与提案/审阅流程，不新增Provider循环。生成只产生pending候选；采用前由作者逐项选择、校验版本和预览hash；成功保留Story Commit与来源状态。模型不可用不阻塞手工资料维护。真实Provider/canary保持未运行；计划测试用注入依赖，不伪造真实模型成功。

保存冲突、超时与outcome_unknown必须明确显示。复制/采用用持久operation_id回执，同一操作重复请求不双建、不重复提交，丢失响应先核对；不能吞异常返回成功。

每任务完成在docs/DEVELOPMENT.md写实际范围、命令、结果、未验证/阻塞及下一步；写入前检查最新DEV编号。计划只更新任务checkbox和正式合同变化，验收证据按计划写docs/implementation附件。全项目既有失败、专项通过、视觉确认、全量通过分别报告。不要将历史测试数字充当本轮证据。

完整执行当前可执行任务，最后按AM23交付。本文没有Git提交/推送/合并授权；保留可审查差异，不批量暂存、不提交、不推送。不要读取或改写live vault、调用真实Provider或运行会临时改生产源码的mutation battery。

最终报告请列出：
- AM00–AM23逐项完成与尚未完成状态。
- 代码/文档改动范围及关键入口。
- 本轮实际验证命令、结果、既有失败和环境阻塞。
- 八类预设、自定义类型及属性/模板/复制/候选的真实用户路径证据。
- 新表生命周期和模型范围过滤的验证边界。
- 未验证的平台/真实Provider/视觉要求，以及Git未提交未推送状态。
```

实施者若发现计划中的已核对接入点发生变化，应先重新定位并修订相应合同；不能因路径漂移改用旧运行时，也不能用空测试或mock页面冒充数据链路验收。
