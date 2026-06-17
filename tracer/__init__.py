"""tracer -- inject stackable trace context into LLM-proxy HTTP requests.

Usage:

    import tracer
    tracer.install("http://localhost:4000")   # or set $TRACE_PROXY_BASE_URL

    @tracer.trace(workflow="ingest")
    def run():
        ...   # any openai / litellm / requests / httpx call to the proxy
              # now carries the trace context in an X-Trace-Context header.
"""

from __future__ import annotations

from .context import current, trace
from .patchers import active_patchers, install, uninstall

__all__ = ["trace", "current", "install", "uninstall", "active_patchers"]
