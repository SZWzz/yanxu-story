# 八位内置专家的提示词、技能和自定义复用

2026-12-31 · [使用说明](../guide/agent.md#给自定义助手固定专家方法) · [八份技能正文和案例](expert-skill-content-progress.md) · [许可原文](../licenses/expert-skills-NOTICE.txt)

## 从识别问题到读取方法

- [专家调度](automatic-experts-progress.md)沿用主执笔按需委派、作者点名或排除、仅主执笔和独立推演。每位专家有独立的中文系统指令和技能。主执笔看简短的能力说明，派出任务后，执行器读取对应的应用内置方法。作者选择的项目助手保留原有身份。
- [项目助手的固定方法](expert-skill-policy-progress.md)可在主对话、群聊、提示预览与受邀协作中复用。配置只存名字。缺省不固定。每位最多两种，使固定方法占用保持有界。主模型的候选名单只补充固定方法的中文名。角色原有工具范围不变。
- [设置和界面](expert-skill-ui-progress.md)沿用技能页和对话内折叠行。查看[桌面](../images/creative-planning/expert-skill-fixed-1440.png)及[窄屏](../images/creative-planning/expert-skill-fixed-390.png)。
- [来源调研](expert-skill-references.md)给出四套上游的固定提交。10 份参考方法用中文重新编排，配原创例子。技能目录内附上游许可、适用的 NOTICE 和改编说明。双来源目录另附各自许可原文。外部工具和脚本未引入。私有副本导出时仅把与本机内置版本同名、正文相同的副本识别为原版，不凭名字给自编方法套许可。
- [打包验证](expert-skill-packaging-progress.md)补齐安装探针和容器资源。应用的第三方许可页同时收录汇总文件。

## 实际检查

1. 先复现 16 项执行与目录失败、8 项许可缺失，再实现加载。真实子任务领取时复核开关，受保护的读者输入不附大纲和他人结论。项目同名文件不能接管内置角色。内置方法丢失时明确失败，模型调用次数为零。测试按已发出的模型请求核验，不能把预先创建的模拟客户端算成一次请求。
2. 7,500 上下文的三个协议预算用例因索引膨胀失败。小窗口省略重复的专家索引，保留实际开放的委派说明、目录搜索和按需读取。关闭读者专家后，调度示例和手动选择也应同步生效。排队后撤销可用资格时不会发送模型请求。
3. 叠加使用固定方法和当轮手选时复现重复提示。按当轮有效配置复用已经加载的正文，同时保留选择记录。另测作品库和文件工作区分离时的同名覆盖，确保自定义助手只使用当前可见版本。最终两项通过。
4. 同一段渡船文字独立试用八种方法，人物专家提出不同动机可能，连续性审校区分船靠哪一岸与是否违反规则，文学编辑讨论句末语气词。该轮是同一评估上下文的定性检查。实际分派、盲读隔离、用量和失败情况另用本机脚本和回环模型验证。未调用真实供应商，未评定不同模型的选人频率或文学质量。

## 验收范围

- 后端专项分四组运行。首轮分别 348、434、179、499 项通过。第三组另有一项工作树跟踪检查失败，原因和干净检出验证见下文。增补两项后，重新执行第一组及启动、专家、首批工具和提示缓存用例，440 项通过。各组 vaultguard 均未检测到真实作品库访问。
- 前端全量 282 个文件，3,121 项通过。类型检查、生产构建和 ESLint 通过。浏览器首次按文件名筛选时临时路径里的 expert-skills 匹配整个目录，停止该轮，改为限定文件名的表达式。隔离副本跑通 24 项。最后一次代码调整后另复验自动专家、固定设置、创作协作和追问，5 项通过。浏览器在 1440 和 390 像素下检查了技能开关和实际提示预览。
- 用实际发布输入在系统临时目录中创建独立 Git 仓库与本机副本。干净检出中运行发布路径、专家技能、内置目录、智能体设置与启动检查，136 项通过。核对主工作区未被 Git 跟踪的 106 个镜像输入，临时检出逐字节一致。主工作区原有的暂存区未变，正式发布前仍需纳入这些文件。没有修改跟踪检查或增加已知失败项。
- 最终再次在仓库外实装 wheel，20 个内置技能全部可加载。123 个文件无缺失、无额外文件、无内容差异。31 份专家资源与源码一致。Compose 配置通过。Docker 守护进程不可用，未实跑镜像。

以下是各组的复验命令。浏览器使用临时作品库与独立端口。发布路径跟踪检查需使用包含全部交付文件的检出。

~~~sh
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_expert_skill*.py tests/test_skill*.py tests/test_story_skill_consolidation.py tests/test_agent_skills.py tests/test_agent_tool_skills.py tests/test_agent_environment*.py tests/test_agent_settings*.py tests/test_simulation*.py tests/test_group_chat*.py tests/test_agent_expert_dispatch.py tests/test_agent_creative_team.py tests/test_multi_agent_overhaul.py tests/test_blind_reader_isolation.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/agent_runtime/test_child*.py tests/agent_runtime/test_expert_profiles.py tests/agent_runtime/test_read_first_batch_readiness.py tests/agent_runtime/test_compact_tool_wire.py tests/test_agent_tool_scope.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/test_story_state.py tests/test_story_api.py tests/test_agent_core_boundaries.py tests/test_readme_docs.py tests/test_licenses_endpoint.py tests/test_license_posture.py tests/test_release_paths.py tests/test_harness_startup_readiness.py
PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_agent_context*.py tests/test_story_blueprint*.py tests/test_story_plot*.py tests/agent_runtime/test_*routing*.py tests/agent_runtime/test_prompt_caching_and_prefix.py tests/agent_runtime/test_tool_exposure.py
npm --prefix frontend test -- --maxWorkers=3
npm --prefix frontend run build
npm --prefix frontend run lint
npm --prefix frontend run test:browser -- 'browser-tests/(expert-skills|automatic-experts|creative-team|child-conversation|creative-collaboration(-handoff)?|blueprint-branch-trial|blueprint-workflow)\.spec\.ts$'
.venv/bin/python scripts/skill_package_install_proof.py --evidence "$(mktemp -d)/wheel.json"
docker compose config --quiet
git diff --check
~~~
