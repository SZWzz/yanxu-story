"""Small exception module shared by the plugin manager and host APIs."""

from __future__ import annotations


class PluginToolError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
