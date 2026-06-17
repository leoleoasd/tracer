"""Trace context: a stackable, contextvar-backed set of string fields.

``trace`` works three ways and is fully stackable (inner scopes merge over
outer ones):

    @trace(workflow="ingest")          # decorator (sync)
    def run(): ...

    @trace(step="parse")               # decorator (async)
    async def run(): ...

    with trace(request_id="abc"):      # context manager
        ...

Values are coerced to ``str`` -- the context only ever holds strings, which is
what eventually goes into an HTTP header.
"""

from __future__ import annotations

import asyncio
import contextvars
import functools
from typing import Any, Callable, TypeVar

__all__ = ["trace", "current"]

F = TypeVar("F", bound=Callable[..., Any])

# A single ContextVar holds the whole field dict. We never mutate the dict in
# place -- each scope sets a brand new merged dict -- so the shared default is
# safe and resetting via the token cleanly pops a scope.
_trace_context: contextvars.ContextVar[dict[str, str]] = contextvars.ContextVar(
    "tracer_context", default={}
)


def current() -> dict[str, str]:
    """Return the currently active trace fields (a copy-safe snapshot)."""
    return _trace_context.get()


class trace:
    """Stackable trace scope usable as a decorator or a context manager."""

    __slots__ = ("_fields", "_token")

    def __init__(self, **fields: Any) -> None:
        # Coerce everything to str up front; the context is strings-only.
        self._fields: dict[str, str] = {str(k): str(v) for k, v in fields.items()}
        self._token: contextvars.Token | None = None

    def _merged(self) -> dict[str, str]:
        # Inner fields win over outer ones -> stackable.
        return {**_trace_context.get(), **self._fields}

    # -- context manager ------------------------------------------------
    def __enter__(self) -> "trace":
        self._token = _trace_context.set(self._merged())
        return self

    def __exit__(self, *exc: object) -> bool:
        if self._token is not None:
            _trace_context.reset(self._token)
            self._token = None
        return False

    # -- decorator ------------------------------------------------------
    def __call__(self, func: F) -> F:
        if asyncio.iscoroutinefunction(func):

            @functools.wraps(func)
            async def async_wrapper(*args: Any, **kwargs: Any) -> Any:
                token = _trace_context.set(self._merged())
                try:
                    return await func(*args, **kwargs)
                finally:
                    _trace_context.reset(token)

            return async_wrapper  # type: ignore[return-value]

        @functools.wraps(func)
        def sync_wrapper(*args: Any, **kwargs: Any) -> Any:
            token = _trace_context.set(self._merged())
            try:
                return func(*args, **kwargs)
            finally:
                _trace_context.reset(token)

        return sync_wrapper  # type: ignore[return-value]
