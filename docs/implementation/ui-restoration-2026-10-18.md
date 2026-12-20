# 将切换 main 时保存的 UI 合回当前工作树

2026-10-18（Asia/Shanghai）。按作者“合回来”指示，已将旧工作树 UI 恢复并合入当前 `main` 工作区，重新构建唯一的 `frontend/dist`。HEAD 仍为 `a8b341a`，未提交、推送或切换分支。

## 来源与保护

- UI 来源为 `79b02ddd4f1ea67e4a89eba4305d6a486b42ba80`，即切换 main 前保存的 stash；父基线为 `254d3e7`。旧分支的已提交内容不等于当时完整工作树，UI 在未提交内容中，这正是此前遗漏的原因。
- 操作前备份位于 `.git/codex-backups/ui-restore-20261018-215635/`：93 个已修改/未跟踪文件的归档、SHA256 manifest、暂存区与工作区 binary patch。原 stash 保留，暂存区不变。
- 仅恢复 `frontend/` 的 216 条 stash 变更：209 个文件字节与 stash 相同，7 个文件保留当前修复并适配。原本存在的 `ChildRuns.tsx` / 子任务测试未被旧版替换；另调整新子任务浏览器用例的搜索定位器。
- 操作前后核对受保护的 50 个 backend/tests/scripts 文件，SHA256 全部一致。Harness wheel、预算、取消、POV、持久化及项目数据没有被旧 stash 覆盖。

## 合并取舍

恢复品牌资源、首页与章节活动、侧栏、输入框/弹层、HeroUI 表单、设置、项目管理、蓝图、资料/图谱/文稿工作区、懒加载及对应浏览器用例。HeroUI 依赖按保存的 lockfile 恢复（3.2.6），npm ci 成功。

六个文本冲突与一处自动合并：

- `frontend/src/domain/agentStream.ts`：保留能力状态/上下文等 UI 投影，同时保留子结果全文引用与新 child 投影；清理三方合并产生的重复类型/属性。
- `frontend/src/services/agent.ts`：恢复 UI 所需接口，并保留单孩子取消/全文读取；清理重复出现的旧已合入接口。当前默认 auto 授权行为保留。
- `frontend/src/features/agent/useAgentStream.ts`：同时保留 `run_finished` 与 `child_result` 的重读触发。
- `frontend/src/features/agent/Timeline.tsx`：恢复新版对话布局，继续使用当前 ChildRuns 面板及缺失 child 数组的安全默认值。
- `frontend/src/components/editor/MarkdownEditor.test.tsx`：保留当前修正的 Mock 类型，合入旧 UI 新增编辑器保护；不删断言。
- `frontend/browser-tests/approval.spec.ts`：保留当前 ask 会话显式设定及注释。
- `frontend/src/features/agent/Timeline.test.tsx`：自动三方合并，旧 UI 与当前子任务恢复断言都保留。

合并计划、原冲突输出和逐文件选择保存在备份目录 `frontend-merge/manifest.json`、`resolutions.json`，可追溯。

## 验证

| 验证 | 结果 |
| --- | --- |
| RED：只恢复保存的 ProjectSelect 测试，UI 尚缺失时运行 | 如预期失败，`./ProjectSelect` 不存在 |
| npm ci | PASS，0 vulnerabilities |
| typecheck / build | PASS；产物 362 个源码文件摘要，map 检查通过 |
| ProjectSelect / agentStream / useAgentStream / ChildRuns 聚焦 | **49 passed** |
| 全量前端单测 | **1637 passed / 21 failed**（155 文件）；与独立原 stash 快照的 **1633 passed / 21 failed** 逐失败名称一致，无新增失败 |
| 隔离浏览器：布局/蓝图/项目管理/设置记忆与主题/故事资料 | **29 passed** |
| 隔离浏览器：子任务两例 | **2 passed**，24.2s；首跑因新侧栏先展开搜索框而定位歧义，适配后通过，服务端计数/取消断言保留 |
| 原取消/POV/预算独立反例 + 真调用后进程退出 + bootstrap | **35 passed**，vaultguard clean |
| `git diff --check -- frontend` | PASS |

原 stash 单测在独立临时目录运行，共用同一安装依赖；没有在当前工作树来回覆盖代码。21 个失败名称完全相同，涉及原有 App/Composer/Timeline/ProjectShell 断言、一个默认 auto 会话请求断言及五个设计 guard。它们仍是已有 UI 的待处理项，本次恢复不宣称全量前端全绿，也未借恢复改写这些用例。

实际页面已打开并检查：[恢复后首页截图](../../.playwright-mcp/ui-restored-workspace-2026-10-18.png)。浏览器用的是临时 vault，不是作者数据。

命令与日志：

```bash
npm --prefix frontend ci
npm --prefix frontend run typecheck
npm --prefix frontend run build
npm --prefix frontend test
npm --prefix frontend test -- --run src/components/forms/ProjectSelect.test.tsx src/domain/agentStream.test.ts src/features/agent/useAgentStream.test.tsx src/features/agent/ChildRuns.test.tsx
npm --prefix frontend run test:browser -- browser-tests/layout.spec.ts browser-tests/settings-memory.spec.ts browser-tests/project-management.spec.ts browser-tests/story-face.spec.ts browser-tests/blueprint-layout.spec.ts browser-tests/child-runs.spec.ts
npm --prefix frontend run test:browser -- browser-tests/child-runs.spec.ts
PYTHONPATH=tests:. .venv/bin/python -m pytest -q -p vaultguard docs/implementation/reviews/2026-10-18-story-subagent-independent-probes.py docs/implementation/reviews/2026-10-18-story-subagent-p1-recheck-probes.py docs/implementation/reviews/2026-10-18-story-subagent-budget-process-probes.py tests/test_backend_bootstrap.py
git diff --check -- frontend
```

日志位于 `/tmp/yanxu-ui-restore-*.log`，原快照日志 `/tmp/yanxu-ui-stash-baseline-unit.log`，快照目录指针 `/tmp/yanxu-ui-baseline-path`。未跑整库 Python、完整浏览器矩阵、真实 Provider、mutation battery，也没有启停作者正在使用的后端。
