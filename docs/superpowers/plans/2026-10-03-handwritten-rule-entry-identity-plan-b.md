# 手写规则条目稳定身份 · Plan B（补 marker、持久回执与前端）实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. 若作者明确要求并行代理，再使用 superpowers:subagent-driven-development。Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 给本轮成功应用的手写条目补显式稳定身份；每份文档用绑定快照的一次 CAS 写入，并让回执重放、排队 autosave、新草稿、光标、undo 和 IME 都保持正确。

**Architecture:** parser 给出原正文位置，Plan A 返回真实成功记录 ID，纯计划器按文件合并与重解析验证。专责 promotion 协调器持久化有界回执并通过 DocumentService 落盘；客户端先验证和合并服务端变更，再结算既有保存状态机，最后发送合并后的最新草稿。

**Tech Stack:** Python 3.12 标准库、既有 SQLite document_operations / DocumentService、FastAPI、React、CodeMirror 6、Vitest、Playwright；不新增运行时依赖，不默认新增 schema。

**状态：** 修订计划，未实施。依据 [稳定身份设计](../specs/2026-10-03-handwritten-rule-entry-identity-design.md) 与 [修订 Plan A](2026-10-03-handwritten-rule-entry-identity-plan-a.md)。不得把本文的接口草案或验收命令当成已经落码/通过。

## 0. 范围与设计修正

- Plan A 的分配器、实际零写入安全阀、真实 `applied_entries` 与删除语义 gate 必须先收口。B 不靠再次按名字查询来弥补 A 的回执缺失。
- 首次同步中**新建成功**的记录也必须立即补 marker；只取 `assignment.matched` 的旧实现片段已废弃。
- promotion 按**文件**组织；`关系.md` 的 relationships/facts 合并成同一计划、同一校验、同一写入。局部条目下标必须带集合名，不能碰撞。
- v1 保存调用方只落盘本次保存的 root rule document；不顺带 promotion 其他打开/未保存文档。同步仍可读取各模块，但其他文件等各自保存时补 marker。此限制需同步到原设计 §4.3，避免无关文档被第二次写入。
- `sync_story_rule_documents` 只**计算 promotion**，不执行 promotion。既有清场文件副作用按 Plan A Task 4 的授权/读入口 gate 处理；不能笼统声称整个函数已完全只读。
- 新草稿到达时采用可验证的 ChangeSet 变换；改动碰到目标段落身份、无法取得可靠编辑映射或 IME 尚未结束时进入待合并/冲突，保留正文并阻止排队写入。废弃“只更新指纹，不吸收 marker，也不阻止下一次保存”的规则。
- 未增加候选点选裁决面板，但必须显示待处理状态、原因和跳转文档入口；“后端报了字段”不等于作者可见。

## Global Constraints

- Windows Python：`.venv\Scripts\python.exe`；前端用 `frontend/package-lock.json` 的既有依赖。拆分模块与 Plan A 先入库，不抢未跟踪 WIP。
- 任何生产行为先 RED，再最小实现与 GREEN；完整链路用真 parser、真临时 store、真实编辑器验证。
- 记录只更新 `docs/DEVELOPMENT.md`。共享工作树按 hunk 交付，不整文件暂存他人改动；本轮只修计划，不提交/推送。
- marker 字面格式沿用既有 entity/relationship/fact/thread；声明唯一共享格式器，既有 GUI writer 与 promotion 都调用它，不另抄映射表。
- 标题/规则行位置使用原正文的 1 基 `line`；客户端自行转 UTF-16 offset。位置必须绑定 source_fingerprint；合法范围之外、重复插入位置、非整数、非法 marker/缺换行都是整体拒绝，不静默忽略。
- 保存成功与同步/promotion 成功是独立状态。第二次写入失败不能推翻作者首次保存；未知结果也不能报 synced 或允许盲目覆盖。
- 文件路径一律走 DocumentService 的项目相对路径和 symlink/越界校验；不在 router 中用 `Path(notes_dir) / untrusted_path` 自行写入。
- 公开回执与错误不含完整 row、metadata、秘密、隐藏历史或内部 journal result_json。公开 `story_sync` 序列化总量不超过 64 KiB UTF-8；若完整插入计划无法装入预算，整份 promotion 不写、报 `receipt_too_large`，不得写完后截掉插入清单。
- 不运行真实 Provider canary，不操作作者 live vault。

## 1. 共享契约

### 1.1 文件快照与已应用条目

复用既有 `content_fingerprint` 语义：当前 DocumentService 和 parser 对读取后的 UTF-8 文本计算 hash；CRLF 会在 `read_text` 中规范化。不能一处 hash 原字节、一处 hash 规范化文本。额外 `byte_fingerprint` 只用于检测计划准备后的字节漂移，不能替代既有 HTTP CAS 字段。

Task 1 的单趟读取同时保存原 bytes hash、与 DocumentService 一致的正文/指纹；位置和计划全部从同一正文生成。编辑器保存路径要求 source 正文与作者 `sent.content` 逐字一致且指纹等于首次保存返回值；不一致则不发可贴入的 promotion，报告 `source_mismatch`。

```python
from dataclasses import dataclass
from typing import Any, Mapping

@dataclass(frozen=True)
class BoundRuleEntry:
    collection: str  # world/entities/relationships/facts/threads
    entry_index: int
    entry: Mapping[str, Any]
    record_type: str  # entity/relationship/fact/thread，不能填 entities/world
    record_id: str   # Plan A 成功写入返回的 ID

@dataclass(frozen=True)
class DocumentPromotionPlan:
    module: str
    path: str
    project_id: str
    source_content: str       # 仅内部使用；不进入公开 DTO/journal
    source_fingerprint: str
    byte_fingerprint: str
    edits: tuple[dict[str, Any], ...]
    # 必须校验条目与 marker 的一一映射，不能只比条目数。
    expected_bindings: tuple[dict[str, Any], ...]
```

纯函数入口由 Task 2 实现：`plan_marker_edits(module, content, bindings, *, project_id, path) -> (edits, problems)`；其中 module 用 world/entities/relations/threads，每个 binding.record_type 用单数类型。输入类型不合法必须返回明确问题，不抛未捕获 KeyError。

### 1.2 可重放的公开回执

```json
{
  "status": "synced",
  "receipt_id": "story-rule-receipt:<digest>",
  "author_operation_id": "author-save-id",
  "trigger_module": "entities",
  "needs_decision": [],
  "warnings": [],
  "promotion": {
    "documents": {
      "人物.md": {
        "document_id": "doc_x",
        "promotion_id": "story-marker:<digest>",
        "status": "applied",
        "source_fingerprint": "<首次作者保存的指纹>",
        "content_fingerprint": "<补 marker 后的指纹>",
        "edits": [
          {"line": 5, "text": "<!-- storyide:entity:ent_a -->\n"}
        ]
      }
    },
    "skipped": []
  }
}
```

顶层保存结果仍是作者那次 operation 的结果，不静默改写它的历史 fingerprint。SaveResult 分开保留 `authorFingerprint` 和 promotion 后的 `fingerprint`。没有 promotion 时两者相同；pending/unknown/source_mismatch 时不能拿一个旧指纹假装当前基准已确定。

`needs_decision`、`blocked_dependency`、promotion `pending` / `outcome_unknown` / `cas_conflict` / `invalid_plan` / `receipt_too_large` 具有稳定 code。公开裁决字段遵守 Plan A 的总预算，不外发算法内部数据库对象。

`/api/notes` 经 `on_note_save` 插件后的正文可能不同：服务端对实际落盘正文产生计划；老路径只返回状态/最终指纹/计数，不返可贴入 sent.content 的行号。编辑器路径才返完整插入清单。

### 1.3 服务端两次写与持久回执

不把作者原始 save 与后续 promotion 描述成一个原子操作。使用既有 project-scoped `document_operations` 存储专属 kind `story_rule_sync_receipt`，专责模块 `backend/story_save_receipts.py` 管理，HTTP 仅返回白名单投影。

root rule writer 在首次作者 save 的 `operation_result_extra` 中写入 `story_rule_receipt_version=1` 与稳定 `story_rule_receipt_id`，并与该次作者保存结果一起提交。普通文稿不写这些字段。这样“新协议尚未建立 receipt”与“历史 operation 从来不支持 receipt”可可靠区分；重试不为旧 operation 伪造版本声明。

1. 作者 `DocumentService.save` 成功后生成稳定 receipt ID：hash 当前 project_id、document_id、author_operation_id，避免直接拼接不受限的用户 ID。promotion ID 由该 receipt ID 派生。
2. `begin_operation` 串行领取 receipt；同时到达的同 operation 重试不能重复同步或 promotion。校验父操作已 applied，document/project/path 和 args hash 一致。
3. 在执行任何 promotion 文件副作用前，将有界的插入计划、source/byte/after 指纹、必要 expected_bindings、父操作绑定持久化。禁止持久化完整正文。计划超限先返回 skipped，不写文件。
4. 通过 DocumentService 用稳定 promotion ID、source_fingerprint 与已验证的 promoted 正文执行**一次** save_path；内部 operation_result_extra 记录 receipt 绑定、source/after 指纹与插入清单。保留 chapter revision/operation journal/author='story-sync' 语义。
5. 把最终有界公开回执持久化到 receipt journal。写 marker 成功、回执 finalization 失败时，按稳定 promotion ID 查子 journal；子操作 applied 且记录完整才恢复回执。running/unknown 或记录不完整则返回明确 pending/outcome_unknown，不能重新插 marker。
6. 作者 save 的 replay 返回已持久化回执，不重新按最新正文算行号。无 receipt 表示该父操作尚未启动 promotion：只有当前文本仍等于该父操作的 saved snapshot，才允许启动；否则返回 source_mismatch，不处理别人的新版本。
7. receipt intent 已存在但缺少完整 plan 的重启窗口，返回可见的 pending/unknown 并阻止客户端新写；无证据不能擅自重领。终态必须通过状态 CAS 写入，不能用现有无条件 finish_operation 把 unknown 覆盖成 applied。专责 receipt repository 新增条件状态更新，其他 journal kinds 的行为不变。普通完成仅允许匹配 project/kind/args_hash 的 running 行进入终态；unknown 的恢复走独立函数，必须在同一事务内读取并验证子操作 applied、父绑定与完整结果，再 CAS 更新。终态重发只读取既有回执。

GET `/api/documents/{document_id}/story-sync-receipts/{author_operation_id}` 返回白名单回执与 phase；绑定校验失败返回同形 404。状态查询只读，不运行同步，不“顺便自愈”文件。旧版本 operation 没有新式 receipt 时明确 `legacy_receipt_unavailable`，客户端重新读取磁盘版本并走既有差异处理，不合成历史 promotion。

### 1.4 前端处理次序

必须按下面顺序处理每份保存回执：验证绑定与预算 → receipt 去重 → 确认 source 快照 → 变换服务端编辑到当前草稿 → 原子更新 store 与编辑请求 → 结算 autosave → 重新从最新草稿生成排队写入。

- 当前草稿仍等于 sent.content：最小插入后 `baseContent=promotedSentContent`、`draft=promotedSentContent`、`dirty=false`。
- 作者已继续编辑且映射可靠：把服务端 ChangeSet 与发送以来的本地 ChangeSet 变换到同一基准，`baseContent=promotedSentContent`、`draft=mergedDraft`、`dirty=(mergedDraft !== promotedSentContent)`。下一次发送 mergedDraft 与 promotion 后指纹。
- 目标条目被剪掉/重写、缺失编辑映射、source 不符：保留 draft 和原有 base，pending receipt/remote version 单独保存，进入可见冲突，冻结 queued dispatch；不能标 clean。
- IME composing：暂存回执并冻结 queued dispatch，compositionend 后用最新本地 ChangeSet 再合并；不能对未完成 composition 执行外部整篇替换。
- document 已关闭、项目切换、同 ID 重新打开：使用 project/document/open-generation 绑定拒绝迟到响应；不污染新草稿。
- receipt 重发只确认同一 promotion_id，不能重复插入。去重与 source/after 校验共同成立，不能只依赖 React token。

## 2. File Structure

| 文件 | 责任 |
| --- | --- |
| `backend/story_rule_documents.py`（修改） | 单趟快照、原行号、共享 marker 格式器、无文件 I/O 的正文解析入口 |
| `backend/story_marker_promotion.py`（新增） | BoundRuleEntry、文件合并、插入、重解析映射校验 |
| `backend/story_save_receipts.py`（新增） | 两次写协调、稳定 IDs、receipt journal、重放/恢复白名单 |
| `backend/document_store.py`（修改） | 仅专属 receipt kind 的条件状态更新；项目隔离 |
| `backend/document_service.py`（按需小改） | 如现有 save_path 无法提供必要 source 字节验证，增加可选前置检查，默认兼容现有调用 |
| `backend/story_record_markdown.py`（修改） | 从真实 applied_entries 生成 bindings，提供同快照计划 |
| `backend/http/routers/documents.py`（修改） | 编辑器保存与 receipt GET 的薄 transport |
| `backend/http/routers/workspace.py`（修改） | `/api/notes` 委托相同协调器，插件后正文的信息型回执 |
| `tests/test_story_rule_positions.py`（新增） | marker/注释/位置/CRLF/非 BMP/compact relation |
| `tests/test_story_marker_promotion.py`（新增） | 真 parser 的完整映射与单文件合并 |
| `tests/test_story_marker_promotion_api.py`（新增） | CAS、作者保存成功、首次创建、重放、重启与 receipt GET |
| `frontend/src/domain/markerInsertions.ts`（新增） | 回执校验、行号→ChangeSet、可证明的编辑变换 |
| `frontend/src/domain/markerInsertions.test.ts`（新增） | 合并/冲突、UTF-16、CRLF、去重的纯逻辑 |
| `frontend/src/services/documents.ts` / `.test.ts` | 分离指纹、receipt 类型与读取 |
| `frontend/src/domain/autosave.ts` / `.test.ts` | 完整 outcome、promotion hold、结算/排队规则 |
| `frontend/src/state/documents.ts` / `.test.ts` | 已发送快照、编辑 ChangeSet 链、原子合并、每文档编辑请求 |
| `frontend/src/shell/useAutosave.ts`（修改） | 回执先处理，queued 后排；unknown 的 journal + receipt 查询 |
| `frontend/src/shell/DocumentDock.tsx`（修改） | 手动保存复用同一执行器、props 接线、冲突/待处理入口 |
| `frontend/src/components/editor/MarkdownEditor.tsx`（修改） | ChangeSet 上报与服务端最小变更、history、composition |
| `frontend/src/state/story.ts`（修改） | 有界的项目/文档同步状态，与资料加载状态分开 |
| `frontend/src/features/story/StorySyncNotice.tsx` / `.test.tsx`（新增） | 待处理、错误、unknown 提示与文稿跳转 |
| `frontend/src/features/story/StoryPanel.tsx` / `.test.tsx` | 挂载通知，不添加裁决面板 |
| `frontend/browser-tests/marker-promotion.spec.ts`（新增） | 真编辑器光标、undo、并发输入、IME、切换 |
| `docs/DEVELOPMENT.md` | 实际验证与未闭合项 |

## 3. 实施任务

### Task 1: 原正文位置、marker 保留与共享格式器

**Interfaces:** 每条目保留 `source_line`（0 基原正文行）、`marker_line`、`heading_level`；新增 `parse_story_rule_content(content, project_id, module, path)`，纯正文入口明确处理 threads 的专用 parser。文件读取入口调用同一解析函数。

- [ ] **Step 1: 写 RED。** 用真实 parser 覆盖普通/legacy h2/h3 标题、world 列表规则、关系/事实/故事线、行内/跨行注释、跨行注释内的示例 marker、独立 marker、同一行注释前后有效文字、CRLF、非 BMP 人名、compact relation。逐项断言 source_line 指向原正文正确位置。

```python
from backend.story_rule_documents import parse_story_rule_content

def test_existing_standalone_marker_is_preserved():
    text = '# 人物设定\n\n## 人物\n\n<!-- storyide:entity:ent_a -->\n### 𠮷甲\n- 类型：character\n'
    parsed = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    entry = parsed['entries'][0]
    assert entry['marker'] == {'kind': 'entity', 'id': 'ent_a'}
    assert entry['source_line'] == 5
    assert entry['marker_line'] == 4
```

- [ ] **Step 2: 运行。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_positions.py`，确认位置缺失或 marker 被删除的目标 RED。
- [ ] **Step 3: 实现共享位置扫描。** 独立 marker 必须在普通 comment 去除之前、且只在 comment 外保护。跨行 comment 结束后的有效 suffix 要保留；保留原始行号映射，不在删掉换行后的索引上算 source_line。旧 `_section_lines` 与新 parser 用同一 comment 规则，避免维护两套不同语义；普通内容投影做差分测试，有意修正的 comment 边界逐项记录。
- [ ] **Step 4: 给 compact relation 定义显式可解析 marker。** 扩展 compact 行 parser 接受紧邻上方同类型 marker，记录 source_line/marker_line，并交 `_rule_entry_identity` 处理复制身份。不能只给命名块加行号后声称全部关系都可 promotion。
- [ ] **Step 5: 共享格式器与回归。** 在 `story_rule_documents.py` 定义 marker 格式器并由 GUI writer 和新计划器共同调用，四个单数类型及非法类型各一条用例。运行 `.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_positions.py tests/test_story_knowledge.py tests/test_project_entry.py tests/test_story_rule_sync_projection.py tests/test_story_character_profile_markdown.py tests/test_story_world_rule_markdown.py`。
- [ ] **Step 6: 记录/审查本阶段。** 行号新增不外发内部正文；GOLDEN 变化必须解释，不能先覆盖后证明。

### Task 2: 真实 bindings、单文件计划与落盘前映射自检

**Interfaces:** §1.1 的纯计划入口；`apply_marker_edits(content, edits)`；验证函数 `validate_promoted_document(module, before, after, bindings, *, project_id, path) -> list[str]`。不读 store、不读文件、不发 HTTP。

- [ ] **Step 1: 写 RED。** 从真实 `parse_story_rule_content` 构造条目，不手搓“看起来像 parser”的 helper。测试首次新建 ID、既有记录、failed/blocked 条目没有 binding、同文件关系+事实、compact relation、四种 marker、world owner 字段、legacy h2、重复位置、错类型/越界/错标题、复制 marker 与 no-op。

```python
from backend.story_rule_documents import parse_story_rule_content
from backend.story_marker_promotion import BoundRuleEntry, plan_marker_edits, apply_marker_edits

def test_plan_roundtrips_through_the_real_parser():
    text = '# 人物设定\n\n## 人物\n\n### 甲\n- 类型：character\n'
    before = parse_story_rule_content(text, 'p', 'entities', '人物.md')
    bound = BoundRuleEntry('entities', 0, before['entries'][0], 'entity', 'ent_a')
    edits, problems = plan_marker_edits(
        'entities', text, [bound], project_id='p', path='人物.md'
    )
    assert problems == []
    after = parse_story_rule_content(apply_marker_edits(text, edits), 'p', 'entities', '人物.md')
    assert after['entries'][0]['marker'] == {'kind': 'entity', 'id': 'ent_a'}
    assert after['entries'][0]['name'] == before['entries'][0]['name']
```

- [ ] **Step 2: 运行。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion.py`。确认目标行为红，不接受接口参数混用导致的 KeyError 作为实现完成证据。
- [ ] **Step 3: 汇总 Plan A 真实成功回执。** collection+entry_index 查同快照条目，不能再次查名字；created/updated/unchanged 均能补 marker。relationships/facts 同文件先合并，再生成排序插入；禁止 `promotion_plan[path] = ...` 在两分支分别覆盖。
- [ ] **Step 4: 校验并计划。** 已有正确 marker 不补；复制块仍带原 marker 时，绑定到实际副本 ID，计划替换旧 marker 为该副本的唯一 marker，不能把“存在任意 marker”当成完成。公开变更此时使用 §3 Task 5 的 ServerEdit 形状，不仅能插入。校验原 marker_line 精确文本，不能按子串判断标题归属。
- [ ] **Step 5: 在返回前自检。** 先应用计划到字符串，再调用真实 parser；比较各集合条目数、除机器身份字段外的全部语义字段、原本正确 marker、每个实际 binding 的 record_type/ID。既有关系端点、事实对象、档案、world owner、故事线成员不得改变。仅比较数量不合格；部分失败条目允许缺 marker，但不能被补错。
- [ ] **Step 6: GREEN/记录。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion.py tests/test_story_rule_positions.py tests/test_story_rule_identity_sync.py tests/test_project_entry.py`。纯函数与真 parser 的结果分开记录。

### Task 3: 稳定 promotion 操作与持久回执

**Files:** `backend/story_save_receipts.py`、`backend/document_store.py`、`backend/story_record_markdown.py`、`tests/test_story_marker_promotion_api.py`。

**Interfaces:** `coordinate_saved_rule_document(service, save_result, saved_content, *, response_mode) -> dict | None`；`read_rule_save_receipt(service, document_id, author_operation_id) -> dict | None`。response_mode 为 `editor` 或 `information`，前者要求 source 与 saved_content 相同，后者允许插件后的实际正文。

- [x] **Step 1: 先写真实首次保存 RED。** —— 2026-10-03：`tests/test_story_marker_promotion_api.py#test_first_handwritten_save_writes_the_markers_that_this_save_created` 与 `#test_a_full_body_resave_changes_nothing_and_a_deleted_marker_comes_back_with_its_id`；RED 先经历 `ImportError`，加了两个占位入口后变成**行为红**（`NotImplementedError: coordinate_saved_rule_document`，2 failed）。ID 逐个取自 Plan A 的 `applied_entries`，不按名字反查。 临时 vault 中没有 entity 记录，保存两个手写条目后当次磁盘已有两个正确 marker；与新建得到的真实 ID 逐个对应。第二次携带完整正文保存无 marker 变更；手删 marker 后补回原 ID。
- [x] **Step 2: 写 CAS/并发 RED。** —— 2026-10-03：`#test_a_second_author_body_injected_before_the_promotion_write_is_never_overwritten`（同 entry_count 也判 `cas_conflict`、新正文逐字不变）+ `#test_an_injected_write_failure_only_fails_the_promotion` + `#test_a_self_check_error_refuses_to_write_markers` + `#test_an_over_budget_plan_only_fails_the_promotion`。 计划准备后、promotion 写前注入另一份作者正文，即便 entry_count 相同也必须 `cas_conflict`/`source_mismatch`，新正文逐字不变。注入写入异常，自检错误、预算超限均只失败 promotion，作者首次保存结果仍成功。
- [x] **Step 3: 按 §1.3 实现领取/持久计划与子操作。** —— 2026-10-03：`backend/story_save_receipts.py#coordinate_saved_rule_document` 串起七块纯逻辑；`#_run_promotion` 一次 `save_path`；超限计划**根本不进 journal**（判据断言 `service.operation_status(receipt_id) is None`）。 先验证实际读取快照等于首次保存结果；已保存的 source_fingerprint 才是 CAS 基准，不能读到新内容后用它新算的指纹授权旧计划。byte_fingerprint 不同同样拒绝。重解析自检在写入之前完成。透过 service.save_path 的现有校验和稳定 promotion ID 写入；若扩展前置检查，必须可用于非 chapter note，不借用目前 chapter-only 的 pre_write_check 绕过限制。
- [x] **Step 4: 加 receipt 专属状态 CAS。** —— 2026-10-03：`backend/document_store.py#begin_rule_receipt` / `#update_operation_state` / `#recover_operation_state`；`#test_unknown_is_never_overwritten_by_a_routine_completion` 钉住「普通 CAS 不覆盖 unknown」、`#test_the_conditional_terminal_write_is_pinned_to_this_attempts_args_hash` 钉住身份绑定；既有 `finish_operation` 一字未动。 只允许 running→终态，unknown 保持未知，恢复必须有子操作 applied 与完整 bindings 的证据。领取并发、finish 冲突、损坏 result_json 都单测；读操作不 mutates。复用既有 journal 的备份/删除覆盖，不引入第二个未被纳入项目生命周期的存储。
- [x] **Step 5: 写故障窗口测试。** —— 2026-10-03：replay / intent 重启 / 子操作 running / unknown / finalize 丢失五条；每条用 monkeypatch 数 `DocumentService.save_path` 调用并断言 `calls == []`（成功子写最多一次、unknown 不盲重试）。 原响应丢失后的同 author_operation_id 重试；子操作成功而 final receipt 失败；intent 后重启；子操作 running/unknown；文件已被随后保存修改；两个同父操作并发。断言成功子写最多一次，unknown 不盲重试、父操作绑定不改变。
- [x] **Step 6: 运行 GREEN。** —— 2026-10-03：`tests/test_story_marker_promotion_api.py tests/test_story_marker_promotion.py` → **49 passed**；干净 HEAD 导出 + 本任务改动（14 个文件）→ **162 passed**；工作树（含并行会话 WIP）→ **153 passed**。 `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion_api.py tests/test_story_rule_identity_sync.py tests/test_story_knowledge_cas.py tests/test_document_workspace.py`。临时 vault 的原始文件字节和 journal 记录均断言，不只看 HTTP 200。
- [x] **Step 7: 记录/审查。** —— 2026-10-03：记录在 `DEV-20261003-023`；两处偏离如实记（父→receipt 的 args hash 落在已落盘 receipt 行上而不扩父 journal schema；「两个同父操作真并发」只做到串行等价证明）。提交 `dea80e3`。 检查 chapter-bound root path 仍产生对应 revision；不以“原写成功”冒充“promotion 成功”。

### Task 4: HTTP transport、旧保存路径与公开安全投影

**Files:** `backend/http/routers/documents.py`、`backend/http/routers/workspace.py`、`tests/test_story_marker_promotion_api.py`。

**Interfaces:** §1.2/§1.3 的 DTO 和 GET；两个 writer 委托同协调器，但 response_mode 明确区分。

- [x] **Step 1: 写 RED。** editor 回执含 source/after 指纹、行号和父/子 IDs；GET 恢复同一回执；父操作 document/project 不匹配同形 404；读取未知/legacy 回执不执行写入；notes 插件改写后只返状态/指纹/计数。公开 DTO 超限、错误对象、metadata/secret 禁泄漏各一条测试。
- [x] **Step 2: RED 命令。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion_api.py tests/test_http_documents_router.py`。Windows TestClient socketpair 若阻塞，记录确切错误并用直接 handler/transport 验证补充；不得把替代验证标成完整 TestClient 门通过。
- [x] **Step 3: 薄接线。** editor save 成功后调 coordinate；同 ID replay 走 persisted receipt。GET 只白名单返回；notes 在插件后保存完成再调 information 模式。异常分类为稳定 code，safe_error_message 仅补充可读描述，不能把 exception 文本当状态协议。
- [x] **Step 4: 运行 GREEN。** `.venv\Scripts\python.exe -m pytest -q tests/test_story_marker_promotion_api.py tests/test_document_workspace.py tests/test_http_documents_router.py tests/test_project_entry.py tests/test_backend_bootstrap.py`。
- [x] **Step 5: vaultguard 与记录。** 独立 PowerShell 会话运行 `$env:PYTHONPATH='tests'; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_marker_promotion_api.py tests/test_backend_bootstrap.py`；保存确切结果和环境阻塞。

> **2026-10-03 完成。** 两条路径都接了：编辑器（`846c943`）与 `/api/notes` 的 information 模式（`46dcf2d`，含经授权的 `#_parent_operation_problem` 收窄——`save_path` 的 journal 行合法地没有 document id）。RED 是行为红，GREEN：transport 文件 9 passed；回归只余两条已知 WinError 1314。证据与未闭合见 `DEV-20261003-024`/`DEV-20261003-025`。**未做**：`save_path` 让 journal 记上文档身份这层更深修正（另行立项）。

### Task 5: 前端完整 DTO、ChangeSet 与可验证合并

**Interfaces:** ServerEdit 同时表达插入与复制 marker 替换；Python 计划、HTTP 回执与 TypeScript 消费统一使用 `edits`，§1.2 示例是一笔纯插入。

```ts
export interface ServerEdit {
  line: number;             // source 正文的 1 基行号
  removeText?: string;      // 缺省为空串；复制 marker 替换时是完整原 marker 行
  text: string;            // 新 marker 行，含换行
}
export interface PromotionReceipt {
  documentId: string;
  authorOperationId: string;
  promotionId: string;
  sourceFingerprint: string;
  fingerprint: string;
  edits: ServerEdit[];
}
```

公开 `edits` 的 removeText 只允许完整机器 marker 行，不能借此传任意正文替换。不存在两套 edits/insertions 并行消费协议；旧设计 §4.4 的 insertions 字段在实施前同步改为 edits。

- [x] **Step 1: service RED。** malformed 字段、空计划、重复位置、NaN/小数/越界、错 marker 类型、removeText 不匹配、source hash 不符、预算超限、非 BMP/CRLF、重复回执全部覆盖。`SaveResult.ok` 明确保留 authorFingerprint、最终 fingerprint、storySync 与 receiptPhase。`outcomeOf` 必须保留这些字段，不能只传 fingerprint/replayed。
- [x] **Step 2: ChangeSet RED。** 純插入从 source 字符串计算 offset，多笔 ChangeSpec 一次构建，全部相对于原正文；不要每插一行重新计算后续 source 行号。正文没有 LF 或存在 CRLF 时按契约验证/规范化，不允许 Python splitlines 与 JS 只认 LF 对同一快照得出不同结果。
- [x] **Step 3: 建立可靠本地编辑链。** `MarkdownEditor` 上报真实 `update.changes` 与 before/after 文本；store 记录发送快照 generation/revision 和之后 compose 的 ChangeSet。setDraft 的程序化整篇替换标记为不可自动合并，不能通过文本相似度猜回原段落。
- [x] **Step 4: 变换并自检。** 不触及目标标题/marker 行且本地链的 before/after 验证通过时使用 CodeMirror ChangeSet 变换；否则返回 conflict，不忽略插入。

```ts
import { ChangeSet, Text } from '@codemirror/state';

// local: sent -> currentDraft；server: sent -> promotedSent。
export function mergeMappedChanges(sent: string, local: ChangeSet, server: ChangeSet) {
  const source = Text.of(sent.split('\n'));
  if (local.length !== source.length || server.length !== source.length) {
    throw new Error('source_length_mismatch');
  }
  const current = local.apply(source);
  const promoted = server.apply(source);
  const editorChanges = server.map(local);
  const merged = editorChanges.apply(current);
  const alternate = local.map(server, true).apply(promoted);
  if (!merged.eq(alternate)) throw new Error('change_mapping_mismatch');
  return { promotedContent: promoted.toString(), draft: merged.toString(), editorChanges };
}
```

该函数只负责已证明可合并的 ChangeSet；它的成功不能代替 source 指纹、目标行冲突检查和 currentDraft 精确匹配。无映射时不能调用它。

- [x] **Step 5: 原子 store 更新 RED/GREEN。** source 等于 current 时 clean；current 含更新时 merged 保持 dirty；conflict/IME pending 不清草稿。一次 set 同时更新 baseContent、draft、baseFingerprint、editor request、receipt 去重状态，不能先 set value 后发 request 导致整篇 effect 抢跑。
- [x] **Step 6: 运行。** `npm --prefix frontend test -- src/domain/markerInsertions.test.ts src/services/documents.test.ts src/state/documents.test.ts`。测试必须断言 baseContent 是服务端已保存的 promotedSent，不是尚未保存的最新 draft。

> **2026-10-03 完成（前端接线）。** `c5a13a8`：唯一映射点 `storySyncReceipt.ts`、有界通知 `state/storySync.ts`、`StorySyncNotice`、`markerInsertions.ts` 223 行纯新增、`SaveResult.ok` 四字段、一次 set 的原子结算、共用保存执行器（保存按钮与 Ctrl+S 同一入口）。父会话复核：typecheck exit 0、聚焦 7 文件 177 passed、全量 9 failed 与基线同名同数；六处突变全部咬住并已还原。**未闭合**：① Step 6 的**真浏览器门未过**——`browser-tests/marker-promotion.spec.ts` 不存在（属 Task 7 交付物），且 `browser-tests/pythonCommand.ts#backendPython` 默认 POSIX 路径需 `STORYIDE_PYTHON` 覆盖；带该覆盖时既有两条 spec 真浏览器 7 passed，**没有**声称 marker-promotion 通过；② `receiptPhase` 由客户端推导（线上 GET 无 `phase`）；③ `clearSyncHold` 无 UI 调用者。

### Task 6: autosave、手动保存、unknown 恢复共用链路

**Files:** `frontend/src/domain/autosave.ts`、`frontend/src/shell/useAutosave.ts`、`frontend/src/shell/DocumentDock.tsx` 及对应测试。

**Interfaces:** WriteOutcome 保留完整 normalized receipt；state machine 新增 receipt hold。提供同一 save executor 给自动与手动保存，不能 Ctrl+S 与 autosave 同文档同时发两个写。

- [ ] **Step 1: RED。** 第一请求发出后继续输入；receipt 包含 promotion；queued request 最终带 mergedDraft 与 after 指纹。重复 receipt 不再插入、不产生额外保存；手动保存期间的新输入不标 clean；关闭/重开和项目切换的迟到回执无效果。
- [ ] **Step 2: 恢复 RED。** journal applied 但 HTTP 回执丢失时，先读专属 receipt，再合并文本并结算；只查当前 fingerprint 不足以证明保存了哪份正文。receipt pending/unknown/legacy unavailable 均保留 dirty 且阻止 queued dispatch，显示恢复/比较入口。
- [ ] **Step 3: 按 §1.4 接线。** 合并完成后再调用 planWriteResult，effective savedContent 是 promotedSent；旧的 `snapshot.content` 原文仍保留作操作身份验证。queued payload 必须从更新后的 store 重建，不能发送旧 `result.dispatch` 里的无 marker 文本。源头去重和编辑 token 去重分别实现。
- [ ] **Step 4: 统一 manual save。** DocumentDock 不再直接 markSaved 最新 draft；转到共用执行器，返回同样的 pending/merged/conflict 状态。保存按钮和 Ctrl+S 都遵守一文档一个 inFlight。
- [ ] **Step 5: 运行。** `npm --prefix frontend test -- src/domain/autosave.test.ts src/domain/markerInsertions.test.ts src/state/documents.test.ts src/services/documents.test.ts`。追加 hook/DocumentDock 并发用例时执行其新测试文件，完整命令记入开发档案。

### Task 7: 编辑器最小变更、undo、IME 与作者可见状态

**Interfaces:** 每文档 EditorEditRequest 含 generation/token、beforeText、afterText、真实 ChangeSet；组件只在当前 doc 精确等于 beforeText 时应用，等于 afterText 时确认已应用，其余转冲突。inactive 文档请求按 documentId 保存，切换时作用于正确缓存 EditorState。

- [ ] **Step 1: listener/dispatch 接线。** 保留真实本地 changes 上报。服务端编辑 transaction 挂两个 annotation：

```ts
import { Annotation, Transaction } from '@codemirror/state';
const storySyncPromotion = Annotation.define<boolean>();

view.dispatch({
  changes: request.changes,
  annotations: [
    Transaction.addToHistory.of(false),
    storySyncPromotion.of(true),
  ],
});
```

listener 见 storySyncPromotion 不调用作者 onChange，不构造新的本地编辑链；仍更新 editorStates 缓存和 selection。最小变更 effect 在外部整篇替换之前处理；pending/conflict 时禁止 value effect 绕过 merge gate。

- [ ] **Step 2: IME。** composing 时暂存请求，不能先把 store.value 改成 promoted 然后被外部 effect 覆盖 composition；compositionend 完成本地上报，再按最新 ChangeSet 合并。组件卸载/切换时 pending 绑定仍保持正确。
- [ ] **Step 3: 浏览器 RED/GREEN。** 实际保存与延迟回执覆盖：多 marker/非 BMP 的原段落光标、正文/selection 保留、Ctrl+Z 不撤机器变更但仍能撤作者编辑、无保存回环、重发幂等、连续输入 queued、IME、inactive 切换、复制 marker 唯一化。不能只 mock 一份回执就宣称后端首次 promotion 通过。
- [ ] **Step 4: 通知界面 RED/GREEN。** StorySyncNotice 按 project/document 读取 needs_decision、blocked_dependency、cas_conflict、invalid_plan、unknown；保存成功但同步待处理分别显示，提供“打开文稿”和只读状态重新查询。没有点选配对或自动修复按钮。前端通知 tests 检查键盘入口、ARIA 和跨项目清理。
- [ ] **Step 5: 运行。** `npm --prefix frontend run typecheck`；`npm --prefix frontend test -- src/features/story/StorySyncNotice.test.tsx src/features/story/StoryPanel.test.tsx`；`npm --prefix frontend run build` 后 `npm --prefix frontend run test:browser -- marker-promotion`。浏览器 gate 必须临时 vault，不碰作者正在写的文件。

### Task 8: 合并验收与文档交付

- [ ] 后端 focused：`.venv\Scripts\python.exe -m pytest -q tests/test_story_rule_positions.py tests/test_story_marker_promotion.py tests/test_story_marker_promotion_api.py tests/test_story_rule_identity_sync.py tests/test_project_entry.py tests/test_story_knowledge.py tests/test_story_knowledge_cas.py tests/test_story_rule_sync_projection.py tests/test_story_knowledge_split_contract.py tests/test_document_workspace.py tests/test_http_documents_router.py tests/test_backend_bootstrap.py`。
- [ ] 后端全量：`.venv\Scripts\python.exe -m pytest -q`。先重新采集同环境开工基线；新旧失败集合分别记录，不继承历史允许失败清单。
- [ ] vaultguard：独立 PowerShell 会话 `$env:PYTHONPATH='tests'; .venv\Scripts\python.exe -m pytest -q -p vaultguard tests/test_story_marker_promotion_api.py tests/test_backend_bootstrap.py tests/test_document_workspace.py`。
- [ ] 前端：`npm --prefix frontend run typecheck`、`npm --prefix frontend test`、`npm --prefix frontend run build`、`npm --prefix frontend run test:browser`，分别记录退出码与环境限制；构建体积提示与功能失败区分。
- [ ] 文档：`.venv\Scripts\python.exe scripts/docs_anchor_check.py docs/superpowers/plans/2026-10-03-handwritten-rule-entry-identity-plan-b.md`；`git diff --check`。未来模块/符号按计划定义检查，锚点工具“无从判断”不算验证通过。
- [ ] `docs/DEVELOPMENT.md` 记录 source/after 指纹、同文件合并、真实 created ID、持久 receipt、冲突/unknown、IME、undo/光标和待处理界面的退出结果；同时修订原设计中与本计划冲突的契约，不把计划修订当成作者已批准删除语义。
- [ ] 审查后按授权交付，明确实现完成、验收通过、提交/推送分别是什么状态。全部门未满足时不得标“稳定身份整体交付”。

## 4. 修订自审与验收矩阵

| 审查发现 | 修订后的证明点 |
| --- | --- |
| 已有 marker 被普通注释正则删掉 | Task 1 的独立 marker 与 legacy comment 真 parser 测试 |
| module 与单数 record_type 混用、假 parser helper | §1.1/Task 2 强类型 bindings，真实重解析 |
| 新建条目首次没有 marker | Task 2/3 真实 created ID 与首次保存用例 |
| 关系/事实计划按文件互相覆盖 | 单文件合并、端点/对象语义与完整映射比对 |
| 旧计划写到新正文且 CAS 通过 | source/byte 快照绑定、同数量正文并发注入 |
| 新输入误标已保存、下一保存抹 marker | promotedSent 基准、ChangeSet 合并、queued 后排 |
| 重放重复补 marker、回执丢失无法恢复 | 稳定父/子 IDs、receipt journal、只读恢复 GET |
| 不进 undo 的 API 用法不正确 | Transaction.addToHistory annotation 与真实浏览器历史测试 |
| needs_decision 不可见 | StorySyncNotice 和文稿跳转验收 |
| 计划宣称未经验证的测试已经通过 | 本文只列验收，实际结果进入 DEVELOPMENT |

本修订不提供“复制整段即可实现”的保证。类型、状态机与 fault-window 验收是实施约束；在源码中落地后必须以真实命令和输出证明。涉及删除/跨保存恢复的产品决定仍由 Plan A §0.1 管理。
