"""Bounded public web search adapter for the Yanxu Agent."""

from __future__ import annotations

import asyncio
import http.client
import json
import os
from html.parser import HTMLParser
from urllib import error as urllib_error
from urllib import request as urllib_request
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit, urlunsplit
from typing import Any

from .agent_tool_contracts import AgentToolContext
from .agent_tool_outcomes import ToolCancelled, ToolRejected
from .agent_tool_schemas import WebSearchArgs
from .web_search_settings import (
    API_KEY_ENV_NAMES as _API_KEY_ENV_NAMES,
    PROVIDER_ENV_NAME as _PROVIDER_ENV,
    configured_searxng_url,
    configured_search_api_key,
    read_web_search_config,
)

_SEARCH_ENDPOINT = "https://html.duckduckgo.com/html/"
_SEARCH_HOST = "html.duckduckgo.com"
_SEARCH_TIMEOUT_SECONDS = 12
_MAX_RESPONSE_BYTES = 2 * 1024 * 1024
_MAX_RESULT_URL_CHARS = 1_200
_MAX_TITLE_CHARS = 200
_MAX_SNIPPET_CHARS = 400
_PROVIDER_ORDER = ("tavily", "exa", "brave", "searxng")
_PROVIDER_LABELS = {
    "tavily": "Tavily",
    "exa": "Exa",
    "brave": "Brave Search",
    "searxng": "SearXNG",
    "duckduckgo": "DuckDuckGo",
}


class _SameOriginRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Allow redirects only when they stay on the configured provider origin."""

    def __init__(self, origin_url: str) -> None:
        super().__init__()
        self._origin = _url_origin(origin_url)

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        try:
            target_origin = _url_origin(newurl)
        except ValueError:
            target_origin = None
        if target_origin != self._origin:
            raise urllib_error.HTTPError(req.full_url, code, "search redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _url_origin(url: str) -> tuple[str, str, int]:
    parts = urlsplit(url)
    if parts.scheme not in {"http", "https"} or not parts.hostname:
        raise ValueError("provider URL must be an HTTP(S) URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("provider URL cannot contain credentials")
    port = parts.port or (443 if parts.scheme == "https" else 80)
    return parts.scheme.lower(), parts.hostname.casefold(), port


class _SameHostRedirectHandler(urllib_request.HTTPRedirectHandler):
    """Keep the fixed search request on its HTTPS provider host."""

    def redirect_request(self, req: Any, fp: Any, code: int, msg: str, headers: Any, newurl: str) -> Any:
        target = urlsplit(newurl)
        if (
            target.scheme != "https"
            or target.hostname != _SEARCH_HOST
            or target.port not in {None, 443}
        ):
            raise urllib_error.HTTPError(req.full_url, code, "search redirect refused", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class _DuckDuckGoResultParser(HTMLParser):
    """Extract only result title, destination, and snippet from DDG HTML."""

    def __init__(self, limit: int) -> None:
        super().__init__(convert_charrefs=True)
        self.limit = limit
        self.results: list[dict[str, str]] = []
        self._stack: list[tuple[str, frozenset[str]]] = []
        self._result: dict[str, Any] | None = None
        self._capture: dict[str, Any] | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attributes = dict(attrs)
        classes = frozenset((attributes.get("class") or "").split())
        depth = len(self._stack)
        if (
            self._result is None
            and tag == "div"
            and "result" in classes
            and not classes.intersection({"result--ad", "result--ads"})
        ):
            self._result = {
                "root_depth": depth,
                "title": "",
                "snippet": "",
                "href": "",
            }

        if self._result is not None and self._capture is None:
            if tag == "a" and "result__a" in classes:
                self._capture = {
                    "depth": depth,
                    "tag": tag,
                    "field": "title",
                    "href": attributes.get("href") or "",
                    "parts": [],
                }
            elif "result__snippet" in classes:
                self._capture = {
                    "depth": depth,
                    "tag": tag,
                    "field": "snippet",
                    "href": "",
                    "parts": [],
                }
        self._stack.append((tag, classes))

    def handle_endtag(self, tag: str) -> None:
        end_depth = next(
            (index for index in range(len(self._stack) - 1, -1, -1) if self._stack[index][0] == tag),
            -1,
        )
        if end_depth < 0:
            return

        if (
            self._capture is not None
            and self._capture["tag"] == tag
            and self._capture["depth"] == end_depth
            and self._result is not None
        ):
            field = str(self._capture["field"])
            limit = _MAX_TITLE_CHARS if field == "title" else _MAX_SNIPPET_CHARS
            value = _clean_text("".join(self._capture["parts"]), limit)
            self._result[field] = value
            if field == "title":
                self._result["href"] = str(self._capture["href"] or "")
            self._capture = None

        if (
            self._result is not None
            and tag == "div"
            and end_depth == self._result["root_depth"]
        ):
            title = str(self._result.get("title") or "")
            url = _destination_url(str(self._result.get("href") or ""))
            if title and url and len(self.results) < self.limit:
                self.results.append({
                    "title": title,
                    "url": url,
                    "snippet": str(self._result.get("snippet") or ""),
                })
            self._result = None
            self._capture = None

        del self._stack[end_depth:]

    def handle_data(self, data: str) -> None:
        if self._capture is None:
            return
        parts = self._capture["parts"]
        remaining = _MAX_SNIPPET_CHARS + _MAX_TITLE_CHARS - sum(map(len, parts))
        if remaining > 0:
            parts.append(data[:remaining])


def _clean_text(value: str, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit]


def _destination_url(href: str) -> str:
    try:
        candidate = urljoin(_SEARCH_ENDPOINT, str(href or "").strip())
        parts = urlsplit(candidate)
        if parts.hostname in {"duckduckgo.com", "www.duckduckgo.com"} and parts.path.rstrip("/") == "/l":
            candidate = parse_qs(parts.query).get("uddg", [""])[0]
            parts = urlsplit(candidate)
    except ValueError:
        return ""
    if (
        len(candidate) > _MAX_RESULT_URL_CHARS
        or any(ord(character) < 0x20 for character in candidate)
        or parts.scheme not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
        or parts.hostname.casefold() in {"duckduckgo.com", "www.duckduckgo.com"}
    ):
        return ""
    try:
        parts.port
    except ValueError:
        return ""
    return candidate


def _search_duckduckgo(query: str, limit: int) -> list[dict[str, str]]:
    url = f"{_SEARCH_ENDPOINT}?{urlencode({'q': query})}"
    request = urllib_request.Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "User-Agent": "Mozilla/5.0 (compatible; Yanxu/0.6.0a1; web search)",
        },
        method="GET",
    )
    opener = urllib_request.build_opener(_SameHostRedirectHandler())
    with opener.open(request, timeout=_SEARCH_TIMEOUT_SECONDS) as response:
        body = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(body) > _MAX_RESPONSE_BYTES:
            raise ToolRejected("web_search_response_too_large: 搜索服务返回内容超过限制。")
        charset = response.headers.get_content_charset() or "utf-8"
    try:
        html = body.decode(charset, errors="replace")
    except LookupError:
        html = body.decode("utf-8", errors="replace")
    parser = _DuckDuckGoResultParser(limit)
    parser.feed(html)
    if not parser.results:
        raise ToolRejected("web_search_no_parseable_results: 搜索服务没有返回可识别的结果。")

    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in parser.results:
        key = item["url"].casefold()
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def _provider_configuration(provider: str) -> dict[str, str] | None:
    if provider in _API_KEY_ENV_NAMES:
        api_key = configured_search_api_key(provider)
        return {"api_key": api_key} if api_key else None
    if provider == "searxng":
        base_url = configured_searxng_url()
        return {"base_url": base_url} if base_url else None
    if provider == "duckduckgo":
        return {}
    return None


def _select_provider() -> tuple[str, dict[str, str]]:
    environment_provider = os.getenv(_PROVIDER_ENV, "").strip().lower()
    requested = environment_provider or read_web_search_config()["provider"]
    aliases = {"ddg": "duckduckgo", "brave-search": "brave"}
    requested = aliases.get(requested, requested)
    supported = {*_PROVIDER_ORDER, "duckduckgo"}
    if requested != "auto" and requested not in supported:
        choices = ", ".join(("auto", *_PROVIDER_ORDER, "duckduckgo"))
        raise ToolRejected(f"web_search_provider_invalid: {_PROVIDER_ENV} must be one of {choices}.")

    if requested == "auto":
        for provider in _PROVIDER_ORDER:
            configured = _provider_configuration(provider)
            if configured is not None:
                return provider, configured
        # Keep existing installations working while allowing the managed APIs
        # and a self-hosted SearXNG instance to take priority when configured.
        return "duckduckgo", {}

    configured = _provider_configuration(requested)
    if configured is None:
        if requested == "searxng":
            detail = "请在“模型与连接”设置中填写 SearXNG 地址，或设置服务端环境变量"
        else:
            detail = "请在“模型与连接”设置中填写 API 密钥，或设置服务端环境变量"
        raise ToolRejected(f"web_search_provider_not_configured: {requested} is selected; {detail}.")
    return requested, configured


def _request_provider_json(
    url: str,
    *,
    provider_origin: str,
    headers: dict[str, str],
    payload: dict[str, Any] | None = None,
) -> dict[str, Any]:
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    request = urllib_request.Request(
        url,
        data=body,
        headers={"Accept": "application/json", "User-Agent": "Yanxu/0.6.0a1 web search", **headers},
        method="POST" if body is not None else "GET",
    )
    opener = urllib_request.build_opener(_SameOriginRedirectHandler(provider_origin))
    with opener.open(request, timeout=_SEARCH_TIMEOUT_SECONDS) as response:
        response_body = response.read(_MAX_RESPONSE_BYTES + 1)
        if len(response_body) > _MAX_RESPONSE_BYTES:
            raise ToolRejected("web_search_response_too_large: 搜索服务返回内容超过限制。")
    try:
        data = json.loads(response_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ToolRejected("web_search_no_parseable_results: 搜索服务没有返回可识别的结果。") from None
    if not isinstance(data, dict):
        raise ToolRejected("web_search_no_parseable_results: 搜索服务没有返回可识别的结果。")
    return data


def _validated_result_url(value: Any) -> str:
    candidate = str(value or "").strip()
    try:
        parts = urlsplit(candidate)
        _ = parts.port
    except ValueError:
        return ""
    if (
        len(candidate) > _MAX_RESULT_URL_CHARS
        or any(ord(character) < 0x20 for character in candidate)
        or parts.scheme.lower() not in {"http", "https"}
        or not parts.hostname
        or parts.username is not None
        or parts.password is not None
    ):
        return ""
    return candidate


def _snippet_value(value: Any) -> str:
    if isinstance(value, (list, tuple)):
        value = " … ".join(str(part) for part in value if part)
    return _clean_text(str(value or ""), _MAX_SNIPPET_CHARS)


def _normalize_results(items: Any, limit: int) -> list[dict[str, str]]:
    if not isinstance(items, list):
        raise ToolRejected("web_search_no_parseable_results: 搜索服务没有返回可识别的结果。")
    unique: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        url = _validated_result_url(item.get("url"))
        if not url or url.casefold() in seen:
            continue
        title = _clean_text(str(item.get("title") or ""), _MAX_TITLE_CHARS)
        if not title:
            title = urlsplit(url).hostname or url
        unique.append({
            "title": title,
            "url": url,
            "snippet": _snippet_value(item.get("snippet")),
        })
        seen.add(url.casefold())
        if len(unique) >= limit:
            break
    if not unique:
        raise ToolRejected("web_search_no_parseable_results: 搜索服务没有返回可识别的结果。")
    return unique


def _search_tavily(query: str, limit: int, api_key: str) -> list[dict[str, str]]:
    endpoint = "https://api.tavily.com/search"
    data = _request_provider_json(
        endpoint,
        provider_origin=endpoint,
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        payload={
            "query": query,
            "search_depth": "basic",
            "max_results": min(limit, 20),
            "include_answer": False,
            "include_raw_content": False,
        },
    )
    items = data.get("results")
    if isinstance(items, list):
        items = [
            {"title": item.get("title"), "url": item.get("url"), "snippet": item.get("content")}
            for item in items
            if isinstance(item, dict)
        ]
    return _normalize_results(items, limit)


def _search_exa(query: str, limit: int, api_key: str) -> list[dict[str, str]]:
    endpoint = "https://api.exa.ai/search"
    data = _request_provider_json(
        endpoint,
        provider_origin=endpoint,
        headers={"x-api-key": api_key, "Content-Type": "application/json"},
        payload={
            "query": query,
            "type": "auto",
            "numResults": min(limit, 100),
            "contents": {"highlights": True},
        },
    )
    items = data.get("results")
    if isinstance(items, list):
        items = [
            {
                "title": item.get("title"),
                "url": item.get("url"),
                "snippet": item.get("highlights") or item.get("summary") or item.get("text"),
            }
            for item in items
            if isinstance(item, dict)
        ]
    return _normalize_results(items, limit)


def _search_brave(query: str, limit: int, api_key: str) -> list[dict[str, str]]:
    endpoint = "https://api.search.brave.com/res/v1/web/search"
    url = f"{endpoint}?{urlencode({'q': query, 'count': min(limit, 20)})}"
    data = _request_provider_json(
        url,
        provider_origin=endpoint,
        headers={"X-Subscription-Token": api_key},
    )
    web_results = data.get("web")
    items = web_results.get("results") if isinstance(web_results, dict) else None
    if isinstance(items, list):
        items = [
            {"title": item.get("title"), "url": item.get("url"), "snippet": item.get("description")}
            for item in items
            if isinstance(item, dict)
        ]
    return _normalize_results(items, limit)


def _searxng_endpoint(base_url: str) -> str:
    try:
        parts = urlsplit(base_url.strip())
        origin = _url_origin(base_url.strip())
    except ValueError:
        raise ToolRejected("web_search_provider_config_invalid: SearXNG 地址格式无效。") from None
    if parts.query or parts.fragment:
        raise ToolRejected("web_search_provider_config_invalid: SearXNG 地址不能包含查询参数或片段。")
    if parts.scheme == "http" and parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ToolRejected("web_search_provider_config_invalid: SearXNG 远程实例必须使用 HTTPS。")
    path = parts.path.rstrip("/")
    if any(segment in {".", ".."} for segment in path.split("/")):
        raise ToolRejected("web_search_provider_config_invalid: SearXNG 地址路径无效。")
    endpoint = urlunsplit((origin[0], parts.netloc, f"{path}/search", "", ""))
    return endpoint


def _search_searxng(query: str, limit: int, base_url: str) -> list[dict[str, str]]:
    endpoint = _searxng_endpoint(base_url)
    url = f"{endpoint}?{urlencode({'q': query, 'format': 'json'})}"
    data = _request_provider_json(url, provider_origin=endpoint, headers={})
    return _normalize_results(data.get("results"), limit)


def _search_provider(provider: str, configuration: dict[str, str], query: str, limit: int) -> list[dict[str, str]]:
    if provider == "tavily":
        return _search_tavily(query, limit, configuration["api_key"])
    if provider == "exa":
        return _search_exa(query, limit, configuration["api_key"])
    if provider == "brave":
        return _search_brave(query, limit, configuration["api_key"])
    if provider == "searxng":
        return _search_searxng(query, limit, configuration["base_url"])
    return _search_duckduckgo(query, limit)


async def web_search(ctx: AgentToolContext, args: WebSearchArgs) -> dict[str, Any]:
    """Search the public web; result URLs are returned but never fetched."""

    if ctx.is_cancelled is not None and ctx.is_cancelled():
        raise ToolCancelled("The Agent run was cancelled before web search started.")
    query = args.query.strip()
    provider, configuration = _select_provider()
    try:
        results = await asyncio.wait_for(
            asyncio.to_thread(_search_provider, provider, configuration, query, args.max_results),
            timeout=_SEARCH_TIMEOUT_SECONDS + 3,
        )
    except asyncio.CancelledError:
        raise
    except asyncio.TimeoutError as exc:
        raise ToolRejected("web_search_timeout: 网页搜索超时，请稍后重试。") from exc
    except urllib_error.HTTPError as exc:
        label = _PROVIDER_LABELS[provider]
        if exc.code == 429:
            detail = "请求过于频繁或额度不足"
        elif exc.code in {401, 403}:
            detail = "认证失败或服务拒绝请求"
        else:
            detail = f"返回 HTTP {exc.code}"
        raise ToolRejected(f"web_search_provider_error: {label}{detail}。") from None
    except (urllib_error.URLError, http.client.HTTPException, OSError, TimeoutError, ValueError) as exc:
        raise ToolRejected(f"web_search_unavailable: 暂时无法连接{_PROVIDER_LABELS[provider]}。") from exc

    if ctx.is_cancelled is not None and ctx.is_cancelled():
        raise ToolCancelled("The Agent run was cancelled during web search.")
    return {
        "query": query,
        "provider": _PROVIDER_LABELS[provider],
        "count": len(results),
        "results": results,
    }
