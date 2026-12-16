"""Display names are independent of input hashes, paths and solver settings."""

import time

from fastapi.testclient import TestClient

from assembly.arena.api import create_app

HEADERS = {"X-AIRI": "arena"}


def client(base):
    return TestClient(
        create_app(base, base / "old"), base_url="http://127.0.0.1", headers=HEADERS
    )


def wait_done(c, key):
    for _ in range(120):
        j = c.get("/api/experiments/" + key).json()
        if j["state"] not in ("queued", "running"):
            assert j["state"] == "done"
            return j
        time.sleep(0.15)
    raise AssertionError("Python experiment timed out")


def test_names_and_selection(tmp_path):
    with client(tmp_path) as c:
        cases = c.get("/api/datasets").json()[0]["cases"]
        data = {
            "dataset": "demo",
            "case": 1,
            "agents": ["python"],
            "title": "  Запуск №1  ",
            "dataset_title": "Гайки и болты",
        }
        key = c.post("/api/experiments", json=data).json()["id"]
        result = wait_done(c, key)
        assert result["title"] == "Запуск №1" and result["cases"] == cases[1:]
        ds = result["dataset"]
        assert ds.startswith("s-") and result["config"]["case"] is None
        assert "dataset_title" not in result["config"]
        original = (tmp_path / key / "tasks.json").read_bytes()
        assert c.get("/api/datasets").json()[0]["cases"] == cases
        assert (
            c.get(f"/api/mesh/dataset/{ds}/0/p0").content
            == c.get("/api/mesh/dataset/demo/1/p0").content
        )
        assert (
            c.post(
                "/api/datasets/demo/rename", json={"title": "Исходный набор"}
            ).status_code
            == 200
        )
        assert (
            c.post(
                f"/api/experiments/{key}/rename", json={"title": "Прогон 2"}
            ).status_code
            == 200
        )
        assert (
            c.post(
                f"/api/datasets/{ds}/rename", json={"title": "Лишние детали"}
            ).status_code
            == 200
        )
    with client(tmp_path) as c:
        items = {d["id"]: d for d in c.get("/api/datasets").json()}
        assert items["demo"]["name"] == "Исходный набор"
        assert items[ds]["cases"] == cases[1:] and items[ds]["name"] == "Лишние детали"
        assert c.get("/api/experiments").json()[0]["title"] == "Прогон 2"
        copy = c.post(
            "/api/experiments",
            json={"dataset": ds, "agents": ["python"], "title": "Сравнение"},
        ).json()["id"]
        assert wait_done(c, copy)["title"] == "Сравнение"
        assert (
            (tmp_path / copy / "tasks.json").read_bytes()
            == original
            == (tmp_path / key / "tasks.json").read_bytes()
        )
        assert len(c.get("/api/datasets").json()) == len(items)


def test_invalid_names(tmp_path):
    with client(tmp_path) as c:
        for bad in ("  ", "x" * 81, "a\nb", "a\0b"):
            assert (
                c.post("/api/datasets/demo/rename", json={"title": bad}).status_code
                == 422
            )
        for kind in ("datasets", "experiments"):
            assert (
                c.post(f"/api/{kind}/absent/rename", json={"title": "Имя"}).status_code
                == 404
            )
        before = c.get("/api/datasets").json()
        for bad in (
            {"dataset_title": "q" * 81},
            {"title": "x" * 81},
            {"limit": 3, "dataset_title": "Пример"},
        ):
            assert (
                c.post(
                    "/api/experiments",
                    json={"dataset": "demo", "agents": ["python"], **bad},
                ).status_code
                == 422
            )
        assert c.get("/api/datasets").json() == before
