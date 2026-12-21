# 作者工作流增强 1–3 · 2026-11-06

## 已交付

1. 审批先展示服务端摘要、目标及before/after或unified diff；缺失基线与节选明确说明，技术绑定可展开，批准/拒绝仍走原调用。
2. 专注模式保留原文稿实例与布局；本机字号16/18/20、行距1.7/1.9/2.2、宽度640/768/896，设置默认折叠。Escape按浮层优先级返回。
3. 侧栏、文稿菜单和⌘/Ctrl K共用当前项目快开；结果纯文本、迟到失效、输入法组合期不查询，部分失败可重试。查阅/返回走原未保存保护与文稿owner。

## 验证命令与结果

| 命令 | 结果 |
| --- | --- |
| `npm --prefix frontend test` | 1851 passed /174文件，unit-release日志 |
| `npm --prefix frontend run build` | typecheck及产物检查通过，build-release日志 |
| `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backend_bootstrap.py` | 30 passed /1依赖弃用警告 |
| `npm --prefix frontend run test:browser -- authoring-enhancements.spec.ts document-reading.spec.ts authoring-approval.spec.ts` | 核心13 passed，browser-verified日志 |
| `npm --prefix frontend run test:browser -- approval.spec.ts approval-expiry.spec.ts chapter-review-revision.spec.ts plan-step-approval.spec.ts material-navigation-guard.spec.ts optional-workspaces-lazy-loading.spec.ts document-lazy-loading.spec.ts layout.spec.ts editor.spec.ts perf-budget.spec.ts ui-optimization.spec.ts` | 68 passed /1 resize中间帧旧断言失败，browser-regression日志 |
| `npm --prefix frontend run test:browser -- ui-optimization.spec.ts` | 保留原>240px宽度标准，等待过渡完成后8 passed |
| `npm --prefix frontend run test:browser -- authoring-enhancements.spec.ts authoring-approval.spec.ts document-reading.spec.ts editor.spec.ts layout.spec.ts` | 最后快捷键捕获修复后46 passed，browser-release日志 |

`browser-case-coverage.json`按文件与用例名去重：81个不同用例均有通过记录，不声称某单趟81全绿。最后46项包含实际Control+k与平台Mod+k、输入法、专注菜单/搜索Escape、取消回焦、查阅返回的原DOM/选区/undo、偏好reload恢复、真实文件审批拒绝无写入。

## 中间失败如实保留

RED日志记录摘要/技术层级、无基线/节选、服务端diff形状、偏好/专注、快开、片段清理、错误不冒充空列表与快捷键优先级的反例。initial-failures保留单栏卸载原DOM的首轮失败；随后保留文稿实例并通过。审批夹具首轮遗漏真实工具发现，服务端返回not found，修正为跨批次发现workspace.write后再调用；第二轮测试未展开窄屏侧栏，按实际导航补齐。两趟max-failures=1均未执行后续12项，不作完整通过。其他旧resize中间帧、JSDOM原生details可见性模拟差异和未改WorldRuleBindingSection异步等待超时见实施记录，保留日志且不放宽业务断言。

## 产物与视觉

410份源码摘要逐项验证与dist匹配；runtime-sha256.json为当前353个运行时文件。36张截图包含浅深色1440/749/390专注/快开/阅读偏好/文稿与文件审批差异；主代理抽查代表场景，独立复核指定7张无P1/P2阻碍。截图经过真实交互生成，不使用生成图片替代实现。

仅临时vault和本地测试Provider，不操作作者项目或真实模型；作者当时的 8765 临时验证 Web（非默认端口）继续运行，桌面安装包未重打，Git index未改变。此处不宣称手机真机、安装器或真实Provider质量验收。

最后快捷键修复后的当前生产产物性能复跑：`npm --prefix frontend run test:browser -- perf-budget.spec.ts` **2 passed**。1000文稿打开P95 27.7ms（预算300ms），十万字输入DOM反馈P95 8.1ms（预算50ms），小文稿对照0.7ms（预算100ms）；大文稿往返170ms单独记录。1000消息/5000事件到齐，无正文缺失；环境为Apple M4×10/16GB、Chromium、darwin arm64。
