# 故事资料 UI 精修证据

2026-11-08。全部截图来自浏览器测试的独立临时vault，使用合成资料，不含作者作品。

- `materials-list-*`：资料类型导航与目录，浅/深色桌面和窄窗口。
- `materials-profile-*`：档案头、扩展属性与人物设定的阅读层级。
- `materials-story-*`：长故事线名称、状态与操作完整换行。
- `browser-final.log`：三套相关浏览器回归16通过。
- `gallery-final.log`：最终截图夹具3通过，减少动态效果并等搜索结果后采图。
- `unit-full.log`：全量1878通过。随后浮层收尾变更的列表相关31测试见 `unit-menu-final.log`。
- `build-final.log`：最终typecheck/生产构建成功。
- `SHA256.json`：截图与日志的内容摘要。

菜单边界测试在480px高窗口滚动到目录底部，检查所有菜单项中心点的实际命中，再检查Esc关闭与焦点返回。不是仅凭DOM存在或可见性判断菜单可用。

运行细节与中间失败保留在 [实施报告](../../reviews/2026-11-08-materials-ui-polish.md)。
