"""起 Python 子进程跑一次、再把输出读回来的**唯一**入口。

为什么要有这个文件：仓库里有八处测试会 `subprocess.run([sys.executable, ...], capture_output=True,
text=True)`。`text=True` 不带 `encoding=` 时，父端按**本地语言区**解码，而子端按自己的语言区编码 ——
中文 Windows 上两边都是 GBK，看着没事，其实只要有一边被环境带跑（例如有人在跑套件时导出了
`PYTHONIOENCODING=utf-8`，或者子进程打印了 GBK 装不下的字符），reader 线程就死在
`UnicodeDecodeError` 上，`result.stdout` 变成 `None`，报出来的是一条 `TypeError: argument of type
'NoneType' is not iterable` —— 长得像产品缺陷，其实是量具在特定机器上不可用（2026-09-24/25 两次
实测：一次我自己导出 `PYTHONIOENCODING` 让 `test_contract_probe_guard.py` 凭空多出 23 条，一次我只给
父端补了 `encoding=` 却让 `test_commit_fixture_integrity.py` 反过来红）。

所以两端一起钉：子进程强制 UTF-8 输出，父进程强制 UTF-8 解码，与所在机器的语言区无关。
只管 stdio —— 子进程读写**文件**按什么编码，仍要在读写处写死 `encoding=`（见 `child_env`）。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def child_env(**extra: str) -> dict[str, str]:
    """继承当前环境，但把子进程的 **stdio** 编码钉成 UTF-8。

    只钉 `PYTHONIOENCODING`，故意不钉 `PYTHONUTF8=1`：后者是 UTF-8 模式，会把子进程的
    **文件系统编码**也一起换掉，于是那些没写 `encoding=` 的 `read_text()` 从「按语言区读」
    变成「按 UTF-8 读」 —— 那是改了被测代码的行为，不是修测量。第一版这里同时设了两个，
    `tests/agent_runtime/test_legacy_vault_comparator.py` 八条用例立刻凭空红：夹具用系统
    编码写 JSON，子进程被 UTF-8 模式拽着按 UTF-8 读，报 `UnicodeDecodeError`。文件该按什么
    编码读写，请在读写处写死 `encoding="utf-8"`；这个入口只管 stdio。
    """
    env = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    env.update({key: value for key, value in extra.items() if value})
    return env


def child_is_alive(pid: int) -> bool:
    """Probe a test child's PID without sending a signal on Windows."""
    if os.name == "nt":
        import _winapi

        # os.kill(pid, 0) on Windows can terminate the process with exit code 0.
        try:
            handle = _winapi.OpenProcess(_winapi.SYNCHRONIZE, False, pid)
        except PermissionError:
            return True
        except OSError as exc:
            if exc.winerror == 87:  # ERROR_INVALID_PARAMETER: PID no longer exists
                return False
            raise
        try:
            return _winapi.WaitForSingleObject(handle, 0) == _winapi.WAIT_TIMEOUT
        finally:
            _winapi.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


def child_interpreter() -> str:
    """The interpreter a test may *name* when the product (not the test) spawns it.

    MCP 用例属于这一种：测试只把「用哪个解释器」写进服务配置，真正 `Popen` 的是宿主适配器，
    所以它既不是 `run_python_child` 也不是 `popen_python_child` 的调用方。为了让
    `tests/test_release_paths.py` 那条「只有本文件能写 `sys.executable`」的守卫继续成立，
    这个取值也放在这里，测试只调函数。
    """

    return sys.executable


def run_python_child(args: list[str], *, cwd: Path | str = REPO_ROOT,
                     env: dict[str, str] | None = None, timeout: float | None = None,
                     extra_env: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    """跑一个 Python 子进程并**一定能**拿到 str 输出（失败也是文本，不是 None）。

    `check` 故意不开：这些用例判的就是子进程的非零退出码。
    """
    base = child_env(**(extra_env or {})) if env is None else {**env, "PYTHONIOENCODING": "utf-8"}
    if os.name == "nt" and "SystemRoot" in os.environ:
        base.setdefault("SystemRoot", os.environ["SystemRoot"])
    if os.name == "nt" and base.get("HOME"):
        # Path.home() reads USERPROFILE, not HOME, in a stripped Windows environment.
        base.setdefault("USERPROFILE", base["HOME"])
    return subprocess.run([sys.executable, *args], cwd=str(cwd), env=base,
                          capture_output=True, text=True, encoding="utf-8",
                          errors="replace", timeout=timeout, check=False)


def popen_python_child(args: list[str], *, cwd: Path | str = REPO_ROOT,
                       extra_env: dict[str, str] | None = None,
                       **kwargs) -> subprocess.Popen[str]:
    """起一个**常驻**的 Python 子进程（桩服务器这类），stdio 两端同样钉死。

    `run_python_child` 是跑完就收的形态，常驻的那条要自己 `terminate()`，所以单独一个入口。
    默认把 stdout/stderr 并成一条管道 —— 调用方只该有一个可读的流，不该再去猜哪条是哪条。
    """
    kwargs.setdefault("stdout", subprocess.PIPE)
    kwargs.setdefault("stderr", subprocess.STDOUT)
    return subprocess.Popen([sys.executable, *args], cwd=str(cwd), env=child_env(**(extra_env or {})),
                            text=True, encoding="utf-8", errors="replace", **kwargs)
