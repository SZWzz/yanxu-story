# StoryOS V1 双形态交付规格

日期：2026-09-05。用户最新要求：**Docker 启动的网页服务，或者从 Release 下载完整跨平台 App。**

本文件与 [最终方案](2026-09-05-storyos-v1-final-design.md)、[实施交接](../plans/2026-09-05-storyos-v1-luna-handoff.md)共同定义 V1。两种形态均为正式交付，用户按需选择。不能把桌面版本推迟到 V1.1，也不能只做 Windows 或仅给出源码启动命令。这里是实施规格，所列镜像、安装包和脚本尚未构建/发布。

## 1. 产品交付与技术选择

| 形态 | 用户操作 | 适用场景 | 运行依赖 |
|---|---|---|---|
| Docker 网页服务 | 获取版本附带 Compose，配置初始访问凭据，`docker compose up -d --wait`，打开服务地址 | NAS、自有服务器、本机容器 | Docker/Compose；浏览器 |
| Release 桌面 App | 下载对应系统安装包，安装后双击 StoryOS | 个人本地创作、离线管理作品 | 无需 Python/Node/Rust/Docker；系统 WebView 依赖由安装方案处理 |

业务功能一致：故事骨架、编辑、契约、候选、图谱、审查、确认、恢复、模型设置、完整备份。区别仅在窗口、文件选择、认证、通信和运行生命周期。

**采用 Tauri 2 + React + 内置 Python 引擎。** Electron 也能提供桌面交付，但本项目不同时维护两种宿主；纯原生 Qt 会牺牲与 Docker 网页工作台的组件复用。Tauri 的 Rust 层只做宿主和传输，不把现有 Python 领域逻辑再重写一遍。

“完整 App”指 UI、业务引擎、Python 运行时、必要资源随包分发；不用浏览器访问地址，不依赖远端网站才能打开工作台。使用 WebView 渲染界面是内部技术选择。模型调用是否联网取决于作者的 Provider 配置。

## 2. 同一产品，两种宿主

```mermaid
flowchart TD
  UI[共享 React 工作台] --> HOST[HostAdapter / Transport]
  HOST --> WEB[Web: 同源 HTTP + SSE + 上传下载]
  HOST --> APP[Desktop: Rust IPC + Channel + 原生文件对话框]
  WEB --> SERVER[Docker Python 服务]
  APP --> CHILD[打包 Python 子进程]
  SERVER --> CORE[同一 Python 业务模块 / Schema]
  CHILD --> CORE
  CORE --> DATA[每书 SQLite + 附件 + 完整备份]
```

前端提供 `frontend/src/shared/platform/{types,web,desktop}.ts`，只能在入口选择宿主一次。组件依赖以下接口：

```typescript
interface HostAdapter {
  request<T>(operation: string, payload: unknown): Promise<T>;
  subscribeJob(jobId: string, afterSeq: number,
    onEvent: (event: JobEvent) => void): Promise<() => void>;
  selectImport(): Promise<ImportHandle | null>;
  saveArtifact(artifactId: string): Promise<void>;
  confirmClose(): Promise<boolean>;
}
type JobEvent = {
  jobId: string; seq: number; type: string; payload: unknown;
};
type ImportHandle = {
  id: string; name: string; size: number;
};
```

operation 是生成客户端中的固定操作名，映射到现有 `/api/v1` 路由。Rust 校验操作/参数/响应体积，不实现任意 URL 代理；WebView 不可指定外部主机、执行 Shell 或任意文件读写。文件路径不通过业务组件流转，ImportHandle 是有范围的临时句柄。

Docker 的 `selectImport` 上传文件并返回句柄；App 通过原生选择器授权本地源，再注册句柄。导出分别是受认证下载和原生保存对话框。取消选择不报错，不创建空项目。

数据 schema、报告指纹、幂等规则、模型输出校验和任务状态机全部在 Python 侧共享。Rust 不直接写项目数据库；Web UI 也不能绕过确认服务写正典。

## 3. Docker / NAS 交付

### 镜像与持久化

- 多阶段构建：Node 只用于构建 UI；运行镜像只有锁定的 Python 环境、业务代码与 `frontend/dist`。不将 Rust/Tauri 打包进服务器镜像。
- 发布 `linux/amd64` 与 `linux/arm64` 多架构镜像，附带固定版本 Compose；固定镜像版本/digest，不能依赖浮动 latest 做数据库升级。
- 一个容器一个应用进程，不使用多个 Uvicorn worker 争用任务执行器；可持有多个项目 Session，但每书一个写入所有者、一个任务调度器。注册表和 Session 必须以 project_id 隔离，禁止可变全局 root。
- `/data/projects`、`/data/backups`、`/data/config` 持久化；UI 构建资源只读。容器使用固定非 root UID/GID，Compose 文档给出挂载目录权限准备方式。
- SQLite 放 NAS 本机存储的 bind mount/volume，不把 SMB/NFS 挂载当作共享活跃数据库。数据卷不足/不可写/版本不兼容时健康检查失败并给出诊断，不启动半可用写入服务。
- `SIGTERM` 后停止领取新任务，刷写已完成阶段，最多等待 20 秒；Compose `stop_grace_period` 30 秒。请求结果不确定按主规格标 interrupted/outcome_unknown。
- Docker 的浏览器关闭不停止任务；桌面退出行为另见后文，这是运行方式差异，不是状态机差异。

Docker 官方支持多平台构建与 manifest 选择，但构建成功不等于两个架构运行通过；本项目要求分别启动验收。[Docker 多平台构建](https://docs.docker.com/build/building/multi-platform/)

### 访问入口与认证

- 单用户认证属于 V1；不引入注册、组织、席位、多人权限系统。
- 历史设计稿当时的发布口径：只发布回环地址的宿主机端口（当时写 `127.0.0.1:8765:8765`）。现行实现以 `compose.yaml` 为准：宿主机 `${STORYIDE_PORT:-8765}` 映射到容器 `8000`，应用内 `config.yaml` 默认端口是 `8000`。NAS 远程访问使用 HTTPS 反向代理或明确修改 LAN 绑定；不能将默认凭据暴露到公网。
- 首次启动从只读 secret 文件取得管理员初始密码，服务保存加盐密码哈希。没有初始化凭据时拒绝启动，不生成无人知晓的默认密码，不在日志打印密码。
- `/auth/login` 创建 HttpOnly、SameSite 会话 cookie；HTTPS 下 Secure；状态修改校验 CSRF token 与允许的 Origin/Host。登录限速，logout 吊销会话。认证覆盖查询、上传、备份下载、SSE 和设置，不仅保护写操作。
- 反向代理明确透传 SSE、关闭事件响应缓冲，配置足够的读取超时；应用不无条件信任客户端伪造的 forwarded headers。
- 浏览器刷新和反向代理重连按 JobEvent seq 恢复，不依赖连接维持任务。
- 容器模型密钥默认来自 Docker secrets/环境变量。网页可选择本会话内存配置，重启后重填；要持久保存须提供服务器主密钥 secret，并加密保存配置，不能静默落明文。备份不包含主密钥和模型凭证。

### 服务器项目边界

浏览器中的本地路径不代表服务器路径。旧 Lite 目录迁移通过安全 ZIP 上传或管理员映射的只读导入目录完成；后者只接受注册句柄，不允许用户随意读取容器文件。文件大小、解压总量、扩展名/内容和路径都受限制。原始作品不会写进 Docker image layer。

客户端通过当前项目 Session 访问业务 API：`X-StoryOS-Project` 为服务端注册的项目 ID，不是路径；缺少/无效 ID 返回错误。桌面单书子进程也校验相同 ID。书架 API 单独管理注册表，两个浏览器分别打开不同书时不能串书或互相切换全局项目。

## 4. 完整跨平台 App

### 发布矩阵

| 系统/架构 | V1 验收基线 | Release 产物 |
|---|---|---|
| Windows x64 | Windows 11 | NSIS `setup.exe`，安装后开始菜单/桌面入口 |
| macOS arm64 | macOS 14+，Apple Silicon | DMG 内完整 `.app` |
| macOS x86_64 | macOS 14+，Intel | 独立 DMG，内置匹配架构的 Python 引擎 |
| Linux x86_64 | Ubuntu 24.04 LTS | AppImage + `.deb`，依赖清单与启动说明 |

版本基线是项目验收范围，不声称覆盖所有 Linux 发行版或旧系统。Linux ARM 桌面和 Windows ARM 后置；Docker ARM64 在 V1。四个桌面构建单元都包含 UI 和引擎，macOS 不用单架构二进制冒充 Universal 包。

Tauri 提供各平台打包入口。Python 引擎使用 PyInstaller onedir，完整目录作为安装资源分发；宿主只启动固定资源路径中的 executable，保留其依赖目录布局，不能只复制一个 exe。构建时按目标 OS/架构冻结 Python，不假设在 Windows 一次构建出所有平台。[Tauri 分发](https://v2.tauri.app/distribute/)、[嵌入外部引擎](https://v2.tauri.app/develop/sidecar/)、[PyInstaller 用法](https://pyinstaller.org/en/stable/usage.html)

Windows 安装器检测 WebView2，提供包含离线 runtime 安装器的完整分发路径；不能把用户引导安装开发环境。Linux `.deb` 声明所需系统依赖，AppImage 在基线机器验证 FUSE/图形库条件并提供明确错误；不承诺跨发行版绝对零系统依赖。[Windows 安装器](https://v2.tauri.app/distribute/windows-installer/)、[AppImage](https://v2.tauri.app/distribute/appimage/)

### 子进程协议

1. 宿主启动时先显示本地书架；创建/打开书籍后获取项目进程锁，再启动对应的内置引擎，窗口不跳转到 HTTP 页面。
2. Python 自行绑定 `127.0.0.1:0`，避免先扫描空闲端口再释放产生竞态。Rust 通过 stdin 管道发送随机 256-bit 会话令牌和受控启动信息；Python stdout 返回单行结构化 ready：port、protocol_version、engine_version、project_id。日志走 stderr，不混入握手。
3. Rust 在 30 秒内完成鉴权 health/protocol 检查才开放业务操作；失败显示重试/查看脱敏日志，不能停在无解释的白屏。令牌只保留在进程内存，不放 argv、URL、日志或前端 storage。
4. UI 请求经 Rust 白名单桥转发，SSE 经 Rust 订阅和 Tauri Channel 转发；重订阅用持久 seq 回放，主动取消释放订阅句柄。
5. 非正常退出后显示引擎不可用并保留编辑恢复缓冲；自动重启最多一次，更多失败由用户重试。模型请求不随重启自动重复发送。
6. 每书加 OS 级文件锁，V1 单实例激活已有 App；不能同时让 Docker 和 App 写同一数据库。Windows 子进程树用 kill-on-close Job Object，Unix 使用父管道关闭检测及进程退出管理，正常与强制退出分别测试。

Tauri capabilities 限定主窗口的命令和资源权限，不给远程内容 IPC 权限；禁用任意 Shell、任意网络 URL 代理和全盘读写。外部帮助链接通过系统浏览器打开，不能在具有写入权限的 WebView 内加载第三方页面。[Tauri Capabilities](https://v2.tauri.app/security/capabilities/)

### 原生体验与数据位置

- 原生打开/保存/选择目录；最近项目、窗口尺寸/位置、系统主题、键盘快捷键、中文输入法、缩放/高 DPI。
- Windows/Linux 用 Ctrl 快捷键，macOS 用 Cmd；正文编辑保留本机 IME 行为，不覆盖系统输入法快捷键。
- 应用配置/日志放各系统 app data 目录，通过 Tauri 路径 API 获取；作品由用户选择本地目录，默认也可存 app data 下的 Projects。作品、备份和 keyring 均不在安装资源目录。
- 本地凭证由 keyring 保存，无可用 keyring 时选择本次会话内存或环境变量，明确不能跨启动保存；不降级项目明文。
- 关闭窗口先请求 UI 保存。保存失败提供重试、取消退出、导出恢复副本；不把失败状态显示为已保存。存在运行任务时告知退出会中断本地任务，允许继续等待或取消后退出。
- 关闭最后窗口即退出，不默认隐藏到托盘后台持续计费。恢复缓冲按 project/revision 隔离，清理只在服务端保存成功后执行。
- 切项目先完成上述保存/任务处理，结束旧引擎，再开启新引擎；禁止跨书任务结果套到新书。

## 5. 双形态数据互通

同一 `schema_version` 与完整备份格式，App 导出的备份可在 Docker 恢复，Docker 导出的备份可在任意已支持桌面系统恢复。跨系统路径保存为项目相对路径，manifest 使用 `/`，禁止把 Windows 盘符或绝对路径作为对象身份。

这是显式“备份—恢复/迁移”，V1 不做自动云同步、不共享活跃 SQLite 文件、不做桌面连接 Docker 的混合运行模式。迁移后原副本保持不动，用户明确选择在哪个副本继续；不得暗示修改会自动互相同步。

必须测试包含中文文件名、附件、候选、知识、豁免、历史和长文本的双向恢复，并核验语义 JSON 和内容哈希。

## 6. 更新、签名与卸载

- V1 提供手动版本更新：Docker 拉取固定新版本后重建容器；App 下载新 Release 安装。自动更新 UI/服务不是首版必要项。
- UI、Python 引擎、协议版本和 schema 兼容区间在一个 release manifest 绑定；不独立热替换引擎。版本不兼容在打开作品前阻止写入。
- 升级前创建完整一致性备份；数据库迁移有日志与失败恢复。旧程序遇到更高 schema 拒绝写入，不能假定旧安装包可以直接打开已升级库。
- Docker 回退需停止服务、恢复升级前备份再使用旧镜像；App 同样通过备份恢复，不对新库强行降级。失败步骤和操作界面要能实际演练。
- macOS 正式分发准备 Developer ID 签名与 notarization；签名资源通过 CI secrets 注入，不进入仓库。Windows 对安装器/可执行文件签名；缺少发布证书时可产出明确标注的未签名内测包，但不能宣称已通过无警告公开分发验收。[macOS 签名](https://v2.tauri.app/distribute/sign/macos/)
- 所有产物附 SHA-256、版本说明、依赖许可清单和构建来源 commit。Linux 产物校验和与下载来源一并验证。
- App 卸载默认保留作品/备份；Docker 停止/删除容器不删除数据卷。删除数据必须是单独明确操作，更新文档不得使用 `down -v` 作为常规步骤。

## 7. 嵌入 T00—T10 的执行切片

| 编号 | 对应主任务 | 新增/修改范围 | 完成证据 |
|---|---|---|---|
| D01 共用宿主边界 | T00 | `frontend/src/shared/platform/`、API client、`storyos_v1/config.py` | 同一操作在 HTTP 和 IPC adapter 的契约测试一致 |
| D02 Docker 最小发布 | T00 | `Dockerfile`、`compose.yaml`、`storyos_v1/auth/`、`scripts/test-container.sh` | 两个镜像架构启动，认证/健康/挂载/重启测试通过 |
| D03 桌面最小发布 | T00 | `frontend/src-tauri/`、`packaging/storyos-engine.spec`、构建脚本 | 四个 OS/架构构建单元都能启动匹配引擎、握手和干净退出 |
| D04 日常使用 | T03—T06 | 文件句柄、书架 Session、退出保存、事件 bridge、keyring | 中文 IME/切书/订阅恢复/无密钥泄露；Docker 多标签不串项目 |
| D05 跨形态备份 | T09 | 导入导出 adapter、路径规范化、升级备份 | Docker ↔ 三桌面系统互通，坏包拒绝 |
| D06 打包/升级 | T10 | CI 构建矩阵、签名配置、manifest、部署说明 | 各系统干净安装、升级失败恢复、卸载保留数据 |
| D07 发布验收 | T10 | `docs/implementation/distribution-acceptance.md` | 每个发布产物逐项记录环境、结果、限制；不是只写脚本存在 |

T00 内按 D01→D02→D03 顺序完成纵切；可先 Windows 打通路径，但不能把其他平台推迟到业务全部完成后才尝试。Release 构建与验收从第一阶段建立，后续各里程碑持续运行。

### 测试和质量门槛

- 共享业务 pytest、组件 Vitest、网页 Playwright 延续主计划；它们不能替代桌面包装测试。
- Windows/Linux 可用 tauri-driver/WebDriver；macOS 当前缺少对应 WKWebView driver 支持，CI 跑构建/协议/业务测试，并安排真实 Mac 安装与交互验收，不伪造三平台统一自动化覆盖。[Tauri WebDriver 支持范围](https://v2.tauri.app/develop/tests/webdriver/)
- 干净机器无开发环境：启动、建书、离线写作、退出重开、导入备份、中文输入、文件对话框、模型设置、进程崩溃恢复。
- 容器：登录/退出/CSRF/未授权 SSE、反向代理刷新、SIGTERM、磁盘不可写、持久卷权限、两个标签分别操作两本书、镜像升级/回退。
- 每次 release 跑主计划三章写作循环，在 Docker 和各桌面平台至少一次；真实模型调用按预算单独评测。
- 双形态参考新增目标：桌面冷启动至可编辑 P95 < 8 秒（已安装 WebView、参考 SSD 机器，不含模型请求）；记录四个平台实际数据。完整安装包大小与空闲内存实际报告，不预先承诺“极小体积”。

全部功能与数据验收通过、四个桌面构建单元和两个 Docker 架构均有实测记录，才可以称“完整跨平台 V1”。证书或特定系统测试机器不可用时明确列为该产物发布阻塞，不用另一平台结果替代。
