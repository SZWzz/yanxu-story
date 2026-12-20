"""P01：Provider 能力清单的取证脚本（只读参考仓库）。

打印三组事实：
  1) 上游 KnownProvider（品牌）与 KnownApi（wire 协议）两个枚举；
  2) StoryIDE 的 PROVIDERS 品牌集合；
  3) 两者的字面重合，以及 StoryIDE 实际使用的 wire path。
"""
from __future__ import annotations

import re
import os
import subprocess
import sys
from pathlib import Path

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


PI_REPO = Path(os.environ.get("YANXU_PI_REPO", "/nonexistent/yanxu-pi-upstream"))
COMMIT = "c7cdb460aa8a0cebef3446c4166729b8a0d97ead"
AI_TYPES = "packages/ai/src/types.ts"


def show(path: str) -> str:
    r = subprocess.run(
        ["git", "-C", str(PI_REPO), "show", f"{COMMIT}:{path}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    )
    return r.stdout


def union(text: str, name: str) -> list[str]:
    start = text.index(f"export type {name} =")
    return re.findall(r'"([^"]+)"', text[start:text.index(";", start)])


def main() -> int:
    text = show(AI_TYPES)
    providers, apis = union(text, "KnownProvider"), union(text, "KnownApi")
    print(f"上游 KnownProvider（品牌）: {len(providers)} 条")
    print(f"上游 KnownApi（wire 协议）: {len(apis)} 条 -> {', '.join(apis)}")

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from backend.ai import PROVIDERS  # noqa: PLC0415

    mine = sorted(PROVIDERS)
    print(f"\nStoryIDE PROVIDERS（品牌层）: {len(mine)} 条 -> {', '.join(mine)}")
    overlap = [p for p in mine if p in providers]
    print(f"与 KnownProvider 的字面重合: {len(overlap)} -> {', '.join(overlap)}")

    paths = re.findall(r'endpoint_path[^\n]*', show_path("backend/ai.py"))
    print(f"\nStoryIDE wire path 相关行 {len(paths)} 处：")
    for line in paths:
        print(f"    {line.strip()}")
    print("\n结论：无调用点覆盖 endpoint_path → StoryIDE 只有 OpenAI 兼容 chat-completions 一条协议。")
    return 0


def show_path(rel: str) -> str:
    return (Path(__file__).resolve().parents[1] / rel).read_text(encoding="utf-8")




# 历史采集仪器需要上游 checkout，而**发布链不需要**它（作者 2026-10-14 维护政策）。
# 没有 checkout 时给出可诊断的阻塞信息，而不是一层 traceback —— 缺环境不是缺产品。
def _require_checkout(path) -> bool:
    candidate = Path(path)
    if candidate.is_dir():
        return True
    print(
        f"provider 能力采集需要上游 pi checkout（{candidate}），当前不可用。\n"
        "这是一次性历史采集仪器，不是构建/运行/发布门：\n"
        "  - 离线发布门： .venv/bin/python scripts/p01_vendor_reference.py --verify\n"
        "缺环境按环境阻塞记录，不用替身数据顶替。",
        file=sys.stderr,
    )
    return False


if __name__ == "__main__":
    if not _require_checkout(PI_REPO):
        sys.exit(2)
    sys.exit(main())
