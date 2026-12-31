"""Python audit hook shared by the pytest process and its Python children."""

import json
import os
import sys
from urllib.parse import unquote


# Event names and positions follow CPython's audit event table.
_EVENTS = {
    "open", "sqlite3.connect", "os.listdir", "os.scandir", "os.chdir",
    "os.truncate", "os.utime", "os.chmod", "os.chown", "os.mkdir",
    "os.remove", "os.rmdir", "os.rename", "os.link", "os.symlink",
}


def _sqlite_path(path):
    if not path.startswith("file:"):
        return path
    path = unquote(path[5:].split("?", 1)[0].split("#", 1)[0])
    if path.startswith("//localhost/"):
        path = path[len("//localhost"):]
    if os.name == "nt" and path.lstrip("/")[1:2] == ":":
        path = path.lstrip("/")
    return path


def _resolved(path, event):
    if event == "sqlite3.connect":
        path = _sqlite_path(path)
    if event in {"os.remove", "os.rename", "os.symlink", "os.rmdir"}:
        # These operations act on the directory entry, not the final link's target.
        parent, name = os.path.split(path)
        return os.path.normcase(os.path.join(os.path.realpath(parent or "."), name))
    return os.path.normcase(os.path.realpath(path))


class VaultGuard:
    def __init__(self, roots, log):
        self.roots = tuple(os.path.normcase(os.path.realpath(root)) for root in roots)
        self.log = log

    def install(self):
        sys.addaudithook(self.check)

    def disable(self):
        # Audit hooks cannot be removed once installed.
        self.roots = ()

    def check(self, event, args):
        if not self.roots or event not in _EVENTS:
            return
        if event == "os.symlink":
            paths = args[1:2]  # The first argument is just the link text.
        elif event in {"os.rename", "os.link"}:
            paths = args[:2]
        else:
            paths = args[:1]
        for path in paths:
            if not isinstance(path, (str, bytes, os.PathLike)):
                continue
            resolved = _resolved(os.fsdecode(path), event)
            for root in self.roots:
                if (
                    resolved == root or resolved.startswith(root + os.sep)
                    or (event == "os.rename" and root.startswith(resolved + os.sep))
                ):
                    # An append-only record survives fork and caught exceptions.
                    case = os.environ.get("PYTEST_CURRENT_TEST", "(outside test)")
                    with open(self.log, "a", encoding="utf-8") as output:
                        output.write(json.dumps([case, event, os.path.basename(resolved)]) + "\n")
                    raise PermissionError(f"[vaultguard] blocked {event} in the real vault")
