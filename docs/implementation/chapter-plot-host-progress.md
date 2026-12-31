# 章节剧情图联调记录

## 自动核对本章首尾（2026-12-31）

- 原先有正文时可手动请求衔接检查，但没有针对两端当前文字的本地核对。还在编排时，下侧对照可能漏掉本章选用路线的末场。
- 先运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_continuity.py -k 'automatic_check or opening_applied or continuous_handoff' --tb=short`，4 项因缺少自动核对字段失败，vaultguard clean。
- 选用路线按首场和末场对照，应用后读取正文。补测只有场景名时使用正文，先失败后通过。近似句检查比较两边各 600 字内的长句，返回一对原句。没有可比内容、临时待审稿和有意跳跃不产生自动结论。加跑 `tests/test_story_plot_continuity.py tests/test_story_plot_repetition.py tests/test_story_seam_review.py tests/test_agent_plot_continuity.py` 共 70 项通过，vaultguard clean。
- 顺读、全章和关系图沿用跨章承接面板。自动核对、对话和正式报告分别保留范围。前端组件先复现 4 项失败，修复后 27 项通过。手写与提案蓝图采用、目录调整和相邻章节保存按项目刷新，未保存图先提示保存。
- 已授权的剧情审查按首末场范围传入承接证据。下章只取允许读取且直接相接的正文开头，限 640 字，仅供因果审查。报告绑定下章版本和内容指纹，旧格式继续可读。使用下章材料时末场修改只能由作者采纳。
- 加测下章只有已采用蓝图的场景。前后端各复现 1 项失败，补上开场依据和来源显示后通过。下章写入正文即停用这份蓝图开场。另补窄屏对照，先显示相似原句，点击「查看前后文」读两段节选，去掉重复的 Markdown 章名。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_*plot*.py tests/test_story_seam_review.py tests/test_story_blueprint_continuity.py tests/test_story_continuity_rules.py tests/test_review_api.py tests/test_review_backup.py tests/test_story_state.py tests/test_story_api.py tests/test_http_chapters_router.py tests/test_story_chapter_settlements.py tests/test_story_blind_reader.py tests/test_frontend_api_paths.py tests/test_readme_docs.py --tb=short` 682 项通过。补齐下章蓝图、还原审查员角色标识后重跑引导、承接、重复句、审查与文档 207 项通过，vaultguard clean。
- `npm --prefix frontend run build` 通过。首次扩大浏览器回归，审查提示词改了角色名，模拟服务把审查当作写作，2 项找不到批注。还原角色标识后 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts blueprint-workflow.spec.ts -g '核对答复|跨章画布|蓝图 → 自动|续写返回整章|左侧独立|来源工作流|本章蓝图：从真实|深色键盘路径'` 8 项通过。只使用临时库和本地模拟服务。

- `npm --prefix frontend test -- src/features/blueprint src/features/plot src/features/version src/features/agent/{useAgentStream,ChapterReviewReport,Timeline,ChapterTaskPanel}.test.tsx src/state/{tree,chapterReadVersions,artifacts}.test.ts src/shell/useChapterByPath.test.tsx src/components/tree/DocumentTree.test.tsx --maxWorkers=3` 711 项通过。折叠节选后重新构建，浏览器重跑「核对答复」「跨章画布」2 项通过。打开图、检查两侧并展开前后文时，浏览器未发送 POST。改动文件的 Ruff、ESLint 及差异检查通过。
- 本地服务在没有运行和排队任务时重启，就绪检查正常。只读浏览器核实第二章，上侧未见重句，下侧显示两句相似，桌面和 390 像素窄屏无横向溢出。与核对回合读到的三章正文校验码逐一相符。没有调用真实模型。外部编辑或无项目标识的导入，可在窗口重新获焦或重开图后读取。

## 从上下章回到核对意见（2026-12-31）

- 对话读过第一至第三章并回答了两处衔接问题。剧情图把第一、第二章的旧回顾各算作一次「待核对」，下方还把本章回顾写成「上章结算」。检查完毕且没有发现问题的报告也会落到「待衔接」。
- 先运行 `npm --prefix frontend test -- src/features/plot/PlotContinuity.test.tsx`。原实现 18 项通过、5 项失败，覆盖对话原答、正式结果、会话隔离与错误数据。临时库中的后端测试也复现了旧回顾、上章改稿和空章节的问题。
- 从作者明确引用单章的成功答复可打开该章剧情图。顺读、全章、关系图共用同一条承接记录。对话意见只关联当前项目和会话中已成功完成、明确核对且同次尝试内实际读过对应两章的回合。查询限最近 512 条记录中的 128 条工具结果，不回传原始工具记录。对话原答沿用时间线排版，有唯一匹配的两章标题时定位到相应部分。记录不全时保留正文对照。
- 衔接检查按前后章精确读取。模型检查前后核验两端正文，整份报告和提醒在同一事务写入。旧报告缺少核验依据时提示重新检查。回顾过期只保留一条更新提示，旧回顾折叠。对话工具、采用正文、回顾与检查操作按项目通知已打开的面板，切换对照仍保留正在修订的内容。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_story_plot*.py tests/test_story_seam_review.py tests/test_agent_plot_reviews.py tests/test_agent_plot_continuity.py tests/test_plot_applied_settlement.py tests/test_story_blueprint_continuity.py tests/test_story_continuity_rules.py tests/test_review_api.py tests/test_review_backup.py tests/test_story_state.py tests/test_story_api.py tests/test_http_chapters_router.py tests/test_story_chapter_settlements.py tests/test_story_blind_reader.py tests/test_frontend_api_paths.py tests/test_readme_docs.py --tb=short` 351 项通过，vaultguard clean。并行修改时服务就绪检查曾返回 503，在代码稳定后通过。
- `npm --prefix frontend test -- src/features/blueprint src/features/plot src/features/agent/{useAgentStream,ChapterReviewReport,Timeline}.test.tsx src/state/{chapterReadVersions,artifacts}.test.ts src/shell/useChapterByPath.test.tsx --maxWorkers=3` 49 个文件、591 项通过。相关文件 Ruff、ESLint 与 `git diff --check` 通过。
- 首次联调因构建后前端源码又有变化被摘要检查拦截。重建后浏览器复现了两段意见只看到第一段的问题，修复后 `npm --prefix frontend run build` 与 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts blueprint-workflow.spec.ts -g '核对答复|跨章画布|蓝图 → 自动|续写返回整章|左侧独立|来源工作流|本章蓝图：从真实' --output /tmp/yanxu-seam-test5` 通过，共 7 项，模型请求限本地测试服务。
- 确认服务空闲后按原命令重载，`/health/ready` 就绪。原会话只读浏览器验证拦截非 GET/HEAD 与插件请求，核实两侧定位、切换视图、虚线点击、回顾与衔接入口。390 像素宽时正文和面板没有横向溢出。三章文件与该轮读取时的正文校验码一致。未向真实模型发起请求。

## 从草稿卡直接确认正文（2026-12-31）

- 只读核对报障会话。原稿仍与起草底稿一致。前两轮完成，第三轮带剧情节点引用的认可被当成编辑，重复请求未开放的工具后停止。原草稿待审。诊断栏的关闭符号改为「收起」。原样保存正文或来源不再发送空修改。
- 明确分隔的交付前言与说明从剧情草稿中分离，保留场景分隔、标题、作者修订和原始旧记录。续写任务的模型明确交付整章重起稿时，只预览整章替换。预览绑定项目、会话、草稿及版本、目标、底稿和写入内容，缺少本次确认就拒绝应用。正文另有本地修改、版本已变或来源失效时保留原稿。
- 剧情编辑的工具声明按实际可用范围收窄。引用同版待审稿时，简短认可返回 `plot_draft_ready`，不派发模型请求。原回合失败卡、输入区都可定位草稿。直接写入继续沿用原操作编号与版本核对。
- 先验证失败。包装与旧稿 5 例、替换范围 4 例、剧情编辑与认可 4 例、预览状态 10 例和前端确认入口等分别复现。首轮修复后，`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_plot_dispatch.py tests/test_plot_draft_candidate.py tests/test_plot_chapter_replacement.py tests/test_agent_artifacts.py tests/test_agent_artifacts_apply.py tests/test_agent_plot_tools.py tests/test_agent_plot_scenes.py tests/test_agent_plot_continuity.py` 160 项通过，补测旧稿整章替换 1 项通过。工具声明与规划另 68 项通过。各次 vaultguard 均未检测到真实库访问。
- `npm --prefix frontend test -- src/features/agent/PlotReviewCard.test.tsx src/features/agent/Artifacts.test.tsx src/features/agent/Timeline.test.tsx src/services/agent.test.ts src/state/artifacts.test.ts src/design/` 326 项通过。输入区、提交和成果状态 189 项通过。首次扩大回归发现残稿继续后的反馈会因组件重新挂载丢失，保留残稿原组件后已通过。
- 在上面的后端命令中加上 `tests/test_backend_bootstrap.py --tb=short` 后，190 项通过，1 项就绪探测返回 503。运行期间工作树的后端摘要发生变化。独立重跑 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py --tb=short` 30 项通过，两次均未触及真实库。
- 窄栏复查发现长正文会把确认按钮挤出视口。两条顺序断言先失败，再将按钮移到范围说明与预览之间。另补一条回归，处理旧任务分批加载时，先前的回复展开把已定位的草稿挤出视口的问题。作者滚动或移开焦点即停止跟随。`npm --prefix frontend test -- src/features/agent/{PlotReviewCard,Artifacts,Timeline,Composer}.test.tsx src/services/agent.test.ts src/state/{artifacts,agent}.test.ts src/design/` 482 项通过。相关文件的 Ruff、ESLint 和 `git diff --check` 通过。`npm --prefix frontend run build` 含类型检查及产物检查，通过。
- `npm --prefix frontend run test:browser -- chapter-plot.spec.ts artifacts.spec.ts blueprint-workflow.spec.ts -g '续写返回整章|蓝图 → 自动|来源工作流|opening a task|reading and refusing'` 5 项通过。首次用例在确认后尝试引用已锁定的节点而超时，改按复现顺序在确认前引用，保留到起草结束。临时资料库中验证认可只定位、修订无变化时无法保存、续写与整章替换的实际文件内容、候选与结算。仅用本地测试服务模拟生成。
- 核实本地服务的活动回合、提交、生成与审查均为空后重载服务。旧进程等待浏览器长连接结束，复核空闲后关闭连接并按原命令启动。`/health/ready` 返回就绪。原任务只读浏览器核对拦截所有非 GET/HEAD 请求及插件调用，延迟历史事件加载后，从输入区与失败卡均可定位，确认按钮处于可见区域。预览为整章替换，保留历史稿与原文，未提交、重试或调用真实模型。
- 定位修复后再次构建，`npm --prefix frontend run test:browser -- chapter-plot.spec.ts -g '续写返回整章|蓝图 → 自动'` 2 项通过。再次读取目标文件，原稿校验码与生成时一致。`.venv/bin/python scripts/docs_anchor_check.py` 退出 0，977 项核对成功，433 项无从判断，1691 项上游不可核对。

## P10　从作者视角读同一份剧情（2026-12-31）

- [画布实现与测试](chapter-plot-canvas-progress.md)和[生成技能验证](chapter-plot-skills-progress.md)分别覆盖展示与编排。[作者指南](../guide/chapter-plot.md)补充切换、场次调整、空场处理、建议与关联跳转。生成技能为 `story-plot` 1.4。未增加剧情存储字段、蓝图入口、模型请求或批准路径。
- `npm --prefix frontend run build` 包含类型检查与产物检查，构建成功。`npm --prefix frontend run test:browser -- chapter-plot.spec.ts blueprint-workflow.spec.ts -g '剧情图|蓝图 → 自动|来源工作流|跨章画布' --output /tmp/p10-e2e3` 4 项通过。在临时资料库中验证独立入口、指定来源、自动打开顺读、跨视图切换、修改与复审、刷新恢复、确认后生成待应用稿，以及跨章过期、重绑与重推。模型由本地测试服务模拟，未调用真实模型。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot*.py tests/test_plot*.py tests/test_story_plot*.py tests/test_chapter_plot_host.py tests/test_story_skill_consolidation.py tests/test_agent_skills.py tests/test_release_paths.py tests/test_backend_bootstrap.py tests/test_readme_docs.py tests/test_frontend_api_paths.py --tb=short` 467 项通过，1 项未通过，vaultguard clean。失败用例 `test_dockerfile_only_copies_files_a_clean_checkout_has` 列出的 9 个未跟踪前端文件属于并行的子代理对话工作。保留其 Git 状态，剧情图源码不在失败清单里。
- 只读查看原第一章第 5 版，浏览器拦截所有非 GET/HEAD 请求。676 像素右栏的顺读正文字号为 15 像素，共 9 场，全章可浏览全部场次。另将容器限制为 350 像素，核对三种视图无横向溢出。确认原进程与任务队列空闲后重载本地服务，`/health/ready` 返回就绪。重新打开核对场次、键盘焦点及关系图定位。第 3 场仍为空，起草受阻，未代填、确认或改写正文。

## P0 范围与失败样例

`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_chapter_plot_host.py` 首轮 14 例失败，缺少私有起草凭据、模式判定、图 API 和重写落点。原有续写与指定章回归在加闸后先得到 2 failed / 71 passed，证实未经审图的纯正文不再成为成果。改用真实版本确认后，重跑主机和目标章聚焦子集为 17 passed。未调用外部模型。

## P1—P2 工作区与派发

图服务和蓝图服务分别使用项目上下文、严格请求体和独立的 320 KiB 请求与响应上限。图审阅独立于同一会话的等待队列。首次有效批次才请求打开右栏。前后端链接测试先因缺失节点参数、导航模块失败。后续按版本发布事件，重连以会话查询恢复。作者确认和应用正文保留两次独立操作。

分项记录见[存储与恢复](chapter-plot-storage-progress.md)、[画布与编辑](chapter-plot-canvas-progress.md)、[技能与运行时](chapter-plot-skills-progress.md)和[作者指南](../guide/chapter-plot.md)。

## P3 画布变更与局部推演

拖动位置只更新本机布局。场景字段、连线、路线与锁按图版本保存。在对话引用场景时，提交前等待当前图保存完成，检查图版本和所选节点仍在选用路线内。服务端再按项目、任务、章节、版本与作者允许的范围读取内容。旧引用和重复节点先复现漏检，后补验证。助手提交的差异只有在作者采纳后才形成新版本。

## P4 确认与正文

确认绑定具体图、路线、来源、会话和底稿，服务端为该确认派生唯一请求号。当前章的普通讨论、其他工具审批和模型输出均不能代签。确认后重建写作请求，带入作者的最新场景和锁定约束。候选记载图版本，长章分段校验。预览后应用时再核对来源，续写追加，整章重写替换。双击、断网、崩溃恢复按原请求核对。无法判明结果时禁止自动重试。

## P5 分支与连写

图可保留多个互斥方案，起草请求只装入选中路线。连写从文稿顺序解析已经存在的章节，无法唯一匹配时要求手动选章。可暂停、恢复、结束，逐章确认。连续模式单独标记前章待审稿为临时参考。前章变化会重新校验后续依赖。

## 作者追加要求与独立入口

左侧「剧情图」打开独立全屏模块，开始页、图链接、待审卡片和首次生成打开右栏。章节选择使用文稿目录，目标在项目和会话内解析，独立短链为 `yanxu://plot/chapter/{chapterId}?graph={graphId}&node={nodeId}`。蓝图页保留写作请求入口，移除画布和工作流阶段。默认显示画布、当前场景和确认，详情、版本、路线、蓝图来源和连写按需打开。

先验证旧实现的独立链接、卡片和手动入口失败。空项目的文稿入口和空图的助手预填先失败 2 项，再通过 45 项。手动点击左栏在主区打开，自动生成在右栏打开。生产包的浏览器测试分别检查这两个入口，并在临时作品内实测改图、刷新、原会话恢复、确认一次起草、正文预览和应用。使用本地脚本模拟模型协议，未连外部模型。

## P6 验证与回退

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py tests/test_project_backup_service.py tests/test_story_blueprint_lifecycle.py tests/test_story_workflow_sources.py tests/test_agent_artifacts.py tests/test_agent_chapter_drafts.py tests/test_agent_blueprint_tools.py tests/test_agent_skills.py tests/test_story_skill_consolidation.py tests/test_agent_plot*.py tests/test_story_plot*.py tests/test_plot*.py tests/test_chapter_plot_host.py --tb=short` 通过 355 项，真实资料库未被触碰。加入确认短语检查后，派发、恢复与宿主子集 72 项通过。
- `npm --prefix frontend test -- --maxWorkers=3` 通过 266 个文件的 2748 项。接着补开书预填文案的失败用例，输入框、图、成果、流和工作区子集通过 251 项。各次运行有重叠。
- `npm --prefix frontend run typecheck`、`npm --prefix frontend run build` 通过。`npm --prefix frontend run test:browser -- chapter-plot.spec.ts` 通过 2 项。`npm --prefix desktop test` 通过 133 项。桌面安装包与真实模型质量未验证。
- 升级前请保留项目备份。数据库从 13 增量迁移至 14。若紧急暂停，给服务进程设置 `STORYIDE_PLOT_GENERATION_DISABLED=1` 后重启。此时仍可查看与手编，暂停建图推演和新起草，已提交请求只核对回执。移除环境变量并重启后，仍有效且从未入队的确认可恢复派发。若不再需要，先取消相应任务。回退旧程序须在独立目录还原升级前备份，保留新库和文稿，不在原库降级或删表。
- 回退演练先验证暂停环境仍会创建规划，改动后连同常用写章说法、否定与讨论句的回归共通过 106 项。隔离测试另覆盖旧库迁移、项目复制、整库恢复与删除。

## 追加联调

- 模拟文稿和成果均已保存、图回执缺失，复现重试后图仍显示过期。相同操作号重试时补登图回执，验证文件内容与修改时间均不变。派发、成果和长章分段测试合计 57 项通过。
- 来源预览指纹和规划请求针对作者点选的版本。原实现的提纲测试先复现模型未收到选定正文、来源不影响预览指纹。修复后服务端按版本读取，规划请求分层提供，写作请求剔除旧提纲，应用前复核。已确认的正文还可由作者转存为修稿候选，沿用跨会话审阅流程。
- 浏览器联调同步适配独立「剧情图」入口和现有工具协议。工具回放检查同时验证紧凑工具族及其精确操作。全书提案、本章提案、版本失效与右栏入口四个旧断言调整后均通过。
- `scripts/docs_anchor_check.py` 在方案与联调记录的 38 处符号上全部通过。全库 3104 处中 977 处可核对，436 处无从判断，1691 处上游不可核对。`tests/test_readme_docs.py` 通过 10 项。针对新增剧情图模块的 Ruff 检查无错误。
- 边开发边跑的 Python 全库首轮 7268 项通过，17 项跳过，39 项失败。对首轮 39 项逐一按原节点重跑，38 项转绿。剩余 `test_dockerfile_only_copies_files_a_clean_checkout_has` 报告工作区内 88 个 Docker 源文件尚未跟踪，含这次新增模块和其他并行改动。用临时 Git 索引与独立对象目录纳入当前源码后该项通过，未改动工作区索引。原工作树的 `git diff --check` 另有 `tests/test_agent_settings_v2.py` 文件末尾多余空行。
- 仓库原路径有服务同时运行，`vaultguard` 在全量和部分聚焦测试中记录到实际库时间戳变化。单独观察连续两次变化间隔均为 15 秒。在聚焦进程使用 Python 审计钩子检查 SQLite 连接，112 项测试连接过 230 个路径，实际库连接尝试为 0。没有关闭用户的服务，改用不含 `data` 的临时源码副本复查隔离。

## 最终隔离与集成检查

- 在不含作者数据的源码副本中执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard`，选取剧情图、派发、修稿候选、来源、检查点、写入和工具范围测试。177 项通过，SQLite 审计覆盖 519 个路径。补齐成果过期校验后，在另一份副本复跑候选、工作流来源、派发及前端 API 路径等 47 项，全部通过，覆盖 140 个路径。两轮有重叠，均通过资料库守卫，连接原工作区真实库的尝试为零。
- `npm --prefix frontend test -- --maxWorkers=3` 最终通过 266 个文件共 2758 项。`npm --prefix frontend run build` 通过，生产产物 365 个文件通过检查。
- `npm --prefix frontend run test:browser -- chapter-plot.spec.ts right-workspace.spec.ts creation-guidance.spec.ts blueprint-workflow.spec.ts graph-face.spec.ts` 首轮通过 16 项，调整后单独复跑 4 项通过，最后复跑来源工作流与两个剧情图用例共 3 项通过。五个文件共 21 个不同用例分轮通过。来源用例核对从选定版本、确认起草、转存候选到跨会话审阅与逐段应用的完整路径。浏览器使用本地模拟模型服务，未运行真实供应商测试。
- `.venv/bin/ruff check backend/*plot*.py backend/http/routers/plot*.py tests/*plot*.py --output-format concise` 通过。排除上文已记录的末尾空行后，`git diff --check` 通过。真实暂存区未改动。

## P7 授权与只读审图

- 先在 `tests/test_plot_audit.py` 复现缺表、完全访问没有入队、手动请求和恢复机制缺失。增量升级 14 到 15，按项目、图、会话及版本登记审查。审查和保存同事务，修正和复审同事务。初次存储与迁移聚焦回归 29 项通过。
- 自动审查由服务端派发，主回合的通用委派限制保留。建图工具在帮我批准下可以使用 `review_requested` 提出复核请求，服务端另按复杂度决定是否审查。请求批准只接受作者发起的审查。完全访问下自动处理首次生成图上无冲突的重要文本修订，每轮产生新版本，最多两轮。检查长图节选、共享场景、锁定与改写归属。手改触发的复查不会自动写入图。
- 执行复用只读子代理、原根任务的请求额度、执行槽、进度、取消和持久化结果。没有同会话的有效父回合时明确告知不可用，不创建虚构回合。每位审查员最多四次请求，沿用服务端期限。子代理只接收当前审查范围和有效参考，不授予确认、合并或写正文的权限。修改后晚到的报告不会进入新版本。恢复备份不会重发任务。
- 在临时项目用脚本模型复现编排回合结束后图仍为 idle，再验证实际建图、保存、再次审查、手工发起、无正文写入。六场图并行调度三名审查员并复审一次，两个并发领取者只产生六条实际子任务，六次各扣一次请求额度。补测手工图锁定父回合、视角收窄和失效提纲，修复后连同备份隔离三项全过。
- 画布上的章节和图工具收成浮条。场景编辑、审查明细按选择展开，复用对话里的子任务栏。先验证旧界面缺失审查控件与默认未收起场景编辑。窄栏、暗色、确认卡同步和角色去重补测后，`npm --prefix frontend test -- src/features/agent/ChildRuns.test.tsx src/features/plot --maxWorkers=3` 通过 86 项，目标文件 ESLint 通过。
- 首次生产包浏览器验证发现短回复完整返回后偶发 EOF。用固定时序验证工作线程在队列判空和线程退出检查之间投递完成或错误帧，两项先失败。改为确认线程退出后再核对队列。真正缺失终帧继续报告失败。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_provider_openai_compat.py` 通过 91 项。随后 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts` 通过两项，包含右栏审查、点击建议、手改、复审、刷新、确认和应用。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_base_contract.py tests/test_story_plot*.py tests/test_plot*.py tests/test_agent_plot*.py tests/test_chapter_plot_host.py tests/test_project_backup_service.py tests/test_frontend_api_paths.py tests/test_tool_scope_inventory.py tests/test_agent_skills.py tests/test_story_skill_consolidation.py tests/test_story_workflow_sources.py tests/test_ta01_write_gateway_audit.py tests/test_tool_access_acceptance.py --tb=short` 首轮 386 项通过，3 项定位到更新后的内置技能缺少匹配的路由指纹。按实际文件更新后，重跑技能整合、审图宿主、审图规则、存储、子代理与前端 API 路径共 105 项全部通过。各次聚焦结果有重叠。`.venv/bin/python scripts/skill_package_install_proof.py --evidence /tmp/p7skill.json` 核对安装的 83 个技能资源，无遗漏或内容差异。
- 紧急暂停仍使用 `STORYIDE_PLOT_GENERATION_DISABLED=1`。重启后保留原图，暂停自动和手动审查。旧版程序回退须使用升级前备份。未发起真实供应商调用，模型审查质量、实际费用与桌面安装包未验证。
- 补测作者在送审后、编排回合结束前抢先改图的情况。先复现审查提前变为不可用，修复后新版本保持排队，旧报告不会覆盖手改。执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot_audit.py tests/test_plot_audit.py tests/test_story_skill_consolidation.py tests/test_readme_docs.py --tb=short` 通过 53 项。以同样参数运行 `tests/test_release_paths.py tests/agent_runtime/test_child_{run_driver,root_budget,material_scope,run_identity,terminal_state}.py` 通过 80 项。两次资料库守卫均通过。
- 画布版最终验证中，`npm --prefix frontend test -- --maxWorkers=3` 通过 267 个文件共 2795 项，`npm --prefix frontend run build` 通过，生产产物检查通过 365 个文件。`npm --prefix frontend run test:browser -- chapter-plot.spec.ts blueprint-workflow.spec.ts -g '剧情图|蓝图 → 自动|来源工作流'` 在临时项目通过 3 项。P7 相关 Python 文件 Ruff、方案和指南等 38 个文档锚点、暂存与未暂存差异的空白检查均通过。

## P8 跨章承接与连续浏览

- P8.1 先执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short tests/test_story_plot_continuity.py`，6 项均按预期失败，覆盖前章资料读取、连续候选身份、作者标记、双向浏览、队列状态和 HTTP 隔离。接通现有承接解析器、带正文目录的结算服务和队列候选校验后，外改正文、逐章队列、连续队列三个聚焦用例通过。正文只读末段，图版只保存来源指纹，待审稿仍由原会话按确认回合读取。
- P8.1 补齐剧情图成果和转存修稿候选应用后的待结算登记，复用原正文事务和重试回执。长章结算保留正文尾部，结算输入与指纹取自同一版本，未触发额外模型调用。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_plot_applied_settlement.py tests/test_plot_draft_candidate.py tests/test_plot_dispatch.py tests/test_story_chapter_settlements.py tests/test_agent_artifacts_apply.py tests/test_settlement_resync_proposals.py --tb=short` 通过 75 项。
- P8.2 至 P8.4 新增剧情图只读相邻章节投影。复用稿件顺序、指定继承关系、有效结算、连写依赖和接缝审稿。比较本章选中路线首场与上章出口，按版本展示过期和有意跳跃。后者由作者编辑，沿用保存、撤销与版本历史。以同一资料库守卫执行 `tests/test_story_plot_continuity.py tests/test_story_plot_batch.py` 通过 11 项。
- P8.4 进一步复现了当前结算误报、跳章队列选了旧任务图、待审稿失效影响整张图读取、已应用正文沿用旧开场和原顺序队列版本误变。按当前图绑定、队列任务和文件内容分别核对，不根据旧场景给改过的正文标记正常。其他会话不显示候选内容。队列与跨章专项在兼容性补测前通过 17 项。
- P8.5 编排、蓝图读取、编辑、审图和起草共用前章资料，限定会话、资料访问范围和版本。只读子代理复用原角色、并发、预算和取消。完全访问下临时期的待审稿只给建议。首次执行 `tests/test_story_skill_consolidation.py -k plot_skill` 确认技能没有跨章说明，更新到 1.2 并同步路由指纹。安装核对 `.venv/bin/python scripts/skill_package_install_proof.py --evidence /tmp/p8-skill-install.json` 通过，83 个文件无差异。
- P8.6 只读上下章、浮层对照、切章定位和预填覆盖 `frontend/src/features/plot` 11 个文件的 75 项测试。代码调整中的前端全量首轮 2816 通过、5 项失败，包括 3 个新增交互未完成、1 个间距规范错误和共享供应商池的脏状态断言。补完交互、按现有间距规范修正后，`npm --prefix frontend test -- src/features/plot src/features/providers/SharedProviderPool.test.tsx src/design/scale-guard.test.ts --maxWorkers=2` 通过 98 项，共享供应商池代码未改。
- P8.7 `npm --prefix frontend run build` 通过，365 个产物文件通过检查。浏览器测试首轮因刷新恢复到独立剧情图、无法在对话列表搜索而超时，改为先切回对话再定位任务。生产包执行 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts blueprint-workflow.spec.ts -g '剧情图|蓝图 → 自动|来源工作流|跨章画布' --output /tmp/p8-final-results` 通过 4 项。含序章正文进入编排、子代理审图和起草请求，作者应用后登记待结算，以及三章切换、外改、重新绑定、局部重推、预填和跨会话审阅。使用临时资料库和本地模拟模型。
- P8.5 真实子任务账本复现结算时误把独立派发上限覆盖为请求上限，修复后连续 8 次三人复审和派发上限回归通过。空白章只在实际可读且属于章节编排/起草时允许作为空来源，缺失文稿仍阻断。仅一章空白时索引处理空向量。连续两章空稿联调分别确认、派发并暂存两份候选，第二份请求收到同会话的第一份待审稿，两个 Markdown 文件保持空白。
- P8.7 后端整合执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot_continuity.py tests/test_plot_agent_planning.py tests/test_agent_plot_audit.py tests/test_story_plot_audit_rules.py tests/test_plot_dispatch.py tests/test_agent_plot_tools.py tests/test_agent_plot_reviewer.py tests/test_chapter_plot_host.py tests/agent_runtime/test_child_root_budget.py tests/agent_runtime/test_child_run_driver.py --tb=short`，184 项通过。另以同样参数复查 `tests/test_story_plot_continuity.py tests/test_story_plot_batch.py tests/test_story_seam_review.py tests/test_agent_plot_continuity.py tests/test_plot_applied_settlement.py tests/test_readme_docs.py tests/test_release_paths.py`，85 项通过，含顺序队列保留原来源指纹的回归。另有 136 项蓝图、审查、备份、技能、API 与启动回归通过。各轮用例有重叠，资料库守卫未检出真实库访问。
- P8.7 最终前端全量 `npm --prefix frontend test -- --maxWorkers=3` 通过 268 个文件共 2822 项。针对画布和浏览器用例的 ESLint、剧情图相关 Ruff、`git diff --check` 与 `git diff --cached --check` 通过。对方案、作者指南和联调记录执行 `.venv/bin/python scripts/docs_anchor_check.py`，40 个锚点均可验证。未运行真实模型、桌面打包或后端全库测试，未重启现有服务。
- 收尾复查有意跳跃和空章连写。使用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard --tb=short`，上下文、空章索引、叙事及蓝图相关 85 项通过。审查、审查员与跨章输入相关 93 项通过。最终复跑 `tests/test_agent_plot_continuity.py tests/test_story_plot_audit_rules.py tests/test_story_plot_continuity.py` 68 项通过，覆盖主动标记、蓝图倒叙、空白两章候选、旧版队列指纹与待审稿转正文。各轮有重叠。

## 2026-12-31 对话框上方的剧情引用

- 移除输入区的独立提示行。编排入口传递章名，局部重推和整图引用在已有剧情卡上显示版本与范围。同一张图合并显示，点卡片可返回画布，点 × 只移除当前引用，保留输入和审阅入口。显示和发送共用项目、会话与作者来源条件。
- 先验证 8 项相关测试失败，再实现交互。`npm --prefix frontend test -- src/features/agent/PlotReviewCard.test.tsx src/features/plot/PlotModule.test.tsx src/features/plot/PlotBatchPanel.test.tsx src/features/agent/Composer.test.tsx src/features/plot/PlotWorkspace.test.tsx src/features/plot/PlotAudit.test.tsx --maxWorkers=3` 通过 118 项。蓝图、剧情图、导航和尺寸规范回归通过 116 项，两组有重叠。相关文件 ESLint 和 `npm --prefix frontend run build` 通过，365 个产物通过检查。
- `npm --prefix frontend run test:browser -- chapter-plot.spec.ts -g '跨章画布' --output /tmp/plotref-browser-results` 在临时资料库通过 1 项。核对了编排下一章、重推首场、移除引用后保留输入和重新打开原图。未调用真实模型。

## P9　分批编排、纠错和失败恢复

- 先用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot_scenes.py --tb=short` 复现缺少场景入口与宿主指令，9 项失败。复用原编排工具、授权、版本回执与画布事件。程序按准确可见的姓名和线索标题绑定资料，根据场次和理由生成连线。重发从原版重建候选，落库仍校验操作摘要与当前版本。以相同参数运行 `tests/test_agent_plot_scenes.py tests/test_agent_plot_tools.py tests/test_plot_agent_planning.py` 通过 30 项，资料库守卫通过。
- `story-plot` 1.3 增加场景、分支与整图示例。工具声明保留关键约束，正文和蓝图仍使用各自的输入格式。先验证 4 项失败，再执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_{compact_tool_wire,declaration_planning,session_tool_prefix,read_first_batch_readiness,first_batch_recommendation,agent_tool_router,scoped_discovery,external_discovery,host_tool_routing_hardening}.py tests/test_story_skill_consolidation.py tests/test_agent_skills.py tests/test_agent_plot_tools.py --tb=short`，442 项通过。补充示例后重跑技能整合和工具压缩 42 项通过。全目录 35 组工具，测量值 11,472，预算 11,500。`.venv/bin/python scripts/skill_package_install_proof.py --evidence /tmp/yanxu-p9-skill-install.json` 验证安装后 84 个资源一致。
- 校验兼容单层对象字符串与整数版本 1，拒绝重复键、未知权限字段、路线多余字段、超大批次等。结构失败只在连续单工具参数错误时有一次额外机会。先复现失败，再用上述 pytest 与资料库守卫运行 `tests/test_plot_argument_repair.py tests/test_agent_loop_guard.py tests/agent_runtime/test_budget_and_loop_guard_hardening.py tests/test_agent_plot_tools.py tests/test_plot_agent_planning.py tests/agent_runtime/test_core_runner.py` 通过 222 项。验证前三轮不同结构错误、第四轮提交并交审，以及权限和预算拒绝不会触发纠错。
- 旧任务恢复入口 `scripts/recover_plot.py` 先验证 17 项失败，再在临时库覆盖预览、事务回滚和重复执行。原失败记录不改写，恢复结果只进入待审状态。交付清单检查首轮指出 4 个运行目录文件还未登记，对新增文件执行 `git add -N` 后通过，未暂存内容。专项复查补测拒绝禁写回合、不可信的失败原因、缺失正文指纹、自定义根项目错位和章级不可见。先确认失败再修正，恢复与场景共 49 项通过。
- 旧回合失败时，恢复后的首次手工审查和改图触发的审查原先均被拒绝。用临时库和原有子任务驱动复现两项失败，再限制为原会话、原目标、同一编排回合和新发起的只读审查。继续检查可见范围、预算与当前授权。4 项回归通过，包含未知结果和原生成任务不可自动重派。
- 输入卡与画布共用原回合状态，已保存场数和接管操作在画布内展示。先见两项中断用例失败，再执行 `npm --prefix frontend test -- --maxWorkers=3`，269 个文件共 2,828 项通过。相关 ESLint、`npm --prefix frontend run build` 通过，365 个产物通过检查。生产包执行 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts blueprint-workflow.spec.ts -g '剧情图|蓝图 → 自动|来源工作流|跨章画布' --output /tmp/p9-playwright-results`，4 项通过。增量及完整编排、只读审查、确认前后的正文、恢复卡与跨章跳转均在隔离资料库和本地模拟模型上核验。

### 旧任务恢复步骤

仅用于已结束的单章编排，要求使用已采用的蓝图，原回合按作者视角执行，完整图因参数错误被拒，当前章节尚无图。已分批保存的图从画布接管。取消、结果未知、没有可信的原始调用或章源已经变化时不导入。选择具体调用时用完整记录的请求编号，不要复制经过长度限制的页面事件参数。

```bash
.venv/bin/python scripts/recover_plot.py --vault "$VAULT" --project "$PROJECT" \
  --session "$SESSION" --turn "$TURN" --chapter "$CHAPTER" --call "$CALL" --dry-run
```

自定义根项目通过 `--default-project-id` 指明，缺省读取 `STORY_PROJECT_ID` 或使用 `default`。按原资料核实人物后，可增加 `--actor 原ID=正确ID`，或按场景用 `--actor 场景ID:原ID=正确ID`。额外路线说明需要 `--preserve-route-notes`，把原说明保留在对应路线首场。用同一组参数再次预览，核对图与人物后把 `--dry-run` 换成 `--apply 预览指纹`。该操作不发送模型请求。恢复后已有作者修改时，旧回执不覆盖新图。

### P9 最终验证与关闭提示

- 第一轮后端整合 723 项通过。补充恢复原回合的授权、作用域、内容指纹、根项目和子代理验证后执行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot*.py tests/test_plot*.py tests/test_story_plot*.py tests/test_chapter_plot_host.py tests/test_agent_loop_guard.py tests/agent_runtime/test_{compact_tool_wire,budget_and_loop_guard_hardening,core_runner,child_root_budget,child_run_driver}.py tests/test_story_skill_consolidation.py tests/test_agent_skills.py tests/test_release_paths.py tests/test_backend_bootstrap.py tests/test_agent_p08_checkpoint.py tests/test_tool_scope_inventory.py tests/test_ta01_write_gateway_audit.py tests/test_story_workflow_sources.py tests/test_story_seam_review.py tests/test_project_backup_service.py tests/test_frontend_api_paths.py tests/test_readme_docs.py --tb=short`，735 项通过，资料库守卫通过。三条警告均来自既有的 `tests/test_licenses_endpoint.py` 转义字符。各轮有重叠。相关 Python 文件 Ruff 通过。未跑整个后端库、真实供应商或安装包构建。
- 经作者指定，使用本地恢复脚本还原了一张未落库的图。预览时核对了原已采用蓝图、章源、完整调用和人物，保留路线备注，恢复版本在同一会话内可见。重新读取能命中同一回执，后续作者编辑后旧回执会被拒绝。未触发额外模型调用，原失败记录、原始正文均保留。待服务空闲后重启本地后端，健康检查及任务卡、图详情均返回 200。
- 对话框上方的待确认卡增加关闭按钮。仅本机记住项目、会话、图和关闭的版本号。主动引用仍显示，来源过期仍提醒，更新版本后重新显示。先用 `npm --prefix frontend test -- src/features/agent/PlotReviewCard.test.tsx` 验证新增 2 项失败，再联跑画布与卡片通过 20 项。最终 `npm --prefix frontend test -- --maxWorkers=3` 通过 269 个文件共 2,830 项。重新执行上述构建、ESLint 与同组 4 项浏览器测试（输出目录 `/tmp/p9-e2e-final`）均通过。独立浏览器只读打开原会话，关闭卡片后画布仍可用。

### 2026-12-31 审查输出无效

- 三位只读子代理均已交回完整结果。一条改写同时要求替换行动、清空潜台词。旧校验拒绝了该角色的报告，汇总步骤又丢弃了其他角色的结果。
- 可选文本替换为空且其他校验全部通过时，保留该条问题和建议，移除整组替换，避免只改写其中一项。标题、字段白名单、类型、长度、场景身份和选用路线仍严格检查。提示词补充整包上限和留空规则。
- 仅有格式或范围错误时仍记录 `invalid_output`，指出被拒的分工。保留通过校验的角色意见，去掉改写操作，不计入已完成审查，不触发自动改图。画布显示部分进度与场景标记。无有效报告时仍显示输出无效。超时、取消、状态未知与过期继续使用原保护。
- 本地恢复先比对原项目、会话、父回合、章节、图版、范围、三个审查快照及完整结果。确认与当前图匹配后，在单个事务中通过原审查服务追加手工审查记录，关联原审查编号，保留原失败记录。未重派子任务、未确认或变更图和正文。原会话只读浏览器核对共 15 条建议，5 条可预览替换，涉及空白替换的一条只含文字。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_audit_rules.py tests/test_agent_plot_audit.py -k 'blank_optional_replacement or invalid_reviewer_keeps or invalid_output_fails' --tb=short` 改前 4 项失败，修复后 39 项通过。`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_audit_rules.py tests/test_agent_plot_audit.py tests/test_agent_plot_reviewer.py tests/test_plot_recovery.py tests/test_plot_audit.py --tb=short` 共 129 项通过。资料库守卫未发现测试访问真实库。
- `npm --prefix frontend test -- src/features/plot/PlotAudit.test.tsx -t '部分审查|返回空报告'` 改前 2 项失败，改后 3 项通过。`npm --prefix frontend test -- src/features/plot src/features/agent/PlotReviewCard.test.tsx --maxWorkers=3` 通过 85 项。相关文件 ESLint、Ruff 和 `npm --prefix frontend run build` 通过。`npm --prefix frontend run test:browser -- chapter-plot.spec.ts --output /tmp/plot-review-e2e` 在临时库通过 3 项。未运行真实模型。
- 扩展检查 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_plot*.py tests/test_plot*.py tests/test_story_plot*.py tests/test_chapter_plot_host.py tests/test_release_paths.py tests/test_backend_bootstrap.py tests/test_readme_docs.py --tb=short` 通过 404 项，失败 2 项。期间另有子代理对话相关源码变动，进程摘要变化使就绪端点一度返回 503。使用 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_agent_plot_reviewer.py tests/test_agent_plot_audit.py tests/test_story_plot_audit_rules.py tests/test_plot_audit.py tests/test_plot_recovery.py tests/agent_runtime/test_child_root_budget.py tests/agent_runtime/test_child_run_driver.py --tb=short` 复跑 181 项通过，资料库守卫通过。空闲时加载最新代码，`/health/ready` 返回 200 且 `stale=false`，再次核对原画布通过。各轮用例存在重叠。
- `tests/test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 单独复查仍报 4 个未跟踪文件，涉及 `frontend/browser-tests/child-conversation.spec.ts` 和 `frontend/src/features/agent/` 下的 `ChildConversation.tsx`、`childThreads.ts`、`useChildConversation.ts`。保留并行工作的索引状态，未代为暂存。未运行全仓测试或打包。

### 2026-12-31 以作者能直接改稿的方式展示审查建议

- 旧建议会引用场景编号、字段名和保存状态。调整审查要求和示例，要求审查员直说哪处情节让人读不懂、哪里可以补删一句或移动一个动作。保留结构校验和现有只读权限，空白占位交给画布提示。
- 画布按实际讲述顺序定位场次，同一未填写场景的多条纯提醒合为一条。已有报告仅在阅读时转换常见术语，保留引文。改写默认收起，展开后对照的文本和实际采纳一致。子代理任务、对话、详情和协作列表的作者视图不直接展示审查 JSON。保留原始记录、普通子任务、读取全文及追问。未将历史批注写入后续版本。
- 先定向验证失败再修复。后端提示词新增用例改前 3 项失败，改后 4 项通过。画布、引文与协作列表两次各复现 3 项失败。子代理预览、全文与追问展示第一组 7 项失败，边界组 3 项失败。最终 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_plot_audit_rules.py tests/test_agent_plot_continuity.py tests/test_agent_plot_audit.py tests/test_agent_plot_reviewer.py tests/test_plot_audit.py tests/agent_runtime/test_child_author_messages.py tests/test_plot_recovery.py tests/test_backend_bootstrap.py --tb=short` 通过 191 项，资料库守卫通过。`npm --prefix frontend test -- src/features/plot src/features/agent/PlotReviewCard.test.tsx src/features/agent/ChildRuns.test.tsx src/features/agent/ChildRunInspector.test.tsx src/features/agent/TeamCollaborationPanel.test.tsx --maxWorkers=3` 通过 155 项。相关文件 Ruff、ESLint 和差异空白检查通过。
- `npm --prefix frontend run build` 通过。首次浏览器检查遇到并行前端源码变动，重新构建后默认端口 4173 被其他测试占用。使用原配置的临时副本，仅把端口换到 47291，执行 `npm --prefix frontend run test:browser -- chapter-plot.spec.ts child-conversation.spec.ts --output /tmp/editorial-plot-e2e --config <临时配置>`，4 项全部通过。核实展开对照前不可采纳、原图流程和子代理追问。空闲时重启本地服务，检查就绪通过。未发起真实供应商审查，未运行全仓或发布构建。
