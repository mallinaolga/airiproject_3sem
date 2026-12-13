"""One solver invocation per trial. Online execution requires explicit opt-in."""
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory

from ..stl_assembly import assemble, assemble_with_extras
from .dataset import write
from .protocol import InvalidAnswer


DEFAULT_MODEL = "opencode/deepseek-v4.1-flash-free"


def python_answer(case, names, settings, work):
    solver = assemble_with_extras if case["allow_extras"] else assemble
    output = work / "python"
    report = solver(case["reference"], case["inputs"], output, settings)
    ids = {v: k for k, v in names.items()}
    plan = report["assembly_plan"]
    meta = dict(termination=report["termination"], python_plan=plan["status"],
                python_method=report.get("placement_method"))
    if not report["saved_geometry_matched_within_tolerance"]:
        return None, meta
    answer = dict(poses={ids[k]: {"matrix": p["matrix"]} for k, p in report["transforms"].items()},
                  extras=[ids[n] for n in report.get("selection", {}).get("extra_parts", [])])
    if plan["order"]:
        answer["order"] = [ids[n] for n in plan["order"]]
        answer["directions"] = {ids[s["part"]]: s["direction"] for s in plan["steps"]}
    return json.dumps(answer), meta


def parse_events(stdout):
    texts = []
    usage = {}
    for line in stdout.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        kind = event.get("type")
        part = event.get("part") or {}
        if kind in ("error", "tool_use", "tool_call"):
            raise InvalidAnswer("provider_error_or_tool_call")
        if kind == "text":
            texts.append(part.get("text") or event.get("text", ""))
        if kind == "step_finish":
            for key, value in (part.get("tokens") or {}).items():
                if key in ("input", "output", "reasoning") and type(value) is int:
                    usage[key] = usage.get(key, 0) + value
            if type(part.get("cost")) in (float, int):
                usage["cost"] = usage.get("cost", 0) + part["cost"]
    if not texts:
        raise InvalidAnswer("empty_cli_response")
    text = "".join(texts).strip()
    if text.startswith("```json") and text.endswith("```"):
        text = text[7:-3].strip()
    return text, usage


def opencode_answer(model, work, seconds, enabled):
    if not enabled:
        raise ValueError("Для сетевого запуска укажите --online")
    if not re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", model):
        raise ValueError("Нужен ID provider/model")
    executable = shutil.which("opencode")
    if executable is None:
        raise FileNotFoundError("OpenCode CLI")
    # Provide only a numeric task file in a fresh directory, never paths to results.
    with TemporaryDirectory(dir=work, prefix="request-") as folder:
        path = Path(folder)
        shutil.copyfile(work / "task.json", path / "task.json")
        write(path / "opencode.json", {"permissions":[{"action":"*", "resource":"*", "effect":"deny"}]})
        command = [executable, "run", "--standalone", "--model", model, "--format", "json",
                   "--file", "task.json", "--", "Follow the instructions in the attached JSON. Return JSON only."]
        response = subprocess.run(command, cwd=path, capture_output=True, timeout=seconds,
                                  encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        if response.returncode:
            raise subprocess.CalledProcessError(response.returncode, "opencode")
        return parse_events(response.stdout)
