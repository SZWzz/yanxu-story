"""Read-only client for the account service's `/v1/me`.

The engine never owns accounts (that is `yanxu-server`), but it does need to *report*
whether the account service is reachable so the UI can distinguish "offline" from
"logged out". This module is deliberately tiny and dependency-free (stdlib ``urllib``):

* no token is ever written to the vault, a backup or a log line;
* a 401/403 is "unauthorized", a network error or 5xx is "offline" -- never a fabricated
  "ok", and never a raised exception that would take the writing workspace down;
* an unconfigured deployment reports ``not_configured`` instead of pretending to be online.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
import json
import os
import ssl
from typing import Any, Callable, Mapping
from urllib import error as urlerror
from urllib import request as urlrequest

DEFAULT_TIMEOUT_SECONDS = 3.0

#: PEM file that signs the account service's certificate (``identity.ca_bundle``).
#: Empty means "use the platform trust store", which is what a CA-issued certificate
#: needs; a self-signed NAS certificate is trusted by naming its file here instead.
CA_BUNDLE_ENV = "STORYIDE_IDENTITY_CA"

#: What the engine calls itself at the account service. Cloudflare fronts the public
#: entry (`https://yanxu.983226.xyz:8443`) and its browser-signature filter answers the
#: stdlib default `Python-urllib/x.y` with 1010 "Access denied"; an explicit product
#: token is both the fix and ordinary API etiquette.
USER_AGENT = "yanxu-story-engine"

IdentityStatus = str  # "ok" | "offline" | "unauthorized" | "not_configured"


def _is_certificate_rejection(reason: object) -> bool:
    """Whether a transport failure is the TLS peer's certificate being refused."""

    if isinstance(reason, ssl.SSLCertVerificationError):
        return True
    return isinstance(reason, ssl.SSLError) and "CERTIFICATE_VERIFY_FAILED" in str(reason)


@lru_cache(maxsize=8)
def _ssl_context(ca_bundle: str) -> ssl.SSLContext:
    """A default-verifying TLS context, optionally rooted at one PEM file.

    Verification is never disabled here: ``ca_bundle`` adds a trust anchor, so a
    hostname mismatch or an expired certificate still fails. A bad path is a
    configuration error (``tls_config``), not an outage.
    """

    try:
        return ssl.create_default_context(cafile=ca_bundle or None)
    except (OSError, ssl.SSLError, ValueError) as exc:
        raise IdentityError("tls_config", f"identity CA bundle is unusable: {exc}") from exc


@dataclass(frozen=True)
class RemoteIdentity:
    status: IdentityStatus
    user_id: str = ""
    display_name: str = ""
    detail: str = ""

    def public(self) -> dict[str, str]:
        """Shape returned to the browser. Never includes the token or the raw body."""

        return {
            "status": self.status,
            "user_id": self.user_id,
            "display_name": self.display_name,
            "detail": self.detail,
        }


def identity_from_env(environ: Mapping[str, str] | None = None) -> tuple[str, str] | None:
    """Return ``(base_url, token)`` when both are configured, else ``None``."""

    env = os.environ if environ is None else environ
    base_url = str(env.get("STORYIDE_IDENTITY_URL", "")).strip().rstrip("/")
    token = str(env.get("STORYIDE_IDENTITY_TOKEN", "")).strip()
    if not base_url or not token:
        return None
    if not base_url.startswith(("http://", "https://")):
        return None
    return base_url, token


def identity_ca_from_env(environ: Mapping[str, str] | None = None) -> str:
    """The trust anchor named by ``STORYIDE_IDENTITY_CA``, or an empty string."""

    env = os.environ if environ is None else environ
    return str(env.get(CA_BUNDLE_ENV, "")).strip()


class RemoteIdentityClient:
    """One bounded GET per call; failures become explicit statuses."""

    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        ca_bundle: str = "",
        urlopen: Callable[..., Any] | None = None,
    ) -> None:
        self.base_url = str(base_url).rstrip("/")
        self._token = str(token or "")
        self.timeout = float(timeout)
        self._ca_bundle = str(ca_bundle or "").strip()
        self._urlopen = urlopen

    def fetch(self) -> RemoteIdentity:
        opener = self._urlopen
        kwargs: dict[str, Any] = {"timeout": self.timeout}
        if opener is None:
            opener = urlrequest.urlopen
            if self.base_url.startswith("https://"):
                try:
                    kwargs["context"] = _ssl_context(self._ca_bundle)
                except IdentityError as exc:
                    return RemoteIdentity(status="offline", detail=str(exc)[:120])
        request = urlrequest.Request(
            f"{self.base_url}/v1/me",
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {self._token}",
                "User-Agent": USER_AGENT,
            },
            method="GET",
        )
        try:
            with opener(request, **kwargs) as response:
                status = int(getattr(response, "status", 200))
                payload = response.read(64 * 1024)
        except urlerror.HTTPError as exc:
            if int(exc.code) in {401, 403}:
                return RemoteIdentity(status="unauthorized", detail="account service refused the token")
            return RemoteIdentity(status="offline", detail=f"account service returned {exc.code}")
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", None) or type(exc).__name__
            return RemoteIdentity(status="offline", detail=str(reason)[:120])
        except Exception as exc:  # noqa: BLE001 - a probe must never take the workspace down
            return RemoteIdentity(status="offline", detail=type(exc).__name__)

        if status != 200:
            return RemoteIdentity(status="offline", detail=f"account service returned {status}")
        try:
            body = json.loads(payload.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return RemoteIdentity(status="offline", detail="account service returned invalid JSON")
        if not isinstance(body, dict):
            return RemoteIdentity(status="offline", detail="account service returned an unexpected body")
        user_id = str(body.get("user_id") or "").strip()
        if not user_id:
            return RemoteIdentity(status="offline", detail="account service returned no user id")
        return RemoteIdentity(
            status="ok",
            user_id=user_id,
            display_name=str(body.get("display_name") or ""),
        )


def current_identity(environ: Mapping[str, str] | None = None) -> RemoteIdentity:
    """Fetch the account identity for the environment, or report why it is unavailable."""

    configured = identity_from_env(environ)
    if configured is None:
        return RemoteIdentity(status="not_configured", detail="identity service is not configured")
    base_url, token = configured
    return RemoteIdentityClient(base_url, token, ca_bundle=identity_ca_from_env(environ)).fetch()


# ── 登录/刷新/登出客户端（服务端契约 §3.1–§3.4） ───────────────────────────


@dataclass(frozen=True)
class IdentitySession:
    """The tokens a login or refresh returns. Never logged, never persisted in clear."""

    access_token: str
    refresh_token: str
    expires_in: int = 0
    refresh_expires_in: int = 0
    user: dict[str, Any] | None = None

    def public(self) -> dict[str, Any]:
        user = dict(self.user or {})
        return {
            "user": {
                key: str(user.get(key) or "")
                for key in ("user_id", "email", "display_name", "status")
            },
            "expires_in": int(self.expires_in),
        }


class IdentityError(RuntimeError):
    """A classified account-service failure. ``code`` is stable for the UI."""

    def __init__(
        self,
        code: str,
        message: str = "",
        *,
        status: int = 0,
        retry_after: int = 0,
        detail: str = "",
    ) -> None:
        super().__init__(message or code)
        self.code = code
        self.status = int(status)
        self.retry_after = int(retry_after)
        #: Audit-safe explanation (never a token). Callers may record it verbatim.
        self.detail = str(detail or "")


class IdentityClient:
    """Minimal JSON client for the account service (stdlib only)."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 5.0,
        ca_bundle: str = "",
        urlopen: Callable[..., Any] | None = None,
    ) -> None:
        self.base_url = str(base_url).rstrip("/")
        self.timeout = float(timeout)
        self.ca_bundle = str(ca_bundle or "").strip()
        self._urlopen = urlopen
        self._context: ssl.SSLContext | None = None

    def _tls_context(self) -> ssl.SSLContext:
        if self._context is None:
            self._context = _ssl_context(self.ca_bundle)
        return self._context

    # ── transport ────────────────────────────────────────────────────────
    @staticmethod
    def _error_code(body: bytes) -> str:
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return ""
        error = payload.get("error") if isinstance(payload, dict) else None
        return str((error or {}).get("code") or "") if isinstance(error, dict) else ""

    def _request(
        self,
        method: str,
        path: str,
        *,
        payload: dict[str, Any] | None = None,
        token: str = "",
        expect_no_content: bool = False,
    ) -> dict[str, Any]:
        opener = self._urlopen
        kwargs: dict[str, Any] = {"timeout": self.timeout}
        if opener is None:
            opener = urlrequest.urlopen
            if self.base_url.startswith("https://"):
                # Trust comes from `ca_bundle`; verification is never switched off.
                kwargs["context"] = self._tls_context()
        data = None if payload is None else json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if token:
            headers["Authorization"] = f"Bearer {token}"
        request = urlrequest.Request(
            f"{self.base_url}{path}", data=data, headers=headers, method=method
        )
        try:
            with opener(request, **kwargs) as response:
                status = int(getattr(response, "status", 200))
                body = response.read(256 * 1024)
                response_headers = getattr(response, "headers", {}) or {}
        except urlerror.HTTPError as exc:
            body = exc.read() if hasattr(exc, "read") else b""
            code = self._error_code(body)
            status = int(exc.code)
            retry = 0
            try:
                retry = int(str(exc.headers.get("Retry-After", "0")).strip() or 0)
            except (AttributeError, TypeError, ValueError):
                retry = 0
            if status == 429 or code == "locked":
                raise IdentityError("locked", "too many failed sign-ins", status=status, retry_after=retry) from exc
            if status == 401:
                mapped = "unauthorized" if code in {"", "invalid_refresh_token", "unauthorized"} else code
                raise IdentityError(mapped, code or "unauthorized", status=status) from exc
            if status == 404:
                raise IdentityError("not_supported", "the account service has no such endpoint", status=status) from exc
            if status == 409:
                raise IdentityError(code or "stale_revision", "the account copy is newer", status=status) from exc
            if status == 422:
                raise IdentityError("invalid_request", "request was rejected", status=status) from exc
            raise IdentityError(code or "unexpected", f"account service returned {status}", status=status) from exc
        except (urlerror.URLError, TimeoutError, OSError) as exc:
            reason = getattr(exc, "reason", None) or type(exc).__name__
            if _is_certificate_rejection(reason):
                # An HTTPS certificate the client will not accept is a trust
                # configuration problem; calling it "offline" would hide the fix.
                raise IdentityError(
                    "tls_config", f"account service certificate was rejected: {reason}"
                ) from exc
            raise IdentityError("offline", str(reason)[:120]) from exc

        if expect_no_content and status in {200, 204}:
            return {}
        if status not in {200, 201}:
            raise IdentityError("unexpected", f"account service returned {status}", status=status)
        try:
            parsed = json.loads(body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise IdentityError("unexpected", "account service returned invalid JSON") from exc
        if not isinstance(parsed, dict):
            raise IdentityError("unexpected", "account service returned an unexpected body")
        return parsed

    # ── endpoints ────────────────────────────────────────────────────────
    def login(self, email: str, password: str, *, device_name: str = "") -> IdentitySession:
        payload: dict[str, Any] = {"email": email, "password": password}
        if device_name:
            payload["device_name"] = device_name
        body = self._request("POST", "/v1/auth/login", payload=payload)
        return self._session(body, include_user=True)

    def register(
        self,
        email: str,
        password: str,
        invite_code: str,
        *,
        display_name: str = "",
        device_name: str = "",
    ) -> IdentitySession:
        """Create an account with a one-time invite and receive a session for it."""

        payload: dict[str, Any] = {
            "email": email,
            "password": password,
            "invite_code": invite_code,
        }
        if display_name:
            payload["display_name"] = display_name
        if device_name:
            payload["device_name"] = device_name
        body = self._request("POST", "/v1/auth/register", payload=payload)
        return self._session(body, include_user=True)

    def refresh(self, refresh_token: str) -> IdentitySession:
        body = self._request("POST", "/v1/auth/refresh", payload={"refresh_token": refresh_token})
        return self._session(body, include_user=False)

    def logout(self, access_token: str) -> None:
        self._request("POST", "/v1/auth/logout", token=access_token, expect_no_content=True)

    def me(self, access_token: str) -> dict[str, Any]:
        return self._request("GET", "/v1/me", token=access_token)

    def settings(self, access_token: str) -> dict[str, Any]:
        """The account's non-secret settings document (never contains a key)."""

        return self._request("GET", "/v1/me/settings", token=access_token)

    def put_settings(
        self,
        access_token: str,
        *,
        base_revision: int,
        settings: Mapping[str, Any],
    ) -> dict[str, Any]:
        return self._request(
            "PUT",
            "/v1/me/settings",
            token=access_token,
            payload={"base_revision": int(base_revision), "settings": dict(settings)},
        )

    @staticmethod
    def _session(body: dict[str, Any], *, include_user: bool) -> IdentitySession:
        access = str(body.get("access_token") or "")
        refresh = str(body.get("refresh_token") or "")
        if not access or not refresh:
            raise IdentityError("unexpected", "account service returned no tokens")
        user = body.get("user") if include_user else None
        return IdentitySession(
            access_token=access,
            refresh_token=refresh,
            expires_in=int(body.get("expires_in") or 0),
            refresh_expires_in=int(body.get("refresh_expires_in") or 0),
            user=user if isinstance(user, dict) else None,
        )
