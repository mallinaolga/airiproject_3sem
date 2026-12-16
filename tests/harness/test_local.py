"""Local model transport, without network or model dependencies."""
import json
from pathlib import Path
import sys

import pytest

from assembly.harness import local
from assembly.harness.__main__ import main
from assembly.harness.dataset import read
from assembly.harness.solvers import ProviderUnavailable

DEMO = Path(__file__).resolve().parents[2] / "data/manifests/demo.json"


def run(monkeypatch, tmp_path, *options):
    argv = ["harness", "run", "--manifest", str(DEMO), "--out", str(tmp_path / "run"),
            "--solver", "direct", "--model", "local-test", "--local-port", "1235", *options]
    monkeypatch.setattr(sys, "argv", argv)
    return main()


def test_local_only(monkeypatch, tmp_path):
    with pytest.raises(ValueError):
        run(monkeypatch, tmp_path, "--online")
    with pytest.raises(ValueError):
        run(monkeypatch, tmp_path, "--local-port", "65536")
    with pytest.raises(ValueError):
        run(monkeypatch, tmp_path, "--model", "opencode/other")
    with pytest.raises(ValueError):
        run(monkeypatch, tmp_path, "--solver", "agent")


def test_transport(monkeypatch, tmp_path):
    def answer(port, payload, seconds):
        assert port == 1235 and payload["model"] == "local-test"
        assert "reference.stl" not in json.dumps(payload)
        assert payload["response_format"]["type"] == "json_schema"
        task = json.loads(payload["messages"][-1]["content"])
        ids = list(task["current"]["parts"])
        text = json.dumps({"actions": [
            *[dict(op="move", part=k, delta=[0, 0, 0]) for k in ids],
            dict(op="finish", extras=[])]})
        return {"choices":[{"message":{"content":"<think>private</think>" + text}}],
                "usage":{"prompt_tokens":100, "completion_tokens":12}}
    monkeypatch.setattr(local, "chat", answer)
    assert run(monkeypatch, tmp_path) == 0
    stats = read(tmp_path / "run/summary.json")["runs"][0]["totals"]
    assert stats["valid"] == 2 and stats["usage"] == {"input":200, "output":24}
    from tools.export_qwen import render
    manifest = read(tmp_path / "run/manifest.json")
    folder = tmp_path / "run/case_0001_r001"
    assert "STL" in render(folder, manifest["cases"][0], manifest["seed"])
    assert (folder / "submission/submitted.stl").is_file()
    assert "private" not in (tmp_path / "run/case_0001_r001/turn_01/actions.json").read_text()


def test_no_redirect(monkeypatch):
    class Response:
        status = 302

        def read(self, size):
            return b""

    class Fake:
        def __init__(self, host, port, timeout):
            assert host == "127.0.0.1" and port == 1235

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/v1/chat/completions"
            assert "Authorization" not in headers

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(local.http.client, "HTTPConnection", Fake)
    with pytest.raises(ProviderUnavailable, match="302"):
        local.chat(1235, {}, 5)


def test_too_large(monkeypatch, tmp_path):
    def too_long(*args):
        raise local.ContextLimit
    monkeypatch.setattr(local, "chat", too_long)
    assert run(monkeypatch, tmp_path) == 0
    assert read(tmp_path / "run/case_0001_r001/result.json")["status"] == "input_limit"


def test_launcher(monkeypatch, tmp_path):
    import run_qwen

    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return run_qwen.subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(run_qwen, "PROJECT", tmp_path)
    monkeypatch.setattr(run_qwen, "start", lambda env: 1235)
    monkeypatch.setattr(run_qwen.subprocess, "run", fake_run)
    monkeypatch.setattr(sys, "argv", ["run_qwen.py"])
    assert run_qwen.main() == 0
    baseline, direct, comparison, render = calls
    assert "--local-port" not in baseline and "--online" not in direct
    assert direct[direct.index("--local-port") + 1] == "1235"
    assert direct[direct.index("--prompt") + 1] == tmp_path / "configs/prompts/qwen_short.txt"
    assert direct[direct.index("--manifest") + 1] == baseline[baseline.index("--manifest") + 1]
    assert "compare" in comparison and "tools.export_qwen" in render
    calls.clear()
    monkeypatch.setattr(sys, "argv", ["run_qwen.py", "--no-hints"])
    assert run_qwen.main() == 0
    assert "--prompt" not in calls[1]
