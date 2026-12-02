# H50-14（AC53）：桌面 sidecar 冻结构建与 smoke

| 步 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| 依赖 | `.venv/bin/python -c "import PyInstaller"` | 0 | PyInstaller **6.22.3**（venv 内已具备 `desktop/requirements-sidecar.txt` 的依赖，未额外改环境） |
| 构建 | `.venv/bin/python desktop/scripts/build-sidecar.py --clean` | **0** | `build-sidecar: ok -> desktop/resources/sidecar/yanxu-sidecar`；`_internal` 资源目录就位 |
| 冻结导入 | 同上（PyInstaller 分析阶段） | 0 | 无 `ModuleNotFoundError` 于隐藏导入（0.5.0a1 的 `yanxu_harness` 子模块由 vendor wheel 提供） |
| smoke | `.venv/bin/python desktop/scripts/smoke-sidecar.py` | **0** | 从仓库外的临时 cwd 启动冻结二进制：`/health`、`/`、`/static/vendor/MANIFEST.json`、`/api/config` 全通；`.storyide` 落在所选 vault；`smoke: ok` |

这把 AC53 里"sidecar frozen imports 与 smoke"两项从"待验收"变成有退出码为 0 的实据。

## 安装器（同一轮）

| 目标 | 命令 | 退出码 | 结果 |
| --- | --- | --- | --- |
| arm64 DMG | `npm --prefix desktop run make -- --arch=arm64` | **0** | 产出 `desktop/out/make/dmg/arm64/Yanxu Story.dmg`（**147 MB**，本次运行生成：10月30日 21:14） |
| x64 DMG | `npm --prefix desktop run make -- --arch=x64` | 1 | **按设计拒绝**：`sidecar architecture mismatch: …/yanxu-sidecar is arm64, packaging target is x64. Rebuild it with desktop/scripts/build-sidecar.py using an interpreter of the target architecture.`（`hooks.packageAfterCopy` 生效；PyInstaller 不能交叉编译，本机只有 arm64 解释器） |

`desktop/out/make/dmg/x64/Yanxu Story.dmg`（149 MB，10月25日）是**既有**产物，不是本轮生成，不能当作 x64 证据。

## 尚未做

- x64 DMG 需要在 x64 解释器下重建 sidecar 再打包（本机不具备，属环境前提）；
- Windows Squirrel `Setup.exe` 与跨平台矩阵（`.github/workflows/desktop-installers.yml`）未在本地运行；
- 产物均为**未签名**测试构建。
