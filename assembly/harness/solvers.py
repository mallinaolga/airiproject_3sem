"""One solver invocation per trial. Online execution requires explicit opt-in."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time
from tempfile import TemporaryDirectory

from assembly.stl_assembly import assemble, assemble_with_extras
from assembly.stl_assembly.geometry import Budget, SearchLimit
from assembly.stl_assembly.planning import plan_poses
from .dataset import write
from .protocol import InvalidAnswer, decode


TOOLS = Path(os.environ.get("CADGEN_TOOLS", Path(__file__).resolve().parents[3] / "tools"))
DEFAULT_MODEL = "opencode/deepseek-v4.1-flash-free"


def python_answer(case, names, settings, work):
    solver = assemble_with_extras if case["allow_extras"] else assemble
    output = work / "python"
    report = solver(case["reference"], case["inputs"], output, settings, previews=False)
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
        answer["paths"] = {ids[s["part"]]: s["offsets"] for s in plan["steps"]}
    return json.dumps(answer), meta


def plan_submission(text, target, parts, allow_extras, tolerance, settings, seconds, row):
    """Complete an agent's geometry-only submission inside its solver budget."""
    budget = Budget(seconds)
    poses, _, order, _ = decode(text, parts, allow_extras)
    if order:
        row["path_source"] = "model"
        return text
    try:
        budget.check()
        plan = plan_poses(target, parts, poses, tolerance, settings, budget)
        budget.check()
    except SearchLimit:
        row["planner_status"] = "timeout"
        return text
    row["planner_status"] = plan["status"]
    if not plan["order"]:
        return text
    answer = json.loads(text)
    answer["order"] = plan["order"]
    answer["paths"] = {s["part"]: s["offsets"] for s in plan["steps"]}
    row["path_source"] = "planner"
    return json.dumps(answer, allow_nan=False)


class ProviderUnavailable(RuntimeError):
    """Do not grade a task that could not reach a model."""

    def __init__(self, reason, delay_ms=None):
        super().__init__(reason)
        self.retry_at = None
        if type(delay_ms) in (float, int) and 0 < delay_ms <= 365 * 86400_000:
            self.retry_at = time.time() + delay_ms / 1000


def record_usage(row, usage):
    if not {"input", "output"} <= usage.keys():
        row["usage_incomplete"] = True
    for key, value in usage.items():
        row["usage"][key] = row["usage"].get(key, 0) + value


def check_provider(stdout):
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if not isinstance(event, dict) or event.get("type") != "error":
            continue
        error = event.get("error")
        if not isinstance(error, dict):
            raise ProviderUnavailable("provider_error")
        status = error.get("status")
        if error.get("type") == "provider.free-limit":
            raise ProviderUnavailable("opencode_free_limit_429", error.get("retryAfterMs"))
        if status in (401, 403, 429, 500, 502, 503, 504):
            raise ProviderUnavailable(f"provider_http_{status}", error.get("retryAfterMs"))
        raise ProviderUnavailable("provider_error")


def parse_events(stdout):
    check_provider(stdout)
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


def opencode_answer(model, work, seconds, enabled, *,
                    instruction="Follow the instructions in the attached JSON. Return JSON only."):
    if not enabled:
        raise ValueError("Для сетевого запуска укажите --online")
    if not re.fullmatch(r"[a-zA-Z0-9._-]+/[a-zA-Z0-9._-]+", model):
        raise ValueError("Нужен ID provider/model")
    local = TOOLS / "node_modules/@opencode/cli/bin/opencode.exe"
    executable = str(local) if local.is_file() else shutil.which("opencode")
    if executable is None:
        raise FileNotFoundError("OpenCode CLI")
    # Provide only the current task file in a fresh directory, never paths to results.
    with TemporaryDirectory(dir=work, prefix="request-") as folder:
        path = Path(folder)
        shutil.copyfile(work / "task.json", path / "task.json")
        write(path / "opencode.json", {"permissions":[{"action":"*", "resource":"*", "effect":"deny"}]})
        command = [executable, "run", "--standalone", "--archived", "--model", model, "--format", "json",
                   "--file", "task.json", "--", instruction]
        response = subprocess.run(command, cwd=path, capture_output=True, timeout=seconds,
                                  encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
        if response.returncode:
            check_provider(response.stdout)
            raise ProviderUnavailable(f"opencode_exit_{response.returncode}")
        return parse_events(response.stdout)
