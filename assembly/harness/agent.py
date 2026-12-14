"""Unassisted STL track. Only the agent chooses correspondences, poses and paths."""
from base64 import b64encode
from functools import lru_cache
import json
import os
from pathlib import Path
import subprocess
import time

from .dataset import read, write
from .protocol import InvalidAnswer, decode
from .solvers import TOOLS, opencode_answer, record_usage


PROMPT = """You are an autonomous assembly agent. Solve this task by writing Python.
Respond with ONLY a complete Python script, optionally in a single Python code fence.
It runs in a fresh offline CPython 3.12 WebAssembly sandbox with NumPy as np, json and pathlib.
You have raw reference.stl and inputs/p0.stl etc. in the sandbox. The same STL data are
already decoded without matching: reference is a float ndarray [faces,3,3] of triangle
coordinates, parts maps input IDs to arrays of identical format, task is the metadata below.
No Trimesh, SciPy, pip, shell or host filesystem. You can print exploratory results and
receive the output to design your next script. Each script starts from scratch. No hidden
score or ground truth is available. You choose the algorithm, write all computations and
verify the result yourself. Keep diagnostics short. Finish within the turn budget.
Recover each required rigid transform in the unchanged reference frame. No rescaling.
If allow_extras, choose a subset that reconstructs the whole target and list leftovers.
Otherwise all pieces must be used. Each ID must occur once in poses or extras.
To submit, set the Python variable answer to a JSON-serializable dict with this schema:
{"poses":{"p0":{"matrix":[[1,0,0,0],[0,1,0,0],[0,0,1,0],[0,0,0,1]]}},
"extras":[], "order":["p0"], "directions":{}}.
Example values are placeholders. Matrices use column vectors (R @ point + t).
Provide an installation order, base first, then inward translation directions [x,y,z]
in world coordinates for every later part, moving from far away to its final position.
If you cannot find a path omit BOTH order and directions. A valid submission is final.
To explore, leave answer as None. Use .tolist() for arrays. Do not output intermediate
solutions as answer. Previous code and console output are included in history."""


def encode(data):
    return b64encode(data).decode("ascii")


@lru_cache(maxsize=1)
def assets(runtime):
    library = runtime / "node_modules/pyodide"
    wheel = read(library / "pyodide-lock.json")["packages"]["numpy"]["file_name"]
    files = [library / item for item in ("pyodide.mjs", "pyodide.asm.js", "pyodide.asm.wasm",
                                         "pyodide-lock.json", "python_stdlib.zip")]
    files.append(runtime / "wheels" / wheel)
    return {path.name: encode(path.read_bytes()) for path in files}


def raw_task(case, names, tolerance):
    paths = {Path(file).stem: Path(case["inputs"]) / file for file in case["parts"]}
    files = {"reference.stl": encode(Path(case["reference"]).read_bytes())}
    files.update({f"inputs/{key}.stl": encode(paths[stem].read_bytes()) for key, stem in names.items()})
    metadata = dict(allow_extras=case["allow_extras"], ids=list(names), tolerance=tolerance)
    files["task.json"] = encode(json.dumps(metadata).encode())
    return files, metadata


def execute(program, files, seconds):
    runtime = TOOLS / "agent-runtime"
    executable = runtime / "node_modules/@deno/win32-x64/deno.exe"
    sandbox = Path(__file__).with_name("worker.mjs")
    payload = json.dumps(dict(program=program, assets=assets(runtime), files=files)).encode()
    # Only the trusted bootstrap is loaded from disk. Pass no inherited credentials.
    env = {key: os.environ[key] for key in ("SystemRoot", "WINDIR") if key in os.environ}
    env.update(DENO_DIR=str(runtime / "cache"), DENO_NO_UPDATE_CHECK="1",
               TEMP=str(runtime), TMP=str(runtime))
    command = [str(executable), "run", "--no-config", "--no-prompt", "--no-npm", "--no-remote",
               "--cached-only", "--v8-flags=--max-old-space-size=512", str(sandbox)]
    result = subprocess.run(command, input=payload, cwd=runtime, env=env, capture_output=True,
                            timeout=seconds)
    if result.returncode:
        raise subprocess.CalledProcessError(result.returncode, "worker", stderr=result.stderr[-2000:])
    return json.loads(result.stdout)


def script_from_reply(text):
    text = text.strip()
    if text.startswith("```") and text.endswith("```"):
        text = text.split("\n", 1)[-1][:-3].strip()
    if not text or len(text) > 60000:
        raise InvalidAnswer("invalid_script_size")
    return text


def solve_agent(args, case, names, tolerance, folder, row, started):
    def remaining():
        seconds = args.seconds - (time.perf_counter() - started)
        if seconds <= 0:
            raise subprocess.TimeoutExpired("agent", args.seconds)
        return seconds

    files, metadata = raw_task(case, names, tolerance)
    history = []
    attempts = 1 if args.solver == "program" else args.rounds
    row.update(agent_rounds=0, usage={}, task_bytes=0)
    for turn in range(1, attempts + 1):
        turn_dir = folder / f"turn_{turn:02d}"
        turn_dir.mkdir(exist_ok=True)
        request = dict(instructions=PROMPT, additional_instructions=args.prompt_text, task=metadata,
                       turn=turn, turns_left_including_this=attempts-turn+1, history=history)
        if args.solver == "program":
            code = args.program.read_text(encoding="utf-8-sig")
        else:
            task = turn_dir / "task.json"
            task.write_text(json.dumps(request, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
                            encoding="utf-8")
            size = task.stat().st_size
            row["task_bytes"] += size
            if size > args.max_bytes:
                row["status"] = "input_limit"
                return None
            reply, usage = opencode_answer(args.model, turn_dir, remaining(), args.online,
                                           instruction="Read the task and return only your Python program.")
            record_usage(row, usage)
            code = script_from_reply(reply)
        row["agent_rounds"] = turn
        # The saved script is text for review. It never runs in host Python.
        (turn_dir / "program.txt").write_text(code, encoding="utf-8")
        try:
            result = execute(code, files, min(args.code_seconds, remaining()))
        except subprocess.TimeoutExpired:
            result = dict(output="Script exceeded execution timeout.", answer=None)
            if turn == attempts:
                raise
        output = result["output"]
        if result["answer"] is not None:
            text = json.dumps(result["answer"], allow_nan=False)
            try:
                decode(text, names, case["allow_extras"])
            except InvalidAnswer as error:
                output += "\nSubmission format error: " + str(error)
                if turn == attempts:
                    raise
            else:
                write(turn_dir / "console.json", dict(output=output))
                return text
        write(turn_dir / "console.json", dict(output=output))
        history.append(dict(program=code, output=output))
    row["status"] = "no_submission"
    return None
