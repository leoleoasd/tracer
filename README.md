# tracer

Inject **stackable trace context** into every LLM HTTP request that goes to your
litellm proxy — works across openai / litellm / anthropic / google-genai /
requests / httpx / urllib / aiohttp without touching the call sites.

## How it works

1. Point your LLM client's `base_url` at the proxy (or set `$TRACE_PROXY_BASE_URL`).
2. Call `tracer.install()` once at startup.
3. Wrap code with `@tracer.trace(field="value")`. Those fields are stored in a
   `ContextVar`; whenever a patched HTTP library sends a request **whose origin
   matches the proxy**, the fields are injected as a single header:

   ```
   X-Trace-Context: base64(json({...}))
   ```

Requests to any *other* host are never touched.

## Usage

```python
import tracer
tracer.install("http://localhost:4000")   # or rely on $TRACE_PROXY_BASE_URL

@tracer.trace(workflow="ingest", tenant="acme")
def run():
    # nested scopes stack; inner keys win
    @tracer.trace(step="summarize")
    async def step():
        await client.chat.completions.create(...)   # carries workflow+tenant+step
    ...
```

`trace` is a decorator (sync **and** async) and a context manager:

```python
with tracer.trace(request_id="abc"):
    ...
```

### Decoding on the proxy side

```python
import base64, json
ctx = json.loads(base64.b64decode(headers["x-trace-context"]))
```

## What gets patched

`install()` scans which libraries are installed and monkeypatches each. To add a
library, write a `BasePatcher` subclass and append it to the registry in
`tracer/patchers/__init__.py`.

| Patch point | Covers | Notes |
|-------------|--------|-------|
| `httpx.Client.send` / `AsyncClient.send` (and `httpxyz`) | httpx, **openai, litellm, anthropic, google-genai, ollama, mistral, cohere** | Sits *above* the transport, so it catches httpx+httpcore, the forked httpcorexyz, **and** aiohttp-backed transports (openai `DefaultAioHttpClient`, litellm `LiteLLMAiohttpTransport`) in one shot |
| `urllib3.HTTPConnectionPool.urlopen` | urllib3, requests, **botocore / boto3 / Bedrock** | botocore uses urllib3 directly |
| `requests.Session.send` | requests | also covers `requests.get/post` |
| `urllib.request.OpenerDirector.open` | stdlib urllib / urlopen | always available |
| `aiohttp.ClientSession._request` | raw aiohttp, possibly `google-genai[aiohttp]` | openai/litellm aiohttp is already caught above via httpx |

Why patch per-library at the **client/transport-entry** layer instead of one
universal hook: there is no single structured-header choke point in Python —
sync goes through `http.client`, httpx goes through `httpcore`/`httpcorexyz`,
async libs each have their own transport, and the only truly shared layer
(socket/TLS) is below HTTP framing (raw bytes, encrypted for HTTPS, and async
bypasses `socket.sendall`). Patching each family at its most fork-stable layer is
the practical sweet spot.

## Tests

```bash
uv run python tests/test_injection.py        # all HTTP libs through a fake proxy
uv run python tests/test_openai_client.py     # real openai SDK, httpx + aiohttp transports
```
