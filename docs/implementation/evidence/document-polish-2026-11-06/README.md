# 文稿写作区验收 · 2026-11-06

## 最终结果

| 命令 | 实测 |
| --- | --- |
| `npm --prefix frontend test` | 1833 passed /170文件 |
| `npm --prefix frontend run build` | typecheck、产物检查通过 |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py` | 30 passed /1依赖弃用警告 |
| `npm --prefix frontend run test:browser -- document-reading.spec.ts editor.spec.ts autosave.spec.ts document-tree.spec.ts document-lazy-loading.spec.ts layout.spec.ts ui-optimization.spec.ts writing-experience.spec.ts perf-budget.spec.ts sitewide-polish.spec.ts` | 87 passed /1 failed；失败为性能对照臂未展开目录 |
| `npm --prefix frontend run test:browser -- document-reading.spec.ts perf-budget.spec.ts` | 修正测试操作顺序后8 passed，原性能预算保留 |

首次扩大回归83 passed/5 failed、两趟中断与性能定位失败见实施记录，均不当作完整通过。`initial-failures/`保留首轮trace，`delivery-perf-failure/`保留最后一项失败上下文与trace。原始日志按阶段命名，`final-acceptance.log`对应最后8项通过；没有声称单趟88项全绿。

## 性能

生产dist，Chromium，Apple M4 ×10 /16GB /darwin arm64：1000文件打开P95 28.9ms（预算300ms），十万字正文输入DOM反馈P95 8.4ms（预算50ms），小文稿对照0.7ms（预算100ms）；大文稿往返P95 180ms为单独记录。1000消息/5000事件到齐，正文缺失0。

## 产物与视觉

`source-digest.json`的402项逐一与当前源码验证一致，`runtime-sha256.json`记录350份运行时产物。`manuscript-*`与`manuscript-options-*`共12张，覆盖浅深色1440/749/390。人工抽查代表性浅深色桌面/749px/390px与手机菜单，不代表真机或安装器验证。

截图前等待目标章节标题、真实正文与选中属性，移走鼠标并结束过渡；保留草稿、原编辑器、撤销与预览断言。全部浏览器服务使用临时vault，未操作作者数据或真实Provider；桌面包未重打。

最终截图稳定帧复核：`npm --prefix frontend run test:browser -- document-reading.spec.ts` **6 passed**；已覆盖归档12张截图，手机选中标签与目标章节一致，移除鼠标悬停并结束过渡后人工核对。
