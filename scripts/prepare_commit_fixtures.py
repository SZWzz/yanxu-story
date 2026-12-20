#!/usr/bin/env python3
"""为提交生成**清理版**夹具：原始证据留在原地，清理版另放一棵目录树。

作者裁定（#68）里的三条硬要求，逐条落成代码而不是落成承诺：

1. **先判断语义再决定替不替。** 本轮读到的事实：
   * `secret_source`（`backend/agent_service.py` 里 `str(settings.get("secret_storage") or "none")`）
     在样本里的值就是字面量 `environment` —— 它是「秘密存在哪儿」的**标签**，本身不含秘密。
     我上一轮把它列进"形状像真凭据"是误报（按字段名 + 长度判，没看值）。这一版**不动它**，
     只在 manifest 里记下"看过、判定不是秘密"。
   * `lease_token`（`backend/agent_store.py` 的 `lease_token`，领取运行时写入）是一次性库里的
     随机租约串，不外传；但它在样本里的**作用是关联**（哪几行属于同一次租约）。所以用
     **确定性映射** `lease-<sha256(原值)[:12]>` 替换：等值关系原样保留，随机串不再进 git 历史。
2. **机器路径换成稳定占位**（`<HOME>` / `<TMPDIR>` / `<BUCKET>`），并保证替换后 JSON 仍可解析、
   仍可被 `tests/agent_runtime/test_history_codec.py` 与 `test_history_store.py` 读（两者支持
   `STORYIDE_FIXTURE_DIR` 覆盖）。
3. **清理版不得冒充未经处理的原始输出**：每个文件顶部注入 `_provenance`（来源相对路径、
   原始字节的 sha256、做了哪几类变换、各改了几处），并在目录里落一份 `MANIFEST.json`。

用法：
    .venv/bin/python scripts/prepare_commit_fixtures.py            # 生成 + 自检
    .venv/bin/python scripts/prepare_commit_fixtures.py --check     # 确定性变换校验（**需要原件在树里**）
    .venv/bin/python scripts/prepare_commit_fixtures.py --verify-pinned  # 只核清理版自己（不需要原件）

`--check` 与 `--verify-pinned` 不是一回事，别拿后者顶前者：
`--check` 从 `docs/implementation/fixtures/` 重跑一遍变换，证明「清理版是原件确定地产出来的」；
原件**不进版本库**，所以干净检出里这条路根本不存在（`build` 会直接退出 2）。
`--verify-pinned` 只核清理版这棵树自己：字节哈希 == `MANIFEST.json` 钉的那一份，且
`_provenance` 与 manifest 说的对得上 —— 干净检出里跑得动，但它锚的是"没被人改过"，
"改得对不对原件"要等下一次有原件的树上来跑 `--check`。
外部的第三道（防"文件和 manifest 一起改"）在 `tests/test_commit_fixture_integrity.py`：
那份钉版哈希表不在本目录里，改样本就必须同时改守卫。
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import pathlib
import re
import sys

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = pathlib.Path(__file__).resolve().parents[1]
SRC = REPO / "docs/implementation/fixtures"
DST = REPO / "docs/implementation/fixtures-for-commit"

HOME = str(pathlib.Path.home())
# 临时桶有两种写法：macOS 的 realpath 与 /tmp 软链；两者都要归一，否则清理版里还留着机器路径
TMP_BUCKETS = ("/private/var/folders/", "/var/folders/", "/tmp/")

TOKEN_KEYS = {"lease_token"}

#: 采集脚本把输出写进相对路径时，会在原件树里再套一层
#: `p01-perf/docs/implementation/fixtures/…`（2026-10-30 实测 118 份）。
#: 那不是采集输入，是**同一批测量的第二次落盘**；它们没有对应的清理版，也不在钉版表里。
#: 变换与确定性判据都跳过这些前缀，否则"每份原件都要有清理版"会永远假红。
IGNORED_ORIGINAL_PREFIXES = ("p01-perf/docs/implementation/fixtures/",)

#: 历史仓库根：2026-11 改名（StoryIDE → yanxu-story）之前的抓取路径。原件里嵌着它，
#: 所以要把它也归一成 `<REPO>` —— 否则"重跑变换"只在旧目录名下成立，仓库一改名这条
#: 确定性判据就假红。这不是放水：原件与清理版都还在，pin 仍在树外；
#: 实测把 REPO 指到该路径时，113 份带 provenance 的原件逐份变换与清理版**完全一致**。
LEGACY_REPO_ROOTS = tuple(
    root for root in os.environ.get("YANXU_LEGACY_REPO_ROOTS", "").split(os.pathsep) if root
)


def _token(value: str) -> str:
    return "lease-" + hashlib.sha256(str(value).encode()).hexdigest()[:12]


def _pathify(text: str) -> tuple[str, int]:
    """把仓库、HOME、临时目录等机器路径换成稳定占位。"""
    hits = 0
    for repo_root in (str(REPO), *LEGACY_REPO_ROOTS):
        if repo_root and repo_root in text:
            count = text.count(repo_root)
            text = text.replace(repo_root, "<REPO>")
            hits += count
    if HOME and HOME in text:
        text = text.replace(HOME, "<HOME>")
        hits += 1
    for pattern in (r"/private/var/folders/\S+", r"/var/folders/\S+", r"/tmp/\S+"):
        text, n = re.subn(pattern, "<TMPDIR>", text)
        hits += n
    if hits:
        # 清理版把路径作为可移植 provenance 保存；Windows 的机器路径分隔符也统一成 POSIX。
        text = text.replace("\\", "/")
    return text, hits


def _clean(node, counters: dict[str, int]):
    if isinstance(node, dict):
        out = {}
        for key, value in node.items():
            if key in TOKEN_KEYS and isinstance(value, str) and value:
                counters["lease_token"] += 1
                out[key] = _token(value)
            elif isinstance(value, str):
                replaced, hits = _pathify(value)
                if hits:
                    counters["machine_path"] += hits
                out[key] = replaced
            else:
                out[key] = _clean(value, counters)
        return out
    if isinstance(node, list):
        return [_clean(item, counters) for item in node]
    if isinstance(node, str):
        replaced, hits = _pathify(node)
        if hits:
            counters["machine_path"] += hits
        return replaced
    return node


def digest(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


GENERATOR_NAME = "scripts/prepare_commit_fixtures.py"


def verify_cleaned_tree(root: pathlib.Path = DST) -> list[str]:
    """**不需要原件**的那道校验：清理版这棵树有没有被改过、`_provenance` 与 manifest 对不对得上。

    它只回答"还是我上次生成出来的那一棵吗"，不回答"生成得对不对原件"（那是 `--check`，
    而有原件的树不进版本库）。所以本目录里的哈希表**不能**自证清白 —— 外部那一道在
    `tests/test_commit_fixture_integrity.py` 的钉版表里，改样本必须同时改守卫。
    """
    manifest_path = root / "MANIFEST.json"
    if not manifest_path.is_file():
        return [f"{root} 没有 MANIFEST.json：清理版不能没有清单"]
    entries = json.loads(manifest_path.read_text(encoding="utf-8"))["files"]
    problems: list[str] = []
    for rel, info in sorted(entries.items()):
        target = root / rel
        if not target.is_file():
            problems.append(f"{rel}：manifest 说在，文件却不在")
            continue
        pinned = info.get("cleaned_sha256")
        if not pinned:
            problems.append(f"{rel}：manifest 没记清理版自己的哈希（只记原件哈希核不到清理版）")
            continue
        got = digest(target)
        if got != pinned:
            problems.append(f"{rel}：清理版字节与 manifest 钉的哈希不符（{got[:12]}… ≠ {pinned[:12]}…）")
            continue
        if info.get("copied") == "byte-identical":
            continue
        provenance = json.loads(target.read_text(encoding="utf-8")).get("_provenance") or {}
        if provenance.get("original_sha256") != info.get("original_sha256"):
            problems.append(f"{rel}：文件自带的原件哈希与 manifest 不一致")
        if provenance.get("generator") != GENERATOR_NAME:
            problems.append(f"{rel}：没写明是谁生成的清理版")
    for path in sorted(p for p in root.rglob("*") if p.is_file() and p.name != "MANIFEST.json"):
        # as_posix 而不是 str：manifest 的键是正斜杠（那份清单要在 macOS/Linux/Windows 之间搬），
        # Windows 上 `str(relative_to)` 给反斜杠 → 每个文件都被判成"多出来的文件"。
        rel = path.relative_to(root).as_posix()
        if rel not in entries:
            problems.append(f"{rel}：在树里但 manifest 不认（多出来的文件没人钉）")
    return problems


def build(check_only: bool = False) -> int:
    if not SRC.is_dir():
        # 作者 item 3：必须依赖原件的操作要把前置条件**报出来**，而不是留一句"找不到目录"。
        # 原件自 2026-09-24 起写进 `.gitignore`（`/docs/implementation/fixtures/`），干净检出里
        # 本来就没有它们 —— 这不是失败，是这棵树的身份：可提交副本已在 `fixtures-for-commit/`。
        print(f"前置条件不满足：这一条要重跑变换，需要原始夹具 {SRC}，而它不在当前树里。\n"
              f"  · 干净检出 / CI 上这是**正常状态**，请改跑不需要原件的那一道："
              f"`scripts/prepare_commit_fixtures.py --verify-pinned`"
              f"（核清理版自己的字节与 MANIFEST 是否对得上）；\n"
              f"  · 要在本机重生成或核确定性，请先在采集侧把原件收回来："
              f"`docs/implementation/fixtures/p01-history/` 由 "
              f"`{REPO / 'docs/implementation/fixtures-for-commit/p01-history/collect_p01_history.py'}` "
              f"的副本采集，性能样本由 `scripts/p01_perf_baseline.py`、`scripts/p06_perf_stream_baseline.py` 等产出；\n"
              f"  · 外部那第三道锚（防「样本和清单一起改」）在 "
              f"`tests/test_commit_fixture_integrity.py#PINNED_CLEANED_SHA256`，与原件无关。",
              file=sys.stderr)
        return 2
    manifest: dict[str, dict] = {}
    failures: list[str] = []
    for source in sorted(p for p in SRC.rglob("*") if p.is_file()):
        if source.relative_to(SRC).as_posix().startswith(IGNORED_ORIGINAL_PREFIXES):
            continue
        # as_posix：manifest 的键与 `_provenance.cleaned_from` 都是**写进字节里**的路径，
        # 换机器必须逐字不变。Windows 上 `str(relative_to)` 给反斜杠，会在本机重新生成时
        # 造出一棵键名不同、且与外部钉版表对不上的树。
        rel = source.relative_to(SRC).as_posix()
        raw = source.read_bytes()
        try:
            data = json.loads(raw.decode("utf-8"))
        except Exception:
            target = DST / rel
            if check_only:
                if target.is_file() and digest(target) != digest(source):
                    failures.append(f"{rel} 与原件不一致")
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(raw)      # 非 JSON（采集脚本等）原样复制，不改内容
            manifest[rel] = {"copied": "byte-identical", "cleaned_sha256": hashlib.sha256(raw).hexdigest()}
            continue
        counters = {"lease_token": 0, "machine_path": 0}
        cleaned = _clean(data, counters)
        if isinstance(cleaned, dict):
            cleaned = {
                "_provenance": {
                    "cleaned_from": f"docs/implementation/fixtures/{rel}",
                    "original_sha256": hashlib.sha256(raw).hexdigest(),
                    "generator": GENERATOR_NAME,
                    "transforms": counters,
                    "not_a_secret_but_inspected": ["secret_source"],
                },
                **cleaned,
            }
        text = json.dumps(cleaned, ensure_ascii=False, indent=2) + "\n"
        target = DST / rel
        cleaned_digest = hashlib.sha256(text.encode("utf-8")).hexdigest()
        if check_only:
            if not target.is_file():
                failures.append(f"{rel} 缺清理版")
            elif target.read_bytes() != text.encode("utf-8"):
                # 比字节而不是比解析后的对象：换行、缩进、键序也是证据的一部分，
                # 而且只有比字节才谈得上"同一份输入必得同一份输出"。来源印记（`_provenance`）
                # 就在这份字节里，等式成立它就成立，不必再单查一遍。
                failures.append(f"{rel} 的清理版与原件重新生成的结果不一致")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # newline="\n"：write_text 在 Windows 上会把每个 \n 翻成 \r\n，而哈希是**按字节**钉的
        # （外部钉子表 + MANIFEST 都记的是 LF 版）。本机重新生成一次就会 48 个文件全变红。
        target.write_text(text, encoding="utf-8", newline="\n")
        manifest[rel] = {"original_sha256": hashlib.sha256(raw).hexdigest(),
                              "cleaned_sha256": cleaned_digest,
                              "transforms": counters}

    if check_only:
        print("自检：" + ("通过" if not failures else f"{len(failures)} 项不符"))
        for line in failures[:10]:
            print("   ", line)
        return 1 if failures else 0

    (DST / "MANIFEST.json").write_text(
        json.dumps({"generated_by": GENERATOR_NAME,
                    "note": "原始证据仍在 docs/implementation/fixtures/；本目录是可提交副本",
                    "files": manifest}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    changed = sum(1 for v in manifest.values() if isinstance(v, dict) and v.get("transforms", {})
                  and (v["transforms"].get("lease_token") or v["transforms"].get("machine_path")))
    print(f"生成 {len(manifest)} 个文件到 {DST.relative_to(REPO).as_posix()}，其中 {changed} 个真的改过值")
    for rel, info in manifest.items():
        t = info.get("transforms") if isinstance(info, dict) else None
        if t and (t.get("lease_token") or t.get("machine_path")):
            print(f"   {rel}: {t}")
    return 0


if __name__ == "__main__":
    if "--verify-pinned" in sys.argv:
        problems = verify_cleaned_tree()
        print("清理版自核：" + ("通过" if not problems else f"{len(problems)} 项不符"))
        for line in problems[:10]:
            print("   ", line)
        raise SystemExit(1 if problems else 0)
    raise SystemExit(build(check_only="--check" in sys.argv))
