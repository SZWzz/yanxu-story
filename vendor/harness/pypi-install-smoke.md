# PyPI installation smoke: 0.8.0a1

Downloaded `yanxu_harness-0.8.0a1-py3-none-any.whl` from the official PyPI metadata URL
(`https://pypi.org/pypi/yanxu-harness/0.8.0a1/json`), verified size (`828148` bytes) and SHA-256
(`56d4f266f1a826b7873c1849fae3c1b5bb643d30385a6afeb63f0e4a1fe4ceac`), vendored into
`vendor/harness/`, and installed offline into the host `.venv`.

Runtime and distribution versions both report `0.8.0a1`; base dependencies remain stdlib-only.
New multi-agent packages (`yanxu_harness.groups`, `yanxu_harness.context.compartments`,
`yanxu_harness.tasks.peer_store`, `yanxu_harness.evals.multi_agent`,
`yanxu_harness.testing.isolation`) are importable from `site-packages`.

No paid model provider was called. This local verification covers the host repository's
macOS Python 3.12 environment only and does not replace cross-platform CI matrices.
