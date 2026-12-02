# Electron 桌面版与工作区位置实施计划

**状态：** 仅完成方案，待作者交给 DeepSeek 实施。本文不是实现完成或验收通过的声明。

**首批交付优先级：** 先以当前版本 `0.6.0a1` 产出可供作者安装测试的 Windows x64 与 macOS（Apple Silicon arm64、Intel x64）内测包；Linux 暂缓。内测包与公开发行版分开记录，不能把未签名产物描述成可公开分发版本。

## 目标

在保留现有浏览器版的前提下，增加 Electron 桌面发行版。桌面版继续运行同一份 React/Vite 工作区和 `backend.main:app`，由 Electron 管理 Python sidecar 的启动与退出。首次启动必须明确确定一个可写、持久的工作区根目录，后续项目均保存到该根目录对应的 vault 中。

首个可验收里程碑是交付 Windows x64 安装包和 macOS arm64/x64 安装包，供作者在真实设备上验证安装、工作区选择、建项目、重启和卸载后的数据保留。

## 决策与边界

1. **桌面壳用 Electron，打包用 Electron Forge。** Electron 主进程与桌面代码放在独立的 `desktop/` 工程，Electron 依赖不进入 `frontend/package.json`。
2. **只保留一个 React 工作区和一个 FastAPI 引擎。** 桌面窗口从本机 FastAPI 地址加载已构建的 `frontend/dist`；浏览器开发、Docker 发布与 API 契约继续使用现有链路。
3. **v1 选择一个全局工作区根目录。** 首次启动提供默认位置 `~/Documents/Yanxu Story`，允许选择其他文件夹；用户确认前不创建目录、不启动后端。新项目继续由后端在该 vault 内按 `project_id` 隔离，不在每个新建项目流程中重复挑选任意路径。新建项目界面和设置页显示当前工作区位置，并提供修改入口。
4. **路径配置使用绝对路径。** 当前配置已支持 `NOTES_DIR`、`PLUGINS_DIR`、`STORYIDE_CONFIG_FILE`、`STORYIDE_HOST`、`PORT` 环境变量。桌面主进程将选定路径传给 sidecar；后端不得依赖 Electron 的当前工作目录来定位用户数据。
5. **持久数据不进入安装目录或 asar。** 用户选择的 vault 以及 `.storyide` 数据保留在用户工作区。Electron 的 `userData` 只保存工作区位置、桌面偏好、日志和必要的运行元数据；插件目录使用明确的可写位置。
6. **历史 ADR 只作历史保留。** 新增 Electron 决策记录并标记其取代 Tauri 方案；保留旧 ADR 原文和日期，不静默改写决策历史。
7. **先交付 Windows 与 macOS 内测包。** Windows x64 使用 Electron Forge NSIS 向导式 `YanxuStorySetup.exe`（可选安装目录、开始菜单/桌面快捷方式、控制面板卸载项；Squirrel 的一键静默安装不满足这一形状，已替换）；macOS arm64 与 x64 分别构建 `.dmg`，并附 `.zip` 方便传递和检查。首轮 Linux 包、自动更新和公开发行签名流程延期，不阻挡两平台内测包。构建产物放在 `desktop/out/make/` 或 CI 可下载的 workflow artifact，不提交进 Git。无签名证书时可交付明确标注的内部测试包，并随包写清 Windows SmartScreen / macOS Gatekeeper 的状态；公开发行前再完成对应签名与 macOS 公证。

## 当前实现证据

- 新建项目表单目前只提交项目 ID、名称和说明：`frontend/src/features/projects/ProjectSwitcher.tsx::NewProjectPanel`、`frontend/src/services/projects.ts::createProject`。
- `backend/project_service.py::create_project` 在创建目录时读取 runtime 的 `storage.notes_dir`。默认配置为 `./data`，进程工作目录变化会改变相对路径的解析结果。
- `ProjectContext` 将 vault 根目录解析为绝对路径；默认项目文稿在根目录，其他项目文稿位于 `.storyide/projects/<project_id>/notes`，故事状态数据库位于 vault 的 `.storyide` 下。
- `NOTES_DIR` 和 `PLUGINS_DIR` 已由配置加载器映射到 `storage` 配置；sidecar 不需要让 Electron 渲染进程直接写 YAML 配置。
- `backend/bootstrap/config.py::resolve_server_bind` 支持 `STORYIDE_HOST` 和 `PORT`，默认绑定地址是 `127.0.0.1`。
- 当前 Web 构建由 Vite 产出 `frontend/dist`；Dockerfile 已包含前端构建和静态资源复制流程。当前工作树无 Electron 工程，Tauri 也未纳入现行 Web 发布目标。

## 实施阶段

### EDP00：基线与发行边界

- 阅读 `AGENTS.md`、`RTK.md`、本计划、当前 Electron/Tauri ADR、`Dockerfile`、`backend/bootstrap/config.py`、`backend/main.py`、`backend/project_context.py` 和项目删除/备份实现。
- 记录干净可复现的基线：前端 typecheck、unit/browser 门、后端 bootstrap 与项目存储相关门；把既有失败和环境阻塞分开记录。
- 盘点 `backend.main:app` 冷启动时需要的源码、`config.yaml`、`VERSION`、`frontend/dist`、vendor、themes/locales/plugins，以及本地推理程序等平台二进制。
- 新增 Electron ADR：明确 Electron 替代 Tauri 的原因、主进程/sidecar/数据路径边界、支持平台和未支持能力。旧 ADR 保留并加 superseded 指向。

### EDP01：工作区位置与首次启动

- 在 Electron 主进程实现版本化的本机设置存储，文件放在 `app.getPath('userData')` 下；只记录绝对工作区路径和桌面偏好，不保存 provider 密钥或项目内容。
- 首次启动时先展示位置选择。预选 `~/Documents/Yanxu Story`；用户可确认默认目录或通过系统文件夹选择器选择其他目录。取消时应用保持未启动状态，不悄悄回落到 `./data`。
- 选择后校验路径为有效目录且可写，再创建缺失目录。发现现有 `.storyide` 数据时打开原 vault，不清空、不覆盖；更改位置只切换工作区，不自动搬迁、复制或合并数据，并明确告知原数据仍在旧位置。
- 启动 sidecar 时传入 `NOTES_DIR=<绝对工作区路径>`、`PLUGINS_DIR=<userData 下的可写目录>`、`STORYIDE_CONFIG_FILE=<打包资源里的只读 config.yaml>`、`STORYIDE_HOST=127.0.0.1` 和 `PORT=<所选端口>`。保留 `config.yaml` 对 Web/Docker 的现有默认行为。
- 增加“存储位置”设置：显示当前路径、选择新位置、确认切换并重启服务；服务运行中不得无提示切换根目录。重启前处理正在进行的写入/任务，提供可理解的状态。
- 新建项目面板显示当前 vault 根目录，并解释新项目会放在此工作区中。无需增加每个项目一个任意路径的后端映射；该能力若以后需要，单独立项。
- 为取消选择、不可写目录、目录消失、已有 vault、切换目录和设置文件损坏写测试。不得测试或修改真实 `data/.storyide/`。

### EDP02：Electron 主进程、渲染进程与安全边界

- 增加独立 `desktop/` Electron Forge 工程和最小主进程/预加载层。渲染器保持 `nodeIntegration: false`、`contextIsolation: true`、`sandbox: true`；通过窄 preload API 暴露“读取存储状态、选择工作区、请求受控重启”等功能。
- 所有 IPC handler 校验调用来源；目录选择由主进程调用系统对话框完成，渲染器不得传任意文件系统路径要求主进程读写。
- 主进程单实例运行；启动 Python sidecar 并等待 `/health` 成功后再显示工作区。选择本机回环地址，动态选端口或遇端口冲突重试；加载的前端与 `/api` 同源，禁止监听 `0.0.0.0`。
- 启动失败、配置损坏、端口冲突、健康检查超时、sidecar 异常退出都显示明确错误和可重试入口；不显示空工作区冒充成功。
- 退出时取消新任务、给后端限时优雅关闭，再确保子进程及其子进程退出；测试快速退出与重复启动时无残留 sidecar。

### EDP03：Python sidecar 与资源打包

- 做可复现的安装布局验证，决定并固定 Python sidecar 打包方式（优先验证按目录分发的独立运行时；不要求单文件）。每个 OS/架构分别构建，不能依赖开发机已安装的 Python、仓库 cwd 或全局包。
- 打包 `backend.main:app` 及其 Python 依赖、配置模板、版本信息、`frontend/dist`、vendor 资源、主题/语言/插件所需资源。资源定位必须兼容冻结后的安装目录；不得把 `data/`、作者真实 vault、密钥、模型权重或开发机配置打进发行物。
- 盘点 `llama-server` 等可选运行时。为支持的平台提供对应二进制并验证许可/路径；尚未打包的平台必须明确显示能力不可用或要求显式配置外部程序，不能伪造本地推理可用。
- 按交付顺序分别验证 Windows x64、macOS arm64、macOS x64 的 sidecar 与可选原生资源；Linux 留作后续平台，不得为了赶包复用错误架构二进制。
- 建立桌面版运行时资源清单和许可清单；使用临时目录在仓库外启动 sidecar，验证 `/health`、首页静态资源、`/api/config` 和 vault 写入位置。

### EDP04：Electron Forge 打包与安装验证

- 添加 `desktop/` 独立锁文件及 Forge 配置。发行命令先构建现有 `frontend/dist`，再打包 sidecar 与资源；不能复制或修改手工维护的 `frontend/dist`。
- 实现开发模式和 packaged 模式的资源路径解析；开发模式使用当前源码与既有服务，packaged 模式使用安装包内资源和用户选定 vault。
- 第一轮 CI/build matrix 只覆盖 Windows x64 与 macOS arm64、x64：Windows 使用 Windows runner 产出 NSIS 向导式 `Setup.exe`；macOS 使用 macOS runner 产出架构对应的 `.dmg` 和 `.zip`。DMG maker 只能在 macOS 构建，因此不能把 Mac 本机一次构建成功当作 Windows 产物证据；NSIS maker 可在 macOS 产出安装包并做结构校验，但安装/卸载交互仍以 Windows 真机为准。
- 每个 artifact 保留版本、平台、架构标识，写入可下载的 CI workflow artifact，并在本地保留到 `desktop/out/make/`。第一份 Windows/macOS 包完成后即可交作者测试，Linux、自动更新和公开发行流程不阻挡此交付。
- 内测签名状态必须明确：无证书时产出 unsigned test build 并记录 SmartScreen/Gatekeeper 的实际提示；公开分发前补 Windows 代码签名，以及 macOS Developer ID 签名和公证。凭据仅通过受保护的 CI secret 注入。
- 在 Windows x64 和 macOS arm64/x64 真机上安装后，完成工作区选择、建项目并写入文稿、关闭再启动后重开、切换工作区、卸载/重装后确认原 vault 保留。记录安装包文件名、哈希、系统版本、架构和实际结果；有某个架构不可获得时明确报告阻塞，不把其他架构结果代替它。
- 安装、升级、卸载不得删除 vault 或 `.storyide` 数据。升级覆盖应用程序文件不影响作者工作区。

### EDP05：设置、项目界面与交付收口

- 补足位置展示和切换文案、键盘可达性、窄窗口适配及无后端/后端退出状态。
- 更新 README/安装说明、开发文档、计划索引和 release notes；描述首次选择、现有 vault 复用、切换不迁移、备份位置和平台能力边界。
- 每阶段更新 `docs/implementation/rebuild-progress.md` 或新增 Electron 专项进度/验收记录，记录真实命令、逐平台结果和 blocker。

## 验收标准

1. 浏览器版仍可由现有 Vite/FastAPI 和 Docker 链路独立构建、运行；Electron 依赖不污染前端运行时依赖。
2. 首次启动无工作区时必须让作者确认位置；取消不会启动后端或在未知位置建立 vault。
3. 同一个绝对目录在多次启动后仍打开同一个项目目录和 `.storyide` 状态；选已有 vault 能看到原项目；换位置不会静默搬动或删除旧数据。
4. 新项目在当前 vault 内按现有 `project_id` 隔离；前端明确显示工作区位置；后端路径安全、项目隔离、备份/删除合同保持通过。
5. sidecar 只监听回环地址，动态端口冲突有覆盖测试；页面仅在健康检查成功后显示；崩溃和退出均有明确状态且无孤儿进程。
6. 从安装包资源目录以外的 cwd 启动成功；系统不预装 Python 仍能运行；静态资源/vendor 文件可读，用户数据不写入 app bundle、asar 或安装目录。
7. 前端门：`npm --prefix frontend run typecheck`、`test`、`build`、`test:browser`；后端至少 `tests/test_backend_bootstrap.py`、配置与项目存储/删除/隔离聚焦 suite；桌面 shell 有 path/settings/IPC/process lifecycle 单测与 packaged smoke test。所有失败按现存用户改动基线和新增失败分类。
8. 首批可下载内测包至少包含 Windows x64 `Setup.exe` 与 macOS arm64/x64 `.dmg`，对应 `.zip` 一并归档；Windows x64、macOS arm64/x64 各自有真实安装后启动、项目创建、重启重开、切换工作区及卸载不删 vault 的证据。未验证的平台/架构不得写成已支持，Linux 不属于首轮交付门。

## 官方实现参考

- [Electron Forge 打包教程](https://www.electronjs.org/docs/latest/tutorial/tutorial-packaging)
- [electron-forge-maker-nsis](https://github.com/electron-userland/electron-builder/tree/master/packages/electron-forge-maker-nsis)：Windows 向导式 `Setup.exe`（electron-builder NSIS target 的 Forge 适配）。
- [Electron Forge DMG maker](https://www.electronforge.io/config/makers/dmg)：macOS `.dmg` 与只能在 macOS 构建的要求。
- [Electron Forge ZIP maker](https://www.electronforge.io/config/makers/zip)：归档 `.app`，供测试包传递和检查。
- [Electron Forge macOS 签名与公证](https://www.electronforge.io/guides/code-signing/code-signing-macos)：公开分发的签名与公证要求。
- [Electron `app.getPath()`](https://www.electronjs.org/docs/latest/api/app#appgetpathname)：将桌面设置放在 `userData` 下，避免与 Chromium 自身目录冲突。
- [Electron `dialog.showOpenDialog()`](https://www.electronjs.org/docs/latest/api/dialog#dialogshowopendialogwindow-options)：系统文件夹选择器。
- [Electron 进程模型](https://www.electronjs.org/docs/latest/tutorial/process-model)：主进程和渲染进程的职责边界。
- [Electron 安全建议](https://www.electronjs.org/docs/latest/tutorial/security)：sandbox、context isolation、受限 IPC 和 sender 校验。

## 禁止事项与风险边界

- 不新增第二个 React SPA、第二个 FastAPI 入口、第二份故事数据库或绕过现有 `project_id` 隔离。
- 不将 Electron renderer 的 Node API 暴露给页面；不加载远程代码；不把 FastAPI 绑定到局域网。
- 不自动迁移、合并、清除或回收 workspace 内容；所有搬迁是独立、显式、可审阅的产品操作。
- 不改动用户现有的无关工作区差异；不运行真实 provider canary；不把 Docker 成功当作 Electron sidecar 成功。
- 若 PyInstaller/sidecar 或某平台资源路径验证失败，先停在对应阶段并记录证据，不以开发模式能启动代替发行包验证。
