"""VS Code entry point. Compare free models on the same four tasks, with no paid fallback."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import json

import run_deepseek as runner


OUT = runner.PROJECT / "runs" / "models_pilot"
MODELS = runner.PROJECT / "configs" / "models.json"
PARALLEL_MODELS = 3


def write_overview(status):
    """Show refusals alongside finished runs without treating them as failed assemblies."""
    from html import escape
    rows = []
    for name, code in status.items():
        folder = OUT / name
        reason = "Обработка не завершена"
        score = path = "—"
        if code in (0, 2) and (folder / "summary.json").is_file():
            stats = json.loads((folder / "summary.json").read_text(encoding="utf-8"))["runs"][0]["totals"]
            reason = "Завершено" if not code else "Завершено с ошибками"
            score = f'{stats["matched"]}/{stats["trials"]}'
            path = f'{stats["path_and_geometry"]}/{stats["trials"]}'
        elif code == 3:
            reason = "Провайдер прервал запрос"
            for file in sorted(folder.glob("case_*/interrupted.json")):
                if not file.with_name("result.json").exists():
                    info = json.loads(file.read_text(encoding="utf-8"))
                    reason = info["reason"] + " · " + info.get("message", "")
                    break
        rows.append("<tr>" + "".join(f"<td>{escape(v)}</td>" for v in (name, reason, score, path)) + "</tr>")
    page = """<!doctype html><html lang="ru"><meta charset="utf-8"><title>Состояние эксперимента</title>
<style>body{font:16px system-ui;margin:3rem;color:#15304a}table{border-collapse:collapse}
th,td{text-align:left;padding:.8rem;border-bottom:1px solid #ccd9e5}th{background:#edf5fc}</style>
<h1>Сравнение сборок STL</h1><p>Прочерк означает отсутствие оценки.
Время повтора сообщает провайдер. Доступ в указанную минуту не гарантирован.</p>
<p><a href="comparison/report.html">Метрики завершённых прогонов</a></p>
<table><tr><th>Участник</th><th>Состояние</th><th>Геометрия</th><th>С траекторией</th></tr>"""
    (OUT / "index.html").write_text(page + "".join(rows) + "</table></html>", encoding="utf-8")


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
    write_overview({"python": 0, **status})
    print("Состояние", OUT / "index.html")
    print("Отчёт завершённых прогонов", OUT / "comparison/report.html")
    print("Статус всех моделей", OUT / "status.json")
    return result or max(status.values())


if __name__ == "__main__":
    raise SystemExit(main())
