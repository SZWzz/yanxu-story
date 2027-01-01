"""Check actual permissions of a local settings file on the host OS."""

import os
import stat
from pathlib import Path


def assert_private_file(path: Path) -> None:
    assert path.is_file()
    if os.name != "nt":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        return
    import ctypes
    from ctypes import wintypes

    advapi = ctypes.WinDLL("advapi32", use_last_error=True)
    security = ctypes.create_string_buffer(65536)
    size = wintypes.DWORD()
    # DACL_SECURITY_INFORMATION. Windows' st_mode remains 0666 even on a private file.
    if not advapi.GetFileSecurityW(str(path), 4, security, len(security), ctypes.byref(size)):
        raise ctypes.WinError(ctypes.get_last_error())
    text = wintypes.LPWSTR()
    if not advapi.ConvertSecurityDescriptorToStringSecurityDescriptorW(
        security, 1, 4, ctypes.byref(text), None
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        rights = (text.value or "").split("(")
        assert rights[0].startswith("D:P"), "The file still inherits permissions from its parent"
        assert sorted(rights[1:]) == ["A;;FA;;;OW)", "A;;FA;;;SY)"]
    finally:
        ctypes.windll.kernel32.LocalFree(text)
