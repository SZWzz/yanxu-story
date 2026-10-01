# M01–M07 验收记录

日期：2026-10-01。基线为 GitHub `origin/main` 的 `9f8cab06a40bd594d0463586503fdca8751d842f`。M01–M07 产品实现与验收审计已完成；合并前复核又补齐审稿提交回执的 JSON 预算。门禁结果分列为通过、环境阻塞及未验证，此记录不把环境受限或缺失的比较基线记成通过。

## 验收结论

- TODO-001–013 的功能实现已完成，逐项证据见[实施计划](../superpowers/plans/2026-09-30-todo-implementation-plan.md)和[开发档案 DEV-099–DEV-117](../DEVELOPMENT.md)。M07 关闭 OPEN-038/039。
- 前端全量、TypeScript 类型检查、生产构建、生产 Browser 全量、Docker 配置和 core-only 演示均通过。
- 原始实施提交 `e3aea58` 后、DEV-117 回执预算补丁前的全量 Python 结果为 **1,938 passed、12 skipped、15 failed**。15 项由 Windows 工具/权限条件导致，不以跳过方式记绿；vaultguard 报告 clean。DEV-117 补丁后的 review/workflow 定向套件 **7 passed**；全量 Python 未在该补丁后重跑。此前由实现文件未进入 Git 索引引起的发布路径失败在提交后不再复现。
- 仓库外 wheel 安装、中文目录启动、M01 条件下的完整性能差分与分享/打印单独流程仍未验证。当前可确认的 Browser 性能窗口满足已声明阈值，但没有可用的 M01 同条件原始性能样本计算前后差值。
- 真实 Provider canary 与真实作者 vault 未运行/访问。未抬产品版本。

## 必需门禁

| 范围 | 命令与结果 | 判定与边界 |
| --- | --- | --- |
| Python 全量与真实 vault 护栏 | 原始实施提交后、DEV-117 补丁前运行 `$env:PYTHONPATH='tests'; $env:PYTHONIOENCODING='utf-8'; .\.venv\Scripts\python.exe -m pytest -q -p vaultguard`：**1,938 passed, 12 skipped, 15 failed, 1 warning，410.59s**；`[vaultguard] clean`。DEV-117 后的定向 review/workflow suite：**7 passed**。 | 部分阻塞。全量失败分类见下节；定向套件不替代补丁后的全量复跑。Starlette/httpx deprecation warning 不影响判据。不可把 15 项折算为通过。 |
| 前端全量 | `npm --prefix frontend test`：**59 files / 807 passed**。 | 通过。 |
| 类型检查与生产构建 | `npm --prefix frontend run typecheck` 通过；`npm --prefix frontend run build` 通过，1,799 modules。 | 通过。主 JS 1,284.56 kB，Vite 仍提示 chunk 大于 500 kB；这是报告项，不代表性能门失败。 |
| 生产 Browser 全量 | `$env:STORYIDE_PYTHON='E:\coding\StoryIDE\.venv\Scripts\python.exe'; npm --prefix frontend run test:browser`：**111 passed（3.6m）**，单 worker，临时 vault。 | 通过。覆盖统一资料卡、章节任务、审稿/修稿候选、局部接受与作者写入、未知结果同快照重试、断网保留本地草稿、键盘、窄屏、深浅主题、对比度和结果卡分页。测试日志报告本地离线库 7 项存在。 |
| Docker 配置 | `docker compose config --quiet`：exit 0。 | 通过配置解析；没有 Docker daemon 启动或容器 smoke 证据。 |
| 文档锚点 | `.\.venv\Scripts\python.exe scripts/docs_anchor_check.py`：2,837 anchors；701 OK、408 无从判断、1,728 上游不可核对。 | 没有报告确定性缺陷；408/1,728 是未核对类别，**不是通过**。锚点脚本不替代上游 checkout。 |
| 本地单一 core 路径 | `.\.venv\Scripts\python.exe scripts/p10_core_only_demo.py`：exit 0；3 个模型回合、2 次工具调用；没有小说工具、PydanticAI 或外部进程。 | 通过。演示使用 scripted model，不证明真实 Provider 可用性或生成质量。 |
| vendored reference | `.\.venv\Scripts\python.exe scripts/p01_vendor_reference.py --verify`：失败，固定上游路径 `/Volumes/etx/coding/pi` 在本机不存在，`git show` 无法切换目录。 | 未验证。Browser web server 显示 7 个本地离线库存在，品牌 URL 也在 shell Browser 用例中成功服务；没有执行分享/打印的独立用户流程或内容核验。 |
| 代码格式差异 | 最终提交前运行 `git diff --cached --check`：exit 0。Git 对多份工作树文件提示下次触碰时 LF 将转为 CRLF；无空白错误。 | 通过。CRLF 提示是 Git 行尾转换提示，不是检查失败。 |

## Python 全量的 15 个环境权限失败

1. **4 项 POSIX 命令不在受限 PATH：** `test_run_bash_executes_the_parsed_argv_without_bash` 与 `test_basic_workspace_tools_are_scoped_and_operational` 找不到 `printf`；`test_run_bash_drains_pipes_without_retaining_unbounded_output` 找不到 `cat`；`test_bash_cancellation_terminates_the_child_process` 找不到 `sleep`。
2. **10 项符号链接用例无法创建链接：** attachment service 2 项、document workspace 2 项、K01 context baseline 1 项、project backup 1 项、project deletion 4 项；均在 Windows `Path.symlink_to` 处报 `WinError 1314`（当前进程无创建符号链接权限）。安全断言没有运行到目标行为，不能算通过。
3. **1 项临时密钥权限测试：** `test_p10_provider_canary.py::test_a_temporary_key_file_is_used_and_never_reaches_the_report` 的 `icacls` 无法读取/设置预期私有 ACL，exit code 1。它是测试临时凭据文件的用例；真实 Provider canary 没有运行。
提交前的全量运行还报告 `test_release_paths.py::test_dockerfile_only_copies_files_a_clean_checkout_has`，原因是待交付实现文件当时尚未进入 Git 索引。文件提交后复跑，该用例通过，不列入当前失败。先前发现的 Windows 文本域、清理夹具路径分隔符、R01 临时快照分隔符和文档行号问题也由全量 Python suite 覆盖。

## OPEN-038/039 与容量合同

- **OPEN-038 已关闭。** 共用分页器保证每个故事资料结果视图最多 50 张结果卡；实体、关系、事实、故事线、事件、嵌套节点/事件及详情历史提供分页或按需折叠。全量 Browser 中事件列表用例确认单页最多挂载 50 卡，仍可浏览后续页并返回。
- **OPEN-039 已关闭。** 故事 JSON 响应 cap 为 512 KiB。故事结构写请求在 route/owner 副作用前限制为 480 KiB，为回执 envelope 留 32 KiB。候选 PATCH/apply 保持其独立 512 KiB 请求限制。超大 JSON 读取/响应返回 `413 response_too_large`；可能已提交的 2xx 写操作回执过大时返回 `503 outcome_unknown`，有可解析资源 ID 时随响应提供。所有分支都不截断持久数据。
- 测试覆盖预算边界、作用前拒绝、审稿 Story Commit 的超限/不可序列化回执未知结果与可解析 commit id；原有章节、报告、候选的备份/恢复/删除 owner 未改，未加 schema 或 migration。

## 性能读数与差分限制

生产 Browser 性能门在 Windows 11（Chromium、Intel i9-13900K 32 cores、32 GB RAM）和临时 vault 上完成。浏览器日志记录：

- 1,000 篇文稿树加载 2,562 ms；展开 1,000 篇 242 ms；滚动至末尾 95 ms。
- 15 次打开样本的 P95 **183 ms**，低于 300 ms 阈值；10 万字文稿打开 P95 **166 ms**。
- 10 万字文稿输入反馈 P95 **0.8 ms**，低于 50 ms 阈值；小文稿控制反馈 P95 **8 ms**，低于 100 ms 阈值。
- 1,000 条会话历史：重放 5,000 个事件，首绘 795 ms，滚到最新可见 860 ms，完整打开 **914 ms**；1,000/1,000 条正文已渲染、缺失 0 条。

这次 Browser 窗口满足当前测试中已声明的阈值。M01 只落了合成资料夹具和基线盘点，没有记录上述同类指标的基准读数；因此不能声称完成了计划所需的 M01 同机器、同 fixture、同条件 A/B。资料选择/搜索、长章差异、上下文构建与历史恢复的跨阶段性能差分仍未验证。

## 安装、离线、中文路径与外部质量

- 当前 wheel 仓库外安装启动证明未完成：脚本在 `pip wheel` 阶段终止，精确错误为 `.venv` 的 `No module named pip`；检查同时发现项目 venv 未安装 `setuptools`、`build` 或 `wheel`。没有创建 wheel 或启用依赖网络安装。故中文路径启动也未验证。
- Browser 覆盖模型不可用时人工打开/编辑/保存，以及模拟断网时保留草稿并恢复写入。独立分享/打印用户路径尚无 Browser 证据；仅核实本地 vendor 文件存在和静态品牌 URL 可服务。
- 真实 Provider canary 按既有 author-gated 规则未运行；fake/scripted 流程不能替代真实模型质量结果。
- 所有产品 API/browser 操作均使用临时 vault。`data/.storyide/` 未触碰。

## 变更与工作树边界

M07 新增共用 DOM 分页器、故事 JSON budget route/owner 检查、必要 UI 返回/焦点恢复和 Windows 文本路径修复；合并前复核进一步覆盖了审稿 Story Commit 的请求预检和未知结果回执。未改 schema、备份格式或产品版本。M01–M07 已发布到 GitHub 分支 `codex/m01-m07-implementation` 并快进合入 `main`，本记录不将尚未通过的环境门禁描述为全绿。

详细记录见 [DEV-116](evidence/m07/DEV-116.md) 与后续补充 [DEV-117](evidence/m07/DEV-117.md)。
