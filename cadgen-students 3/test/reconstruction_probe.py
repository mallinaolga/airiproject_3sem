"""Local, repeatable measurements on anonymous reconstruction inputs."""
import json
from pathlib import Path
import time

from cadgen.reconstruction.preparation import load_inputs
from cadgen.reconstruction.search import reconstruct, Settings
from cadgen.reconstruction.evaluation import evaluate


def run(case, settings):
    parts = load_inputs(case / 'input')
    started = time.monotonic()
    report = reconstruct(parts, settings)
    elapsed = time.monotonic() - started
    result = evaluate(parts, report, load_inputs(case / 'private/reference_parts'),
                      truth=json.loads((case / 'private/truth.json').read_text()), max_seconds=15)
    return report, dict(seconds=elapsed, installed=report['installed_parts'],
                        requested=len(parts), termination=report['termination'],
                        pair_evaluations=report['pair_evaluations'],
                        matches=result['matches_reference'],
                        difference=result['symmetric_difference_volume'])


if __name__ == '__main__':
    import sys
    case = Path(sys.argv[1])
    report, row = run(case, Settings(max_seconds=60, max_pair_trials=512, max_solutions=1))
    print(json.dumps(row), flush=True)
    if len(sys.argv) > 2:
        Path(sys.argv[2]).write_text(json.dumps(dict(metrics=row, report=report), indent=2))
