"""P01：core 相对闭包与外部符号清点（只读参考仓库）。

用法：
    .venv/bin/python scripts/p01_core_closure.py [入口文件...]
默认入口为 pi-agent-core 的四个 core 文件，输出：
  1) 相对 import 的传递闭包；
  2) 外部包的 import 语句数、去重符号数，以及其中的运行时值符号。
"""
from __future__ import annotations

import re
import os
import sys
from collections import Counter
from pathlib import Path

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


PI_AGENT_SRC = Path(os.environ.get("YANXU_PI_REPO", "/nonexistent/yanxu-pi-upstream")) / "agent/src"
DEFAULT_ENTRIES = ["types.ts", "agent.ts", "agent-loop.ts", "stream-fn.ts"]

REL_IMPORT = re.compile(r'from "((?:\.\.?/)[^"]+)"')
IMPORT_STMT = re.compile(r'import (type )?\{([^}]*)\} from "([^"]+)"', re.S)


def resolve_relative(src: Path, importer: Path, spec: str) -> str | None:
    target = (importer.parent / spec).resolve()
    try:
        return str(target.relative_to(src))
    except ValueError:
        return None


def closure(src: Path, entries: list[str]) -> set[str]:
    seen: set[str] = set()
    stack = list(entries)
    while stack:
        rel = stack.pop()
        if rel in seen or not (src / rel).exists():
            continue
        seen.add(rel)
        text = (src / rel).read_text(encoding="utf-8")
        for spec in REL_IMPORT.findall(text):
            resolved = resolve_relative(src, src / rel, spec)
            if resolved:
                stack.append(resolved)
    return seen


def external_symbols(src: Path, files: set[str]) -> tuple[int, set, set]:
    stmts = 0
    all_syms: set[tuple[str, str]] = set()
    value_syms: set[tuple[str, str]] = set()
    for rel in sorted(files):
        for m in IMPORT_STMT.finditer((src / rel).read_text(encoding="utf-8")):
            mod = m.group(3)
            if mod.startswith("."):
                continue
            stmts += 1
            block_is_type = m.group(1) is not None
            for raw in (x.strip() for x in m.group(2).split(",") if x.strip()):
                inline_type = raw.startswith("type ")
                name = raw.removeprefix("type ").split(" as ")[0].strip()
                all_syms.add((mod, name))
                if not block_is_type and not inline_type:
                    value_syms.add((mod, name))
    return stmts, all_syms, value_syms


def main() -> int:
    entries = sys.argv[1:] or DEFAULT_ENTRIES
    files = closure(PI_AGENT_SRC, entries)
    print(f"core 相对传递闭包: {len(files)} 个文件")
    for rel in sorted(files):
        print(f"    {rel}")
    stmts, syms, values = external_symbols(PI_AGENT_SRC, files)
    print(f"\n外部 import 语句: {stmts}   去重符号: {len(syms)}")
    for mod, count in Counter(mod for mod, _ in syms).most_common():
        print(f"    {mod}: {count}")
    print(f"\n其中运行时值符号（Python 侧必须等价的实现）: {len(values)}")
    for mod, name in sorted(values):
        print(f"    {mod}  {name}")
    return 0




# 历史采集仪器需要上游 checkout，而**发布链不需要**它（作者 2026-10-14 维护政策）。
# 没有 checkout 时给出可诊断的阻塞信息，而不是一层 traceback —— 缺环境不是缺产品。
def _require_checkout(path: Path | str, *, what: str) -> Path | None:
    candidate = Path(path)
    if (candidate / ".git").exists() or candidate.is_dir():
        return candidate
    print(
        f"{what} 需要上游 pi checkout（{candidate}），当前不可用。\n"
        "这是一次性历史采集仪器，不是构建/运行/发布门：\n"
        "  - 离线发布门： .venv/bin/python scripts/p01_vendor_reference.py --verify\n"
        "  - 历史溯源核对（需要 checkout）： scripts/p01_vendor_reference.py --verify-upstream\n"
        "缺环境按环境阻塞记录，不用替身数据顶替。",
        file=sys.stderr,
    )
    return None


if __name__ == "__main__":
    if _require_checkout(PI_AGENT_SRC, what="core 闭包采集") is None:
        sys.exit(2)
    sys.exit(main())
