"""End-to-end check: spin up a fake proxy, fire each HTTP library through it
under a ``@trace`` scope, and assert the decoded X-Trace-Context header.

Runnable directly: ``python tests/test_injection.py``. Libraries that are not
installed are skipped, not failed.
"""

from __future__ import annotations

import base64
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, ".")
import tracer  # noqa: E402

# --- fake proxy --------------------------------------------------------
_received: dict[str, str] = {}


class _Handler(BaseHTTPRequestHandler):
    def _respond(self) -> None:
        _received.clear()
        _received.update({k.lower(): v for k, v in self.headers.items()})
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    do_GET = _respond
    do_POST = _respond

    def log_message(self, *_a) -> None:  # silence
        pass


def _start_server() -> tuple[HTTPServer, str]:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    return server, f"http://{host}:{port}"


def _decoded_header() -> dict | None:
    raw = _received.get("x-trace-context")
    return None if raw is None else json.loads(base64.b64decode(raw))


# --- test harness ------------------------------------------------------
_passed: list[str] = []
_failed: list[str] = []
_skipped: list[str] = []


def check(name: str, cond: bool, detail: str = "") -> None:
    (_passed if cond else _failed).append(name)
    mark = "PASS" if cond else "FAIL"
    print(f"  [{mark}] {name}" + (f" -- {detail}" if detail and not cond else ""))


def has(mod: str) -> bool:
    import importlib.util

    if importlib.util.find_spec(mod) is None:
        _skipped.append(mod)
        print(f"  [SKIP] {mod} not installed")
        return False
    return True


def main() -> int:
    server, proxy = _start_server()
    other_server, other = _start_server()  # different origin -> must NOT inject
    patched = tracer.install(proxy)
    print(f"proxy={proxy}\ninstalled: {patched}\n")

    # --- urllib (stdlib, always present) -------------------------------
    print("urllib (stdlib):")
    import urllib.request

    @tracer.trace(service="demo", run_id="r1")
    def call_urllib(url: str):
        with urllib.request.urlopen(url) as resp:
            resp.read()

    call_urllib(proxy)
    check("urllib injects + decodes", _decoded_header() == {"service": "demo", "run_id": "r1"})

    # stacking
    @tracer.trace(service="demo")
    def outer(url: str):
        @tracer.trace(step="inner", service="override")
        def inner():
            with urllib.request.urlopen(url) as resp:
                resp.read()

        inner()

    outer(proxy)
    check(
        "urllib stacking (inner wins)",
        _decoded_header() == {"service": "override", "step": "inner"},
    )

    # no trace context -> no header
    with urllib.request.urlopen(proxy) as resp:
        resp.read()
    check("no context -> no header", _decoded_header() is None)

    # mismatched origin -> no header even under trace
    call_urllib(other)
    check("mismatched origin -> no header", _decoded_header() is None)

    # --- requests ------------------------------------------------------
    if has("requests"):
        print("requests:")
        import requests

        @tracer.trace(lib="requests")
        def call():
            requests.get(proxy)

        call()
        check("requests injects", _decoded_header() == {"lib": "requests"})

    # --- urllib3 -------------------------------------------------------
    if has("urllib3"):
        print("urllib3:")
        import urllib3

        @tracer.trace(lib="urllib3")
        def call():
            urllib3.PoolManager().request("GET", proxy)

        call()
        check("urllib3 injects", _decoded_header() == {"lib": "urllib3"})

    # --- httpx (sync + async) -----------------------------------------
    if has("httpx"):
        print("httpx:")
        import httpx

        @tracer.trace(lib="httpx", mode="sync")
        def call_sync():
            httpx.get(proxy)

        call_sync()
        check("httpx sync injects", _decoded_header() == {"lib": "httpx", "mode": "sync"})

        import asyncio

        @tracer.trace(lib="httpx", mode="async")
        async def call_async():
            async with httpx.AsyncClient() as c:
                await c.get(proxy)

        asyncio.run(call_async())
        check("httpx async injects", _decoded_header() == {"lib": "httpx", "mode": "async"})

    # --- aiohttp -------------------------------------------------------
    if has("aiohttp"):
        print("aiohttp:")
        import asyncio

        import aiohttp

        @tracer.trace(lib="aiohttp")
        async def call():
            async with aiohttp.ClientSession() as s:
                async with s.get(proxy) as resp:
                    await resp.read()

        asyncio.run(call())
        check("aiohttp injects", _decoded_header() == {"lib": "aiohttp"})

    tracer.uninstall()

    # after uninstall, no injection
    call_urllib(proxy)
    check("uninstall stops injection", _decoded_header() is None)

    server.shutdown()
    other_server.shutdown()

    print(f"\n{len(_passed)} passed, {len(_failed)} failed, {len(set(_skipped))} libs skipped")
    return 1 if _failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
