"""Direct-argv command and Git read adapters for the Agent workspace."""

from __future__ import annotations

import asyncio
import os
import re
import shlex
import shutil
import signal
import sys
from pathlib import Path
from typing import Any, Callable, Mapping

from .agent_tool_contracts import AgentToolContext
from .agent_tool_files import (
    bounded_text as _bounded_text,
    chapter_for_note as _chapter_for_note,
    hidden_project_text_paths as _hidden_project_text_paths,
    is_inside_hidden_path as _inside_hidden_path,
)
from .agent_tool_outcomes import ToolCancelled, ToolRejected
from .agent_tool_schemas import GitDiffArgs, GitStatusArgs, RunBashArgs, _NoArgs
from .agent_tool_scope import (
    _record_verdict,
    _unique_withheld,
    tool_scope as _tool_scope,
)
from .agent_tool_workspace import workspace_path as _workspace_path
from .agent_tool_workspace import workspace_root as _workspace_root
from .story_state import StoryStateError


WAIT_TIMEOUT_ERRORS: tuple[type[BaseException], ...] = (TimeoutError, asyncio.TimeoutError)



def _decode_process_output(value: bytes, max_chars: int) -> tuple[str, bool]:
    return _bounded_text(value.decode("utf-8", errors="replace"), max_chars)


def _windows_machine_directory(key: str, name: str) -> Path | None:
    """Read a system installation path without consulting the user environment."""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as handle:
            value, kind = winreg.QueryValueEx(handle, name)
    except OSError:
        return None
    if kind != winreg.REG_SZ or not value:
        return None
    path = Path(value)
    return path if path.is_absolute() and not path.drive.startswith("\\\\") and path.is_dir() else None


def _safe_process_environment(root: Path) -> dict[str, str]:
    """Return a small, deterministic environment for an approved command.

    ``run_bash`` used to inherit ``PATH`` and ``VIRTUAL_ENV`` from the host.
    That made command resolution depend on untrusted process state and could
    select a shadow executable.  The command adapter now resolves only from
    these fixed application/system locations and never forwards provider or
    shell configuration from ``os.environ``.
    """

    search_dirs: list[Path] = []
    if sys.prefix != sys.base_prefix:
        virtual_bin = Path(sys.prefix) / ("Scripts" if os.name == "nt" else "bin")
        if virtual_bin.is_dir():
            search_dirs.append(virtual_bin)
    system_root = None
    if os.name == "nt":
        system_root = _windows_machine_directory(r"SOFTWARE\Microsoft\Windows NT\CurrentVersion", "SystemRoot")
        git_root = _windows_machine_directory(r"SOFTWARE\GitForWindows", "InstallPath")
        if git_root:
            search_dirs.extend(path for path in (git_root / "cmd", git_root / "usr" / "bin") if path.is_dir())
    else:
        for raw_path in (
            "/usr/local/bin",
            "/opt/homebrew/bin",
            "/usr/bin",
            "/bin",
            "/usr/local/sbin",
            "/usr/sbin",
            "/sbin",
        ):
            path = Path(raw_path)
            if path.is_dir():
                search_dirs.append(path)
        if not search_dirs:
            search_dirs.extend(Path(path) for path in os.defpath.split(os.pathsep) if path)

    unique_paths: list[str] = []
    seen_paths: set[str] = set()
    for path in search_dirs:
        text = str(path)
        if text not in seen_paths:
            seen_paths.add(text)
            unique_paths.append(text)
    environment = {
        "PATH": os.pathsep.join(unique_paths),
        "HOME": str(root),
        "LANG": "C.UTF-8",
        "LC_ALL": "C.UTF-8",
        "TERM": "dumb",
        "PYTHONNOUSERSITE": "1",
        "GIT_CONFIG_GLOBAL": os.devnull,
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_CONFIG_SYSTEM": os.devnull,
        "GIT_EDITOR": "true",
        "GIT_OPTIONAL_LOCKS": "0",
        "GIT_PAGER": "cat",
        "GIT_TERMINAL_PROMPT": "0",
        "PAGER": "cat",
    }
    if system_root:
        environment["SystemRoot"] = str(system_root)
    if sys.prefix != sys.base_prefix:
        environment["VIRTUAL_ENV"] = sys.prefix
    return environment


_SAFE_COMMAND_OPTIONS: dict[str, frozenset[str]] = {
    "cat": frozenset({"-n", "-b", "-v", "-E", "-T"}),
    "cmp": frozenset({"-s", "-l"}),
    "diff": frozenset({"-u", "-q", "-r", "-w", "-B"}),
    "echo": frozenset({"-n", "-e", "-E"}),
    "false": frozenset(),
    "grep": frozenset({"-i", "-n", "-F", "-E", "-v", "-w", "-x"}),
    "head": frozenset(),
    "ls": frozenset({"-l", "-1", "-h", "-F", "-r", "-t"}),
    "printf": frozenset(),
    "pwd": frozenset({"-L", "-P"}),
    "rg": frozenset({"-i", "-n", "-F", "-l", "-w", "-v", "--no-heading"}),
    "sleep": frozenset(),
    "sort": frozenset({"-r", "-n", "-f", "-u"}),
    "tail": frozenset(),
    "tr": frozenset({"-d", "-s", "-c"}),
    "true": frozenset(),
    "uniq": frozenset({"-c", "-d", "-u"}),
    "wc": frozenset({"-c", "-l", "-m", "-w"}),
}
_SAFE_COMMANDS = frozenset(_SAFE_COMMAND_OPTIONS) | {"git", "false"}
_SAFE_GIT_SUBCOMMANDS = frozenset({"branch", "diff", "log", "ls-files", "rev-parse", "show", "status"})
_SAFE_GIT_GLOBAL_OPTIONS = frozenset({"--literal-pathspecs", "--no-pager", "--no-optional-locks"})
_SAFE_GIT_SUBCOMMAND_OPTIONS: dict[str, frozenset[str]] = {
    "branch": frozenset({"-a", "-r", "-v", "--all", "--list", "--remotes", "--verbose"}),
    "diff": frozenset({
        "--cached", "--check", "--name-only", "--name-status", "--no-color", "--quiet",
        "--shortstat", "--stat", "--staged",
    }),
    "log": frozenset({"--all", "--decorate", "--oneline", "--stat", "--no-color"}),
    "ls-files": frozenset({"-c", "-d", "-m", "-o", "-s", "--cached", "--deleted", "--modified", "--others", "--stage"}),
    "rev-parse": frozenset({"--abbrev-ref", "--is-inside-work-tree", "--show-toplevel", "--verify"}),
    "show": frozenset({"--no-color", "--stat", "--summary"}),
    "status": frozenset({"--branch", "--long", "--no-ahead-behind", "--no-renames", "--porcelain", "--short", "--untracked-files"}),
}


_SAFE_GIT_CONFIG_ARGS: tuple[str, ...] = (
    "-c", "core.fsmonitor=false",
    "-c", "core.hooksPath=/dev/null",
    "-c", "diff.external=",
    "-c", "core.pager=cat",
)


def _assert_not_hidden_or_sensitive(part: str) -> None:
    sensitive_names = {
        ".git",
        ".storyide",
        ".ssh",
        ".aws",
        ".azure",
        ".config",
        "credentials",
        "credentials.json",
        "id_rsa",
        "id_ed25519",
        "known_hosts",
    }
    lowered = part.casefold()
    if (
        lowered.startswith(".")
        or lowered in sensitive_names
        or lowered.startswith(".env")
        or lowered.endswith((".pem", ".key", ".p12", ".pfx", ".crt"))
    ):
        raise StoryStateError("hidden or sensitive workspace paths are not available to the Agent")


def _validate_workspace_argument(token: str, workspace: Path, *, cwd: Path | None = None) -> None:
    """Prove one command argument cannot resolve outside the workspace."""

    if token == "-" or token.startswith("~") or "\x00" in token:
        raise StoryStateError("workspace path must stay inside the project workspace")
    normalized_token = token.replace("\\", "/")
    for part in normalized_token.replace(":", "/").split("/"):
        part = part.strip()
        if not part or part == ".":
            continue
        _assert_not_hidden_or_sensitive(part)
    candidate = Path(token)
    if ".." in candidate.parts:
        raise StoryStateError("workspace path must stay inside the project workspace")
    base = cwd if cwd is not None else workspace
    resolved = candidate.resolve(strict=False) if candidate.is_absolute() else (base / candidate).resolve(strict=False)
    if resolved != workspace and workspace not in resolved.parents:
        raise StoryStateError("workspace path must stay inside the project workspace")
    if resolved != workspace:
        for part in resolved.relative_to(workspace).parts:
            if not part or part == ".":
                continue
            _assert_not_hidden_or_sensitive(part)


def _validate_git_argv(tokens: list[str], workspace: Path, *, cwd: Path | None = None) -> None:
    """Allow only read-only Git subcommands without path/config overrides."""

    if len(tokens) < 2:
        raise StoryStateError("git requires an allowlisted read-only subcommand")
    index = 1
    while index < len(tokens):
        token = tokens[index]
        if token == "--":
            raise StoryStateError("git pathspecs require an explicit read-only subcommand")
        if token in {"-C", "--exec-path", "--git-dir", "--work-tree", "--upload-pack", "--config-env"}:
            raise StoryStateError("git path and configuration overrides are blocked by the Agent policy")
        if token.startswith(("--config=", "--exec-path=", "--git-dir=", "--upload-pack=", "--work-tree=")):
            raise StoryStateError("git path and configuration overrides are blocked by the Agent policy")
        if token.startswith("-"):
            if token not in _SAFE_GIT_GLOBAL_OPTIONS:
                raise StoryStateError("git option is not in the Agent allowlist")
            index += 1
            continue
        subcommand = token.casefold()
        if subcommand not in _SAFE_GIT_SUBCOMMANDS:
            raise StoryStateError("git subcommand is not in the Agent read-only allowlist")
        index += 1
        break
    else:
        raise StoryStateError("git requires an allowlisted read-only subcommand")

    allowed_options = _SAFE_GIT_SUBCOMMAND_OPTIONS[subcommand]
    path_mode = False
    for token in tokens[index:]:
        if token == "--":
            path_mode = True
            continue
        if not path_mode and token.startswith("-"):
            if token not in allowed_options:
                raise StoryStateError("git option is not in the Agent allowlist")
            continue
        _validate_workspace_argument(token, workspace, cwd=cwd)


def _reject_high_risk_command(
    command: str,
    *,
    root: Path | None = None,
    cwd: Path | None = None,
) -> list[str]:
    """Parse one approved command into safe argv; never hand a shell a string.

    The historical function name is retained for callers, but the contract is
    now an allowlist parser.  A command must have a bare executable name, a
    read-only/diagnostic command from ``_SAFE_COMMANDS``, and only workspace
    arguments.  Shell composition and interpreters are intentionally absent.
    """

    text = str(command or "").strip()
    if not text:
        raise StoryStateError("command is required")
    if len(text) > 4_000 or "\x00" in text:
        raise StoryStateError("command is too large or contains an invalid character")
    if any(marker in text for marker in (";", "|", "&", "\n", "\r", "$", "`", ">", "<", "(", ")")):
        raise StoryStateError("command blocked by the Agent shell policy")
    try:
        tokens = shlex.split(text, posix=True)
    except ValueError as exc:
        raise StoryStateError("command could not be parsed safely") from exc
    if not tokens:
        raise StoryStateError("command is required")
    if len(tokens) > 64 or any(len(token) > 1_000 for token in tokens):
        raise StoryStateError("command arguments exceed the Agent safety limits")

    executable_token = tokens[0]
    if executable_token != Path(executable_token).name or "/" in executable_token or "\\" in executable_token:
        raise StoryStateError("executable must be a bare name from the Agent allowlist")
    executable = executable_token.casefold()
    if executable not in _SAFE_COMMANDS:
        raise StoryStateError("executable is not in the Agent allowlist")
    workspace = Path(root).resolve() if root is not None else None
    resolved_cwd = Path(cwd).resolve() if cwd is not None else workspace

    if executable == "git":
        if workspace is None:
            raise StoryStateError("git commands require a project workspace")
        _validate_git_argv(tokens, workspace, cwd=resolved_cwd)
        return tokens

    allowed_options = _SAFE_COMMAND_OPTIONS[executable]
    path_mode = False
    for token in tokens[1:]:
        if token == "--":
            path_mode = True
            continue
        if not path_mode and token.startswith("-"):
            if token not in allowed_options:
                raise StoryStateError("command option is not in the Agent allowlist")
            continue
        if workspace is not None:
            _validate_workspace_argument(token, workspace, cwd=resolved_cwd)

    if executable == "sleep":
        if len(tokens) != 2:
            raise StoryStateError("sleep accepts exactly one bounded duration")
        try:
            seconds = float(tokens[1])
        except ValueError as exc:
            raise StoryStateError("sleep duration must be numeric") from exc
        if seconds < 0 or seconds > 30:
            raise StoryStateError("sleep duration exceeds the Agent safety limit")
    return tokens


def _find_executable(executable: str, search_path: str) -> str | None:
    if os.name != "nt":
        return shutil.which(executable, path=search_path)
    # Windows which() may also inspect the working directory and PATHEXT.
    # Resolve only native executables directly under the fixed directories.
    if executable not in _SAFE_COMMANDS and executable != "git":
        return None
    for directory in search_path.split(os.pathsep):
        if not directory or not Path(directory).is_absolute():
            continue
        candidate = Path(directory) / (executable + ".exe")
        if candidate.is_file() and candidate.resolve().parent == Path(directory).resolve():
            return str(candidate)
    return None


def _resolve_safe_executable(executable: str, root: Path) -> str:
    """Resolve an allowlisted executable from the deterministic command PATH."""

    environment = _safe_process_environment(root)
    resolved = _find_executable(executable, environment["PATH"])
    if not resolved:
        raise StoryStateError(f"allowlisted executable is not available: {executable}")
    path = Path(resolved).resolve(strict=False)
    if not path.is_file() or not os.access(path, os.X_OK):
        raise StoryStateError(f"allowlisted executable is not runnable: {executable}")
    return str(path)


async def _read_limited_output(stream: asyncio.StreamReader | None, max_bytes: int) -> tuple[bytes, bool]:
    """Drain one pipe without retaining more than the configured output cap."""

    if stream is None:
        return b"", False
    chunks: list[bytes] = []
    retained = 0
    total = 0
    while True:
        chunk = await stream.read(64 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if retained < max_bytes:
            piece = chunk[: max_bytes - retained]
            chunks.append(piece)
            retained += len(piece)
    return b"".join(chunks), total > max_bytes


async def _execute_process(
    argv: list[str],
    *,
    cwd: Path,
    timeout_seconds: int,
    max_output_chars: int,
    env: Mapping[str, str],
    is_cancelled: Callable[[], bool] | None = None,
) -> dict[str, Any]:
    try:
        process = await asyncio.create_subprocess_exec(
            *argv,
            cwd=str(cwd),
            env=dict(env),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            start_new_session=(os.name == "posix"),
        )
    except OSError as exc:
        raise StoryStateError(f"could not start command: {argv[0]}") from exc
    timed_out = False

    async def collect_output() -> tuple[bytes, bool, bytes, bool, int | None]:
        stdout_task = asyncio.create_task(_read_limited_output(process.stdout, max_output_chars))
        stderr_task = asyncio.create_task(_read_limited_output(process.stderr, max_output_chars))
        await process.wait()
        (stdout, stdout_truncated), (stderr, stderr_truncated) = await asyncio.gather(
            stdout_task,
            stderr_task,
        )
        return stdout, stdout_truncated, stderr, stderr_truncated, process.returncode

    communication = asyncio.create_task(collect_output())

    async def terminate_process() -> None:
        if process.returncode is not None:
            return
        try:
            if os.name == "posix":
                os.killpg(process.pid, signal.SIGTERM)
            else:
                process.terminate()
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(process.wait(), timeout=1.0)
        except WAIT_TIMEOUT_ERRORS:
            try:
                if os.name == "posix":
                    os.killpg(process.pid, signal.SIGKILL)
                else:
                    process.kill()
            except ProcessLookupError:
                pass
            await process.wait()

    deadline = asyncio.get_running_loop().time() + timeout_seconds
    while not communication.done():
        if is_cancelled is not None and is_cancelled():
            await terminate_process()
            await communication
            raise ToolCancelled("The Agent command was cancelled.")
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            timed_out = True
            await terminate_process()
            break
        try:
            await asyncio.wait_for(asyncio.shield(communication), min(0.1, remaining))
        except WAIT_TIMEOUT_ERRORS:
            continue
    stdout, stdout_stream_truncated, stderr, stderr_stream_truncated, returncode = await communication
    decoded_stdout, stdout_decode_truncated = _decode_process_output(stdout, max_output_chars)
    decoded_stderr, stderr_decode_truncated = _decode_process_output(stderr, max_output_chars)
    return {
        "exit_code": None if timed_out else returncode,
        "stdout": decoded_stdout,
        "stderr": decoded_stderr,
        "timed_out": timed_out,
        "stdout_truncated": stdout_stream_truncated or stdout_decode_truncated,
        "stderr_truncated": stderr_stream_truncated or stderr_decode_truncated,
    }


def _git_unavailable(
    ctx: AgentToolContext,
    *,
    display_path: str,
    stderr: str,
    stdout: str = "",
) -> dict[str, Any]:
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display_path,
        "available": False,
        "message": (stderr or stdout or "workspace is not a Git repository").strip(),
    }


def _ensure_run_bash_scope_allowed(ctx: AgentToolContext) -> None:
    active = _tool_scope(ctx, allow_missing_pov=True)
    if active.get("filtered") or active.get("missing_viewer"):
        raise ToolRejected(
            "run_bash is blocked in POV/filtered scope to avoid bypassing chapter and text visibility boundaries"
        )


def _preview_run_bash(ctx: AgentToolContext, args: RunBashArgs) -> Mapping[str, Any]:
    _ensure_run_bash_scope_allowed(ctx)
    root = _workspace_root(ctx)
    cwd, display = _workspace_path(ctx, args.cwd, must_exist=True, directory=True)
    argv = _reject_high_risk_command(args.command, root=root, cwd=cwd)
    return {
        "operation": "run_bash",
        "summary": f"在 {display} 执行一个受 allowlist 限制的直接命令",
        "target": args.command,
        "argv": argv,
        "execution": "direct argv; no shell",
        "risk": "high",
        "cwd": display,
        "timeout_seconds": args.timeout_seconds,
        "environment": "clean project environment",
        "reversible": False,
    }


async def _get_agent_runtime(ctx: AgentToolContext, _args: _NoArgs) -> dict[str, Any]:
    """Report the bounded local runtime without exposing provider secrets."""

    root = _workspace_root(ctx)
    process_virtualenv = sys.prefix != sys.base_prefix
    workspace_virtualenv = any(
        (root / candidate).is_file()
        for candidate in (".venv/bin/python", ".venv/Scripts/python.exe", "venv/bin/python", "venv/Scripts/python.exe")
    )
    search_path = _safe_process_environment(root)["PATH"]
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "python": {
            "available": True,
            "executable_name": Path(sys.executable).name,
            "virtualenv_active": process_virtualenv,
            "workspace_virtualenv_available": workspace_virtualenv,
        },
        "command_runner": {
            "available": any(
                _find_executable(name, search_path)
                for name in _SAFE_COMMANDS
            ),
            "mode": "direct_argv_no_shell",
            "allowlisted_executables": sorted(_SAFE_COMMANDS),
        },
        # Keep the legacy key for older clients, but make the actual contract
        # explicit: host Bash availability is not used by run_bash anymore.
        "bash": {"available": False, "mode": "not used; direct argv only"},
        "git": {"available": bool(_find_executable("git", search_path))},
        "environment_policy": "fixed PATH and isolated Git config; provider secrets are not passed to commands",
    }


async def _run_bash(ctx: AgentToolContext, args: RunBashArgs) -> dict[str, Any]:
    _ensure_run_bash_scope_allowed(ctx)
    root = _workspace_root(ctx)
    cwd, display = _workspace_path(ctx, args.cwd, must_exist=True, directory=True)
    argv = _reject_high_risk_command(args.command, root=root, cwd=cwd)
    executable = _resolve_safe_executable(argv[0], root)
    process_argv = [executable, *argv[1:]]
    if argv[0].casefold() == "git":
        subcommand_index = next(
            (idx for idx in range(1, len(argv)) if not argv[idx].startswith("-")),
            None,
        )
        subcommand = argv[subcommand_index].casefold() if subcommand_index is not None else ""
        if subcommand in {"diff", "show"} and subcommand_index is not None:
            process_argv = [
                executable,
                "--no-pager",
                *_SAFE_GIT_CONFIG_ARGS,
                *argv[1 : subcommand_index + 1],
                "--no-ext-diff",
                "--no-textconv",
                *argv[subcommand_index + 1 :],
            ]
        else:
            process_argv = [
                executable,
                "--no-pager",
                *_SAFE_GIT_CONFIG_ARGS,
                *argv[1:],
            ]
    result = await _execute_process(
        process_argv,
        cwd=cwd,
        timeout_seconds=args.timeout_seconds,
        max_output_chars=args.max_output_chars,
        env=_safe_process_environment(root),
        is_cancelled=ctx.is_cancelled,
    )
    return {
        "project_id": ctx.project_id,
        "cwd": display,
        "command": args.command,
        "argv": argv,
        "execution": "direct argv; no shell",
        **result,
    }


_GIT_DIFF_HEADER = "diff --git "


def _git_header_paths(line: str) -> tuple[str, ...]:
    """从 `diff --git a/x b/x` 取出两侧相对路径（含 git 的引号与八进制转义）。

    非 ASCII 或带空格的路径会被 git 写成 `"a/\\347\\253\\240\\344\\274\\232/0002.md"` 这种
    **两个都带引号**的形式：先按引号切成 token 再还原转义，不能拿 `" b/"` 去切整行 ——
    那样切出来的是一坨带引号的残片，认不出章节就等于"看着挡住了，其实是没读到"。
    """

    head = line[len(_GIT_DIFF_HEADER) :].strip()
    paths: list[str] = []
    index = 0
    while index < len(head):
        while index < len(head) and head[index] == " ":
            index += 1
        if index >= len(head):
            break
        if head[index] == '"':
            closing = head.find('"', index + 1)
            if closing == -1:
                break
            body = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), head[index + 1 : closing])
            paths.append(body.encode("latin-1", "ignore").decode("utf-8", "replace"))
            index = closing + 1
            continue
        space = head.find(" ", index)
        if space == -1:
            space = len(head)
        paths.append(head[index:space])
        index = space
    cleaned: list[str] = []
    for raw in paths:
        relative = raw.replace("\\", "/")
        for prefix in ("a/", "b/", "./"):
            relative = relative.removeprefix(prefix)
        if relative:
            cleaned.append(relative)
    return tuple(cleaned)


def _chapter_id_for_git_path(ctx: AgentToolContext, relative: str) -> str | None:
    """git 的路径按仓库根算，章节登记的路径按 notes 根算 —— 两处都认一次。"""

    for base in (_workspace_root(ctx), Path(ctx.notes_root)):
        chapter = _chapter_for_note(ctx, base / relative)
        if chapter:
            return str(chapter["id"])
    return None


def _filter_git_diff_by_scope(
    ctx: AgentToolContext, active: Mapping[str, Any], stdout: str
) -> tuple[str, list[dict[str, Any]], int]:
    """`git diff` 是同一段正文的第三条入口：按文件分块，每块问一次"这是哪一章、这一趟读不读得到"。

    读不到的那一章整块换掉 —— 差分里那几行 `+`/`-` 就是正文本身，只留 `withheld` 的身份与理由。
    认不出章节的文件原样留着：这一层不猜内容。
    """

    if not active["filtered"] or not stdout:
        return stdout, [], 0
    blocks: list[tuple[list[str], str | None]] = []
    preamble: list[str] = []
    for line in stdout.splitlines(keepends=True):
        if line.startswith(_GIT_DIFF_HEADER):
            chapter_id = next(
                (
                    found
                    for found in (_chapter_id_for_git_path(ctx, item) for item in _git_header_paths(line))
                    if found
                ),
                None,
            )
            blocks.append(([line], chapter_id))
        elif blocks:
            blocks[-1][0].append(line)
        else:
            preamble.append(line)
    kept: list[str] = list(preamble)
    withheld: list[dict[str, Any]] = []
    hidden = _hidden_project_text_paths(ctx)
    hidden_blocks = 0
    root = _workspace_root(ctx)
    for lines, chapter_id in blocks:
        blocked = None if chapter_id is None else _record_verdict(ctx, active, "chapter", chapter_id)
        if blocked is not None:
            withheld.append(blocked)
            continue
        # 认不出章节不等于不用管：项目技能与规则文档的原文就写在差分里（DEC-005 把这两族都排除了）。
        # 块级丢弃发生在 `kept` 组装时，所以被挡那些不会占掉输出窗口。
        if hidden and any(
            _inside_hidden_path(root / item, hidden) for item in _git_header_paths(lines[0])
        ):
            hidden_blocks += 1
            continue
        kept.extend(lines)
    return "".join(kept), _unique_withheld(withheld), hidden_blocks


def _git_status_paths(line: str) -> tuple[str, ...]:
    """`git status --short` 的一行 → 它点到的相对路径（`## main` 那种分支行没有路径）。

    porcelain 的形状是 `XY <路径>`；重命名写成 `旧 -> 新`；非 ASCII 路径 git 默认加引号并
    把字节写成八进制转义 —— 不解开就认不出章节，"看着是挡下了"其实是没读到（片 7 同一格错法）。
    """

    body = line.rstrip("\n")
    if not body.strip() or body.startswith("## "):
        return ()
    tail = body[3:] if len(body) > 3 else ""
    found: list[str] = []
    for token in tail.split(" -> "):
        clean = token.strip()
        if clean.startswith('"'):
            closing = clean.rfind('"')
            if closing > 0:
                clean = re.sub(r"\\([0-7]{3})", lambda match: chr(int(match.group(1), 8)), clean[1:closing])
                clean = clean.encode("latin-1", "ignore").decode("utf-8", "replace")
        clean = clean.replace("\\", "/")
        if clean:
            found.append(clean)
    return tuple(found)


def _filter_git_status_by_scope(
    ctx: AgentToolContext, active: Mapping[str, Any], stdout: str
) -> tuple[str, list[dict[str, Any]]]:
    """状态面回的是**文件名**：`M 章节/0002.md` 说的是"有这一章，而且改了"。

    与 `git diff` 同一个 owner 认章节：读不到的那一章整行不给，只留 `withheld` 的身份与理由。
    认不出章节的行原样留着 —— 文件名本身算不算披露是 OPEN-019 那句待裁，这一层不替作者定。
    """

    if not active["filtered"] or not stdout:
        return stdout, []
    kept: list[str] = []
    withheld: list[dict[str, Any]] = []
    for line in stdout.splitlines(keepends=True):
        chapter_id = next(
            (
                found
                for found in (_chapter_id_for_git_path(ctx, item) for item in _git_status_paths(line))
                if found
            ),
            None,
        )
        blocked = None if chapter_id is None else _record_verdict(ctx, active, "chapter", chapter_id)
        if blocked is None:
            kept.append(line)
        else:
            withheld.append(blocked)
    return "".join(kept), _unique_withheld(withheld)


async def _git_status(ctx: AgentToolContext, args: GitStatusArgs) -> dict[str, Any]:
    root = _workspace_root(ctx)
    _, display = _workspace_path(ctx, args.path, must_exist=True, directory=True)
    try:
        git = _resolve_safe_executable("git", root)
    except StoryStateError as exc:
        return _git_unavailable(ctx, display_path=display, stderr=str(exc))
    probe = await _execute_process(
        [git, *_SAFE_GIT_CONFIG_ARGS, "-C", str(root), "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        timeout_seconds=5,
        max_output_chars=1_000,
        env=_safe_process_environment(root),
    )
    if probe["exit_code"] != 0:
        return _git_unavailable(ctx, display_path=display, stderr=probe["stderr"], stdout=probe["stdout"])
    command = [git, *_SAFE_GIT_CONFIG_ARGS, "-C", str(root), "status", "--short", "--branch"]
    if display != ".":
        command.extend(["--", display])
    result = await _execute_process(
        command,
        cwd=root,
        timeout_seconds=10,
        max_output_chars=args.max_output_chars,
        env=_safe_process_environment(root),
    )
    # 状态面此前一格判定都没跑：它回的是文件名，而"有这一章、还改了"本身就是那一章的消息
    active = _tool_scope(ctx)
    stdout, withheld = _filter_git_status_by_scope(ctx, active, str(result.get("stdout") or ""))
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display,
        "available": True,
        **result,
        "stdout": stdout,
        "scope": active,
        "withheld": withheld,
    }


async def _git_diff(ctx: AgentToolContext, args: GitDiffArgs) -> dict[str, Any]:
    root = _workspace_root(ctx)
    _, display = _workspace_path(ctx, args.path, must_exist=True, directory=True)
    try:
        git = _resolve_safe_executable("git", root)
    except StoryStateError as exc:
        return _git_unavailable(ctx, display_path=display, stderr=str(exc))
    probe = await _execute_process(
        [git, *_SAFE_GIT_CONFIG_ARGS, "-C", str(root), "rev-parse", "--is-inside-work-tree"],
        cwd=root,
        timeout_seconds=5,
        max_output_chars=1_000,
        env=_safe_process_environment(root),
    )
    if probe["exit_code"] != 0:
        return _git_unavailable(ctx, display_path=display, stderr=probe["stderr"], stdout=probe["stdout"])
    command = [git, *_SAFE_GIT_CONFIG_ARGS, "-C", str(root), "diff", "--no-ext-diff", "--no-textconv"]
    if args.cached:
        command.append("--cached")
    if display != ".":
        command.extend(["--", display])
    result = await _execute_process(
        command,
        cwd=root,
        timeout_seconds=10,
        max_output_chars=args.max_output_chars,
        env=_safe_process_environment(root),
    )
    active = _tool_scope(ctx)
    stdout, withheld, hidden_blocks = _filter_git_diff_by_scope(
        ctx, active, str(result.get("stdout") or "")
    )
    return {
        "project_id": ctx.project_id,
        "workspace_root": ".",
        "path": display,
        "cached": args.cached,
        "available": True,
        **{**result, "stdout": stdout},
        "scope": active,
        # 差分里换掉的是整段稿子：少一块就得说得出是哪一章挡下的
        "withheld": withheld,
        # 判不动的那两族（技能、规则文档）不报名字，只报裁掉几块
        "excluded": {"project_text_blocks": hidden_blocks},
    }
