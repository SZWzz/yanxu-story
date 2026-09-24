"""电池跑者自己：它有没有在「根本没法证明」的时候真的不开工。

`--check-anchors` 早就存在，但**用它的那句话写在 AGENTS.md 里**，而散文拦不住我 ——
第五十一次我就直接跑了全量：两条锚点被同一轮重构顶烂，变异一条都没施加，
电池照旧报「存活」，可那一趟照样花掉八分钟逐条改写 35 个被盯文件。
所以这一格把「先体检」变成跑者的前置判据：坏一条就非零退出，而且发生在快照之前 ——
一个字节都不许写。这些用例钉的是「拒绝」这个动作本身，不是它印出来的字。
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

REPO = Path(__file__).resolve().parents[1]
_spec = importlib.util.spec_from_file_location("p02_mutation_proof_guard",
                                               REPO / "scripts/p02_mutation_proof.py")
BATTERY = importlib.util.module_from_spec(_spec)
assert _spec and _spec.loader
sys.modules["p02_mutation_proof_guard"] = BATTERY
_spec.loader.exec_module(BATTERY)


def _entry(tmp_path: Path, tag: str, *, anchor_present: bool,
           target: str = "tests/x.py::test_a") -> tuple[str, Path, str, str, str]:
    doc = tmp_path / f"{tag}.py"
    doc.write_text("target line\n", encoding="utf-8")
    old = "target line" if anchor_present else "这一行不在了"
    return (f"{tag} 假条目", doc, old, f"{old}  # 变异", target)


@pytest.fixture(autouse=True)
def _isolated(monkeypatch, tmp_path):
    """把电池接在临时文件上：`subprocess` 整个换掉，真实 pytest 一次都不许被拉起来。"""
    real_snapshot = BATTERY.snapshot

    def refusing_snapshot(paths):
        raise AssertionError("体检没过就不许快照、更不许改生产文件")

    monkeypatch.setattr(BATTERY, "MUTATIONS", [], raising=True)
    monkeypatch.setattr(BATTERY, "snapshot", refusing_snapshot)
    monkeypatch.setattr(BATTERY, "subprocess", SimpleNamespace(run=lambda *a, **k: None))
    yield SimpleNamespace(real_snapshot=real_snapshot, monkeypatch=monkeypatch)


def _wire(monkeypatch, mutations, collected_nodes):
    def run(_cmd, **_kwargs):
        return SimpleNamespace(returncode=0, stdout="\n".join(collected_nodes) + "\n")

    monkeypatch.setattr(BATTERY, "MUTATIONS", mutations)
    monkeypatch.setattr(BATTERY, "subprocess", SimpleNamespace(run=run))


def test_a_full_run_refuses_before_writing_a_single_file(monkeypatch, tmp_path, capsys):
    good = _entry(tmp_path, "G1", anchor_present=True)
    bad = _entry(tmp_path, "B1", anchor_present=False)
    _wire(monkeypatch, [good, bad], {good[4], bad[4]})
    monkeypatch.setattr(sys, "argv", ["p02_mutation_proof.py"])
    # `snapshot` 被换成一个会抛异常的版本：返回 2 本身就证明拒绝发生在改文件之前。
    assert BATTERY.main() == 2, "锚点坏了还开工 = 全量白跑一趟并改写生产文件"
    assert "B1" in capsys.readouterr().out, "拒绝时必须点名是哪一条，否则我还得自己找"
    assert bad[1].read_text(encoding="utf-8") == "target line\n", "被拒绝的那一趟不许留下任何改动"


def test_the_read_only_preflight_exits_nonzero_and_counts(monkeypatch, tmp_path, capsys):
    """报「有问题」不够：几条坏、坏在哪，是决定这一轮要不要开工的数；退出码是决定 CI 拦不拦的数。"""
    b1 = _entry(tmp_path, "B1", anchor_present=False)
    b2 = _entry(tmp_path, "B2", anchor_present=False)
    _wire(monkeypatch, [b1, b2], {b1[4], b2[4]})  # 节点名收得起来，坏的只有锚点
    monkeypatch.setattr(sys, "argv", ["p02_mutation_proof.py", "--check-anchors"])
    assert BATTERY.main() == 1, "体检报了 BROKEN 却退出 0，那它在 CI 里等于没有"
    assert "有问题 2 条" in capsys.readouterr().out


def test_a_named_run_is_not_blocked_by_a_broken_anchor_elsewhere(monkeypatch, tmp_path):
    """`restrict` 那一格：点名重跑只看被点的那几条，否则别处的烂锚点会挡住这次针对性验证。"""
    good = _entry(tmp_path, "G1", anchor_present=True)
    bad = _entry(tmp_path, "B1", anchor_present=False)
    _wire(monkeypatch, [good, bad], {good[4], bad[4]})
    assert BATTERY.check_anchors() == 1
    assert BATTERY.check_anchors({"G1"}) == 0, "只跑 G1 时 B1 的烂锚点不该把这一趟拦下"
    assert BATTERY.check_anchors({"B1"}) == 1, "点名的就是坏的那条，必须拦"


def test_a_stale_target_node_name_is_refused_too(monkeypatch, tmp_path):
    """锚点在、用例没了 —— 跑起来就是「没有测试被选中」，同样不能被当成守卫无效。"""
    entry = _entry(tmp_path, "G1", anchor_present=True, target="tests/x.py::test_gone")
    _wire(monkeypatch, [entry], {"tests/x.py::test_something_else"})
    assert BATTERY.check_anchors() == 1, "目标节点收不起来的条目等于没跑，前置体检里就得报出来"


def test_restoring_a_file_also_restores_its_timestamp(monkeypatch, tmp_path, _isolated, capsys):
    """还原字节却不还原 mtime，会造出一个假的「这个文件刚被改过」信号。

    本轮我拿 `find backend -newermt …` 问「自那趟安静窗口之后运行时代码动过没有」，
    电池把 35 个生产文件的 mtime 全刷成了「刚刚」，于是答案对**每个**碰过的文件都是「动过」——
    而内容一个字节都没变（`sha256` 自证为真）。`.pyc` 的失效判据同样是「秒级 mtime + 大小」，
    同一个坑的另一副面孔（MX20 那一族）。所以还原必须连时间戳一起还原。

    头一版这条是**空的**，被 MX94 当场抓出来：我给 `subprocess.run` 的桩返回的是
    `1 passed in 0.01s`，里面没有 `::`，于是前置体检把「目标节点收不起来」算成坏一条、
    `main()` 在快照之前就退出 2 —— 文件从头到尾没被碰过，mtime 自然「没变」，测试白过。
    现在两件事都补上了：桩要印出被收集的节点名（体检真过），并且必须看见 M1 跑到判定那一步
    （下面断言 `存活 1`，它同时是「这条测试没有空转」的证明）。
    """
    doc = tmp_path / "mod.py"
    doc.write_text("target line\n", encoding="utf-8")
    entry = ("M1 假条目", doc, "target line", "target line  # 变异", "tests/x.py::test_a")
    monkeypatch.setattr(BATTERY, "MUTATIONS", [entry])
    monkeypatch.setattr(BATTERY, "snapshot", _isolated.real_snapshot)  # 这一条要真快照、真还原

    def run(cmd, **_kwargs):
        if "--collect-only" in cmd:
            # 体检是把每一行整条当节点名的，多写一个字都会让它认不出这个节点。
            return SimpleNamespace(returncode=0, stdout=f"{entry[4]}\n")
        return SimpleNamespace(returncode=0, stdout="1 passed in 0.01s\n")

    monkeypatch.setattr(BATTERY, "subprocess", SimpleNamespace(run=run))
    monkeypatch.setattr(sys, "argv", ["p02_mutation_proof.py", "M1"])
    before = doc.stat().st_mtime_ns
    BATTERY.main()
    out = capsys.readouterr().out
    assert "存活 1" in out, f"M1 没跑到判定那一步，这条断言就是空转：{out[:200]}"
    assert doc.read_text(encoding="utf-8") == "target line\n"
    assert doc.stat().st_mtime_ns == before, (
        f"mtime 从 {before} 变成 {doc.stat().st_mtime_ns}：还原之后文件看起来像被改过")


def test_a_mutation_run_never_reads_stale_bytecode(monkeypatch, tmp_path, _isolated):
    """子进程必须看到**改过的那份源码**，不是缓存的字节码 —— 这条钉的是那三行接线本身。

    CPython 判 `.pyc` 是否有效用的是「秒级 mtime + 文件大小」，而等长改名是移植代码里最常见的
    动作：接线一断，一个**真的被杀死**的变异就会被报成「守卫无效」，人会去删掉正确的守卫
    （0.6.0 P02 那轮就这么被骗过一次，记忆里第 20 条）。审计（第五十三次）查出这三行
    以前一条变异都没有 —— 现在 MX97 拆环境、MX98 不删旧 .pyc，两条各死一次。
    """
    doc = tmp_path / "mod.py"
    doc.write_text("target line\n", encoding="utf-8")
    cache = tmp_path / "__pycache__"
    cache.mkdir()
    stale = cache / "mod.cpython-312.pyc"
    stale.write_bytes(b"not-really-bytecode")
    entry = ("M1 假条目", doc, "target line", "target line  # 变异", "tests/x.py::test_a")
    seen: dict[str, object] = {}

    def run(_cmd, **kwargs):
        env = kwargs.get("env") or {}
        if "--collect-only" not in " ".join(kwargs and _cmd or []):
            seen["env"] = dict(env)
            seen["stale_gone"] = not stale.exists()
            return SimpleNamespace(returncode=0, stdout="1 passed in 0.01s\n")
        return SimpleNamespace(returncode=0, stdout=f"{entry[4]}\n")

    monkeypatch.setattr(BATTERY, "MUTATIONS", [entry])
    monkeypatch.setattr(BATTERY, "snapshot", _isolated.real_snapshot)
    # 必须先把这两个变量从**继承来的环境**里抹掉再测。原因很反直觉但很实在：
    # 电池改的是磁盘上的自己，而正在跑的那个父进程用的是内存里的旧代码 ——
    # 它会给子进程塞进 `PYTHONDONTWRITEBYTECODE=1`，于是变异体在子进程里**看到的还是接线好的环境**，
    # MX97 头一版就这么活着（父进程替它把证据造好了）。抹掉继承值之后，断言问的才是
    # 「电池有没有显式设上」，而不是「这一趟碰巧从上面继承到了什么」。
    monkeypatch.delenv("PYTHONDONTWRITEBYTECODE", raising=False)
    monkeypatch.delenv("PYTHONPYCACHEPREFIX", raising=False)
    monkeypatch.setattr(BATTERY, "subprocess", SimpleNamespace(run=run))
    monkeypatch.setattr(sys, "argv", ["p02_mutation_proof.py", "M1"])
    BATTERY.main()

    env = seen.get("env") or {}
    assert env.get("PYTHONDONTWRITEBYTECODE") == "1", f"子进程还会往源码旁边写字节码：{env}"
    assert env.get("PYTHONPYCACHEPREFIX"), f"缓存没被引到临时目录：{env}"
    assert seen.get("stale_gone") is True, "目标模块那份旧 .pyc 还在，等长改名会被判成「缓存有效」"
