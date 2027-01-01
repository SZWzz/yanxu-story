2027-01-01 [创作工作流输入隔离与第二章试写](../../implementation/rebuild-progress.md#2027-01-01-创作工作流输入隔离与第二章试写)。逐请求核对首章编排开销，分开记录固定输入回放和真实跨章用量。原会话已生成第二章待审稿，正文未应用。

2027-01-01 [全书蓝图设定与智能体协作](2027-01-01-book-blueprint-settings-plan.md)（[B0–B5 实施记录](../../implementation/rebuild-progress.md#2027-01-01-全书蓝图设定与智能体协作)）。按栏目拟定前提、梗概、主题、备注和文风参考。后续[角色声音卡迁入人物资料](../../implementation/rebuild-progress.md#2027-01-01-角色声音卡迁入人物资料)，单独审阅，蓝图提供只读总览。含问答恢复与禁写边界的实测记录。

2027-01-01 [从章纲到首章审查](../../implementation/rebuild-progress.md#2027-01-01-从章纲到首章审查)。创作工作流接入章节规划、剧情编排、正文起草与一致性审查，保留章纲采用、剧情确认与正文应用三个独立决定。

2027-01-01 [P8–P10 创作工作流](../../implementation/rebuild-progress.md#2027-01-01-p8p10-创作工作流)。主模型可直接准备全书、蓝图或开篇资料，讨论跨轮接续，授权、版本和执行仍交由宿主管理。

2026-12-31 [Agent 意图识别与工具调用改造](2026-12-31-agent-intent-tool-ownership-plan.md)（[工具盘点](2026-12-31-agent-intent-tool-inventory.md) · [P0–P7 实施记录](../../implementation/rebuild-progress.md#2026-12-31-agent-意图与执行分工)）。主模型建议创作步骤，宿主校验范围、作者决定和操作回执。书名起步可以从当前回复转到全书蓝图。

2026-12-31 [蓝图改造方案｜从一句话到一章故事](2026-12-31-blueprint-creative-collaboration-plan.md)（[P0–P5 实施记录](../../implementation/creative-p0-p5-progress.md)）。合并全书入口，在原文旁审阅建议。剧情图承接分支对比，复用项目自定义智能体和受控子任务，保留作者对采用、起草和正文写入的决定权。

2026-12-31 [章节剧情编排与作者确认](2026-12-30-chapter-plot-workflow-plan.md)（**独立模块，P0 至 P9 [实施记录](../../implementation/chapter-plot-host-progress.md)**）。先准备蓝图，在右侧逐步生成可编辑的剧情图。支持按授权审查、跨章承接、分批编排与失败恢复。作者可调整节点、选分支、要求局部重推，确认指定版本后才启动正文起草。

2026-12-28 受控内联跳转链接（**完成**）：按外部 `inline-app-links-spec.md` 与 `inline-app-links-dock-addendum.md` 实施。后端 `backend/agent_links.py` 白名单构造器 + 工具返回 `link`/`blueprint_link` + System Prompt/创作起步指令；前端 `domain/appLinks.ts` 严格解析、`preview.ts` 默认关闭的 `allowAppLinks`、`AnswerBody` 受控点击、`ProjectShell` 将版本管理/蓝图/交付停靠右侧坞并保留中栏对话，支持提案、章节工作流、交付问题与对话的精准定位；同时修复 `prefillComposer` 空文本/跨会话幽灵重放、蓝图无会话假成功、正典提案 `operation_id` 归属解析与 `VersionWorkspace` 已挂载切 tab。验证：后端聚焦 62 passed；前端聚焦 408 passed；全量 `pytest -q` 6392 passed / 33 skipped；全量前端 246 files / 2541 tests passed；typecheck / build / lint（0 error / 37 warnings）通过；定向浏览器 10 passed；desktop 129 passed；release paths 23 passed；docs anchor / mutation preflight / bump_version --check 通过。

2026-12-27 `0.6.4a2` 全量修复实施计划（**56 项完成并验收**）：来源评审 `product_ux_review.md`（外部 brain 路径，不写入仓库）。完成 Wave 0（交付封面 `notes_root` 隔离/上传、章节摘要批量草案、本地 RAG 运行设置、更新器清理）与 P0/P1/P2 共 56 项：IME 上屏同步、409 冲突状态机、>2MB 只读保护、跨全书替换安全、章节摘要 `savedRevisionId`、桌面稳定端口池/`switchWorkspace`、备份恢复闭环、分支沙盒草案可见、资料类型分页、版本回退确认、蓝图 POV/出场/线索、自定义智能体 `approval_mode` 上限、`ChildRuns`/`PlanPanel` 鉴权 fetch、今日字数/聚焦段落/打字机/排版跨标签、中文章节自然排序、普通文稿转章节、树变更同步/脏标签放弃/`beforeunload`、多文档冲突隔离/行级 Diff/崩溃恢复发现、全文搜索 mark 泄漏/跳命中行/`Cmd+K`、失败回合历史清理、本地 RAG 设置去重/停轮询/切高级确认、AI 回复插入文稿、修稿候选全部接受/放弃、上下文超长分类与用量环压缩、`ChapterTaskPanel` 复用会话/SSE 重连、推演剧场/分支沙盒、时间模型/资料、存稿导入/项目导出/打印分享、编辑器专业能力、去工程化/信息架构等。验证：`ruff check backend` 通过；`pytest -q` 6382 passed / 33 skipped；vaultguard clean（6382 passed / 33 skipped）；frontend typecheck / vitest 2511 passed / build；desktop 129 passed；browser 393 passed；docs anchor exit 0；mutation preflight 301 条 0 问题；`tests/test_release_paths.py` 23 passed；`bump_version --check` OK。

2026-12-26 `0.6.4a1` 实施计划（**Wave 0–5 完成并验收**）：[计划](2026-12-26-v0.6.4a1-implementation-plan.md)。完成版本号单一事实源（`scripts/bump_version.py` 升至 `0.6.4a1`）、CI 补跑桌面测试与前端 11 个千行模块守卫；桌面内置 `llama-server`（锁定 `b12977` + SHA-256 + MIT 许可、动态 loopback 端口、Windows `CREATE_NO_WINDOW`、空闲回收、`STORYIDE_HF_ENDPOINT` 与本地 `.gguf` SHA-256 导入）；章节摘要闭环（`contract.summary` + 只读 `summary/propose` + 窗口 8→12 + `summary_source` + `ChapterSummaryCard` + Playwright 端到端）；分支沙箱真模型推演（`auto/model/template` + 透明来源与回退）；出版级 EPUB 3 / DOCX（作者/简介/`dcterms:modified`/CSS/封面/DOCX `core.xml` 与扉页）。实测门禁：`bump_version.py --check` / `ruff check backend` / `docker compose config --quiet` / `docs_anchor_check.py` / `p02_mutation_proof.py --check-anchors`（301/0）exit 0；desktop `115/115`；冻结 arm64 sidecar `smoke-sidecar.py --require-llama` ok；frontend typecheck 0 err / lint 0 err (37 warnings) / vitest `2380/2381`（唯一 `scale-guard` `mt-1.5` 修复后 `15/15`）；browser `392/393`（唯一 `right-workspace.spec.ts` 单独复跑 `6/6`）；Python 全量 `6333 passed, 33 skipped, 1 xfailed`（并行构建引发的 4 条 `code.stale` + 1 条 `hup_recheck` 复跑 `5/5` 通过；`test_readme_docs` 同步 `README*.md` 后 `10/10` 通过；`test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has` 因 7 个新增未跟踪文件待提交而失败）；Wave 0–4 `vaultguard` clean（`38 passed`）。

2026-12-17 设置 → Agent 技能：卡片卸载与详情页（**完成**）：列表改为全宽两列卡片网格；点击卡片进入详情（`SKILL.md`、技能信息、路由提示）；项目技能卡片支持内联确认卸载并移入回收站；内置技能只读；精简页面冗余文案；前端相关测试 50 passed，typecheck 通过。

2026-12-17 设置 → Agent 技能：安装 ZIP 技能包（**完成**）：新增 `POST /api/agent/skills/install/archive`、`POST /api/agent/skills/install/preview`、`POST /api/agent/skills/install/apply`；`SkillsSettingsPanel` 顶栏新增「安装技能」，上传 `.zip` 后展示安装预览、分类与 use/avoid 提示；后端技能 / 路由测试 40 passed，前端 typecheck 通过。

2026-12-17 设置 → Agent 技能管理页（**完成**）：新增 `GET /api/agent/skills`、`POST /api/agent/skills/{name}/view`、`POST /api/agent/skills/manage/preview`、`POST /api/agent/skills/manage/apply`；新增 `SkillsSettingsPanel` 与 `services/skills.ts`，`SettingsPage` 增加「Agent 技能」分组；支持列表、查看、新建、编辑、删除、预览 diff、确认应用、内置只读与 skipped 原因；后端技能 / 路由测试 33 + 10 passed，前端相关测试 34 + 4 + 3 passed；完整前端套件 2207 passed / 2 个既有 `scale-guard` 失败（`GoalBar.tsx`，与本轮无关）。

2026-12-17 README 链接校准（**完成**）：新增 `docs/guide/` 用户文档层（索引、安装、工作区、文稿、资料、蓝图、交付、Agent、检索、插件、桌面、备份升级、FAQ、故障排查）；README 的「了解更多」改为详细用户文档页面，开发 / 验收文档集中到「开发与实现」；README 增加「插件与扩展能力」章节；同步完善 `docs/PLUGINS.md`、`docs/agent-skills.md`、`docs/brand-guidelines.md`、`CONTRIBUTING.md`、`SECURITY.md`；`docs/README.md` 增加使用指南入口；验证 104 passed、docs anchor exit 0、`git diff --check` exit 0。

2026-12-16 README 增加自研 Agent Harness 亮点（**完成**）：中文主 README 与英文版新增 Harness 章节、徽章、能力矩阵、文档导航、相关项目与许可证说明，链接独立 MIT 项目 `https://github.com/SZWzz/yanxu-harness`；`docs/README.md` 与 `CHANGELOG.md` 同步；验证 101 passed、docs anchor exit 0、`git diff --check` exit 0。

2026-12-16 开源前清理（**完成**）：删除 `.planning/` 旧计划执行产物、工具缓存与过期构建输出；保留真实 vault、运行中插件运行时、当前 `frontend/dist/`、tracked 证据与历史计划；计划索引状态校准。验证 100 passed、docs anchor exit 0、`git diff --check` exit 0。

2026-12-16 开源前文档准备（**完成**）：中文主 `README.md` 重写 + 英文 `README.en.md`；新增 `CONTRIBUTING.md`、`SECURITY.md`、`CODE_OF_CONDUCT.md`、`NOTICE`、`CHANGELOG.md`、`docs/README.md`、GitHub Issue/PR 模板与 `docs/images/readme/` 截图副本；未新增 CLA/商业授权/虚构下载链接；验证 100 passed、docs anchor exit 0、`git diff --check` exit 0。

2026-12-16 许可切换为 AGPL-3.0-or-later（**完成，文本切换；后续发布合规待办**）：根 `LICENSE` 换成 FSF AGPL v3 全文；`pyproject.toml` 改 PEP 639 `license = "AGPL-3.0-or-later"` + `license-files = ["LICENSE"]` + `setuptools>=77.0.3`；两个 `package.json` 与 lock 改 `AGPL-3.0-or-later`；Docker 镜像与 sidecar 打包根许可与第三方 notices；设置 → 关于增加本软件许可与源码链接；`tests/test_license_posture.py` 改为 AGPL 守卫。当前许可为 AGPL-3.0-or-later；`packages/agent-harness` 仍为 MIT。

2026-12-16 开源前本地化改造（**完成**：本地默认、私有依赖清理、本地模型预设）：默认 `config.yaml` 改为本地免登录（`identity.url` 与 `marketplace.url` 清空、`authentication.enabled=false`）；市场未配置时提示手动安装 `.yxplugin`；新增 `local-openai` 本地生成模型预设与测试；不涉及高级能力插件化或桌面重打包；AGPL-3.0-or-later 许可切换见上条。

2026-12-14 插件市场总体计划（**计划待确认，未改生产代码**）：[总体计划](2026-12-14-plugin-marketplace-plan.md)。服务端 market 进程、签名目录、登录可见、鉴权下载与审计；客户端发现页/安装更新；服务端详细计划在 `yanxu-server` 仓库 `docs/plans/2026-12-14-plugin-marketplace-server-implementation.md`。排期 P0 决策 → P1 服务端 → P2 客户端 → P3 发布运维。

2026-12-02 P0–P1 实施计划（**P0 与 P1 已执行并收口；作者门见计划 §11 末尾**）：[计划](2026-12-02-p0-p1-remediation-plan.md)。P0 把 26 条红逐条处置并加"已知红棘轮"（名单内 `xfail(strict=True)`：新红照旧红、变绿则 XPASS 逼你删名单，只许减不许增）；P1 只做发布合规与授权：第三方 notices 进安装包、备份保留策略、免费/买断授权（默认全免费，`licensing.enforce` 后开，先合入不改变行为）、签发 CLI 与桌面、canary 与签名/Windows 真机。逐条表里每个 nodeid 都对齐了本机实测的 26 条；文档锚点的修法已在副本上跑通 exit 0（加"锚点基准"会恶化到 803，已排除）。四个语义裁定见计划 §8。本轮只编制计划，未改生产代码与测试。

2026-12-02 整体评估与下一步（**评估完成，未改生产代码**）：[评分与建议](../../implementation/reviews/2026-12-02-project-scorecard.md)。实跑门禁：前端 2,042 / 浏览器 371-0 / 桌面 86 / Python **5,635 passed、26 failed**（换新 `PYTHONPYCACHEPREFIX` 后；其中 25 条在当天更早的许可提交即已存在）。加权 **76/100**：自用 88、工程 80、可售 52 —— 短板全在发布工程。新挖到的问题：`test_license_posture.py` 顶层 `import tomllib` 会让 3.10 CI 挂；文档锚点门红约 6 周（25 处引用已随 wheel 移出仓库的 `backend/agent_core/*`，加"锚点基准"会恶化到 803）；`p01_vendor_reference.py` 写死旧仓库绝对路径；浏览器门会改写 `docs/implementation/**` 下已提交的截图证据；快照矩阵漏 `story_state_changes`；写网关审计漏 `stage_story_changeset`；自动备份无保留策略（backups 已 1.1GB）。P0/P1/P2 见文。

2026-12-02 免费版与买断版切分（**历史方案，已被 AGPL-3.0-or-later 取代**）：[方案](2026-12-02-free-and-buyout-packaging-plan.md)。作者裁定订阅押后、推理额度不进任何档。免费档=能写完一本 30 万字（文稿/正典/确定性诊断/导出/单会话 Agent）；买断档=规模化自动化（计划、子代理、长任务、长期记忆、本地 RAG、MCP、跨章批量维护、跨项目知识库）。授权为离线 Ed25519 签名的 `license.json`（无到期、不联网、不指纹，存用户配置目录，不入 vault/备份/导出），未授权返回 403 `license_required`，只挡调用不挡数据。里程碑 T01–T06，其中 T01 授权核心可独立先落地且默认全免费。该方案未实施；当前许可为 AGPL-3.0-or-later，`licensing.enforce` 默认关闭，相关授权闸门不改变默认行为。保留为历史设计。

2026-12-01 账号 / 工作区 / 设置（**P1–P4 已实施**）：[完整方案](2026-12-01-account-workspace-and-settings.md)。作者裁定：NAS 不存作者 API key（密钥只留本机、按账号命名空间）、设置跟随账号但本地模型相关除外。已落地：vault 所有者标记与异账号 403（`backend/vault_owner.py`、审计 `vault_bind`/`refused`、本机 `vault-owner` CLI）；密钥命名空间 `…/accounts/<user_id>/`（provider、web-search、MCP，账号优先 + legacy 兜底、认领只复制）；账号设置同步（`backend/account_settings.py`：11 键白名单、本地缓存 + pending、404 降级、整体二选一冲突留底、loopback 地址不入账号域）。判据 28 条（`test_vault_owner` 10、`test_secret_namespace` 10、`test_account_settings` 8）。P4 客户端账号弹窗（只放账号信息与只读同步状态；连接配置留在「设置 → 连接」）。未做：设备/改密/2FA（在管理端）、旧密钥认领 UI。已知限制见方案 §13。
2026-12-01 正式入口改为公网域名（**完成**）：[实施记录](2026-11-29-multi-author-deployment-plan-a-implementation.md)。账号服务从 `https://10.0.0.110:18443`（自签）换到 `https://yanxu.983226.xyz:8443`（Cloudflare 边缘证书），客户端只改 `identity.url`、`identity.ca_bundle` 留空。实测发现 Cloudflare 浏览器签名过滤把 urllib 默认 UA 判成 1010 并回 403，已让两个客户端显式发送 `User-Agent: yanxu-story-engine`；对公网实测 `/healthz` 200、`/v1/me` 401、`/v1/auth/login` 401 `invalid_credentials`（`tests/test_identity_client.py`，30 passed）。
2026-12-01 账号服务 HTTPS 迁移（**完成**）：[实施记录](2026-11-29-multi-author-deployment-plan-a-implementation.md)。NAS 从 `http://10.0.0.110:18080` 换到 `https://10.0.0.110:18443`（自签证书），引擎侧新增 `identity.ca_bundle`（env `STORYIDE_IDENTITY_CA`）：有值只信任该 PEM、为空用系统信任库，校验永不关闭；证书被拒或 CA 不可读报 `tls_config` 并在登录页给专门文案，`/api/auth/identity/status` 仍报 `offline` 让写作继续。判据用临时自签证书起真 HTTPS 监听器：不信任必失败、指了证书能登录、CA 写错是配置错误（`tests/test_identity_client.py`，28 passed）。
2026-12-01 邀请码注册（**完成**）：[实施记录](2026-11-29-multi-author-deployment-plan-a-implementation.md)。账号服务新增一次性邀请码（迁移 `005_invite_codes`、`POST /v1/auth/register`、管理员签发/列表/撤销、审计与独立限流、`/admin/invites` 界面，221 passed）；引擎 identity 登录页新增「用邀请码注册」，成功后直接登录，无效码/邮箱已用/弱密码/离线分别提示；真实端到端已验证码只能用一次、库内无明文、新账号可直接登录。NAS 需重建容器以应用迁移与新页面。

2026-11-30 NAS 身份服务接入（**完成**）：[实施记录](2026-11-29-multi-author-deployment-plan-a-implementation.md)。NAS 上 identity 角色已运行（`http://10.0.0.110:18080`，healthz 200）；引擎侧补齐登录链路：`/login` 服务端生成邮箱+密码页并转发登录，refresh token 加密存 vault 之外的用户配置目录（0600，复用 provider 的 Fernet primitive），access token 只在内存；离线继续写作、只有 401 才清 token；身份模式同样要求认证，因此 schema/详细健康/CSRF 规则一并生效；前端新增离线与重新登录横幅。新增 17 条后端判据、2 条前端；vitest 2020 通过；真实 NAS 实测错误口令 401→invalid_credentials、离线→identity_offline，均未写 token 文件。

2026-11-29 方案 A 实施（**A0/A1/A2 完成，A3 只读客户端就位**）：[实施计划与记录](2026-11-29-multi-author-deployment-plan-a-implementation.md)。按作者裁定，账号/会话/网关/supervisor/开通注销/备份都留在独立仓库 `yanxu-server`；本仓库只做引擎侧：新增 `backend/auth/`（会话、审计、登录冷却、CSRF、可信代理）、`backend/remote/identity.py`、`backend/vault_lock.py`、`/api/auth/*` 三个路由。实测修复三个真问题：factory app 继承了模块级 app 的 `/openapi.json`、catch-all 把它当 SPA 回 200、同一 vault 可起两个进程。新增 40 条判据；聚焦 61 条通过，ruff 全绿。与网关的 HMAC 签名逐字节比对一致。

2026-11-29 方案 A 实施计划 + 独立服务端仓库（**方案 A 已实施；独立服务端仓库已建立**）：[方案 A 实施计划](2026-11-29-multi-author-deployment-plan-a-implementation.md)、[独立服务端仓库 yanxu-server](2026-11-29-server-auth-repo-plan.md)。按作者裁定，账号/会话/设备/审计/网关/进程编排/开通注销/备份**全部移出本仓库**，本仓库只留 A0 安全加固（Cookie Secure、登录限流与冷却、CSRF、会话撤销、登录审计、收敛未鉴权暴露面）、A1 信任边界（网关注入 HMAC）、A2 vault 实例锁、A3 客户端适配。实测基线：认证开启时 `/openapi.json` 与 `/api` 均 200、登录 10 次错误无 429、`Set-Cookie` 无 `Secure`、同一 vault 可起两个 app。另记三条多用户部署事实：Provider 凭据默认全局共享、本地模型按 vault 复制、反代后限流键退化为网关 IP。该条为计划编制记录；后续实施见 2026-11-29 方案 A 实施条目。

2026-11-29 审计剩余两项（**已完成**）：[记录](../../implementation/reviews/2026-11-28-full-audit.md)。**`chapter_revisions` 加正文快照**：schema 11→12，加 `content TEXT NOT NULL DEFAULT ''` + `_migrate_chapter_revision_content` 补列；三处写入点（create / update / commit 恢复）都存正文，调用方 `story_documents` / `document_service` 传下去。踩坑：`update_chapter` 的 `allowed` 不含 `content`，第一版直接塞 `**changes` 让 86 条测试报 `unsupported chapter fields: content`，改成先 `pop` 出来。**启动时自动补备份**：`ensure_fresh_backup` + `LifecycleHooks.ensure_backup` + `main._ensure_startup_backup`；实测把备份 mtime 推到 30 天前 → 重启 → 自动创建 `auto-20261129-104136.zip`（164MB），`stale: true` → `false`。新增 6 条判据，全量 32 failed 零新增。

2026-11-28 审计修复（**A1/A2 已修，备份已做**）：[记录](../../implementation/reviews/2026-11-28-full-audit.md)。**备份**：`pre-audit-fixes-20261128-213744.zip` 156.9MB / 26 条目 / 20.5s。**A1 刷新索引真的执行**：`_post_rag_index_refresh` 入队后同步跑 `StoryJobWorker.run_once` 再回读真实状态，响应从 4 字段变 7 字段、`status` 从 `queued` 变 `succeeded`，实测 0.1s 完成；顺带修了「同步执行后同一 request_id 重放会新建 job」的幂等缺陷（查幂等账本还回原 job）。两条测试假设过期已改（不是迁就实现，是语义真的变了）。**A2 备份年龄可见**：新增 `backup_directory` / `backup_age_seconds` / `backup_is_stale`，`/health` 报 `{age_seconds, stale, max_age_seconds}`。踩坑：第一版把 `_backup_status` 插在装饰器和 `health_check` 之间，服务起不来。新增 6 条判据，全量 32 failed 零新增。**还没做**：`chapter_revisions` 加正文快照（需作者定）、自动补备份。

2026-11-28 全面审计（**两项需马上处理**）：[报告](../../implementation/reviews/2026-11-28-full-audit.md)。**A1 后台任务队列没有消费者**（高）：作者点「刷新索引」→ API 返回 202 `queued` → 30 秒一动不动，库里 `worker=None`；`StoryJobWorker` 只在特定路由里被同步调用，**没有后台循环 claim 队列**，所以 10 章索引从 11-26 起一直 `dirty`（coverage 41%），Agent 检索用旧正文。手动 `run_once` 立刻成功（17/17 就绪、coverage 1.0）—— 索引本身没问题，缺的是「谁来跑」。**A2 备份 20 天没更新**（高）：`backups/` 只有 11-08 的两份，story 库已从 166MB 涨到 200MB，且没有自动备份机制。**审计事故已记名**：测并发写时覆盖了作者真实第一章，从 `agent_v2_operations.result_json` 找回 11-26 03:14 的完整正文（hash 完全匹配）恢复，10/10 章现已一致；这暴露 `chapter_revisions` **只存 hash 不存正文**的设计问题。其余全部正常：188 个 GET 端点零 5xx、六个主界面零 4xx 零 JS 错误、并发写正确冲突、危险操作有闸门、错误信息可读。

2026-11-28 第六轮：授权模式复查（**修好一处，记名一处**）：[记录](../../implementation/reviews/2026-11-25-p1-audit.md)。**策略本身没问题**：三模式差异合理（`ask` 31 个写工具要审批、`auto` 22 个走会话授权 + 6 个高风险仍审批、`full` 31 个放行），`apply_story_proposals` 三模式都要审批。**修好的**：回合中途改模式不生效 —— `_prepare_claimed_run` 在回合开始时读一次 session 并把模式塞进 context，之后所有工具调用都用那个快照；新增 `live_authorization_mode(context)` 让执行闸门每次现读。**没修好的（已记名 xfail）**：卡挂着时改模式，批准后恢复失败 `checkpoint 的指令指纹已变化` —— 量出来 checkpoint 存的是 13068 字符（发给模型的那份），恢复时重新生成 11805 字符，**差 1263 字符不只是授权措辞**，两边来源不同。试了三版剥离都失败，已回退；修它要统一「指令指纹算哪一份」，是设计决策不是 bug fix。

2026-11-27 第五轮：对话中改授权模式不生效（**已修**）：[记录](../../implementation/reviews/2026-11-25-p1-audit.md)。作者报告「本项目授权模式在对话中更改不起作用」。真实 vault 量到 `attempt_mode=ask` 而 `session_mode=full` —— 根因两处：① 提交时 `provider_snapshot["authorization_mode"]` 把模式固化进 attempt config；② 运行时 attempt 快照**优先于** session。授权模式不是历史事实，是「这一刻的许可」，每次工具调用都该问最新值。三处修法：不固化、运行时 session 优先、从 `_resume_config_fingerprint` 去掉该字段（留着会让恢复因「指纹变了」被拒 —— 第一版只改前两处时 `test_agent_stub_provider` 当场红）。新增 3 条判据。

2026-11-27 第四轮：工具清单快照 + 两个真实信息泄露（**既有失败 34→32**）：[记录](../../implementation/reviews/2026-11-25-p1-audit.md)。`test_tool_scope_inventory` 报「未入册 13 个工具」，第一层原因是**探针表过期**（不在 `ARGS` 里 → `_invoke` 传空参数 → 全部 `ValidationError`），补上后又发现 14 个同类。第二层才是真缺陷：`get_material_extension_properties` / `_read_material_state_at_position` **被挡时把实体 id 端在顶层**（同族的 `get_material_schema` 回 `{"available": false}`），已改用 `_DIRECT_SCOPE_LOOKUP_UNAVAILABLE`；`query_story_state` 把 `private` 关系的正文端给了**作者档**（DEC-007 说那一类连作者档也不进模型输入），新增 `_withhold_private_records`。踩了三个坑：改错位置（正文在 `domains.canonical.timeline`）、`visibility` 在内层、插入方法挤掉了 `@staticmethod`。新增 1 条判据。

2026-11-26 第三轮：提交响应的 `turn` 可以是 null（**既有失败 37→34**）：[记录](../../implementation/reviews/2026-11-25-p1-audit.md)。37 条既有失败里 `TypeError: 'NoneType' object is not subscriptable` 出现在 **5 个文件、9 处** —— 同一根因。`POST /api/agent/sessions/{id}/messages` 的 `turn` 可以是 `null`（提交还在 `waiting_predecessor`/`preparing`/`compacting`），这是 harness 升级 `293d873` 引入的异步准备，但 9 处测试直接 `["turn"]["id"]`，错误信息完全指不到「还在准备中」。修法：两条提交路由同形（都带 `submission` 准备状态）、`conftest.py` 加 `submitted_turn` / `wait_for_submitted_turn` 两个 helper、9 处测试按产品节奏等。新增 3 条判据。**一条改不动的已记名**：`test_agent_http_forwards_one_shot_reasoning_effort` 把 `_schedule_turn` 换成空函数，回合根本不会建 —— 那是测试自身缺陷，修它属单独一轮。

2026-11-25 收尾：未跟踪文件、既有失败与浏览器门（**三项完成；两个待裁项已裁决；额外发现的界面缺陷已修，浏览器门 367/0**）：[记录](../../implementation/reviews/2026-11-25-p1-audit.md)。**463 个未跟踪文件**分四类：~300 必须进 git（44 个 `backend/*.py` 全被引用，不进则干净 checkout 跑不起来）、107 文档、3 个工具产物目录（`.playwright-mcp/` 14MB、`vault/`、`.pi/`，**已加 `.gitignore`**）、1 个测试污染文件。**根目录那份 27KB `人物.md` 不是作者数据** —— 204 个实体 ID 在真实 vault 里一个都不存在；根因是 `tests/test_tool_access_continuation.py:63` 用 `store.root if hasattr(...) else Path(".")`，而 `StoryStateStore` 没有 `.root`，永远回退到仓库根目录。已修并新增 `tests/test_test_write_scope.py`。**既有失败修好 8 条**（5 个路由快照、schema 版本 7→11、编码门绕开统一入口、`story_word_count_target` 漏登记备份清单 —— 最后这条是我 11-24 加字数目标时引入的真缺陷，被既有判据抓到）。**剩 37 条不动**：5 条作者在途品牌改名、2 条环境依赖（缺 22 个上游 vendored 文件）、30 条需深入 agent 内部。**没有为了让数字变绿而改测试。** **两个待裁项已裁决**：① 不 `git add`（那是 Git index 操作，且 300 个源码文件已在工作树跑了几个月；真正的问题是发布流程，该在准备提交时一次性处理）；② 设全局 timeout 60s（实测最慢 `capability-status` 25.6s、`perf-budget` 26.3s，离默认 30s 只差 4s）。**额外发现并定位一个真实界面缺陷**：批准计划后界面停在「待你确认」—— 根因是 `_notify` 只写库不唤醒 SSE，而 heartbeat 间隔 15s。**第二轮已修好**：上一轮我以为是「唤醒帧污染 events」，错了 —— 最小实验（后端唤醒 + 前端不处理）证明破坏它的是后端唤醒本身，一行响应日志显示暂停返回 **409 `version_conflict`**。真正根因是 `control_version` 过期：批准后 `PlanPanel` 有 800ms 延迟重读，测试在「执行中」出现后立刻点暂停，此时前端还是 `cv=3` 而服务端是 `cv=4`。三处修法：唤醒帧不带 sequence、SSE 端点容忍无 sequence 的帧（以前 `int(None)` 会让流断掉）、控制请求先 `readPlan` 拿最新版本。**浏览器门 367/0**，两条 spec 连跑 3 次全过。新增 6 条判据。教训：先量再改 —— 我上一轮说「需要改流协议」，其实只需要三行。**第 3 项浏览器门偶发项已收**：`graph-face.spec.ts` 单独跑 2.0s、全量跑 30.1s 超时（15 倍差距）—— 根因是 `playwright.config.ts` 没有全局 timeout（用默认 30s），而这条 spec 有 4 处 `expect.poll` + 3 次拖拽。显式给 120s 后全量门 **367/0**。判据第一版写宽了（抓到 9 个起隔离后端的 spec，但它们历史上都通过），收窄到实测失败过的形状（≥3 poll + ≥2 拖拽）。

2026-11-25 P1 审计与五项（**清单已落盘，P1-1~P1-5 全部完成，浏览器门 367/0；统一契约后出现偶发项，单独跑全过**）：[P1 清单](../../implementation/reviews/2026-11-25-p1-audit.md)。**P1-1 交付列表体积**：每行 10,511B 里 `preflight` 占 8,395B（80%），而列表界面不读它 —— 裁掉后 HTTP 响应 55,192B → 7,294B（**-87%**），详情仍保留 preflight。**P1-2 实体列表摘要**：列表把 665 字小传渲染成一行 `truncate`，截到 200 字后 81,999B → 65,265B（-20%）；收益有限是因为最大头是 `options`（14.9KB），而界面确实读它。**P1-4 浏览器门顺序依赖**：`agent-tasks`/`chapter-task-panel` 用共享 vault 却没认领项目（全量跑靠字母序靠前的 spec 顺手认领才「碰巧」通过），`authoring-approval` 在 `goto` 后没等外壳就绪；修后三条单独跑全部通过（30.1s 超时 → 3.1s）。**P1-3 浏览器门不稳定已随 P1-4 连锁解决** —— 全量门 **367/0**（第一次全绿）；我上一轮判断「若干条不稳定项」是错的，真相是一条根因导致多条 spec 连锁失败。**P1-5 错误契约已裁决并实施**：统一成 404 + `project_not_found`。依据是现状多数派 —— 前端 88 处按 404 分支 vs 3 处按 400，后端 80 处 404+code vs 2 处 400 裸字符串；精确量下来真正受影响的断言只有 **7 条**（不是 122）。四个端点实测完全一致。新增 8 条判据。

2026-11-25 P1 前两项（**第一项已修，第二项部分修**）：[记录](../../implementation/reviews/2026-11-24-p0-audit-round2.md)。**浏览器门顺序依赖**：`agent-tasks` / `chapter-task-panel` 用共享 vault 却没认领项目，单独跑被初始化弹窗挡住（全量跑靠字母序靠前的 spec 顺手认领才「碰巧」通过）；`authoring-approval` 在 `goto` 后没等外壳就绪就搜索侧栏。修后三条单独跑全部通过（30.1s 超时 → 3.1s）。**错误契约（部分修）**：同一个「项目不存在」有四种形状（400 裸 / 404 带 code），界面无法判断。我第一版把 400 全改成 404，**全量跑出 6 条新失败** —— 仓库里有 122 处断言 400，那是契约变更，已回退。保留的部分：`projects.py` 的 creation-guide 改指 `existing_context_for_runtime`（P0-4 漏网之鱼，幽灵项目不再返回空引导）。统一状态码待作者裁定，判据标 `xfail(strict=True)`。新增 7 条判据。**注意**：浏览器门修好两条后又浮出 `plan-stream-recovery`（SSE 重连），已用对照实验排除与本轮无关 —— 这个门有若干条不稳定项，需单独一轮收。

2026-11-24 第二轮 P0 只读审计（**四个 P0 全部收口**）：[审计与实施](../../implementation/reviews/2026-11-24-p0-audit-round2.md)。重新量 P0，不沿用第一轮结论。**P0-1 字数统计**：前端打 `/api/story/deliveries/word-count`、后端注册 `/api/story/word-count`，真实应用 400 且界面静默 —— 已修，实测从零提示变「全书 10,248 字」；新增 `tests/test_frontend_api_paths.py` 把前端所有 `/api` 字面量与 OpenAPI 路由表比对（模板字符串按前缀归一化，否则 83 条假缺陷），能一次性挡住同类错误。**P0-3**：8765 上的服务是 14:04 启动的旧代码，重启是作者动作（会打断在跑的 Agent 回合）。另记一次操作失误：审计自动保存时在作者正文里留了 4 个字，已完整还原（磁盘 hash 与探针前逐字节一致、探针版本已删、其余 9 章未动）。**P0-4 新发现并已修**：不存在的项目能读字数/时间线/蓝图（200）、还能**写**字数目标（真实 vault 因此多了一行，已清）；根因是 `ProjectContextRegistry.get` 从不检查项目存在，而 9 份 `get_project_context` 副本全落到同一句上。拆成 `context_for_runtime`（工厂，生命周期流程用）与 `existing_context_for_runtime`（读，必须存在）两个入口 —— 检查放前者会让建项目 400（实测）。幽灵 4/4 被拒、真实项目 4/4 正常。**8765 已重启（2026-11-25 10:09，作者授权）**：四个 P0 在真实服务上逐条验证 —— 字数 200（10,248 字）、交付下载 4/4 200 且字节与磁盘逐字节一致、`/health` 带 `code` 且 `stale: false`、幽灵项目 404/400 全拒；界面零 4xx 零 JS 错误；真实 vault 10/10 章 hash 一致、无幽灵行。**重启已证明安全**：实测 0 个 running attempt、0 个 active job，历史 5 条 `outcome_unknown` 全部保留正文；在 vault 副本上完整模拟重启 —— `/health` healthy、`has_file` 全 True、下载 4/4 200、字数 200、幽灵项目 400、界面零 4xx。**第四轮补验静默失败与调用契约**：前端 17 处空 catch、后端 24 处 `except: pass` 逐条看过，全是刻意的，无新 P0；新增「前端调用的 HTTP 方法必须被路由支持」判据（注入 `POST /api/search` 能精确报出），并给扫描器本身加了看守（154 条调用里 108 条是多行，只匹配单行会漏一半）。**P0-3 的界面那一半也做了**：`/api/config` 带 `codeStale`，外壳渲染一条橙色窄条（实测：追加一行注释 → 提示出现且可见，还原 → 消失）。**P0-3 的代码部分已修**：`/health` 现在带 `code.digest`/`code.stale`，磁盘代码比进程新时报 `degraded`、`/health/ready` 报 503（实测：追加一行注释 → degraded，还原 → healthy）；摘要按内容算不看 mtime（`git checkout` 不算代码变了）。新增 `backend/code_digest.py` + 6 条判据。**第三轮补验写路径**：并发写（带/不带 CAS）、正文往返、50 万字章节、字数口径 —— 全部正确，无新 P0。**P0-2 的端到端证据已补**：把真实 vault 复制到 `/tmp` 起独立服务（8799）跑完整 HTTP 链路 —— 4/4 下载 200、`has_file` 全 True、`byte_size` 真实值、备份 139 MB、缺失文件报 `artifact_file_missing`；真实 vault 全程只读。

2026-11-24 交付下载修复 P0-2（**六项中五项完成，第 6 项按裁定不做**）：[计划](2026-11-24-delivery-download-repair-plan.md)、[实施与验证](../../implementation/reviews/2026-11-24-delivery-download-repair.md)。真实 vault 上 4/4 交付下载返回 400、界面点击零反馈；根因是 `artifact_path` 存绝对路径且从不重写。新增 `backend/delivery_paths.py`（后缀表唯一副本 + 解析器，顺序为相对→basename→绝对，反了会让升级副本读源 vault）+ 一次性迁移。真实 vault 实测：4 行改写成相对路径、`byte_size` 从 4/4 `None` 变真实值、备份从「整体拒绝」变 **139 MB 成功**；epub/docx 备份从被拒变成功；升级副本解析到自己的 vault。新增 13 条后端 + 2 条前端判据，均先红后绿。全量 Python 45 failed / 5436 passed（基线 49，无新增），前端 2016 通过。

2026-11-24 多作者部署与协作（**方案 A 已实施；方案 B 待裁定**）：[方案 A：多作者独立工作区](2026-11-24-multi-author-deployment-plan-a.md)、[方案 B：同一本书多人协作](2026-11-24-collaborative-authoring-plan-b.md)。A 用「一用户一 vault 一进程」做隔离，不改数据模型，账号服务独立仓库；B 拆成 B1 章节认领（2–3 周，覆盖「一人一章」）、B2 正文版本历史（3–4 周，B3 前置）、B3 分支与三方合并（2–4 个月）、B4 角色权限（2–3 周）。两份方案都要求先做 A0 的 5 项安全加固（`https_only`、登录限流、CSRF、会话撤销、登录审计）。该条为方案编制记录；方案 A 后续已实施（见 2026-11-29 条目），方案 B 待裁定。

2026-11-24 Harness 连接层两个问题（**已修**）：[诊断与修复](../../implementation/reviews/2026-11-24-harness-runtime-errors.md)。P1 `HarnessRuntimeMismatch` 的诊断被吞 —— HTTP 层报 500「Agent service failed」、回合失败分类报「Agent 运行失败」，两处都改成保留完整诊断（503 + `harness_runtime_mismatch`）；P2 启动时不校验发行物导致 `/health` 假绿 —— 加 `LifecycleHooks.verify_harness`（失败不崩只记日志），`/health` 报 `degraded`、`/health/ready` 报 503。新增 10 条判据，ruff 全绿。

2026-11-24 蓝图采用状态修复（**两个症状，一真一假**）：[诊断与修复](../../implementation/reviews/2026-11-24-blueprint-adoption-status.md)。症状「要刷新网页才对」是真 bug —— `onRefresh` 只重读内容面，补上重读章节列表；症状「显示未采用」不是 bug 而是文案误导 —— `legacy` 档有内容但没走过采用流程，文案从「旧章规划（未采用）」改成「有内容，尚未采用」。真实 vault 10 章的状态与数据完全对得上；单测 2014 通过。

2026-11-24 创作者缺失功能（**五项全部完成**）：[计划](2026-11-24-creator-feature-gaps-plan.md)、[实施与验证](../../implementation/reviews/2026-11-24-creator-feature-gaps.md)。补齐 5 处创作者视角缺口：导出 EPUB/DOCX（标准库手写，不引入新依赖）、字数统计与目标（口径与前端 `textStats` 一致）、全文搜索替换（dry_run 预览 + 中断如实报告）、时间线视图（只读，图谱面第三种读法）、角色出场统计（三条来源推断并标注 `via`）。新增 41 条后端 + 11 条前端测试；`ruff` 全绿，单测 2013 通过。

2026-11-23 后端整改（**P1/P2 完成，P3 不做**）：[计划](2026-11-23-backend-remediation-plan.md)、[实施与验证](../../implementation/reviews/2026-11-23-backend-remediation.md)。按后端只读审计（322 端点、`agent.sqlite3` 392MB、`agent_v2_events` 98,590 行）关闭 1 项 P1（加 `ruff` 闸门并接进 CI 3 个 job，修 **2 个 F821 真 bug**、4 个 F811、10 处重复装饰器）与 2 项 P2（请求耗时中间件、慢查询日志）。P3 统一错误模型明确不做（251 处，会破坏既有前端契约）。`ruff check backend` 全绿，新增 12 条测试，存储层 107 条通过。

2026-11-23 前端第三轮整改（**全部完成**）：[计划](2026-11-23-frontend-round3-remediation-plan.md)、[实施与验证](../../implementation/reviews/2026-11-23-frontend-round3-remediation.md)。按第三轮只读审计（缓存策略/请求瀑布/错误恢复/慢网络/CLS）关闭 1 项 P1（固定路径静态资源加 `no-cache` + ETag，logo 82KB → 条件请求 0 字节）与 3 项 P2（故事资料面加重试、错误文案改人话、「读取中」加 `role=status`）、2 项 P3（目录与章节请求短时去重，冷启动 API 8 → 7 次、重复 0）。最终 typecheck/lint(0 error)/build 通过，单测 2002、浏览器门 366/1（那 1 条是既有失败）。

2026-11-23 前端 P1–P3 整改（**P1/P2 完成，P3 部分**）：[计划](2026-11-23-frontend-p1-p3-remediation-plan.md)、[实施与验证](../../implementation/reviews/2026-11-23-frontend-p1-p3-remediation.md)。按 2026-11-23 在运行应用上的只读审计关闭 1 项 P1（图谱面漏出 world_rule/faction/planned/completed）与 6 项 P2（清单排序、类型筛选、离屏跳过渲染、reduced-transparency 注释、流式 live region、清失效 lint 指令），P3 完成 profile 编辑器合并与 `Timeline` 2865→1132 行拆分，`Composer` 明确留待下一轮。最终 typecheck/lint(0 error, 34 warning)/build 通过，单测 1994。

2026-11-23 前端 P1–P2 整改（**全部完成**）：[计划](2026-11-23-frontend-p1-p2-remediation-plan.md)、[实施与验证](../../implementation/reviews/2026-11-23-frontend-p1-p2-remediation.md)。按 2026-11-22 只读审计关闭 4 项 P1（文稿树覆盖层判据/出口/焦点、首屏 logo 瘦身、深色首屏闪白、图谱清单替代与触屏目标）与 9 项 P2。首屏传输 921KB→356KB，1440 下文稿树不再压正文，图谱新增清单读法。最终 typecheck/lint(0 error)/build 通过，单测 1970、浏览器门 367/0、bootstrap 30 通过。未启用 noUncheckedIndexedAccess，未改后端契约。

# StoryIDE 计划入口与状态

2026-11-15 起步提示展示修正（**已完成**）：普通聊天移除常驻推荐，active默认一行折叠入口，暂停后隐藏，未知操作核对保留。完整前端1920、相关浏览器10及补充2、build/typecheck通过，Web已更新。[记录与截图](../../implementation/reviews/2026-11-15-creation-guidance-quiet.md)。

2026-11-15 新作品聊天创作引导（**实现与受影响自动验收完成，Web已启动；真实体验待内测**）：[方案](2026-11-14-story-creation-guidance-plan.md)、[实施与验证](../../implementation/reviews/2026-11-14-story-creation-guidance-implementation.md)。聊天串起“想法→蓝图草案/作者采用→最小资料→首章蓝图→正文草稿”，可跳过/暂停，首页与初始化保持。前端1917、相关后端207/53/173（重叠）通过；完整浏览器首跑360/361，唯一回归修复后受影响22项通过。全量Python残余42失败关闭新策略仍复现，Q01/Q02与桌面新包未计通过。

2026-11-10 全站后续优化收口（**全部完成**）：[当前计划](2026-11-10-ui-finish-plan.md)、[实现与过程](../../implementation/reviews/2026-11-10-ui-finish.md)。三批覆盖会话导航恢复、错误重试、搜索键盘/焦点、共享触屏控件和辅助设置中文。最终完整前端1894、浏览器359、类型检查/构建与diff检查通过；补短高侧栏与计划弹窗焦点竞态，27张合成截图归档。Web已更新，后续范围以本条为准。

2026-11-09 工作区连续性续轮（**两项完成**）：[计划与状态](2026-11-09-workspace-continuity-plan.md)、[实施与验收](../../implementation/reviews/2026-11-09-workspace-continuity.md)。关闭上轮记名的换作品刷新恢复和图谱缩窗适配，补长名称节点边缘裁切；保留未保存保护与手动布局。完整前端1884、相关浏览器15、构建与diff检查通过，Web已更新。

2026-11-09 全局 UI 精修（**五项均已完成**）：[实施顺序与验收](2026-11-09-global-ui-polish-plan.md)。焦点/触屏、设置文案、图谱直接关联、交付识别与蓝图异常状态均完成；首页保持。完整前端1883、最终同轮浏览器20与焦点专项1通过，build/typecheck通过。仅临时vault，Web已更新，桌面包未重打。[验证与边界](../../implementation/reviews/2026-11-09-global-ui-polish.md)。

2026-11-08 审校EOF排查（**本地上下文工具缺陷已修复；上游关闭原因待网关日志**）：[事实与修复](../../implementation/reviews/2026-11-08-review-eof-context-read.md)。最后模型流在推理阶段缺少结束标记，未改报成功；普通对话上下文占位的budget KeyError已关闭，相关256项通过且vaultguard clean。8765已正常重启生效，原失败任务未重试，作者正文/模型配置/index未改动。

2026-11-08 桌面启动页精修（**源码与开发原生验收完成，安装包未重打**）：[实施与验收](../../implementation/reviews/2026-11-08-desktop-boot-polish.md)。墨青/中文品牌、稳定呼吸、真实等待/折叠诊断、主题首帧与刷新同步、桌面目录确认后直达作品信息。前端1877、桌面84、浏览器11、后端聚焦34通过；真实Electron+开发sidecar重开通过，24张截图归档，作者App/数据/index不变。

2026-11-08 首次初始化弹窗（**SETUP-01–03 已完成**）：[当前方案](2026-11-08-project-setup-modal-plan.md)、[实施与验收](../../implementation/reviews/2026-11-08-project-setup-modal.md)。删除首页新增引导，恢复原首页；改为存储位置→作品信息→可选AI的初始化弹窗。此决定取代下方ONB首版的展示/完成规则，保留项目身份API和草稿保护。全量前端1870、Bootstrap/身份35、桌面82、最终浏览器16项通过，build/typecheck通过；22张截图归档，Web新构建已生效，桌面包未重打。

2026-11-08 首次使用与新作品起步（**ONB-01–04 历史首版，展示规则已被上方弹窗取代**）：[方案](2026-11-08-project-onboarding-plan.md)、[实施与验收](../../implementation/reviews/2026-11-08-project-onboarding.md)。保留首页与墨青基线，接入想法/Markdown导入/手写三路径、命名、跳过重开、真实保存/导入判据及项目隔离。前端1868、后端相关144、最终相关浏览器21项通过，原性能预算保持。Web已备份状态并更新；ZIP文稿解析、真实Provider质量和桌面新包未计通过。发布清洁门仍受工作树未跟踪文件影响，未操作index。不改变其他活动计划的状态。

2026-11-04 三端 Alpha 内测打包：macOS arm64/x64、Windows x64、Linux x64 原生构建及 7 份文件校验完成；真机验收边界和交付目录见[打包记录](../../implementation/desktop-alpha-2026-11-04.md)。

2026-11-01 综合收口（**当前执行入口；2026-11-01 状态：检查点部分交付，AC 32 已验证 / 8 部分，目标已恢复继续**）：[Harness生产闭环与UI完整计划 HUP-00–19](2026-11-01-harness-ui-production-completion-deepseek-plan.md)、[可复制交接指令](../../implementation/harness-ui-production-completion-deepseek-handoff.md)、[20任务进度](../../implementation/harness-ui-production-completion-progress.md)、[40项补充验收](../../implementation/harness-ui-production-completion-acceptance.md)。合并原H50评审、下一步和[全面UI评审](../../implementation/reviews/2026-11-01-ui-comprehensive-review.md)：先保护未保存输入和关闭两项预算反例，再完成唯一宿主Plan生产链与现有对话UI，随后收口扩展/child/完整计量/故障/生命周期/安装/性能。原H50 **54项验收完整保留**。本轮三份原反例实测8 passed / 2 failed，未实施生产改动；以下接续安排保留历史依据，由本综合计划编排当前顺序。

2026-11-01 Harness 0.5.0a1 接续（**M1已有聚焦证据，M2未闭环**）：[H50-00–H50-14 原方案](2026-10-30-harness-0.5.0a1-adoption-deepseek-plan.md)、[当前下一步与可复制指令](../../implementation/harness-0.5.0a1-next-steps-2026-11-01.md)、[原交接指令](../../implementation/harness-0.5.0a1-deepseek-handoff.md)、[进度](../../implementation/harness-0.5.0a1-progress.md)、[54项验收](../../implementation/harness-0.5.0a1-acceptance.md)。已采用0.5.0a1；今天复跑两个显式渲染上限反例仍失败。先收口预算，再集中接通实际宿主Plan三步链及guard/typed预算/Step上下文与产物，随后接现有对话UI并补完整故障/扩展/child grant/安装门。不重做升版，不把测试内装配当生产接入；下方旧YMC/SA状态不替代当前源码与各自验收。

2026-10-24 Electron 桌面版与工作区位置（**三端四目标内测包已完成（2026-11-04）；当前为未签名内测构建**）：[EDP00–EDP05 计划](2026-10-24-electron-desktop-workspace-plan.md)、[可复制交接提示](../../implementation/electron-desktop-deepseek-handoff.md)。以 Electron Forge 承载现有 React/Vite 与 FastAPI sidecar；首次确认统一 vault 根目录，用绝对路径传给后端，项目仍按 `project_id` 隔离。首轮以 `0.6.0a1` 先交 Windows x64 `Setup.exe` 和 macOS arm64/x64 `.dmg`/`.zip` 内测包；2026-11-04 三端四目标内测包已完成（macOS arm64/x64、Windows x64、Linux x64 ZIP）。Tauri ADR 作为历史保留，由新 ADR 明确取代。实施结果见 [进度与验收记录](../../implementation/electron-desktop-progress.md)：Electron Forge 外壳、全局工作区选择、
PyInstaller onedir sidecar 与 macOS arm64/x64 `.dmg`/`.zip` 已落地并通过 shell/sidecar/packaged smoke；
Windows x64 `Setup.exe` 因本机无 Windows 构建环境未产出（CI 工作流已写好未运行），所有产物为未签名内测包。

2026-10-20 MCP 方向核对与客户端宿主接入（**YMC00–YMC08 已实施**）：[YMC00–YMC08 计划](2026-10-20-mcp-client-host-adoption-deepseek-plan.md)、[可复制交接指令](../../implementation/mcp-client-host-deepseek-handoff.md)、[进度与发现](../../implementation/mcp-client-host-progress.md)、[32 项验收](../../implementation/mcp-client-host-acceptance.md)。旧 `mcp_server/` 是外部 AI 调用 Yanxu 的入口；Harness 0.3.0a1 新增的客户端用于 Yanxu 调外部 MCP，两者方向不同。当前已接通 MCP 客户端宿主接入；旧 `mcp_server/` 仍保留为外部 AI 调用入口。本方案覆盖两种传输、动态 schema、唯一网关/账本、具体审批、目录漂移与 unknown 恢复、设置页及安装验收；该条为方案编制记录；实施结果见进度与 32 项验收。

2026-10-19 子 Agent 新缺陷修复（**方案已编制，待实施**）：[RB00–RB05 唯一方案](2026-10-19-subagent-readback-budget-history-repair-plan.md)、[可复制交接指令](../../implementation/subagent-readback-repair-handoff.md)。针对真实任务的读回依赖遗漏、三次额度内收尾和 48K 历史裁剪：先完整独立子归档，再补带精确引用授权的最小工具闭包、预算内收尾/部分结果与 Timeline；28 项逐项验收。保留已修 Provider 名称映射与 SA 三项 P1，未自动修改故事正典、重试原任务或运行真实模型；本轮未通过前不能用旧 SA06 通过覆盖新缺口。

2026-10-18 技能与读取效率修复（**方案已编制，待 Luna 实施**）：[SR00–SR05 唯一方案](2026-10-18-skill-readiness-routing-luna-plan.md)、[可复制交接指令](../../implementation/skill-readiness-routing-luna-handoff.md)。对应反馈1–3：恢复内置技能资产，分离deployable与本批declared，派生现行授权说明，优化只读首批命中/同任务发现及容量收敛。24项验收须有生产链及成本证据；不合并stage/write，不改授权政策，不回退已恢复UI或子Agent修复。本次仅编制方案与核对来源，未启动实施或真实Provider验证。

2026-10-18 UI恢复：已从切换main前的stash `79b02dd`三方合回216条前端改动并构建，保留当前子Agent/Harness修复。typecheck/build通过，浏览器29+2、后端定向35通过；全量前端21项失败与独立原stash逐名一致，无新增。备份、合并取舍与命令见[恢复报告](../../implementation/ui-restoration-2026-10-18.md)。当前为main未提交工作区，原stash保留。

2026-10-18 子 Agent 最终缺陷独立复验：**R-SA01/02/03全部关闭，SA06只读一层首版阻断解除，可按既有逐项证据收口**。[最终报告](../../implementation/reviews/2026-10-18-story-subagent-budget-acceptance.md)、[实际调用后OS退出三例](../../implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py)。原反例14 passed、独立进程3 passed、runtime及相关门禁1289 passed / 1 skipped、ChildRuns9 passed、build通过、浏览器2 passed、安装11/11。HA05其余长期项、SA07–09、性能、真实Provider和发布状态各自保留，不折算为全部完成。下方旧失败/待实施记录为历史。

2026-10-18 子 Agent 正式交付接续（**方案已修订，待实施；HA05 保持部分完成**）：[SA00–SA09 唯一实施方案](2026-10-17-story-subagent-implementation-plan.md)已按当前 main 的 HR 修复结果更新，[可复制 DeepSeek 交接提示](../../implementation/story-subagent-deepseek-handoff.md)。先完整子运行底座（独立 run/attempt、范围、真实根预算、lease/取消/孤儿/跨进程恢复），再只读协作与 Timeline；SA-AC01–26 全部有证据前不关闭 HA05。随后自有草稿、受限业务写入、多层委派按 SA07–09 的 12 项分期条件推进，只读/一层不作为永久限制。本次 HR 定向复核 67 passed，未启动 SA 实现。

2026-10-18：Harness 接入验收缺陷修复 [HR00–HR07 方案](2026-10-18-harness-adoption-repair-deepseek-plan.md) 与[交接提示](../../implementation/harness-adoption-repair-deepseek-handoff.md)：先关闭独立验收发现的 R1–R5（子任务资料范围、终态重读、幂等准入、RSS 量具有界退出、性能证据闭环）以及两个相邻门禁（授权 API 组合 500、故事评测入口），再接续 SA 新增能力。执行状态见[修复进度](../../implementation/harness-adoption-repair-progress.md)与[验收表 HR-AC01–24](../../implementation/harness-adoption-repair-acceptance.md)：**本轮缺陷与两个相邻门禁全部关闭**；性能两条预算仍未达（启动 RSS 超约 1.9 MiB、整回合沿用历史未达标记录），**HA 整体验收仍不通过**；已落地的 HA/SA 能力保留复用。

2026-10-17：Harness 接入阶段的源码依赖与 main 合并验证见 [合并验收记录](../../implementation/harness-main-merge-verification.md)；后续 [SA00–SA09 子 Agent 计划](2026-10-17-story-subagent-implementation-plan.md) 保留，尚未自动启动。已落地的子任务能力在 SA00 复核后复用。

更新：2026-10-09。本页用于区分当前执行、已交付基线、延期与历史方案；具体任务状态以实施进度和实际代码为准。本页不把历史计划的完成声明当作本轮实测。

2026-10-08 Agent 会话库、记忆与故事知识库隔离：[实施方案](2026-10-08-agent-session-knowledge-mount-plan.md)定义独立 `agent.sqlite3`、可重建 `knowledge.sqlite3`、会话续接与经作者确认的项目记忆分域、历史按需搜索、按项目只读知识挂载、旧库/备份迁移与快速受理合同。S0–S5 已在当前工作树实施；全量 Python、clean vaultguard 与旧 vault 跨树恢复通过，浏览器及 clean-worktree 安装门的边界见[开发档案 DEV-20261009-001](../../DEVELOPMENT.md#dev-20261009-001)。未提交或推送。

2026-10-08 Agent 工具路由：[最终方案 v1](2026-10-08-agent-tool-routing-plan.md)统一采用任务约束、多意图语义召回、read/propose/generate/apply 四档过滤、依赖组装与有界发现。新增写作偏好/对话任务/故事事实标签，区分候选与本体修改。目标锁定 current-main，三树目录/schema 导出、run_bash 注册与 stage_material_change 自动采用差异见[核对报告](../../implementation/tool-routing-audit-2026-10-08/README.md)；禁止通用命令/文件写入替代结构化故事工具，context reader 默认二选一。TR00–TR06 尚未按本方案验收，预算/暴露模块同期 WIP 在 TR00 核对复用。已配置且通过评测的 Embedding 可用时走 hybrid，否则回到规则/发现；授权仍经原网关，checkpoint 绑定实际清单。本轮仅设计与只读导出，不声明模型质量或运行时验收。

2026-10-08 Agent 可靠性与作者工作流计划 AW00–AW11：按用户指示在隔离 worktree 完成实现与交接。实现阶段已完成；全量 Python/前端/浏览器门已运行但保留若干已分类的 WIP、平台与旧浏览器定位器失败，不宣称全项目全绿。修复排队写作任务被父 Agent working memory 更新立即判 stale 的问题。完整验收、命令、失败分类与未验证边界见[AW11 验收](../../implementation/agent-author-workflow-acceptance.md)、[AW11 交接](../../implementation/agent-author-workflow-handoff.md)、[开发档案 DEV-20261008-001](../../DEVELOPMENT.md#dev-20261008-001)。[实施计划](2026-10-06-agent-reliability-author-workflow-plan.md)的 AW11 已结项；未提交/推送。

2026-10-06 界面精修（UI 规范 v1 落地）：[设计规范](../../design/storyide-ui-spec.md) 是数值与规则的唯一真相，[实施计划](2026-10-06-ui-refinement-plan.md) 分 U01–U15 落地字阶收敛（退休 12px、补上正文档 14/1.75）、等宽数字、圆角与间距收口、三栏同构、输入区控制行重排，以及五个工作面的结构改动（故事资料分组、图谱表现、蓝图两栏与新建章节、交付告警块、设置分组）。设计稿是 Figma 页面 `StoryIDE · 前端精修 2026-10-06`（11 帧），改造前基线截图在 `.planning/2026-10-06-premium-ui-refresh/shots/`。规范 §8 列了九项代码已达标项，本轮不重复施工。

2026-10-05 面向作者的故事资料体验：[完整设计草案](../specs/2026-10-05-author-materials-experience-design.md)覆盖资料列表、八类预设详情与项目自定义资料类型；提出作者重点、空字段隐藏、专属档案、关系/剧情/秘密按需展开及可选扩展属性。自定义类型可有独立模板、分组和搜索，以普通资料或明确的预设档案方式承载；类型改名保ID、已使用类型可停用。后续 AM00–AM23 已完成（2026-10-06 补验），见 [资料库验收](../../implementation/author-materials-acceptance.md)。设计与追加边界见开发档案 DEV-20261005-019 / -020。

上述资料体验已追加[DeepSeek实施方案](2026-10-05-author-materials-experience-deepseek-plan.md)与[可复制交接提示](../../implementation/author-materials-deepseek-handoff.md)：AM00–AM23分三批覆盖作者查阅/维护、自定义类型/属性/模板、复制/AI候选，固定模块、数据与接口合同、逐任务RED/GREEN和验收门。

进度（2026-10-06，承接执行会话 `muva765m-lf96mk`）：**AM00–AM23 已交付**（A–C 作者查阅/维护、D 数据/生命周期/HTTP、E 复制与 AI 候选均已闭环）；AM19 检索/笔记层保护由 DEV-20261006-001 闭合；AM15/AM16/AM18/AM20/AM22 已完成（只剩 AM22 的“多 owner 一次性采用”一处已记录收窄）。最终结论见[最终验收](../../implementation/author-materials-acceptance.md)、[A–C 验收](../../implementation/author-materials-ac-acceptance.md)、[D 阶段验收](../../implementation/author-materials-d-acceptance.md)与[最终交接](../../implementation/author-materials-handoff.md)。

2026-10-05 Agent 对话与输入区交互重整：[实施计划](2026-10-05-agent-composer-experience-plan.md) 的 A–F 已实施；复审问题已修正并复核。生产构建与全量浏览器 **136 passed**，Composer 最新聚焦回归 **54 passed**。全量 Vitest 与 Python `vaultguard` 最近一次完整结果仍有未归入本功能的项目级失败或 Windows 环境限制，详见[开发档案 DEV-20261005-005](../../DEVELOPMENT.md#dev-20261005-005)。改动留在 `codex/agent-composer` 隔离 worktree，未提交或推送。

2026-10-05 Agent 对话与输入区交互重整：[完整方案](2026-10-05-agent-composer-experience-plan.md)已按作者意见整合回答/执行记录/产物、Codex 风格 `/` 与 `@` 弹窗、目标模式、参考资料高级入口和 `+` 文档导入；当前是待评审方案，未实施，不改变当前开发主线。

2026-10-05 sqlite-vec 性能接续：[性能跟进计划](2026-10-05-sqlite-vec-performance-followup.md)覆盖同次 metadata 扫描复用、保留路径安全的 scandir 与等价资格/算分 SQL；每查询对账、原夹具和预算保持。实际进度与验证见[开发档案](../../DEVELOPMENT.md)，生产性能结论见[验收](../../implementation/sqlite-vec-acceptance.md)。

2026-10-04 AI-Novel-Writer 借鉴与创作入口：[章节能力融合方案](2026-10-04-ai-novel-writer-integration-luna-plan.md)继续覆盖后端成果投影、来源冻结、指定候选审稿/修稿及指定提纲；[前端工作流/入口方案](2026-10-04-frontend-workflow-entry-luna-plan.md)已按作者要求**暂时搁置**，等待“蓝图”入口位于“交付”上方的产品思路确定后修订。F01–F09 暂不执行；融合方案中依赖前端保护和端到端接线的验收门也已标出。状态变更见开发档案 DEV-20261004-038；两份方案均未实施验收。

2026-10-04 下一批检索优化：作者要求详细规划并排期，新增[SQLite + sqlite-vec SV00–SV09 实施计划](2026-10-04-sqlite-vec-retrieval-plan.md)，排在蓝图 B14 验收交接之后，单实施者预计 10–12 个工作日（含 1–3 天缓冲）。范围为普通 BLOB + 原生距离函数、向量空间身份、文件增量、显式刷新任务、现有设置与生命周期/生产路径性能验收；全部待实施，不把 vec0/模型更换夹带进首批，也不阻塞蓝图。D1 以蓝图交接与执行环境就绪为起点，见 DEV-20261004-045。

2026-10-04 剩余故事资料类型专属档案：Task 1–8 的 13 kind 目录/profile/详情策略已实施；Task 9 的资料范围定向验证通过，全项目浏览器门仍有未归入本专项范围的失败。人物与世界规则沿用既有模块；location/item 保留旧身份并兼容规范档案；event/thread/fact 仍以专用记录为准，旧实体只读显示。设计见[资料类型说明](../specs/2026-10-04-story-material-type-profiles-design.md)，步骤见[实施计划](2026-10-04-story-material-type-profiles.md)，验收边界见开发档案 DEV-20261004-035。

2026-10-04 故事资料旧兼容条目入口：旧 event/thread/fact 详情进入各自专用管理面的导航已实施，专项回归/typecheck/build 通过，见开发档案 DEV-20261004-036。导航不按名称关联、不迁移旧数据、不新建 profile。逐项诊断和模块边界见[设计说明](../specs/2026-10-04-story-material-legacy-entry-design.md)，步骤见[实施计划](2026-10-04-story-material-legacy-entry-plan.md)。项目级 browser gate 仍有 19 项未通过，本专项没有覆盖或关闭它们。

2026-10-03 世界规则简介与结构化设定：实施代码和定向验证已完成；完整回归中的环境阻塞与既有前端失败见开发档案 DEV-019。简介保留 `summary`，规则设定和所属世界分属独立模块；不适用的通用关系、章节、事实、时点、知情披露和人物区块从 `world_rule` 详情隐藏。边界见[设计说明](../specs/2026-10-03-world-rule-profile-design.md)，步骤见[实施计划](2026-10-03-world-rule-profile.md)，执行记录见[开发档案](../../DEVELOPMENT.md#dev-20261003-019)。

2026-10-03 全部故事资料类型的删除：设计边界见[删除设计说明](../specs/2026-10-03-story-entity-deletion-design.md)，执行步骤见[实施计划](2026-10-03-story-entity-deletion-plan.md)，实际验证与未运行的宽套件见[开发档案 DEV-015](../../DEVELOPMENT.md#dev-20261003-015)。删除项目资料及其结构化关联；章节正文和媒体文件保留；仍绑定规则的世界拒绝删除。

2026-10-03 作者故事资料模型与体验增强：已完成实施，四领域阶段和审查修正的事实与验证边界见[开发档案 DEV-010–014](../../DEVELOPMENT.md#dev-20261003-014)；设计边界见[设计说明](../specs/2026-10-03-author-story-materials-design.md)，步骤与验收条件见[实施计划](2026-10-03-author-story-materials-plan.md)。关系校验、关系类型目录、人物档案、规则归属/同步、时点投影分别位于专责模块；Store facade 与详情面板只委托/接线。

2026-10-02 逐帧视觉复核发现：Figma 新旧 surface/border 变量混用、对话面板 metrics、768px 轨道位置、设置 213 三组排布等仍与当前工作树不一致。当前改进目标见 [视觉差异盘点](../../implementation/figma-visual-audit-2026-10-02.md) 与 [视觉一致性实施计划](2026-10-02-figma-visual-parity.md)。旧状态表里的功能完成标记不代表像素级视觉验收。

2026-10-02 后端巨石拆分：盘点见 [后端巨石职责盘点](../../implementation/backend-monolith-inventory.md)（DEV-20261002-012），拆分顺序、差分方案与每步验收见 [后端巨石拆分计划](2026-10-02-backend-monolith-extraction-plan.md)。实施从第 1 步 `backend/utils.py` 开始。

2026-10-02 用户追加故事资料编辑性改进，实施目标见 [故事资料详情编辑设计](../specs/2026-10-02-story-data-detail-editing-design.md) 与 [实施计划](2026-10-02-story-data-detail-editing.md)。实施完成，已通过后端源码编译、前端类型检查、生产构建与浏览器表单入口核对；章节关联继续由故事线维护，实体范围判定保持服务端只读。

2026-10-03 用户批准故事资料详情页优化；目标、响应式范围与验收条件见 [设计稿](../specs/2026-10-03-story-materials-detail-optimization-design.md) 与 [实施计划](2026-10-03-story-materials-detail-optimization.md)。当前实施事实以开发档案为准。

## 当前唯一开发主线

2026-10-01 阶段更新：N01–N10 已验收关闭（DEV-20261001-098），证据见 [N10 验收](../../implementation/n-acceptance.md) 与 [N→M 交接](../../implementation/n-handoff.md)。作者已要求按 GitHub 最新 main 执行 [M01–M07 详细实施计划](2026-09-30-todo-implementation-plan.md)；M01–M07 已实施（DEV-20261001-099 至 DEV-20261001-117），OPEN-038/039 已关闭。M07 前端与生产 Browser 门通过；环境受限、未验证门及性能比较边界见 [M 验收](../../implementation/m-acceptance.md)与[M 交接](../../implementation/m-handoff.md)。当前事实见 [M 基线](../../implementation/m-baseline.md)、[M 合同](../../implementation/m-contracts.md)与开发档案；[M 计划编制时初始状态快照](../../implementation/m-todo-progress.md)仅作历史。

2026-10-01 V 线（Figma 提案）实施状态：V01–V08 已全部落地（图谱工作面截断出口、设置弹层改成 7 组独立页、详情卡可见性与披露、形象图 `story_assets`；V06/V07 复核确认在 M 期间落地）。作者 2026-10-02 追加「完全按照 Figma 实现所有提案」后，本轮补齐了首屏 101/102/103（浅深）、窄屏 201/202/203、附录 A 007/008/009（含服务端项目计数）、附录 B 012/014/016/017、图谱 214/215/216 的力导向与虚线受限边，以及工作面 204 关联四行式 / 205 交付行列 / 210 检索试跑 / 217 三段式。**当前事实以 [逐帧状态总表](../../implementation/figma-proposal-status.md) 为准**；V 线历史记在 [V 实施进度](../../implementation/figma-frontend-proposal-progress.md)。

2026-10-01 N01–N10 已交付并验收关闭（N04 见 DEV-20260930-091，N05 见 DEV-20260930-092，N06 见 DEV-20260930-093，N07 见 DEV-20260930-094，N08 见 DEV-20260930-095，N10 见 DEV-20261001-098）：[N01–N10 详细方案](2026-09-25-backend-capabilities-qwen-plan.md)的当前合同、B05 去重与隔离基线见 [N 合同](../../implementation/n-contracts.md) 和 [N 基线](../../implementation/n-baseline.md)。最终 P06 A/B 固定门已通过。旧 API、插件及示例、主题、语言包和验收证据继续保留；[RET 专项实施期](2026-09-29-legacy-retirement-plan.md)的删除仍须独立兼容窗口与作者确认。M01–M07 已完成实施，真实 Provider canary 仍依既有 author-gated 约束不运行。

R 主计划 [R01–R09 后端整理](2026-09-25-backend-organization-qwen-handoff-plan.md) 已完成验收；DEV-079 独立复核发现的 app 路由隔离、删除恢复、Provider 慢流刷新三项缺口由 DEV-080 修复并复核，当前全量 Python **1734 passed**，新 P06 A/B 正式窗口满足预算。R→N 最终交接见[handoff](../../implementation/backend-organization-handoff.md)。R01–R08 的边界与历史证据保留如下：R05 最终模型输入 fingerprint、history/backup 协作由 328 项聚焦回归复核（DEV-20260929-056）。R06 完成工具 contracts/schema、scope/path/context 与历史 projector/window/filter policy、story context/search/read/report、file/memory/proposal/narrative workflow adapters、task/turn-order/approval/SSE 宿主协调、唯一 tool-definition catalog、Skills 与 command/Git adapters；76 项目录合同保持，860 项 Agent/core/runtime/story 回归通过（DEV-20260929-057–072）。`agent_tools` 保留唯一 authorization/journal gateway 和兼容 facade，授权无旁路。R07 项目 lifecycle/cache、ZIP、attachment 与 archive temp services 已完成（DEV-20260929-073–075、080）。R08 依赖/纯模块 I/O/router 注册守卫、setuptools 覆盖与安装布局见 DEV-20260929-076。共享工作树保留既有用户与审查材料；clean install 在隔离的当前源码快照执行，没有调整用户 index。

已交付基线：P 线已收口入库（§8 验收 1/2/3/5/6 成立，4 的真实 Provider 复跑按作者 2026-09-25 裁定**记名跳过**）；F01–F07 已完成，详细证据见 [F 专项进度](../../implementation/v0.6.0-frontend-workspace-progress.md) 和开发档案。作者指定的 [K01–K10 故事知识与任务上下文计划](2026-09-22-story-knowledge-context-qwen-plan.md) 已全部通过退出复核（DEV-20260928-029）；性能、范围、迁移与兼容证据见 [K10 验收与交付](../../implementation/k10-acceptance.md)。OPEN-018 仍未裁定，现有界面只表达故事时点，不替代稿件顺序语义。真实 Provider 写作质量仍单独等待作者授权；后续开发按路线图执行，不因 K 计划完成而自动开工。当前事实与证据以 [开发档案](../../DEVELOPMENT.md) 为准。

```text
已交付 0.4.0
    → 0.6.0 Python core：P01…P10 已收口入库
    → 前端体验改进 F01…F07：已交付
    → 故事知识与任务上下文 K01…K10：退出记录与后续修复见开发档案
    → R01…R09 后端整理：已验收并关闭复核缺口（DEV-20260929-078、080）
    → N01…N10 能力补齐：已验收关闭 → M01…M07 已实施；验收限制见 M 验收

原 B05 剩余能力由 N 承接；后端结构整理由 R 承接，均不重开旧 L/H 序列
Node sidecar / TS 插件原样兼容 / 旧 L/H 执行序列：不执行
```

后端收口后接续 [前端工作区改进计划](2026-09-22-frontend-workspace-polish-plan.md)，参考作者提供的深色低干扰工作区样式，在现有 React 前端上增量改进。开工条件见 F01；B05/全局分层不自动成为本计划前置。

生产切换**已经发生**：P09 第 3 步把默认引擎翻到 Python core，P10 让旧模型循环退出。现在生产路径唯一的活动模型循环是 `backend/agent_core/agent_loop.py`，每会话绑定哪个引擎由 `backend/agent_runtime/selection.py` 的判据决定并一次写死。「P03–P06 的 core/Provider 验证不等于生产切换」这句话从现在起只用于解释当时的实施顺序，不再描述当前运行时。

前端 F01–F07 与故事知识/任务上下文 K01–K10 均已收口。K 阶段证据、遗留作者决定及退出状态由开发档案维护；真实 Provider 写作质量不由 stub 结果替代。

## 文档角色

| 文档 | 状态与用途 |
| --- | --- |
| [PRODUCT](../../../PRODUCT.md) | 当前产品方向和作者控制边界；不是版本任务队列 |
| [AGENTS](../../../AGENTS.md) / [RTK](../../../RTK.md) | 工程约束、测试与运行边界；迁移按当前主计划的阶段执行 |
| [项目规划](../../PROJECT_PLAN.md) | 当前排期摘要；其历史汇编不能覆盖本入口 |
| [后续待办](../../FUTURE_WORK.md) | TODO-001～013 已排入 M；逐项实施状态与其余一般候选的权威清单 |
| [M01–M07 TODO 实施计划](2026-09-30-todo-implementation-plan.md) / [M 验收](../../implementation/m-acceptance.md) / [M 交接](../../implementation/m-handoff.md) | M01–M07 已实施；M 验收列出通过、环境阻塞和未验证门；[计划初始快照](../../implementation/m-todo-progress.md)不作进度日志 |
| [V01–V08 Figma 前端提案计划](2026-10-01-figma-frontend-proposal-plan.md) / [V 实施进度](../../implementation/figma-frontend-proposal-progress.md) / [**逐帧状态总表**](../../implementation/figma-proposal-status.md) | V 线全部落地；作者 2026-10-02 追加「按 Figma 实现全部提案」后，首屏 101/102/103＋窄屏 201/202/203、附录 A 007/008/009、附录 B 014/016/017、图谱 214/215/216 与工作面 204/205/210/217 的差距都已补齐。**当前状态、逐帧判据与仍存差距以 [逐帧状态总表](../../implementation/figma-proposal-status.md) 为准**（Provider 下拉按作者裁定待定；深色 214 的未绑定图标与 207 的 h1/h2 横线属设计文件侧待收） |
| [0.4.0 工作区主计划](2026-09-20-storyide-0.4.0-agent-workspace-plan.md) / [T 交接](2026-09-20-storyide-0.4.0-qwen-handoff.md) | 已交付产品/契约基线，不重跑 T01 或重建 frontend |
| [B04/B05 后端计划](2026-09-20-storyide-backend-0.4.0-0.5.0-plan.md) | B04 由 T 任务吸收；B05-01…05 全部延期，包括 B05-04 |
| [Python core P 计划](2026-09-21-storyide-0.6.0-python-pi-agent-core-plan.md) | **P01→P10 已实施完毕并入库推送**（`3710e1a`，评审三条在 `3ad6d6f`）；§8 六条 1/2/3/5/6 成立（5 的进度交付预算经作者重裁为 P95 ≤ 50 ms，整回合那一格仍按移交记）。**验收 4 第一次真跑过**（第六十二次，作者给临时凭据并授权）：provider 可达、拿到终态正文，但报告量出 `text_delta` 为 0 —— 混合帧丢通道那个真缺陷已在第六十三次修完（`MX122` 钉住）。**验收 4 仍不算结**：修完之后复跑一次才算，而复跑要**新的凭据 + 重新授权**（给过的那份出现在对话里，建议已按轮换处理）。`main` 上 CI 的三族红已逐条收口，且**推送后的 CI 复验已到位**：`f7639e3` 那一趟五个 job 全绿，`[perf]` 行里 `"cores":2` / `budgetVerdict:"withheld"` 真走过，a11y 装 CJK 字体后整门 69 passed（专项进度 §69）。版本已按作者 2026-09-24 核准抬到 `0.6.0` |
| [前端工作区改进 F 计划](2026-09-22-frontend-workspace-polish-plan.md) / [F 专项进度](../../implementation/v0.6.0-frontend-workspace-progress.md) | **F01–F07 已交付**。F 的完整范围、退出证据与遗留项见专项进度；真实 Provider 复跑、vendor 跨平台和非 F 线问题仍按各自授权/环境状态追踪。 |
| [故事知识与任务上下文 K 计划](2026-09-22-story-knowledge-context-qwen-plan.md) / [K 专项历史](../../implementation/story-knowledge-context-progress.md) | K01–K10 退出复核通过（DEV-20260928-029）；K10 验收细节见 [K10 交付记录](../../implementation/k10-acceptance.md)。OPEN-018 与真实 Provider 质量保持各自状态。 |
| [后端整理 R01–R09 计划](2026-09-25-backend-organization-qwen-handoff-plan.md) / [R 合同台账](../../implementation/backend-organization-contracts.md) / [R 历史进度](../../implementation/backend-organization-progress.md) | 已验收；DEV-080 修复并复核 R02/R07/R09 三项缺口，全量 Python 与新 P06 A/B 通过；后续 N01–N10 已全部验收。 |
| [能力补齐 N01–N10 计划](2026-09-25-backend-capabilities-qwen-plan.md) / [N 合同](../../implementation/n-contracts.md) / [N 验收](../../implementation/n-acceptance.md) / [N 交接](../../implementation/n-handoff.md) | **N01–N10 已验收关闭**：端到端链、contract differential、旧库恢复、Python/前端/安装/Docker/夹具与固定 P06 A/B 门均通过；M01 基线/合同阶段已开始，产品功能尚未实施。 |
| [后端巨石拆分计划](2026-10-02-backend-monolith-extraction-plan.md) / [巨石职责盘点](../../implementation/backend-monolith-inventory.md) | 六步拆分顺序与六道差分门（D1 公共面冻结、D2 身份等价、D3 搬移不改写、D4 无回指、D5 调用点零改动、D6 打包/锚点）；第 1 步 `utils.py` 拆 7 个平铺模块并留 facade |
| [旧 L 分层计划](2026-09-21-storyide-0.6.0-backend-layering-qwen-plan.md) | 顶部任务处置表有效；历史 L 正文不执行；剩余全局分层 P10 后重估 |
| [旧 H / 0.7.0 方案](2026-09-21-storyide-0.7.0-harness-qwen-plan.md) | 历史撤销方案；不恢复 Node 或 TS 插件源码兼容承诺 |
| 2026-09-03 至 2026-09-19 的计划 | 历史需求、缺陷与实现证据；不自动视为已完成，也不是当前独立执行队列。可被 P 任务引用其不变量与测试，不能按原开工提示词重新实施 |

日期新不自动等于优先级高：具体产品/排期由作者最新决定；当前计划控制实施顺序，progress 提供证据，旧设计不能覆盖作者授权、项目隔离和数据一致性。

## 范围边界

- Python 移植覆盖固定源码版本的通用 core 和必要宿主接入，不宣称整个 pi 包/API 等价或 TS 插件可直接运行。
- Python Provider 当前范围按协议/能力矩阵定义；多个品牌使用同一兼容协议，不等于移植全部 pi-ai。
- 小说工作区继续有效；P 重构不重建前端、不恢复旧 Alpine 迁移、不增加通用插件市场。
- 真实 Provider、性能、包安装、Docker 等未验证项仍须如实记录；文档整理不能将它们改成完成。

审计范围、发现和修正见 [计划一致性审计](../../implementation/2026-09-22-plan-consistency-audit.md)。
