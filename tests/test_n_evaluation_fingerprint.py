from __future__ import annotations

from scripts.n_evaluation import tree_fingerprint


def test_n_evaluation_fingerprint_is_order_independent_and_byte_exact(tmp_path):
    (tmp_path / "backend").mkdir()
    (tmp_path / "tests").mkdir()
    (tmp_path / "backend" / "state.py").write_bytes(b"state-v1\n")
    (tmp_path / "tests" / "fixture.json").write_bytes(b'{"fixture":1}\n')

    first = tree_fingerprint(tmp_path, ("backend/state.py", "tests/fixture.json"))
    same_inputs = tree_fingerprint(tmp_path, ("tests/fixture.json", "backend/state.py"))
    (tmp_path / "backend" / "state.py").write_bytes(b"state-v2\n")
    changed_inputs = tree_fingerprint(tmp_path, ("backend/state.py", "tests/fixture.json"))

    assert first == same_inputs
    assert first != changed_inputs
