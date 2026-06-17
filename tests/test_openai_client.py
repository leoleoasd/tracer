"""Prove the headline claim with the real openai SDK: patching httpx
``AsyncClient.send`` catches requests even when an aiohttp-backed transport
(DefaultAioHttpClient) sits *below* send.

We point the SDK at the fake proxy; it will POST /chat/completions, our handler
captures headers and returns junk. We only care that the trace header arrived,
so SDK response-parsing errors are swallowed.
"""

from __future__ import annotations

import asyncio
import base64
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

sys.path.insert(0, ".")
import tracer  # noqa: E402

_received: dict[str, str] = {}


class _Handler(BaseHTTPRequestHandler):
    def do_POST(self) -> None:
        _received.clear()
        _received.update({k.lower(): v for k, v in self.headers.items()})
        length = int(self.headers.get("Content-Length", 0))
        self.rfile.read(length)
        body = b'{"ok": true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_a) -> None:
        pass


def _decoded() -> dict | None:
    raw = _received.get("x-trace-context")
    return None if raw is None else json.loads(base64.b64decode(raw))


def main() -> int:
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    host, port = server.server_address
    proxy = f"http://{host}:{port}"
    tracer.install(proxy)

    from openai import AsyncOpenAI

    try:
        from openai import DefaultAioHttpClient

        have_aiohttp_client = True
    except Exception:
        have_aiohttp_client = False

    failures = 0

    async def fire(http_client=None) -> dict | None:
        kwargs = dict(api_key="sk-test", base_url=proxy)
        if http_client is not None:
            kwargs["http_client"] = http_client
        client = AsyncOpenAI(**kwargs)
        try:
            await client.chat.completions.create(
                model="gpt-5.5", messages=[{"role": "user", "content": "hi"}]
            )
        except Exception:
            pass  # junk response is fine; we already captured headers
        finally:
            await client.close()
        return _decoded()

    @tracer.trace(client="openai", transport="httpx")
    async def run_default() -> None:
        nonlocal failures
        got = await fire()
        ok = got == {"client": "openai", "transport": "httpx"}
        print(f"  [{'PASS' if ok else 'FAIL'}] openai default (httpx/httpcore) -> {got}")
        failures += not ok

    @tracer.trace(client="openai", transport="aiohttp")
    async def run_aiohttp() -> None:
        nonlocal failures
        got = await fire(DefaultAioHttpClient())
        ok = got == {"client": "openai", "transport": "aiohttp"}
        print(f"  [{'PASS' if ok else 'FAIL'}] openai DefaultAioHttpClient -> {got}")
        failures += not ok

    asyncio.run(run_default())
    if have_aiohttp_client:
        asyncio.run(run_aiohttp())
    else:
        print("  [SKIP] DefaultAioHttpClient unavailable (openai[aiohttp] not installed)")

    tracer.uninstall()
    server.shutdown()
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
