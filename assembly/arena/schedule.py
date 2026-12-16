"""Run one experiment in a cancellable process, sharing a single Python runtime."""

import os
import sys
import traceback
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from assembly.harness.dataset import read, write
from assembly.harness.report import compare

from .agents import Experiment, invoke


def schedule(folder: Path, spec: Experiment):
    spec.validate_agents()
    cases = read(folder / "tasks.json")["cases"]
    env = os.environ.copy()
    workers = {key: invoke(folder, key, spec, env) for key in spec.agents}
    completed = set()
    exit_code = 0
    for name in workers:
        (folder / (name + ".issue")).unlink(missing_ok=True)

    for repeat in range(1, spec.repeats + 1):
        for index in range(1, len(cases) + 1):
            trial = f"case_{index:04d}_r{repeat:03d}"
            last = (repeat, index) == (spec.repeats, len(cases))
            for name, worker in list(workers.items()):
                dest = folder / name
                issue = folder / (name + ".issue")
                write(folder / "progress.json", {"agent": name, "trial": trial})
                print(trial, name, flush=True)
                with (
                    (folder / (name + ".log")).open("a", encoding="utf-8") as log,
                    redirect_stdout(log),
                    redirect_stderr(log),
                ):
                    try:
                        actual = next(worker)
                        if actual != trial:
                            raise RuntimeError("Unexpected trial order")
                        if not last:
                            continue
                        # Finish this solver's report before starting the next solver.
                        next(worker)
                        raise RuntimeError("Unexpected extra trial")
                    except StopIteration as done:
                        code = done.value
                    except Exception:  # noqa: BLE001 - isolate solver failures and keep the remaining agents running
                        traceback.print_exc()
                        code = 1
                del workers[name]
                if code == 3:
                    info = read(dest / trial / "interrupted.json")
                    write(
                        issue,
                        {"reason": info["reason"], "retry_at": info.get("retry_at")},
                    )
                    if not exit_code:
                        exit_code = 3
                elif last and code in (0, 2) and (dest / "summary.json").is_file():
                    completed.add(name)
                    if code == 2:
                        exit_code = 2
                else:
                    write(
                        issue,
                        {"reason": f"Ошибка запуска. Проверьте журнал {name}.log"},
                    )
                    exit_code = 1
            if not workers:
                break
        if not workers:
            break
    if completed:
        compare(
            [folder / a for a in spec.agents if a in completed], folder / "comparison"
        )
    return exit_code


if __name__ == "__main__":
    directory = Path(sys.argv[1])
    spec = Experiment.model_validate_json((directory / "experiment.json").read_bytes())
    raise SystemExit(schedule(directory, spec))
