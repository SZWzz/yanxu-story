"""整库回归的单项 watchdog：任何一条用例超过 60 秒就**记失败**，而不是把整趟挂死。

为什么入库：本仓库已有一条**既有**会挂住的用例
（`tests/test_agent_skills.py::test_message_submission_re_resolves_skill_fingerprint_and_visibility`
在等一个永远不会结束的前置提交），没有 watchdog 时整库跑不到结尾，读数就只剩「卡在某处」。
AGENTS/RTK 要求任何依赖 `/tmp` 插件的门要么保存源码/摘要、要么改成入库量具 —— 这里把它收进仓库，
源码就是下面这二十行，`pytest.ini` 不需要改，用 `-p storyide_merge_timeout` 显式启用。

它不改写用例：超时按 pytest 的失败计数，逐 node 出现在失败清单里（与基线逐条对照时正是需要的那样）。
"""

from __future__ import annotations

import signal

import pytest


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_protocol(item, nextitem):
    def timeout(_signum, _frame):
        pytest.fail("merge verification: test exceeded 60 seconds", pytrace=True)

    previous = signal.signal(signal.SIGALRM, timeout)
    signal.setitimer(signal.ITIMER_REAL, 60)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
