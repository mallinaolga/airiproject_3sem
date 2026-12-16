"""Exercise the actual table and scorer without sending any mesh to a provider."""
import json
from pathlib import Path

import numpy as np
import pytest
import trimesh

from assembly.harness import direct
from assembly.harness.__main__ import parse_args, run
from assembly.harness.compact import expand_selections
from assembly.harness.dataset import read
from assembly.harness.placements import suggestions
from assembly.harness.protocol import InvalidAnswer
from assembly.stl_assembly.geometry import Budget


@pytest.mark.parametrize("compact", [False, True])
def test_direct_selects_verified_slots_and_plans_before_judging(tmp_path, monkeypatch, compact):
    def answer(model, port, request, seconds):
        assert request["turn"] == 1
        parts = request["current"]["parts"]
        chosen = {k: v["options"][0]["slot"] for k, v in parts.items() if v["options"]}
        assert len(set(chosen.values())) == len(chosen) == 2
        return json.dumps({"actions": [
            {"op": "select", "slots": chosen},
            {"op": "finish", "extras": sorted(parts.keys() - chosen.keys())},
        ]}), {"input": 1, "output": 1}

    monkeypatch.setattr(direct, "local_answer", answer)
    manifest = Path(__file__).resolve().parents[2] / "data/manifests/demo.json"
    args = parse_args(["run", "--manifest", str(manifest), "--out", str(tmp_path / "run"),
                       "--solver", "direct", "--model", "stub", "--local-port", "1235",
                       "--rounds", "1", "--refine"] + (["--compact"] if compact else []))
    assert run(args) == 0
    for index in (1, 2):
        folder = tmp_path / "run" / f"case_{index:04d}_r001"
        row = read(folder / "result.json")
        assert row["full_success"] and row["path_source"] == "planner"
        assert row["extra_count"] == index - 1
        solution = read(folder / "answer.json")
        assert solution["paths"][solution["order"][1]][-1] == [0, 0, 0]


def test_repeated_parts_and_shuffled_reference():
    box = trimesh.creation.box([1., 2., 3.])
    reference = trimesh.util.concatenate([box.copy().apply_translation([x, 0, 0]) for x in (0, 1, 2)])
    reference.update_faces(np.random.default_rng(42).permutation(len(reference.faces)))
    parts = {str(i): box.copy().apply_translation([i * 3, 5, 0]) for i in range(3)}
    table = direct.Table(reference, parts, .001, False, 2)
    options = suggestions(table, Budget(5))
    choices = {k: v[0]["slot"] for k, v in options.items()}
    assert len(set(choices.values())) == 3
    assert not table.poses
    for cmd in expand_selections([{"op": "select", "slots": choices}], table.slots):
        assert table.act(cmd)["max_vertex_distance"] < table.tol
    assert sorted(round(table.points(k)[:, 0].mean()) for k in parts) == [0, 1, 2]


def test_invalid_slots_rejected_before_application():
    slots = {("p0", 1): np.eye(4), ("p1", 1): np.eye(4)}
    for values in ({"p0": True}, {"p0": 2}, {"p1": 1, "p0": 1}, {"unknown": 1}):
        with pytest.raises(InvalidAnswer):
            expand_selections([{"op": "select", "slots": values}], slots)


def test_remeshed_surface_options():
    target = trimesh.creation.box([1., 2., 3.])
    part = target.subdivide().apply_translation([5., -2., 7.])
    table = direct.Table(target, {"p0": part}, .001, False, 2)
    options = suggestions(table, Budget(10), "surface")
    candidate = options["p0"][0]
    assert candidate["surface_rms"] < table.tol
    table.act({"op": "seat", "slot": candidate["slot"], "part": "p0"})
    np.testing.assert_allclose(table.points("p0").min(axis=0), target.bounds[0], atol=table.tol)
