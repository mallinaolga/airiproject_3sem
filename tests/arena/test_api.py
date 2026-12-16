import time

import pytest
from fastapi.testclient import TestClient

from assembly.arena.agents import ROOT
from assembly.arena.api import create_app

HEADERS = {"X-AIRI": "arena"}


@pytest.fixture
def client(tmp_path):
    with TestClient(
        create_app(tmp_path, tmp_path / "history"), base_url="http://127.0.0.1"
    ) as session:
        yield session


def test_guards(client):
    assert client.post("/api/experiments", json={}).status_code == 403
    assert (
        client.get(
            "/api/datasets", headers={"Origin": "http://example.org"}
        ).status_code
        == 403
    )
    for data in (
        {"agents": ["coding"]},
        {"agents": ["not_registered"]},
        {"agents": ["python", "python"]},
        {"agents": ["python"], "rounds": 0},
    ):
        assert (
            client.post(
                "/api/experiments", json=dict(dataset="demo", **data), headers=HEADERS
            ).status_code
            == 422
        )
    assert client.get("/api/mesh/dataset/demo/0/unknown").status_code == 404
    assert client.get("/api/scene/dataset/demo/-1").status_code == 404


def test_stl_api(client):
    assert client.get("/api/experiments").json() == []
    assert any(d["id"] == "demo" for d in client.get("/api/datasets").json())
    assert len(client.get("/api/scene/dataset/demo/1").json()["parts"]) == 3
    assert client.get("/api/mesh/dataset/demo/0/p0").content
    registry = client.get("/api/agents").json()
    assert registry["prompt"]
    assert all(agent["mode"] in ("python", "direct") for agent in registry["agents"])
    demo = ROOT / "data/demo/plain"
    files = [("reference", ("ref.stl", (demo / "reference.stl").read_bytes()))]
    files.extend(
        ("parts", ("../same.stl", p.read_bytes()))
        for p in (demo / "inputs").glob("*.stl")
    )
    invalid = client.post(
        "/api/tasks",
        headers=HEADERS,
        files=[("reference", ("ref.stl", b"bad")), *files[1:]],
    )
    assert invalid.status_code == 422
    created = client.post(
        "/api/tasks", headers=HEADERS, files=files, data={"title": "test"}
    )
    assert created.status_code == 201
    dataset = created.json()["id"]
    task = client.post(
        "/api/experiments",
        headers=HEADERS,
        json={"agents": ["python"], "dataset": dataset},
    )
    assert task.status_code == 202
    key = task.json()["id"]
    url = "/api/experiments/" + key
    for _ in range(160):
        job = client.get(url).json()
        if job["state"] not in ("queued", "running"):
            break
        time.sleep(0.25)
    assert job["state"] == "done", job
    assert job["solutions"]["python"]["case_0001_r001"]["geometry"]
    assert client.get(f"/api/scene/run/{key}/0").json()["answers"]["python"]["poses"]
    plan = client.get(f"/api/trajectory/{key}/0/1/python").json()
    assert plan["source"] == "submitted"
    assert len(plan["steps"]) == 1
    assert plan["steps"][0]["part"] == plan["order"][1]
    assert plan["steps"][0]["status"] == "sampled_clear"
    assert client.get(f"/api/trajectory/{key}/0/2/python").status_code == 404
    assert client.get(f"/api/trajectory/{key}/0/1/bad").status_code == 404
    assert client.get(url + "/files/trials.csv").status_code == 200
    assert client.get(url + "/files/experiment.json").status_code == 404
    assert client.post(url + "/resume", headers=HEADERS).status_code == 422


def test_stop_and_resume(client):
    data = {"agents": ["python"], "dataset": "demo", "repeats": 2}
    key = client.post("/api/experiments", headers=HEADERS, json=data).json()["id"]
    url = "/api/experiments/" + key
    for _ in range(150):
        j = client.get(url).json()
        if j["state"] == "running":
            break
        time.sleep(0.025)
    assert j["state"] == "running"
    assert client.post(url + "/cancel", headers=HEADERS).status_code == 200
    for _ in range(100):
        j = client.get(url).json()
        if j["state"] == "stopped":
            break
        time.sleep(0.1)
    assert j["state"] == "stopped"
    assert client.post(url + "/resume", headers=HEADERS).status_code == 200
    for _ in range(150):
        j = client.get(url).json()
        if j["state"] == "done":
            break
        time.sleep(0.25)
    assert j["state"] == "done" and j["done"] == 4
    assert client.get(f"/api/scene/run/{key}/0?repeat=2").json()["answers"]["python"]
    assert (
        client.get(f"/api/results/{key}/0/1/python/assembly.stl").headers[
            "content-type"
        ]
        == "model/stl"
    )
    assert client.get(f"/api/results/{key}/0/1/python/answer.json").json()["poses"]
    assert client.get(f"/api/results/{key}/0/1/python/mapping.json").status_code == 404


def test_catalog_is_an_allowlist(client):
    assert (
        client.post(
            "/api/experiments",
            headers=HEADERS,
            json={"dataset": "unknown", "agents": ["python"]},
        ).status_code
        == 404
    )
    assert client.get("/api/experiments/no-such-job").status_code == 404
    assert (
        client.get("/api/datasets", headers={"Host": "remote.example"}).status_code
        == 400
    )
