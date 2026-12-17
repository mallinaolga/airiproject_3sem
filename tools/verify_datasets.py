"""Check the portable manifests and STL payloads, without invoking a solver."""
from pathlib import Path

from assembly.harness.dataset import load_manifest, read, verify_files

DATA = Path(__file__).resolve().parents[1] / "data"
PRESETS = {"demo": 2, "pilot4": 4, "archive100": 100,
           "asap": 100, "fusion360": 100, "part_processing": 100}


def verify_preset(path, expected_count):
    raw = read(path)
    cases = raw["cases"]
    if raw["schema"] != 1 or len(cases) != expected_count or len({c["name"] for c in cases}) != len(cases):
        raise ValueError(f"{path}: неверная версия, количество или имена заданий")
    root = path.parent.parent.resolve()
    for case in cases:
        for field in ("reference", "inputs"):
            value = Path(case[field])
            if value.anchor or not (path.parent / value).resolve().is_relative_to(root):
                raise ValueError(f"{case['name']}: путь вне data/ — {value}")
    for case in load_manifest(path)["cases"]:
        verify_files(case)


def main():
    for name, count in PRESETS.items():
        verify_preset(DATA / "manifests" / f"{name}.json", count)
        print(f"{name}: {count} OK", flush=True)


if __name__ == "__main__":
    main()
