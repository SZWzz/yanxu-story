"""Loaded only when -p vaultguard adds this directory to child PYTHONPATH."""

import json
import os

if config := os.environ.get("_YANXU_PYTEST_GUARD"):
    from vault_io import VaultGuard

    VaultGuard(*json.loads(config)).install()
