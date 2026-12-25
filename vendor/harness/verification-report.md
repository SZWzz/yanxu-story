# Local verification report

Host-side verification recorded on 2026-12-22 for the `yanxu-harness` distribution,
version `0.8.0a1`, downloaded from the official PyPI index (`https://pypi.org/simple/`).

## Environment and provenance

| Item | Value |
| --- | --- |
| Python | 3.12 (project `.venv`) |
| version | `0.8.0a1` |
| tag | `v0.8.0a1` (`9a5ba03781a5f15ec9b3e2a979df81dfc65b59ca`) |
| commit | `792ac0d31ba9fa15e6cfd903fcbde5a3f986ea17` |

## Artifacts

| Kind | File | Bytes | sha256 |
| --- | --- | --- | --- |
| wheel | `yanxu_harness-0.8.0a1-py3-none-any.whl` | 828148 | `56d4f266f1a826b7873c1849fae3c1b5bb643d30385a6afeb63f0e4a1fe4ceac` |
| sdist (PyPI metadata only) | `yanxu_harness-0.8.0a1.tar.gz` | 1952099 | `2063170c9cf40c3565e905ca73aec4ca0d6dc88639c0a48eb001d78385748802` |

## What was checked locally

* wheel bytes and SHA-256 matched `https://pypi.org/pypi/yanxu-harness/0.8.0a1/json`;
* wheel contains 162 entries and no `tests/`, `examples/`, `scripts/`, or `docs/` entries;
* base install metadata has zero unconditional runtime dependencies (`mcp==2.3.0` and `jsonschema>=4.20.0` remain behind the `mcp` extra);
* `LICENSE`, `THIRD_PARTY_NOTICES.md`, and `LICENSES/pi-agent-core-MIT.txt` inside the wheel match `vendor/harness/` byte-for-byte.
