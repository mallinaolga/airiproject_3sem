"""Dataset catalogue, immutable upload IDs and safe access to STL assets."""

import json
import random
import re
import shutil
import sqlite3
import uuid
from contextlib import closing
from pathlib import Path

from assembly.harness.dataset import describe, digest, load_manifest, write
from assembly.stl_assembly.geometry import load_stl

from .agents import ROOT


def case_info(c):
    return {"name": c["name"], "count": len(c["parts"]), "extras": c["allow_extras"]}


def mapping(case, seed):
    names = sorted(case["parts"])
    random.Random(digest([seed, case["name"]])).shuffle(names)
    return {f"p{i}": name for i, name in enumerate(names)}


def asset(case, seed, part):
    if part == "reference":
        path = Path(case["reference"])
    else:
        name = mapping(case, seed).get(part)
        if name is None or Path(name).name != name:
            raise KeyError(part)
        path = Path(case["inputs"]) / name
    if path.suffix.lower() != ".stl" or not path.is_file():
        raise KeyError(part)
    return path


class Library:
    def __init__(self, base: Path, manifests=ROOT / "data/manifests"):
        self.uploads = base / "uploads"
        self.uploads.mkdir(parents=True, exist_ok=True)
        self.manifests = manifests
        self.db = base / "jobs.db"
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS dataset_names "
                "(id TEXT PRIMARY KEY, title TEXT NOT NULL, selection TEXT)"
            )

    def datasets(self):
        presets = {
            p.stem: p
            for p in self.manifests.glob("*.json")
            if re.fullmatch(r"[\w-]+", p.stem)
        }
        presets.update(
            {p.parent.name: p for p in self.uploads.glob("u-*/manifest.json")}
        )
        return presets

    def load(self, name):
        files = self.datasets()
        if name in files:
            return load_manifest(files[name])
        with closing(sqlite3.connect(self.db)) as db:
            row = db.execute(
                "SELECT selection FROM dataset_names WHERE id=? AND selection IS NOT NULL",
                (name,),
            ).fetchone()
        if not row:
            raise KeyError(name)
        return json.loads(row[0])

    def rename(self, key, title):
        self.load(key)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "INSERT INTO dataset_names(id,title) VALUES(?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title",
                (key, title),
            )

    @staticmethod
    def save_selection(db, key, title, data):
        # The manifest already contains resolved paths. Reuse meshes and preserve the
        # seed, per-case names and hashes used by the judge and part randomisation.
        db.execute(
            "INSERT INTO dataset_names(id,title,selection) VALUES(?,?,?)",
            (key, title, json.dumps(data, ensure_ascii=False, allow_nan=False)),
        )

    def catalog(self):
        items = []
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute("SELECT id,title,selection FROM dataset_names").fetchall()
        titles = {key: title for key, title, _ in rows}
        datasets = {key: load_manifest(path) for key, path in self.datasets().items()}
        datasets.update(
            {key: json.loads(raw) for key, _, raw in rows if raw is not None}
        )
        for id, data in datasets.items():
            cases = data["cases"]
            ready = all(
                Path(c["reference"]).is_file() and Path(c["inputs"]).is_dir()
                for c in cases
            )
            items.append(
                {
                    "id": id,
                    "name": titles.get(id) or data.get("title", id),
                    "ready": ready,
                    "cases": list(map(case_info, cases)),
                }
            )
        return sorted(items, key=lambda x: (not x["ready"], x["id"] != "demo", x["id"]))

    def upload(self, title, reference, parts, extras):
        if not 2 <= len(parts) <= 64:
            raise ValueError("Нужно от 2 до 64 отдельных компонентов")
        key = "u-" + uuid.uuid4().hex
        folder = self.uploads / key
        inputs = folder / "inputs"
        inputs.mkdir(parents=True)
        try:
            total = 0
            labels = {}
            for i, file in enumerate([reference, *parts]):
                name = (file.filename or "").replace("\\", "/").split("/")[-1]
                if not name.lower().endswith(".stl"):
                    raise ValueError("Допустимы только файлы STL")
                dest = inputs / f"part_{i:03}.stl" if i else folder / "reference.stl"
                labels[dest.name] = name[:128]
                with dest.open("xb") as output:
                    while block := file.file.read(1024 * 512):
                        total += len(block)
                        if total > 128 * 1024**2:
                            raise ValueError("Суммарный размер STL превышает 128 МБ")
                        output.write(block)
                try:
                    load_stl(dest)
                except Exception as exc:
                    raise ValueError(
                        f"Некорректная геометрия STL — {name[:80]}"
                    ) from exc
            title = (
                title.strip()[:80] or Path(labels["reference.stl"]).stem[:80] or "STL"
            )
            case = describe(title, folder / "reference.stl", inputs, extras)
            write(folder / "names.json", labels)
            write(
                folder / "manifest.json",
                {"schema": 1, "title": title, "seed": 41050, "cases": [case]},
            )
            return key
        except Exception:
            # Remove only this request's new, unpublished temporary input.
            if folder.resolve().parent == self.uploads.resolve() and folder.name == key:
                shutil.rmtree(folder)
            raise
