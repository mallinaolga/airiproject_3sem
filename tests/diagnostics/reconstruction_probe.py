"""Local, repeatable measurements on anonymous reconstruction inputs."""
import json
from pathlib import Path
import sys
import time

# Permit direct execution from the project directory (Bolty et al. are local
# modules; this repository's test directory is not an importable package).
sys.path.insert(0,str(Path(__file__).resolve().parents[2]))

from assembly.reconstruction.preparation import load_inputs
from assembly.reconstruction.search import reconstruct, Settings
from assembly.reconstruction.evaluation import evaluate


def run(case, settings, output=None):
    parts = load_inputs(case / 'input')
    started = time.monotonic()
    report = reconstruct(parts, settings)
    elapsed = time.monotonic() - started
    if output is not None:
        Path(output).write_text(json.dumps(dict(report=report,seconds=elapsed),indent=2))
    result = evaluate(parts, report, load_inputs(case / 'private/reference_parts'),
                      truth=json.loads((case / 'private/truth.json').read_text()), max_seconds=15)
    return report, dict(seconds=elapsed, installed=report['installed_parts'],
                        requested=len(parts), termination=report['termination'],
                        pair_evaluations=report['pair_evaluations'],
                        matches=result['matches_reference'],
                        difference=result['symmetric_difference_volume'])


if __name__ == '__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('case',type=Path)
    parser.add_argument('output',type=Path,nargs='?')
    parser.add_argument('--max-seconds',type=float,default=60)
    parser.add_argument('--max-pair-trials',type=int,default=512)
    args=parser.parse_args()
    report, row = run(args.case, Settings(max_seconds=args.max_seconds,
                        max_pair_trials=args.max_pair_trials,max_solutions=1),args.output)
    print(json.dumps(row), flush=True)
    if args.output is not None:
        args.output.write_text(json.dumps(dict(metrics=row,report=report),indent=2))
