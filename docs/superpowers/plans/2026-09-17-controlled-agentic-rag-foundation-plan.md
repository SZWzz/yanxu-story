# StoryIDE 受控 Agentic RAG 基础修复与独立 Provider 配置计划

日期：2026-09-17
状态：完成

## 目标

在不改变主 Agent Provider 和作者授权边界的前提下，先修复 RAG 上下文新鲜度与 Provider 上下文预算问题，再接入可关闭、可限轮次、只读降级的 Agentic RAG，并提供独立的模型配置入口。

## 本阶段范围

1. ContextBuilder 的指纹绑定来源内容指纹、检索输入指纹和索引状态，避免同一路径内容变化后继续使用旧上下文。
2. ContextBuilder 增加 Token 预算，Agent 运行时从 Provider 上下文窗口派生受控的检索上下文预算；保留 `max_chars` 兼容接口。
3. 增加全局 `agentic_rag` Provider 配置：Provider、接口地址、模型、超时、上下文窗口和输出上限；配置与主 Agent 分离。
4. API Key 继续统一写入公共 Provider 凭据文件，按 Provider 复用，不写入项目数据库或备份。
5. 设置页提供独立的 Agentic RAG 配置区域，但默认不改变当前 Agent 的运行路径。
6. Agentic RAG 使用独立 Provider 做查询规划，最多 2 轮、每轮最多 3 个查询；模型只产出查询建议，检索执行仍由后端确定性工具完成。

## 非本阶段范围

- 不把所有普通检索改成额外的模型调用。
- 不允许 Agentic RAG 在检索阶段调用写入、审阅或授权工具。
- 不引入无限多跳检索；不允许模型直接选择文件、修改正典或决定事实可信度。

## 验收

- 选中来源正文发生变化时，ContextBundle fingerprint 必须变化。
- ContextBundle 同时受字符预算和 Token 预算约束，并返回使用量与省略量。
- Agentic RAG Provider 可独立于主 Agent 保存和读取；密钥不出现在 API、SQLite 或备份内容中。
- Agentic RAG 开启后确实使用其独立 Provider；Provider 不可用时保留基础检索结果并返回明确降级状态。
- 既有 RAG、Agent、Provider 和前端测试保持通过。
