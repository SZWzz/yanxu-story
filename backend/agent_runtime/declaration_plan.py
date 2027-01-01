"""Plan declarations against a single turn's deployment, without granting execution."""
from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

from ..agent_tool_contracts import ToolDefinition
from ..agent_tool_routing import ROUTING_CAPABILITIES
from .tool_exposure import (
    DISCOVERY_POLICY_VERSION,
    PROJECTED_SCHEMA_POLICIES,
    _canonical,
    _tool_declaration_record_from_definition,
    projected_schema_bytes,
)

_CAPABILITIES = {item.id: item for item in ROUTING_CAPABILITIES}
# The public aggregate still expands to its historical read surface. As a
# dependency, materials.read means only the small core, never every reader.
_MATERIAL_READERS = (
    "materials.read.entities", "materials.read.relationships",
    "materials.read.timeline", "materials.read.plot",
)


@dataclass(frozen=True)
class Expansion:
    names: frozenset[str]
    groups: frozenset[str]


class DeclarationPlan:
    """Server-only, short-lived. Materialize schemas lazily for the requested union."""

    MAX_NAMES = 128  # persisted exposure manifest limit

    def __init__(
        self, definitions: Iterable[ToolDefinition], *,
        members: Mapping[str, Iterable[str]] | None = None,
        eligible: Iterable[str] = (),
        policy_version: str = DISCOVERY_POLICY_VERSION,
    ) -> None:
        self._definitions = {d.name: d for d in definitions if not d.legacy}
        self._members = {k: frozenset(v) for k, v in (members or {}).items()}
        self._eligible = frozenset(eligible)
        self._projected = policy_version in PROJECTED_SCHEMA_POLICIES
        self.scoped_reads = policy_version == DISCOVERY_POLICY_VERSION
        self._partial = {
            key for key in self._eligible if key in _CAPABILITIES
            and set(_CAPABILITIES[key].required_members).difference(self._definitions)
        }
        self._records: dict[str, dict[str, Any]] = {}

    def tokens(self, names: Iterable[str]) -> int:
        records = []
        for name in sorted(set(names)):
            if name not in self._records:
                self._records[name] = _tool_declaration_record_from_definition(self._definitions[name])
            records.append(self._records[name])
        size = projected_schema_bytes(records) if self._projected else len(_canonical(records))
        return (size + 3) // 4

    def fits(self, names: set[str], budget: int) -> bool:
        return len(names) <= self.MAX_NAMES and names <= self._definitions.keys() and self.tokens(names) <= budget

    def resolve(self, group: str, selected: set[str]) -> Expansion | None:
        """Collect the complete dependency set locally. A failed branch commits nothing."""
        groups: set[str] = set()
        names: set[str] = set()

        def include(key: str, ancestors: frozenset[str]) -> bool:
            # Direct access to one reader is not a grant for an entire
            # prerequisite, even if that reader was loaded earlier this batch.
            if ancestors and key in self._partial:
                return False
            if key in groups:
                return True
            tools = self._members.get(key)
            if key in ancestors or not tools or not tools <= self._definitions.keys():
                return False
            if ancestors and key in _CAPABILITIES:
                # A blueprint read needs the context readers, not a creation
                # suggestion. Explicit requests still load every granted op.
                tools = tools.intersection(_CAPABILITIES[key].required_members)
            if key not in self._eligible and not tools <= selected:
                return False
            dependencies = _CAPABILITIES[key].requires if key in _CAPABILITIES else ()
            for dependency in dependencies:
                if not include(dependency, ancestors | {key}):
                    return False
            groups.add(key)
            names.update(tools)
            return True

        if not include(group, frozenset()):
            return None
        if group == "materials.read" and group not in self._partial:
            if not all(include(k, frozenset()) for k in _MATERIAL_READERS):
                return None
            if "materials.read.resources" in self._eligible:
                include("materials.read.resources", frozenset())
        return Expansion(frozenset(names), frozenset(groups))

    def catalog(self, selected: set[str]) -> dict[str, Expansion]:
        """Use the request resolver for the model's initial catalog, without loading schemas."""
        return {
            key: expansion for key in self._eligible
            if (expansion := self.resolve(key, selected)) is not None
        }
