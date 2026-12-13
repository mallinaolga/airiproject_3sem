"""Offline contract checks. No external executable or credentials required."""
import json
import sys

import numpy as np
import pytest
import trimesh

from cadgen.harness.__main__ import main
from cadgen.harness.dataset import read, write
from cadgen.harness.judge import equivalent_spares, triangle_metrics
from cadgen.harness.protocol import InvalidAnswer, decode, observation
from cadgen.harness.report import compare
from cadgen.harness.solvers import opencode_answer, parse_events
from cadgen.stl_assembly.geometry import Budget


def test_reject_bad_transforms_and_duplicate_ids():
    matrix = np.eye(4)
    for x in (-1, 2, np.nan):
        matrix[0, 0] = x
        data = {"poses":{"p0":{"matrix":matrix.tolist()}}, "extras":[]}
        with pytest.raises(InvalidAnswer):
            decode(json.dumps(data), ["p0"], False)
    with pytest.raises(InvalidAnswer):
        decode('{"poses":{},"poses":{},"extras":[]}', ["p0"], False)


def test_matching_respects_multiplicity_and_winding():
    actual = trimesh.creation.box().triangles.copy()
    reordered = actual[::-1, ::-1]
    assert triangle_metrics(actual, reordered, 1e-5, Budget(5))["geometry"]
    target = actual.copy()
    actual[0] = actual[1]
    assert not triangle_metrics(actual, target, 1e-5, Budget(5))["geometry"]


def test_equivalent_extra_and_anchor():
    box = trimesh.creation.box([1, 2, 4])
    twin = box.copy().apply_translation([5, 6, 7])
    parts = {"p0":box, "p1":twin}
    assert equivalent_spares({"a"}, {"b"}, {"p0":"a", "p1":"b"}, parts, 1e-5, Budget(5))
    data = observation(box, parts, .001, True, 8)
    anchor = np.asarray(data["parts"]["p1"]["anchor"]) - [5, 6, 7]
    index = next(k for k in data["parts"]["p1"]["targets"]
                 if np.allclose(data["triangles"][str(k)], anchor))
    answer = {"poses":{"p1":{"target":index,"corners":[0,1,2]}}, "extras":["p0"]}
    matrices, *_ = decode(json.dumps(answer), parts, True, data)
    assert np.allclose(matrices["p1"][:3, 3], [-5,-6,-7])


def test_provider_is_opt_in_and_event_parser(tmp_path, monkeypatch):
    def forbidden(*args, **kwargs):
        pytest.fail("No processes in offline mode")
    monkeypatch.setattr("subprocess.run", forbidden)
    with pytest.raises(ValueError, match="online"):
        opencode_answer("provider/model", tmp_path, 3, False)
    reply = '{"type":"text","part":{"text":"{}"}}\n'
    reply += '{"type":"step_finish","part":{"tokens":{"input":10,"output":2},"cost":0}}'
    assert parse_events(reply) == ("{}", {"input":10,"output":2,"cost":0})
    with pytest.raises(InvalidAnswer):
        parse_events('{"type":"tool_use"}')


def test_export_replay_failures_resume_and_compare(tmp_path, monkeypatch):
    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["harness", *map(str, args)])
        return main()

    source = tmp_path / "source" / "example"
    inputs = source / "inputs"
    inputs.mkdir(parents=True)
    first = trimesh.creation.box([1,2,3])
    second = first.copy().apply_translation([1,0,0])
    first.export(inputs / "private_a.stl")
    second.export(inputs / "private_b.stl")
    trimesh.util.concatenate([first,second]).export(source / "reference.stl")
    manifest = tmp_path / "manifest.json"
    invoke("prepare", "--root", source.parent, "--mode", "custom", "--out", manifest)
    common = ("run", "--manifest", manifest, "--repeats", "2")
    with pytest.raises(ValueError, match="online"):
        invoke(*common, "--solver", "opencode", "--out", tmp_path / "network")
    invoke(*common, "--solver", "export", "--out", tmp_path / "tasks")
    key = "case_0001_r001"
    public = (tmp_path / "tasks" / key / "task.json").read_text(encoding="utf-8")
    assert "private_" not in public and "transforms" not in public
    answers = tmp_path / "answers"
    answers.mkdir()
    answer = {"poses":{k:{"matrix":np.eye(4).tolist()} for k in ("p0", "p1")}, "extras":[]}
    write(answers / f"{key}.json", answer)
    replay = (*common, "--solver", "replay", "--answers", answers, "--out")
    run = tmp_path / "one"
    assert invoke(*replay, run) == 2
    stats = read(run / "summary.json")["runs"][0]["totals"]
    assert stats["matched"] == 1 and stats["trials"] == 2 and stats["all_repeats_passed"] == 0
    assert invoke(*replay, run, "--resume") == 2
    write(answers / "case_0001_r002.json", answer)
    other = tmp_path / "two"
    assert invoke(*replay, other) == 0
    compare([run, other], tmp_path / "comparison")
    assert read(tmp_path / "comparison" / "summary.json")["paired_geometry"][0][1:] == [1,0,1,0]
    cfg = read(other / "config.json")
    cfg["protocol"]["steps"] += 1
    write(other / "config.json", cfg)
    with pytest.raises(ValueError, match="Разные"):
        compare([run, other], tmp_path / "invalid")
