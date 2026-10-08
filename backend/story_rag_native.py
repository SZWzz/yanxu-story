"""Optional ``sqlite-vec`` adapter with a provable Python fallback.

The native extension is an *optional extra*: it only accelerates scoring, and
every plain table stays readable without it.  Three rules keep that honest:

* the package is imported lazily through ``importlib`` — importing this module
  must never require the extra, and the base install keeps working;
* a fallback is always reported with its reason (``policy-python``,
  ``import-…``, ``load-…``, ``extension-loading-disabled``,
  ``load-not-registered``); nothing ever claims ``sqlite-vec`` unless the
  connection really registers the native function;
* extension loading is enabled for the load and disabled again in ``finally``,
  including when the load raises — a connection must not stay open to arbitrary
  extension loading.
"""

from __future__ import annotations

import importlib
import importlib.metadata
import os
import sqlite3
from typing import Any

BACKEND_NATIVE = "sqlite-vec"
BACKEND_PYTHON = "python"
POLICIES = ("auto", "python")
PINNED_VERSION = "0.1.9"
_NATIVE_MODULE = "sqlite_vec"
_DISTRIBUTION = "sqlite-vec"
_VERSION_FUNCTION = "vec_version"


def backend_policy() -> str:
    """The explicit backend policy; an unknown value is refused, not silently ignored."""

    raw = str(os.environ.get("STORYIDE_RAG_BACKEND", "auto") or "auto").strip().lower()
    if raw not in POLICIES:
        raise ValueError(f"unsupported STORYIDE_RAG_BACKEND: {raw!r}; expected one of {POLICIES}")
    return raw


def _registered_version(connection: Any) -> str | None:
    """The native version this connection already registers, or ``None``."""

    try:
        row = connection.execute(f"SELECT {_VERSION_FUNCTION}()").fetchone()
    except sqlite3.Error:
        return None
    if row is None or row[0] is None:
        return None
    return str(row[0])


def _package_version() -> str | None:
    try:
        return importlib.metadata.version(_DISTRIBUTION)
    except importlib.metadata.PackageNotFoundError:
        return None


def native_status(*, policy: str | None = None) -> dict[str, Any]:
    """Preflight without a connection: can this interpreter load the extra at all?"""

    chosen = backend_policy() if policy is None else str(policy).strip().lower()
    if chosen not in POLICIES:
        raise ValueError(f"unsupported backend policy: {chosen!r}; expected one of {POLICIES}")
    base = {"extension_loading": hasattr(sqlite3.Connection, "enable_load_extension"),
            "sqlite": sqlite3.sqlite_version}
    if chosen == "python":
        return {"status": "unavailable", "reason": "policy-python", "version": None, **base}
    if not base["extension_loading"]:
        return {
            "status": "unavailable",
            "reason": "extension-loading-disabled",
            "version": _package_version(),
            **base,
        }
    try:
        importlib.import_module(_NATIVE_MODULE)
    except ImportError as exc:
        return {"status": "unavailable", "reason": f"import-{type(exc).__name__}", "version": None, **base}
    version = _package_version()
    return {"status": "ready", "reason": None, "version": version, **base}


def prepare_native(connection: sqlite3.Connection, *, policy: str | None = None) -> dict[str, Any]:
    """Register the native distance function on this connection, or report the fallback.

    Returns ``{"backend", "status", "reason", "version"}``.  ``backend`` is
    ``sqlite-vec`` only when the connection really registers ``vec_version()``.
    """

    chosen = backend_policy() if policy is None else str(policy).strip().lower()
    if chosen not in POLICIES:
        raise ValueError(f"unsupported backend policy: {chosen!r}; expected one of {POLICIES}")
    if chosen == "python":
        return {"backend": BACKEND_PYTHON, "status": "unavailable", "reason": "policy-python", "version": None}

    existing = _registered_version(connection)
    if existing is not None:
        return {"backend": BACKEND_NATIVE, "status": "ready", "reason": None, "version": existing}
    if not hasattr(connection, "enable_load_extension"):
        return {"backend": BACKEND_PYTHON, "status": "unavailable",
                "reason": "extension-loading-disabled", "version": None}

    try:
        package = importlib.import_module(_NATIVE_MODULE)
    except ImportError as exc:
        return {"backend": BACKEND_PYTHON, "status": "unavailable",
                "reason": f"import-{type(exc).__name__}", "version": None}
    version = _package_version()
    loader = getattr(package, "load", None)
    if not callable(loader):
        return {"backend": BACKEND_PYTHON, "status": "unavailable",
                "reason": "load-missing-loader", "version": version}

    enabled = False
    try:
        connection.enable_load_extension(True)
        enabled = True
        loader(connection)
    except Exception as exc:  # wrong ABI, missing shared library, OS refusal, …
        return {"backend": BACKEND_PYTHON, "status": "unavailable",
                "reason": f"load-{type(exc).__name__}", "version": version}
    finally:
        if enabled:
            connection.enable_load_extension(False)

    registered = _registered_version(connection)
    if registered is None:
        return {"backend": BACKEND_PYTHON, "status": "unavailable",
                "reason": "load-not-registered", "version": version}
    return {"backend": BACKEND_NATIVE, "status": "ready", "reason": None, "version": registered}
