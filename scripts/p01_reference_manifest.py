"""P01 参考锁定：逐文件比对本地 pi/agent 树与 HEAD 下的 packages/agent。

只读参考仓库，不写入任何参考文件；输出 markdown 表格到 stdout。
"""
import hashlib
import subprocess
import sys
from pathlib import Path

# 输出里全是中文与非 ASCII 符号，而 Windows 中文语言区的 stdout 默认是 GBK：一个「↔」就能让
# 仪器在打印自己那条判据时 UnicodeEncodeError 崩掉（实测 2026-09-25：电池跑到 MX107 那行崩在
# print，一趟 20 分钟白跑）。输出编码在入口写死，与 scripts/docs_anchor_check.py 同一个理。
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


ROOT = Path("/Volumes/etx/coding/pi")
HEAD = "c7cdb460aa8a0cebef3446c4166729b8a0d97ead"
PREFIX = "packages/agent"
LOCAL = ROOT / "agent"


def tracked_files() -> list[str]:
    out = subprocess.run(
        ["git", "-C", str(ROOT), "ls-tree", "-r", "--name-only", HEAD, PREFIX],
        capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout
    return sorted(p[len(PREFIX) + 1:] for p in out.splitlines() if p)


def local_files() -> list[str]:
    return sorted(
        p.relative_to(LOCAL).as_posix()
        for p in LOCAL.rglob("*")
        if p.is_file() and p.name != ".DS_Store" and "node_modules" not in p.parts
    )


def blob(rel: str) -> bytes:
    out = subprocess.run(
        ["git", "-C", str(ROOT), "cat-file", "blob", f"{HEAD}:{PREFIX}/{rel}"],
        capture_output=True, check=True,
    ).stdout
    return out


def main() -> int:
    head_files, disk_files = tracked_files(), local_files()
    only_head = sorted(set(head_files) - set(disk_files))
    only_disk = sorted(set(disk_files) - set(head_files))
    shared = sorted(set(head_files) & set(disk_files))

    same, diff = [], []
    for rel in shared:
        head_bytes = blob(rel)
        disk_bytes = (LOCAL / rel).read_bytes()
        (same if head_bytes == disk_bytes else diff).append(rel)

    print(f"HEAD 文件数: {len(head_files)}  本地文件数: {len(disk_files)}")
    print(f"逐字节一致: {len(same)}  内容不同: {len(diff)}")
    print(f"仅 HEAD 有: {len(only_head)}  仅本地有: {len(only_disk)}")
    for rel in diff + only_head + only_disk:
        print(f"  DRIFT {rel}")

    print()
    print("| 相对 agent/ 路径 | 字节 | SHA-256 | 与 HEAD 一致 |")
    print("| --- | --- | --- | --- |")
    for rel in disk_files:
        data = (LOCAL / rel).read_bytes()
        ok = "是" if rel in same else ("**否**" if rel in diff else "**不在 HEAD**")
        print(f"| `{rel}` | {len(data)} | {hashlib.sha256(data).hexdigest()} | {ok} |")
    return 0


if __name__ == "__main__":
    sys.exit(main())
