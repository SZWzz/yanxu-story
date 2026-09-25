"""可提交清理版夹具（`docs/implementation/fixtures-for-commit/`）的完整性守卫。

作者对 #68 的追问（要点）：**"哈希不符但自带的 `original_sha256` 与 generator 都对"不是可信
证明**，要确认到底有没有**独立钉住的清理版哈希**或**确定性变换校验**，并且要有一个**有意义的
反例**：篡改清理版里的业务数据、留着 `_provenance` 不动，测试必须失败。

三道守卫各管各的问题：

1. **本文件下面那张表**：清理版每一个文件的 sha256，钉在 `tests/` 里，**不在被核的那棵树里**。
   这是唯一一道外部锚 —— 样本目录里的 `MANIFEST.json` 和各文件的 `_provenance` 都能与样本一起
   被改，它们只证明"自相一致"，不证明"没被动过"。
2. `scripts/prepare_commit_fixtures.py --check`：从**原件**重跑变换并逐字节比对 —— 确定性校验。
   原件不进版本库，所以这一道只在有原件的树上跑得动（下面那条用例写成显式 skip，不假装通过）。
3. `... --verify-pinned`：清理版与 `MANIFEST.json` 对账（不需要原件）。

第 1 道是本轮补的缺口：此前只有 2，而 3 当时还不存在（manifest 只记原件哈希，**没有**清理版
自己的哈希）。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from child_process import run_python_child

REPO = Path(__file__).resolve().parents[1]
CLEANED = REPO / "docs/implementation/fixtures-for-commit"
ORIGINALS = REPO / "docs/implementation/fixtures"

_SPEC = importlib.util.spec_from_file_location(
    "prepare_commit_fixtures", REPO / "scripts/prepare_commit_fixtures.py")
FIX = importlib.util.module_from_spec(_SPEC)
assert _SPEC and _SPEC.loader
sys.modules["prepare_commit_fixtures"] = FIX
_SPEC.loader.exec_module(FIX)

# 每个清理版文件的 sha256。**改样本就必须同时改这张表**，两笔改动落在同一个 diff 里，评审看得见；
# 不改进守卫就动不了任何一个字节（反例见 test_tampering_business_data_...）。
# 重新生成：`.venv/bin/python scripts/prepare_commit_fixtures.py` 之后跑
# `PYTHONDONTWRITEBYTECODE=1 .venv/bin/python -m pytest -q tests/test_commit_fixture_integrity.py`，
# 不符那条用例会把"实际值"印出来，照抄即可。
# `MANIFEST.json` 自己不进这张表：它是清单，由 `verify_cleaned_tree` 按内容核（每个文件都有条目、
# 条目与实际字节对得上），把它一起钉会变成自指。
PINNED_CLEANED_SHA256 = {
    "p01-history/_manifest.json": "1a00fabc46038bf5ab8b39a2c67d9fbaf2dbe4f9bdf36c821023b170e10ee591",
    "p01-history/collect_p01_history.py": "4f95b0cc87ea37ff64d17f468d67472982e646ce7d671effe43351d51e6ef187",
    "p01-history/probe_delta_events.py": "d59342b9e47113c9b8c9e6ae62007d4d175d7570543fd9006654e2a918ad4941",
    "p01-history/scenario-approval-pending.json": "229346699e408d107094257d42bceac3fcdd5af9cccb492f4d9848ff3349608a",
    "p01-history/scenario-interaction-expired.json": "4005a3305cbdf49e9e211e9f29d68eb53ed0e91820761c068344e53b454b64ee",
    "p01-history/scenario-plain-answer.json": "379d699e5b22053634637bb2b0e66e1656caedae9622d051dbad8a3133fe5f49",
    "p01-history/scenario-provider-wire-approval.json": "bbeec4ecb2fcf713d6e2df7cf6d397f650999a1d0516bb95c3d38b52b9639023",
    "p01-history/scenario-question-pending.json": "d09a15c51c2a69dc76ffb42eb79a9adea6cc5e7aee322a4f174a5b34f693bf71",
    "p01-history/scenario-rejected-interaction.json": "46e1f4215f668ccc6f1bb2d0a70eb90e04a15196d63833a7dc8992e5a14656d5",
    "p01-perf/20260922-013021-requirements-venv.json": "1ae97f4e6c7aab8cbb22fb621ed5435378a4ecad3936de8d8aef8cc9060d4df9",
    "p01-perf/20260922-013041-project-venv.json": "199209b1f7c1e2f687ca440976a96220c961d967f1c9341f995e4ab35900c0f7",
    "p01-perf/20260922-022034-p02-check.json": "b69da1d38b9c5a8b3bed71ced8b8a8206bae91269a35b533e1ae6bcdc105950b",
    "p01-perf/20260922-174227-p10-core.json": "c2f13827a517f091620d9571c32a2c53f14e33a928bdfe150d724b3ab248c0f8",
    "p01-perf/20260922-182034-p10-core-final.json": "65c601ff21afb732d5c66d05d0d1f5e8a2412b1a20b448045a59f869966bc113",
    "p01-perf/p06-ab-core-event-offsets.json": "016e6a4f89dcd91203489beb7aac7fdc44d4d6d400cb30e451e4c26911c137e9",
    "p01-perf/p06-ab-core-handover-quiet.json": "6d0efb5a45b049ccea56801dbb2ee80c1a986d319edd317354777128aa5d24ce",
    "p01-perf/p06-ab-core-handover-quiet2.json": "c0ae37c5c5ce2d3be1e7c6ddf32c823417b577b5c7337917165704db80d925ce",
    "p01-perf/p06-ab-core-handover-quiet3.json": "9cd0d0e579fb4dbf352f6c1352126497af19cbc89b0f218d7d14faeaeb2b12db",
    "p01-perf/p06-ab-core-handover-stageonly.json": "e4f5da094d5f47ae35ee03038d3a5cc02e31d5f5c5d794c6a4affe2f4c99727f",
    "p01-perf/p06-ab-core-handover.json": "8a4437e1ee95670561945fd3ba6d260752ad1defdf57f216bce5fa89e5b1586f",
    "p01-perf/p06-ab-core-handover2-quiet2.json": "f94f2f6b553079417579caf954a1ba201ad17fabf23f83027e6cf475cde4b118",
    "p01-perf/p06-ab-core-handover6.json": "4053f2cc1da4892fc8e0be3326e0a481db532257a16d2d76356fcf2890ac7d33",
    "p01-perf/p06-ab-core-load37.json": "6958478859e0c922bade6c0cd3cb0c41a7dcdd79187639a224bc1a6892bd76f2",
    "p01-perf/p06-ab-core-nodelay-quiet.json": "0085ac2b0571c7a5938cd69ea4d59281fa452e1862cdb5f76bc0219bcbd77efd",
    "p01-perf/p06-ab-core-nohandover-quiet2.json": "15d4823d5fcd2c0bd91ca7be5c7cf986259305bf510ef04344ef1a04e13e5c68",
    "p01-perf/p06-ab-core-nohandover-quiet3.json": "35daec4e5edc1b4fb45ba7872c45edafea60c155dd102c65fede2da7729eea3f",
    "p01-perf/p06-ab-core-quiet.json": "e3453b2d21a463241fa42f04fb593ec4f251cb9997085bb9b90164a33cb80b2f",
    "p01-perf/p06-ab-core-split.json": "2cde5745a9cb05ac2bb77971e8666842fa84071f14c1a5fcdcd4ac6af25caf75",
    "p01-perf/p06-ab-pre10-load37.json": "c739946cd822cbbb980e97070a41f098df9aaced1ab92e77ef3007d1371ed0a5",
    "p01-perf/p06-ab-pre10-quiet.json": "c9f77f5355058fbc3b30dcedeceaed3be773d49b49d84bbb73acafac27d46add",
    "p01-perf/p06-core-deltas0-before-delta-fix.json": "479a9982583a0b93393aa12a350885f0b9ed31a0586f287476cae95044c09744",
    "p01-perf/p06-core-handover-n104-load19.json": "ec8ac8b972f1f174fbf3963d79fe08dca675753809ca03e3944f5675feac5aa1",
    "p01-perf/p06-core-handover-n104-quiet-repro-b.json": "0a6ef22e0758cd1bafbfb0aa98174f4982bcdd6296cf4a8b10aa03923e397856",
    "p01-perf/p06-core-handover-n104-recheck-20260922.json": "a87734c4ec6f9f0c51c1a9c743ed4617cb7f1faee10aa65f35944f7fafdcb5ee",
    "p01-perf/p06-core-postfix-load222.json": "9c01de265579bb3c773d30059a2992e2ad1d3b3ac4b1b09ccd57f8023c9f253a",
    "p01-perf/p06-core-slowprovider.json": "1c0115ce26fae2c82f065c2e2a00b296d4b67ec98f73a8770ce3df2b8073a144",
    "p01-perf/p06-guard-smoke.json": "35e48a5a55767aaae9f805e6a657494992fe7d5360ad50200b337d1f326f96e7",
    "p01-perf/p06-nodisconnect-probe.json": "1dd4b095f189bc0c8cb0d3fe3ff5fe5939710845e8ef64199d5ad2a9a339e15d",
    "p01-perf/p06-quiet-gate-pass-smoke.json": "37288218ad04aef5fd8e39dca8eb6ec20b24290e91da1805e572010160ddfa4d",
    "p01-perf/p06-quiet-gate-smoke.json": "0017dd83b475109751e079b06f51259872d62f0faf899aa1bebe49bb0cb74620",
    "p01-perf/p06-r57-windowA-budget-n104.json": "780c5c6a472e5a80e52c016906f41531f95baf83dcb1c79bfc894753732c2fce",
    "p01-perf/p06-r57-windowB-delivery-n104.json": "7aeac2af078be01d5f767fcfd60e6eff2400f91035a6add17ebb79d9f0e4ab43",
    "p01-perf/p06-r57-windowB2-delivery-repro-n104.json": "08505a4b2c5e4e080f2924e0fe118f98a89570d1e40223592cbfe009673caec9",
    "p01-perf/p06-r57-windowC-delivery-repro-n104.json": "7e56a2d28729a796d34c91b13e9c762a45ad3c6f4b356c62db619b7219b54812",
    "p01-perf/p06-raw-reader-probe.json": "1f7c4ec25d23ad231cf8c66596963236a7f25c0c1ec152065a222f3181cd7a99",
    "p01-perf/p06-stream-baseline-venv.json": "cd01a5f7dc2b84296540caab766b3648b4ebdc53f93dd335aa8db7ed22dfd306",
    "p01-perf/p06-stream-baseline.json": "856d0af6a694d3faa19d38bcdf89170c609f21837a35e65c974e909ca882309c",
    "p01-perf/p10-install-start.json": "c1c8d731cb50f40600ae7520d4060cc2ddfc386b509a57d612d06d73ad27a731",
}


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _pin_problems(root: Path, pinned: dict[str, str]) -> list[str]:
    """按那张钉版表核一棵树：内容改了、文件少了、多出来没钉的文件，都算问题。"""
    problems: list[str] = []
    for rel, want in sorted(pinned.items()):
        target = root / rel
        if not target.is_file():
            problems.append(f"{rel}：钉过，树里却没有")
            continue
        got = _sha256(target)
        if got != want:
            problems.append(f"{rel}：字节变了（实际 {got}，钉的 {want}）")
    unpinned = sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                      if p.is_file() and p.name != "MANIFEST.json"
                      and p.relative_to(root).as_posix() not in pinned)
    problems.extend(f"{rel}：树里多出来的文件，没钉版" for rel in unpinned)
    return problems


def test_every_cleaned_fixture_is_pinned_by_this_guard():
    """清理版每一个文件都得被这张表钉住 —— 表漏一个，那个文件就等于没有外部锚。"""
    on_disk = sorted(p.relative_to(CLEANED).as_posix() for p in CLEANED.rglob("*")
                     if p.is_file() and p.name != "MANIFEST.json")
    assert PINNED_CLEANED_SHA256, "钉子表是空的：这条用例就成了自己骗自己"
    assert set(on_disk) == set(PINNED_CLEANED_SHA256), (
        f"树里 {len(on_disk)} 个文件 / 表里 {len(PINNED_CLEANED_SHA256)} 个。"
        f"只在树里：{sorted(set(on_disk) - set(PINNED_CLEANED_SHA256))[:5]}；"
        f"只在表里：{sorted(set(PINNED_CLEANED_SHA256) - set(on_disk))[:5]}")
    assert _pin_problems(CLEANED, PINNED_CLEANED_SHA256) == []


def test_the_pinned_bytes_arrive_as_lf_on_every_platform():
    """钉子记的是仓库里的 blob（LF）。Git for Windows 的 system 配置带 `core.autocrlf=true`，
    检出时会把 LF 翻成 CRLF —— 那时本机 48 个文件**全部**报"字节变了"，一条真缺陷都读不出来。
    `.gitattributes` 里 `docs/implementation/fixtures-for-commit/** eol=lf` 关掉这条转换；
    这一条是它还生效的证据，也是下次有人手改那行时唯一的哨兵。"""
    crlf = [path.relative_to(CLEANED).as_posix() for path in sorted(CLEANED.rglob("*"))
            if path.is_file() and b"\r\n" in path.read_bytes()]
    assert crlf == [], (f"这些证据文件在本机带着 CRLF，逐字节钉子必然核不过：{crlf[:5]}"
                        "（检查 .gitattributes 的 eol=lf 是否还在）")


def test_manifest_and_the_external_pin_agree():
    """manifest 记的清理版哈希要与外部钉子一致 —— 不然"改样本 + 改 manifest"就自圆其说了。"""
    entries = json.loads((CLEANED / "MANIFEST.json").read_text(encoding="utf-8"))["files"]
    assert set(entries) == set(PINNED_CLEANED_SHA256), (
        f"仅 manifest 有：{sorted(set(entries) - set(PINNED_CLEANED_SHA256))}；"
        f"仅表有：{sorted(set(PINNED_CLEANED_SHA256) - set(entries))}")
    mismatched = {rel: info.get("cleaned_sha256") for rel, info in entries.items()
                  if info.get("cleaned_sha256") != PINNED_CLEANED_SHA256[rel]}
    assert not mismatched, f"manifest 与钉子表对不上的文件：{mismatched}"


def test_cleaned_tree_passes_its_own_no_original_self_check():
    """`--verify-pinned` 那条路（不需要原件）必须也是绿的 —— 干净检出里只剩它可跑。"""
    assert FIX.verify_cleaned_tree(CLEANED) == []


def test_tampering_business_data_without_touching_provenance_is_caught(tmp_path):
    """#68 要的反例：改业务字段、`_provenance` 一个字都不动 —— 必须失败，并且点得出是哪个文件。"""
    copied = tmp_path / "fixtures-for-commit"
    shutil.copytree(CLEANED, copied)
    rel = "p01-history/scenario-approval-pending.json"
    victim = copied / rel
    original = json.loads((CLEANED / rel).read_text(encoding="utf-8"))
    data = json.loads(victim.read_text(encoding="utf-8"))
    assert data["final_status"] == "succeeded", "反例得改一个真的业务字段，不是随手造的键"
    data["final_status"] = "failed"                       # ← 业务数据被改
    victim.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    tampered = json.loads(victim.read_text(encoding="utf-8"))
    assert tampered["_provenance"] == original["_provenance"], "反例前提：_provenance 保持原样"
    problems = _pin_problems(copied, PINNED_CLEANED_SHA256)
    assert problems and all(rel in p for p in problems), problems
    # 而"自带的原件哈希 + generator 都对"这种自证，此刻仍然全绿：它不是证明
    provenance = tampered["_provenance"]
    assert provenance["generator"] == "scripts/prepare_commit_fixtures.py"
    assert provenance["original_sha256"] == original["_provenance"]["original_sha256"]


def test_in_tree_manifest_cannot_anchor_the_cleaned_bytes(tmp_path):
    """把样本和它自己的 manifest 一起改，`verify_cleaned_tree` 会放行 —— 这就是必须有外部钉子的理由。

    这条不是验收，是把上一轮那个错法（"manifest 说一致就是一致"）写成可执行的边界。
    """
    copied = tmp_path / "fixtures-for-commit"
    shutil.copytree(CLEANED, copied)
    rel = "p01-history/scenario-plain-answer.json"
    victim = copied / rel
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["final_status"] = "tampered"
    victim.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    manifest_path = copied / "MANIFEST.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"][rel]["cleaned_sha256"] = _sha256(victim)      # 清单跟着改成自洽
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    assert FIX.verify_cleaned_tree(copied) == [], "目录内自核对这种串改是瞎的（这条断言就是它的边界）"
    assert _pin_problems(copied, PINNED_CLEANED_SHA256), "外部钉子要抓到同一件事"


def _walk_strings(path: Path):
    if path.suffix != ".json":
        return
    try:
        node = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return
    stack = [node]
    while stack:
        current = stack.pop()
        if isinstance(current, dict):
            for key, value in current.items():
                if isinstance(value, str):
                    yield key, value
                if isinstance(value, (dict, list)):
                    stack.append(value)
        elif isinstance(current, list):
            stack.extend(item for item in current if isinstance(item, (dict, list)))


def test_cleaned_copies_carry_no_machine_paths_or_raw_lease_tokens():
    """脱敏真的做完了吗：清理版里不该再有本机路径，也不该再有没被映射掉的租约串。"""
    home = str(Path.home())
    offenders: list[str] = []
    for path in (p for p in CLEANED.rglob("*") if p.is_file()):
        text = path.read_text(encoding="utf-8", errors="replace")
        hits = [needle for needle in (home, "/var/folders/", "/private/var/folders/") if needle in text]
        hits.extend(f"未映射的 {key}" for key, value in _walk_strings(path)
                    if key == "lease_token" and not value.startswith("lease-"))
        if hits:
            offenders.append(f"{path.relative_to(CLEANED)}: {sorted(set(hits))[:3]}")
    assert not offenders, "清理版仍带机器痕迹：" + "；".join(offenders[:5])


def test_the_transform_is_deterministic_from_the_originals():
    """确定性变换校验：**只在原件还在的树上**跑（原件不进版本库）。

    这一道回答"清理版是不是原件确定地产出来的"，与"没被动过"不是同一件事。
    """
    if not ORIGINALS.is_dir():
        pytest.skip("原件 docs/implementation/fixtures/ 不在这棵树里：确定性校验只能在生成侧跑，"
                    "干净检出请核 PINNED_CLEANED_SHA256 与 --verify-pinned")
    for source in sorted(p for p in ORIGINALS.rglob("*") if p.is_file()):
        rel = source.relative_to(ORIGINALS).as_posix()
        target = CLEANED / rel
        assert target.is_file(), f"原件 {rel} 没有对应的清理版"
        raw = source.read_bytes()
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            assert target.read_bytes() == raw, f"{rel}：非 JSON 文件被改过"
            continue
        counters = {"lease_token": 0, "machine_path": 0}
        cleaned = FIX._clean(data, counters)
        on_disk = json.loads(target.read_text(encoding="utf-8"))
        provenance = on_disk.pop("_provenance")
        # 这里比的是解析后的对象（`--check` 比的是字节）：本条要证的是"变换重跑一遍同结果"，
        # 排版差异不该冒充成内容差异 —— 排版的账由上面那张钉子表负责。
        assert on_disk == cleaned, f"{rel}：重新变换的结果与落盘不符"
        assert provenance["original_sha256"] == hashlib.sha256(raw).hexdigest(), rel
        assert provenance["transforms"] == counters, rel


def test_history_consumers_default_to_the_committed_copy():
    """两个消费者的**默认**夹具目录必须是会进版本库的那一份。

    这条是本轮在干净导出目录里实测出来的：默认原本指向原件 `fixtures/p01-history`，
    而原件不入册 —— 于是本地全绿、clone 里 15 条 `FileNotFoundError`。指回原件只要一行，
    所以钉在这里。
    """
    forbidden = '"docs" / "implementation" / "fixtures" / "p01-history"'
    for rel in ("tests/agent_runtime/test_history_codec.py", "tests/agent_runtime/test_history_store.py"):
        source = (REPO / rel).read_text(encoding="utf-8")
        assert forbidden not in source, f"{rel} 的默认又指回未入册的原件目录"
        assert '"fixtures-for-commit" / "p01-history"' in source, f"{rel} 没写清默认可提交副本"


def test_the_provenance_fallback_rejects_a_wrong_original_digest(tmp_path):
    """`test_history_codec` 那处"哈希不符就改核 `_provenance`"的放宽，必须有边界。

    反例：一份清理版副本，`_provenance.original_sha256` 被换成另一个哈希 —— 消费者那套
    必须红。放宽只朝"证明它确实是那份原件的派生件"这一个方向开，不是"少核一遍"。
    """
    copied = tmp_path / "p01-history"
    shutil.copytree(CLEANED / "p01-history", copied)
    victim = copied / "scenario-plain-answer.json"
    data = json.loads(victim.read_text(encoding="utf-8"))
    data["_provenance"]["original_sha256"] = "0" * 64        # 声称来自另一份原件
    victim.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    done = run_python_child(["-m", "pytest", "-q", "-k", "fixture",
                             "tests/agent_runtime/test_history_codec.py"], cwd=REPO,
                             extra_env={"STORYIDE_FIXTURE_DIR": str(copied),
                                        "PYTHONDONTWRITEBYTECODE": "1"})
    assert done.returncode != 0, "provenance 被换掉还能过 —— 那处放宽就是没牙的"
    assert "original_sha256" in done.stdout, done.stdout[-800:]


def test_history_regression_reads_the_cleaned_copies_without_any_env_override():
    """脱敏不许削弱原有历史回归测试：**不设任何环境变量**，默认路径就得读到清理版并跑绿。

    作者对 item 3 的原话要点：干净检出里不许依赖临时 env 才能找到样本。
    """
    # 这一条的前提就是「不设 STORYIDE_FIXTURE_DIR」，所以在继承来的环境里显式删掉它
    done = run_python_child(["-m", "pytest", "-q",
                             "tests/agent_runtime/test_history_codec.py",
                             "tests/agent_runtime/test_history_store.py"], cwd=REPO,
                             env={k: v for k, v in os.environ.items()
                                  if k not in {"STORYIDE_FIXTURE_DIR", "PYTHONUTF8", "PYTHONIOENCODING"}})
    assert done.returncode == 0, done.stdout[-1500:] + done.stderr[-800:]
    # 场景真的被跑到，而不是"夹具目录空了 → 参数化成 0 条 → 绿色空转"
    passed = re.search(r"(\d+) passed", done.stdout)
    assert passed is not None, f"Summary 里没有通过数，等于没跑到东西：\n{done.stdout[:600]}"
    assert int(passed.group(1)) >= 40, (
        f"只跑过 {passed.group(1)} 条：清理版大概没被读到\n{done.stdout[:600]}")
