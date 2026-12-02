"""后端源码摘要：证明「这个进程跑的是哪份代码」（P0-3，2026-11-24 第二轮审计）。

审计发现：8765 上的服务 14:04 启动，而 P0-1/P0-2/P0-4 的改动都在 18:00 之后。
`/health` 一直报 `healthy` —— 于是作者刷新页面看到的是旧行为，而所有门禁都是绿的。
第一轮评审的 P0-2 就是这样被发现的，第二轮又重演了一次。

前端已经有对应物：`frontend/dist/.src-digest.json` 记录 `src/` 的内容摘要，
浏览器门用它证明 `dist` 来自**这一份**源码。后端没有，这一模块补上。

**摘要按内容算，不看 mtime**：`git checkout` 会把 mtime 推新而字节不变，
那不是「代码变了」；反过来，一次内容无关的 `touch` 也不该让 `/health` 变红。
"""

from __future__ import annotations

import hashlib
from pathlib import Path

#: 参与摘要的后缀。只收运行时会读的东西 —— 测试、缓存、数据都不算「代码」。
_SOURCE_SUFFIXES = {".py"}

#: 不参与摘要的目录（缓存、虚拟环境、作者数据）。
_SKIP_DIRS = {"__pycache__", ".venv", "node_modules", ".git", "data", "dist"}


def source_digest(root: str | Path) -> str:
    """`root` 下所有 `.py` 的内容摘要（按相对路径排序后逐个喂进 sha256）。

    排序是必须的：`rglob` 的顺序依赖文件系统，不排序会让同一份代码算出两个值。
    """

    base = Path(root).expanduser().resolve()
    if not base.is_dir():
        return ""
    digest = hashlib.sha256()
    for path in sorted(_source_files(base)):
        relative = path.relative_to(base).as_posix()
        digest.update(relative.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()


def backend_source_digest() -> str:
    """本仓库 `backend/` 的摘要。"""

    return source_digest(Path(__file__).resolve().parent)


def _source_files(base: Path):
    for path in base.rglob("*"):
        if not path.is_file() or path.suffix not in _SOURCE_SUFFIXES:
            continue
        if any(part in _SKIP_DIRS for part in path.relative_to(base).parts):
            continue
        yield path


def newest_source_mtime(root: str | Path) -> float:
    """`root` 下最新的 `.py` 修改时刻（秒）。没有源码时返回 0。"""

    base = Path(root).expanduser().resolve()
    if not base.is_dir():
        return 0.0
    newest = 0.0
    for path in _source_files(base):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:
            continue
    return newest


def describe_process_code(started_at: float, *, root: str | Path | None = None) -> dict[str, object]:
    """`/health` 里那一格：进程启动时的摘要 + 它是否已经落后于磁盘。

    `stale` 的判据是**内容摘要**，不是 mtime：进程启动时算一次摘要存下来，
    每次请求重算一次，两个值不同就是「代码变了，该重启了」。
    mtime 只用来给一句人话（「代码在进程启动之后改过」），不参与判定 ——
    否则 `git checkout` 会让每个进程都报旧。
    """

    base = Path(root) if root is not None else Path(__file__).resolve().parent
    current = source_digest(base)
    started_digest = _STARTED_DIGEST
    stale = bool(started_digest) and bool(current) and started_digest != current
    payload: dict[str, object] = {
        "digest": started_digest or current,
        "current_digest": current,
        "started_at": started_at,
        "stale": stale,
    }
    if stale:
        payload["detail"] = (
            "后端源码在进程启动之后改过；当前进程跑的不是磁盘上的代码，重启后才生效。"
        )
    return payload


#: 进程启动那一刻的摘要。模块导入时算一次 —— 之后磁盘怎么变都不影响它。
_STARTED_DIGEST = backend_source_digest()
