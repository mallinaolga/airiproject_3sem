"""Paired experiment reports, counting all failed trials in the denominator."""
from collections import Counter
import csv
from html import escape
from pathlib import Path
from statistics import median

import numpy as np

from .dataset import digest, read, write


def aggregate(rows):
    valid = [row for row in rows if row["status"] == "ok"]
    labeled = [r for r in rows if r["labeled"]]
    seconds = [row["solver_seconds"] for row in rows if row.get("solver_seconds") is not None]
    errors = [row["vertex_max_relative"] for row in valid]
    measured = [r["usage"] for r in rows if not r.get("usage_incomplete")
                and {"input", "output"} <= r.get("usage", {}).keys() and r["status"] != "timeout"]
    per_task = {}
    if measured and len(measured) == len(rows):
        per_task = {key: sum(u[key] for u in measured)/len(rows) for key in ("input", "output")}
    grouped = {}
    for row in rows:
        grouped.setdefault(row["case"], []).append(bool(row.get("geometry")))
    return dict(trials=len(rows), valid=len(valid), tokens_per_task=per_task,
                measured_tasks=len(measured), matched=sum(r["geometry"] for r in valid),
                path_and_geometry=sum(r["full_success"] for r in valid),
                all_repeats_passed=sum(all(values) for values in grouped.values()), cases=len(grouped),
                labeled=len(labeled), extras_exact=sum(r.get("extras_exact", False) for r in labeled),
                extras_equivalent=sum(r.get("extras_equivalent", False) for r in labeled),
                geometry_and_extras=sum(r.get("geometry_and_extras", False) for r in labeled),
                extra_f1=sum(r.get("extra_f1", 0) for r in labeled)/len(labeled) if labeled else None,
                median_max_relative_error=median(errors) if errors else None,
                p50_seconds=median(seconds) if seconds else None,
                p95_seconds=float(np.percentile(seconds, 95)) if seconds else None,
                agent_rounds=sum(row.get("agent_rounds", 0) for row in rows),
                actions=sum(row.get("actions", 0) for row in rows),
                statuses=dict(Counter(r["status"] for r in rows)),
                paths=dict(Counter(r.get("plan", "unscored") for r in rows)),
                usage={key: sum(row.get("usage", {}).get(key, 0) for row in rows)
                       for key in ("input", "output", "reasoning", "cost")
                       if any(key in row.get("usage", {}) for row in rows)})


def load_run(root):
    cfg = read(root / "config.json")
    if cfg["solver"] == "export":
        raise ValueError("Экспорт заданий не содержит результатов")
    manifest = read(root / "manifest.json")
    protocol = cfg["protocol"]
    if digest(manifest) != protocol["manifest"]:
        raise ValueError("Манифест изменился")
    rows = []
    for repeat in range(1, protocol["repeats"] + 1):
        for i, case in enumerate(manifest["cases"], 1):
            key = f"case_{i:04d}_r{repeat:03d}"
            result = root / key / "result.json"
            if not result.is_file():
                raise ValueError(f"Незавершённый прогон {root.name}, отсутствует {key}")
            row = read(result)
            if row["id"] != key or row["case"] != case["name"]:
                raise ValueError(f"Подменено задание {key}")
            row["labeled"] = case["allow_extras"] and case["extras"] is not None
            if cfg["solver"] == "replay":
                row.pop("solver_seconds", None)
            rows.append(row)
    return cfg, rows


def table(head, entries):
    labels = "".join(f"<th>{escape(v)}</th>" for v in head)
    rows = []
    for entry in entries:
        cells = "".join(f"<td>{escape(str(value))}</td>" for value in entry)
        rows.append(f"<tr>{cells}</tr>")
    return f"<table><thead><tr>{labels}</tr></thead><tbody>{''.join(rows)}</tbody></table>"


def summary_line(label, stats):
    def number(x):
        return "—" if x is None else f"{x:.3f}"
    n = stats["trials"]
    return [label, n, stats["valid"], f'{stats["matched"]} ({stats["matched"]/n:.1%})',
            stats["path_and_geometry"], f'{stats["all_repeats_passed"]}/{stats["cases"]}',
            f'{stats["extras_exact"]}/{stats["labeled"]}' if stats["labeled"] else "—",
            f'{stats["extras_equivalent"]}/{stats["labeled"]}' if stats["labeled"] else "—",
            number(stats["extra_f1"]), number(stats["p50_seconds"]), number(stats["p95_seconds"]),
            stats["agent_rounds"] or "—", stats["actions"] or "—",
            stats["usage"].get("input", "—"), stats["usage"].get("output", "—"),
            number(stats["tokens_per_task"].get("input")), number(stats["tokens_per_task"].get("output"))]


def compare(runs, out):
    runs = [Path(p).resolve() for p in runs]
    if len(set(runs)) != len(runs):
        raise ValueError("Укажите разные каталоги экспериментов")
    records, summary, lines, detail = [], [], [], []
    paired = []
    for index, path in enumerate(runs, 1):
        cfg, rows = load_run(path)
        protocol = cfg["protocol"]
        if not summary:
            standard = protocol
            baseline = rows
        elif protocol != standard:
            raise ValueError("Разные задания, повторы или условия проверки. Сравнение остановлено.")
        solver = cfg["solver"] + (" / " + cfg["model"] if cfg["model"] else "")
        label = f"{index}. {path.name} ({solver})"
        all_stats = aggregate(rows)
        groups = {}
        for mode in ("plain", "extras"):
            group = [r for r in rows if r["mode"] == mode]
            if group:
                groups[mode] = aggregate(group)
        summary.append(dict(label=label, config=cfg, totals=all_stats, groups=groups))
        lines.append(summary_line(label, all_stats))
        if len(groups) > 1:
            for mode, stats in groups.items():
                lines.append(summary_line("↳ " + ("с лишними" if mode == "extras" else "обычный"), stats))
        for size, low, high in (("2–5", 2, 5), ("6–20", 6, 20), ("21–100", 21, 100), ("101+", 101, float("inf"))):
            bucket = [row for row in rows if low <= row["inputs"] <= high]
            if bucket:
                groups[size] = aggregate(bucket)
                lines.append(summary_line(f"↳ {size} входных STL", groups[size]))
        counts = Counter()
        for row, base in zip(rows, baseline, strict=True):
            win = bool(row.get("geometry"))
            other = bool(base.get("geometry"))
            counts["both" if win and other else "only_run" if win else "only_first" if other else "neither"] += 1
            records.append(dict(run=label, **row))
        if index > 1:
            paired.append([label, counts["both"], counts["only_first"], counts["only_run"], counts["neither"]])
    for row in sorted(records, key=lambda x: (x["id"], x["run"])):
        detail.append([row["id"], row["case"], row["run"], row["inputs"], row.get("agent_rounds", "—"), row["status"],
                       "да" if row.get("geometry") else "нет", row.get("plan", "—"),
                       row.get("extra_count", "—"), row.get("extras_exact", "—"),
                       row.get("error", row.get("termination", "—"))])
    out = Path(out)
    out.mkdir(parents=True, exist_ok=True)
    write(out / "summary.json", dict(runs=summary, paired_geometry=paired))
    fields = list(dict.fromkeys(k for row in records for k in row))
    with (out / "trials.csv").open("w", newline="", encoding="utf-8-sig") as file:
        writer = csv.DictWriter(file, fieldnames=fields, delimiter=";")
        writer.writeheader()
        for row in records:
            writer.writerow({k: "'" + v if isinstance(v, str) and v.startswith(("=", "+", "-", "@")) else v
                             for k, v in row.items()})
    page = ['<!doctype html><html lang="ru"><meta charset="utf-8"><title>Сравнение сборок STL</title>',
            '<style>body{font:15px system-ui;margin:2rem;color:#173249}table{border-collapse:collapse;width:100%}'
            'th,td{padding:9px;border-bottom:1px solid #d5e0e9;text-align:left}th{background:#e8f1f7}'
            'tbody tr:hover{background:#f0f7fc}a{color:#155a89}</style><h1>Сравнение сборок STL</h1>',
            f'<p>Проверка {escape(standard["metric"])}. Повторов на задание {standard["repeats"]}. '
            f'Бюджет решателя {standard["seconds"]} с. '
            '<a href="trials.csv">Таблица CSV</a> · <a href="summary.json">Метрики и параметры</a></p>',
            table(["Запуск", "Попыток", "Оценено", "Геометрия", "С путём", "Все повторы успешны",
                   "Лишние по именам", "С учётом копий", "F1", "Медиана, с", "P95, с",
                   "Раундов", "Действий", "Токены входа", "Токены выхода",
                   "Вход / попытку", "Выход / попытку"], lines),
            '<p>Ошибки и пропуски входят в знаменатель. F1 рассчитан по именам лишних файлов. '
            'Расход на попытку показан только при наличии данных для всей группы. Суммы учитывают доступные данные CLI. '
            'Для воспроизведения ответов время решателя неизвестно.</p>']
    if paired:
        page.append("<h2>Геометрия в паре с первым запуском</h2>")
        page.append(table(["Запуск", "Оба", "Только первый", "Только этот", "Оба не прошли"], paired))
    page.append("<h2>По заданиям</h2>")
    page.append(table(["Попытка", "Сборка", "Запуск", "Вход", "Раундов", "Статус", "Геометрия", "Путь",
                       "Лишних", "По именам", "Завершение"], detail))
    (out / "report.html").write_text("\n".join(page) + "</html>", encoding="utf-8")
