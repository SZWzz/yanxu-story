# M01–M07 交接

更新：2026-10-01。M01–M07 产品实施完成，M07 的完整证据和环境边界见 [M 验收](m-acceptance.md)、[DEV-116](evidence/m07/DEV-116.md) 与 [DEV-117](evidence/m07/DEV-117.md)。本次工作基于 GitHub `origin/main` HEAD `9f8cab06a40bd594d0463586503fdca8751d842f`，实施分支 `codex/m01-m07-implementation` 已推送并快进合入 GitHub `main`，实现提交为 `d3f1cd4`。

## 已交付

- TODO-001–013 已完成：导航/资料卡、材料身份与输出协议、作者确认审稿、段落候选和恢复、章节任务、故事线证据及提交/文件同步恢复。逐项退出证据见 [计划](../superpowers/plans/2026-09-30-todo-implementation-plan.md)、[FUTURE_WORK](../FUTURE_WORK.md) 与 [开发档案](../DEVELOPMENT.md)。
- OPEN-038：故事资料结果使用共享分页/折叠策略，每个结果视图同时最多挂载 50 张结果卡，保留后续页和返回列表的路径。
- OPEN-039：故事 JSON 响应 ≤512 KiB；通用故事结构写请求在副作用前限于 480 KiB；超限不截断，可能已提交的超大写回执按 `outcome_unknown` 处理。
- M04-C 使用已批准的方案：确认快照在 `narrative_runs.input_json`，复用 durable job 和 `draft_candidates`，没有 schema 变更；候选仍需作者审核和显式应用。
- README 已补写当前使用方式。M07 没有抬版本；GitHub 分支提交不改变产品版本。

## 数据和发布边界

- Story schema v2、Agent schema v9 保持；M 没有新增 migration、备份字段或第二份 Markdown 权威源。
- Story records、review runs、revision candidates、Agent artifacts 与文件 operation 仍由现有 project-scoped owner 管理；保留 CAS、作者授权、备份/恢复/删除和未知结果核对合同。
- 本阶段没有访问 `data/.storyide/`。自动生成的候选不会静默应用；`outcome_unknown` 先核对再决定恢复。
- 真实 Provider canary 尚未获得本轮授权，保持未运行。确定性 stub/core-only/browser 证据不代表真实写作质量。

## 需补齐的验收条件

以下是环境或基线缺口，不是默认为通过的 TODO：

1. 原始实施提交后、DEV-117 回执预算补丁前的全量 Python 有 15 个环境权限失败；补丁后的 review/workflow 定向套件 7 项通过，但未重跑全量。准确测试名与受限 PATH、`WinError 1314` 和 ACL 条件见 [M 验收](m-acceptance.md)。可提供相应 Windows 能力后重跑，不要通过跳过或改用真实 vault 消掉它们。
2. `.venv` 缺少 pip/setuptools/build/wheel，仓库外 wheel 安装与中文路径启动未验证。恢复项目支持的打包工具链后运行 `scripts/p10_install_start_proof.py`，并在临时中文路径下补测启动。
3. `scripts/p01_vendor_reference.py --verify` 需要上游树 `/Volumes/etx/coding/pi`，该目录在当前 Windows 机器不存在。提供固定上游 commit 的只读 checkout 后再核对；本地 7 个 vendor 文件可用不替代 byte-for-byte upstream 对照。
4. 已运行生产 Browser 性能门，满足该套件的文稿打开/键入与 1,000 条历史预算；M01 没有留下同类性能原始读数。若仍需跨阶段性能差分，先确定可复现的旧代码 baseline、fixture 和条件，再对启动、资料筛选/搜索、段落对比、context 与 history recovery 采样。
5. Browser suite 确认断网后作者草稿保留并恢复，离线库和静态品牌资源可服务；分享/打印专属用户流程没有单独端到端证据，需在离线浏览器中补测再作能力声明。

## 保持开放的项目边界

- `OPEN-018` 仍未裁定稿件文件顺序与故事发生时点的语义关系；当前界面将两者分别标注。
- RET 退役没有发生。旧 API、插件/示例、主题、语言包与历史证据继续保留；M 完成不构成删除授权。
- M 基线中记载的 A01–A05 文件在当前 GitHub 仓库未找到。后续路线若要启动，应重新确认范围、重复项和前置决定；本交接不自动开工。
- 下一步尚无新的产品阶段授权。若要达到无环境阻塞的发布证明，先处理上列工具链/上游 checkout/性能 baseline 缺口，再用新的结果更新验收档案。
