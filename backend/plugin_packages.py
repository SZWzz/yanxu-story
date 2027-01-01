"""Signed plugin packages: manifest, archive safety, Ed25519 signature verification.

Why this exists (2026-12-14): the first plugin system loaded any `.py` dropped into
`plugins/` inside the app process. That model cannot answer "who wrote this" or "what
may it touch", and a single typo could take the editor down. From this change on, a
plugin is a `.yxplugin` archive with a manifest and a publisher signature; the app
verifies the archive before it ever runs. Unsigned files are no longer loaded.

Package layout::

    manifest.json
    signature.json
    plugin/…          the plugin's own Python package (entry points here)
    wheels/…          optional offline dependency wheels (installed into its venv)
    README.md / LICENSE

The signature covers the canonical JSON of ``{"manifest": ..., "files": {path: sha256}}``
where ``files`` excludes ``manifest.json`` and ``signature.json`` (the manifest is
covered semantically; reformatting it must not invalidate a package).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from cryptography.exceptions import InvalidSignature
from jsonschema import Draft202012Validator
from jsonschema.exceptions import SchemaError
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from yanxu_plugin_sdk import PackageError as SdkPackageError
from yanxu_plugin_sdk import verify_package as sdk_verify_package

from .path_safety import portable_member

PACKAGE_SUFFIX = ".yxplugin"
# The signature payload format is independent of the manifest schema: bumping the
# manifest must not invalidate packages that were signed under the old payload.
SIGNATURE_SCHEMA = 1
MANIFEST_SCHEMAS = frozenset({1, 2, 3})
MANIFEST_RUNTIMES = ("python", "declarative")
#: 声明式 runtime 禁用权限：任何代码/写/网/存储/供应商密钥读取/Agent工具权限。
DECLARATIVE_FORBIDDEN_SUFFIXES = (
    ".py", ".pyw", ".sh", ".bash", ".zsh", ".bat", ".cmd", ".ps1",
    ".exe", ".dll", ".so", ".dylib", ".js", ".mjs", ".cjs", ".jar", ".class",
)
INSTALL_METADATA_SCHEMA = 1
MAX_PACKAGE_BYTES = 20 * 1024 * 1024
MAX_UNCOMPRESSED_BYTES = 80 * 1024 * 1024
MAX_ENTRIES = 2_000
MAX_FILE_BYTES = 20 * 1024 * 1024
#: Host pages that accept plugin contributions. A slot is content injected into an
#: existing host surface; it never becomes a new workspace page. Keeping the list
#: closed stops a plugin from aiming at a slot the host does not implement.
HOST_SLOTS = frozenset({"composer.dock", "settings.section"})

ALLOWED_PERMISSIONS = frozenset(
    {
        "notes:read",   # host hands hook content to the plugin
        "notes:write",  # host accepts transformed content back
        "network",      # OS confinement allows outbound network
        "storage",      # plugin-private directory
        "log",          # stderr is captured into the server log
        "agent:tools",  # may contribute Agent tools
        "ui:pages",     # may contribute pages/settings
        "story:read",   # may read structured story data through the host API
        "story:propose",  # may stage story proposals (never commit)
        "provider:read",  # may read an allow-listed model provider key via the host API
    }
)
#: 声明式 runtime 必须零权限（不读取任何宿主权限面；代码/写/网/存储/供应商密钥/Agent工具全部禁止）。
DECLARATIVE_FORBIDDEN_PERMISSIONS = ALLOWED_PERMISSIONS
ROOT_FILES = frozenset({"manifest.json", "signature.json"})
ROOT_PREFIXES = ("plugin/", "wheels/", "skills/", "knowledge/")
ROOT_EXTRA = frozenset({"README.md", "README.txt", "LICENSE", "LICENSE.md", "NOTICE"})

_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")
_VERSION_RE = re.compile(r"^[0-9]+(?:\.[0-9]+){1,3}(?:[-+][0-9A-Za-z.-]+)?$")
_ENTRY_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.]*:[A-Za-z_][A-Za-z0-9_]*$")


class PluginPackageError(ValueError):
    """A package the host refuses to run; ``code`` is stable for the HTTP layer."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PluginPageSpec:
    id: str
    title: str
    nav: str
    layout: dict[str, Any]
    permissions: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "nav": self.nav,
            "layout": self.layout,
            "permissions": list(self.permissions),
        }


@dataclass(frozen=True)
class PluginToolSpec:
    name: str
    title: str
    description: str
    input_schema: dict[str, Any]
    access: str
    risk: str
    timeout_seconds: float

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "title": self.title,
            "description": self.description,
            "input_schema": self.input_schema,
            "access": self.access,
            "risk": self.risk,
            "timeout_seconds": self.timeout_seconds,
        }


@dataclass(frozen=True)
class PluginSlotSpec:
    """One contribution into an existing host surface (composer dock, settings)."""

    id: str
    slot: str
    title: str
    layout: dict[str, Any]
    permissions: tuple[str, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "slot": self.slot,
            "title": self.title,
            "layout": self.layout,
            "permissions": list(self.permissions),
        }


@dataclass(frozen=True)
class PluginMaterialFieldSpec:
    key: str
    label: str
    type: str
    options: tuple[str, ...] = ()
    max_length: int | None = None

    def as_dict(self) -> dict[str, Any]:
        result: dict[str, Any] = {"key": self.key, "label": self.label, "type": self.type}
        if self.options:
            result["options"] = list(self.options)
        if self.max_length is not None:
            result["max_length"] = self.max_length
        return result


@dataclass(frozen=True)
class PluginMaterialTypeSpec:
    key: str
    label: str
    base_kind: str
    fields: tuple[PluginMaterialFieldSpec, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "label": self.label,
            "base_kind": self.base_kind,
            "fields": [field.as_dict() for field in self.fields],
        }


@dataclass(frozen=True)
class PluginBlueprintFieldSpec:
    key: str
    label: str
    type: str = "text"

    def as_dict(self) -> dict[str, Any]:
        return {"key": self.key, "label": self.label, "type": self.type}


@dataclass(frozen=True)
class PluginManifest:
    schema: int
    id: str
    name: str
    version: str
    entry: str
    publisher: str
    description: str
    permissions: tuple[str, ...]
    python: str
    homepage: str
    tools: tuple[PluginToolSpec, ...] = ()
    pages: tuple[PluginPageSpec, ...] = ()
    slots: tuple[PluginSlotSpec, ...] = ()
    settings_schema: dict[str, Any] | None = None
    runtime: str = "python"
    mounted_skills: tuple[dict[str, Any], ...] = ()
    mounted_knowledge: tuple[dict[str, Any], ...] = ()
    material_types: tuple[PluginMaterialTypeSpec, ...] = ()
    blueprint_fields: tuple[PluginBlueprintFieldSpec, ...] = ()

    @property
    def is_declarative(self) -> bool:
        return self.runtime == "declarative"

    def as_dict(self) -> dict[str, Any]:
        return {
            "schema": self.schema,
            "runtime": self.runtime,
            "id": self.id,
            "name": self.name,
            "version": self.version,
            "entry": self.entry,
            "publisher": self.publisher,
            "description": self.description,
            "permissions": list(self.permissions),
            "python": self.python,
            "homepage": self.homepage,
            "tools": [tool.as_dict() for tool in self.tools],
            "pages": [page.as_dict() for page in self.pages],
            "slots": [slot.as_dict() for slot in self.slots],
            "settings_schema": self.settings_schema,
            "mounted_skills": [dict(item) for item in self.mounted_skills],
            "mounted_knowledge": [dict(item) for item in self.mounted_knowledge],
            "material_types": [item.as_dict() for item in self.material_types],
            "blueprint_fields": [item.as_dict() for item in self.blueprint_fields],
        }


@dataclass(frozen=True)
class VerifiedPackage:
    manifest: PluginManifest
    fingerprint: str
    key_id: str
    public_key_b64: str
    archive: bytes
    files: dict[str, str]

    @property
    def archive_sha256(self) -> str:
        return hashlib.sha256(self.archive).hexdigest()


def canonical_json(value: Any) -> bytes:
    """Stable bytes for signing/verifying. Reformatting a file must not break a signature."""
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode(
        "utf-8"
    )


def parse_manifest(raw: bytes) -> PluginManifest:
    """Public wrapper used by the signing CLI; runtime verification goes through ``verify_package``."""
    return _parse_manifest(raw)[0]


def fingerprint_of(public_key_b64: str) -> str:
    raw = base64.b64decode(public_key_b64)
    return "sha256:" + hashlib.sha256(raw).hexdigest()


def _entry_path(entry: str) -> str:
    module = entry.split(":", 1)[0]
    return module.replace(".", "/")


def _parse_manifest(raw: bytes) -> tuple[PluginManifest, dict[str, Any]]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PluginPackageError("invalid_manifest", "manifest.json 不是合法的 JSON") from exc
    if not isinstance(data, dict):
        raise PluginPackageError("invalid_manifest", "manifest.json 必须是对象")
    schema = data.get("schema")
    if schema not in MANIFEST_SCHEMAS:
        raise PluginPackageError("unsupported_schema", "插件包 schema 版本不受支持")

    def text(key: str, *, required: bool = True, default: str = "") -> str:
        value = data.get(key, default)
        if not isinstance(value, str) or (required and not value.strip()):
            raise PluginPackageError("invalid_manifest", f"manifest 缺少 {key}")
        return value.strip()

    plugin_id = text("id")
    if not _ID_RE.match(plugin_id) or not portable_member(plugin_id):
        raise PluginPackageError("invalid_manifest", "插件 id 只能是小写字母、数字与下划线，且不能是系统保留名")
    version = text("version")
    if not _VERSION_RE.match(version):
        raise PluginPackageError("invalid_manifest", "插件 version 不是合法的版本号")
    raw_runtime = data.get("runtime")
    if raw_runtime is None:
        runtime = "python"
    elif raw_runtime not in MANIFEST_RUNTIMES:
        raise PluginPackageError("invalid_manifest", "runtime 必须是 python 或 declarative")
    else:
        runtime = str(raw_runtime)
    if runtime == "declarative" and schema < 3:
        raise PluginPackageError("invalid_manifest", "declarative runtime 需要 schema 3")
    if runtime == "declarative":
        raw_entry = data.get("entry")
        if raw_entry not in (None, ""):
            raise PluginPackageError("invalid_declarative_plugin", "声明式插件不能声明 entry")
        entry = ""
    else:
        entry = text("entry")
        if not _ENTRY_RE.match(entry):
            raise PluginPackageError("invalid_manifest", "entry 必须是 package.module:Class")

    permissions_value = data.get("permissions", [])
    if not isinstance(permissions_value, list) or not all(
        isinstance(item, str) for item in permissions_value
    ):
        raise PluginPackageError("invalid_manifest", "permissions 必须是字符串数组")
    permissions = tuple(dict.fromkeys(item.strip() for item in permissions_value if item.strip()))
    unknown = sorted(set(permissions) - ALLOWED_PERMISSIONS)
    if unknown:
        raise PluginPackageError("unknown_permission", f"未知权限：{', '.join(unknown)}")
    if "notes:write" in permissions and "notes:read" not in permissions:
        raise PluginPackageError("invalid_manifest", "notes:write 必须同时声明 notes:read")
    if runtime == "declarative":
        forbidden = sorted(set(permissions) & DECLARATIVE_FORBIDDEN_PERMISSIONS)
        if forbidden:
            raise PluginPackageError(
                "invalid_declarative_plugin",
                f"声明式插件不能声明权限：{', '.join(forbidden)}",
            )

    contributes = data.get("contributes")
    if runtime == "declarative" and not isinstance(contributes, dict):
        raise PluginPackageError("invalid_declarative_plugin", "声明式插件必须声明 contributes")
    tools = () if runtime == "declarative" else _parse_tools(contributes, schema=schema, permissions=permissions)
    if runtime == "declarative":
        pages, settings_schema, slots = (), None, ()
    else:
        pages, settings_schema = _parse_pages_and_settings(
            contributes, schema=schema, permissions=permissions
        )
        slots = _parse_slots(
            contributes,
            schema=schema,
            permissions=permissions,
            settings_schema=settings_schema,
        )
    mounted_skills, mounted_knowledge = _parse_declarative_mounts(
        contributes, runtime=runtime, schema=schema
    )
    material_types = _parse_material_types(contributes, schema=schema)
    blueprint_fields = _parse_blueprint_fields(contributes, schema=schema)

    manifest = PluginManifest(
        schema=schema,
        id=plugin_id,
        name=text("name"),
        version=version,
        entry=entry,
        publisher=text("publisher"),
        description=text("description", required=False),
        permissions=permissions,
        python=text("python", required=False, default=">=3.11"),
        homepage=text("homepage", required=False),
        tools=tools,
        pages=pages,
        slots=slots,
        settings_schema=settings_schema,
        runtime=runtime,
        mounted_skills=mounted_skills,
        mounted_knowledge=mounted_knowledge,
        material_types=material_types,
        blueprint_fields=blueprint_fields,
    )
    return manifest, data


def _parse_declarative_mounts(
    contributes: Any, *, runtime: str = "python", schema: int = 3
) -> tuple[tuple[dict[str, Any], ...], tuple[dict[str, Any], ...]]:
    """Parse read-only ``contributes.skills`` / ``contributes.knowledge`` mounts.

    Schema 3 makes these available to both runtimes. Schema 1/2 manifests that
    declare mounts are refused so an older package cannot smuggle new behavior.
    """
    source = contributes if isinstance(contributes, dict) else {}

    def _parse_list(field: str, allowed_suffixes: tuple[str, ...]) -> tuple[dict[str, Any], ...]:
        raw = source.get(field)
        if raw is None:
            return ()
        if schema < 3:
            raise PluginPackageError("invalid_manifest", f"contributes.{field} 需要 schema 3")
        if not isinstance(raw, list):
            raise PluginPackageError("invalid_manifest", f"contributes.{field} 必须是数组")
        items: list[dict[str, Any]] = []
        seen: set[str] = set()
        for index, entry in enumerate(raw):
            if not isinstance(entry, dict):
                raise PluginPackageError("invalid_manifest", f"contributes.{field}[{index}] 必须是对象")
            name = entry.get("name")
            path = entry.get("path")
            if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9_\-]{1,63}$", name):
                raise PluginPackageError("invalid_manifest", f"contributes.{field}[{index}].name 不合法")
            if name in seen:
                raise PluginPackageError("invalid_manifest", f"contributes.{field} 名称重复：{name}")
            seen.add(name)
            if (
                not isinstance(path, str)
                or not path.startswith(f"{field}/")
                or ".." in path.split("/")
                or "\\" in path
                or any(part.startswith(".") for part in path.split("/"))
            ):
                raise PluginPackageError(
                    "invalid_manifest",
                    f"contributes.{field}[{index}].path 必须是包内 {field}/ 相对路径",
                )
            if not path.lower().endswith(allowed_suffixes):
                raise PluginPackageError(
                    "invalid_manifest", f"contributes.{field}[{index}].path 扩展名不受支持"
                )
            item: dict[str, Any] = {"name": name, "path": path}
            title = entry.get("title")
            if title is not None:
                if not isinstance(title, str) or len(title.strip()) > 80:
                    raise PluginPackageError("invalid_manifest", f"contributes.{field}[{index}].title 不合法")
                item["title"] = title.strip() or name
            items.append(item)
        return tuple(items)

    return (
        _parse_list("skills", (".md",)),
        _parse_list("knowledge", (".md", ".json")),
    )


MATERIAL_TYPE_MAX_PER_PLUGIN = 8
MATERIAL_TYPE_FIELD_MAX_PER_TYPE = 20
MATERIAL_FIELD_TYPES = ("text", "number", "select", "boolean")
BLUEPRINT_FIELDS_MAX_PER_PLUGIN = 8
_KEY_RE = re.compile(r"^[a-z][a-z0-9_]{1,63}$")


def _parse_v3_only_contributes(contributes: Any, schema: int) -> dict[str, Any]:
    if contributes is None:
        return {}
    if schema < 2:
        raise PluginPackageError("invalid_manifest", "contributes 需要 schema 2")
    if not isinstance(contributes, dict):
        raise PluginPackageError("invalid_manifest", "contributes 必须是对象")
    return contributes


def _parse_material_types(
    contributes: Any, *, schema: int
) -> tuple[PluginMaterialTypeSpec, ...]:
    source = _parse_v3_only_contributes(contributes, schema)
    raw = source.get("material_types")
    if raw is None:
        return ()
    if schema < 3:
        raise PluginPackageError("invalid_manifest", "contributes.material_types 需要 schema 3")
    if not isinstance(raw, list):
        raise PluginPackageError("invalid_manifest", "contributes.material_types 必须是数组")
    if len(raw) > MATERIAL_TYPE_MAX_PER_PLUGIN:
        raise PluginPackageError(
            "invalid_manifest",
            f"单个插件最多声明 {MATERIAL_TYPE_MAX_PER_PLUGIN} 个资料类型",
        )
    from .story_material_type_rules import MATERIAL_BASE_KINDS, normalize_type_label, reserved_type_labels

    types: list[PluginMaterialTypeSpec] = []
    seen_keys: set[str] = set()
    seen_labels: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise PluginPackageError("invalid_manifest", f"contributes.material_types[{index}] 必须是对象")
        key = item.get("key")
        if not isinstance(key, str) or not _KEY_RE.match(key):
            raise PluginPackageError("invalid_manifest", f"material_types[{index}].key 不合法")
        if key in seen_keys:
            raise PluginPackageError("invalid_manifest", f"material_types key 重复：{key}")
        seen_keys.add(key)
        label = item.get("label")
        if not isinstance(label, str) or not label.strip():
            raise PluginPackageError("invalid_manifest", f"material_types[{index}].label 不合法")
        label = label.strip()
        if len(label) > 40 or normalize_type_label(label) in reserved_type_labels():
            raise PluginPackageError("invalid_manifest", f"material_types[{index}].label 被占用或过长")
        if normalize_type_label(label) in seen_labels:
            raise PluginPackageError("invalid_manifest", f"material_types label 重复：{label}")
        seen_labels.add(normalize_type_label(label))
        base_kind = item.get("base_kind", "generic")
        if not isinstance(base_kind, str) or base_kind not in MATERIAL_BASE_KINDS:
            raise PluginPackageError("invalid_manifest", f"material_types[{index}].base_kind 不受支持")
        raw_fields = item.get("fields", [])
        if not isinstance(raw_fields, list):
            raise PluginPackageError("invalid_manifest", f"material_types[{index}].fields 必须是数组")
        if len(raw_fields) > MATERIAL_TYPE_FIELD_MAX_PER_TYPE:
            raise PluginPackageError(
                "invalid_manifest",
                f"每个资料类型最多 {MATERIAL_TYPE_FIELD_MAX_PER_TYPE} 个字段",
            )
        fields: list[PluginMaterialFieldSpec] = []
        seen_fields: set[str] = set()
        for field_index, raw_field in enumerate(raw_fields):
            if not isinstance(raw_field, dict):
                raise PluginPackageError("invalid_manifest", f"material_types[{index}].fields[{field_index}] 必须是对象")
            field_key = raw_field.get("key")
            if not isinstance(field_key, str) or not _KEY_RE.match(field_key):
                raise PluginPackageError("invalid_manifest", f"material_types[{index}].fields[{field_index}].key 不合法")
            if field_key in seen_fields:
                raise PluginPackageError("invalid_manifest", f"material_types[{index}] 字段 key 重复：{field_key}")
            seen_fields.add(field_key)
            field_label = raw_field.get("label")
            if not isinstance(field_label, str) or not field_label.strip() or len(field_label.strip()) > 80:
                raise PluginPackageError("invalid_manifest", f"material_types[{index}].fields[{field_index}].label 不合法")
            field_type = raw_field.get("type", "text")
            if field_type not in MATERIAL_FIELD_TYPES:
                raise PluginPackageError(
                    "invalid_manifest",
                    f"material_types[{index}].fields[{field_index}].type 必须是 text/number/select/boolean",
                )
            options: tuple[str, ...] = ()
            if field_type == "select":
                raw_options = raw_field.get("options")
                if (
                    not isinstance(raw_options, list)
                    or not raw_options
                    or not all(isinstance(option, str) and option.strip() and len(option.strip()) <= 80 for option in raw_options)
                ):
                    raise PluginPackageError(
                        "invalid_manifest", "select 字段必须给出非空 options"
                    )
                cleaned = tuple(dict.fromkeys(option.strip() for option in raw_options))
                if len(cleaned) > 50:
                    raise PluginPackageError("invalid_manifest", "select 字段 options 过多")
                options = cleaned
            elif raw_field.get("options") is not None:
                raise PluginPackageError("invalid_manifest", "options 只适用于 select 字段")
            max_length = raw_field.get("max_length")
            if max_length is not None:
                if field_type != "text" and field_type != "number" and field_type != "boolean":
                    raise PluginPackageError("invalid_manifest", "max_length 只适用于文本字段")
                if isinstance(max_length, bool) or not isinstance(max_length, int) or not 1 <= max_length <= 4000:
                    raise PluginPackageError("invalid_manifest", "max_length 必须在 1–4000 之间")
            fields.append(PluginMaterialFieldSpec(
                key=field_key,
                label=field_label.strip(),
                type=field_type,
                options=options,
                max_length=max_length if field_type == "text" else None,
            ))
        types.append(PluginMaterialTypeSpec(
            key=key, label=label, base_kind=str(base_kind), fields=tuple(fields)
        ))
    return tuple(types)


def _parse_blueprint_fields(
    contributes: Any, *, schema: int
) -> tuple[PluginBlueprintFieldSpec, ...]:
    source = _parse_v3_only_contributes(contributes, schema)
    raw = source.get("blueprint_fields")
    if raw is None:
        return ()
    if schema < 3:
        raise PluginPackageError("invalid_manifest", "contributes.blueprint_fields 需要 schema 3")
    if not isinstance(raw, list):
        raise PluginPackageError("invalid_manifest", "contributes.blueprint_fields 必须是数组")
    if len(raw) > BLUEPRINT_FIELDS_MAX_PER_PLUGIN:
        raise PluginPackageError(
            "invalid_manifest",
            f"单个插件最多声明 {BLUEPRINT_FIELDS_MAX_PER_PLUGIN} 个蓝图字段",
        )
    specs: list[PluginBlueprintFieldSpec] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            raise PluginPackageError("invalid_manifest", f"contributes.blueprint_fields[{index}] 必须是对象")
        key = item.get("key")
        if not isinstance(key, str) or not _KEY_RE.match(key):
            raise PluginPackageError("invalid_manifest", f"blueprint_fields[{index}].key 不合法")
        if key in seen:
            raise PluginPackageError("invalid_manifest", f"blueprint_fields key 重复：{key}")
        seen.add(key)
        label = item.get("label", key)
        if not isinstance(label, str) or not label.strip() or len(label.strip()) > 80:
            raise PluginPackageError("invalid_manifest", f"blueprint_fields[{index}].label 不合法")
        field_type = item.get("type", "text")
        if field_type not in {"text", "short_string_list"}:
            raise PluginPackageError("invalid_manifest", f"blueprint_fields[{index}].type 不受支持")
        specs.append(PluginBlueprintFieldSpec(key=key, label=label.strip(), type=field_type))
    return tuple(specs)


def _parse_tools(
    contributes: Any, *, schema: int, permissions: tuple[str, ...]
) -> tuple[PluginToolSpec, ...]:
    if contributes is None:
        return ()
    if schema < 2:
        raise PluginPackageError("invalid_manifest", "contributes 需要 schema 2")
    if not isinstance(contributes, dict):
        raise PluginPackageError("invalid_manifest", "contributes 必须是对象")
    raw_tools = contributes.get("tools", [])
    if not isinstance(raw_tools, list):
        raise PluginPackageError("invalid_manifest", "contributes.tools 必须是数组")
    if raw_tools and "agent:tools" not in permissions:
        raise PluginPackageError("invalid_manifest", "声明工具必须同时申请 agent:tools 权限")

    tools: list[PluginToolSpec] = []
    seen: set[str] = set()
    for item in raw_tools:
        if not isinstance(item, dict):
            raise PluginPackageError("invalid_manifest", "contributes.tools 里有非对象条目")
        name = item.get("name")
        if not isinstance(name, str) or not re.match(r"^[a-z][a-z0-9_]{1,40}$", name):
            raise PluginPackageError("invalid_manifest", "工具名只能是小写字母、数字与下划线（2–41 字符）")
        if name in seen:
            raise PluginPackageError("invalid_manifest", f"工具名重复：{name}")
        seen.add(name)
        description = item.get("description")
        if not isinstance(description, str) or not description.strip():
            raise PluginPackageError("invalid_manifest", f"工具 {name} 缺少 description")
        title = item.get("title", name)
        if not isinstance(title, str):
            raise PluginPackageError("invalid_manifest", f"工具 {name} 的 title 必须是字符串")
        input_schema = item.get("input_schema")
        if not isinstance(input_schema, dict) or input_schema.get("type") != "object":
            raise PluginPackageError("invalid_manifest", f"工具 {name} 的 input_schema 必须是 type=object 的 JSON Schema")
        try:
            Draft202012Validator.check_schema(input_schema)
        except SchemaError as exc:
            raise PluginPackageError("invalid_manifest", f"工具 {name} 的 input_schema 不合法：{exc.message}") from exc
        access = item.get("access", "read")
        if access != "read":
            # Phase 1 only ships read-only tools; propose/write arrive in phase 4.
            raise PluginPackageError("invalid_manifest", f"工具 {name}：第一版只允许 access=read")
        risk = item.get("risk", "low")
        if risk != "low":
            raise PluginPackageError("invalid_manifest", f"工具 {name}：只读工具必须是 risk=low")
        if item.get("requires_approval") is True:
            raise PluginPackageError("invalid_manifest", f"工具 {name}：只读工具不需要审批")
        timeout = item.get("timeout_seconds", 10)
        if not isinstance(timeout, (int, float)) or not 1 <= float(timeout) <= 30:
            raise PluginPackageError("invalid_manifest", f"工具 {name} 的 timeout_seconds 必须在 1–30 之间")
        tools.append(PluginToolSpec(
            name=name,
            title=title.strip() or name,
            description=description.strip(),
            input_schema=input_schema,
            access="read",
            risk="low",
            timeout_seconds=float(timeout),
        ))
    return tuple(tools)



def _parse_pages_and_settings(
    contributes: Any, *, schema: int, permissions: tuple[str, ...]
) -> tuple[tuple[PluginPageSpec, ...], dict[str, Any] | None]:
    if contributes is None:
        return (), None
    if schema < 2:
        raise PluginPackageError("invalid_manifest", "contributes 需要 schema 2")
    if not isinstance(contributes, dict):
        raise PluginPackageError("invalid_manifest", "contributes 必须是对象")
    raw_pages = contributes.get("pages", [])
    if not isinstance(raw_pages, list):
        raise PluginPackageError("invalid_manifest", "contributes.pages 必须是数组")
    if raw_pages and "ui:pages" not in permissions:
        raise PluginPackageError("invalid_manifest", "声明页面必须同时申请 ui:pages 权限")

    pages: list[PluginPageSpec] = []
    seen: set[str] = set()
    for item in raw_pages:
        if not isinstance(item, dict):
            raise PluginPackageError("invalid_manifest", "contributes.pages 里有非对象条目")
        page_id = item.get("id")
        if not isinstance(page_id, str) or not re.match(r"^[a-z][a-z0-9_]{1,40}$", page_id):
            raise PluginPackageError("invalid_manifest", "页面 id 只能是小写字母、数字与下划线（2–41 字符）")
        if page_id in seen:
            raise PluginPackageError("invalid_manifest", f"页面 id 重复：{page_id}")
        seen.add(page_id)
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise PluginPackageError("invalid_manifest", f"页面 {page_id} 缺少 title")
        nav = item.get("nav", "workspace")
        if nav not in {"workspace", "settings"}:
            raise PluginPackageError("invalid_manifest", f"页面 {page_id}：nav 只能是 workspace 或 settings")
        layout = item.get("layout")
        if not isinstance(layout, dict) or layout.get("kind") not in {"markdown", "list", "dashboard", "iframe"}:
            raise PluginPackageError(
                "invalid_manifest",
                f"页面 {page_id} 的 layout.kind 必须是 markdown/list/dashboard/iframe",
            )
        if layout.get("kind") == "iframe":
            entry = layout.get("entry", f"pages/{page_id}/index.html")
            if not isinstance(entry, str) or not entry or entry.startswith("/") or ".." in entry.split("/"):
                raise PluginPackageError("invalid_manifest", f"页面 {page_id} 的 iframe entry 必须是包内相对路径")
            layout = {**layout, "entry": entry}
        page_permissions = item.get("permissions", [])
        if not isinstance(page_permissions, list) or not all(
            isinstance(value, str) and value in ALLOWED_PERMISSIONS for value in page_permissions
        ):
            raise PluginPackageError("invalid_manifest", f"页面 {page_id} 的 permissions 不合法")
        pages.append(PluginPageSpec(
            id=page_id,
            title=title.strip(),
            nav=nav,
            layout=layout,
            permissions=tuple(page_permissions),
        ))

    settings = contributes.get("settings")
    settings_schema: dict[str, Any] | None = None
    if settings is not None:
        if "ui:pages" not in permissions:
            raise PluginPackageError("invalid_manifest", "声明设置必须同时申请 ui:pages 权限")
        if not isinstance(settings, dict) or not isinstance(settings.get("schema"), dict):
            raise PluginPackageError("invalid_manifest", "contributes.settings.schema 必须是 JSON Schema 对象")
        settings_schema = settings["schema"]
        if settings_schema.get("type") != "object":
            raise PluginPackageError("invalid_manifest", "contributes.settings.schema 必须是 type=object")
        try:
            Draft202012Validator.check_schema(settings_schema)
        except SchemaError as exc:
            raise PluginPackageError("invalid_manifest", f"设置 schema 不合法：{exc.message}") from exc
    return tuple(pages), settings_schema


def _parse_slots(
    contributes: Any,
    *,
    schema: int,
    permissions: tuple[str, ...],
    settings_schema: dict[str, Any] | None,
) -> tuple[PluginSlotSpec, ...]:
    """Validate ``contributes.slots``: content for a page the host already owns.

    A slot never renders plugin HTML: ``readout`` describes a compact status line the
    host fetches from ``layout.route`` (a plugin-relative HTTP path) and renders its
    ``text`` field; ``settings`` points at the plugin's JSON-Schema settings form.
    """
    if contributes is None:
        return ()
    if schema < 2:
        raise PluginPackageError("invalid_manifest", "contributes 需要 schema 2")
    if not isinstance(contributes, dict):
        raise PluginPackageError("invalid_manifest", "contributes 必须是对象")
    raw_slots = contributes.get("slots", [])
    if not isinstance(raw_slots, list):
        raise PluginPackageError("invalid_manifest", "contributes.slots 必须是数组")
    if raw_slots and "ui:pages" not in permissions:
        raise PluginPackageError("invalid_manifest", "声明插槽必须同时申请 ui:pages 权限")

    slots: list[PluginSlotSpec] = []
    seen: set[str] = set()
    for item in raw_slots:
        if not isinstance(item, dict):
            raise PluginPackageError("invalid_manifest", "contributes.slots 里有非对象条目")
        slot_id = item.get("id")
        if not isinstance(slot_id, str) or not re.match(r"^[a-z][a-z0-9_]{1,40}$", slot_id):
            raise PluginPackageError("invalid_manifest", "插槽 id 只能是小写字母、数字与下划线（2–41 字符）")
        if slot_id in seen:
            raise PluginPackageError("invalid_manifest", f"插槽 id 重复：{slot_id}")
        seen.add(slot_id)
        target = item.get("slot")
        if not isinstance(target, str) or target not in HOST_SLOTS:
            raise PluginPackageError(
                "invalid_manifest",
                f"插槽 {slot_id}：未知的宿主插槽（支持：{', '.join(sorted(HOST_SLOTS))}）",
            )
        title = item.get("title")
        if not isinstance(title, str) or not title.strip():
            raise PluginPackageError("invalid_manifest", f"插槽 {slot_id} 缺少 title")
        layout = item.get("layout")
        if not isinstance(layout, dict):
            raise PluginPackageError("invalid_manifest", f"插槽 {slot_id} 的 layout 必须是对象")
        kind = layout.get("kind")
        if kind == "readout":
            route = layout.get("route")
            if (
                not isinstance(route, str)
                or not route.startswith("/")
                or route.startswith("//")
                or ".." in route.split("/")
                or "://" in route
                or "?" in route
                or "#" in route
                or any(char.isspace() for char in route)
            ):
                raise PluginPackageError(
                    "invalid_manifest", f"插槽 {slot_id} 的 layout.route 必须是插件内的相对路径"
                )
            layout = {"kind": "readout", "route": route}
        elif kind == "settings":
            if settings_schema is None:
                raise PluginPackageError(
                    "invalid_manifest", f"插槽 {slot_id}：settings 布局要求插件同时声明 contributes.settings"
                )
            layout = {"kind": "settings"}
        else:
            raise PluginPackageError(
                "invalid_manifest", f"插槽 {slot_id} 的 layout.kind 必须是 readout/settings"
            )
        if target == "settings.section" and kind != "settings":
            raise PluginPackageError(
                "invalid_manifest", f"插槽 {slot_id}：settings.section 只接受 settings 布局"
            )
        if target == "composer.dock" and kind != "readout":
            raise PluginPackageError(
                "invalid_manifest", f"插槽 {slot_id}：composer.dock 只接受 readout 布局"
            )
        slot_permissions = item.get("permissions", [])
        if not isinstance(slot_permissions, list) or not all(
            isinstance(value, str) and value in ALLOWED_PERMISSIONS for value in slot_permissions
        ):
            raise PluginPackageError("invalid_manifest", f"插槽 {slot_id} 的 permissions 不合法")
        slots.append(PluginSlotSpec(
            id=slot_id,
            slot=target,
            title=title.strip(),
            layout=layout,
            permissions=tuple(slot_permissions),
        ))
    return tuple(slots)


def _read_files(archive: zipfile.ZipFile) -> tuple[dict[str, str], list[str]]:
    """Validate every member and return ``path -> sha256`` plus the member order."""
    if len(archive.infolist()) > MAX_ENTRIES:
        raise PluginPackageError("too_large", "插件包文件数过多")
    total = 0
    hashes: dict[str, str] = {}
    names: list[str] = []
    portable_names: set[str] = set()
    for info in archive.infolist():
        name = info.filename
        if info.is_dir():
            continue
        if not portable_member(name) or info.orig_filename != name:
            raise PluginPackageError("unsafe_path", f"插件包含不安全路径：{name}")
        if info.flag_bits & 0x1:
            raise PluginPackageError("encrypted_archive", "不支持加密的插件包")
        mode = (info.external_attr >> 16) & 0o170000
        if mode == 0o120000:
            raise PluginPackageError("unsafe_path", "插件包不能包含符号链接")
        total += info.file_size
        if info.file_size > MAX_FILE_BYTES or total > MAX_UNCOMPRESSED_BYTES:
            raise PluginPackageError("too_large", "插件包解压后过大")
        if name.casefold() in portable_names:
            raise PluginPackageError("duplicate_entry", f"插件包有重复条目：{name}")
        portable_names.add(name.casefold())
        if not (name in ROOT_FILES or name in ROOT_EXTRA or name.startswith(ROOT_PREFIXES)):
            raise PluginPackageError("unsafe_path", f"插件包里有不允许的顶层文件：{name}")
        if name.startswith("wheels/") and not name.lower().endswith(".whl"):
            raise PluginPackageError("unsafe_path", f"wheels/ 目录只允许 .whl 文件：{name}")
        if any(part.startswith(".") for part in name.split("/")):
            raise PluginPackageError("unsafe_path", f"插件包不能包含隐藏文件：{name}")
        if name.startswith(("skills/", "knowledge/")) and name.lower().endswith(DECLARATIVE_FORBIDDEN_SUFFIXES):
            raise PluginPackageError("executable_not_allowed", f"skills/knowledge 不允许可执行文件：{name}")
        hashes[name] = hashlib.sha256(archive.read(info)).hexdigest()
        names.append(name)
    return hashes, names


def _load_signature(raw: bytes) -> dict[str, str]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise PluginPackageError("missing_signature", "signature.json 无法解析") from exc
    if not isinstance(data, dict):
        raise PluginPackageError("missing_signature", "signature.json 必须是对象")
    if data.get("algorithm") != "ed25519":
        raise PluginPackageError("invalid_signature", "只支持 ed25519 签名")
    for key in ("public_key", "signature"):
        if not isinstance(data.get(key), str) or not data[key]:
            raise PluginPackageError("invalid_signature", f"signature.json 缺少 {key}")
    return {
        "public_key": data["public_key"],
        "signature": data["signature"],
        "key_id": str(data.get("key_id") or ""),
        "signed_at": str(data.get("signed_at") or ""),
    }


def verify_package(archive_bytes: bytes) -> VerifiedPackage:
    if len(archive_bytes) > MAX_PACKAGE_BYTES:
        raise PluginPackageError("too_large", "插件包超过 20 MB")
    try:
        probe = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise PluginPackageError("invalid_archive", "不是有效的插件包（zip）") from exc
    with probe:
        names = {info.filename for info in probe.infolist()}
        if "manifest.json" not in names:
            raise PluginPackageError("missing_manifest", "插件包缺少 manifest.json")
        if "signature.json" not in names:
            raise PluginPackageError("missing_signature", "插件包没有签名，拒绝安装")
        manifest, manifest_raw = _parse_manifest(probe.read("manifest.json"))

    # The shared SDK is the authority for legacy Python (schema 1/2) packages.
    # SDK 0.2.0 predates schema 3, entry-less declarative manifests, and schema 3
    # skills/knowledge mounts, so schema 3 packages use the same Ed25519 payload
    # and archive rules implemented below (same signature schema 1).
    if not manifest.is_declarative and manifest.schema < 3:
        try:
            sdk_verify_package(archive_bytes)
        except SdkPackageError as exc:
            raise PluginPackageError(exc.code, str(exc)) from exc
    try:
        archive = zipfile.ZipFile(io.BytesIO(archive_bytes))
    except zipfile.BadZipFile as exc:
        raise PluginPackageError("invalid_archive", "不是有效的插件包（zip）") from exc

    with archive:
        hashes, _ = _read_files(archive)
        signature = _load_signature(archive.read("signature.json"))

    if manifest.is_declarative:
        for path in hashes:
            if path.startswith(("plugin/", "wheels/")):
                raise PluginPackageError(
                    "invalid_declarative_plugin",
                    f"声明式插件不能包含代码目录：{path}",
                )
            if path.startswith(("skills/", "knowledge/")) and path.lower().endswith(DECLARATIVE_FORBIDDEN_SUFFIXES):
                raise PluginPackageError(
                    "invalid_declarative_plugin",
                    f"声明式插件不能包含可执行文件：{path}",
                )
        for mount in (*manifest.mounted_skills, *manifest.mounted_knowledge):
            if mount["path"] not in hashes:
                raise PluginPackageError(
                    "invalid_declarative_plugin",
                    f"声明的只读资源不存在：{mount['path']}",
                )
    else:
        for mount in (*manifest.mounted_skills, *manifest.mounted_knowledge):
            if mount["path"] not in hashes:
                raise PluginPackageError(
                    "invalid_manifest",
                    f"声明的只读资源不存在：{mount['path']}",
                )
        # The entry point has to exist as a module (package or plain module).
        entry_path = _entry_path(manifest.entry)
        if (
            f"{entry_path}.py" not in hashes
            and f"{entry_path}/__init__.py" not in hashes
        ):
            raise PluginPackageError("entry_missing", f"entry 指向的模块不存在：{entry_path}")

    fingerprint = _verify_signature(signature, manifest_raw, hashes)
    return VerifiedPackage(
        manifest=manifest,
        fingerprint=fingerprint,
        key_id=signature["key_id"] or fingerprint,
        public_key_b64=signature["public_key"],
        archive=archive_bytes,
        files=hashes,
    )


def _verify_signature(
    signature: dict[str, str], manifest_raw: dict[str, Any], hashes: dict[str, str],
) -> str:
    payload = {
        "schema": SIGNATURE_SCHEMA,
        "manifest": manifest_raw,
        "files": {path: digest for path, digest in hashes.items()
                  if path not in ("manifest.json", "signature.json")},
    }
    try:
        public_key = Ed25519PublicKey.from_public_bytes(
            base64.b64decode(signature["public_key"], validate=True)
        )
        public_key.verify(
            base64.b64decode(signature["signature"], validate=True),
            canonical_json(payload),
        )
    except (InvalidSignature, ValueError) as exc:
        raise PluginPackageError("invalid_signature", "签名校验失败：包内容或清单被改过") from exc

    fingerprint = fingerprint_of(signature["public_key"])
    if signature["key_id"] and signature["key_id"] != fingerprint:
        raise PluginPackageError("invalid_signature", "签名里的 key_id 与公钥指纹不一致")

    return fingerprint


def verify_installed_copy(
    directory: Path, manifest: PluginManifest, fingerprint: str, public_key: str | None
) -> None:
    """Recheck the actual read-only worker copy. Never take the install ledger as proof."""
    if not public_key:
        raise PluginPackageError("untrusted_publisher", "此设备未信任该发布者，请重新核对插件包。")
    try:
        current, raw = _parse_manifest((directory / "manifest.json").read_bytes())
        signature = _load_signature((directory / "signature.json").read_bytes())
    except OSError as exc:
        raise PluginPackageError("missing_signature", "缺少插件清单或签名，请重新安装。") from exc
    if current != manifest or signature["public_key"] != public_key:
        raise PluginPackageError("invalid_signature", "插件清单或签名已改动，请重新安装。")
    hashes = {
        path.relative_to(directory).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in directory.rglob("*")
        if path.is_file() and path != directory / ".installed.json"
    }
    if _verify_signature(signature, raw, hashes) != fingerprint:
        raise PluginPackageError("invalid_signature", "已安装插件的发布者指纹已改动。")


def read_package(path: str | Path) -> VerifiedPackage:
    source = Path(path)
    try:
        size = source.stat().st_size
    except OSError as exc:
        raise PluginPackageError("missing_package", f"读不到插件包：{source.name}") from exc
    if size > MAX_PACKAGE_BYTES:
        raise PluginPackageError("too_large", "插件包超过 20 MB")
    return verify_package(source.read_bytes())


def installed_metadata(verified: VerifiedPackage) -> dict[str, Any]:
    return {
        "schema": INSTALL_METADATA_SCHEMA,
        "manifest": verified.manifest.as_dict(),
        "fingerprint": verified.fingerprint,
        "public_key": verified.public_key_b64,
        "archive_sha256": verified.archive_sha256,
        "files": verified.files,
    }


def extract_verified(verified: VerifiedPackage, target: Path) -> dict[str, Any]:
    """Write a verified archive to ``target`` atomically, never overwriting an install."""
    if target.exists():
        raise PluginPackageError("already_installed", f"插件 {verified.manifest.id} 已经安装")
    staging = target.parent / f".{target.name}.install-{hashlib.sha256(verified.archive).hexdigest()[:12]}"
    if staging.exists():
        raise PluginPackageError("install_in_progress", "同一插件包正在安装")
    staging.mkdir(parents=True)
    try:
        with zipfile.ZipFile(io.BytesIO(verified.archive)) as archive:
            for info in archive.infolist():
                if info.is_dir():
                    continue
                destination = staging / info.filename
                destination.parent.mkdir(parents=True, exist_ok=True)
                destination.write_bytes(archive.read(info))
        (staging / ".installed.json").write_text(
            json.dumps(installed_metadata(verified), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        staging.rename(target)
    except Exception:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    return installed_metadata(verified)
