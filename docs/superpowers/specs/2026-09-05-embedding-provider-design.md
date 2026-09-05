# StoryOS 向量模型与 Embedding Provider 设计

日期：2026-09-05

## 决策

StoryOS 不把向量模型写死在业务代码里，定义统一的 `EmbeddingProvider`。独立 App 和 Docker 默认支持本地模型；用户明确开启云端后，使用同一接口切换到 OpenAI-compatible 向量 API。向量索引是可重建投影，不是正典事实来源。

推荐 profile：

| Profile | 模型 | 用途 |
|---|---|---|
| `local-lite`（默认） | `Qwen3-Embedding-0.6B`，可配 `Qwen3-Reranker-0.6B` | 无独立 GPU 的桌面 App、个人 Docker |
| `local-quality` | `Qwen3-Embedding-4B`，可配 `Qwen3-Reranker-4B` | 有 GPU 的高质量长篇检索 |
| `local-hybrid` | `BAAI/bge-m3`，可配 `BAAI/bge-reranker-v2-m3` | 需要 dense + sparse + multi-vector 的实验/高召回场景 |
| `cloud-cn`（默认云端） | 阿里百炼 `text-embedding-v4`，可配 `qwen3-rerank` | 中文用户的云端索引与查询 |
| `cloud-global` | OpenAI `text-embedding-3-large` | 国际网络环境或用户已有 OpenAI API 配置 |

`Qwen3-Embedding-0.6B` 官方模型卡标注 Apache-2.0，参数量 0.6B、模型文件约 1.21GB；Qwen3 Embedding 系列支持 32K 序列、可调向量维度和自定义指令，提供 0.6B/4B/8B 以及对应 reranker。它适合作为 StoryOS 的本地默认档位。[Qwen3 Embedding 官方模型说明](https://github.com/QwenLM/Qwen3-Embedding)、[0.6B 模型卡](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B)

`BAAI/bge-m3` 参数量约 569M、1024 维、最大 8192 tokens，原生支持 dense、sparse 和 multi-vector 三种检索形态；官方也建议 hybrid retrieval + reranking。它适合做混合召回 profile，但不作为 App 默认模型，以免把多向量存储和推理依赖带入每个安装包。[BGE-M3 官方说明](https://github.com/FlagOpen/FlagEmbedding/blob/master/docs/source/bge/bge_m3.rst)、[BGE-M3 模型卡](https://huggingface.co/BAAI/bge-m3)

阿里百炼 `text-embedding-v4` 是基于 Qwen3 训练的多语言文本向量模型，支持 64–2048 维自定义输出，并提供 OpenAI-compatible `/compatible-mode/v1/embeddings` 入口；北京地域文档列出的文本输入价格为每百万 tokens 0.5 元，具体价格和限流以控制台为准。[百炼模型说明](https://help.aliyun.com/zh/model-studio/text-embedding-v4)、[模型与 API 列表](https://help.aliyun.com/zh/model-studio/models)

OpenAI `text-embedding-3-large` 官方定位为其最强的英文和非英文 embedding，API 为 `/v1/embeddings`，支持 `dimensions` 参数；官方模型页当前列出的价格为每百万输入 tokens 0.13 美元。它作为云端通用 fallback，并不与本地向量混存。[OpenAI 模型页](https://developers.openai.com/api/docs/models/text-embedding-3-large)、[Embedding API 参数](https://developers.openai.com/api/reference/ruby/resources/embeddings/methods/create)

## Provider 契约

```python
class EmbeddingProvider(Protocol):
    name: str
    model: str
    dimensions: int
    max_input_tokens: int

    def embed(self, inputs: list[str], *, task: Literal["query", "document"]) -> EmbeddingBatch: ...

@dataclass(frozen=True)
class EmbeddingBatch:
    vectors: tuple[tuple[float, ...], ...]
    provider: str
    model: str
    dimensions: int
    usage: dict[str, int] | None
```

必须区分 query 和 document 的指令/前缀；Qwen3 Embedding 官方说明建议为 query 使用任务指令，且提示词应按场景定制。所有 Provider 都返回固定维度、归一化策略、模型版本、输入 hash 和 usage。

配置字段：

```json
{
  "mode": "local | cloud | auto",
  "profile": "local-lite | local-quality | local-hybrid | cloud-cn | cloud-global",
  "model": "Qwen3-Embedding-0.6B",
  "dimensions": 1024,
  "base_url": "",
  "api_key_ref": "",
  "reranker_model": ""
}
```

`auto` 只表示“本地模型已安装时优先本地，否则提示用户是否启用云端”，不能在用户未授权时上传正文。云端请求只在设置页显示脱敏状态和预计用量后执行。

## 索引兼容与迁移

`embedding_vectors` 投影至少保存 `chunk_id`、`content_sha256`、`provider`、`model`、`model_revision`、`dimensions`、`normalization` 和 `chunker_version`。任何模型、维度、分块器或归一化策略变化都会创建新的 `index_generation`，后台重建后原子切换；不同模型的向量禁止混合比较。

检索顺序固定为：结构化过滤 → 关键词/实体/图谱召回 → 向量召回 → 可选 reranker → LLM 重排/压缩。中小项目可直接在 SQLite 中做归一化向量的批量余弦计算；规模达到性能阈值后再接入可选 HNSW/FAISS 投影，不改变 Provider 或业务 API。

## 发布形态

- 独立 App：安装包默认不强制携带 1GB 以上模型，首次运行提供可选本地模型包下载；用户也可以选择仅使用云端或关闭向量检索。
- Docker：提供 `local-lite` 镜像配置和可选 GPU profile；Embedding sidecar 通过内部固定端口提供 OpenAI-compatible `/v1/embeddings`，应用只访问白名单地址。
- 没有本地模型、云端 API 或网络时，StoryOS 退化到关键词、实体、图谱和伏笔账本检索，不能把“无向量”显示成 AI 成功。

## 验收

1. 同一 profile 对同一输入产生可重放的 `model/dimensions/content_sha256` 元数据；切换 profile 后旧索引不会被误用。
2. 中文人物别名、伏笔语义改写和跨章节主题查询分别有标注案例；报告 dense、lexical、graph、reranker 各通道的召回贡献。
3. 本地 Provider 停止或模型缺失时，检索回退确定性通道；云端 Provider 错误不丢失正文、不伪造向量结果。
4. 云端模式在发送前显示范围、模型、输入 tokens 和开关状态；API Key 不写入项目数据库、日志或导出包。
