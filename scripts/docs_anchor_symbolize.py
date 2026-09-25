#!/usr/bin/env python3
"""把「主语写在引用自己反引号里」那种 `path.py:15 name` 改成不会腐烂的 `path.py#name`。

§56 那批 48 处转换就是这把尺子做的，当时我是一段一次性脚本跑的 —— 于是「门槛写在代码里」
这句话没有代码可对。这个文件把它变成可对的东西。

门槛（**三条同时成立才动手**，任何一条不成立就跳过并报为什么跳过）：
1. 引用的扩展名在 `docs_anchor_check` 认的符号语法范围内（`.md` 故意不算，见那把尺子）；
2. 该名字在那份文件里**定义唯一**（多处定义要人决定 `#name:N` 点第几处，机器不许替他挑第一处）；
3. **定义所在行 == 文档当时写的行号** —— 这一条是「改了不等于改判据」的全部根据：
   原文说的是「这个名字定义在那一行」，符号引用说的也是同一件事，行号只是它的另一种写法。
   差一行的（本轮真有一格：写 5985、定义在 5986）一律不动，交给人读。

取树走 `docs_anchor_check._tree_for`，与判据**同一条**取树路径 —— 不是 `_source_lines`。
两条路今天结果一样（本轮量过：差 0 格），但「取树规则各写一份然后各自漂移」正是这把尺子
一路在防的事，所以这里不留第二份。

用法：
    .venv/bin/python scripts/docs_anchor_symbolize.py --dry-run        # 只看会改哪些、为什么跳过
    .venv/bin/python scripts/docs_anchor_symbolize.py --apply        # 真的改（改完请重跑锚点体检）
退出码：0 = 完成；2 = 用法错误。`--apply` 之后必须再跑一次 `scripts/docs_anchor_check.py`。
"""

from __future__ import annotations

import argparse
import importlib.util
import re
import sys
from pathlib import Path

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


REPO = Path(__file__).resolve().parents[1]
DEFAULT_DOCS = [
    "docs/implementation/v0.6.0-python-pi-agent-core-progress.md",
    "docs/implementation/v0.6.0-p01-perf-packaging-baseline.md",
    "docs/implementation/v0.6.0-p01-host-audit.md",
    "docs/implementation/v0.6.0-p01-port-matrix.md",
    "docs/implementation/v0.6.0-p01-p02-contract-scope.md",
    "docs/implementation/v0.6.0-p01-provider-capabilities.md",
    "docs/implementation/v0.6.0-p01-reference-lock.md",
    "docs/implementation/rebuild-progress.md",
]
# 「`path.ext:NNN name`」——行号可以带一段（`:12-15`，那种一律跳过），名字必须在同一段反引号里。
SHAPE = re.compile(r"`([A-Za-z0-9_./\-]+\.(?:py|ts|tsx|js|jsx|toml|json|sh)):(\d{1,5})"
                   r"(?:\s*[-–]\s*\d{1,5})?\s+([A-Za-z_][A-Za-z0-9_]{2,})`")


def _checker():
    spec = importlib.util.spec_from_file_location("docs_anchor_check", REPO / "scripts/docs_anchor_check.py")
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules.setdefault("docs_anchor_check", module)
    spec.loader.exec_module(module)
    return module


def _basis_of(body: str, checker) -> str | None:
    declared = checker.BASIS_RE.search("\n".join(body.splitlines()[:checker.BASIS_LOOK_AHEAD_LINES]))
    return declared.group(1) if declared else None


def plan(doc: Path, checker) -> tuple[list[tuple[int, str, str]], list[tuple[int, str, str]]]:
    """返回 (可改清单, 跳过清单)；每项是 (文档行号, 原文, 为什么)。"""
    body = doc.read_text(encoding="utf-8")
    basis = _basis_of(body, checker)
    lines = body.splitlines()
    would, skips = [], []
    for match in SHAPE.finditer(body):
        path, number, symbol = match.group(1), match.group(2), match.group(3)
        lineno = body[:match.start()].count("\n") + 1
        original = match.group(0)
        if path.endswith(".md"):
            skips.append((lineno, original, "文档引文档不做符号化（`.md` 不在这门语法里）"))
            continue
        lines_at, where, note = checker._tree_for(path, int(number), None, [symbol], basis, None, f":{number}")
        if lines_at is None:
            skips.append((lineno, original, f"取不到那棵树里的这份文件：{where}"))
            continue
        hits = [i + 1 for i, row in enumerate(lines_at) if checker._definition_pattern(symbol).search(row)]
        if len(hits) == 0:
            skips.append((lineno, original, f"{symbol} 在 {where} 里不是定义（可能引的是调用处）"))
        elif len(hits) > 1:
            skips.append((lineno, original, f"{symbol} 有 {len(hits)} 处定义（第 {hits} 行），要人点第几处"))
        elif hits[0] != int(number):
            skips.append((lineno, original, f"行号不符：文档写 :{number}，定义在第 {hits[0]} 行 —— 交给人读"))
        else:
            would.append((lineno, original, f"{where}#{symbol}（定义在第 {hits[0]} 行，与原文一致）"))
    return would, skips


def apply_doc(doc: Path, checker) -> int:
    body = doc.read_text(encoding="utf-8")
    would, _skips = plan(doc, checker)
    changed = 0
    for _lineno, original, _why in would:
        path, number, symbol = SHAPE.match(original).groups()
        new = f"`{path}#{symbol}`"
        if body.count(original) == 1:
            body = body.replace(original, new, 1)
            changed += 1
    if changed:
        doc.write_text(body, encoding="utf-8")
        if doc.read_text(encoding="utf-8") != body:
            raise SystemExit(f"读回不一致，{doc} 可能被别的写者同时改过 —— 先停手")
    return changed


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--dry-run", action="store_true", help="只报告，不写字节")
    group.add_argument("--apply", action="store_true", help="真的改，改完自己再跑一次锚点体检")
    parser.add_argument("docs", nargs="*", help="默认查 0.6.0 那批文档")
    args = parser.parse_args(argv)
    checker = _checker()
    docs = [REPO / d for d in (args.docs or DEFAULT_DOCS)]
    for doc in docs:
        if not doc.is_file():
            print(f"用法错误：文档不存在 {doc}", file=sys.stderr)
            return 2
    total = 0
    for doc in docs:
        would, skips = plan(doc, checker)
        if not would and not skips:
            continue
        print(f"{doc.relative_to(REPO)}：可改 {len(would)} 格、跳过 {len(skips)} 格")
        for lineno, original, why in would[:8]:
            print(f"    [{lineno}] {original} → {why}")
        for lineno, original, why in skips[:8]:
            print(f"    跳过 [{lineno}] {original}：{why}")
        total += len(would)
    if args.apply:
        wrote = sum(apply_doc(doc, checker) for doc in docs)
        print(f"已写入 {wrote} 处（计划 {total} 处）；现在必须重跑 scripts/docs_anchor_check.py")
    else:
        print(f"合计可改 {total} 格（未写入；--apply 才动文件）")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
