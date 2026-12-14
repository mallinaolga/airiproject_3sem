"""Freeze a paired STL benchmark without copying reference solutions."""
from hashlib import sha256
import json
from pathlib import Path
import random


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def load_manifest(path):
    """Portable manifests resolve relative to their location, independent of the working directory."""
    path = Path(path).resolve()
    manifest = read(path)
    for case in manifest["cases"]:
        for field in ("reference", "inputs"):
            case[field] = str((path.parent / case[field]).resolve())
    return manifest


def write(path, data):
    text = json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    tmp.replace(path)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def file_hash(path):
    return sha256(path.read_bytes()).hexdigest()


def describe(name, reference, inputs, extras, labels=None):
    files = sorted(p for p in inputs.iterdir() if p.suffix.lower() == ".stl" and p.is_file())
    if len(files) < 2 or len({p.stem for p in files}) != len(files):
        raise ValueError(f"{name}: нужны отдельные STL с уникальными именами")
    if reference.resolve() in (p.resolve() for p in files):
        raise ValueError("Эталон должен лежать отдельно от входных компонентов")
    if labels is not None and not set(labels) <= {p.stem for p in files}:
        raise ValueError(f"{name}: разметка не соответствует входным STL")
    return dict(name=name, reference=str(reference.resolve()), inputs=str(inputs.resolve()),
                reference_hash=file_hash(reference), parts={p.name: file_hash(p) for p in files},
                allow_extras=extras, extras=sorted(labels) if labels is not None else None)


def prepare(root, mode, seed, limit):
    cases = []
    if mode == "custom":
        # Each directory declares its own mode. Unknown labels are kept distinct from [].
        for folder in sorted(root.iterdir()):
            if (folder / "reference.stl").is_file():
                cfg = read(folder / "task.json") if (folder / "task.json").exists() else {}
                cases.append(describe(folder.name, folder / "reference.stl", folder / "inputs",
                                      cfg.get("allow_extras", False), cfg.get("extras")))
    else:
        plain = root / "archive_benchmark_50_scattered"
        mixed = root / "archive_benchmark_50_extras"
        for row in read(plain / "summary.json")["results"]:
            name = row["dataset"] + "/" + row["case"]
            directory = (plain / row["report"]).parent
            ref = directory / "reference.stl"
            if mode != "extras":
                cases.append(describe("plain/" + name, ref, directory.parent / "inputs", False))
            if mode != "plain":
                truth = read(mixed / name / "input_truth.json")
                labels = [k for k, item in truth.items() if item["kind"] != "original"]
                cases.append(describe("extras/" + name, ref, mixed / name / "inputs", True, labels))
    if not cases or len({case["name"] for case in cases}) != len(cases):
        raise ValueError("Нужны задания с уникальными именами")
    random.Random(seed).shuffle(cases)
    return dict(schema=1, seed=seed, cases=cases[:limit])


def verify_files(case):
    actual = describe(case["name"], Path(case["reference"]), Path(case["inputs"]),
                      case["allow_extras"], case["extras"])
    if actual != case:
        raise ValueError(f"Изменились файлы задания {case['name']}. Создайте новый манифест.")
