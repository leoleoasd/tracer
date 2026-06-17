"""httpx family patcher (covers httpx, httpxyz, and everything built on them).

We patch ``Client.send`` / ``AsyncClient.send`` -- the layer *above* the
transport. This is deliberate: the transport below ``send`` is where the world
forks (httpcore vs the forked httpcorexyz, and the aiohttp-backed transports
that openai's ``DefaultAioHttpClient`` and litellm's ``LiteLLMAiohttpTransport``
plug in). ``send`` always runs and hands us a mutable ``httpx.Request``, so one
patch point catches httpx+httpcore, httpx+httpcorexyz, and httpx+aiohttp alike.

``httpxyz`` aliases itself as ``sys.modules["httpx"]`` when imported first, so we
patch every importable name in ``modules``; the idempotency guard makes patching
the same class twice a no-op.
"""

from __future__ import annotations

import functools

from ..config import header_for
from .base import BasePatcher

__all__ = ["Patcher"]


def _wrap_send(cls: type) -> object | None:
    """Patch ``cls.send`` in place; return the original (or None if already done)."""
    orig = cls.send
    if getattr(orig, "_tracer_patched", False):
        return None

    @functools.wraps(orig)
    def send(self, request, *args, **kwargs):  # type: ignore[no-untyped-def]
        # request.headers is httpx.Headers: mutable + case-insensitive.
        info = header_for(str(request.url))
        if info is not None:
            name, value = info
            request.headers[name] = value
        return orig(self, request, *args, **kwargs)

    send._tracer_patched = True  # type: ignore[attr-defined]
    cls.send = send
    return orig


class Patcher(BasePatcher):
    name = "httpx"
    modules = ("httpx", "httpxyz")

    def __init__(self) -> None:
        self._originals: list[tuple[type, object]] = []

    def patch(self) -> list[str]:
        labels: list[str] = []
        for mod_name in self.modules:
            mod = self._import(mod_name)
            if mod is None:
                continue
            for cls_name in ("Client", "AsyncClient"):
                cls = getattr(mod, cls_name, None)
                if cls is None:
                    continue
                orig = _wrap_send(cls)
                if orig is not None:
                    self._originals.append((cls, orig))
                    labels.append(f"{mod_name}.{cls_name}.send")
        return labels

    def unpatch(self) -> None:
        for cls, orig in self._originals:
            cls.send = orig  # type: ignore[assignment]
        self._originals.clear()
