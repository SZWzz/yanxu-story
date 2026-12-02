# H50-09（第一片）：故事资料 source adapter

实现：`backend/agent_runtime/step_materials.py`（`StoryStepMaterialResolver`）。用例：
`tests/test_h50_step_materials.py` **6 passed**。

包协议（`yanxu_harness.context.step_assembler`）：

- `async resolve(request) -> StepMaterialResolution(material, source_version)`
- `async recheck(request, resolution) -> StepMaterialSourceVersion`（真 = 仍当前；假 = 丢弃，required 源会让整步
  `required_material_changed_during_assembly`）

| 合同 | node |
| --- | --- |
| 摘要格式/版本/可读内容 | `test_resolve_returns_a_digest_version_and_bounded_content`（`sha256:` + 64 hex = 71 字符） |
| 内容有界 | `test_content_is_bounded_by_the_request`（宿主 `max_inline_bytes` 截断，UTF-8 安全） |
| 未改 → current；改动 → stale | `test_recheck_stays_current_when_nothing_changed_and_turns_stale_after_an_edit` |
| 同文改版本也算 stale | 同上（版本号参与判定，抓“同文重写”） |
| 资料消失 → revoked | `test_a_vanished_material_rechecks_as_revoked` |
| 跨项目/跨 scope 读前拒绝 | `test_another_namespace_or_scope_is_refused_before_any_read`（`material_scope_mismatch`） |
| 缺失源 → 拒绝 | `test_a_missing_source_is_refused_at_resolve`（`material_unavailable`） |

实测踩到的合同细节：

- `StepMaterialResolutionRequest.source_version` 不许为空（`ContractError`），调用方必须给期望版本；
- `StepMaterialRef` 自己校验 `source_digest == sha256(content)`，所以摘要只能覆盖内联内容，不能覆盖整条记录；
  "整条记录变了"靠 `recheck` 同时比内容与版本；
- 请求里没有 `max_inline_bytes`，有界由宿主构造参数决定。

## 第二片：真实章节形状（正文不在行里）

实测 `StoryStateStore.get_chapter` 返回的行**没有正文**：只有 `note_path`、`content_hash`、
`content_length`、`title`、`status`、`contract`、`version` 等（`story_state.py::_chapter`）。所以：

- 正文由宿主注入的 `note_reader(note_path)` 有界读取（默认不注入 → 资料=元数据）；
- 兜底元数据 = 标题 + status/chapter_id + `contract` 的规范 JSON，**不含 note_path**；
- 读不到笔记（异常/空）时退回元数据，不伪造正文。

| 合同 | node |
| --- | --- |
| 正文来自宿主读取器，摘要 = sha256(正文) | `test_a_chapter_note_body_comes_from_the_host_reader_and_edits_turn_it_stale` |
| 笔记改动 → stale | 同上（第二次 `recheck`） |
| 无读取器 → 元数据资料且不泄漏路径 | `test_without_a_note_reader_the_material_is_the_chapter_metadata` |

（初版实现把 `title` 当成正文候选，导致注入了读取器也返回标题；已改为正文键只认
`content/body/text/summary`，标题只在元数据兜底里出现。）

用例总计 **8 passed**。

## 尚未做

- `StepContextAssembler` 的真实接入（`StepContextRuntime` + plan reader + manifest 请求前提交/发布）；
- `StepMaterialDecision`（kept/dropped）投影与 `CONTEXT_BUDGET_STOP_CODE` 拒绝路径；
- 章节以外的源（人物/设定/artifact）与 ACL；
- AC36/37 的端到端（manifest 在 Provider 调用前落库，且 manifest 即实际送达）。

## 时点绑定（第四片）

`StoryStepMaterialResolver(ttl_seconds=…, clock=…)`：resolve 时把 `valid_until = clock() + ttl`
写进材料；recheck 判定 `stale` 的条件变成 **内容变化 ∨ 版本变化 ∨ 超过 valid_until**。

| 合同 | node |
| --- | --- |
| 有效期内仍 current | `test_a_material_with_a_ttl_goes_stale_after_its_valid_until`（t=1003 时 current） |
| 过期即 stale（内容没变也算） | 同上（t=1006 > valid_until=1005 → `STALE`、`authorized=False`） |

用例总计 **9 passed**。

（实现踩坑：第一次改 recheck 时旧文本里的引号是中文弯引号，`str.replace` 没命中，测试立刻红——
说明这条用例确实在测代码，不是在测注释。）
