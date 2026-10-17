"""任何 `ArtifactStore` 实现都要通过的契约判据（C4 原文落点共用）。

包把 store 的规矩写得很死（`yanxu_harness/context/artifacts.py#ArtifactStore`）：**不可变**、
**内容寻址**、**绝不只存前缀**、**绝不覆盖/淘汰** —— 因为一个被写进运行记录的引用必须一直读得回来。
C4 的原文落点（A/B/C，见 `docs/implementation/standalone-harness-adoption-c4-decision.md`）现在还没拍，
所以这组判据先立在这里：作者拍定之后，实现只要插进 `assert_artifact_store_contract(工厂)` 就能被同一
套判据量一遍，不用重新论证「什么算合格」。

两条自我约束：

* 判据只依赖包的协议与 `read_artifact` 的行为，不依赖某个实现的内部表结构；
* **判据本身必须能失败** —— 下面的 `BROKEN_STORES` 用五种坏实现证明它抓得住
  （只存前缀、发完引用却读不回来、淘汰旧的、拿路径当 id、同 id 覆盖）。这组是反例守卫，
  没有它，一个"永远通过"的空判据也能被误当成"实现合格"。
"""

from __future__ import annotations

from typing import Any, Callable

from yanxu_harness.context.artifacts import ArtifactStore, read_artifact

StoreFactory = Callable[[], ArtifactStore]

#: 一段够长的多字节文本：跨实现内部分块边界时最容易露出的问题是"只存了前缀"。
LONG_TEXT = "砚叙故事台 · 这一段要完整地读回来。" * 400
LONG_BYTES = LONG_TEXT.encode("utf-8")


def assert_artifact_store_contract(
    make_store: StoreFactory, *, make_isolated: StoreFactory | None = None
) -> None:
    """按包的协议量一遍这个 store；任何一条不成立就抛 `AssertionError`。

    `make_isolated` 是「另一个**作用域**的 store」（另一个项目/会话）。持久化的 store 用同一份库，
    所以 `make_store()` 再来一次**应该**读得到（那是内容寻址的正确行为，不是泄漏）；只有换成另一个
    作用域才必须读不到。`InMemoryArtifactStore` 这类每实例独立的实现可以不给，默认用 `make_store()`。
    """

    store = make_store()

    # 1. 往返：字节完全一致（
    ref = store.put(LONG_BYTES, media_type="text/plain", source_call_id="call-1", source_tool_name="read_file")
    assert str(ref.artifact_id).startswith("sha256:"), (
        f"引用必须是内容 id（sha256:…），拿到 {ref.artifact_id!r}"
    )
    stored = store.get(ref.artifact_id)
    assert stored is not None, "刚 put 的内容立刻就读不回来"
    assert stored == LONG_BYTES, (
        f"读回来的字节和写进去的不一致（写入 {len(LONG_BYTES)} 字节，读回 {len(stored)} 字节）—— "
        "最常见的原因是只存了前缀"
    )
    assert read_artifact(store, ref.artifact_id) == LONG_TEXT, "包的 read_artifact 读不回原文"
    assert store.holds(ref.artifact_id) is True, "存着却 holds=False"

    # 2. 内容寻址：同内容两次 put 是同一个引用（否则同一个原文会在记录里变成几个 id）。
    again = store.put(LONG_BYTES)
    assert again.artifact_id == ref.artifact_id, (
        "同样内容的两次 put 给了不同 id：这就不叫内容寻址了，"
        "同一个原文会在运行记录里变成几个互不相认的引用"
    )

    # 3. 不可变：写第二份不同内容，不影响第一份。
    other_ref = store.put("另一段完全不同的内容。".encode("utf-8"))
    assert other_ref.artifact_id != ref.artifact_id, "不同内容拿到了同一个 id"
    after_second_put = store.get(ref.artifact_id)
    assert after_second_put is not None, "第二次 put 之后先前那份原文读不到了（被淘汰）"
    assert after_second_put == LONG_BYTES, "第二次 put 把先前的原文改掉了（覆盖）"

    # 4. holds 与 get 一致（两个方向）。
    assert store.holds(other_ref.artifact_id) is True
    unknown = "sha256:" + "0" * 64
    assert store.get(unknown) is None, "没写过的 id 居然读出了内容"
    assert store.holds(unknown) is False, "没写过的 id 居然 holds=True"

    # 5. 只认自己发过的引用：换一个**作用域**（另一个项目/会话），先前那个 id 必须读不到
    #    （原文落点的隔离就建立在这个事实之上：跨项目读不到不需要额外判断）。
    isolated = (make_isolated or make_store)()
    if isolated.get(ref.artifact_id) is not None:
        raise AssertionError(
            "另一个 store 实例能读到这一份内容：那『跨项目读不到』就不成立了，"
            "必须靠额外判断兜底 —— 这不是这个协议允许的形状"
        )

    # 6. durability 必须能回答（值可以是 volatile，但不能是「问不出来」）。
    durability = store.durability
    assert durability is not None, "store 回答不出 durability，包就没法判断能不能发 durable 引用"
    assert getattr(durability, "value", str(durability)).strip() != "", "durability 是空值"

    # 7. 二进制/多字节边界：空内容与单字节也不能被实现悄悄吞掉。
    empty_ref = store.put(b"")
    assert store.get(empty_ref.artifact_id) == b"", "空内容读回来不是空的"
    one = store.put(b"\x00")
    assert store.get(one.artifact_id) == b"\x00", "单字节内容读回来不一致"


def _factory(cls: Any, **kwargs: Any) -> StoreFactory:
    return lambda: cls(**kwargs)


class _TruncatingStore:
    """只存前 64 字节。"""

    durability = type("D", (), {"value": "durable"})()

    def __init__(self) -> None:
        self._content: dict[str, bytes] = {}

    def put(self, content: bytes, **_kwargs: Any) -> Any:
        import hashlib

        digest = hashlib.sha256(content).hexdigest()
        self._content[f"sha256:{digest}"] = content[:64]
        return _ref(f"sha256:{digest}", content)

    def get(self, artifact_id: str) -> bytes | None:
        return self._content.get(artifact_id)

    def holds(self, artifact_id: str) -> bool:
        return artifact_id in self._content


class _DishonestStore:
    """发引用，但内容不落地。"""

    durability = type("D", (), {"value": "durable"})()

    def put(self, content: bytes, **_kwargs: Any) -> Any:
        import hashlib

        return _ref(f"sha256:{hashlib.sha256(content).hexdigest()}", content)

    def get(self, _artifact_id: str) -> bytes | None:
        return None

    def holds(self, _artifact_id: str) -> bool:
        return False


class _EvictingStore:
    """只留最后一份（有界缓存的常见错法）。"""

    durability = type("D", (), {"value": "volatile"})()

    def __init__(self) -> None:
        self._content: dict[str, bytes] = {}
        self._last: str | None = None

    def put(self, content: bytes, **_kwargs: Any) -> Any:
        import hashlib

        artifact_id = f"sha256:{hashlib.sha256(content).hexdigest()}"
        if self._last is not None:
            self._content.pop(self._last, None)
        self._content[artifact_id] = content
        self._last = artifact_id
        return _ref(artifact_id, content)

    def get(self, artifact_id: str) -> bytes | None:
        return self._content.get(artifact_id)

    def holds(self, artifact_id: str) -> bool:
        return artifact_id in self._content


class _ConstantIdStore:
    """所有内容发同一个 id（拿会话 id 之类的非内容值当 key 的典型错法）。"""

    durability = type("D", (), {"value": "durable"})()

    def __init__(self) -> None:
        self._content: dict[str, bytes] = {}

    def put(self, content: bytes, **_kwargs: Any) -> Any:
        artifact_id = "sha256:" + "a" * 64
        self._content[artifact_id] = content
        return _ref(artifact_id, content)

    def get(self, artifact_id: str) -> bytes | None:
        return self._content.get(artifact_id)

    def holds(self, artifact_id: str) -> bool:
        return artifact_id in self._content


#: 坏实现 —— 判据必须每一种都能抓到（`test_artifact_store_contract.py` 逐条断言）。
#:
#: 「拿路径当 id」不在这张表里，而且**不可能在表里**：包的 `ArtifactRef.__post_init__` 自己就拒绝
#: 非内容 id（"a path or a host-supplied handle"），所以那件事在协议层就发生不了，判据不必重复。
BROKEN_STORES: dict[str, tuple[StoreFactory, str]] = {
    "只存前缀": (_factory(_TruncatingStore), "只存了前缀"),
    "发引用不落地": (_factory(_DishonestStore), "立刻就读不回来"),
    "淘汰旧的": (_factory(_EvictingStore), "被淘汰"),
    "所有内容同一个 id": (_factory(_ConstantIdStore), "不同内容拿到了同一个 id"),
}


def _ref(artifact_id: str, content: bytes) -> Any:
    """造一个和包同形状的引用（坏实现也要能返回引用，才谈得上"发完读不回来"）。"""

    from yanxu_harness.context.artifacts import ArtifactRef

    text = content.decode("utf-8", errors="replace")
    return ArtifactRef(
        artifact_id=artifact_id,
        byte_length=len(content),
        char_length=len(text),
        media_type="text/plain",
        source_call_id="",
        source_tool_name="",
    )
