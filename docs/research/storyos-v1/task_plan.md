# StoryOS V1 方案工作记录

- [x] 阅读两份用户参考文档与 Lite 项目说明。
- [x] 检查 Lite 核心实现和测试基线（pytest 缺失，完成临时项目定向核验）。
- [x] 核验 denova、PlotPilot 的指定 fork、代码、许可证与设计取舍。
- [x] 撰写正式产品技术方案、分阶段实施交接与验收标准。
- [x] 自查一致性和来源，交付给用户。

范围：研究与方案文件；本轮不实施产品代码。附件内历史执行指令仅作为参考。

## 下一阶段纳入项：AI 叙事导演

- [x] 明确抽卡驱动的“剧情方向 → 大纲 → 正文 → 审计 → 提案确认”闭环。
- [x] 明确 AI 只能创建草稿、候选和 pending proposal，不能静默修改正典。
- [x] 明确上下文输入、版本指纹、任务类型、失败处理和阶段验收标准。
- [x] 写入设计规格：`docs/superpowers/specs/2026-09-05-ai-narrative-director-design.md`。

下一阶段在 V1 发布门槛完成后启动，优先交付五类卡牌、三条剧情方向、大纲确认、正文草稿和连续性审计；不纳入自动连写整本书、多 Agent 平台、多人协作和自动确认正典。

## 下一阶段纳入项：模板复用审计

- [x] 核对 PlotPilot 的 `genre_packs`、生成/策略配置和目录化提示词节点。
- [x] 核对 Denova 的 `novel-lite` / `novel-standard` 写作 Skill 与方案预设边界。
- [x] 明确没有证据表明两个项目提供按热门小说书名命名的可直接套用成品模板。
- [x] 写入迁移报告：`docs/research/storyos-v1/template-reuse.md`。

实施任务为 `T11 Template Audit & Migration`：先固定 fork commit、生成来源/许可证清单和运行可用性报告，再转换为 StoryOS `GenrePack` / `PromptTaskPack`；首批只发布原创或已授权的六类结构包，不直接打包参考项目原始正文、Prompt 或未确认授权的示例资料。
