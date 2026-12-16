"""ChatGPT-authenticated Codex CLI transport for the direct assembly table."""

import json
import os
import shutil
import subprocess
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from .local import chat_messages
from .solvers import ProviderUnavailable

MODEL = "gpt-6-luna"
EFFORT = "low"
CODEX_MODEL = "codex/" + MODEL
ROOT = Path(__file__).resolve().parents[2]
HIDDEN = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def executable():
    if os.name != "nt":
        return shutil.which("codex")
    # Prefer the desktop binary. npm may have an older codex.cmd earlier on PATH.
    bundled = os.getenv("CODEX_APP_RUNTIME_CLI_PATH")
    if (
        bundled
        and Path(bundled).name.lower() == "codex.exe"
        and Path(bundled).is_file()
    ):
        return bundled
    cli = shutil.which("codex.exe")
    if cli:
        return cli
    # An Explorer-launched Arena may not inherit the desktop app's PATH.
    ps = (
        Path(os.environ["SystemRoot"])
        / "System32/WindowsPowerShell/v1.0/powershell.exe"
    )
    try:
        location = (
            subprocess.run(
                [
                    str(ps),
                    "-NoProfile",
                    "-NonInteractive",
                    "-Command",
                    "(Get-AppxPackage -Name OpenAI.Codex | Select-Object -First 1).InstallLocation",
                ],
                capture_output=True,
                check=False,
                timeout=6,
                creationflags=HIDDEN,
            )
            .stdout.decode(errors="replace")
            .strip()
        )
        path = Path(location) / "app/resources/codex.exe"
        if path.is_absolute() and path.is_file():
            return str(path)
    except (OSError, subprocess.TimeoutExpired):
        pass
    return None


def environment():
    # Keep the user's normal ChatGPT session. Do not inherit secret keys, endpoint
    # overrides, a parent Codex thread, or OpenCode's XDG profile.
    allowed = {
        "PATH",
        "PATHEXT",
        "SYSTEMROOT",
        "WINDIR",
        "COMSPEC",
        "USERPROFILE",
        "USERNAME",
        "HOME",
        "APPDATA",
        "LOCALAPPDATA",
        "PROGRAMDATA",
        "PROGRAMFILES",
        "TEMP",
        "TMP",
        "TMPDIR",
        "LANG",
        "LC_ALL",
        "HOMEDRIVE",
        "HOMEPATH",
    }
    return {k: v for k, v in os.environ.items() if k.upper() in allowed}


def login_status(cli, timeout=6):
    if not cli:
        return "missing"
    try:
        check = subprocess.run(
            [cli, "login", "status"],
            env=environment(),
            capture_output=True,
            check=False,
            stdin=subprocess.DEVNULL,
            timeout=timeout,
            creationflags=HIDDEN,
        )
    except (OSError, subprocess.TimeoutExpired):
        return "codex_unavailable"
    lines = (check.stdout + b"\n" + check.stderr).lower().splitlines()
    if check.returncode == 0 and any(
        line.strip() in (b"logged in using chatgpt", b"logged in with chatgpt")
        for line in lines
    ):
        return "chatgpt"
    return "codex_login"


def failure(raw):
    text = raw.lower()
    if any(
        token in text
        for token in (
            b"usage limit",
            b"usage_limit",
            b"rate limit",
            b"rate_limit",
            b"429",
            b"quota",
        )
    ):
        return "codex_limit"
    if any(
        token in text
        for token in (b"unauthorized", b"not logged", b"401", b"login required")
    ):
        return "codex_login"
    if b"model" in text and any(
        token in text
        for token in (
            b"not supported",
            b"not available",
            b"not found",
            b"does not exist",
        )
    ):
        return "codex_model_unavailable"
    return "codex_unavailable"


def parse_events(proc):
    # Never publish CLI logs, account metadata, tool output, or reasoning.
    if proc.returncode:
        raise ProviderUnavailable(failure(proc.stdout + b"\n" + proc.stderr))
    message = None
    usage = None
    for line in proc.stdout.splitlines():
        try:
            event = json.loads(line)
            kind = event.get("type")
            if kind == "turn.failed":
                raise ProviderUnavailable(failure(line))
            if kind in ("item.started", "item.completed"):
                item = event["item"]
                if item["type"] not in (
                    "agent_message",
                    "reasoning",
                    "todo_list",
                    "plan",
                    "context_compaction",
                    "user_message",
                ):
                    raise ProviderUnavailable("codex_unexpected_tool")
                if kind == "item.completed" and item["type"] == "agent_message":
                    message = item["text"]
            if kind == "turn.completed":
                tokens = event.get("usage") or {}
                usage = {
                    k: tokens[t]
                    for k, t in (
                        ("input", "input_tokens"),
                        ("output", "output_tokens"),
                        ("cached", "cached_input_tokens"),
                        ("reasoning", "reasoning_output_tokens"),
                    )
                    if type(tokens.get(t)) is int and tokens[t] >= 0
                }
        except (ValueError, TypeError, KeyError, AttributeError, RecursionError):
            raise ProviderUnavailable("codex_response_format") from None
    if not isinstance(message, str) or not message.strip() or usage is None:
        raise ProviderUnavailable("codex_response_format")
    text = message.strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    return text, usage


def codex_answer(model, request, seconds, *, online):
    if not online or model != CODEX_MODEL:
        raise ValueError("Codex requires the registered model and --online")
    deadline = time.monotonic() + seconds
    cli = executable()
    status = login_status(cli, min(seconds, 6))
    if status != "chatgpt":
        raise ProviderUnavailable(status if cli else "codex_missing")
    messages = chat_messages(request)
    temp = ROOT / "runs/temp"
    temp.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=temp, prefix="assembly-luna-") as work:
        instructions = Path(work) / "instructions.txt"
        instructions.write_text(messages[0]["content"], encoding="utf-8")
        args = [
            cli,
            "exec",
            "--ephemeral",
            "--ignore-user-config",
            "--skip-git-repo-check",
            "--sandbox",
            "read-only",
            "--json",
            "--color",
            "never",
            "--model",
            MODEL,
            "-c",
            'forced_login_method="chatgpt"',
            "-c",
            f'model_reasoning_effort="{EFFORT}"',
            "-c",
            "model_instructions_file=" + json.dumps(instructions.as_posix()),
            "-c",
            'web_search="disabled"',
            "-c",
            "project_doc_max_bytes=0",
            "-c",
            "skills.include_instructions=false",
            "-c",
            "skills.bundled.enabled=false",
            "-c",
            "skills.max_context_tokens=1",
        ]
        for feature in (
            "shell_tool",
            "unified_exec",
            "multi_agent",
            "apps",
            "plugins",
            "hooks",
            "image_generation",
            "memories",
            "model_catalog_in_context",
        ):
            args.extend(["--disable", feature])
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise subprocess.TimeoutExpired("codex", seconds)
        try:
            proc = subprocess.run(
                [*args, "-"],
                input=messages[1]["content"].encode(),
                cwd=work,
                env=environment(),
                capture_output=True,
                check=False,
                timeout=remaining,
                creationflags=HIDDEN,
            )
        except OSError:
            raise ProviderUnavailable("codex_unavailable") from None
        return parse_events(proc)
