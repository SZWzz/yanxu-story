"""Plugin entry for the official system-flow / suspense example pack."""

from __future__ import annotations

from .rules import audit_chapter


class Plugin:
    name = "男频系统流与悬疑反转题材包"
    version = "1.0.0"

    def on_chapter_audit(self, snapshot=None, **_unused):
        findings = audit_chapter(snapshot or {})
        return {"handled": True, "findings": findings}
