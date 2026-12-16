"""Only mocked cloud requests. No credentials or STL assemblies required."""

import json
from unittest.mock import Mock

import pytest

from assembly.harness import cloud, credentials
from assembly.harness.solvers import ProviderUnavailable

REQUEST = dict(instructions="JSON only", additional_instructions="Use IDs", turn=1)
ACCOUNT = "a" * 32
TOKEN = "fixture-token-value"


@pytest.fixture
def connection(monkeypatch):
    monkeypatch.setattr(cloud, "credentials", lambda p: (ACCOUNT, TOKEN))
    constructor = Mock()
    monkeypatch.setattr(cloud.http.client, "HTTPSConnection", constructor)
    return constructor


@pytest.mark.parametrize(
    "model,host",
    [(cloud.CF_MODEL, "api.cloudflare.com"), (cloud.GROQ_MODEL, "api.groq.com")],
)
def test_protocol(model, host, connection):
    response = connection.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = json.dumps(
        {
            "choices": [
                {
                    "message": {
                        "content": "<think>private</think>{}",
                        "reasoning": "private",
                    }
                }
            ],
            "usage": {"prompt_tokens": 81, "completion_tokens": 12},
        }
    ).encode()
    assert cloud.cloud_answer(model, REQUEST, 8, online=True) == (
        "{}",
        {"input": 81, "output": 12},
    )
    connection.assert_called_once_with(host, timeout=8)
    call = connection.return_value.request.call_args
    assert (ACCOUNT in call.args[1]) == (model == cloud.CF_MODEL)
    assert TOKEN not in call.kwargs["body"].decode()
    assert call.kwargs["headers"]["Authorization"] == "Bearer " + TOKEN
    payload = json.loads(call.kwargs["body"])
    assert payload["model"] == model.split("/", 1)[1]
    assert json.loads(payload["messages"][1]["content"]) == {"turn": 1}
    connection.return_value.close.assert_called_once()


def test_no_implicit_calls(connection, monkeypatch):
    with pytest.raises(ValueError):
        cloud.cloud_answer(cloud.CF_MODEL, REQUEST, 1, online=False)
    with pytest.raises(ValueError):
        cloud.cloud_answer("cloudflare/unknown", REQUEST, 1, online=True)
    monkeypatch.setattr(cloud, "credentials", lambda p: None)
    with pytest.raises(ProviderUnavailable, match="credentials_missing"):
        cloud.cloud_answer(cloud.CF_MODEL, REQUEST, 1, online=True)
    connection.assert_not_called()


@pytest.mark.parametrize("status", [302, 401, 403, 429, 503])
def test_no_leaks_or_redirects(connection, status):
    response = connection.return_value.getresponse.return_value
    response.status = status
    response.getheader.return_value = "30"
    with pytest.raises(ProviderUnavailable) as info:
        cloud.cloud_answer(cloud.CF_MODEL, REQUEST, 5, online=True)
    assert str(info.value) == f"cloudflare_http_{status}"
    assert info.value.retry_at
    response.read.assert_not_called()
    connection.return_value.request.assert_called_once()


def test_account_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "STORE", tmp_path)
    with pytest.raises(ValueError):
        credentials.save("cloudflare", "../unknown", TOKEN)
    with pytest.raises(ValueError):
        credentials.save("groq", "", "secret\r\nInjected: true")
    assert not list(tmp_path.iterdir())


@pytest.mark.skipif(credentials.os.name != "nt", reason="Windows DPAPI")
def test_protected_store(tmp_path, monkeypatch):
    monkeypatch.setattr(credentials, "STORE", tmp_path)
    credentials.save("cloudflare", ACCOUNT, TOKEN)
    blob = next(tmp_path.iterdir())
    assert TOKEN.encode() not in blob.read_bytes()
    assert credentials.credentials("cloudflare") == (ACCOUNT, TOKEN)
    blob.write_bytes(b"corrupt")
    assert credentials.credentials("cloudflare") is None
