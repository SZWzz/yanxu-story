# StoryIDE SQLite + sqlite-vec 检索优化实施计划

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 顺序执行、逐任务验收；本方案不要求并行代理、另建聊天或向其他聊天发送消息。

**Goal:** 用普通 SQLite float32 BLOB 与 sqlite-vec 原生距离函数加速现有项目内检索，同时修复向量空间身份、增量刷新和恢复，让缺少扩展的环境仍可使用 Python 回退及手工创作。

**Architecture:** Markdown/故事数据库/蓝图继续由既有 owner 管理。产品检索层拥有可重建普通表索引、向量编码、native adapter 与刷新服务；现有 `story_rag.py` 编排混合检索，现有上下文服务继续裁决来源/预算。完整刷新复用 DurableJobService 与 StoryJobWorker 的租约、幂等、取消和恢复，索引发布与任务成功在同一事务内提交。

**Tech Stack:** 项目 Python 3.12、标准库 sqlite3/struct/hashlib/math、现有 FastAPI/SQLite 与 React/TypeScript；可选原生 extra `sqlite-vec==0.1.9`；pytest/Vitest/Playwright。产品不增加 numpy、独立数据库服务或新的模型循环。

**状态：作者已要求编制详细计划并排期，已排为蓝图主线之后的下一批。SV00–SV09 全部待实施。本轮不执行产品改造。** 方案编制 HEAD 为 `edc5cfe`；当前蓝图执行与研究 WIP 并存，不能把此 HEAD 或旧 B00 数字当成将来开工基线。

## Global Constraints

- 先完成[蓝图 B00–B14](2026-10-04-blueprint-workflow-integration-plan.md)的验收/交接，再开始本计划的生产改造；索引优化不阻塞蓝图主线。本计划不是恢复旧 I/F/R/B05 独立排程。
- 使用普通表与 scalar `vec_distance_cosine`，首批不创建 vec0/shadow tables，不引入 ANN、量化、换语义模型、多段落召回策略或第二套上下文流水线。
- 每个责任仅一个 owner。`agent_core/` 不导入 sqlite-vec，`StoryStateStore` 与 main/facade 只接线，note_index 不承担 SQL 向量仓储或远端 embedding。
- `project_id`、规范化 notes root 身份、generation、配置/向量空间身份与来源哈希全部由服务端绑定。项目不存在不得通过索引操作创建项目；所有新持久表都有 `project_id`。
- 普通编辑/采用蓝图/保存正文/启动/查看索引状态不调用远端 embedding。远端刷新只能发生于作者触发的既有检索操作或显式索引刷新；不得用配置了密钥推定后台可自动发送全库。
- AI 提案/候选/摘要/采用版本保持原身份。全书和本章必需蓝图按版本直接读取；索引命中不决定采用、不替代指定来源、不升级正典。
- 扩展加载失败、索引 missing/dirty/refreshing/unavailable、Provider timeout/invalid-output/canceled/outcome_unknown 分开。回退需要可见 trace；不能伪造 native success 或自动重试未知请求。
- 默认 backend policy 为 `auto`；操作员可用 `STORYIDE_RAG_BACKEND=python` 强制关闭 native。native 是可选 extra，基础安装及旧库必须仍可打开、备份、恢复和创作。
- 保留现有 CJK `cjk_tokens` 及本地哈希共同词元资格检查。远端语义向量不加字面重合条件；不新增未经作者指定的相似度阈值。
- 每个行为任务聚焦 RED → 最小实现 → GREEN。collection/import/解释器错误不计行为 RED；新模块先让声明的接口可收集，再证明具体行为失败。新 TestClient/启动测试运行 vaultguard。
- 不写真实 vault、不运行真实 Provider canary、不手改 dist、不暂存其他 WIP。项目解释器约定 `.venv/bin/python`；如不可用，记录实际替代解释器及差异，不能把研究运行时当项目验收。
- 新文件/测试/仪器明确列出；路径用 POSIX、文本 I/O 显式 UTF-8、报告 LF、子进程使用项目既有 child-process owner。实际阶段结果唯一写入 `docs/DEVELOPMENT.md`。

---

## 1. 排期与交付批次

**优先级：蓝图主线完成后的下一批。预算：10–12 个工作日，单个实施者顺序执行，含 1–3 天修复/环境缓冲。** D1 指蓝图 B14 交接完成且本轮解释器/依赖环境可用后的首个工作日，不是 2026-10-04 自动开工；蓝图完成日期尚未确定，不虚构日历交付承诺。工期是估算，不是模型运行时或验收保证。

| 批次 | 相对工作日 | 任务 | 可独立验收的交付 |
| --- | --- | --- | --- |
| A 合同与存储 | D1–D2 | SV00 → SV01 → SV02 | 最新基线、向量空间身份、普通表 schema/旧索引恢复；无 native 仍可读 |
| B 加速与一致召回 | D3 | SV03 → SV04 | scalar 加速、Python 回退、项目/来源前置过滤、准确最佳片段定位 |
| C 增量与作者刷新 | D4–D6 | SV05 → SV06 | 暖查询不重读所有正文；变化按文件刷新；整库刷新可取消、幂等且发布原子 |
| D 设置与生命周期 | D7–D8 | SV07 → SV08 | 现有检索设置显示状态/刷新/核对；备份、删除、恢复和安装兼容 |
| E 验收交接 | D9 | SV09 | 生产路径性能、全量失败集合对比、浏览器与安装证据、交接 |
| 缓冲 | D10–D12 | 修复本范围缺陷/平台问题 | 环境受阻时明确未通过的平台，不能通过取消门槛换交付 |

依赖链为 `B14 → SV00 → SV01 → SV02 → SV03 → SV04 → SV05 → SV06 → SV07 → SV08 → SV09`。不得一边修改保存/来源 owner 的蓝图实现，一边在共享树执行索引迁移或性能采集。

阶段 B 可先提供 native 加速，但本计划完整交付必须包括阶段 C，避免仅换相似度函数而保留查询时全库正文/向量读取。阶段 D 不添加新的左栏入口或 Agent 面板。

## 2. 现状、证据与范围

依据：[收益实测](../../implementation/2026-10-04-sqlite-vec-benefit-evaluation.md)、[向量研究](../../implementation/2026-10-04-vector-retrieval-research.md)、[合成五后端数据](../../implementation/sqlite-vec-evaluation/scalar-comparison.json)。384 维 5k/20k 实验中普通表 scalar 为 11.523/42.838 ms，当前 JSON/Python 内核为 379.869/1530.570 ms；不将这些数值当实际项目或端到端指标。

当前相关 owner：`backend/story_rag.py::ensure_rag_index` 每次调用 `_note_chunks` 并 SELECT 全项目索引，失效只比较 provider/内容哈希；`_dense_search` 解码 JSON 后逐条 Python 余弦。`StoryStateStore.connection_scope/transaction` 提供连接复用和事务边界，`story_backup.py::_scope_snapshot` 扫普通表 schema。notes 的主保存 owner 为 `document_service.py`，低层 `vault_notes.py/vault_folders.py` 与外部文件编辑仍须可检测。

本范围不改变语义模型来源、混合权重、reranker 配置、图检索、AgentMemoryStore 向量或全文搜索系统；不凭 sqlite-vec 接入宣布语义质量改善。正式中文模型选型与真实 Provider 质量评测另排。

## 3. 文件职责与接口

### 3.1 唯一 owner

| 文件 | 新建/修改 | 唯一职责 |
| --- | --- | --- |
| `backend/story_rag_index_contracts.py` | 新建 | 索引数据合同、向量编码/验证、非敏感向量空间身份 |
| `backend/story_rag_index_schema.py` | 新建 | 普通派生表 DDL、legacy index 迁移/版本记录 |
| `backend/story_rag_index_repository.py` | 新建 | 所有派生表 SQL、快照查询、文件 CAS、generation 原子发布与清理 |
| `backend/story_rag_native.py` | 新建 | 可选包加载、每连接 scalar 函数准备、加载失败与 backend policy |
| `backend/story_rag_index_service.py` | 新建 | 文件差异计划、Provider 回调、批次预算、来源校验与刷新编排 |
| `backend/story_rag_index_jobs.py` | 新建 | 将显式索引刷新接入现有 jobs；不拥有新队列/线程/模型循环 |
| `backend/story_rag.py` | 修改 | 现有 embedding/settings/tokenization/混合检索 owner；委托索引服务，不新增派生表 SQL |
| `backend/document_service.py` | 修改 | 已成功文件写入后的项目内 dirty 标记；不计算 embedding/相似度 |
| `backend/story_job_worker.py` | 修改 | claim 后识别 `story.rag_index.refresh` 并委托专责任务处理；保留其他模型任务路径 |
| `backend/http/routers/context.py` | 修改 | 现有检索组中的状态/刷新 HTTP 接线与预算 |
| `backend/story_backup.py`、`backend/project_service.py` | 修改 | 既有备份/恢复/项目删除接线；派生表范围与恢复失效 |
| `frontend/src/services/retrieval.ts` | 修改 | 状态/任务的 typed client，不从客户端提交原文或 vectors |
| `frontend/src/features/settings/SettingsPage.tsx` | 修改 | 现有检索组状态、刷新与取消/核对，不新增技术配置工作流 |
| `pyproject.toml`、`README.md`、`.github/workflows/quality.yml` | 修改 | optional extra、推荐安装与 native/fallback 平台 gate |
| `scripts/sqlite_vec_benefit_probe.py` | 已有，必要时修改 | 隔离向量内核实验，不作为生产性能 gate |
| `scripts/sqlite_vec_retrieval_gate.py` | SV00 新建，SV09 扩展 | 同条件实际产品基线、检索路径与文件刷新成本测量，合成临时 vault |

新模块只属于产品检索层；不改 `agent_core/` 或建立新的兼容 facade。现有 public `ensure_rag_index` 保留同步兼容入口，迁移为委托方法；调用者测试补委托 spy，不能复制旧实现。

### 3.2 跨任务合同

以下是**目标接口**，SV01–SV06 定义实现，不能当作现有符号：

```python
@dataclass(frozen=True)
class EmbeddingSpec:
    provider: str
    endpoint: str
    model: str
    requested_dimensions: int | None
    preprocessing_version: str
    chunk_size: int
    chunk_overlap: int

@dataclass(frozen=True)
class SourceStamp:
    path: str
    content_hash: str
    size: int
    mtime_ns: int
    ctime_ns: int

@dataclass(frozen=True)
class DenseHit:
    path: str
    chunk_index: int
    chunk_start: int
    content_hash: str
    generation_id: str
    similarity: float

def encode_vector(values: Sequence[float], dimensions: int) -> bytes: ...
def decode_vector(blob: bytes, dimensions: int) -> tuple[float, ...]: ...
def config_id(spec: EmbeddingSpec) -> str: ...
def vector_space_id(spec: EmbeddingSpec, actual_dimensions: int) -> str: ...
def prepare_native(connection: sqlite3.Connection, *, policy: str) -> dict[str, str | bool | None]: ...

class RagIndexRepository:
    def __init__(self, store: StoryStateStore): ...
    def read_status(self, root_key: str, expected_config_id: str) -> dict[str, Any]: ...
    def query_dense(self, *, generation_id: str, space_id: str, query_blob: bytes,
                    allowed_paths: Sequence[str], query_tokens: Sequence[str] | None,
                    limit: int, backend: str) -> list[DenseHit]: ...
    def replace_document(self, *, generation_id: str, expected_revision: int,
                         source: SourceStamp, chunks: Sequence[Mapping[str, Any]]) -> None: ...
    def publish_generation(self, *, generation_id: str, expected_revision: int,
                           expected_config_id: str, manifest_hash: str) -> dict[str, Any]: ...

class RagIndexService:
    # embed_texts/spec/tokenize 回调来自现有 story_rag owner，禁止反向 import facade。
    def __init__(self, store: StoryStateStore, *, embed_texts: Callable,
                 read_spec: Callable[[], EmbeddingSpec], tokenize: Callable[[str], set[str]]): ...
    def invalidate_paths(self, notes_root: Path, paths: Sequence[str]) -> None: ...
    def ensure_current(self, notes_root: Path, *, allowed_paths: Sequence[str],
                       allow_remote: bool, full: bool = False) -> dict[str, Any]: ...
    def refresh_batch(self, notes_root: Path, *, job_id: str, lease_token: str,
                      heartbeat: Callable[[], bool]) -> dict[str, Any]: ...
```

这些声明只用于表达完整签名，省略号不是实现步骤。具体测试以 HTTP/现有 public 入口和可观测行为为主；实现时声明接口后必须执行行为 RED，不能以缺失类或 import 红作证据。

`config_id` 绑定 provider、规范化实际 embedding endpoint、model、请求维度、preprocessing/切片版本及 size/overlap；不含 key、timeout、时间戳。`vector_space_id` 额外绑定实际响应维度与 `float32-le-v1`。配置维度未知时首次有效批次确定实际维度，之后固定验证；不能把 `None` 当 384。远端同名模型内容暗中变化无法由本地配置 fingerprint 证明不变，显式刷新提供重建路径。

编码使用 `struct.pack('<...f')`，验证长度、bool/非数、NaN/Inf、float32 溢出/全零。原文为空的文档记录为无 chunk 的 ready 文档，不向 Provider 发空字符串，不存不可计算的零向量。native 与 Python 都消费同一已验证 float32 表示；全零/坏维度批次为 invalid-output，不能返回假成功。

fingerprint 复用 B14 后已有的单一 canonical JSON helper（由 SV00 核实 owner），不得复制蓝图 canonical 序列化参数。callback 的 `read_spec` 必须使用既有配置 owner，不读取第二份配置或把 provider key 放入合同。

### 3.3 普通表与迁移

新派生表统一由 `story_rag_index_schema.py` 创建；没有 vec0、UDF CHECK、依赖原生函数的 trigger/view：

| 表 | 主键/关键字段 | 用途 |
| --- | --- | --- |
| `story_rag_index_heads` | `project_id` PK；`schema_version/root_key/config_id/space_id/dimensions/active_generation/building_generation/revision/phase/build_job_id` | 当前指针、重建及失效身份；phase=`missing/ready/dirty/refreshing/unavailable` |
| `story_rag_index_documents` | `(project_id,generation_id,path)` PK；`content_hash/mtime_ns/ctime_ns/size/state` | 单文件版本与 ready/dirty/deleted/error 状态 |
| `story_rag_index_vectors` | `(project_id,generation_id,path,chunk_index)` PK；`space_id/content_hash/chunk_start/text/embedding_blob` | 可重建切片和 float32 向量；不长期双存 JSON |
| `story_rag_index_tokens` | `(project_id,generation_id,path,chunk_index,token)` PK | 本地特征哈希共同词元资格投影；使用同一 cjk_tokens 回调，不定义新分词算法 |

`root_key` 为规范化 notes root 的哈希，日志/导出不携带机器绝对路径。vectors 使用普通 `CHECK(typeof(embedding_blob)='blob')`，字节长度与非零由 codec/仓储入口验证。必要索引为 vectors `(project_id,generation_id,space_id,path)`、tokens `(project_id,generation_id,token,path,chunk_index)`、documents `(project_id,generation_id,state)`。派生版本初始为 `heads.schema_version=1`，DDL/列发现由本 owner 负责；不覆盖数据库级 user_version，不冒充故事权威 SCHEMA_VERSION。

迁移使用新表，不把 legacy `story_rag_chunks` 的 provider-only JSON 直接认作可信向量空间。原文是重建来源；旧表在新 generation 成功发布前保留，且新查询不混用旧表；发布后由该 owner 在普通事务内清理当前项目旧行，无默认 VACUUM。若只有部分项目升级，保留其他项目旧行；所有项目旧行清完后才可删除 legacy 空表。基础安装不用 native 即可重建/读取新表，旧应用二进制回滚则须先在副本验证；本计划的运行回退是 backend policy，不承诺任意旧版本降级兼容。

### 3.4 查询、增量与来源资格

查询顺序：核实项目/root/config → 一次文件 metadata reconcile → 对变化文件有界刷新或显式报告未就绪 → 取得当前 generation/read snapshot → 校验 query 维度 → 构建服务端允许路径/词元资格 → scalar 或 Python BLOB → 每文档最佳 chunk → 当前原文哈希与 snippet 校验 → 现有 hybrid/rerank → 现有 context manifest。

来源集合来自现有路径安全/排除/上下文 owner。不得把隐藏来源先排序取 top-k 再删掉，或将客户端路径直接作为授权。过滤不能只作用于返回结果；远端 embedding 的输入范围也要限定为本次授权来源。显式整项目刷新清楚绑定作者选择的项目及现有可索引文档范围。

仓储候选 SQL 形状：

```sql
CREATE TEMP TABLE IF NOT EXISTS rag_query_paths (
  query_token TEXT NOT NULL, project_id TEXT NOT NULL, path TEXT NOT NULL,
  PRIMARY KEY(query_token, project_id, path)
);
CREATE TEMP TABLE IF NOT EXISTS rag_query_tokens (
  query_token TEXT NOT NULL, project_id TEXT NOT NULL, token TEXT NOT NULL,
  PRIMARY KEY(query_token, project_id, token)
);

WITH eligible AS (
  SELECT v.*
  FROM story_rag_index_vectors v
  JOIN story_rag_index_documents d
    ON d.project_id=v.project_id AND d.generation_id=v.generation_id AND d.path=v.path
  JOIN temp.rag_query_paths p
    ON p.query_token=:query_token AND p.project_id=v.project_id AND p.path=v.path
  WHERE v.project_id=:project_id AND v.generation_id=:generation_id
    AND v.space_id=:space_id AND d.state='ready' AND d.content_hash=v.content_hash
    AND (:use_token_guard=0 OR EXISTS (
      SELECT 1 FROM story_rag_index_tokens t JOIN temp.rag_query_tokens q ON q.token=t.token
      WHERE q.query_token=:query_token AND q.project_id=v.project_id AND t.project_id=v.project_id
        AND t.generation_id=v.generation_id AND t.path=v.path AND t.chunk_index=v.chunk_index
    ))
), scored AS (
  SELECT path,chunk_index,chunk_start,content_hash,generation_id,
         1.0-vec_distance_cosine(embedding_blob,:query_blob) AS similarity
  FROM eligible
), best AS (
  SELECT *,row_number() OVER(PARTITION BY path ORDER BY similarity DESC,chunk_index ASC) AS ordinal
  FROM scored
)
SELECT path,chunk_index,chunk_start,content_hash,generation_id,similarity FROM best
WHERE ordinal=1 ORDER BY similarity DESC,path ASC LIMIT :limit;
```

temp 资格行按 request token 隔离，限定项目，finally 清理；不拼用户 SQL，不破坏 connection_scope 的外层事务。Python fallback 使用同一 eligible 范围、有界迭代 BLOB，不注册 Python UDF 来伪装 native。分数继续 clamp cosine 到 [-1,1] 并转 `(similarity+1)/2`；不靠固定 k=100 合并任意长度真实文档。

float32 可能产生近似并列；非近似并列测试要求排序相同，|分数差|≤1e-5 的近似并列比较容差与稳定 path/chunk 次序，不将浮点差异伪装成语义质量提升。snippet 仍使用实际获胜 chunk 的 `chunk_start` 和当前 source hash。

metadata 快路逐文件 stat，比对 size/mtime_ns/ctime_ns；暖查询不 read 全部正文/SELECT 全部 BLOB。新增/改动/重命名/删除由差异 manifest 检测，改动文件才读正文/计算哈希/切片。known project 的 DocumentService 成功写入后尽力标 dirty；失败不能把已经成功的作者保存改判失败，下次 reconcile 必须恢复。低层 vault mutators、外部编辑走同一 metadata reconcile，不给 note_index 加 SQL/provider 责任。

metadata 不是权威内容哈希。启动后的首次 reconcile 和作者显式 full refresh 做完整内容对账；周期深度对账间隔目标 300 秒，只由后续检索调用触发，不启动后台远端调用。返回命中原文和 Provider dispatch 时仍复核真实 hash；相同长度/恢复 mtime 的文件也须由 ctime 或深度对账检测。无法核实来源就降为 dirty/unverifiable，不提供旧引用。深度对账造成的冷查询成本单独计时，不计入暖性能。

inline 刷新每次最多 8 个文件、64 个 chunk、80,000 个字符；embedding 分批每批最多 16 个 chunk。超过预算不截断后标 ready，返回 `refresh_required` 和可用词法/关系结果；全文刷新由显式 job 完成。这些是本计划初始产品预算，SV00/SV09 可凭基线重新协商，但不能静默放宽。原生相似度不减少远端 embedding 网络开销。

允许路径内的有界更新可以增加 ready 文档，但不将授权范围外尚未索引/已失效的文档冒充就绪。状态的 coverage 来自完整 metadata 清单与文档状态；全库仍有缺口时 phase 保持 dirty，查询只使用本次允许集合中的 ready 文档并明确部分覆盖。full job 只有完整 manifest 已验证才可发布全库 ready。

### 3.5 任务与公开状态

- `GET /api/story/rag/index/status?project_id=...`：真正只读，表缺失返回 missing，不创建表/项目/任务，不调用 Provider。返回 `{project_id,phase,backend,backend_reason,generation_id,index_revision,ready_documents,dirty_documents,chunk_count,coverage,refresh_job_id}`；不返回正文、vectors、key、endpoint 或机器路径。
- `POST /api/story/rag/index/refresh?project_id=...`：body `{request_id,mode:'changed'|'full'}`，最多 4 KiB；使用既有 route budget owner 与 request_id 幂等。返回 202 `{job_id,project_id,status}`。同 request_id 不同输入返回 409；同一项目活动刷新只允许一个，其他请求返回已有任务身份，不能重复网络发送。
- 新任务名 `story.rag_index.refresh`。输入只包含 project/root/config/revision/mode 指纹和预算，不存原文/向量/key；run 时从 owner 读取来源。现有 `/api/story/jobs/{job_id}/run` 执行，现有 get/events/cancel/retry 核对，不新增 scheduler。
- job handler 分批读取/embedding/stage，每批之前 heartbeat；publication 前核实 lease、项目仍存在、config、source manifest 和 head revision。失败保留原 active generation，但 changed 文档保持不可用；全量配置变化不允许旧空间继续参与。
- lease/取消/删除冲突拒绝发布；`outcome_unknown` 先核对，不能由界面自动 retry。来源/配置 stale 使用现有 job `failed` + `error.code='rag_index_stale'`，index phase 为 dirty，不把 `DurableJobService.finish` 扩展成未经其他调用者核实的新终态。
- 发布与 job finish 在同一个 `store.transaction(immediate=True)` 中完成，沿用 `_TransactionConnectionProxy`；若 finish 因 lease 失效失败，指针更新一起回滚。核心接线：

```python
with store.transaction(immediate=True):
    summary = repository.publish_generation(
        generation_id=generation_id,
        expected_revision=base_revision,
        expected_config_id=expected_config,
        manifest_hash=verified_manifest_hash,
    )
    settled = jobs.finish(job_id, lease_token, status='succeeded', result=summary)
```

不得在 publish 的内部另开不受外层事务控制的连接。staging 可持久化，但清理范围仅该项目非 active generation；重启后按原 job/lease 状态判断，不把未知 stage 直接当可采用 index。

settings 仅显示“已启用本地加速 / 基础模式”“索引待刷新 / 刷新中 / 无法核实”等影响操作的状态与刷新/取消/核对动作。不给普通作者展示 SQL、扩展路径或新 backend 选择器。

## 4. 逐任务实施

### SV00：冻结蓝图交接后的最新基线与执行环境

**Files:** Create `docs/implementation/sqlite-vec-baseline.md`、`scripts/sqlite_vec_retrieval_gate.py`、`tests/test_sqlite_vec_retrieval_gate.py`、`docs/implementation/sqlite-vec-evaluation/product-baseline.json`；Modify `docs/DEVELOPMENT.md`；Read B14 交接、研究、AGENTS/RTK 与当前 WIP。不改生产行为。

**Interfaces:** 提供当前 public RAG/connection/job/backup 行为、canonical helper owner、native/fallback 环境与失败名集合。后续任务不能沿用研究解释器或 B00 当时数据。

- [x] 采集 `git rev-parse HEAD`、`git status --short`、B14 退出状态；逐文件记录既有修改。确认当前 schema/canonical helper/context/job owners，不将新计划符号当现有代码。
- [x] 执行 `.venv/bin/python -c 'import sys,sqlite3; print(sys.version); print(sqlite3.sqlite_version); print(hasattr(sqlite3.Connection,"enable_load_extension"))'`；缺失时记录精确错误和实际替代 Python 3.12，不调整全局解释器。
- [x] 运行基线：`.venv/bin/python -m pytest -q tests/test_story_rag_invalidation.py tests/test_ai_jobs_rag.py tests/test_story_context_connection_scope.py tests/test_job_late_result.py`，保存失败名及原因，不以旧绿色数字替代。
- [x] 运行 `PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_installation_settings_lifecycle.py`；记录真实 vault guard 结论与失败名。
- [x] 采集现有检索设置基线：`npm --prefix frontend test -- --run src/features/settings/SettingsPage.test.tsx`；记录全部结果与是否为环境错误。
- [x] 为测量仪器先写输出 shape、实际 public 函数调用、无 live vault、固定 seed/fixture、非零退出与源码 digest 测试，运行 `.venv/bin/python -m pytest -q tests/test_sqlite_vec_retrieval_gate.py`；行为 RED 后实现 baseline 模式。固定 §SV09 的片段/维度/文档布局和采样规则，在未改产品前运行 `.venv/bin/python scripts/sqlite_vec_retrieval_gate.py --mode baseline --out /tmp/storyide-sqlite-vec-gate/baseline.json`，保留净化后的 `product-baseline.json`。baseline 模式不要求 native；正式 gate 模式仍须强制核实 native。仪器仅在临时 fixture 用受控 embedding stub，不给产品增加 profile 分支。
- [x] 在隔离依赖环境重跑已有内核仪器，native 0.1.9 加载能力与 fallback 分开登记；写基线/DEV。后续生产性能 gate 以 SV09 为准。

**Exit:** B14 已交接；生产环境、新失败集合和改造前实际路径性能基线可核实；不把安装/import 失败当后续行为 RED。

### SV01：向量编码与完整向量空间身份

**Files:** Create `backend/story_rag_index_contracts.py`、`tests/test_story_rag_vector_contracts.py`；Modify `backend/story_rag.py` 中 embedding config 的委托/读取接线。

**Interfaces:** 定义 §3.2 全部 dataclass、codec/config_id/vector_space_id；输入来自既有 settings owner，禁止保管 key。config helper 调用 SV00 确认的 canonical owner。

- [x] 先写纯行为测试：正确 float32 往返、维度错误、bool/NaN/Inf/溢出/零向量拒绝；相同 endpoint 规范化身份相同，同 provider 的 model/维度/预处理/切片变化身份不同；key/timeout 不改变向量空间。

```python
def test_float32_round_trip_and_wrong_dimension():
    blob = encode_vector([0.25, -0.5, 0.75], 3)
    assert decode_vector(blob, 3) == pytest.approx((0.25, -0.5, 0.75))
    with pytest.raises(ValueError, match='dimension'):
        decode_vector(blob, 4)

@pytest.mark.parametrize('vector', [[0.0, 0.0], [True, 1.0], [float('nan'), 1.0], [float('inf'), 1.0]])
def test_invalid_vector_is_not_encoded_as_success(vector):
    with pytest.raises(ValueError):
        encode_vector(vector, 2)
```

- [x] 运行 `.venv/bin/python -m pytest -q tests/test_story_rag_vector_contracts.py`；完成最小可收集接口后记录行为 RED。
- [x] 实现校验与 `<f` 编码：先验证 numeric/finite，再 pack，再验证 float32 有限且非零；decode 必须恰好 `4*dimensions` bytes。维度须为正整数且拒绝 bool。
- [x] 实现两个 fingerprint 层级，不用 endpoint/model 以外的任意标签猜维度；测试首次未知维度转 actual_dimensions=768 不会落到 384。保留 `cjk_tokens` 的唯一算法 owner，以 callback 注入后续服务。
- [x] GREEN 后重跑 `tests/test_ai_jobs_rag.py` 的现有 embedding/零重合用例，更新 DEV 与本任务勾选；提交仅按执行时既有授权逐范围处理。

**Exit:** 无效向量不可进入仓储；同 provider 换模型可区分；编码不依赖 native/numpy；无 key 落库。

### SV02：普通表 schema、仓储和旧 JSON 索引迁移

**Files:** Create `backend/story_rag_index_schema.py`、`backend/story_rag_index_repository.py`、`tests/test_story_rag_index_repository.py`、`tests/test_story_rag_index_migration.py`；Modify `backend/story_rag.py::_ensure_rag_index_table/ensure_rag_index` 委托接线。

**Interfaces:** 实现 §3.3 四表和 RagIndexRepository；读状态不创建表；迁移初始化/事务使用现有 store，不另建 author DB 或连接池。

- [x] 先用当前 `ensure_rag_index` 创建 legacy fixture，测试新 reader 不将其 provider-only rows 标 ready；测试 mixed projects 只升级/清理指定项目；保留原 Markdown、chapter/blueprint/commit 行哈希。
- [x] 写中断测试：迁移 DDL/重建 stage 中途异常时旧表和当前 author data 保留；未发布的 generation 不可查询；新表在没有 sqlite-vec 的普通连接能 `PRAGMA table_info/SELECT/backup`。
- [x] RED：`.venv/bin/python -m pytest -q tests/test_story_rag_index_repository.py tests/test_story_rag_index_migration.py`。
- [x] 建四张普通表与 §3.3 索引，DDL 每条明确 project scope；repository 用 codec 验证 BLOB，state/hash/generation join 前置；读查询只选择所需字段，不继续 `SELECT *` 拉整个向量表。
- [x] 实现 `replace_document` 的 revision CAS、source/hash 和 vectors/tokens 同事务替换；`publish_generation` 校验 project/root/config/revision 与 stage 完整性，再切 active pointer。无外层事务时自身事务，有外层事务时必须复用。
- [x] 通过模型回调重建 legacy，不凭 JSON 转 BLOB 宣称模型身份已知；成功发布后清理当前项目 legacy 行，失败保留；无定时 VACUUM、无全库 DELETE。
- [x] GREEN 后运行 `tests/test_story_context_connection_scope.py`，证明 helper 不偷偷 commit 外层事务、正常 lazy helper 写入仍可持久化；记录迁移 SQL 与 DEV。

**Exit:** 普通库无扩展可维护；没有长期双存 JSON；未发布数据不参与检索；旧项目与作者权威数据未变。

### SV03：可选 native adapter 与可证明的 Python 回退

**Files:** Create `backend/story_rag_native.py`、`tests/test_story_rag_native.py`；Modify `pyproject.toml` optional extra、`README.md` 安装说明。

**Interfaces:** `prepare_native(connection, policy=...)` 返回 `{backend:'sqlite-vec'|'python', status:'ready'|'unavailable', reason, version}`；repository 对真实 native 使用 scalar 函数，对 Python 使用同一 codec/余弦合同。

- [x] 写测试：auto + 包缺失/禁止加载/错误 ABI 返回 python 并给出原因；python policy 从不 import/load 原生包；已加载连接不反复 load；加载异常也恢复禁止任意 extension loading。
- [x] real-native 测试用独立 optional extra 环境实际执行 `SELECT vec_version(),vec_distance_cosine(?,?)`；缺包时基础套件可显式 skip 这些专门用例，但 native 安装 gate 必须要求它们执行，skip 不计通过。
- [x] RED：`.venv/bin/python -m pytest -q tests/test_story_rag_native.py`。
- [x] adapter 用受信任安装包的 `sqlite_vec.load`；每条 RAG 查询连接先检查已注册函数，再按 policy 准备。加载前启用、finally 关闭；不接受客户端 extension path，不全局替换 sqlite3，不修改 StoryStateStore 普通连接的默认行为。
- [x] 加 `retrieval-native = ['sqlite-vec==0.1.9']` extra。推荐安装 `.venv/bin/python -m pip install -e '.[dev,retrieval-native]'`；基础 `.[dev]` 保持可用。不增 numpy 或在运行请求中 pip install；Docker 本轮不改为强制 native 镜像。
- [x] GREEN：同一固定 float32 查询 native 与 Python 距离在 1e-5 内一致；零向量/损坏 BLOB 不能由 native NaN 排进结果。记录实际加载版本和回退 trace。

**Exit:** 功能准备按连接而非按安装全局猜测；回退没有假 native label；普通数据读取不依赖扩展。

### SV04：切换密集查询，保留项目、词元与来源定位合同

**Files:** Modify `backend/story_rag.py::_dense_search/_hybrid_note_retrieval`、`backend/story_rag_index_repository.py`；Create `tests/test_story_rag_dense_parity.py`；Modify `tests/test_ai_jobs_rag.py`、`tests/test_story_rag_invalidation.py`。

**Interfaces:** repository 返回 DenseHit；`_dense_search` 沿用结果 path/score/chunk_index/chunk_start/snippet offsets，trace 添加 backend/space/generation 状态，hybrid 权重/rerank owner 不变。

- [x] 测试两个项目同名文件但内容不同、排除文件得分最高、超过数据库参数限额的 allowlist、本地零词元重合、远端同义但无字面重合，以及一篇文档超过 100 个高分片段不会挤掉第二篇文档。
- [x] 用现有 `_dense_search` 入口写 dense arm 的本地资格回归；另以 `retrieve_story_context` 验证混合检索的正当结果继续保留：

```python
from backend.story_rag import _dense_search

@pytest.mark.parametrize('policy', ['python', 'auto'])
def test_dense_keeps_local_zero_overlap_rule(tmp_path, monkeypatch, policy):
    monkeypatch.setenv('STORYIDE_RAG_BACKEND', policy)
    notes = tmp_path / 'notes'; notes.mkdir()
    (notes / 'forest.md').write_text('山林与古树的故事', encoding='utf-8')
    store = StoryStateStore(tmp_path / 'vault', project_id='alpha')
    dense, trace, index = _dense_search(notes, store, 'spaceship', limit=10)
    assert trace['status'] == 'succeeded'
    assert trace['provider'] == 'builtin-local'
    assert dense == []
```

该例锁住现有规则，不能单独充当新行为 RED。新增前置过滤/模型身份/最佳片段用例须先行为失败；native gate 还要断言 auto 的 trace backend 确为 sqlite-vec，不能把 auto 回退算作 native 验收。不得用 Provider 不可用使所有渠道都失败来制造绿色。

- [x] RED：`.venv/bin/python -m pytest -q tests/test_story_rag_dense_parity.py tests/test_ai_jobs_rag.py -k 'rag or dense or lexical or rerank'`。
- [x] 实现 §3.4 前置资格 SQL/有界 Python fallback，任意文档长度精确最佳 chunk；禁止固定 100 候选后删隐藏资料。query_tokens 仅 builtin-local，token 表来自同一 callback。
- [x] 命中后读取当前原文并比 content_hash，不匹配则 dirty/排除，保留不可用原因；snippet 用获胜 chunk 起点，不把新正文与旧 embedding 位置混搭。
- [x] GREEN：native/fallback 相同非并列 top-k、近似并列容差正确、路径排除计数无名字泄露；运行 connection_scope suite 与现有 hybrid/rerank 回归，记录 DEV。

**Exit:** native 不改变本地无信号规则、远端语义规则、项目范围或来源位置；新查询不拉全项目 JSON/BLOB 到 Python。

### SV05：按文件刷新，暖查询去除全库正文读取

**Files:** Create `backend/story_rag_index_service.py`、`tests/test_story_rag_incremental.py`；Modify `backend/story_rag.py::ensure_rag_index`、`backend/document_service.py::_refresh_path_caches/_forget_from_caches/_restore_in_caches`；Modify `tests/test_story_rag_invalidation.py`。

**Interfaces:** RagIndexService 的 invalidate_paths/ensure_current，SourceStamp/文档 CAS，§3.4 inline/深度对账预算。service callbacks 来自原 embedding/spec/tokenization owner，repository 不做文件或 Provider I/O。

- [x] 测试首次建索引后第二次查询不读未改文件正文、不 SELECT 所有 vector 数据；只改一篇时 embed spy 只收到该篇变化 chunk。当前已有“只重算触碰笔记”测试须扩展到正文读取，不把仅 embedding 次数少当整个刷新增量。
- [x] 测试外部编辑无 API 写入、同大小/恢复 mtime、目录 rename/delete、DocumentService 保存/垃圾箱恢复、跨项目相同路径及读取失败；source/hash 变化不能继续给旧 snippet。
- [x] RED：`.venv/bin/python -m pytest -q tests/test_story_rag_incremental.py tests/test_story_rag_invalidation.py`。
- [x] reconcile 只比较路径/stat metadata 与已存文档 stamp；只读取变化文件，空文档不请求 embedding。首次/显式full/300秒深度校验单独计时，文件异常记录 coverage，不将被拒绝路径或不存在根标为空的成功库。
- [x] DocumentService 在成功文件动作后标对应项目 dirty，失败不反转作者保存；外部/低层路径由同一 reconcile 兜底。provider callback 只在 author-triggered retrieval/refresh 执行，保存 spy 的网络次数必须为零。
- [x] changed doc 先标 dirty，stage 完成后 CAS 替换；配置变化创建新 generation，旧空间不可查询；file hash/revision 已变化则丢弃迟到批次。超 inline cap 给 refresh_required，不全库阻塞或静默截断。
- [x] GREEN 并运行 `tests/test_story_context_connection_scope.py`，记录 warm正文读取次数、变更文件 embed batch 数量与错误/coverage状态。

**Exit:** 暖查询未读取所有正文/向量；常见外部改动立即识别；失效与保存不调用远端；更新期间没有旧 snippet/新原文拼接。

### SV06：显式整库刷新、预算与原子任务发布

**Files:** Create `backend/story_rag_index_jobs.py`、`tests/test_story_rag_index_jobs.py`；Modify `backend/story_job_worker.py` 的任务分发、`backend/http/routers/context.py`；Create `tests/test_story_rag_index_api.py`；必要时 Modify `tests/test_job_late_result.py`。

**Interfaces:** §3.5 状态/刷新 API、`story.rag_index.refresh` job，复用现有 jobs run/get/cancel/retry；index publication + jobs.finish 共用同一 store 事务。

- [x] 写服务/HTTP测试：状态 GET 不创建表/项目、零 Provider；同 request_id replay 无重复 embedding，不同 payload 409；同项目多 refresh 请求绑定同活动 job；请求超 4 KiB 和无效 mode 明确拒绝。
- [x] 写 barrier 竞态：embedding期间改模型/源文/删除项目/取消/租约过期、publication 与 finish 之间失败、客户端响应丢失后核对；原 active pointer和author row不受失败污染。分别注入 provider-unavailable、timeout、invalid-output 与已发送但无法确认的请求，验证 explicit failed/outcome_unknown 和无自动 retry。
- [x] RED：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_story_rag_index_jobs.py tests/test_story_rag_index_api.py tests/test_job_late_result.py`。
- [x] 在 StoryJobWorker claim 后、创建 ModelRequest/provider.generate 前按明确 task 分发；仅委托 index job handler，不让新任务进入主模型输出协议，也不复制 jobs claim/finish/取消逻辑。同步更新 worker 的职责说明，明确派生缓存可更新、作者正文/正典仍由既有作者提交流程控制。
- [x] 使用每批≤16 chunk 的 stage/heartbeat，返回有界 counts/progress；外部正文不得塞 job input/events/result。完整源 manifest校验通过才允许在 §3.5 事务发布与 finish；CAS/lease失败回滚，不在错误处理里再次强行完成。
- [x] 接 HTTP route 预算 owner、read-only status 和 refresh enqueue；result/errors 无 key/endpoint/原文/绝对路径。remote full 操作只发送作者此次明确刷新的项目范围，单次查询 inline 只发送本次允许来源。
- [x] GREEN 后跑 `tests/test_ai_jobs_rag.py tests/test_agent_admission.py tests/test_story_context_connection_scope.py`，证明原 narrative jobs/共享容量与事务纪律不退化。更新 DEV；未知请求的恢复用旧 job 核对而非新 request_id。

**Exit:** 无第二调度器/模型循环；取消和过期 lease 不可发布；任务成功与 active pointer同事务；状态读取无模型副作用。

### SV07：现有检索设置中的状态、刷新与核对

**Files:** Modify `frontend/src/services/retrieval.ts`、`frontend/src/features/settings/SettingsPage.tsx`、`frontend/src/features/settings/SettingsPage.test.tsx`；Create `frontend/src/services/retrieval-index.test.ts`、`frontend/browser-tests/retrieval-index.spec.ts`。

**Interfaces:** typed IndexStatus/refresh返回；刷新成功enqueue后调用现有 job run API，读取/取消/重试均使用原 job_id/project_id。来自 SV06 的 unknown/failed和indexphase保持分别表达。

- [x] 写 Vitest：打开检索组只 GET 状态，不 POST/调用模型；显示 acceleration/fallback/dirty/missing/refreshing；作者点击刷新才 enqueue/run；响应丢失先读原 job，unknown 不自动 retry；切项目后旧响应不能写新项目。
- [x] RED：`npm --prefix frontend test -- --run src/features/settings/SettingsPage.test.tsx src/services/retrieval-index.test.ts`。
- [x] services 使用既有 withProject/send 边界解析字段，严格拒绝缺 project/job身份的伪成功。任务id与请求generation绑定；重试按既有 jobs 状态规则，仅可靠 failed/canceled 等可用，不将 unknown 作为失败。
- [x] 现有检索组显示产品状态及刷新/取消/核对；默认刷新changed，作者选择“完整重建”时用 mode full。保留当前向量/重排设置，无 SQL 参数、扩展路径或新左栏入口。JSON异常/网络失败留可核对状态，不能显示索引就绪。
- [x] GREEN + `npm --prefix frontend run typecheck` + `npm --prefix frontend run build`；临时 vault browser覆盖项目切换、取消、网络回执丢失、基础安装回退。测试fixture只用stub embedding，文案不声称真实语义质量。

**Exit:** 刷新是作者动作；页面读取不调用模型；任何异步绑定项目/job；unknown能核对。

### SV08：备份、恢复、项目删除与 native 安装矩阵

**Files:** Modify `backend/story_backup.py`、`backend/project_service.py`、`.github/workflows/quality.yml`、`README.md`；Modify `tests/test_backup_restore_gates.py`、`tests/test_project_deletion_gates.py`、`tests/test_installation_settings_lifecycle.py`、`tests/test_release_paths.py`；Create `tests/test_story_rag_installation.py`。

**Interfaces:** 四张普通派生表记入既有 BACKUP_EXCLUSIONS（缓存不参加正典行数对账）；是否快照携带索引不改变作者备份合同。恢复 root/config/版本检查失效；删除清理所有 generation/tokens/stage及任务关联。

- [x] 写临时库跨项目备份字节与行检查，索引正文也是项目数据，不能以派生为由带出其他项目；新四表均经既有 `_scope_snapshot` 普通 connection 范围清理。含不同根/缺表/legacy/坏BLOB的恢复不得标ready。
- [x] 写删除竞态：项目已删除后延迟job拒绝发布、不重建project/heads；另项目同名notes、索引与安装级settings/key不受影响；backup/import无native正常读取。
- [x] RED：`PYTHONPATH=tests .venv/bin/python -m pytest -q -p vaultguard tests/test_backup_restore_gates.py tests/test_project_deletion_gates.py tests/test_installation_settings_lifecycle.py tests/test_story_rag_installation.py`。
- [x] 项目删除/恢复委托索引owner，不另写一套清理SQL到 facade；新表均有project_id，核实既有表发现/删除顺序。root/manifest不可核实的索引先missing/dirty，再经作者操作重建；不要求模型才能恢复作者书稿。
- [x] 基础 wheel安装 + 强制python：打开/备份/恢复/手工蓝图与queryfallback；native extra wheel安装：真实native距离计算及缺包/禁止加载时回退。Linux x86_64、Windows x86_64、macOS ARM64是首批实跑目标；macOS x86_64/Linux ARM64仅有wheel不等于已验收，环境缺失明确记名。
- [x] CI 基础job不新增必装native，另加有extra的矩阵；真实native测试未执行/skip必须使native gate失败。测平台版本与extensionloading，不靠mock标签证明加载。`docker compose config --quiet`，Docker本轮不强制改安装策略。
- [x] GREEN + bootstrap gate `tests/test_backend_bootstrap.py` + release paths；记录已通过/环境阻塞平台与安装命令，不运行真实 Provider。

**Exit:** 无native可恢复/创作；索引也严格项目隔离；删除不会被迟到任务复活；native平台证明与基础fallback证明分开。

### SV09：生产路径性能、全量回归与交接

**Files:** Modify `scripts/sqlite_vec_retrieval_gate.py`、`tests/test_sqlite_vec_retrieval_gate.py`；Create `docs/implementation/sqlite-vec-evaluation/production-gate.json`、`docs/implementation/sqlite-vec-acceptance.md`、`docs/implementation/sqlite-vec-handoff.md`；Modify `docs/DEVELOPMENT.md`、本计划与入口索引；必要时 Modify 已有 `scripts/sqlite_vec_benefit_probe.py`，不将其替代生产gate。

**Interfaces:** 临时合成vault在native/fallback两种policy跑真正 ensure/retrieve/context 路径；记录源/脚本digest、维度/片段数/notes数、冷暖/网络条件与各阶段成本。报告净化，不存绝对路径/key/作者正文。

- [x] 扩展 SV00 仪器，用项目3.12执行；沿用 baseline fixture 1k/5k/20k × 384/768 和相同片段/文档布局，补中文本地资格、远端接口stub、排除最高分、长章、多项目与源修改。扩展 `tests/test_sqlite_vec_retrieval_gate.py`，验证篡改backend标签不能通过nativegate。基线的 seed/采样/硬件条件不可核实时，记录同条件比较未完成，不能事后用新实现冒充旧基线。
- [x] RED 后实现gate，warm每场景至少30次、至少3次预热；cold首次建索引/深度对账单列，不把embedding delay=0称远端实测。分别计 metadata、正文读取、embedding、dense、snippet、hybrid/rerank/context总耗时及状态/trace。
- [ ] **拟定新验收预算**：native dense warm p95，5k×384≤50 ms、20k×768≤150 ms；同机同fixture当前基线与native相较，5k以上dense中位数至少快5倍。暖查询无未改全文读取、无完整vectorfetch，单文件更新只embed其变化片段，普通保存embedding次数为0。这些是计划目标，不是现有通过结论；受硬件影响时先核实原因、记录预算未通过，不能靠修改fixture/删结果换绿。
- [x] 采集普通表整个索引（含text/doc/tokens）空间，不能继续只报向量列76%缩小；采集全库备份/恢复及单文件写入成本。若tokens/维护成本抵消收益，保留数据并回到相关owner修正，不自动升级vec0/换数据库。
- [ ] 运行 `.venv/bin/python scripts/sqlite_vec_retrieval_gate.py --mode gate --baseline docs/implementation/sqlite-vec-evaluation/product-baseline.json --out /tmp/storyide-sqlite-vec-gate/raw.json`（仪器创建父目录，原始报告留临时目录）；形成无机器路径/令牌的 `docs/implementation/sqlite-vec-evaluation/production-gate.json`，不向受既有 sweep 管理的 `fixtures/` 加额外样本。无native/预算失败/identity泄露退出非0；性能报告缺数据不判pass。
- [x] 全量后端 `.venv/bin/python -m pytest -q`，含启动/TestClient的组合独立vaultguard；前端 `npm --prefix frontend test`、`npm --prefix frontend run typecheck`、`npm --prefix frontend run build`、`npm --prefix frontend run test:browser`。失败按SV00/B14最新名称与原因比较，不沿用旧99/19、不要skip缺陷换绿。
- [x] `.venv/bin/python scripts/docs_anchor_check.py`、`git diff --check`、基础/native安装矩阵与docker config逐项核对；无法运行记录精确错误，不写验收通过。无Tauri/Rust gate，无真实Provider canary。
- [x] handoff列SV00–SV09实际结果、RED/GREEN命令、Schema/HTTP/回退合同、各平台、性能报告、失败集合、未验证语义质量、legacy清理与WIP/提交状态。全部本范围退出条件满足才勾完整完成。

> SV09及性能跟进实测（2026-10-05）：原门绝对预算**仍未通过**，5k×384 p95 **70.3ms** /≤50、20k×768 **234.8ms** /≤150；exit1、`gate-failed`、violations=2。相对SV00中位数目标与暖读/重嵌、正确性5/5保持。扫描复用与一次计分已实施，契约未改；无收益SQL/index实验不采用。预算失败时对应两项保持未勾选，不改fixture/样本/资格换绿。完整证据见[验收](../../implementation/sqlite-vec-acceptance.md)、[交接](../../implementation/sqlite-vec-handoff.md)、[性能跟进](../../implementation/sqlite-vec-perf-gap.md)。

**Exit:** 真实产品路径满足新目标、确定性范围/来源/取消安全成立，基础与native分发证据完整；语义模型质量仍明确未宣称。

## 5. 回退与变更控制

- native有问题先 `STORYIDE_RAG_BACKEND=python`，继续使用同一普通BLOB表/空间/来源资格；状态显示基础模式。不要恢复JSON全扫描、删author数据或把unknown任务再跑一遍。
- index损坏/未知root/config：停用对应generation，保留author数据，显式changed/full重建；无法取得模型时保留词法/关系和手工蓝图，错误不隐藏。
- 索引读写与输出资格回退有独立测试；native失败后不能绕过token或allowed_paths过滤。
- 新增语义模型、vec0/ANN、二进制量化、索引数据库拆分、多片段结果或自动远端后台刷新都须另立范围/排期，不夹带进SV09。
- 本轮排的是实施队列，没有创建定时任务/自动唤醒，不承诺到D1自动改代码或调用模型。执行会话按作者实际实施指令与当前授权推进；不重复为已授权的可逆实现请求许可。

## 6. 执行提示词

> 请在蓝图B14已验收交接后按SV00–SV09顺序实施。先重读AGENTS/RTK/最新DEV和WIP，核实项目3.12解释器与canonical helper；只使用普通BLOB表和sqlite-vec 0.1.9 scalar，可选extra与Python回退。每任务做可观测行为RED/GREEN，保留本地CJK共同词元、项目/来源前置资格与直接冻结必需蓝图；索引空间身份、文件增量、显式job与发布/finish同事务不可省略。普通保存/页面读取不调用远端模型，未知先核对，租约过期/取消/删除后不发布。补基础/native安装、备份恢复/删除与真实产品路径性能门，不把合成内核速度称生成质量/端到端验收。实际结果写DEV、本计划只按真实退出条件勾选；保留同期WIP，未经相应授权不写live vault、跑真实Provider或推送。
