"""VS Code entry point. Compare free models on the same four tasks, with no paid fallback."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json

import run_deepseek as runner


OUT = runner.PROJECT / "runs" / "models_pilot"
MODELS = runner.PROJECT / "configs" / "models.json"
PARALLEL_MODELS = 3


def main():
    models = json.loads(MODELS.read_text(encoding="utf-8"))
    models = list(dict.fromkeys(models))
    if not models or any(not name.startswith("opencode/") or not name.endswith("-free")
                         or name.count("/") != 1 or "\\" in name for name in models):
        raise ValueError("Ожидаются идентификаторы opencode/...-free")
    OUT.mkdir(exist_ok=True, parents=True)
    env = runner.environment()
    runner.check_manifest()
    baseline = OUT / "python"
    if runner.experiment("python", baseline, env):
        return 2

    def evaluate(model):
        folder = OUT / model.split("/")[1]
        print("Запуск", model, flush=True)
        with (OUT / (folder.name + ".log")).open("a", encoding="utf-8") as log:
            code = runner.experiment("direct", folder, env, model, log)
        print(model, "код завершения", code, flush=True)
        return folder, code

    complete = [baseline]
    status = {}
    with ThreadPoolExecutor(max_workers=PARALLEL_MODELS) as pool:
        for folder, code in pool.map(evaluate, models):
            status[folder.name] = code
            if (folder / "summary.json").exists() and code in (0, 2):
                complete.append(folder)
    (OUT / "status.json").write_text(json.dumps(status, indent=2), encoding="utf-8")
    result = runner.harness(env, "compare", *complete, "--out", OUT / "comparison")
    print("Отчёт завершённых прогонов", OUT / "comparison/report.html")
    print("Статус всех моделей", OUT / "status.json")
    return result or max(status.values())


if __name__ == "__main__":
    raise SystemExit(main())
