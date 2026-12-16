"""Regression cases for local iterative submissions. No model or HTTP calls."""

import json
import subprocess
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from assembly.harness import direct
from assembly.harness.__main__ import load_task
from assembly.harness.dataset import load_manifest

DEMO = Path(__file__).resolve().parents[2] / "data/manifests/demo.json"


@pytest.mark.parametrize("compact", [False, True])
@pytest.mark.parametrize("end", ["correct", "worse", "timeout"])
def test_finish_feedback(tmp_path, monkeypatch, compact, end):
    data = load_manifest(DEMO)
    target, parts, _ = load_task(data["cases"][0], data["seed"])
    args = SimpleNamespace(
        seconds=60,
        rounds=2,
        choices=2,
        compact=compact,
        refine=True,
        metric="triangles",
        prompt_text="",
        local_port=1235,
        model="stub",
        max_bytes=300000,
    )
    finish = {"op": "finish", "extras": []}

    def reply(model, port, request, seconds):
        if request["turn"] == 1:
            commands = [
                {"op": "align", "part": "p0", "target": 3},
                {"op": "align", "part": "p1", "target": 15},
                {"op": "move", "part": "p0", "delta": [100, 0, 0]},
                finish,
            ]
        else:
            assert set(request["repair"]["check_parts"]) == {"p0"}
            assert request["repair"]["last_finish"]["geometry"] is False
            if end == "timeout":
                raise subprocess.TimeoutExpired("stub", 60)
            if end == "correct":
                commands = [{"op": "align", "part": "p0", "target": 3}, finish]
            else:
                commands = [{"op": "move", "part": "p1", "delta": [200, 0, 0]}, finish]
        return json.dumps({"actions": commands}), {"input": 50, "output": 15}

    monkeypatch.setattr(direct, "local_answer", reply)
    row = {}
    text = direct.solve_direct(
        args, target, parts, 0.001, False, tmp_path, row, time.perf_counter()
    )
    result = json.loads(text)
    assert row["action_errors"] == 0
    assert row["best_turn"] == (2 if end == "correct" else 1)
    assert row["geometry_rejections"] == (2 if end == "worse" else 1)
    assert (
        row["refine_stop"]
        == {"correct": "matched", "worse": "round_limit", "timeout": "timeout"}[end]
    )
    assert abs(result["poses"]["p1"]["matrix"][0][3]) < 100
