"""One-click local Assembly Agent trial. No OpenCode credentials or cloud requests."""
import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys


PROJECT = Path(__file__).resolve().parent
MODEL = "airi-qwen38-9b-q4"
MODEL_FILE = "Qwen3.8-9B-Q4_K_M.gguf"
MODEL_KEY = "qwen3.8-9b-distill"  # Prefer the original import if multiple copies exist.
CONTEXT = 12288
PORT = 1235


def resolve_model_key(models):
    """LM Studio may change modelKey after importing the same GGUF on another drive."""
    matches = [
        item for item in models
        if Path(item.get("path") or "").name.casefold() == MODEL_FILE.casefold()
    ]
    if len(matches) > 1:
        matches = [item for item in matches if item.get("modelKey") == MODEL_KEY]
    if len(matches) != 1:
        raise RuntimeError(f"Не найден однозначный файл {MODEL_FILE} в каталоге LM Studio. Проверьте lms ls --json.")
    key = matches[0].get("modelKey")
    if not key or sum(item.get("modelKey") == key for item in models) != 1:
        raise RuntimeError(f"Ключ LM Studio для {MODEL_FILE} не уникален. Импортируйте модель в отдельную папку.")
    return key


def start(env):
    cli = shutil.which("lms") or str(Path.home() / ".lmstudio/bin/lms.exe")

    def lms(*args, capture=False):
        result = subprocess.run([cli, *args], env=env, check=True, timeout=180, text=True,
                                encoding="utf-8", errors="replace", stdout=subprocess.PIPE if capture else None)
        if capture:
            return json.loads(result.stdout)

    status = lms("server", "status", "--json", capture=True)
    if not status.get("running"):
        lms("server", "start", "--bind", "127.0.0.1", "--port", str(PORT))
    port = int(status["port"]) if status.get("running") else PORT
    loaded = lms("ps", "--json", capture=True)
    if not any(item.get("identifier") == MODEL for item in loaded):
        key = resolve_model_key(lms("ls", "--json", capture=True))
        print(f"LM Studio · {MODEL_FILE} · {key}", flush=True)
        lms("load", key, "--identifier", MODEL, "--gpu", "0.9",
            "--context-length", str(CONTEXT), "--parallel", "1", "--ttl", "900", "--yes")
    return port


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    presets = sorted(p.stem for p in (PROJECT / "data/manifests").glob("*.json"))
    parser.add_argument("--suite", choices=presets, default="demo")
    parser.add_argument("--prompt", type=Path, default=PROJECT / "configs/prompts/qwen_short.txt")
    parser.add_argument("--no-hints", dest="prompt", action="store_const", const=None)
    parser.add_argument("--choices", type=int, default=2)
    parser.add_argument("--seconds", type=int, default=180)
    parser.add_argument("--rounds", type=int, default=8)
    parser.add_argument("--no-refine", action="store_true", help="Принять первый оформленный ответ без доработки")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    manifest = PROJECT / "data/manifests" / (args.suite + ".json")
    out = args.out.resolve() if args.out else PROJECT / "runs/qwen" / (
        args.suite + "_" + datetime.now().strftime("%Y%m%d_%H%M%S"))
    tmp = PROJECT / "runs/temp"
    tmp.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), PYTHONDONTWRITEBYTECODE="1",
               PYTHONIOENCODING="utf-8", MPLCONFIGDIR=str(tmp / "matplotlib"))
    python = PROJECT / ".venv/Scripts/python.exe"
    if not python.is_file():
        python = Path(sys.executable)

    def harness(*flags):
        return subprocess.run([str(python), "-m", "assembly.harness", *flags],
                              cwd=PROJECT, env=env).returncode

    port = start(env)
    print(f"LM Studio · 127.0.0.1:{port} · {MODEL}\n{out}", flush=True)
    for solver in ("python", "direct"):
        folder = out / solver
        opts = []
        if solver == "direct":
            opts.extend(["--local-port", str(port), "--model", MODEL])
            if not args.no_refine:
                opts.append("--refine")
            if args.prompt:
                opts.extend(["--prompt", args.prompt.resolve()])
        if (folder / "config.json").exists():
            opts.append("--resume")
        result = harness("run", "--solver", solver, "--manifest", manifest, "--out", folder,
                         "--choices", str(args.choices), "--rounds", str(args.rounds), "--seconds", str(args.seconds), *opts)
        if result:
            return result
    result = harness("compare", out / "python", out / "direct", "--out", out / "comparison")
    if result == 0:
        print(out / "comparison/report.html", flush=True)
        return subprocess.run([str(python), "-m", "tools.export_qwen", out], cwd=PROJECT, env=env).returncode
    return result


if __name__ == "__main__":
    raise SystemExit(main())
