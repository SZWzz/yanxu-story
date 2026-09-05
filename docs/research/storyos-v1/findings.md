# 研究证据

- GitHub 网页读取失败，改用已连接 GitHub API 读取指定仓库。
- Lite README 描述 8 个切片；实际是标准库 HTTP 服务与原生 JS。
- 工作区及已检查父目录未找到 RTK.md，无法应用其中未提供的内容。

## 固定基线

- Lite HEAD：34a4b97de3495ab6af99e10d0dd2bc4413830c8c。
- denova master commit：19576bc435d3813cceaf1140a37a31ac0bb6f181（2026-06-30）。父仓库 alfredxw/denova；README 产品名 Nova。
- PlotPilot master commit：1c481237b6fa32ef5f85d7f8da4cb16f366cd4f0（2026-06-09）。父仓库 shenminglinyi/PlotPilot。
- 已读取两项目 README、LICENSE、前端依赖以及上下文、检查点、版本/调用相关核心代码。未运行两个远端项目，不把 README 性能宣传当作实测。
- denova：Go/Hertz/Eino + React，go-git 版本管理，引用分层与上下文记录。文件 checkpoint 写入使用 os.WriteFile，存在文件不等于已证明崩溃原子性。
- PlotPilot：Python/FastAPI + Vue/Tauri，统一 AI 调用网关、上下文预算、检查点。POV 抽样测试按 reveal_chapter 过滤 hidden_profile，不等价于每个角色每条事实的完整知识模型。
- PlotPilot LICENSE 为 Apache 2.0 + Commons Clause；不作为默认可商用代码依赖。

## Lite 核验

- 提交读取全局 latest audit，只保存问题数量，未验证正文/契约/正典版本。
- 提交调用 promote_facts(root)，不是按作者选中提案提升。
- rollback 逐目录删除/复制，没有整项目恢复事务；单文件原子锁未覆盖完整读改写。
- draft 请求纯正文，而 run_task 统一走 JSON 提取，接口契约冲突。
- search 每次读取全章并重建 bigram 索引。
- export_zip 不含 candidates 和 snapshots，不构成完整可恢复项目备份。
- 2026-09-05 用临时项目实测：旧审核可提交新稿；第 1 章提交可提升来源第 99 章的 proposed 事实；ZIP 不含快照/候选；纯正文无法通过共用 JSON 解析。
- 未配置付费模型，未发送作品到外部模型。

## 验证限制

- PATH 无 python；使用 Codex bundled Python 能运行标准库核验。
- bundled Python 无 pytest，全量测试未执行，README 历史验收结果不作为本轮测试结果。

## 双形态交付修订

- 用户最新要求覆盖上一条单独桌面描述：支持 Docker 网页服务或 Release 完整跨平台 App；两者共用实现，均列为 V1 发布项。
- 已核验 Tauri 官方 sidecar、capabilities、Windows installer、跨平台分发、macOS 签名及 WebDriver 文档；PyInstaller 构建说明；Docker 多平台构建文档。对应来源在双形态交付规格中。
- 桌面选择 Tauri 2 + 打包 Python；Docker 使用原生 Python 运行镜像。不是将桌面打包文件塞入 Docker。
- 发布矩阵：Docker amd64/arm64；Windows x64、macOS arm64/x64、Linux x64。明确系统基线、签名、WebView 依赖和 macOS 自动化局限。
- 共享 HostAdapter，桌面 IPC/Channel 与网页 HTTP/SSE 分开；数据跨形态显式备份恢复，不承诺自动同步。
