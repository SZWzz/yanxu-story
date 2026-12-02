# 桌面启动动画：三端四目标补打包 · 2026-11-05

源码固定为 `27de27809242d884592f991c09f8ae165d3d2f39`，与上轮 Mac arm64 动画版本完全一致。专用构建分支触发原生 CI，不混入作者工作树其他变动，不在作者 Apple Silicon 桌面运行 Intel App。

- `ci-run.json`：run 41984817407，四个 job 全部 success；每个都包含实际首次选择工作区、退出重开检查。所有 runner 都重新冻结本平台引擎，并 typecheck/build 浏览器资源。
- `native-jobs.json`：连接器取得的同一批原生步骤结果。
- `download-validation.json`：7 份文件逐份匹配 CI manifest 的大小与 SHA-256；四个 ZIP 验证本平台 CPU/格式、396 个前端源码摘要、空凭据配置、无作者库、相对资源链接及非 Windows 可执行权限。Windows 的 396 个源码摘要按其实际 CRLF 验证；发行文件哈希始终按原始字节。
- `packaged-ui-validation.json`：四个真实 ASAR 中 boot.html/boot.css/boot.js/main.js 与锁定源码一致，Windows 仅正规化 Git checkout 的 CRLF；PNG 按原始字节匹配。两个 Mac 原生 ICNS 另按 Info.plist 的实际引用查出并逐字节比对。
- `ui-probe-initial-layout-failure.txt`：新增测量脚本最初只接受带顶层目录的 ASAR，Windows ZIP 的真实路径为 resources/app.asar；修正检查工具的路径识别后通过，没有修改发行物或生产源码绕过断言。
- `SOURCE.json`：来源和本机原始 index/HEAD 摘要。验证脚本以锁定源码归档的解包目录为比对源，未依赖脏工作树当前前端。

最终目录：`build/early-access-20261105/packages/`。同日先前只有 arm64 的本机产物保留于 `packages-local-arm64-before-ci/`；11-04 产物亦保留。当前运行的作者 App、工作区、设置和 index 未替换；未调用真实 Provider，未发布 GitHub Release。Windows Setup 安装/卸载交互与签名/公证不属于本轮完成声明。
