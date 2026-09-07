# Beta 发布核对清单

## 代码与数据安全

- [x] `pytest tests/v1 -q` 与 `pytest -q` 在 Python 3.12 环境通过。
- [x] `npm --prefix frontend test`、syntax/typecheck、build 和完整 Playwright 浏览器回归通过。
- [x] Rust `cargo fmt --check`、locked tests 和 Docker `docker compose config --quiet` 在本机通过。
- [ ] 数据库、WAL、备份、日志和浏览器存储中没有测试或真实 API Key。
- [ ] 正典提交前服务端审查完成；未豁免 error、stale report、重复提案和跨项目引用均被拒绝。
- [ ] 备份坏包、未知 schema、非空目标、路径越界和中断恢复均不会破坏原项目。

## 产物与平台

- [ ] 记录源码 SHA、产物 SHA-256、系统/架构、Python/Node/Rust 版本。
- [ ] Docker Linux amd64 与 arm64 分别启动并完成宿主首页、认证、健康、保存、重启卷、导出和恢复 smoke。（本机已完成 arm64 构建/启动/健康检查。）
- [ ] Windows x64、macOS arm64/x64、Linux x64 分别验证安装、打开项目、保存、退出、重开、sidecar 清理、中文/空格路径和端口占用。（本机已完成 macOS arm64 `.app` 启动探针。）
- [ ] 桌面安装包的签名状态有证据；本地产物目前只能标为 unsigned Beta。
- [ ] 不使用 `docker compose down -v` 作为常规升级步骤；升级/回退先备份并在副本恢复演练。

## 真实素材与试用

- [ ] 三章原创样稿在本地 Stub 端到端通过，Provider 失败/超时/无效 JSON/取消/未知结果保持真实状态。
- [ ] 中文离线评测报告单独记录 lexical/vector/reranker、Recall@k、MRR、错误引用和无答案行为。
- [ ] 真实模型质量测试仅使用获授权素材与明确预算。
- [ ] 3–5 位作者试用任务和反馈表已准备；未收到反馈前不宣称作者验收通过。

## 当前候选状态

代码与文档 gate、本机 Rust gate、macOS arm64 桌面构建和 Docker arm64 基础 smoke 已完成。跨平台构建、签名、完整安装后 GUI 流程、真实模型质量和外部作者试用仍是发布前必须补齐的 gate。
