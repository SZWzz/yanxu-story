"""冻结的上游参考 digest 表：**离线**校验的唯一权威。

为什么单独一个模块、而不是把 digest 只写在 `docs/reference/pi-0.86.1/MANIFEST.md` 里：
那份清单和被校验的样本住在**同一棵树**（`docs/reference/pi-0.86.1/`），
改一份样本再顺手改清单，两边一起变，任何自证都会跟着变绿。
所以 pin 放在 `scripts/`，样本放在 `docs/reference/` —— 它们只能各改一次、各看一眼。

这里的 digest 不是「随手记的当前值」：它们由
`git -C <pi checkout> show c7cdb460aa8a0cebef3446c4166729b8a0d97ead:<path>` 逐文件交叉核对过
（2026-10-15，11/11 一致）。核对完成后，**本表就是离线权威**：此后校验不再需要
pi checkout、上游网络或 Node。

改了任何样本就必须同时改这里；`tests/test_reference_integrity.py` 会把「两者不一致」判成红。
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Mapping

#: 采样时固定的上游 commit。`@earendil-works/pi-agent-core` 0.86.1。
UPSTREAM_COMMIT = "c7cdb460aa8a0cebef3446c4166729b8a0d97ead"

#: 相对 `docs/reference/pi-0.86.1/` 的路径 → sha256。
PINNED_SHA256: Mapping[str, str] = {
    "LICENSE": "0457f5bcec3b3b211605dfb5d1a49042fd638f3686a410fe099c24a25af13c48",
    "upstream/packages/agent/src/agent-loop.ts": "2f4e228055729f684e01349813a6ab903b0f646f6320d5f892ef77303561b82e",
    "upstream/packages/agent/src/agent.ts": "a586b3b5488ce3018a89dcd30350689942e72cd9fe1cc2a3d8bb1360e355476c",
    "upstream/packages/agent/src/stream-fn.ts": "1f9dee101a5ce1052558458d9ce47e53e05187224e879217899059a80d90bc45",
    "upstream/packages/agent/src/types.ts": "b39a716944e8eee79562354e0c1a6a96dd5fb364078084cc6903fbcd61ed3d5a",
    "upstream/packages/agent/test/agent-loop.test.ts": "47cdde0c9b42b99baed7d2d8aeca2409b9465b1155b3b060b59ae20535cf9f53",
    "upstream/packages/agent/test/agent.test.ts": "c749bae5d7d9787b9f64009c065210c51622ad04dfd941388fee6b668c5b29f4",
    "upstream/packages/ai/src/utils/event-stream.ts": "147084657f76665ff7d6c8dcd6eb0745149e3aaee3e7b9c272b315a1b5679386",
    "upstream/packages/ai/src/utils/text.ts": "d37c1825855c7fc71669a545b5b266810242c1c7e58d57228c0c143f29c1c544",
    "upstream/packages/ai/src/utils/transcript.ts": "cad0c126cdfadc1b4f430cc5a95b1c9285ecd1ee9957642d7773b1357bbc9ac5",
    "upstream/packages/ai/src/utils/validation.ts": "460786b57dead200e411b9afec916a5049c96ebcff4da082096456ac06d44fb7",
}

#: 11 个文件的字节合计。单独钉住是因为「文件级 digest 全对、总数却变了」意味着多了一个文件。
PINNED_TOTAL_BYTES = 167141

#: 校验时不算样本的文件（清单自己会随样本一起改，不是证据）。
_NOT_EVIDENCE = {"MANIFEST.md"}


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def verify_offline(root: Path) -> list[str]:
    """把 ``root`` 下的样本与 :data:`PINNED_SHA256` 逐个比对，返回问题清单。

    纯读本地文件：不调用 git、不访问网络、不需要 pi checkout。
    """
    problems: list[str] = []
    total = 0
    for relative, expected in sorted(PINNED_SHA256.items()):
        path = root / relative
        if not path.is_file():
            problems.append(f"{relative}: 缺失")
            continue
        data = path.read_bytes()
        total += len(data)
        actual = sha256(data)
        if actual != expected:
            problems.append(f"{relative}: SHA 不符 ({actual[:12]}… ≠ {expected[:12]}…)")

    found = {
        path.relative_to(root).as_posix()
        for path in root.rglob("*")
        if path.is_file() and path.name not in _NOT_EVIDENCE
    }
    unexpected = sorted(found - set(PINNED_SHA256))
    if unexpected:
        problems.append("未登记的样本文件: " + ", ".join(unexpected))

    if total != PINNED_TOTAL_BYTES:
        problems.append(f"样本字节合计 {total} ≠ 冻结值 {PINNED_TOTAL_BYTES}")
    return problems
