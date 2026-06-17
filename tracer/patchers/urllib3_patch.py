"""urllib3 patcher (also covers botocore / boto3 / AWS Bedrock).

botocore talks to urllib3 directly (not via requests), so we patch
``HTTPConnectionPool.urlopen``. The pool carries the origin on the instance
(``self.scheme`` / ``self.host`` / ``self.port``); the ``url`` argument is only
the path, which is all we need since matching is origin-based.

We patch the pool rather than ``http.client`` because urllib3 2.x overrides
``HTTPConnection.request`` and friends, so the stdlib-level method is no longer a
reliable choke point for urllib3 traffic.
"""

from __future__ import annotations

import functools

from ..config import header_for
from .base import BasePatcher

__all__ = ["Patcher"]


class Patcher(BasePatcher):
    name = "urllib3"
    modules = ("urllib3",)

    def __init__(self) -> None:
        self._orig = None

    def patch(self) -> list[str]:
        mod = self._import("urllib3.connectionpool")
        if mod is None:
            return []
        orig = mod.HTTPConnectionPool.urlopen
        if getattr(orig, "_tracer_patched", False):
            return []

        @functools.wraps(orig)
        def urlopen(self, method, url, *args, **kwargs):  # type: ignore[no-untyped-def]
            if self.port:
                origin = f"{self.scheme}://{self.host}:{self.port}"
            else:
                origin = f"{self.scheme}://{self.host}"
            info = header_for(origin)
            if info is not None:
                name, value = info
                headers = kwargs.get("headers")
                if headers is None:
                    headers = self.headers
                # Copy so we never mutate the caller's / pool's shared dict.
                headers = dict(headers) if headers else {}
                headers[name] = value
                kwargs["headers"] = headers
            return orig(self, method, url, *args, **kwargs)

        urlopen._tracer_patched = True  # type: ignore[attr-defined]
        self._orig = orig
        mod.HTTPConnectionPool.urlopen = urlopen
        return ["urllib3.HTTPConnectionPool.urlopen"]

    def unpatch(self) -> None:
        if self._orig is not None:
            mod = self._import("urllib3.connectionpool")
            if mod is not None:
                mod.HTTPConnectionPool.urlopen = self._orig
            self._orig = None
