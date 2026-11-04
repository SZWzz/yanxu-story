"""Locate the read-only files that ship with Yanxu Story.

In a source checkout the resources (``frontend/dist``, ``themes``, ``locales``,
``config.yaml``, ``VERSION``, ``skills``) sit next to the ``backend`` package, so
``Path(__file__).parent.parent`` happens to be right.  Inside a frozen bundle that
is only true when the packager also put the resources in ``sys._MEIPASS`` —
a packaged app may ship them anywhere.

The desktop sidecar therefore passes ``STORYIDE_RESOURCE_ROOT`` explicitly, and a
frozen bundle falls back to its own extraction directory.  Nothing here touches a
vault: this module answers one question, "where are the read-only files", so the
caller never has to guess from the process working directory.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

#: Environment variable the desktop main process sets when it launches the sidecar.
RESOURCE_ROOT_ENV = "STORYIDE_RESOURCE_ROOT"


def resource_root() -> Path:
    """Return the absolute root of the read-only application resources."""

    override = str(os.environ.get(RESOURCE_ROOT_ENV, "")).strip()
    if override:
        return Path(override).expanduser().resolve()
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(str(frozen)).expanduser().resolve()
    return Path(__file__).resolve().parent.parent
