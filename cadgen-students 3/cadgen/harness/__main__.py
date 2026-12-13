"""Run with python -m cadgen.harness --help."""
import argparse
from dataclasses import asdict
import json
from importlib.metadata import version
from pathlib import Path
import random
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

import numpy as np

from ..stl_assembly import Settings
from ..stl_assembly.geometry import SearchLimit, load_stl
from .dataset import digest, file_hash, prepare, read, verify_files, write
from .judge import evaluate
from .protocol import INSTRUCTIONS, InvalidAnswer, decode, observation
from .report import compare
from .solvers import DEFAULT_MODEL, opencode_answer, python_answer


def positive(text):
    number = int(text)
    if number < 1:
        raise argparse.ArgumentTypeError("Нужно положительное целое число")
    return number


def load_task(case, seed):
    verify_files(case)
    files = sorted(case["parts"])
    random.Random(digest([seed, case["name"]])).shuffle(files)
    names = {f"p{i}": Path(name).stem for i, name in enumerate(files)}
    parts = {f"p{i}": load_stl(Path(case["inputs"]) / name) for i, name in enumerate(files)}
    return load_stl(case["reference"]), parts, names


def run_trial(args, case, seed, folder, key, settings):
    row = dict(id=key, case=case["name"], inputs=len(case["parts"]),
               mode="extras" if case["allow_extras"] else "plain", status="error")
    start = time.perf_counter()
    phase = "input"
    try:
        target, parts, names = load_task(case, seed)
        tolerance = settings.tolerance or max(float(np.linalg.norm(target.extents))*2e-4, 1e-5)
        row["tolerance"] = tolerance
        write(folder / "mapping.json", names)
        data = None
        started = time.perf_counter()
        phase = "solver"
        if args.solver == "python":
            with TemporaryDirectory(dir=folder) as work:
                text, meta = python_answer(case, names, settings, Path(work))
            row.update(meta)
            if text is None:
                row["status"] = "timeout" if meta["termination"] == "time_limit" else "unresolved"
                return row
        else:
            data = observation(target, parts, tolerance, case["allow_extras"], args.choices)
            payload = json.dumps(dict(instructions=INSTRUCTIONS, **data), separators=(",", ":"), allow_nan=False)
            (folder / "task.json").write_text(payload, encoding="utf-8")
            row["task_bytes"] = (folder / "task.json").stat().st_size
            row["over_input_limit"] = row["task_bytes"] > args.max_bytes
            if args.solver == "export":
                row["status"] = "prepared"
                return row
            if args.solver == "replay":
                text = (args.answers / f"{key}.json").read_text(encoding="utf-8-sig")
            else:
                if row["over_input_limit"]:
                    row["status"] = "input_limit"
                    return row
                remaining = args.seconds - (time.perf_counter() - started)
                if remaining <= 0:
                    row["status"] = "timeout"
                    return row
                text, usage = opencode_answer(args.model, folder, remaining, args.online)
                row["usage"] = usage
        row["solver_seconds"] = time.perf_counter() - started
        phase = "parse"
        solution = decode(text, names, case["allow_extras"], data)
        # Persist only schema-checked data, never raw process output or credentials.
        write(folder / "answer.json", json.loads(text))
        phase = "judge"
        row.update(evaluate(case, target, parts, names, solution, tolerance, settings,
                            args.metric, args.judge_seconds))
        row["status"] = "ok"
    except InvalidAnswer as exc:
        row.update(status="invalid", error=str(exc))
    except subprocess.TimeoutExpired:
        row["status"] = "timeout"
    except SearchLimit:
        row["status"] = "judge_timeout"
    except Exception as exc:
        row.update(status=phase + "_error", error=type(exc).__name__)
        if isinstance(exc, subprocess.CalledProcessError):
            row["exit_code"] = exc.returncode
    finally:
        if phase == "solver":
            row["solver_seconds"] = time.perf_counter() - started
        row["total_seconds"] = time.perf_counter() - start
    return row


def run(args):
    manifest = read(args.manifest)
    if manifest["schema"] != 1 or not manifest["cases"]:
        raise ValueError("Пустой или несовместимый манифест")
    if args.solver == "opencode" and not args.online:
        raise ValueError("Сетевой запуск требует --online")
    if args.online and args.solver != "opencode":
        raise ValueError("--online доступен только для opencode")
    if args.solver == "replay" and (not args.answers or not args.answers.is_dir()):
        raise ValueError("Укажите --answers с ответами по идентификаторам заданий")
    settings = Settings(max_seconds=args.seconds, path_steps=args.steps, tolerance=args.tolerance)
    settings.validate()
    package = Path(__file__).parent
    modules = [*package.glob("*.py"), *(package.parent / "stl_assembly").glob("*.py")]
    code = digest({p.relative_to(package.parent).as_posix(): file_hash(p) for p in modules})
    judge_modules = ("judge.py", "protocol.py", "dataset.py", "geometry.py", "validation.py", "triangle_layout.py", "subset.py")
    judge_code = digest({p.name: file_hash(p) for p in modules if p.name in judge_modules})
    protocol = dict(manifest=digest(manifest), metric=args.metric, repeats=args.repeats,
                    seconds=args.seconds, judge_seconds=args.judge_seconds, tolerance=args.tolerance,
                    steps=args.steps, choices=args.choices, max_bytes=args.max_bytes,
                    prompt=digest(INSTRUCTIONS), judge_code=judge_code, version=1)
    config = dict(protocol=protocol, solver=args.solver, settings=asdict(settings), code=code,
                  model=args.model if args.solver == "opencode" else None,
                  answers=str(args.answers.resolve()) if args.solver == "replay" else None,
                  dependencies={name: version(name) for name in ("numpy", "scipy", "trimesh", "rtree")},
                  python=sys.version.split()[0])
    root = args.out.resolve()
    if args.resume:
        if read(root / "config.json") != config:
            raise ValueError("Изменились настройки, версия кода или манифест")
    else:
        root.mkdir(parents=True, exist_ok=False)
        write(root / "config.json", config)
        write(root / "manifest.json", manifest)
    total = len(manifest["cases"]) * args.repeats
    complete = 0
    export_errors = 0
    for repeat in range(1, args.repeats + 1):
        for index, case in enumerate(manifest["cases"], 1):
            key = f"case_{index:04d}_r{repeat:03d}"
            folder = root / key
            folder.mkdir(exist_ok=True)
            result = folder / "result.json"
            if result.exists():
                verify_files(case)
                row = read(result)
            else:
                row = run_trial(args, case, manifest["seed"], folder, key, settings)
                write(result, row)
            complete += 1
            if args.solver == "export" and row["status"] != "prepared":
                export_errors += 1
            print(f"{complete}/{total} {case['name']} {row['status']}", flush=True)
    if args.solver == "export":
        return 2 if export_errors else 0
    compare([root], root)
    statuses = read(root / "summary.json")["runs"][0]["totals"]["statuses"]
    if any(s.endswith("_error") or s == "error" for s in statuses):
        return 2
    return 0


def main():
    parser = argparse.ArgumentParser(description="Сравнение решений сборки STL")
    commands = parser.add_subparsers(dest="action", required=True)
    p = commands.add_parser("prepare", help="Зафиксировать выборку и хеши STL")
    p.add_argument("--root", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--mode", choices=["plain", "extras", "both", "custom"], default="both")
    p.add_argument("--seed", type=int, default=41050)
    p.add_argument("--limit", type=positive)
    p = commands.add_parser("run", help="Выполнить один эксперимент")
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--solver", choices=["python", "export", "replay", "opencode"], required=True)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--online", action="store_true")
    p.add_argument("--answers", type=Path)
    p.add_argument("--metric", choices=["triangles", "surface"], default="triangles")
    p.add_argument("--seconds", type=positive, default=70)
    p.add_argument("--judge-seconds", type=positive, default=90)
    p.add_argument("--steps", type=positive, default=20)
    p.add_argument("--repeats", type=positive, default=1)
    p.add_argument("--choices", type=positive, default=8)
    p.add_argument("--max-bytes", type=positive, default=300000)
    p.add_argument("--tolerance", type=float, default=0.)
    p.add_argument("--resume", action="store_true")
    p = commands.add_parser("compare", help="Сопоставить результаты одних и тех же задач")
    p.add_argument("runs", type=Path, nargs="+")
    p.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.action == "prepare":
        manifest = prepare(args.root, args.mode, args.seed, args.limit)
        args.out.parent.mkdir(parents=True, exist_ok=True)
        if args.out.exists():
            raise FileExistsError(args.out)
        write(args.out, manifest)
        print(f"{len(manifest['cases'])} заданий, SHA256 {digest(manifest)}")
    elif args.action == "run":
        return run(args)
    else:
        compare(args.runs, args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
