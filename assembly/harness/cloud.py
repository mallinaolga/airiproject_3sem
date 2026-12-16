"""Allowlisted chat endpoints. Only one bounded retry after an explicit 429."""

import http.client
import json
import math
import subprocess
import time

from .credentials import credentials
from .local import chat_messages, parse_reply
from .solvers import ProviderUnavailable

CF_MODEL = "cloudflare/@cf/zai-org/glm-4.7-flash"
GROQ_MODEL = "groq/openai/gpt-oss-120b"
GROQ_SMALL = "groq/openai/gpt-oss-20b"
MODELS = (CF_MODEL, GROQ_MODEL, GROQ_SMALL)


def cloud_answer(model, request, seconds, *, online):
    if not online or model not in MODELS:
        raise ValueError("Cloud model requires an allowed model ID and --online")
    provider, name = model.split("/", 1)
    auth = credentials(provider)
    if auth is None:
        raise ProviderUnavailable(provider + "_credentials_missing")
    account, token = auth
    payload = {
        "model": name,
        "messages": chat_messages(request),
        "stream": False,
        "max_completion_tokens": 1200,
        "temperature": 0.1,
        "response_format": {"type": "json_object"},
    }
    if model == CF_MODEL:
        host = "api.cloudflare.com"
        path = f"/client/v4/accounts/{account}/ai/v1/chat/completions"
        payload["chat_template_kwargs"] = {"enable_thinking": False}
    else:
        host = "api.groq.com"
        path = "/openai/v1/chat/completions"
        payload["reasoning_effort"] = "low"

    deadline = time.monotonic() + seconds
    try:
        return _send(provider, host, path, token, payload, seconds)
    except ProviderUnavailable as error:
        if str(error) != f"{provider}_http_429" or not error.retry_at:
            raise
        delay = max(0, error.retry_at - time.time()) + 0.25
        if delay > 61 or deadline - time.monotonic() < delay + 5:
            raise
        time.sleep(delay)
    left = deadline - time.monotonic()
    if left <= 0:
        raise subprocess.TimeoutExpired(provider, seconds)
    return _send(provider, host, path, token, payload, left)


def _send(provider, host, path, token, payload, seconds):
    conn = http.client.HTTPSConnection(host, timeout=seconds)
    try:
        conn.request(
            "POST",
            path,
            body=json.dumps(payload, allow_nan=False).encode(),
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
            },
        )
        response = conn.getresponse()
        if response.status != 200:
            retry = response.getheader("Retry-After") or ""
            try:
                pause = float(retry)
                delay = math.ceil(pause * 1000) if 0 < pause < 31_536_000 else None
            except ValueError:
                delay = None
            raise ProviderUnavailable(f"{provider}_http_{response.status}", delay)
        data = json.loads(response.read(2_000_000))
        if not isinstance(data, dict) or data.get("error"):
            raise ProviderUnavailable(provider + "_response_error")
        return parse_reply(data, provider)
    except TimeoutError:
        raise subprocess.TimeoutExpired(provider, seconds) from None
    except (ValueError, RecursionError):
        raise ProviderUnavailable(provider + "_response_format") from None
    except (OSError, http.client.HTTPException):
        raise ProviderUnavailable(provider + "_unavailable") from None
    finally:
        conn.close()
