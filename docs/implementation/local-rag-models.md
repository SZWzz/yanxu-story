# 本地高级检索模型

StoryIDE 保留现有的标准库实现，并增加可选的本地 Qwen3 推理服务：

| 检索阶段 | 内置选项 | 本地高级选项 | 默认本机地址 |
| --- | --- | --- | --- |
| 向量 | `storyide-local-hash-384`（384 维特征哈希） | `Qwen/Qwen3-Embedding-0.6B`（1024 维） | `http://127.0.0.1:8080/v1` |
| 重排 | `storyide-local-reranker-v1`（词项重叠规则） | `Qwen/Qwen3-Reranker-0.6B` | `http://127.0.0.1:8000` |

高级选项只接入模型服务，不把模型权重或推理框架打进 StoryIDE。首次启动服务时需要下载权重；模型和服务的许可、硬件及依赖由服务端项目管理。Qwen3 两个 0.6B 模型卡标注 Apache-2.0；Embedding 模型为 1024 维、支持 100 多种语言。[Embedding 模型卡](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) · [Reranker 模型卡](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B)

## 向量服务

StoryIDE 调用 OpenAI-compatible `POST /v1/embeddings`，请求带有固定模型名和 `input` 文本数组。设置页默认填 `http://127.0.0.1:8080/v1`，服务应返回 `data[].embedding`。

Apple Silicon 可用 Text Embeddings Inference（TEI）的 Metal 本地服务：

```bash
brew install text-embeddings-inference
text-embeddings-router --model-id Qwen/Qwen3-Embedding-0.6B --hostname 127.0.0.1 --port 8080
```

TEI 官方文档列出了 Qwen3 Embedding 支持和 Apple Silicon/Metal 启动方式；其 OpenAI-compatible Embedding 路由为 `/v1/embeddings`。[TEI 项目与本地安装说明](https://github.com/huggingface/text-embeddings-inference) · [TEI OpenAI-compatible Embedding API](https://huggingface.github.io/text-embeddings-inference/#/Text%20Embeddings%20Inference/openai_embed)

## 重排服务

StoryIDE 调用 `POST /rerank`，请求中的 `documents` 是文本数组；响应需要包含 `results[].index` 与 `results[].relevance_score`（或 `score`）。设置页默认地址是 `http://127.0.0.1:8000`。

vLLM 官方示例支持 Qwen3 Reranker。原始模型需要 sequence-classification 覆写和 Qwen3 专用 chat template；在安装好的 vLLM 源码目录中启动：

```bash
vllm serve Qwen/Qwen3-Reranker-0.6B \
  --runner pooling \
  --host 127.0.0.1 \
  --port 8000 \
  --hf_overrides '{"architectures":["Qwen3ForSequenceClassification"],"classifier_from_token":["no","yes"],"is_original_qwen3_reranker":true}' \
  --chat-template examples/pooling/score/template/qwen3_reranker.jinja
```

模型和 template 参数必须与所安装的 vLLM 版本兼容；vLLM 官方示例给出了上述 Qwen3 覆写、`/rerank` 请求格式及专用模板。[Qwen3 Reranker 在线示例](https://docs.vllm.ai/en/stable/examples/pooling/score/) · [vLLM 本地服务参数](https://docs.vllm.ai/en/stable/configuration/serve_args/)

## StoryIDE 中的行为

- “内置”不需要模型服务，不联网，也不需要 API Key；这是原有实现，仍可随时切回。
- “本地高级”固定选择对应的 Qwen3 模型，只填写本机服务地址和超时。地址只允许 `localhost` 或回环 IP；本地请求不附加远程 API Key，也不跟随重定向。
- “远程”继续使用已有 OpenAI-compatible 配置和 API Key。远程与本地配置的请求适配彼此独立。
- 本地服务地址保存后状态仍为“已配置，未验证”；只有实际检索/索引请求才能确认服务可用。服务不可用时保留失败状态；重排按现有策略显式退回融合顺序。
- 改变向量模型或地址会改变索引指纹，让向量索引变为待刷新。到“检索”设置中手动刷新索引后才会使用新模型生成的向量；切换内置/高级模型不会删除笔记或旧索引记录。
- 向量与重排可独立选择。只开启向量或只开启重排也有效；不需要同时启动两个服务。
