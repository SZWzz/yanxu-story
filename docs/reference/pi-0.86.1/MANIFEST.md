# pi 上游参考源码落盘清单

来源仓库：`/Volumes/etx/coding/pi`（只读）  commit：`c7cdb460aa8a0cebef3446c4166729b8a0d97ead`  包：`@earendil-works/pi-agent-core` 0.86.1

作者 2026-09-22 裁定按固定 commit 取源码对照，**不得**改用远端 HEAD（远端 HEAD 已前进，实测 `4c8eb393c73220c742e75745df210335aedc020e`）或 npm 编译产物。许可证 MIT / Copyright (c) 2025 Mario Zechner，全文与本目录同级。

本目录内容**只供阅读与对照**，不是 StoryIDE 的运行依赖，不参与构建、不被任何运行时代码 import。

| 上游路径 | 行数 | 字节 | SHA-256 |
| --- | --- | --- | --- |
| `packages/agent/src/types.ts` | 463 | 18233 | `b39a716944e8eee79562354e0c1a6a96dd5fb364078084cc6903fbcd61ed3d5a` |
| `packages/agent/src/agent.ts` | 607 | 19416 | `a586b3b5488ce3018a89dcd30350689942e72cd9fe1cc2a3d8bb1360e355476c` |
| `packages/agent/src/agent-loop.ts` | 857 | 25456 | `2f4e228055729f684e01349813a6ab903b0f646f6320d5f892ef77303561b82e` |
| `packages/agent/src/stream-fn.ts` | 20 | 683 | `1f9dee101a5ce1052558458d9ce47e53e05187224e879217899059a80d90bc45` |
| `packages/agent/test/agent.test.ts` | 987 | 29966 | `c749bae5d7d9787b9f64009c065210c51622ad04dfd941388fee6b668c5b29f4` |
| `packages/agent/test/agent-loop.test.ts` | 1635 | 48575 | `47cdde0c9b42b99baed7d2d8aeca2409b9465b1155b3b060b59ae20535cf9f53` |
| `packages/ai/src/utils/transcript.ts` | 234 | 9403 | `cad0c126cdfadc1b4f430cc5a95b1c9285ecd1ee9957642d7773b1357bbc9ac5` |
| `packages/ai/src/utils/event-stream.ts` | 110 | 2878 | `147084657f76665ff7d6c8dcd6eb0745149e3aaee3e7b9c272b315a1b5679386` |
| `packages/ai/src/utils/validation.ts` | 350 | 9902 | `460786b57dead200e411b9afec916a5049c96ebcff4da082096456ac06d44fb7` |
| `packages/ai/src/utils/text.ts` | 40 | 1560 | `d37c1825855c7fc71669a545b5b266810242c1c7e58d57228c0c143f29c1c544` |
| `LICENSE` | 21 | 1069 | `0457f5bcec3b3b211605dfb5d1a49042fd638f3686a410fe099c24a25af13c48` |

合计 11 文件 / 167141 字节。

## 再生成与校验

```bash
.venv/bin/python scripts/p01_vendor_reference.py           # 重新落盘（冲突则拒绝）
.venv/bin/python scripts/p01_vendor_reference.py --verify  # 只校验 SHA
# 单文件手工核对：
git -C /Volumes/etx/coding/pi cat-file blob c7cdb460aa8a0cebef3446c4166729b8a0d97ead:packages/ai/src/utils/transcript.ts | shasum -a 256
```

## 为什么是这些文件

- `packages/agent/src/{types,agent,agent-loop,stream-fn}.ts` 是 core 的**完整相对传递闭包**（4 文件，实测见 `scripts/p01_core_closure.py`）。
- 两份测试是 P03/P05 逐例映射的可读来源；上游未 mock pi-ai，所以测试断言的一部分语义落在这 9 个符号上。
- `packages/ai/src/utils/{transcript,event-stream,validation,text}.ts` 是 core 那 9 个运行时值符号的**值依赖闭包**（4 文件 / 23,743 字节）。
  若沿类型边展开会到 44 文件 / 549 KB（整棵 provider 树），对读语义无益，故不取。
