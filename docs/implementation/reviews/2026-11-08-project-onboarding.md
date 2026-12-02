# 首次使用与新作品起步实施记录

> 历史首版记录：作者随后确认将首页引导改为初始化弹窗，并删除首页新增引导。当前展示、完成与恢复规则以[初始化弹窗方案](../../superpowers/plans/2026-11-08-project-setup-modal-plan.md)和[实施记录](2026-11-08-project-setup-modal.md)为准；下文保留原版验证历史。只读项目身份/就绪 API 和草稿保护继续复用。

状态：ONB-01–04 首版已完成。范围为首次使用与作品起步，不改变其他活动计划。ZIP 文稿解析按下文边界不包含在首版内。

## ONB-01

- 新增只读项目起步状态 API；项目行增量添加不透明实例身份和首次使用标记，旧行保守迁移为已有作品。工作区身份保存在 schema_meta，不暴露路径。
- 内容首次登记/故事写入或创建会话后保留“已经使用”事实，清空不会重置；项目删除与备份沿用原 projects 行所有者。
- 先运行新增四条反例，4 failed；实现后项目起步/项目入口/目录统计共 18 passed，vaultguard clean。
- 前端隔离存储、真实正文判断先 RED，随后 4 passed。

## ONB-02–03

- 首页起步区接入命名、想法、导入、手写；跳过与项目菜单重开，项目创建后提供明确“进入并开始”。原高级工作流可展开。
- 文稿与导入仍由原服务和原编辑器负责；真实保存/导入打开才计成果。原输入框有文字时明确提供追加/替换/保留选择。
- 新增反例发现首页未绑定会话的草稿会在打开设置后丢失；改由当前项目的 Agent 内存草稿所有者保留。聚焦回归含 Composer、ProjectShell、ProjectSwitcher 和引导目前 117 passed，typecheck 通过；后续验证继续记录。
- 源码复查纠正方案的 ZIP 假设：当前 ZIP 入口是 Skill 附件，不是文稿解析。首版仅多选 Markdown，界面提示先解压；未引入另一套 ZIP 解析器。导入前预检、同名保留和逐项结果已接入。

## 验证边界

尚未完成浏览器、全量单元与后端受影响回归。未运行真实 Provider、未操作作者 vault 或桌面包。最终结果以下续记录为准。

## ONB-03 收口补充

- 首页想法文本保留在 Shell 所有者的内存中，打开设置不会清空；起步存储仍只保存步骤身份，不保存创作文字或密钥。
- 新增现有会话草稿保护反例：原首页草稿会覆盖目标会话，RED 后修复，两个草稿分别保留。
- 新增跨项目慢完成查询反例：原全局 checking 标记会阻塞下一项目，RED 后改为按作品实例绑定并取消旧查询；迟到章节内容仍按项目、实例、代际、章节 ID 校验。
- 初始作品命名的实例身份保持不变，避免“暂时跳过”因默认作品被创建而失效；命名反例先 RED 后 GREEN。

## 最终验证

- `npm --prefix frontend test`：178 files / **1868 passed**。
- `npm --prefix frontend run build`：包含 typecheck，通过；**420 个源码摘要**，finalize-dist 检查通过（生成摘要前 352 个文件）。
- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_project_onboarding.py tests/test_project_entry.py tests/test_project_catalog_counts.py tests/test_project_backup_service.py tests/test_project_deletion_gates.py tests/test_backend_bootstrap.py tests/test_http_projects_router.py tests/test_story_state.py tests/test_story_api.py`：**144 passed**，vaultguard clean。
- 修改文件 `py_compile` 与 `git diff --check` 通过。
- 前置浏览器：新功能9 passed；扩大组12 passed；上一次合并组21 passed。最后一次源码改动后已重新 build，并再次运行同一21项组；以下以最终日志为准。
- **最终构建相关浏览器 21 passed（1.4m）**：起步9项、浅深色/三宽度的专注与查阅返回6项、文稿懒加载与迟到/失败恢复4项、性能2项。文稿打开P95 **28.7ms**（预算300ms）、十万字输入反馈P95 **8.3ms**（预算50ms）；1000条历史完整渲染1000条、正文缺失0。未放宽原预算。
- 12张起步/保存浅深色1440/749/390截图、最终与中间日志、性能原始报告、420源码摘要对应的353个运行时文件hash已归档至[验收目录](../evidence/onboarding-2026-11-08/)。已人工查看代表性1440/749/390截图；窄屏纵向滚动保留，无页面横向溢出。
- 额外 `tests/test_release_paths.py` 所在组合为96 passed / 1 failed：`test_dockerfile_only_copies_files_a_clean_checkout_has` 报185个 COPY 覆盖的未跟踪文件，包含工作树原有文件及本轮新文件；这是 index/发布清洁门，未通过 stage/commit 或改弱断言绕过。首次命令误用了不存在的 `tests/test_schema_versions.py`，无测试运行；随后改用实际存在的 suites。

## 本机 Web 更新

- 运行测试均使用临时 vault。测试完成后独立执行正常应用更新：确认8765服务没有 queued/running turn 或 attempt，使用 SQLite 在线备份将原 Story 数据库存至 `data/.storyide/backups/pre-onboarding-20261108-story.sqlite3`，再正常停止旧进程并启动唯一新进程。
- 新进程PID7230，`/api/story/projects/default/onboarding` 正常响应。重启前后 projects/chapters/entities/facts/story_commits 行数一致；新增schema元数据不属于业务内容编辑。
- 原有作品就绪判据为不自动展示引导。浏览器刷新即可使用新构建，也可从项目切换菜单手动打开指南。未调用真实 Provider、未重打桌面包。

## 交付边界

首版代码与上述回归完成。真实新作者可用性观察、真实 Provider 写作质量和桌面新安装包不在本轮通过结论内；AI路径验证的是请求准备、原输入保护、具体正文审批入口与服务端正文核验，不伪装为真实模型生成验收。发布清洁门的未跟踪文件问题保留，未擅自提交用户工作树。
