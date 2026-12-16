# PyPI installation smoke: 0.6.0a1

Installed from the public `https://pypi.org/simple/` index in a new virtual environment with cache
disabled. The base runtime remains standard-library-only; the base install resolved only the
`yanxu-harness` wheel.

Runtime and distribution versions both report `0.6.0a1`. Module import resolves to the new
environment's `site-packages`, outside the source checkout. Official PyPI wheel/sdist SHA-256 values
match the artifacts produced and verified by the release workflow.

| Example from the verified published sdist | Exit |
| --- | --- |
| `21_goal_rounds.py` | 0 |

The optional MCP extra was not installed in this smoke; the release workflow separately installed
and tested the published wheel and sdist outside the source tree, including examples 01–21. No paid
model provider was called. This smoke does not replace the release workflow or cross-platform
source matrix.
