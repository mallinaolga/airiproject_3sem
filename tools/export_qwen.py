"""Visual audit of submitted poses. No search, alignment or changes to scores."""
import argparse
from html import escape
from pathlib import Path

import trimesh

from assembly.harness.__main__ import load_task
from assembly.harness.dataset import read
from assembly.harness.protocol import decode
from assembly.stl_assembly.subset_view import export_with_extras
from assembly.stl_assembly.workflow import preview


def render(folder, case, seed):
    row = read(folder / "result.json")
    caption = escape(case["name"])
    prefix = "../direct/" + folder.name + "/"
    html = [f'<section><h2>{caption}</h2><a href="{prefix}result.json">Оценка</a>']
    if row["status"] != "ok":
        return "".join(html) + f' · {escape(row["status"])}. Нет оценённой расстановки.</section>'
    ref, parts, names = load_task(case, seed)
    poses, extras, _, _ = decode((folder / "answer.json").read_text(encoding="utf-8"),
                                  names, case["allow_extras"])
    placed = {k: parts[k].copy().apply_transform(matrix) for k, matrix in poses.items()}
    combined = trimesh.util.concatenate(list(placed.values()))
    dest = folder / "submission"
    dest.mkdir(exist_ok=True)
    combined.export(dest / "submitted.stl")
    status = "Геометрия совпала" if row["geometry"] else "Геометрия не совпала"
    html.append(f' · {status} · Путь {escape(row["plan"])} · '
                f'<a href="{prefix}submission/submitted.stl">STL ответа</a>')
    scene = None
    if extras:
        if not (dest / "assembled_with_extras.stl").is_file():
            scene, _ = export_with_extras(combined, {k: parts[k] for k in extras}, row["tolerance"], dest)
        html.append(f' · <a href="{prefix}submission/assembled_with_extras.stl">С лишними деталями</a>')
    picture = dest / "preview.png"
    if not picture.is_file():
        preview(parts, ref, placed, picture, scene=scene)
    if picture.is_file():
        html.append(f'<img src="{prefix}submission/preview.png" alt="Вход, эталон и ответ">')
    return "".join(html) + "</section>"


def export(root):
    manifest = read(root / "direct/manifest.json")
    page = ['<!doctype html><html lang="ru"><meta charset="utf-8"><title>Расстановки Qwen</title>',
            '<style>body{font:16px system-ui;color:#162636;max-width:1300px;margin:2em auto;padding:0 1em}'
            'img{width:100%;margin-top:12px}a{color:#145d94}section{border-top:1px solid #b5c5ce;margin:24px 0}</style>',
            '<h1>Ответы локальной Qwen</h1><a href="report.html">Сравнение с Python</a>',
            '<p>Показаны только положения из ответов агента. Лишние детали сдвинуты для показа.</p>']
    for i, case in enumerate(manifest["cases"], 1):
        folder = root / "direct" / f"case_{i:04d}_r001"
        page.append(render(folder, case, manifest["seed"]))
    output = root / "comparison/submissions.html"
    output.write_text("\n".join(page) + "</html>", encoding="utf-8")
    print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    export(parser.parse_args().root)
