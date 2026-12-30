# reader-sim 五通道盲读审稿归属说明（NOTICE）

`backend/story_blind_reader.py` 的盲读审稿设计在抽象流程上借鉴了开源的
`haowjy/creative-writing-skills` 项目的 reader-sim 五通道阅读模拟：

- 上游项目：https://github.com/haowjy/creative-writing-skills
- 上游许可：Apache License 2.0（Apache-2.0）
- 本仓改编范围：五通道阅读反馈的抽象结构（沉浸入戏、审美感受、人物社交模拟、
  好奇与预测、阅读流畅度）与只汇报阅读体感而不输出改稿补丁的思想；
  实现代码、提示词措辞、校验逻辑与数据落盘均为本仓按 AGPL-3.0-or-later 重写，
  未复制上游提示词与示例文本。
- 本改编不进入 MIT 许可的 `packages/agent-harness/`，仅存在于主仓 AGPL-3.0 部分。

本文件即该改编的 NOTICE 归属记录；上游 Apache-2.0 LICENSE 文本受
https://www.apache.org/licenses/LICENSE-2.0 约束，分发时应随附。
