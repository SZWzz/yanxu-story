# 0.3.0a1 local artifact verification

Source commit: `6f16551502a87179dc3e69f77a97fbd8a00daaff`; tree clean at build time.
Python 3.12.13 / macOS arm64. Date: 2026-10-20 (Asia/Shanghai).

## base: passed

```json
{
  "base_example_exit": 0,
  "cold_import": "{\"leaked\": [], \"modules\": 106}",
  "install_exit": 0,
  "missing_extra": "{\"sdk_available\": false, \"missing\": true, \"message\": \"the MCP client adapter needs the 'mcp' extra: pip install 'yanxu-harness[mcp]'\"}"
}
```

## extra_wheel: passed

```json
{
  "artifact": "yanxu_harness-0.3.0a1-py3-none-any.whl",
  "examples": {
    "11_mcp_stdio.py": 0,
    "12_mcp_http_recovery.py": 0
  },
  "full_suite": {
    "errors": 0,
    "failed": 0,
    "passed": 1362,
    "skipped": 36
  },
  "install_exit": 0,
  "installed_from": "<VOLUME>/coding/yanxu_harness/build/release-0.3.0a1/venv-wheel/lib/python3.12/site-packages/yanxu_harness/__init__.py",
  "mcp_suite": {
    "errors": 0,
    "failed": 0,
    "passed": 92,
    "skipped": 0
  },
  "probe_exit": 0,
  "probe_tail": "ok   unknown_window {\"business_file\": 1, \"ledger_state\": \"unknown\", \"review\": \"unknown\", \"second_attempt\": \"unknown\", \"server_side_calls\": 1, \"status\": \"unknown\"}"
}
```

## extra_sdist: passed

```json
{
  "artifact": "yanxu_harness-0.3.0a1.tar.gz",
  "examples": {
    "11_mcp_stdio.py": 0,
    "12_mcp_http_recovery.py": 0
  },
  "full_suite": {
    "errors": 0,
    "failed": 0,
    "passed": 1362,
    "skipped": 36
  },
  "install_exit": 0,
  "installed_from": "<VOLUME>/coding/yanxu_harness/build/release-0.3.0a1/venv-sdist/lib/python3.12/site-packages/yanxu_harness/__init__.py",
  "mcp_suite": {
    "errors": 0,
    "failed": 0,
    "passed": 92,
    "skipped": 0
  },
  "probe_exit": 0,
  "probe_tail": "ok   unknown_window {\"business_file\": 1, \"ledger_state\": \"unknown\", \"review\": \"unknown\", \"second_attempt\": \"unknown\", \"server_side_calls\": 1, \"status\": \"unknown\"}"
}
```

Installed-wheel R5 independent probe: passed (zero remote/model calls; suspended Run preserved).
Version/API/manifest checks: 20 passed; import fence/static Python floor checks: 16 passed.
Python 3.10 execution remains unverified: no interpreter. No package-index upload or tag.
