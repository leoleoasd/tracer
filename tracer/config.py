"""Runtime configuration: which proxy to target, how to encode the context.

The active :class:`Config` is process-global state set by ``install()`` and
read by every patcher on every request via :func:`header_for`.

Header encoding: the whole trace dict is serialized to one header,
``X-Trace-Context: base64(json({...}))``. A single base64 header is used so that
arbitrary unicode / punctuation in field names and values is preserved (HTTP
header *values* must be latin-1, which base64 guarantees) and so the proxy can
recover the full dict with ``json.loads(base64decode(value))``.
"""

from __future__ import annotations

import base64
import json
import os
import warnings
from urllib.parse import urlsplit

from .context import current

__all__ = ["Config", "build_config", "header_for"]

DEFAULT_HEADER_NAME = "X-Trace-Context"
DEFAULT_ENV_VAR = "TRACE_PROXY_BASE_URL"
# Encoded payload over this size triggers a warning (proxies/servers commonly
# cap a single header field around 8-16 KB; see uvicorn/h11, nginx).
DEFAULT_SIZE_WARN_BYTES = 8192

_DEFAULT_PORTS = {"http": 80, "https": 443, "ws": 80, "wss": 443}


def _origin(url: str) -> tuple[str, str, int | None]:
    """Return the (scheme, host, port) origin of a URL, with default ports
    normalized so ``http://h`` and ``http://h:80`` compare equal."""
    parts = urlsplit(url)
    scheme = (parts.scheme or "").lower()
    host = (parts.hostname or "").lower()
    try:
        port = parts.port
    except ValueError:
        port = None
    if port is None:
        port = _DEFAULT_PORTS.get(scheme)
    return (scheme, host, port)


class Config:
    def __init__(
        self,
        proxy_base_url: str,
        header_name: str = DEFAULT_HEADER_NAME,
        size_warn_bytes: int = DEFAULT_SIZE_WARN_BYTES,
    ) -> None:
        if not proxy_base_url:
            raise ValueError("proxy_base_url is required")
        self.proxy_base_url = proxy_base_url
        self.header_name = header_name
        self.size_warn_bytes = size_warn_bytes
        self._origin = _origin(proxy_base_url)

    def matches(self, url: str) -> bool:
        """True only if ``url`` has the same origin as the configured proxy."""
        try:
            return _origin(url) == self._origin
        except Exception:
            return False

    def encode(self, ctx: dict[str, str]) -> str:
        raw = json.dumps(ctx, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        value = base64.b64encode(raw).decode("ascii")
        if len(value) > self.size_warn_bytes:
            warnings.warn(
                f"tracer: encoded trace context is {len(value)} bytes, exceeding "
                f"{self.size_warn_bytes}; proxies may reject oversized headers.",
                stacklevel=2,
            )
        return value


_config: Config | None = None


def set_config(cfg: Config) -> None:
    global _config
    _config = cfg


def get_config() -> Config | None:
    return _config


def clear_config() -> None:
    global _config
    _config = None


def build_config(
    proxy_base_url: str | None = None,
    header_name: str = DEFAULT_HEADER_NAME,
    size_warn_bytes: int = DEFAULT_SIZE_WARN_BYTES,
    env_var: str = DEFAULT_ENV_VAR,
) -> Config:
    if proxy_base_url is None:
        proxy_base_url = os.environ.get(env_var)
    if not proxy_base_url:
        raise ValueError(
            f"No proxy base URL provided and ${env_var} is not set. "
            f"Pass install(proxy_base_url=...) or set {env_var}."
        )
    return Config(proxy_base_url, header_name, size_warn_bytes)


def header_for(url: str) -> tuple[str, str] | None:
    """Return ``(header_name, value)`` to inject for ``url``, or ``None``.

    This is the single decision point every patcher calls. It is cheap when no
    trace context is active (the common case): it bails out before parsing the
    URL if there is no config or the context is empty.
    """
    cfg = _config
    if cfg is None:
        return None
    ctx = current()
    if not ctx:
        return None
    if not cfg.matches(url):
        return None
    return cfg.header_name, cfg.encode(ctx)
