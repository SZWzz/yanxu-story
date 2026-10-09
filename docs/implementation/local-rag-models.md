# 本地高级检索模型

StoryIDE 保留标准库实现的内置向量与重排，并额外提供两种可选的 Qwen3 INT4 模型。权重不会随安装包发送，也不会在首次启动时自动下载；作者在“设置 → 向量 / 重排 → 本地高级”中分别点击“下载模型”后，StoryIDE 才会下载对应文件。

| 检索阶段 | 内置选项 | 本地高级选项 | 下载大小 |
| --- | --- | --- | ---: |
| 向量 | `storyide-local-hash-384`（384 维特征哈希） | Qwen3 Embedding 0.6B，GGUF Q4_K_M | 394,704,832 字节（约 377 MiB） |
| 重排 | `storyide-local-reranker-v1`（词项重叠规则） | Qwen3 Reranker 0.6B，GGUF Q4_K_M | 394,705,248 字节（约 377 MiB） |

## 固定模型文件

StoryIDE 从社区转换仓库下载 GGUF Q4_K_M 文件。文件按 Hugging Face 仓库 revision 固定，并在安装前验证 SHA-256；下载使用 HTTPS、保存于当前 vault 的 `.storyide/models/qwen3-q4_k_m/`，中断后可以续传。服务启动前还会验证一次文件哈希。

| 模型 | 仓库与固定 revision | 文件 | SHA-256 |
| --- | --- | --- | --- |
| Embedding | [`Mungert/Qwen3-Embedding-0.6B-GGUF`](https://huggingface.co/Mungert/Qwen3-Embedding-0.6B-GGUF/tree/48ccc6bc9fd9edd966b973ea8b588f59c1f1904a) · `48ccc6bc9fd9edd966b973ea8b588f59c1f1904a` | `Qwen3-Embedding-0.6B-q4_k_m.gguf` | `c608745221a03d45ee7328aab5ae180ef5db54c9a47eda43ef05f73156ba824b` |
| Reranker | [`Mungert/Qwen3-Reranker-0.6B-GGUF`](https://huggingface.co/Mungert/Qwen3-Reranker-0.6B-GGUF/tree/041387f8ed7ead711b9496b153b682c5b2f5d158) · `041387f8ed7ead711b9496b153b682c5b2f5d158` | `Qwen3-Reranker-0.6B-q4_k_m.gguf` | `66867f47323e058f9dbfe24a13268859a84d9e9a8bb89ad0789c7c52131267e2` |

Qwen 原始模型卡：[Embedding 0.6B](https://huggingface.co/Qwen/Qwen3-Embedding-0.6B) · [Reranker 0.6B](https://huggingface.co/Qwen/Qwen3-Reranker-0.6B)。两个上游模型均为 Apache-2.0；量化文件的仓库元数据也标注 Apache-2.0。StoryIDE 分发 llama.cpp 时附带其 MIT 许可证文本。

## 随正式 Docker 镜像提供的运行时

正式 Docker 镜像从 [ggml-org/llama.cpp](https://github.com/ggml-org/llama.cpp) 构建 CPU 推理服务，固定在 commit `3d65c90d04d337e88f2b1f7f0061f40a5324e662`。模型服务器只监听回环地址，不开放给局域网或浏览器直接访问：

- Embedding：`127.0.0.1:8080`，OpenAI-compatible `/v1/embeddings`，1024 维。
- Reranker：`127.0.0.1:8000`，llama.cpp `/rerank`。
- 只有对应权重已下载且选择了“本地高级”来源后，StoryIDE 才会在首次使用时启动该模型服务。服务跟随 StoryIDE 生命周期关闭。

Docker Compose 把 vault 挂载到 `/data`，模型文件因此保存在命名卷内；重建或更新镜像不会重新下载或覆盖这些文件。切回内置/远程来源也不会删掉作者已下载的模型。

在仓库源码模式运行时，需在 `PATH` 中安装 `llama-server`，或设置 `STORYIDE_LLAMA_SERVER` 为其可执行文件路径。缺少运行时仍可下载权重，但设置页会说明本地服务不可用；不会显示成模型已可推理。

## 设置页行为

- 向量与重排是两项独立设置，各有“默认 / 本地 / API”三态选择器（分别对应 `builtin-local`、`local-qwen3`、`openai-compatible`），各自配置 API Key；两组选项组合出全部九种来源组合。
- “内置”和“本地高级”只代表对应这一项在本机处理，不会关闭另一项的远程调用。远程向量会接收文稿分段和查询文本；远程重排会接收候选标题与片段。
- 向量 API 不可用时，稠密检索报告不可用，词法/图谱结果仍可进入重排；重排 API 不可用时，保留融合排序结果并报告回退，不会关闭向量检索。
- “默认 / 本地 / API”是每项检索功能的互斥来源，向量与重排独立选择。选“默认”时使用原有本机算法，不需要启动模型进程；选“本地”时才显示对应 Qwen3 模型操作区，按状态依次提供下载、启动或停止；选“API”时显示远程连接配置。离开“本地”时若 Qwen3 仍在运行，会留下精简状态与停止入口。手动停止后，下次在本地来源中实际使用仍会按需重启。
- 下载中的文件保留在 `.part` 文件中；再次点击可从已有字节续传。完整下载需通过固定 SHA-256 校验后才会原子安装。
- 切换向量模型或服务端点会影响索引指纹；使用新向量前，仍需在“检索”设置中手动刷新索引。
