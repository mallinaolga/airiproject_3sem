"""Loopback-only LM Studio client for the direct assembly agent."""
import http.client
import json
import subprocess

from .solvers import ProviderUnavailable


class ContextLimit(ValueError):
    """The local server could not fit the current observation into its context."""


def chat(port, payload, seconds):
    # No proxies, redirects, authorization headers or network fallback.
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=seconds)
    try:
        connection.request("POST", "/v1/chat/completions",
                           body=json.dumps(payload, allow_nan=False).encode("utf-8"),
                           headers={"Content-Type": "application/json"})
        response = connection.getresponse()
        data = response.read(2_000_000)
        if response.status != 200:
            if response.status in (400, 413) and b"context" in data.lower():
                raise ContextLimit
            raise ProviderUnavailable(f"lmstudio_http_{response.status}")
        return json.loads(data)
    except TimeoutError as error:
        raise subprocess.TimeoutExpired("lmstudio", seconds) from error
    except (OSError, http.client.HTTPException, json.JSONDecodeError) as error:
        raise ProviderUnavailable("lmstudio_unavailable") from error
    finally:
        connection.close()


def chat_messages(request):
    instructions = request["instructions"] + "\n" + request["additional_instructions"]
    state = {k: v for k, v in request.items() if k not in ("instructions", "additional_instructions")}
    return [{"role": "system", "content": instructions},
                {"role": "user", "content": json.dumps(state, separators=(",", ":"), allow_nan=False)}]


def local_answer(model, port, request, seconds):
    messages = chat_messages(request)
    schema = {"type": "object", "properties": {"actions": {
        "type": "array", "items": {"type": "object"}, "minItems": 1, "maxItems": 48}},
        "required": ["actions"], "additionalProperties": False}
    payload = dict(model=model, messages=messages, temperature=0.1, max_tokens=1600, stream=False,
                   response_format={"type": "json_schema", "json_schema": {
                       "name": "assembly_moves", "strict": True, "schema": schema}})
    return parse_reply(chat(port, payload, seconds), "lmstudio")


def parse_reply(result, provider):
    try:
        choice = result["choices"][0]
        content = choice["message"].get("content") or ""
        if not isinstance(content, str):
            raise TypeError
        tokens = result.get("usage") or {}
        usage = {k: tokens[t] for k, t in (("input", "prompt_tokens"), ("output", "completion_tokens"))
                 if type(tokens.get(t)) is int}
        # Only pass the submitted actions to the table, never reasoning or executable code.
        if "</think>" in content:
            content = content.rsplit("</think>", 1)[1]
        content = content.strip()
        if content.startswith("```json") and content.endswith("```"):
            content = content[7:-3].strip()
        return content, usage
    except (TypeError, KeyError, IndexError, AttributeError) as error:
        raise ProviderUnavailable(provider + "_response_format") from error
