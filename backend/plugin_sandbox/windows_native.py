"""Win32 primitives used by the Windows plugin host, loaded on Windows only."""

from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
import msvcrt
import os
from pathlib import Path
import subprocess
import uuid

P = c.c_void_p
PP = c.POINTER(P)
DWORD = w.DWORD
HANDLE = w.HANDLE
WCHAR = w.LPCWSTR
kernel = c.WinDLL("kernel32", use_last_error=True, winmode=0x800)
security = c.WinDLL("advapi32", use_last_error=True, winmode=0x800)
userenv = c.WinDLL("userenv", use_last_error=True, winmode=0x800)


def _bind(dll, name, result, *parameters):
    fn = getattr(dll, name)
    fn.restype = result
    fn.argtypes = parameters
    return fn


def _check(success):
    if not success:
        raise c.WinError(c.get_last_error())
    return success


def _hresult(hr: int) -> None:
    if hr < 0:
        raise c.WinError(hr & 0xffff if hr & 0xffff0000 == 0x80070000 else hr)


_create_profile = _bind(userenv, "CreateAppContainerProfile", c.c_long, WCHAR, WCHAR, WCHAR, P, DWORD, PP)
_delete_profile = _bind(userenv, "DeleteAppContainerProfile", c.c_long, WCHAR)
_derive = _bind(userenv, "DeriveAppContainerSidFromAppContainerName", c.c_long, WCHAR, PP)
_sid_text = _bind(security, "ConvertSidToStringSidW", w.BOOL, P, PP)
_free_sid = _bind(security, "FreeSid", P, P)
_local_free = _bind(kernel, "LocalFree", P, P)
_close = _bind(kernel, "CloseHandle", w.BOOL, HANDLE)
_security_descriptor = _bind(
    security, "ConvertStringSecurityDescriptorToSecurityDescriptorW", w.BOOL, WCHAR, DWORD, PP, P
)
_mkdir = _bind(kernel, "CreateDirectoryW", w.BOOL, WCHAR, P)
_token = _bind(security, "OpenProcessToken", w.BOOL, HANDLE, DWORD, PP)
_info = _bind(security, "GetTokenInformation", w.BOOL, HANDLE, c.c_int, P, DWORD, w.LPDWORD)


def _string_sid(sid) -> str:
    value = P()
    _check(_sid_text(sid, c.byref(value)))
    try:
        return c.wstring_at(value)
    finally:
        _local_free(value)


def _token_info(process: int, kind: int):
    token = HANDLE()
    _check(_token(process, 8, c.byref(token)))  # TOKEN_QUERY
    try:
        # A DWORD or a single SID (SECURITY_MAX_SID_SIZE) plus its header.
        size = DWORD()
        buffer = c.create_string_buffer(128)
        if not _info(token, kind, buffer, len(buffer), c.byref(size)):
            error = c.WinError(c.get_last_error())
            raise OSError(f"GetTokenInformation({kind}) {error}") from error
        return buffer
    finally:
        _close(token)


@dataclass(frozen=True)
class Profile:
    sid: P
    sid_string: str
    owner: str
    key: str


def _current_user() -> str:
    data = _token_info(-1, 1)  # GetCurrentProcess(), TokenUser
    return _string_sid(P.from_buffer(data))


@contextmanager
def profile(storage_key: str | None = None):
    # A storage grant is bound to the same plugin, publisher, workspace and
    # project across restarts. Every other process gets a disposable identity.
    key = storage_key or uuid.uuid4().hex
    name = "Yanxu.Plugin." + key
    sid = P()
    result = _create_profile(name, name, "Yanxu Story plugin", None, 0, c.byref(sid))
    existing = storage_key and result & 0xffffffff == 0x800700b7  # ERROR_ALREADY_EXISTS
    if existing:
        # A killed host may have left its registered identity behind. Use only
        # the exact identity for this storage scope, and never delete a profile
        # that this call did not create.
        _hresult(_derive(name, c.byref(sid)))
    else:
        _hresult(result)
    try:
        yield Profile(sid, _string_sid(sid), _current_user(), key)
    finally:
        _free_sid(sid)
        if not existing:
            _hresult(_delete_profile(name))


def profile_folder(container: Profile) -> Path:
    path = P()
    folder = _bind(userenv, "GetAppContainerFolderPath", c.c_long, WCHAR, PP)
    release = _bind(c.WinDLL("ole32", winmode=0x800), "CoTaskMemFree", None, P)
    _hresult(folder(container.sid_string, c.byref(path)))
    try:
        return Path(c.wstring_at(path))
    finally:
        release(path)


def workspace_matches(root: Path, key: str) -> bool:
    """Require the protected DACL made by make_directory, including the exact app SID."""
    get = _bind(security, "GetNamedSecurityInfoW", DWORD, WCHAR, DWORD, DWORD, P, P, P, P, PP)
    render = _bind(security, "ConvertSecurityDescriptorToStringSecurityDescriptorW",
                   w.BOOL, P, DWORD, DWORD, PP, P)
    descriptor = P()
    status = get(str(root), 1, 4, None, None, None, None, c.byref(descriptor))  # SE_FILE_OBJECT, DACL
    if status:
        raise c.WinError(status)
    text = P()
    sid = P()
    try:
        _check(render(descriptor, 1, 4, c.byref(text), None))
        _hresult(_derive("Yanxu.Plugin." + key, c.byref(sid)))
        return c.wstring_at(text) == (
            f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{_current_user()})(A;OICI;0x1200a9;;;{_string_sid(sid)})"
        )
    finally:
        if sid:
            _free_sid(sid)
        _local_free(text)
        _local_free(descriptor)


def lock_lease(lease) -> None:
    lease.seek(0)
    msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)


def remove_disposable_profile(key: str) -> None:
    if len(key) != 32:
        return  # A persistent storage identity may still be shared.
    result = _delete_profile("Yanxu.Plugin." + key)
    if result & 0xffffffff not in (0x80070002, 0x80070490):  # file/profile already gone
        _hresult(result)


class _SecurityAttributes(c.Structure):
    _fields_ = [("length", DWORD), ("descriptor", P), ("inherit", w.BOOL)]


def make_directory(path: Path, container: Profile, *, writable: bool = False) -> None:
    """Apply the ACL at creation, only on a new directory. Never edit original ACLs."""
    sid = container.sid_string
    # The container may modify the contents of scratch, never replace its root
    # or change the descriptor. Give writable children a low mandatory label.
    grant = (
        f"(A;;0x1201bf;;;{sid})(A;OICIIO;0x1301bf;;;{sid})S:(ML;OICI;NW;;;LW)"
        if writable else f"(A;OICI;FRFX;;;{sid})"
    )
    sddl = f"D:P(A;OICI;FA;;;SY)(A;OICI;FA;;;{container.owner}){grant}"
    descriptor = P()
    _check(_security_descriptor(sddl, 1, c.byref(descriptor), None))
    try:
        attrs = _SecurityAttributes(c.sizeof(_SecurityAttributes), descriptor, False)
        _check(_mkdir(str(path), c.byref(attrs)))
    finally:
        _local_free(descriptor)


class _SidAndAttributes(c.Structure):
    _fields_ = [("sid", P), ("attributes", DWORD)]


class _Capabilities(c.Structure):
    _fields_ = [("container", P), ("caps", c.POINTER(_SidAndAttributes)), ("count", DWORD), ("reserved", DWORD)]


class _StartupInfoEx(c.Structure):
    _fields_ = [
        ("size", DWORD), ("reserved", P), ("desktop", P), ("title", P),
        ("x", DWORD), ("y", DWORD), ("width", DWORD), ("height", DWORD),
        ("xchars", DWORD), ("ychars", DWORD), ("fill", DWORD), ("flags", DWORD),
        ("show", w.WORD), ("reserved_size", w.WORD), ("reserved_ptr", P),
        ("stdin", HANDLE), ("stdout", HANDLE), ("stderr", HANDLE), ("attributes", P),
    ]


class _ProcessInfo(c.Structure):
    _fields_ = [("process", HANDLE), ("thread", HANDLE), ("pid", DWORD), ("tid", DWORD)]


class _JobLimits(c.Structure):
    # JOBOBJECT_EXTENDED_LIMIT_INFORMATION, including the six IO_COUNTERS.
    _fields_ = [
        ("process_time", c.c_int64), ("job_time", c.c_int64), ("flags", DWORD),
        ("min_working", c.c_size_t), ("max_working", c.c_size_t),
        ("active", DWORD), ("affinity", c.c_size_t), ("priority", DWORD), ("scheduling", DWORD),
        ("io", c.c_uint64 * 6), ("process_memory", c.c_size_t), ("job_memory", c.c_size_t),
        ("peak_process", c.c_size_t), ("peak_job", c.c_size_t),
    ]


_init_attributes = _bind(kernel, "InitializeProcThreadAttributeList", w.BOOL, P, DWORD, DWORD, P)
_update = _bind(kernel, "UpdateProcThreadAttribute", w.BOOL, P, DWORD, c.c_size_t, P, c.c_size_t, P, P)
_free_attributes = _bind(kernel, "DeleteProcThreadAttributeList", None, P)
_create_job = _bind(kernel, "CreateJobObjectW", HANDLE, P, WCHAR)
_set_job = _bind(kernel, "SetInformationJobObject", w.BOOL, HANDLE, c.c_int, P, DWORD)
_new_sid = _bind(security, "CreateWellKnownSid", w.BOOL, c.c_int, P, P, w.LPDWORD)
_create = _bind(
    kernel, "CreateProcessW", w.BOOL, WCHAR, w.LPWSTR, P, P, w.BOOL, DWORD, P, WCHAR,
    c.POINTER(_StartupInfoEx), c.POINTER(_ProcessInfo),
)
_resume = _bind(kernel, "ResumeThread", DWORD, HANDLE)
_terminate = _bind(kernel, "TerminateProcess", w.BOOL, HANDLE, w.UINT)
_wait = _bind(kernel, "WaitForSingleObject", DWORD, HANDLE, DWORD)
_exit_code = _bind(kernel, "GetExitCodeProcess", w.BOOL, HANDLE, w.LPDWORD)


def _job(stack: ExitStack):
    job = _check(_create_job(None, None))
    stack.callback(_close, job)
    limits = _JobLimits()
    # KILL_ON_JOB_CLOSE | ACTIVE_PROCESS | PROCESS_MEMORY. No descendants.
    limits.flags = 0x2000 | 0x8 | 0x100
    limits.active = 1
    limits.process_memory = 512 * 1024 * 1024
    _check(_set_job(job, 9, c.byref(limits), c.sizeof(limits)))
    return job


@contextmanager
def _attributes(handles, job, container, network):
    """Use an AppContainer with no capabilities by default. Keep buffers alive through creation."""
    caps = _Capabilities(container.sid, None, 0, 0)
    if network:
        sid = c.create_string_buffer(68)  # SECURITY_MAX_SID_SIZE
        size = DWORD(c.sizeof(sid))
        _check(_new_sid(85, None, sid, c.byref(size)))  # WinCapabilityInternetClientSid
        entry = _SidAndAttributes(c.addressof(sid), 4)  # SE_GROUP_ENABLED
        caps.caps = c.pointer(entry)
        caps.count = 1
    attributes = (
        (0x20002, (HANDLE * 3)(*handles)),   # HANDLE_LIST, stdio only
        (0x20009, caps),                     # SECURITY_CAPABILITIES
        (0x2000D, (HANDLE * 1)(job)),        # JOB_LIST, attach at creation
    )
    length = c.c_size_t()
    _init_attributes(None, len(attributes), 0, c.byref(length))
    _check(length.value)
    buf = c.create_string_buffer(length.value)
    _check(_init_attributes(buf, len(attributes), 0, c.byref(length)))
    try:
        for key, value in attributes:
            _check(_update(buf, 0, key, c.byref(value), c.sizeof(value), None, None))
        yield c.addressof(buf)
    finally:
        _free_attributes(buf)


class _TokenCapabilities(c.Structure):
    _fields_ = [("count", DWORD), ("first", _SidAndAttributes)]


def _verify(process, container, network):
    # Check the suspended process before the loader or a single plugin byte runs.
    if not DWORD.from_buffer(_token_info(process, 29)).value:  # TokenIsAppContainer
        raise PermissionError("Windows 未授予 AppContainer 令牌")
    data = _token_info(process, 31)  # TokenAppContainerSid
    if _string_sid(P.from_buffer(data)) != container.sid_string:
        raise PermissionError("Windows AppContainer 标识不匹配")
    caps = _TokenCapabilities.from_buffer(_token_info(process, 30))  # TokenCapabilities
    if caps.count != int(network) or (network and _string_sid(caps.first.sid) != "S-1-15-3-1"):
        raise PermissionError("Windows AppContainer 能力与插件权限不匹配")


class Process:
    """The subset of subprocess.Popen used by the stdio RPC transport."""

    def __init__(self, info, streams):
        self.handle = info.process
        self.pid = info.pid
        self.stdin, self.stdout, self.stderr = streams
        self.returncode: int | None = None

    def poll(self):
        try:
            return self.wait(0)
        except subprocess.TimeoutExpired:
            return None

    def wait(self, timeout=None):
        if self.returncode is None:
            result = _wait(self.handle, 0xffffffff if timeout is None else max(0, int(timeout * 1000)))
            if result == 258:  # WAIT_TIMEOUT
                raise subprocess.TimeoutExpired("plugin", timeout)
            _check(result == 0)
            value = DWORD()
            _check(_exit_code(self.handle, c.byref(value)))
            self.returncode = value.value
        return self.returncode

    def kill(self):
        if self.poll() is None and not _terminate(self.handle, 1) and self.poll() is None:
            raise c.WinError(c.get_last_error())

    def close(self):
        try:
            self.kill()
            self.wait(5)
        finally:
            _close(self.handle)


def spawn(stack: ExitStack, container: Profile, argv: list[str], env: dict[str, str], *, network: bool):
    """Launch atomically inside a one-process job, with only the three pipe handles."""
    job = _job(stack)
    streams = []
    handles = []
    with ExitStack() as child:
        for mode in ("w", "r", "r"):
            read, write = os.pipe()
            local, remote = (write, read) if mode == "w" else (read, write)
            child.callback(os.close, remote)
            stream = os.fdopen(local, mode, buffering=1, encoding="utf-8", errors="replace")
            streams.append(stack.enter_context(stream))
            handle = msvcrt.get_osfhandle(remote)
            os.set_handle_inheritable(handle, True)
            handles.append(handle)
        with _attributes(handles, job, container, network) as attrs:
            startup = _StartupInfoEx()
            startup.size = c.sizeof(startup)
            startup.flags = 0x100  # STARTF_USESTDHANDLES
            startup.stdin, startup.stdout, startup.stderr = handles
            startup.attributes = attrs
            cmd = c.create_unicode_buffer(subprocess.list2cmdline(argv))
            block = c.create_unicode_buffer("".join(
                f"{key}={env[key]}\0" for key in sorted(env, key=str.casefold)
            ))
            info = _ProcessInfo()
            # NO_WINDOW | EXTENDED_STARTUPINFO_PRESENT | UNICODE_ENVIRONMENT | SUSPENDED
            flags = 0x08000000 | 0x80000 | 0x400 | 0x4
            _check(_create(argv[0], cmd, None, None, True, flags, block, str(Path(argv[0]).parent),
                           c.byref(startup), c.byref(info)))
            child.callback(_close, info.thread)
            proc = Process(info, streams)
            stack.callback(proc.close)
            _verify(info.process, container, network)
            _check(_resume(info.thread) == 1)
            return proc
