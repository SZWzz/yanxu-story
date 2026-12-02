"""One vault, one engine process.

Desktop protects this by supervising a single sidecar. A server deployment has no such
guarantee once a supervisor restarts, an operator starts the engine twice, or two
containers mount the same volume: two SQLite writers on one vault is data loss, not a slow
day. The lock is advisory but exclusive, held for the process lifetime, and released by the
OS when the process dies -- a crash cannot leave a permanent dead lock.
"""

from __future__ import annotations

from contextlib import contextmanager
import errno
import os
from pathlib import Path
import socket
from typing import Iterator


class VaultInUseError(RuntimeError):
    """Another live process already owns this vault."""


def lock_path_for(vault_root: str | Path) -> Path:
    return Path(vault_root).expanduser().resolve() / ".storyide" / "instance.lock"


def _try_lock(handle) -> None:
    """Take a non-blocking exclusive lock on the open file, or raise ``OSError``."""

    if os.name == "nt":  # pragma: no cover - exercised on Windows CI
        import msvcrt

        handle.seek(0)
        if handle.read(1) == b"":
            handle.seek(0)
            handle.write(b"\0")
            handle.flush()
        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        return

    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle) -> None:
    if os.name == "nt":  # pragma: no cover - exercised on Windows CI
        import msvcrt

        handle.seek(0)
        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
        return

    import fcntl

    fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


@contextmanager
def vault_instance_lock(vault_root: str | Path) -> Iterator[Path]:
    """Hold the vault exclusively for the duration of the block."""

    path = lock_path_for(vault_root)
    path.parent.mkdir(parents=True, exist_ok=True)
    handle = path.open("a+b")
    try:
        _try_lock(handle)
    except OSError as exc:
        handle.close()
        if exc.errno in {errno.EACCES, errno.EAGAIN, errno.EWOULDBLOCK, errno.EDEADLK}:
            raise VaultInUseError(
                # `vault_in_use` is the token the gateway's supervisor classifies on
                # (it never copies arbitrary engine output into the account DB).
                f"vault_in_use: another StoryIDE process is already using this vault: "
                f"{path.parent.parent}"
            ) from exc
        raise
    try:
        # Diagnostic only: the lock itself is the authority, never this file's contents.
        handle.seek(0)
        handle.truncate()
        handle.write(f"pid={os.getpid()} host={socket.gethostname()}\n".encode("utf-8"))
        handle.flush()
        yield path
    finally:
        try:
            _unlock(handle)
        except OSError:  # pragma: no cover - closing the handle releases it anyway
            pass
        finally:
            handle.close()
