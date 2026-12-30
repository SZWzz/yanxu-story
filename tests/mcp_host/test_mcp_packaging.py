"""YMC07：备份/恢复/删除覆盖 grant、秘密不进备份、子任务不继承外部写。

备份把 `agent.sqlite3` 整库带上，所以项目 grant 天然随项目走；秘密在用户级加密命名空间，
**不能**被备份带走。子任务沿用既有只读子集政策：外部写永远不进孩子。
"""

from __future__ import annotations

import json
import sys
import zipfile
from pathlib import Path

import pytest

from child_process import child_interpreter  # noqa: E402
from backend import mcp_grants, mcp_secrets, mcp_settings
from backend.agent_tool_contracts import RawArgumentContract, ToolDefinition
from backend.agent_tools import AgentToolRegistry
from backend.story_state import StoryStateStore
from backend.story_backup import BackupError, create_story_backup, restore_story_backup
from backend.agent_child_policy import readonly_tool_subset

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_mcp_settle_approval import _record  # noqa: E402

SENTINEL = "backup-sentinel-secret-7c1f"


def _project(tmp_path):
    state = tmp_path / "state"
    state.mkdir(exist_ok=True)
    mcp_settings.create_server(
        {
            "server_id": "demo",
            "display_name": "Demo",
            "transport": "stdio",
            "protocol": "2025-11-25",
            "command": child_interpreter(),
            "args": ["-c", "pass"],
            "secret_env": ["DEMO_TOKEN"],
            "secrets": {"DEMO_TOKEN": SENTINEL},
        }
    )
    store = StoryStateStore(tmp_path / "vault", project_id="alpha")
    store.get_project()
    mcp_grants.put_project_grant(
        store,
        "alpha",
        "demo",
        expected_revision=0,
        enabled=True,
        bindings=[
            {"remote_name": "echo", "effects": ["read"]},
            {"remote_name": "bump", "effects": ["write"], "execution_mode": "sequential"},
        ],
    )
    notes = tmp_path / "notes"
    notes.mkdir()
    return store, notes


def test_a_project_backup_carries_the_grant_but_never_the_secret(tmp_path) -> None:
    store, notes = _project(tmp_path)
    backup = create_story_backup(store, notes, tmp_path / "alpha.zip")

    with zipfile.ZipFile(backup) as archive:
        manifest = json.loads(archive.read("manifest.json"))
        assert manifest["counts"]["agent_v2_mcp_bindings"] == 1
        for name in archive.namelist():
            if name.endswith("/"):
                continue
            assert SENTINEL.encode() not in archive.read(name), f"secret leaked into {name}"

    restored_root = tmp_path / "restored"
    restore_story_backup(backup, restored_root, project_id="alpha")
    restored = StoryStateStore(restored_root, project_id="alpha")
    grant = mcp_grants.get_project_grant(restored, "alpha", "demo")
    assert grant is not None and grant.enabled is True
    assert {item["remote_name"] for item in grant.bindings} == {"echo", "bump"}


def test_a_secret_store_inside_the_vault_is_refused_before_archiving(tmp_path, monkeypatch) -> None:
    store, notes = _project(tmp_path)
    inside = notes / ".storyide" / "mcp-secrets.json"
    monkeypatch.setenv("STORYIDE_MCP_SECRETS_FILE", str(inside))
    inside.parent.mkdir(parents=True, exist_ok=True)
    inside.write_text("{}", encoding="utf-8")

    with pytest.raises(BackupError) as refusal:
        create_story_backup(store, notes, tmp_path / "leaky.zip")

    assert "STORYIDE_MCP_SECRETS_FILE" in str(refusal.value)
    assert not (tmp_path / "leaky.zip").exists()


def test_deleting_a_project_removes_its_grant_rows(tmp_path) -> None:
    from backend.agent_database import delete_agent_project_rows

    store, _notes = _project(tmp_path)

    deleted = delete_agent_project_rows(store.agent_db_path, "alpha")

    assert deleted.get("agent_v2_mcp_bindings") == 1
    assert mcp_grants.get_project_grant(store, "alpha", "demo") is None


def test_child_tool_subset_never_inherits_external_writes(tmp_path) -> None:
    """孩子沿用既有只读隔离政策：外部 MCP（无论读写）都不进子任务工具集。"""

    _record(tmp_path)
    contract = RawArgumentContract(
        schema=lambda: {"type": "object"},
        validate=lambda arguments: dict(arguments),
        version="sha256:test",
    )
    read_tool = ToolDefinition(
        name="mcp.demo.echo.aaaa",
        description="read",
        category="mcp.external",
        access="read",
        handler=lambda *_args: {},
        side_effects=("mcp_external", "effect:read"),
        raw_arguments=contract,
    )
    write_tool = ToolDefinition(
        name="mcp.demo.bump.bbbb",
        description="write",
        category="mcp.external",
        access="mutate",
        handler=lambda *_args: {},
        requires_approval=True,
        side_effects=("mcp_external", "effect:write"),
        raw_arguments=contract,
    )
    registry = AgentToolRegistry([read_tool, write_tool])

    subset = readonly_tool_subset(
        registry,
        [read_tool.name, write_tool.name],
        requested_tools=[read_tool.name, write_tool.name],
    )

    assert subset == ()
    assert read_tool.name not in subset
    assert write_tool.name not in subset


def test_the_old_server_entry_stays_importable() -> None:
    import importlib.util

    assert importlib.util.find_spec("mcp_server") is not None
    assert importlib.util.find_spec("mcp_server.client") is not None


def __load_toml(text: str):
    """3.11+ 用标准库，3.10 用 tomli（`tests/test_agent_core_boundaries.py` 的守卫要求这样写）。"""

    loader = None
    for name in ("tomllib", "tomli"):
        try:
            loader = __import__(name)
            break
        except ImportError:
            continue
    assert loader is not None, "no TOML reader is available"
    return loader.loads(text)


def test_the_optional_extra_is_declared_once_and_points_at_the_same_wheel() -> None:
    """extra 只引用同一个固定发行物；不能悄悄换成索引里的同名包。"""

    from scripts.harness_artifact_pins import HARNESS_REQUIREMENT, HARNESS_VERSION

    repo = Path(__file__).resolve().parents[2]
    project = __load_toml((repo / "pyproject.toml").read_text(encoding="utf-8"))
    extras = project["project"]["optional-dependencies"]
    # PEP 508 的次序是 `name[extra]==version`，不是 `name==version[extra]`。
    expected_extra = f"yanxu-harness[mcp]=={HARNESS_VERSION}"
    assert extras["mcp"] == [expected_extra]
    assert HARNESS_REQUIREMENT in project["project"]["dependencies"]
    requirements_mcp = (repo / "requirements-mcp.txt").read_text(encoding="utf-8")
    assert expected_extra in requirements_mcp


def test_the_docker_image_keeps_the_extra_opt_in() -> None:
    """默认镜像不装 SDK；显式 build arg 才装，且版本来自同一份 pin。"""

    repo = Path(__file__).resolve().parents[2]
    dockerfile = (repo / "Dockerfile").read_text(encoding="utf-8")
    assert "ARG INSTALL_MCP_EXTRA=false" in dockerfile
    assert 'if [ "$INSTALL_MCP_EXTRA" = "true" ]' in dockerfile
    assert 'harness_artifact_pins import HARNESS_VERSION' in dockerfile
    assert 'pip install --no-cache-dir --prefix=/install --find-links /wheelhouse "yanxu-harness[mcp]' in dockerfile


def test_the_packaging_proof_sandboxes_the_mcp_registry() -> None:
    """证据脚本的探针只能用临时 MCP 配置；否则它会污染作者本机的服务清单。

    第一版真的踩过：`probe` 服务器被写进了用户级 `mcp-servers.json`。
    """

    repo = Path(__file__).resolve().parents[2]
    source = (repo / "scripts/ymc_packaging_proof.py").read_text(encoding="utf-8")
    assert "STORYIDE_MCP_CONFIG_FILE" in source
    assert "STORYIDE_MCP_SECRETS_FILE" in source
    assert '"STORYIDE_MCP_CONFIG_FILE": str(root / "probe"' in source
