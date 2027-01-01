"""Check Windows credential-file permissions for the two offline CLI entry points."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def acl_principals(raw: str) -> list[tuple[str, str]]:
    rules = []
    for line in raw.splitlines():
        identity, _, kind = line.strip().partition("|")
        if identity and kind:
            rules.append((identity, kind.strip().lower()))
    return rules


def acl_is_private(
    rules: list[tuple[str, str]], current: str, *, owner: str = "", allow_admins: bool = True
) -> bool:
    """Only the caller, SYSTEM and optionally local administrators may have grants."""

    if not current or any(kind.lower() not in ("allow", "deny") for _, kind in rules):
        return False
    allowed = {current.lower(), "s-1-5-18", r"nt authority\system"}
    if allow_admins:
        allowed.update(("s-1-5-32-544", r"builtin\administrators"))
    if owner and owner.lower() not in allowed:
        return False
    if owner == current:
        allowed.add("s-1-3-4")  # OWNER RIGHTS, used by private_temp_file
    grantees = {name.lower() for name, kind in rules if kind.lower() == "allow"}
    return bool(grantees) and grantees <= allowed


# Use Windows PowerShell's .NET Framework directly. Get-Acl requires optional module
# auto-loading and translated account names can coincide across different domains.
_READ_ACCESS = """
$ErrorActionPreference = 'Stop'
$acl = [System.IO.File]::GetAccessControl($env:STORYIDE_ACL_TARGET)
$sid = [System.Security.Principal.SecurityIdentifier]
$current = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
[Console]::WriteLine($current + '|' + $acl.GetOwner($sid).Value)
foreach ($rule in $acl.GetAccessRules($true, $true, $sid)) {
    [Console]::WriteLine($rule.IdentityReference.Value + '|' + $rule.AccessControlType)
}
"""


def _powershell() -> str:
    if sys.platform != "win32":
        raise OSError("Windows ACLs are unavailable")
    import ctypes

    directory = ctypes.create_unicode_buffer(32768)
    n = ctypes.windll.kernel32.GetSystemDirectoryW(directory, len(directory))
    if not 0 < n < len(directory):
        raise ctypes.WinError()
    return os.path.join(directory.value, "WindowsPowerShell", "v1.0", "powershell.exe")


def windows_file_is_private(path: Path, *, allow_admins: bool = True) -> tuple[bool, str]:
    try:
        proc = subprocess.run(
            [_powershell(), "-NoProfile", "-NonInteractive", "-Command", _READ_ACCESS],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=15,
            env={**os.environ, "STORYIDE_ACL_TARGET": str(path)},
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return False, f"读 ACL 失败（{type(exc).__name__}）"
    if proc.returncode:
        return False, f"读 ACL 退出码 {proc.returncode}"
    header, _, raw = (proc.stdout or "").partition("\n")
    current, _, owner = header.partition("|")
    rules = acl_principals(raw)
    if (not current.startswith("S-1-") or not owner.startswith("S-1-")
            or len(rules) != len(raw.splitlines())):
        return False, "读 ACL 失败（格式无效）"
    return acl_is_private(rules, current, owner=owner, allow_admins=allow_admins), "acl"
