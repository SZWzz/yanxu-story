"""`ArtifactStore` 契约判据自己：它对合格实现放行，对五种坏实现**必须**拦住。

C4 的原文落点还没拍（A/B/C），所以先把"什么算合格"钉住。这一格的另一半同样重要：
判据如果永远通过，它就不是判据 —— 所以每一种坏实现都要被抓到，且报错文本要指向真正的问题
（"只存了前缀""读不回来""被覆盖""不是内容 id"）。
"""

from __future__ import annotations

import pytest
from yanxu_harness.context.artifacts import InMemoryArtifactStore

from artifact_store_contract import (  # noqa: E402 - 与同目录 wire_fixture 的用法一致
    BROKEN_STORES,
    assert_artifact_store_contract,
)


def test_the_package_in_memory_store_passes_the_contract() -> None:
    """先证判据是可满足的：它会放过一个真实现（否则我们会把实现逼向不可能的形状）。"""

    assert_artifact_store_contract(lambda: InMemoryArtifactStore(max_bytes=64 * 1024 * 1024))


@pytest.mark.parametrize("label", sorted(BROKEN_STORES))
def test_each_broken_store_is_rejected(label: str) -> None:
    make_store, expected_fragment = BROKEN_STORES[label]
    with pytest.raises(AssertionError) as failure:
        assert_artifact_store_contract(make_store)
    assert expected_fragment in str(failure.value), (
        f"坏实现「{label}」被拦住了，但报错没指向真正的问题（期望含「{expected_fragment}」）："
        f"{failure.value}"
    )


def test_a_path_shaped_reference_cannot_even_be_constructed() -> None:
    """「拿路径当 id」不用判据来抓：包的引用类型自己就拒绝。

    记下来是因为这条决定了模型的攻击面 —— 台词里出现的路径**没法**变成一个引用，
    所以"把一个路径喂给读取工具"在构造引用那一步就断了。
    """

    from yanxu_harness.context.artifacts import ArtifactRef
    from yanxu_harness.errors import ContractError

    with pytest.raises(ContractError) as refusal:
        ArtifactRef(artifact_id="/tmp/a.md", byte_length=1, char_length=1, media_type="text/plain")
    assert "content id" in str(refusal.value)


def test_a_store_that_shares_content_across_instances_is_rejected() -> None:
    """跨实例共享内容 = 跨项目能读到：这条必须被抓住（隔离不靠额外判断）。"""

    shared: dict[str, bytes] = {}

    class _SharedStore:
        durability = type("D", (), {"value": "durable"})()

        def put(self, content: bytes, **_kwargs: object) -> object:
            import hashlib

            from artifact_store_contract import _ref

            artifact_id = f"sha256:{hashlib.sha256(content).hexdigest()}"
            shared[artifact_id] = content
            return _ref(artifact_id, content)

        def get(self, artifact_id: str) -> bytes | None:
            return shared.get(artifact_id)

        def holds(self, artifact_id: str) -> bool:
            return artifact_id in shared

    with pytest.raises(AssertionError) as failure:
        assert_artifact_store_contract(_SharedStore)
    assert "另一个 store 实例能读到" in str(failure.value)
