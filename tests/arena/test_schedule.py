"""Exercise the actual harness scheduler with offline substitutes for model calls."""

import json
import time

from fastapi.testclient import TestClient

from assembly.arena import agents
from assembly.arena.agents import ROOT, Experiment
from assembly.arena.api import create_app
from assembly.arena.drafts import draft
from assembly.arena.schedule import schedule
from assembly.harness import direct
from assembly.harness.dataset import load_manifest, read, write
from assembly.harness.solvers import ProviderUnavailable

HEADERS = {"X-AIRI": "arena"}


def test_subset_validation(tmp_path):
    with TestClient(
        create_app(tmp_path, tmp_path / "history"), base_url="http://127.0.0.1"
    ) as client:
        for extra in (
            {"limit": 0},
            {"limit": 3},
            {"case": 0, "limit": 1},
            {"limit": 1.5},
        ):
            assert (
                client.post(
                    "/api/experiments",
                    json=dict(dataset="demo", agents=["python"], **extra),
                    headers=HEADERS,
                ).status_code
                == 422
            )
        res = client.post(
            "/api/experiments",
            json={"dataset": "demo", "agents": ["python"], "limit": 1},
            headers=HEADERS,
        )
        key = res.json()["id"]
        for _ in range(150):
            job = client.get("/api/experiments/" + key).json()
            if job["state"] in ("done", "failed"):
                break
            time.sleep(0.15)
        assert job["state"] == "done"
        assert job["done"] == job["total"] == 1
        assert [x["name"] for x in job["cases"]] == ["plain"]
        assert job["config"]["limit"] == 1


def setup(folder, monkeypatch):
    manifest = load_manifest(ROOT / "data/manifests/demo.json")
    write(folder / "tasks.json", manifest)
    monkeypatch.setattr(agents.run_qwen, "start", lambda env: 1235)
    return manifest


def test_interleave_resume_and_draft(tmp_path, monkeypatch):
    manifest = setup(tmp_path, monkeypatch)
    spec = Experiment(dataset="demo", agents=["qwen", "python"], rounds=1, repeats=2)
    order = []
    from assembly.harness import __main__ as harness

    run = harness.run_trial

    def track(args, case, seed, folder, key, settings):
        order.append((key, folder.parent.name))
        return run(args, case, seed, folder, key, settings)

    def reply(*args):
        return json.dumps(
            {
                "actions": [
                    {"op": "align", "part": "p0", "target": 3},
                    {"op": "finish", "extras": ["p0"]},
                ]
            }
        ), {"input": 5, "output": 3}

    monkeypatch.setattr(harness, "run_trial", track)
    monkeypatch.setattr(direct, "local_answer", reply)
    assert schedule(tmp_path, spec) == 0
    assert order == [
        (f"case_{n:04d}_r{r:03d}", a)
        for r in (1, 2)
        for n in (1, 2)
        for a in spec.agents
    ]
    trial = tmp_path / "qwen/case_0001_r001"
    row = read(trial / "result.json")
    assert row["status"] == "no_submission"
    assert not (trial / "answer.json").exists()
    snapshot = read(trial / "draft.json")
    assert snapshot["reason"] == "invalid_partition" and list(snapshot["poses"]) == [
        "p0"
    ]
    (trial / "draft.json").unlink()
    assert draft(trial, row, manifest["cases"][0], manifest["seed"]) == snapshot
    assert (tmp_path / "comparison/trials.csv").is_file()
    order.clear()
    (tmp_path / "python/case_0001_r002/result.json").unlink()
    assert schedule(tmp_path, spec) == 0
    assert order == [("case_0001_r002", "python")]


def test_provider_failure_does_not_block_python(tmp_path, monkeypatch):
    setup(tmp_path, monkeypatch)
    spec = Experiment(dataset="demo", agents=["qwen", "python"])

    def offline(*args):
        raise ProviderUnavailable("test_http_429", 60000)

    monkeypatch.setattr(direct, "local_answer", offline)
    assert schedule(tmp_path, spec) == 3
    assert read(tmp_path / "qwen.issue")["reason"] == "test_http_429"
    assert (tmp_path / "python/case_0002_r001/result.json").is_file()
    assert not (tmp_path / "qwen/case_0002_r001").exists()
