# PyPI installation smoke: 0.5.0a1

Installed from the public `https://pypi.org/simple/` index in a new virtual environment with cache disabled. Base installation used `--no-deps`; the base runtime remains standard-library-only.

Runtime and distribution versions both report `0.5.0a1`. Module import resolves to the new environment's site-packages, outside the source checkout. Official PyPI wheel/sdist SHA-256 values match the artifacts produced and verified by the release workflow.

| Example from the verified published sdist | Exit |
| --- | --- |
| `07_partial_batch_recovery.py` | 0 |
| `15_plan_dag.py` | 0 |
| `20_step_context.py` | 0 |
| `14_extension_mcp_recovery.py (mcp extra)` | 0 |

The optional MCP install used the same public index and SDK `2.3.0`. No paid model provider was called. This smoke does not replace the release workflow or cross-platform source matrix.
