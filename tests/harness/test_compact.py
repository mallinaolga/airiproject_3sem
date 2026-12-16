import json
import sys
from pathlib import Path

import numpy as np
import pytest

from assembly.arena.motion import trajectory
from assembly.harness import cloud, compact, direct
from assembly.harness.__main__ import main
from assembly.harness.dataset import load_manifest, read, write
from assembly.harness.solvers import ProviderUnavailable

DEMO = Path(__file__).resolve().parents[2] / "data/manifests/demo.json"


def test_recover_compact_and_infer_path(monkeypatch, tmp_path):
    data = load_manifest(DEMO)
    data["cases"] = data["cases"][:1]
    write(tmp_path / "demo.json", data)
    dest = tmp_path / "out"
    argv = [
        "harness",
        "run",
        "--manifest",
        str(tmp_path / "demo.json"),
        "--out",
        str(dest),
        "--solver",
        "direct",
        "--compact",
        "--model",
        "stub",
        "--local-port",
        "1235",
        "--rounds",
        "3",
    ]
    turns = []

    def answer(model, port, request, seconds):
        turns.append(request["turn"])
        if len(turns) == 1:
            parts = request["current"]["parts"]
            assert not parts["p0"]["placed"]
            commands = [
                {
                    "op": "fit",
                    "targets": {key: part["ids"][0] for key, part in parts.items()},
                }
            ]
        elif len(turns) == 2:
            raise ProviderUnavailable("test_interrupted")
        else:
            assert request["current"]["parts"]["p0"]["placed"]
            assert request["history"][0]["max_error"] == 0
            commands = [{"op": "finish", "extras": []}]
        return json.dumps({"actions": commands}), {"input": 40, "output": 20}

    monkeypatch.setattr(direct, "local_answer", answer)
    monkeypatch.setattr(sys, "argv", argv)
    assert main() == 3
    monkeypatch.setattr(sys, "argv", argv + ["--resume"])
    assert main() == 0
    assert turns == [1, 2, 2]
    folder = dest / "case_0001_r001"
    row = read(folder / "result.json")
    assert row["replayed_rounds"] == 1
    assert row["usage"] == {"input": 80, "output": 40}
    assert row["geometry"] and row["plan"] == "sampled_clear" and row["path_source"] == "planner"
    view = trajectory(data["cases"][0], data["seed"], folder)
    assert view["source"] == "submitted"
    assert view["steps"][0]["offsets"] == read(folder / "answer.json")["paths"][view["order"][1]]
    assert view["status"] == "sampled_clear"
    assert len(view["steps"]) == 1
    step = view["steps"][0]
    assert step["receiver"] == view["order"][0]
    assert np.dot(np.subtract(step["to"], step["from"]), step["offset"]) < 0
    assert read(folder / "result.json") == row
    # Archived geometry-only answers still get an unscored read-only preview.
    saved = read(folder / "answer.json")
    write(folder / "answer.json", {k: saved[k] for k in ("poses", "extras")})
    write(folder / "result.json", dict(row, plan="missing", clear_steps=0))
    inferred = trajectory(data["cases"][0], data["seed"], folder)
    assert inferred["source"] == "planner" and inferred["status"] == "sampled_clear"
    assert read(folder / "result.json")["plan"] == "missing"
    for status in ("final_collision", "open_mesh"):
        write(folder / "result.json", dict(row, plan=status))
        diagram = trajectory(data["cases"][0], data["seed"], folder)
        assert diagram["source"] == "diagram" and diagram["status"] == status
        assert diagram["steps"][0]["status"] == "unchecked"
        assert set(diagram["order"]) == {"p0", "p1"}
    write(folder / "result.json", dict(row, geometry=False))
    assert (
        trajectory(data["cases"][0], data["seed"], folder)["status"]
        == "geometry_failed"
    )


def test_compact_checks_agent_choices():
    ids = {"p0": {"ids": [1, 2]}, "p1": {"ids": [2, 3]}}
    actions = [
        {"op": "fit", "targets": {"p0": 1, "p1": 3}},
        {"op": "finish", "extras": []},
    ]
    assert [a.get("target") for a in compact.expand(actions, ids)] == [1, 3, None]
    for targets in ({"p2": 1}, {"p0": True}, {"p0": 3}, {"p0": 2, "p1": 2}, {}):
        with pytest.raises(ValueError):
            compact.expand([{"op": "fit", "targets": targets}], ids)


def test_one_short_throttle_retry(monkeypatch):
    sleeps = []
    calls = []

    def limited(*args):
        calls.append(args[0])
        raise ProviderUnavailable("groq_http_429", 2000)

    monkeypatch.setattr(cloud, "credentials", lambda _: ("", "test"))
    monkeypatch.setattr(cloud, "_send", limited)
    monkeypatch.setattr(cloud.time, "sleep", sleeps.append)
    task = {"instructions": "STL", "additional_instructions": ""}
    with pytest.raises(ProviderUnavailable):
        cloud.cloud_answer(cloud.GROQ_SMALL, task, 30, online=True)
    assert len(sleeps) == 1 and 1.9 < sleeps[0] <= 2.25
    assert calls == ["groq", "groq"]
    with pytest.raises(ProviderUnavailable):
        cloud.cloud_answer(cloud.GROQ_SMALL, task, 4, online=True)
    assert len(sleeps) == 1 and len(calls) == 3
