# 2026-11-04 macOS 28 组件提示核查

结论：当前安装的 Apple Silicon 版未发现仅支持 Intel 的包内组件，主进程与 sidecar 都在原生 ARM64 运行。查到早前在本机进行的 Intel/Rosetta 验收副本仍登记在 LaunchServices，已清理该自建临时副本并刷新正式应用注册。提示来自这段历史的可能性很高；没有拿到本次通知与某个可执行路径的系统关联证据，因此不宣称已证明唯一触发源，也不宣称通知已经消失或 macOS 28 已验收。

[Apple 官方说明](https://support.apple.com/zh-cn/102527) 将该提示关联到 Intel App 或其组件对 Rosetta 的依赖；macOS 28 起一般 App 不再获得完整 Rosetta 支持。[JetBrains 官方排障说明](https://youtrack.jetbrains.com/projects/OC/articles/SUPPORT-A-4201/JetBrains-IDE-on-Apple-Silicon-macOS-shows-Support-for-Intel-based-apps-is-ending-notification) 也记录了旧 Intel 副本/历史注册关联导致原生构建仍收到通知的情况。这些说明不能替代本项目 macOS 28 真机验收。

## 本机证据

- OS：macOS 27.2，CPU arm64；正式应用 `<APPLICATIONS>/Yanxu Story.app`。
- 遍历应用包，识别 Mach-O 并逐个 `lipo -archs`：83 个文件，全部为 arm64，0 个缺失 arm64。含 Electron 主程序、Helpers、冻结 Python、原生库与扩展。
- `/usr/bin/sample` 当前主进程 5583 与 sidecar 5591 的 `Code Type` 均为 ARM64。系统 `libRosetta.dylib` 出现在共享库映射里不等同于进程正在转译，不能仅凭库名反推 x86_64 运行。
- 系统日志 17:00:00 记录过 `Yanxu Story` 进程 96973 映射 `dyld_shared_cache_x86_64`；与前轮 Intel DMG 在 Apple Silicon 上通过 Rosetta 验收的记录吻合。日志未直接给出本次通知事件。
- LaunchServices 中仍存在本轮工具创建的 `yanxu-final-dmg-install-he4e2yvq/Applications/Yanxu Story.app`，其主可执行文件为 x86_64；路径与 `/tmp/yanxu-three-platform-final-x64-install.json` 记录一致。

## 清理与边界

验证该路径位于本机临时目录、属于本轮测试、没有运行进程也没有 `.storyide` 后，只注销并删除这个临时 Intel 应用副本；保留已生成的 Intel DMG/ZIP 发行文件。调用 `lsregister -f` 重新登记现有 arm64 正式应用；复查该 Intel 临时路径已不在注册表。

没有修改全局 Rosetta 数据库、关闭系统警告、重签正式应用、重启作者应用或操作工作区/Provider 配置。用户可以继续使用当前原生包；是否仍收到历史通知尚未观察，macOS 28 兼容性仍需届时系统实际验收。后续 Intel 包在原生 Intel CI runner 验收，避免再次在作者 Apple Silicon 桌面运行同名 Intel 测试副本。

[逐文件架构审计](../evidence/macos-rosetta-2026-11-04/architecture-audit.json)、[运行进程架构](../evidence/macos-rosetta-2026-11-04/runtime-code-types.txt)、[限定清理记录](../evidence/macos-rosetta-2026-11-04/cleanup.json)。本轮没有生产代码变化，因此未重复运行代码回归套件。
