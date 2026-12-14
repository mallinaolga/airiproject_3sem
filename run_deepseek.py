"""Run the pilot with DeepSeek. The Python baseline uses no network."""
import os
from pathlib import Path
import subprocess
import sys


PROJECT = Path(__file__).resolve().parent
BASE = PROJECT.parent
TOOLS = Path(os.environ.get("CADGEN_TOOLS", BASE / "tools"))
OUT = PROJECT / "runs/deepseek"
MANIFEST = PROJECT / "data/manifests/pilot4.json"
INCLUDE_CODING_AGENT = False
MODEL = "opencode/deepseek-v4.1-flash-free"


def environment():
    env = os.environ.copy()
    if (TOOLS / "node_modules/@opencode/cli/bin/opencode.exe").is_file():
        for name in ("config", "cache", "data", "state"):
            env["XDG_" + name.upper() + "_HOME"] = str(TOOLS / name)
        env["CADGEN_TOOLS"] = str(TOOLS)
    tmp = PROJECT / "runs/temp"
    tmp.mkdir(exist_ok=True, parents=True)
    env.update(TEMP=str(tmp), TMP=str(tmp), MPLCONFIGDIR=str(tmp / "matplotlib"),
               OPENCODE_DISABLE_AUTOUPDATE="1", PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8")
    return env


def harness(env, *args, log=None):
    python = PROJECT / ".venv/Scripts/python.exe"
    return subprocess.run([str(python) if python.exists() else sys.executable,
                           "-m", "assembly.harness", *args], cwd=PROJECT, env=env,
                          stdout=log, stderr=subprocess.STDOUT if log else None).returncode


def check_manifest():
    from json import loads
    tasks = loads(MANIFEST.read_text(encoding="utf-8"))["cases"]
    for task in tasks:
        if not (MANIFEST.parent / task["reference"]).is_file():
            raise SystemExit("Импортируйте архив по data/README.md или выберите demo.json в MANIFEST.")


def experiment(solver, folder, env, model=MODEL, log=None):
    flags = ["--model", model, "--online"] if solver != "python" else []
    if (folder / "config.json").exists():
        flags.append("--resume")
    return harness(env, "run", "--manifest", MANIFEST, "--solver", solver,
                   "--seconds", "180", "--rounds", "6", "--out", folder, *flags, log=log)


def main():
    check_manifest()
    env = environment()
    runs = []
    solvers = ["python", "direct"]
    if INCLUDE_CODING_AGENT:
        solvers.append("agent")
    for solver in solvers:
        folder = OUT / solver
        runs.append(folder)
        print(solver, folder, flush=True)
        status = experiment(solver, folder, env)
        if status:
            return status
    report = OUT / ("comparison_all" if INCLUDE_CODING_AGENT else "comparison")
    result = harness(env, "compare", *runs, "--out", report)
    if result == 0:
        print(report / "report.html")
    return result


if __name__ == "__main__":
    raise SystemExit(main())
