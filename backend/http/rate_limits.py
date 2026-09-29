"""Per-app SlowAPI limiters for HTTP endpoints."""

from __future__ import annotations

import functools
import inspect
import threading
from collections.abc import Callable
from typing import Any

from slowapi import Limiter
from slowapi.util import get_remote_address

_registration_lock = threading.RLock()


def create_limiter(*, enabled: bool) -> Limiter:
    """Create isolated rate-limit storage for one app runtime."""

    return Limiter(
        key_func=get_remote_address,
        default_limits=["200/hour"],
        enabled=enabled,
    )


def _bound_endpoint(limiter: Limiter, endpoint: Callable[..., Any], limit: str):
    """Bind one endpoint's declared limit to the limiter owned by its app."""

    bound = getattr(limiter, "_storyide_bound_endpoints", None)
    if bound is None:
        with _registration_lock:
            bound = getattr(limiter, "_storyide_bound_endpoints", None)
            if bound is None:
                bound = {}
                setattr(limiter, "_storyide_bound_endpoints", bound)
    with _registration_lock:
        wrapped = bound.get(endpoint)
        if wrapped is None:
            wrapped = limiter.limit(limit)(endpoint)
            bound[endpoint] = wrapped
        return wrapped


def rate_limit(limit: str):
    """Apply a limit using ``request.app.state.limiter`` at request time.

    SlowAPI's normal decorator captures the limiter object during module import.
    StoryIDE supports multiple app runtimes in one process, so each route wrapper
    resolves and caches a SlowAPI wrapper against the app handling that request.
    """

    def decorate(endpoint: Callable[..., Any]):
        signature = inspect.signature(endpoint)
        parameter_names = list(signature.parameters)
        request_name = next(
            (name for name in ("request", "websocket") if name in signature.parameters),
            None,
        )
        if request_name is None:
            raise TypeError(f'limited endpoint "{endpoint.__name__}" must accept request')
        request_index = parameter_names.index(request_name)

        def get_request(args, kwargs):
            request = kwargs.get(request_name)
            if request is None and request_index < len(args):
                request = args[request_index]
            if request is None:
                raise TypeError(f'limited endpoint "{endpoint.__name__}" did not receive request')
            return request

        if inspect.iscoroutinefunction(endpoint):

            @functools.wraps(endpoint)
            async def async_wrapper(*args, **kwargs):
                request = get_request(args, kwargs)
                limiter = request.app.state.limiter
                if not getattr(limiter, "enabled", False):
                    return await endpoint(*args, **kwargs)
                wrapped = _bound_endpoint(limiter, endpoint, limit)
                return await wrapped(*args, **kwargs)

            return async_wrapper

        @functools.wraps(endpoint)
        def sync_wrapper(*args, **kwargs):
            request = get_request(args, kwargs)
            limiter = request.app.state.limiter
            if not getattr(limiter, "enabled", False):
                return endpoint(*args, **kwargs)
            wrapped = _bound_endpoint(limiter, endpoint, limit)
            return wrapped(*args, **kwargs)

        return sync_wrapper

    return decorate
