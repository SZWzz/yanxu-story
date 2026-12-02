# 2026-11-04 关于页显示 Harness 版本

已完成源码实现与验证，随下一次桌面打包交付。本轮保留现有安装应用和三端发行文件。

“设置 → 关于”在“当前版本”下新增“Harness 版本”；版本/协议两列对齐，窄屏保留换行。服务端 `backend/http/routers/system.py#get_config` 通过现有 `backend/agent_runtime/harness_runtime.py#installed_version:1` 读取已安装 `yanxu-harness` 分发元数据，新增可空 `harnessVersion` 字段，没有取固定 pin 冒充安装版本。旧后端未返回、元数据缺失或空字符串时显示“暂时无法读取”，应用版本和手动更新检查仍可使用。

测试先失败再修复：API 缺字段 2 failed；About 新断言 5 failed / 6 passed。最终：

- `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py tests/agent_runtime/test_harness_runtime_guard.py`：39 passed，vaultguard clean。模拟安装版本 `0.5.99a2` 与缺元数据，证明读取安装事实且不伪造 pin、不影响应用版本。
- `npm --prefix frontend test -- src/features/settings/AboutPanel.test.tsx src/features/settings/SettingsPanel.test.tsx src/design`：74 passed，8 files。
- `npm --prefix frontend run build`：typecheck/build 通过，349 份生产文件、396 份源摘要。
- `npm --prefix frontend run test:browser -- browser-tests/about-settings.spec.ts`：2 passed，6.5s。真实后端版本一致；仅点击后检查应用更新；深浅主题、390px 两列对齐且无横向溢出。窄屏截图前显式关闭设置分组选单，避免菜单遮挡版本信息。
- 人工查看桌面浅色及窄屏深色截图，版本值为应用 `v0.6.0a1`、Harness `v0.5.0a1`。`git diff --check` 通过。

[窄屏截图](../evidence/about-harness-version-2026-11-04/about-narrow.png)、[桌面截图](../evidence/about-harness-version-2026-11-04/about-light.png)、[本轮差异](../evidence/about-harness-version-2026-11-04/task.patch)、[验证结果](../evidence/about-harness-version-2026-11-04/gate-results.txt)。测试均在临时 vault；没有调用作者 Provider，没有重启 8765 或重新打包/替换桌面应用。
