"""P01 方案 A：把移植所需的 pi 上游源码按固定 commit 从 Git 对象落盘进仓库。

作者 2026-09-22 裁定：core 对 pi-ai 的 9 个运行时值依赖必须按 commit 取源码对照，
不按远端 HEAD、不用 npm 编译产物。

用法：
    .venv/bin/python scripts/p01_vendor_reference.py            # 落盘 + 生成 MANIFEST
    .venv/bin/python scripts/p01_vendor_reference.py --verify    # 离线校验（默认，不需要 pi checkout）
    .venv/bin/python scripts/p01_vendor_reference.py --verify-upstream   # 历史溯源核对（需要 checkout）

`--verify` 与 `--verify-upstream` 是**两件不同的事**，2026-07-15 起分开：

* `--verify`（默认）是**发布门**：拿 `scripts/p01_reference_pins.py` 里冻结的 digest 表逐文件比对，
  只读本地文件，不调用 git、不联网、不需要 pi checkout。pin 住在 `scripts/`，样本住在
  `docs/reference/`，两份东西只能各改一次、各看一眼。
* `--verify-upstream` 是**历史溯源核对**：回 pi checkout 按固定 commit 重取源码逐字节比对。
  它证明「当年落盘的是那个 commit 的字节」，但它是可选的一次性审计，不是构建/发布的前置条件
  —— 上游 checkout、网络和 Node 都不该出现在发布链上（作者 2026-10-14 维护政策）。

安全边界：
- 参考仓库严格只读（只用 `git show`，不 clone、不 fetch、不改 `YANXU_PI_REPO` 指向的 checkout）。
- 目标文件若已存在且字节不同，本脚本拒绝覆盖并退出非零（上游内容不可被悄悄改写）。
"""
from __future__ import annotations

import hashlib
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


COMMIT = "c7cdb460aa8a0cebef3446c4166729b8a0d97ead"
PI_REPO = Path(os.environ.get("YANXU_PI_REPO", "/nonexistent/yanxu-pi-upstream"))
REPO = Path(__file__).resolve().parents[1]
DEST = REPO / "docs" / "reference" / "pi-0.86.1" / "upstream"

# P02–P05 要逐符号对照的文件：agent core 4 个 + 它的两份上游测试 + pi-ai 值依赖闭包 4 个。
FILES = [
    "packages/agent/src/types.ts",
    "packages/agent/src/agent.ts",
    "packages/agent/src/agent-loop.ts",
    "packages/agent/src/stream-fn.ts",
    "packages/agent/test/agent.test.ts",
    "packages/agent/test/agent-loop.test.ts",
    "packages/ai/src/utils/transcript.ts",
    "packages/ai/src/utils/event-stream.ts",
    "packages/ai/src/utils/validation.ts",
    "packages/ai/src/utils/text.ts",
]
LICENSE = "LICENSE"


def git_show(rev: str, path: str) -> bytes:
    r = subprocess.run(
        ["git", "-C", str(PI_REPO), "show", f"{rev}:{path}"],
        capture_output=True,
    )
    if r.returncode != 0:
        raise SystemExit(f"git show 失败 {rev}:{path}\n{r.stderr.decode(errors='replace')}")
    return r.stdout


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def vendor() -> int:
    targets = [DEST / p for p in FILES]
    conflicts = []
    for path, rel in zip(targets, FILES):
        if path.exists() and path.read_bytes() != git_show(COMMIT, rel):
            conflicts.append(rel)
    if conflicts:
        print("拒绝覆盖（已存在且字节不同，须人工裁决）:", *conflicts, sep="\n  ")
        return 1

    rows = []
    for rel in FILES:
        data = git_show(COMMIT, rel)
        out = DEST / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        rows.append((rel, len(data.splitlines()), len(data), sha256(data)))

    lic = git_show(COMMIT, LICENSE)
    lic_path = DEST.parent / "LICENSE"
    lic_path.write_bytes(lic)
    rows.append(("LICENSE", len(lic.splitlines()), len(lic), sha256(lic)))

    total = sum(r[2] for r in rows)
    manifest = DEST.parent / "MANIFEST.md"
    lines = [
        "# pi 上游参考源码落盘清单",
        "",
        f"来源仓库：`$YANXU_PI_REPO`（只读）  commit：`{COMMIT}`  包：`@earendil-works/pi-agent-core` 0.86.1",
        "",
        "作者 2026-09-22 裁定按固定 commit 取源码对照，**不得**改用远端 HEAD（远端 HEAD 已前进，实测 `4c8eb393c73220c742e75745df210335aedc020e`）"
        "或 npm 编译产物。许可证 MIT / Copyright (c) 2025 Mario Zechner，全文与本目录同级。",
        "",
        "本目录内容**只供阅读与对照**，不是 StoryIDE 的运行依赖，不参与构建、不被任何运行时代码 import。",
        "",
        "| 上游路径 | 行数 | 字节 | SHA-256 |",
        "| --- | --- | --- | --- |",
    ]
    lines += [f"| `{rel}` | {nl} | {size} | `{h}` |" for rel, nl, size, h in rows]
    lines += [
        "",
        f"合计 {len(rows)} 文件 / {total} 字节。",
        "",
        "## 再生成与校验",
        "",
        "```bash",
        ".venv/bin/python scripts/p01_vendor_reference.py           # 重新落盘（冲突则拒绝）",
        ".venv/bin/python scripts/p01_vendor_reference.py --verify  # 只校验 SHA",
        "# 单文件手工核对：",
        f"git -C $YANXU_PI_REPO cat-file blob {COMMIT}:packages/ai/src/utils/transcript.ts | shasum -a 256",
        "```",
        "",
        "## 为什么是这些文件",
        "",
        "- `packages/agent/src/{types,agent,agent-loop,stream-fn}.ts` 是 core 的**完整相对传递闭包**（4 文件，实测见 `scripts/p01_core_closure.py`）。",
        "- 两份测试是 P03/P05 逐例映射的可读来源；上游未 mock pi-ai，所以测试断言的一部分语义落在这 9 个符号上。",
        "- `packages/ai/src/utils/{transcript,event-stream,validation,text}.ts` 是 core 那 9 个运行时值符号的**值依赖闭包**（4 文件 / 23,743 字节）。",
        "  若沿类型边展开会到 44 文件 / 549 KB（整棵 provider 树），对读语义无益，故不取。",
    ]
    manifest.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print(f"落盘 {len(rows)} 文件 / {total} 字节 → {DEST.parent}")
    print(f"清单：{manifest}")
    return 0


def load_pins():
    """按**本文件所在目录**载入冻结表，不依赖启动方式。

    用 `p01_reference_pins.py` 的路径直载而不是普通 `import`：脚本被 `runpy`
    或从别的 cwd 拉起时，它自己的目录不一定在 `sys.path` 上，而「怎么启动」不该改变
    「校验用的是哪张表」。
    """
    import importlib.util

    path = Path(__file__).resolve().parent / "p01_reference_pins.py"
    spec = importlib.util.spec_from_file_location("p01_reference_pins", path)
    if spec is None or spec.loader is None:
        raise SystemExit(f"冻结 digest 表不可读：{path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def verify_offline() -> int:
    """默认校验：本地冻结 digest，不需要 pi checkout、网络或 Node。"""
    pins = load_pins()
    PINNED_SHA256, UPSTREAM_COMMIT, check = (
        pins.PINNED_SHA256,
        pins.UPSTREAM_COMMIT,
        pins.verify_offline,
    )

    problems = check(DEST.parent)
    if problems:
        print("离线校验失败:", *problems, sep="\n  ")
        print(f"\n权威是本脚本同目录的 p01_reference_pins.py（冻结 commit {UPSTREAM_COMMIT[:8]}）。")
        print("若确实要更新参考样本，改样本**同时**更新那张表，并重跑 tests/test_reference_integrity.py。")
        return 1
    print(f"离线校验通过：{len(PINNED_SHA256)} 文件与冻结 digest 逐字节一致（commit {UPSTREAM_COMMIT[:8]}）")
    print("未访问 pi checkout、未联网、未调用 git。")
    return 0


def verify_upstream(upstream: Path) -> int:
    """历史溯源核对：回上游 checkout 按 commit 重取源码。可选的审计，不是发布门。"""
    global PI_REPO
    PI_REPO = upstream
    if not (PI_REPO / ".git").exists():
        print(f"上游 checkout 不可用：{PI_REPO}", file=sys.stderr)
        print("这是可选的历史溯源核对；离线发布门请用 --verify。", file=sys.stderr)
        return 2
    bad = []
    for rel in FILES:
        path = DEST / rel
        if not path.exists():
            bad.append(f"{rel}: 缺失")
        elif sha256(path.read_bytes()) != sha256(git_show(COMMIT, rel)):
            bad.append(f"{rel}: 与上游 commit 逐字节不同")
    lic = DEST.parent / "LICENSE"
    if not lic.exists() or sha256(lic.read_bytes()) != sha256(git_show(COMMIT, LICENSE)):
        bad.append("LICENSE: 缺失或与上游 commit 不同")
    if bad:
        print("上游溯源核对失败:", *bad, sep="\n  ")
        return 1
    print(f"上游溯源核对通过：{len(FILES) + 1} 文件与 commit {COMMIT[:8]} 逐字节一致（来源 {PI_REPO}）")
    return 0


def main(argv: list[str]) -> int:
    if "--verify-upstream" in argv:
        upstream = PI_REPO
        if "--upstream" in argv:
            upstream = Path(argv[argv.index("--upstream") + 1])
        elif not (PI_REPO / ".git").exists():
            print(f"未找到上游 checkout {PI_REPO}；--verify-upstream 需要它，或用 --upstream 指定路径", file=sys.stderr)
            return 2
        return verify_upstream(upstream)
    if "--verify" in argv:
        return verify_offline()
    return vendor()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
