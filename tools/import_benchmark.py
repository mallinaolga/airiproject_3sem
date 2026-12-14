"""Import verified STL inputs from an existing benchmark, without prior solver outputs."""
import argparse
from pathlib import Path
import shutil

from assembly.harness.dataset import file_hash, load_manifest, verify_files

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"


def materialize(original, dest, digest):
    if not dest.resolve().is_relative_to((DATA / "benchmarks").resolve()):
        raise ValueError(f"Unexpected destination {dest}")
    if not dest.exists():
        if file_hash(original) != digest:
            raise ValueError(f"Source differs from manifest: {original}")
        dest.parent.mkdir(parents=True, exist_ok=True)
        with original.open("rb") as src, dest.open("xb") as dst:
            shutil.copyfileobj(src, dst)
    if file_hash(dest) != digest:
        raise ValueError(f"Existing file differs from manifest: {dest}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path, help="Directory containing archive_benchmark_50_*")
    args = parser.parse_args()
    for case in load_manifest(DATA / "manifests/archive100.json")["cases"]:
        mode, dataset, number = case["name"].split("/")
        plain = args.source / "archive_benchmark_50_scattered/scattered" / dataset / number
        source = plain if mode == "plain" else args.source / "archive_benchmark_50_extras" / dataset / number
        materialize(plain / "result/reference.stl", Path(case["reference"]), case["reference_hash"])
        for name, digest in case["parts"].items():
            materialize(source / "inputs" / name, Path(case["inputs"]) / name, digest)
        verify_files(case)
        print(case["name"], "OK")


if __name__ == "__main__":
    main()
