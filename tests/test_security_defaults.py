import pytest
import yaml

from backend.main import validate_runtime_security
from run import get_host


def test_config_defaults_are_local_only_and_do_not_use_wildcard_cors():
    with open("config.yaml", "r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle)

    assert config["server"]["host"] == "127.0.0.1"
    assert "*" not in config["server"]["allowed_origins"]
    assert config["authentication"]["enabled"] is False
    assert not config["authentication"].get("secret_key")
    assert not config["authentication"].get("password")


def test_non_loopback_without_authentication_is_rejected():
    with pytest.raises(RuntimeError, match="loopback"):
        validate_runtime_security({
            "server": {"host": "0.0.0.0", "allowed_origins": ["http://localhost:8000"]},
            "authentication": {"enabled": False},
        })


def test_authenticated_non_loopback_deployment_requires_explicit_origins():
    validate_runtime_security({
        "server": {"host": "0.0.0.0", "allowed_origins": ["https://story.example.com"]},
        "authentication": {
            "enabled": True,
            "secret_key": "configured-secret-key",
            "password_hash": "configured-password-hash",
        },
    })


def test_authenticated_deployment_rejects_wildcard_cors():
    with pytest.raises(RuntimeError, match="wildcard"):
        validate_runtime_security({
            "server": {"host": "0.0.0.0", "allowed_origins": ["*"]},
            "authentication": {
                "enabled": True,
                "secret_key": "configured-secret-key",
                "password_hash": "configured-password-hash",
            },
        })


def test_quick_start_uses_loopback_by_default(monkeypatch):
    monkeypatch.delenv("STORYIDE_HOST", raising=False)
    assert get_host() == "127.0.0.1"


def test_quick_start_allows_an_explicit_host_override(monkeypatch):
    monkeypatch.setenv("STORYIDE_HOST", "192.0.2.10")
    assert get_host() == "192.0.2.10"


def test_compose_publishes_the_default_port_on_loopback_only():
    with open("compose.yaml", "r", encoding="utf-8") as handle:
        compose = yaml.safe_load(handle)

    ports = compose["services"]["storyide"]["ports"]
    assert "127.0.0.1:${STORYIDE_PORT:-8765}:8000" in ports
