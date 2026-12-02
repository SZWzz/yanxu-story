# 模型二级设置触发验收

[实施记录与命令](../../reviews/2026-11-04-model-options-hover.md)、[本轮差异](task.patch)、[源码摘要](source-changes.json)、[门禁结果](gate-results.txt)。全部截图为隔离临时 vault 的合成界面。

- [初开仅模型列表](model-list-initial.png)
- [鼠标悬停显示二级设置](model-options-hover.png)
- [390px 触屏点击后二级设置保持](model-options-touch.png)

本机原始日志：`/tmp/yanxu-model-hover-red.log`、`/tmp/yanxu-model-hover-unit-final.log`、`/tmp/yanxu-model-hover-build.log`、`/tmp/yanxu-model-hover-browser-check.log`（触屏激活失败证据）、`/tmp/yanxu-model-hover-browser-check-final.log`、`/tmp/yanxu-model-hover-browser-final.log`。

真实浏览器的 hasTouch 指针覆盖点按当前模型与抬手保持；没有用 jsdom 中不完整的 click 模拟替代触屏验收。没有改写作者模型设置或调用真实 Provider。
