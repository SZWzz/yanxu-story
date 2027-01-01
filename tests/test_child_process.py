"""Process probes used by the stdio shutdown tests must leave live children alone."""

import subprocess

from child_process import popen_python_child


def test_checking_a_child_twice_leaves_it_running_until_it_finishes() -> None:
    from child_process import child_is_alive

    with popen_python_child(
        ["-c", "import sys; print('ready', flush=True); print(sys.stdin.readline().strip())"],
        stdin=subprocess.PIPE,
    ) as process:
        try:
            assert process.stdout.readline().strip() == "ready"
            assert child_is_alive(process.pid)
            assert child_is_alive(process.pid)
            out, _ = process.communicate("finish\n", timeout=10)
            assert out.strip() == "finish"
            assert process.returncode == 0
            assert not child_is_alive(process.pid)
        finally:
            if process.poll() is None:
                process.terminate()
