"""Run with python -m assembly.harness --help."""
import argparse
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
import json
from importlib.metadata import version
from pathlib import Path
import random
import subprocess
import sys
import time
from tempfile import TemporaryDirectory

import numpy as np

from assembly.stl_assembly import Settings
from assembly.stl_assembly.geometry import SearchLimit, load_stl
from .agent import PROMPT, solve_agent
from .cloud import MODELS
from .compact import PROMPT as COMPACT_PROMPT
from .codex_cli import CODEX_MODEL, EFFORT
from .dataset import digest, file_hash, load_manifest, prepare, read, verify_files, write
from .direct import PROMPT as DIRECT_PROMPT, solve_direct
from .judge import evaluate
from .protocol import INSTRUCTIONS, InvalidAnswer, decode, observation
from .report import compare
from .refinement import instructions as refine_prompt
from .solvers import DEFAULT_MODEL, ProviderUnavailable, opencode_answer, plan_submission, python_answer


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
        elif args.solver == "direct":
            text = solve_direct(args, target, parts, tolerance, case["allow_extras"], folder, row, started)
            if text is None:
                return row
            text = plan_submission(text, target, parts, case["allow_extras"], tolerance,
                                   settings, args.seconds - (time.perf_counter() - started), row)
        elif args.solver in ("agent", "program"):
            text = solve_agent(args, case, names, tolerance, folder, row, started)
            if text is None:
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
    except ProviderUnavailable:
        raise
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


def next_attempt(timestamp):
    if not timestamp:
        return "Продолжите с --resume после восстановления доступа."
    moscow = timezone(timedelta(hours=3))
    retry = datetime.fromtimestamp(timestamp, moscow)
    return f"Следующая попытка с {retry:%d.%m.%Y %H:%M:%S} МСК. Для продолжения укажите --resume."


def fingerprints():
    package = Path(__file__).parent
    modules = [package / "worker.mjs", *package.glob("*.py"), *(package.parent / "stl_assembly").glob("*.py")]
    code = digest({p.relative_to(package.parent).as_posix(): file_hash(p) for p in modules})
    judge_modules = ("judge.py", "protocol.py", "dataset.py", "geometry.py", "motion.py", "face_matching.py", "validation.py", "triangle_layout.py", "subset.py")
    judge_code = digest({p.name: file_hash(p) for p in modules if p.name in judge_modules})
    return code, judge_code


def run(args):
    steps = run_steps(args)
    while True:
        try:
            next(steps)
        except StopIteration as finished:
            return finished.value


def run_steps(args):
    """Yield after each persisted trial, including cached trials, for Arena scheduling."""
    manifest = load_manifest(args.manifest)
    if manifest["schema"] != 1 or not manifest["cases"]:
        raise ValueError("Пустой или несовместимый манифест")
    agent_prompt = {"agent": PROMPT, "direct": DIRECT_PROMPT}.get(args.solver)
    if args.compact:
        if args.solver != "direct":
            raise ValueError("--compact используется только в Assembly Agent")
        agent_prompt = COMPACT_PROMPT
    local = args.local_port is not None
    if args.refine:
        if args.solver != "direct":
            raise ValueError("--refine доступен только при --solver direct")
        agent_prompt = refine_prompt(agent_prompt)
    if args.model.startswith("codex/") and (local or args.solver != "direct" or args.model != CODEX_MODEL):
        raise ValueError("Для Codex выберите codex/gpt-6-luna, --solver direct и --online")
    if not local and args.model.startswith(("groq/", "cloudflare/")):
        if args.solver != "direct" or args.model not in MODELS:
            raise ValueError("Для Groq и Cloudflare выберите зарегистрированную модель и --solver direct")
    if local and (args.online or args.solver != "direct" or args.local_port > 65535):
        raise ValueError("--local-port 1..65535 доступен только для direct без --online")
    if local and (not args.model or args.model.startswith("opencode/")):
        raise ValueError("Укажите --model с локальным идентификатором LM Studio")
    online_solver = not local and (args.solver == "opencode" or agent_prompt is not None)
    if online_solver and not args.online:
        raise ValueError("Сетевой запуск требует --online")
    if args.online and not online_solver:
        raise ValueError("--online доступен только для opencode, agent и direct")
    if args.solver == "program" and not args.program:
        raise ValueError("Укажите Python-файл через --program")
    if args.prompt and agent_prompt is None:
        raise ValueError("--prompt предназначен для agent и direct")
    args.prompt_text = args.prompt.read_text(encoding="utf-8-sig") if args.prompt else ""
    if args.solver == "replay" and (not args.answers or not args.answers.is_dir()):
        raise ValueError("Укажите --answers с ответами по идентификаторам заданий")
    settings = Settings(max_seconds=args.seconds, path_steps=args.steps, tolerance=args.tolerance)
    settings.validate()
    code, judge_code = fingerprints()
    protocol = dict(manifest=digest(manifest), metric=args.metric, repeats=args.repeats,
                    seconds=args.seconds, judge_seconds=args.judge_seconds, tolerance=args.tolerance,
                    steps=args.steps, choices=args.choices, max_bytes=args.max_bytes,
                    prompt=digest(INSTRUCTIONS), judge_code=judge_code, version=2)
    config = dict(protocol=protocol, solver=args.solver, settings=asdict(settings), code=code,
                  model=args.model if online_solver or local else None,
                  local_port=args.local_port,
                  rounds=args.rounds if agent_prompt is not None else None,
                  code_seconds=args.code_seconds if args.solver in ("agent", "program") else None,
                  agent_prompt=digest([agent_prompt, args.prompt_text]) if agent_prompt is not None else None,
                  program_hash=file_hash(args.program) if args.solver == "program" else None,
                  answers=str(args.answers.resolve()) if args.solver == "replay" else None,
                  dependencies={name: version(name) for name in ("numpy", "scipy", "trimesh", "rtree")},
                  python=sys.version.split()[0])
    if args.solver == "direct":
        config["compact"] = args.compact
        config["refine"] = args.refine
    if args.model == CODEX_MODEL:
        config["codex"] = {"auth": "chatgpt", "reasoning_effort": EFFORT, "speed": "standard"}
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
                interrupted = folder / "interrupted.json"
                if args.resume and interrupted.is_file():
                    retry_at = read(interrupted).get("retry_at")
                    if retry_at and retry_at > time.time():
                        print(next_attempt(retry_at), flush=True)
                        return 3
                try:
                    row = run_trial(args, case, manifest["seed"], folder, key, settings)
                except ProviderUnavailable as error:
                    message = next_attempt(error.retry_at)
                    write(interrupted, dict(reason=str(error), retry="--resume",
                                            retry_at=error.retry_at, message=message))
                    print(f"{key}: {error}. {message}", flush=True)
                    return 3
                write(result, row)
            complete += 1
            if args.solver == "export" and row["status"] != "prepared":
                export_errors += 1
            print(f"{complete}/{total} {case['name']} {row['status']}", flush=True)
            yield key
    if args.solver == "export":
        return 2 if export_errors else 0
    compare([root], root)
    statuses = read(root / "summary.json")["runs"][0]["totals"]["statuses"]
    if any(s.endswith("_error") or s == "error" for s in statuses):
        return 2
    return 0


def parse_args(argv=None):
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
    p.add_argument("--solver", choices=["python", "export", "replay", "opencode", "agent", "direct", "program"], required=True)
    p.add_argument("--model", default=DEFAULT_MODEL)
    p.add_argument("--rounds", type=positive, default=6, help="Лимит раундов агента на одну сборку")
    p.add_argument("--code-seconds", type=positive, default=20, help="Бюджет одного запуска Python в изоляции")
    p.add_argument("--program", type=Path, help="Локальный скрипт для автономной проверки")
    p.add_argument("--prompt", type=Path, help="Дополнительные инструкции агенту, UTF-8")
    p.add_argument("--local-port", type=positive, help="Локальный LM Studio на 127.0.0.1, только direct")
    p.add_argument("--refine", action="store_true", help="Повторять попытки агента при несовпадении геометрии")
    p.add_argument("--compact", action="store_true", help="Краткая сводка и кандидаты граней для Assembly Agent")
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
    return parser.parse_args(argv)


def main():
    args = parse_args()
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
