# 插件（Plugins）

Yanxu Story 使用**签名的 `.yxplugin` 包**。Python 插件在独立的受限子进程中运行，纯内容包无需启动进程。
旧式 `plugins/*.py` 不再加载。可以通过设置安装 `plugins/contrib/` 中的签名示例包。

设计、威胁模型和平台矩阵见
[ADR：插件分发重做](architecture/adr-plugin-packages-and-sandbox.md)。

## 安装 / 升级 / 卸载

1. 打开 **设置 → 插件 → 安装插件**，选择一个 `.yxplugin` 包。
2. 应用验签后显示名称、版本、发布者、公钥指纹和权限。确认信任新的发布者后，点 **信任并安装**。以后更新也要核对新版本的权限。
3. 安装后点名称下方的版本或发布者，随时核对权限与来源。停用和启用立即生效。
4. 需要彻底移除时选择 **卸载**。这会一起删除插件包、设置和私有存储。

> 只安装你信任的发布者。插件运行在子进程里，但仍是一个真实的程序。

## 插件市场

部署方配置账号服务和市场入口后，在 **发现插件** 中选择版本并核对签名包申请的权限。按 Esc 可取消。未配置市场时可以手动安装。

市场只提供未撤回的版本。客户端确认时同时提交已核验的发布者指纹和包摘要。签名、权限、版本、运行类型或已安装版本的发布者不匹配时会拒绝安装。升级先在独立目录准备依赖，启用失败时恢复上一版的包、依赖和开关设置。

## 权限

| 权限 | 含义 |
|---|---|
| `notes:read` | 宿主把正文/搜索结果交给插件（Hook 才能看到内容） |
| `notes:write` | 宿主接受插件返回的新正文（必须同时有 `notes:read`） |
| `network` | 系统沙箱允许出站网络 |
| `storage` | 一个插件私有目录，可读写 |
| `log` | 插件的 stderr 进入服务端日志 |
| `agent:tools` | 可以向 Agent 注册只读工具 |
| `ui:pages` | 可以声明页面与设置 |
| `story:read` | 通过宿主 API 读取结构化故事数据（只读） |
| `story:propose` | 通过宿主 API 提交待审阅的故事变更提案（不能 commit） |
| `provider:read` | 通过宿主 API `provider.credential` 读取白名单内模型供应商（目前仅 `command-code`）的 API Key |

未知权限会被拒绝安装。没有 `notes:read` 的插件收不到正文；没有 `notes:write` 的插件
改不动正文。

`provider:read` 返回的是作者保存的明文密钥，安装审阅界面会把它标成「读取模型供应商密钥」。宿主只回答白名单内的 provider（目前仅 `command-code`），密钥只经插件子进程的 stdio RPC 返回，不进入 HTTP 响应或日志。

## 包格式

```
manifest.json
signature.json
plugin/…       代码（entry 指向这里）
wheels/…       可选，离线依赖 wheel
README.md / LICENSE
```

`manifest.json`：

```json
{
  "schema": 1,
  "id": "my_plugin",
  "name": "My Plugin",
  "version": "1.0.0",
  "entry": "plugin.main:Plugin",
  "publisher": "Your name",
  "description": "检查本地插件是否已运行",
  "permissions": [],
  "python": ">=3.11"
}
```

签名使用 Ed25519，发布者自签名；签名覆盖规范 JSON 的清单与所有文件哈希。
创建与签名：

```bash
python scripts/sign_plugin.py keygen --out publisher-key.json
python scripts/sign_plugin.py pack ./my-plugin-src --key publisher-key.json --out my_plugin-1.0.0.yxplugin
python scripts/sign_plugin.py inspect my_plugin-1.0.0.yxplugin
```

第一次发布时生成一次密钥。升级同一插件时，请直接使用原密钥运行 `pack`，保留发布者指纹。重复执行 `keygen` 不会覆盖已有密钥。

私钥和备份应留在本机的私有目录，放在插件源码、版本库和作品库之外。生成工具会限制文件的读取权限，打包时也会拒绝发现的签名私钥或可能覆盖源码的输出路径。发布前仍需检查源码目录，只提供 `.yxplugin` 和公开的指纹、摘要。

## 插件代码

把下面的代码保存为 `plugin/main.py`，在同一目录添加空文件 `__init__.py`。它使用上一节清单中的入口类，提供 `/ping` 测试接口。

```python
from fastapi import APIRouter


class Plugin:
    name = "My Plugin"
    version = "1.0.0"

    def get_routes(self):
        router = APIRouter()

        @router.get("/ping")
        def ping():
            return {"ok": True}

        return router
```

按上面的命令打包并检查，打开 **设置 → 插件 → 安装插件**，核对发布者和权限，确认后启用。在同一个本地工作区地址访问 `/api/plugins/my_plugin/ping`，应收到 `{"ok":true}`。这个示例无需联网、读稿、写稿或获取模型密钥。

如果要在保存时处理文稿，请按需申请 `notes:read` 和 `notes:write`。下面的方法可以加到同一个 `Plugin` 类中。返回 `None` 会保留原文。

```python
    def on_note_save(self, note_path, content):
        return None
```

- Hook：`on_app_startup` / `on_app_shutdown` / `on_note_create` / `on_note_save` /
  `on_note_load` / `on_note_delete` / `on_search`。
- 多个插件按插件 id 排序执行；后一个看到前一个改过的值。
- 变换必须幂等：编辑器保存的是 `on_note_load` 之后看到的内容，下次保存会再交给
  `on_note_save`。
- 插件路由挂在 `/api/plugins/<id>/…`，由宿主代理到子进程；停用后统一返回
  `404 plugin_disabled`。
- 把离线依赖放在 `wheels/`。源码部署使用插件自己的 venv，桌面打包版支持纯 Python wheel。没有依赖时跳过环境创建。不要附带启动脚本、`.pth` 文件或指向外部地址的依赖。


## Agent 工具（manifest schema 2）

插件可以给 Agent 注册只读工具。`manifest.json` 增加 `contributes.tools`，并申请
`agent:tools` 权限：

```json
{
  "schema": 2,
  "permissions": ["notes:read", "agent:tools"],
  "contributes": {
    "tools": [{
      "name": "count_words",
      "title": "统计字数",
      "description": "统计一段文本的字数、句数、字符数与预计阅读时间。",
      "input_schema": {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "additionalProperties": false
      },
      "access": "read",
      "risk": "low",
      "timeout_seconds": 5
    }]
  }
}
```

插件实现 `get_tools()`：

```python
def get_tools(self):
    return {"count_words": self.count_words}

def count_words(self, args):
    return {"words": len(args["text"].split())}
```

宿主把它注册为 `plugin_<id>_<tool>`，走现有 Agent 工具网关：参数校验、审批、风险等级、
审计、结果上限（20k 字符）、1–30 秒超时都沿用内置工具那一套。第一版只接受
`access: "read"` / `risk: "low"`；写工具要等 proposal-only 阶段，插件不能直接 commit。

## 页面与设置（manifest schema 2）

插件可以声明宿主渲染的页面（不执行插件 HTML）：

```json
{
  "permissions": ["notes:read", "ui:pages"],
  "contributes": {
    "pages": [{
      "id": "open_tasks",
      "title": "未完成任务",
      "nav": "workspace",
      "layout": {"kind": "list"},
      "permissions": ["notes:read"]
    }],
    "settings": {
      "schema": {
        "type": "object",
        "properties": {"limit": {"type": "integer", "default": 20}},
        "additionalProperties": false
      }
    }
  }
}
```

页面数据由插件自己的路由提供（例如 `GET /page/open_tasks`），宿主按 `layout.kind`
渲染 `items` / `cards` / `markdown`。`nav` 决定入口放哪：

| `nav` | 入口位置 | 说明 |
|---|---|---|
| `workspace`（默认） | 侧栏「项目内容」 | 作为独立工作面打开 |
| `settings` | 设置侧栏的独立分组（在「插件」与「关于」之间） | 点开是设置内的独立整页；不进工作区侧栏 |

设置通过 `GET/PUT /api/plugins/<id>/settings` 读取/保存，存在插件私有目录，服务端按 schema 校验。

第一版只支持 `markdown`、`list`、`dashboard` 三种声明式布局；任意 HTML/JS 页面在后续
iframe 阶段提供。


## 读取模型供应商的 API Key（provider:read）

插件可以在 `get_tools()` / `get_routes()` 的处理里调用：

```python
def quota_overview(self, args):
    return self.host.call("provider.credential", {"provider": "command-code"})
```

返回 `{"provider": "command-code", "configured": true, "api_key": "..."}`；未配置时
`configured` 为 `false`、`api_key` 为空串。当前只接受 `command-code`（别名
`commandcode` / `command_code` / `command code` 会归一化）；其它 provider 返回
`invalid_arguments`。没有 `provider:read` 权限时返回 `permission_denied`。

## 向已有页面注入内容：`contributes.slots`

页面（`contributes.pages`）是一个插件页面入口（`nav: "workspace"` 进工作区侧栏，`nav: "settings"`
在设置侧栏注册为独立分组）；插槽（`contributes.slots`）是把插件内容放进宿主**已有**的页面。当前开放两个宿主插槽，且同时需要 `ui:pages` 权限：

| 插槽 | 位置 | 布局 | 说明 |
|---|---|---|---|
| `composer.dock` | Agent 输入框正下方（`PromptBar` 底部） | `readout` | 一行只读读数；宿主请求 `layout.route?project_id=…`，读取 JSON 的 `text`、`tone`（`ok`/`warn`/`error`）、可选 `icon`（`bolt` 空心闪电）与 `enabled`；按纯文本渲染，插件有 iframe 页面时可点击打开弹窗 |
| `settings.section` | 插件自己的设置页（`nav: "settings"`）内容下方；没有设置页的插件仍在 设置 → 插件 分组顶部 | `settings` | 复用插件的 JSON Schema 设置表单（要求插件同时声明 `contributes.settings`）；布尔项渲染为开关 |

```json
{
  "id": "quota_dock",
  "slot": "composer.dock",
  "title": "额度",
  "layout": {"kind": "readout", "route": "/dock"},
  "permissions": []
}
```

- 路由只接受插件内的相对路径（`/…`，不能是 `//`、`..` 或完整 URL）；
- 读数由宿主按纯文本渲染，不执行插件 HTML；读取失败显示「暂时不可用」，不会撑坏输入区；
  `enabled: false` 时读数隐藏（输入框底部整行收起）；
- 读数响应形状：`{"text": "5h 4% · 周 40% · 月 70%", "tone": "ok", "icon": "bolt", "enabled": true,
  "parts": [{"label": "5h", "percent": 4, "tone": "ok"}, …]}`；`text` 为空视为不可用；
  `icon: "bolt"` 由宿主渲染为空心闪电；`parts` 存在时宿主按段渲染（标签弱化、百分比按
  `tone` 着色：`ok` 中性、`warn` 暖色、`error` 红色）；
- 插件有 iframe 页面时，读数是一个按钮，点击在输入框上方打开弹窗（弹窗内是插件页面 iframe，
  可关闭、点外部或按 Esc 收起）；
- 输入框底部还会由宿主显示最近一回合的 token 速度（输出 token / 耗时）与缓存命中率
  （缓存读取 token / 输入 token）；这两项来自 agent usage，不经过插件，厂商未上报时留空；
- 插件声明了设置时，宿主会把保存的 JSON 作为 `ctx.config` 传给 worker（改动设置会重启该插件
  进程，下一次路由/工具/钩子使用新值）；
- 插件有 `nav: "settings"` 页面时，它的 `settings.section` 插槽渲染在该页面内容下方，设置不再
  重复出现在「插件」分组；布尔设置显示为开关，在插件页上切换即保存；
- 停用/卸载插件、或保存插件设置后，宿主会刷新插槽内容（`storyide:plugins-changed` 事件）；
- 宿主插槽名是封闭白名单，签名工具与包校验都会拒绝未知插槽、非相对路由与布局不匹配。

一个插槽只接受对应布局：`composer.dock` → `readout`，`settings.section` → `settings`。
每个插槽都有自己的 id（同插件内不可重复），前端以 `data-plugin-slot` / `data-plugin-slot-item`
标记，便于样式与端到端断言。

## 结构化故事 API（阶段 4）

插件不直接打开故事数据库，而是通过宿主的只读/提案 API：

```python
def get_tools(self):
    return {"overview": self.overview}

def overview(self, args):
    return self.host.call("story.snapshot", {})
```

权限：

- `story:read`：允许 `story.snapshot`、`story.list_entities`、`story.get_entity`、
  `story.list_chapters`、`story.get_chapter`、`story.list_relationships`；
- `story:propose`：允许 `story.propose`，参数 `{ "actions": [...] }`，走现有
  Story ChangeSet 校验并暂存为 **pending proposal**；正典不变，作者在现有审阅界面采用后才写入。
  插件拿不到 commit API。

结果有 100 条上限；未知方法、越权项目、非法 action 都会被宿主拒绝。


## sandbox iframe 页面（阶段 3）

自定义页面用 `layout.kind: "iframe"`：

```json
{
  "pages": [{
    "id": "overview",
    "title": "插件概览",
    "nav": "workspace",
    "layout": {"kind": "iframe", "entry": "pages/overview/index.html"},
    "permissions": ["story:read"]
  }]
}
```

- 宿主用 `<iframe sandbox="allow-scripts">` 加载，**没有** `allow-same-origin`：页面拿到
  opaque origin，读不到主应用的 DOM、cookie、storage；
- 代理给 `/pages/` 文档加 `default-src 'none'` / `connect-src 'none'` 的 CSP，只允许
  内联脚本与样式，不能发网络请求；
- 页面只能通过 `postMessage` 请求白名单动作：`get_theme`、`get_context`；其他动作返回
  `unsupported_action`，宿主只接受来自该 iframe 的消息；
- 插件自己的 HTTP 路由负责返回 HTML/JS；卸载/停用后 iframe 随页面一起消失。

## 运行时与隔离

- 每个插件一个进程，stdio 上换行 JSON-RPC；hook 5s、route 15s 超时，超时杀进程；
  崩溃只影响该插件，并在列表里显示原因。
- macOS：`sandbox-exec` 默认拒绝，禁止读用户主目录/外部卷，只放行解释器、应用运行时、
  包目录与私有存储；`network` 权限才放行出站。
- Linux：`bwrap` 提供同样的只读绑定与网络隔离；没有 bwrap 时拒绝运行。
- Windows 通过 AppContainer 启动插件，进程挂起期间先核对容器标识和实际能力。每个工作进程有独立的单进程作业和 512 MiB 内存上限。未声明 `network` 时不授予联网能力。只授予 InternetClient 时仍无法访问本机回环服务。
- Windows 启动前在只读副本上核对发布者和签名。获得 `notes:read` 后，工作进程按需读取当前作品可见的 Markdown 副本，跳过隐藏目录、插件目录、目录联接和硬链接。宿主在调用前刷新副本。插件无法直接写入原稿。
- Windows 插件可通过 `ctx.storage_dir` 保存自用数据。获得 `storage` 授权时按插件、作品和发布者分隔。未授权时仅提供临时目录。异常退出后，下次探测会核对目录权限和占用状态，清理遗留副本。
- 隔离无法建立时不执行 Python 代码。设置中可查看错误，纯内容包仍可用。参阅[故障排查](guide/troubleshooting.md)。
- 应用启动时只加载已安装包的元数据；插件代码只在子进程里 import，绝不进入主进程。

## 迁移

旧的 `plugins/*.py` 不再加载。`plugins/contrib/note_stats_legacy.py` 与
`plugins/contrib/search_open_tasks.py` 是旧 API 的参考实现；对应的签名包
`note_stats-1.0.0.yxplugin`、`search_open_tasks-1.0.0.yxplugin` 可从设置里安装。

## 排查

- 列表里的红色原因就是启动失败原因（签名、依赖、沙箱不可用、Hook 超时）。
- `GET /api/plugins` 返回 `status`（running/stopped/error）、权限、发布者与指纹。
- 服务端日志里插件输出带 `uvicorn.error.plugins.<id>` 前缀。
- 信任库在用户配置目录（`plugin-trust.json`），不在作品的 vault 里。

## 相关文档

- [官方插件索引与独立插件仓库](https://github.com/SZWzz/yanxu-story-plugins)（`yanxu-story-plugin-*`；含男频系统流 / 悬疑反转与商业短篇两套题材包）
- [使用指南：插件与技能](guide/plugins.md)
- [Agent 技能](agent-skills.md)
- [插件分发 ADR](architecture/adr-plugin-packages-and-sandbox.md)
- [插件系统交接](implementation/plugin-system-handoff-2026-12-14.md)
