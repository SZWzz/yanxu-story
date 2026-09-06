"""Minimal OS secret-store adapters with a safe process-local fallback."""

from __future__ import annotations

import os
import shutil
import subprocess
import ctypes
from ctypes import wintypes
from typing import Protocol


class SecretStoreUnavailable(RuntimeError):
    """The host has no usable OS secret store."""


class SecretStore(Protocol):
    name: str
    durable: bool

    def get(self, account: str) -> str: ...

    def set(self, account: str, value: str) -> None: ...

    def delete(self, account: str) -> None: ...


class MemorySecretStore:
    name = "process-memory"
    durable = False

    def __init__(self) -> None:
        self.values: dict[str, str] = {}

    def get(self, account: str) -> str:
        return self.values.get(account, "")

    def set(self, account: str, value: str) -> None:
        self.values[account] = str(value)

    def delete(self, account: str) -> None:
        self.values.pop(account, None)


class CommandSecretStore:
    """Use macOS Keychain or freedesktop Secret Service without new deps."""

    def __init__(self, command: str, *, service: str = "StoryOS/RAG") -> None:
        self.command = command
        self.service = service
        self.name = "os-keychain"
        self.durable = True

    def _run(self, args: list[str], *, input_text: str | None = None) -> subprocess.CompletedProcess[str]:
        try:
            return subprocess.run(
                args,
                input=input_text,
                capture_output=True,
                text=True,
                timeout=5,
                check=False,
            )
        except (FileNotFoundError, OSError, subprocess.TimeoutExpired) as exc:
            raise SecretStoreUnavailable("OS secret store is unavailable") from exc

    def get(self, account: str) -> str:
        if self.command == "security":
            result = self._run([self.command, "find-generic-password", "-a", account, "-s", self.service, "-w"])
            if result.returncode == 44:
                return ""
            if result.returncode != 0:
                raise SecretStoreUnavailable(result.stderr.strip() or "Keychain lookup failed")
            return result.stdout.rstrip("\n")
        result = self._run([self.command, "lookup", "service", self.service, "account", account])
        if result.returncode == 1:
            return ""
        if result.returncode != 0:
            raise SecretStoreUnavailable(result.stderr.strip() or "Secret Service lookup failed")
        return result.stdout.rstrip("\n")

    def set(self, account: str, value: str) -> None:
        if self.command == "security":
            result = self._run([self.command, "add-generic-password", "-U", "-a", account, "-s", self.service, "-w", value])
        else:
            result = self._run([self.command, "store", "--label", self.service, "service", self.service, "account", account], input_text=f"{value}\n")
        if result.returncode != 0:
            raise SecretStoreUnavailable(result.stderr.strip() or "OS secret store write failed")

    def delete(self, account: str) -> None:
        if self.command == "security":
            result = self._run([self.command, "delete-generic-password", "-a", account, "-s", self.service])
            if result.returncode in {0, 44}:
                return
        else:
            result = self._run([self.command, "clear", "service", self.service, "account", account])
            if result.returncode in {0, 1}:
                return
        raise SecretStoreUnavailable(result.stderr.strip() or "OS secret store delete failed")


if os.name == "nt":
    class _WindowsCredential(wintypes.Structure):
        _fields_ = [
            ("Flags", wintypes.DWORD),
            ("Type", wintypes.DWORD),
            ("TargetName", wintypes.LPWSTR),
            ("Comment", wintypes.LPWSTR),
            ("LastWritten", wintypes.FILETIME),
            ("CredentialBlobSize", wintypes.DWORD),
            ("CredentialBlob", ctypes.POINTER(ctypes.c_byte)),
            ("Persist", wintypes.DWORD),
            ("AttributeCount", wintypes.DWORD),
            ("Attributes", ctypes.c_void_p),
            ("TargetAlias", wintypes.LPWSTR),
            ("UserName", wintypes.LPWSTR),
        ]


    class WindowsCredentialStore:
        """Small stdlib-only adapter for the current user's Credential Manager."""

        name = "windows-credential-manager"
        durable = True
        _type_generic = 1
        _persist_local = 2
        _not_found = 1168

        def __init__(self, *, service: str = "StoryOS/RAG") -> None:
            self.service = service
            try:
                self._api = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
                self._api.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(_WindowsCredential))]
                self._api.CredReadW.restype = wintypes.BOOL
                self._api.CredWriteW.argtypes = [ctypes.POINTER(_WindowsCredential), wintypes.DWORD]
                self._api.CredWriteW.restype = wintypes.BOOL
                self._api.CredDeleteW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD]
                self._api.CredDeleteW.restype = wintypes.BOOL
                self._api.CredFree.argtypes = [ctypes.c_void_p]
                self._api.CredFree.restype = None
            except (AttributeError, OSError) as exc:
                raise SecretStoreUnavailable("Windows Credential Manager is unavailable") from exc

        def _target(self, account: str) -> str:
            return f"{self.service}:{account}"

        def get(self, account: str) -> str:
            credential = ctypes.POINTER(_WindowsCredential)()
            target = self._target(account)
            if not self._api.CredReadW(target, self._type_generic, 0, ctypes.byref(credential)):
                error = ctypes.get_last_error()
                if error == self._not_found:
                    return ""
                raise SecretStoreUnavailable(f"Windows credential lookup failed ({error})")
            try:
                raw = ctypes.string_at(credential.contents.CredentialBlob, credential.contents.CredentialBlobSize)
                return raw.decode("utf-8")
            except (UnicodeDecodeError, ValueError) as exc:
                raise SecretStoreUnavailable("Windows credential is not valid UTF-8") from exc
            finally:
                self._api.CredFree(credential)

        def set(self, account: str, value: str) -> None:
            raw = str(value).encode("utf-8")
            blob = ctypes.create_string_buffer(raw)
            target = self._target(account)
            credential = _WindowsCredential(
                Type=self._type_generic,
                TargetName=target,
                CredentialBlobSize=len(raw),
                CredentialBlob=ctypes.cast(blob, ctypes.POINTER(ctypes.c_byte)),
                Persist=self._persist_local,
                UserName=account,
            )
            if not self._api.CredWriteW(ctypes.byref(credential), 0):
                error = ctypes.get_last_error()
                raise SecretStoreUnavailable(f"Windows credential write failed ({error})")

        def delete(self, account: str) -> None:
            target = self._target(account)
            if self._api.CredDeleteW(target, self._type_generic, 0):
                return
            error = ctypes.get_last_error()
            if error != self._not_found:
                raise SecretStoreUnavailable(f"Windows credential delete failed ({error})")


def create_secret_store(*, service: str = "StoryOS/RAG") -> SecretStore:
    requested = os.getenv("STORYOS_SECRET_STORE", "").strip().lower()
    if requested in {"memory", "process"}:
        return MemorySecretStore()
    if requested in {"keychain", "os", ""}:
        if os.name == "nt":
            try:
                return WindowsCredentialStore(service=service)
            except SecretStoreUnavailable:
                return MemorySecretStore()
        if shutil.which("security"):
            return CommandSecretStore("security", service=service)
        if shutil.which("secret-tool"):
            return CommandSecretStore("secret-tool", service=service)
    return MemorySecretStore()
