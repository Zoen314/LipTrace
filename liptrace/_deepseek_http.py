"""Single DeepSeek HTTPS exchange, run in an isolated, cancellable child."""

from __future__ import annotations

import json
import ssl
import sys
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener

BASE = "https://api.deepseek.com"
MAX_BYTES = 512 * 1024


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        # Never follow a redirect, even to another HTTPS host.
        return None


def send(key, payload):
    """None means GET /models. No arbitrary URLs, browser calls, retries or tools."""
    diagnostic = payload is None
    body = None if diagnostic else json.dumps(payload, ensure_ascii=False).encode("utf8")
    req = Request(
        BASE + ("/models" if diagnostic else "/chat/completions"),
        data=body,
        headers={"Accept": "application/json", "User-Agent": "LipTrace/1.4"},
    )
    req.add_unredirected_header("Authorization", "Bearer " + key)
    if body is not None:
        req.add_header("Content-Type", "application/json")
    try:
        # Default HTTPS certificate and hostname validation, including on Windows.
        with build_opener(NoRedirect()).open(req, timeout=10 if diagnostic else 35) as response:
            if response.status != 200 or response.url != req.full_url:
                return {"error": "protocol"}
            raw = response.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                return {"error": "protocol"}
            value = json.loads(raw)
            if not isinstance(value, dict):
                return {"error": "protocol"}
            return {"data": value}
    except HTTPError as exc:
        exc.close()
        # Provider errors can contain sensitive text. Never forward them.
        return {"status": exc.code}
    except (OSError, URLError) as exc:
        reason = getattr(exc, "reason", exc)
        if isinstance(reason, TimeoutError):
            return {"error": "timeout"}
        if isinstance(reason, ssl.SSLError):
            return {"error": "tls"}
        return {"error": "network"}
    except (ValueError, RecursionError):
        return {"error": "protocol"}


if __name__ == "__main__":
    try:
        message = json.loads(sys.stdin.buffer.read(128 * 1024))
        result = send(message["key"], message["payload"])
        data = json.dumps(result, ensure_ascii=False).encode("utf8")
    except Exception:
        data = b'{"error":"network"}'
    sys.stdout.buffer.write(data)
