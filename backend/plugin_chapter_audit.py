"""Host-side normalization for plugin ``on_chapter_audit`` findings (WP-13).

The plugin sees a read-only chapter snapshot and returns advisory findings only.
The host enforces the whole trust boundary here:

* rule ids are namespaced with ``plugin.<plugin_id>.`` so frontend/audit clients
  can attribute a finding to its plugin and never collide with core rules;
* severity is clamped to ``error|warning|info`` — a plugin can never emit a
  ``block`` / ``fatal`` control signal or stop the author from saving prose;
* ``source`` is kept as opaque JSON plus ``plugin_id`` for attribution.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping

PLUGIN_FINDING_SEVERITIES = ("error", "warning", "info")
MAX_PLUGIN_FINDINGS = 100
MAX_RULE_ID_CHARS = 160
MAX_MESSAGE_CHARS = 2000


def _plugin_prefix(plugin_id: str) -> str:
    return f"plugin.{plugin_id}."


def normalize_plugin_findings(plugin_id: str, raw: Any) -> list[dict[str, Any]]:
    """Validate and namespace plugin findings; malformed entries are dropped."""
    if isinstance(raw, Mapping):
        raw = raw.get("findings")
    if not isinstance(raw, list):
        return []
    prefix = _plugin_prefix(plugin_id)
    result: list[dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, Mapping):
            continue
        rule_id = str(item.get("rule_id") or "").strip()
        message = str(item.get("message") or "").strip()
        if not rule_id or not message:
            continue
        if not rule_id.startswith(prefix):
            rule_id = prefix + rule_id
        rule_id = rule_id[:MAX_RULE_ID_CHARS]
        severity = str(item.get("severity") or "warning").strip().lower()
        if severity not in PLUGIN_FINDING_SEVERITIES:
            # Unknown / blocking severities are advisory warnings, never a save block.
            severity = "warning"
        source: dict[str, Any] = {}
        raw_source = item.get("source")
        if isinstance(raw_source, Mapping):
            source = dict(raw_source)
        source["plugin_id"] = plugin_id
        result.append({
            "rule_id": rule_id,
            "severity": severity,
            "message": message[:MAX_MESSAGE_CHARS],
            "source": source,
        })
        if len(result) >= MAX_PLUGIN_FINDINGS:
            break
    return result


def append_plugin_findings_to_audit(
    review: Any, audit_id: str, findings: Iterable[Mapping[str, Any]]
) -> list[dict[str, Any]]:
    """Persist normalized plugin findings into ``story_audits`` via the review owner.

    The audit revision is immutable: this only adds active ``story_findings``
    rows (so existing waiver/listing flows work) and never edits chapter prose,
    blueprint content or canon.
    """
    persisted: list[dict[str, Any]] = []
    for finding in findings:
        persisted.append(
            review.add_finding(
                audit_id=audit_id,
                rule_id=str(finding["rule_id"]),
                severity=str(finding["severity"]),
                message=str(finding["message"]),
                source=finding.get("source") if isinstance(finding.get("source"), Mapping) else {},
            )
        )
    return persisted
