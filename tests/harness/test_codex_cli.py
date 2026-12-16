"""Offline contracts for the subscription-only Codex assembly agent."""

import json
from pathlib import Path
from subprocess import CompletedProcess

import pytest

from assembly.arena import agents
from assembly.harness import codex_cli as codex
from assembly.harness import direct
from assembly.harness.__main__ import parse_args, run
from assembly.harness.solvers import ProviderUnavailable


def events(*lines):
    return CompletedProcess(
        [], 0, b"\n".join(json.dumps(line).encode() for line in lines), b""
    )


def test_codex_contract(tmp_path, monkeypatch):
    request = {
        "instructions": "Only actions",
        "additional_instructions": "Same prompt",
        "turn": 1,
        "current": {"p0": {}},
        "history": [],
    }
    monkeypatch.setattr(codex, "ROOT", tmp_path)
    monkeypatch.setattr(codex, "executable", lambda: "cli")
    for secret in (
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "CODEX_ACCESS_TOKEN",
        "OPENAI_BASE_URL",
    ):
        monkeypatch.setenv(secret, "private-test-value")
    calls = []

    def invoke(args, **kw):
        calls.append(args)
        assert "private-test-value" not in kw["env"].values()
        if args[1] == "login":
            return CompletedProcess(args, 0, b"", b"Logged in using ChatGPT\n")
        assert args[1] == "exec" and args[args.index("--model") + 1] == "gpt-6-luna"
        assert 'model_reasoning_effort="low"' in args
        assert 'forced_login_method="chatgpt"' in args
        assert (
            "read-only" in args
            and "--ignore-user-config" in args
            and "--ephemeral" in args
        )
        assert "skills.max_context_tokens=1" in args
        assert "shell_tool" in args and "multi_agent" in args
        assert "fast" not in str(args) and "priority" not in str(args)
        assert (
            Path(kw["cwd"], "instructions.txt").read_text(encoding="utf-8")
            == "Only actions\nSame prompt"
        )
        assert json.loads(kw["input"]) == {
            "turn": 1,
            "current": {"p0": {}},
            "history": [],
        }
        return events(
            {"type": "thread.started", "thread_id": "unused"},
            {
                "type": "item.completed",
                "item": {"type": "reasoning", "text": "ignored"},
            },
            {
                "type": "item.completed",
                "item": {
                    "type": "agent_message",
                    "text": '{"actions":[{"op":"finish","extras":[]}]}',
                },
            },
            {
                "type": "turn.completed",
                "usage": {
                    "input_tokens": 123,
                    "cached_input_tokens": 9,
                    "output_tokens": 15,
                    "reasoning_output_tokens": 3,
                },
            },
        )

    monkeypatch.setattr(codex.subprocess, "run", invoke)
    result, usage = codex.codex_answer(codex.CODEX_MODEL, request, 10, online=True)
    assert direct.actions(result) == [{"op": "finish", "extras": []}]
    assert usage == {"input": 123, "output": 15, "cached": 9, "reasoning": 3}
    assert len(calls) == 2 and not list((tmp_path / "runs/temp").iterdir())


def test_stop_without_chatgpt(monkeypatch):
    monkeypatch.setattr(codex, "executable", lambda: "cli")

    def check(cmd, **kwargs):
        assert cmd == ["cli", "login", "status"]
        return CompletedProcess(cmd, 0, b"Logged in using an API key", b"")

    monkeypatch.setattr(codex.subprocess, "run", check)
    with pytest.raises(ProviderUnavailable, match="codex_login"):
        codex.codex_answer(codex.CODEX_MODEL, {}, 10, online=True)
    with pytest.raises(ValueError):
        codex.codex_answer(codex.CODEX_MODEL, {}, 5, online=False)
    with pytest.raises(ValueError):
        codex.codex_answer("codex/alternate", {}, 5, online=True)


def test_limits_and_tools():
    with pytest.raises(ProviderUnavailable, match="^codex_limit$"):
        codex.parse_events(
            CompletedProcess([], 1, b"", b"usage limit reached, private data")
        )
    with pytest.raises(ProviderUnavailable, match="codex_unexpected_tool"):
        codex.parse_events(
            events({"type": "item.started", "item": {"type": "command_execution"}})
        )
    with pytest.raises(ProviderUnavailable, match="codex_response_format"):
        codex.parse_events(events({"type": "thread.started"}))


def test_arena_config(tmp_path, monkeypatch):
    monkeypatch.setattr(agents, "executable", lambda: "cli")
    monkeypatch.setattr(agents, "login_status", lambda cli: "chatgpt")
    assert agents.AGENTS["codex-luna"].mode == "direct"
    spec = agents.Experiment(dataset="demo", agents=["codex-luna"])
    with pytest.raises(ValueError):
        spec.validate_agents()
    spec.online = True
    spec.validate_agents()
    cmd = [
        "run",
        "--manifest",
        str(agents.ROOT / "data/manifests/demo.json"),
        "--out",
        str(tmp_path / "out"),
        "--model",
        codex.CODEX_MODEL,
    ]
    for flags in (
        ["--solver", "agent", "--online"],
        ["--solver", "direct"],
        ["--solver", "direct", "--local-port", "1234"],
    ):
        with pytest.raises(ValueError):
            run(parse_args(cmd + flags))
    assert not (tmp_path / "out").exists()
