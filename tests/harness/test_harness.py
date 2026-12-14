"""Offline contract checks. Runtime integration is optional. No credentials required."""
import json
import sys

import numpy as np
import pytest
import trimesh

from assembly.harness.__main__ import main
from assembly.harness.dataset import read, write
from assembly.harness.judge import equivalent_spares, triangle_metrics
from assembly.harness.protocol import InvalidAnswer, decode, observation
from assembly.harness.report import compare
from assembly.harness.solvers import opencode_answer, parse_events
from assembly.stl_assembly.geometry import Budget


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


@pytest.fixture
def invoke(monkeypatch):
    def invoke(*args):
        monkeypatch.setattr(sys, "argv", ["harness", *map(str, args)])
        return main()
    return invoke


def test_export_replay_failures_resume_and_compare(tmp_path, invoke):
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
    with pytest.raises(ValueError, match="online"):
        invoke(*common, "--solver", "agent", "--out", tmp_path / "agent")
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


def test_agent_loop_raw_inputs_and_no_oracle(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import time
    from assembly.harness import agent

    paths = {}
    for name in ("source", "ref"):
        path = tmp_path / (name + ".stl")
        trimesh.creation.box([1, 2, 3]).export(path)
        paths[name] = path
    case = dict(inputs=str(tmp_path), parts={"source.stl":"hash"}, reference=str(paths["ref"]),
                allow_extras=False, extras=None)
    args = SimpleNamespace(solver="agent", rounds=2, seconds=60, code_seconds=10, max_bytes=30000,
                           online=True, model="test/fake", prompt_text="Check your work")
    requests = []

    def provider(model, folder, seconds, online, instruction):
        request = read(folder / "task.json")
        assert "source.stl" not in json.dumps(request)
        assert set(request["task"]) == {"ids","tolerance","allow_extras"}
        requests.append(request)
        if request["turn"] == 1:
            return "print(reference.shape)", {"input":8}
        assert request["history"][0]["output"] == "(12, 3, 3)"
        return "answer = dict(poses={}, extras=[])", {"input":10}

    def worker(code, files, seconds):
        assert set(files) == {"reference.stl", "inputs/p0.stl", "task.json"}
        if code.startswith("print"):
            return dict(output="(12, 3, 3)", answer=None)
        return dict(output="", answer={"poses":{"p0":{"matrix":np.eye(4).tolist()}}, "extras":[]})

    monkeypatch.setattr(agent, "opencode_answer", provider)
    monkeypatch.setattr(agent, "execute", worker)
    row = {}
    response = agent.solve_agent(args,case,{"p0":"source"},.01,tmp_path,row,time.perf_counter())
    assert len(requests) == 2 and row["agent_rounds"] == 2
    assert row["usage"]["input"] == 18
    assert json.loads(response)["extras"] == []


def test_agent_with_offline_runtime(tmp_path, monkeypatch, invoke):
    from assembly.harness import agent

    if not (agent.TOOLS / "agent-runtime/node_modules/@deno/win32-x64/deno.exe").is_file():
        pytest.skip("Optional Deno/Pyodide runtime is not installed")
    case = tmp_path / "cases" / "simple"
    inputs = case / "inputs"
    inputs.mkdir(parents=True)
    box = trimesh.creation.box()
    box.export(case / "reference.stl")
    box.export(inputs / "required.stl", file_type="stl_ascii")
    trimesh.creation.icosphere(subdivisions=1).export(inputs / "spare.stl")
    write(case / "task.json", {"allow_extras": True, "extras": ["spare"]})
    manifest = tmp_path / "manifest.json"
    invoke("prepare", "--root", case.parent, "--mode", "custom", "--out", manifest)
    extra = tmp_path / "prompt.txt"
    extra.write_text("Use both rounds", encoding="utf-8")

    def provider(model, folder, seconds, online, instruction):
        task = read(folder / "task.json")
        assert task["additional_instructions"] == "Use both rounds"
        if task["turn"] == 1:
            return "print(sorted(len(p) for p in parts.values()))", {}
        assert task["history"][0]["output"] == "[12, 80]"
        return ("k = next(k for k, v in parts.items() if len(v)==len(reference))\n"
                "answer = dict(poses={k:dict(matrix=np.eye(4).tolist())}, extras=list(set(parts)-{k}))"), {}

    monkeypatch.setattr(agent, "opencode_answer", provider)
    out = tmp_path / "test"
    assert invoke("run", "--solver", "agent", "--model", "offline/mock", "--online",
                  "--rounds", "2", "--manifest", manifest, "--prompt", extra, "--out", out) == 0
    row = read(out / "case_0001_r001" / "result.json")
    assert row["geometry"] and row["extras_exact"] and row["agent_rounds"] == 2


def test_table_actions_and_validation():
    from assembly.harness.direct import Table, actions
    a = trimesh.creation.box(extents=[2., 3., 1.])
    b = a.copy().apply_translation([2., 0, 0])
    table = Table(trimesh.util.concatenate([a,b]), {"p0":a,"p1":b},1e-5,False,8)
    def act(op, part="p0", **fields):
        return table.act(dict(op=op,part=part,**fields))

    face = table.default["p0"]
    assert str(face) in act("inspect_part")["reference_faces"]
    assert face in act("inspect_part",ordered=True,ids_only=True)["ids"]
    assert not table.poses
    assert act("align", target=face)["max_vertex_distance"] < 1e-6
    act("place", "p1", matrix=np.eye(4).tolist())
    assert act("measure_distance", to="p1")["min_vertex_distance"] < 1e-6
    assert not act("check_collision")["collisions"]
    assert act("move",delta=[1.,0,0])["max_face_center_distance"] > 0
    assert act("check_collision")["collisions"] == ["p1"]
    act("rotate",axis=[0,0,1], degrees=90)
    assert np.allclose(np.ptp(table.points("p0"), axis=0), [3.,2.,1.])
    act("undo")
    act("undo")
    act("remove")
    with pytest.raises(InvalidAnswer):
        act("finish",extras=["p0"])
    act("undo")
    before = table.poses["p0"].copy()
    for bad in (dict(op="move",delta=[0]),dict(op="rotate",axis=[0,0,0],degrees=90),
                dict(op="align",target=-1),dict(op="exec"),dict(op="place",matrix=np.zeros((4,4)).tolist())):
        with pytest.raises(InvalidAnswer):
            act(**bad)
    np.testing.assert_array_equal(before, table.poses["p0"])
    assert len(act("finish",extras=[])["answer"]["poses"]) == 2
    for invalid in ('{"actions":[]}','{"actions":[1e400]}','{"actions":[{}],"actions":[{}]}',
                    json.dumps({"actions":[{}]*49})):
        with pytest.raises(ValueError):
            actions(invalid)


def test_direct_rate_limit_and_resume(tmp_path, monkeypatch, invoke):
    from assembly.harness import direct

    source = tmp_path / "source" / "test"
    inputs = source / "inputs"
    inputs.mkdir(parents=True)
    box = trimesh.creation.box()
    box.export(source / "reference.stl")
    box.export(inputs / "required.stl")
    trimesh.creation.icosphere(subdivisions=1).export(inputs / "spare.stl")
    write(source / "task.json", {"allow_extras":True,"extras":["spare"]})
    manifest = tmp_path / "manifest.json"
    invoke("prepare","--root",source.parent,"--mode","custom","--out",manifest)
    out = tmp_path / "run"
    args = ("run","--manifest",manifest,"--solver","direct","--out",out,"--model","offline/test")
    with pytest.raises(ValueError,match="online"):
        invoke(*args)
    def limited(*args, **kwargs):
        return parse_events('{"type":"error","error":{"type":"provider.free-limit","status":429,"retryAfterMs":60000}}')
    monkeypatch.setattr(direct,"opencode_answer",limited)
    assert invoke(*args,"--online") == 3
    folder = out / "case_0001_r001"
    assert read(folder/"interrupted.json")["reason"] == "opencode_free_limit_429"
    assert not (folder/"result.json").exists()
    pause = read(folder/"interrupted.json")
    assert pause["retry_at"] and "МСК" in pause["message"]
    monkeypatch.setattr(direct, "opencode_answer", lambda *a, **kw: pytest.fail("early retry"))
    assert invoke(*args,"--online","--resume") == 3
    write(folder/"interrupted.json", dict(pause, retry_at=1))

    def reply(model, folder, *args, **kwargs):
        task = read(folder/"task.json")
        assert "required.stl" not in json.dumps(task)
        assert "spare" not in json.dumps(task)
        parts = task["current"]["parts"]
        key = next(k for k in parts if parts[k]["faces"] == 12)
        if task["turn"] == 1:
            return 'print("reject code")', {}
        if task["turn"] == 2:
            return json.dumps({"actions":[dict(op="move",part=key,delta=[0,0,0])]}), {"input":8}
        assert parts[key]["placed"]
        return json.dumps({"actions":[dict(op="finish",extras=sorted(set(parts)-{key}))]}), {"input":4}
    monkeypatch.setattr(direct,"opencode_answer",reply)
    assert invoke(*args,"--online","--resume") == 0
    row = read(folder/"result.json")
    assert row["geometry"] and row["extras_exact"]
    assert (row["agent_rounds"],row["actions"],row["action_errors"]) == (3,2,1)
    assert row["usage"]["input"] == 12
    assert read(out/"summary.json")["runs"][0]["totals"]["actions"] == 2

    assert read(out/"summary.json")["runs"][0]["totals"]["tokens_per_task"] == {}


def test_report_tokens_and_retry_time():
    from assembly.harness.__main__ import next_attempt
    from assembly.harness.report import aggregate
    from assembly.harness.solvers import ProviderUnavailable
    assert "03:00:00 МСК" in next_attempt(86400)
    assert ProviderUnavailable("test", None).retry_at is None
    a = dict(status="no_submission", case="one", labeled=False, usage=dict(input=100, output=40))
    b = dict(a, case="two", usage=dict(input=50, output=20))
    assert aggregate([a,b])["tokens_per_task"] == dict(input=75, output=30)
    assert not aggregate([a,dict(b,usage_incomplete=True)])["tokens_per_task"]


def test_default_launcher_uses_only_direct_agent(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import run_deepseek as launcher
    calls = []

    def fake(cmd, **kwargs):
        if "run" in cmd:
            calls.append(cmd[cmd.index("--solver")+1])
        return SimpleNamespace(returncode=0)
    monkeypatch.setattr(launcher, "MANIFEST", launcher.PROJECT / "data/manifests/demo.json")
    monkeypatch.setattr(launcher, "OUT", tmp_path / "out")
    monkeypatch.setattr(launcher.subprocess, "run", fake)
    assert launcher.main() == 0
    assert calls == ["python", "direct"]
    calls.clear()
    monkeypatch.setattr(launcher, "INCLUDE_CODING_AGENT", True)
    assert launcher.main() == 0
    assert calls == ["python", "direct", "agent"]


def test_portable_demo_and_models(tmp_path, monkeypatch):
    from pathlib import Path
    from assembly.harness.dataset import load_manifest, verify_files
    import compare_models
    project = Path(__file__).resolve().parents[2]
    manifest = project / "data/manifests/demo.json"
    monkeypatch.chdir(tmp_path)
    for case in load_manifest(manifest)["cases"]:
        verify_files(case)
    monkeypatch.setattr(compare_models, "OUT", tmp_path)
    monkeypatch.setattr(compare_models.runner, "MANIFEST", manifest)
    models = json.loads(compare_models.MODELS.read_text(encoding="utf-8"))
    seen = []
    def pretend(solver, folder, env, model=None, log=None):
        if solver == "python":
            return 0
        assert solver == "direct"
        seen.append(model)
        return 3
    monkeypatch.setattr(compare_models.runner, "experiment", pretend)
    monkeypatch.setattr(compare_models.runner, "harness", lambda *args: 0)
    assert compare_models.main() == 3
    assert sorted(seen) == sorted(models)
    page = (tmp_path / "index.html").read_text(encoding="utf-8")
    assert all(name.split("/")[1] in page for name in models)
    assert "Провайдер прервал запрос" in page
