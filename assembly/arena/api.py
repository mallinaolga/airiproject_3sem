"""Local-only HTTP boundary. Solver choices, input IDs and file routes are allowlisted."""

import socket
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, StringConstraints
from starlette.middleware.trustedhost import TrustedHostMiddleware

from assembly.harness.dataset import read

from .agents import AGENTS, ROOT, Experiment
from .drafts import draft
from .jobs import Jobs
from .library import asset, case_info, mapping

Title = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=80, pattern=r"^[^\x00-\x1f\x7f]*$"
    ),
]


class Launch(Experiment):
    title: Title = ""
    dataset_title: Title = ""


class Rename(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Title

    def checked(self):
        if not self.title:
            raise ValueError("Введите название")
        return self.title


def create_app(base=ROOT / "runs/arena", legacy=ROOT / "runs/qwen"):
    @asynccontextmanager
    async def lifespan(app):
        app.state.jobs = Jobs(base, legacy)
        try:
            yield
        finally:
            app.state.jobs.close()

    app = FastAPI(title="AIRI Assembly Arena", version="1", lifespan=lifespan)
    app.add_middleware(
        TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "[::1]"]
    )

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc != request.headers.get("host"):
            return JSONResponse({"detail": "Только локальные запросы"}, 403)
        if request.method not in ("GET", "HEAD"):
            if request.headers.get("x-airi") != "arena":
                return JSONResponse({"detail": "Требуется заголовок X-AIRI"}, 403)
            length = request.headers.get("content-length", "")
            if not length.isdecimal() or int(length) > 130 * 1024**2:
                return JSONResponse({"detail": "Лимит загрузки 128 МБ"}, 413)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(KeyError)
    @app.exception_handler(IndexError)
    @app.exception_handler(FileNotFoundError)
    async def missing(request, exc):
        return JSONResponse({"detail": "Данные не найдены"}, 404)

    @app.exception_handler(ValueError)
    async def invalid(request, exc):
        return JSONResponse({"detail": str(exc)[:250]}, 422)

    def jobs() -> Jobs:
        return app.state.jobs

    @app.get("/api/datasets")
    def datasets():
        return jobs().lib.catalog()

    @app.post("/api/datasets/{key}/rename")
    def rename_dataset(key: str, body: Rename):
        jobs().lib.rename(key, body.checked())
        return {"id": key, "name": body.title}

    @app.get("/api/agents")
    def agents():
        from run_qwen import PORT

        try:
            with socket.create_connection(("127.0.0.1", PORT), timeout=0.2):
                listening = True
        except OSError:
            listening = False
        return {
            "agents": [
                {
                    "id": key,
                    "name": a.name,
                    "model": a.model,
                    "cloud": a.cloud,
                    "mode": a.mode,
                    "status": a.status(listening),
                }
                for key, a in AGENTS.items()
            ],
            "prompt": (ROOT / "configs/prompts/qwen_short.txt").read_text(
                encoding="utf-8"
            ),
        }

    @app.post("/api/tasks", status_code=201)
    def upload(
        reference: Annotated[UploadFile, File()],
        parts: Annotated[list[UploadFile], File()],
        title: str = Form(""),
        extras: bool = Form(False),
    ):
        return {"id": jobs().lib.upload(title, reference, parts, extras)}

    @app.get("/api/experiments")
    def history():
        return [jobs().summary(j) for j in jobs().history()]

    @app.post("/api/experiments", status_code=202)
    def launch(spec: Launch):
        config = Experiment.model_validate(
            spec.model_dump(exclude={"title", "dataset_title"})
        )
        return {
            "id": jobs().submit(
                config, title=spec.title, dataset_title=spec.dataset_title
            )
        }

    @app.post("/api/experiments/{key}/rename")
    def rename_experiment(key: str, body: Rename):
        jobs().rename(key, body.checked())
        return {"id": key, "title": body.title}

    @app.get("/api/experiments/{key}")
    def detail(key: str):
        return jobs().detail(jobs().get(key))

    @app.post("/api/experiments/{key}/{action}")
    def change(key: str, action: str):
        jobs().control(key, action)
        return {"id": key}

    @app.get("/api/experiments/{key}/files/{filename}")
    def report(key: str, filename: str):
        if filename not in ("report.html", "trials.csv", "summary.json"):
            raise HTTPException(404)
        path = jobs().get(key)["folder"] / "comparison" / filename
        if not path.is_file():
            raise HTTPException(404)
        return FileResponse(
            path, filename=filename if filename.endswith(".csv") else None
        )

    def resolve(kind, key, index):
        if index < 0:
            raise IndexError
        job = None
        if kind == "run":
            job = jobs().get(key)
            data = read(job["task"])
        elif kind == "dataset":
            data = jobs().lib.load(key)
        else:
            raise KeyError
        return job, data["cases"][index], data["seed"]

    @app.get("/api/scene/{kind}/{key}/{index}")
    def scene(kind: str, key: str, index: int, repeat: int = 1):
        job, case, seed = resolve(kind, key, index)
        files = mapping(case, seed)
        labels = Path(case["inputs"]).parent / "names.json"
        titles = (
            read(labels)
            if labels.is_file()
            and labels.resolve().is_relative_to(jobs().lib.uploads.resolve())
            else {}
        )
        output = dict(
            **case_info(case),
            parts={p: titles.get(name, name) for p, name in files.items()},
            answers={},
            drafts={},
        )
        if job:
            if repeat < 1 or repeat > job["repeats"]:
                raise IndexError
            for a in job["agents"]:
                trial = jobs().location(job, a) / f"case_{index + 1:04d}_r{repeat:03d}"
                if not (trial / "result.json").is_file():
                    continue
                row = read(trial / "result.json")
                if not (trial / "mapping.json").is_file():
                    continue
                if read(trial / "mapping.json") != {
                    k: Path(n).stem for k, n in files.items()
                }:
                    raise ValueError("Разметка компонентов изменилась")
                if row["status"] == "no_submission":
                    try:
                        snapshot = draft(trial, row, case, seed)
                    except (OSError, ValueError, KeyError, TypeError, IndexError):
                        snapshot = None
                    if snapshot is not None:
                        output["drafts"][a] = snapshot
                elif (trial / "answer.json").is_file():
                    output["answers"][a] = read(trial / "answer.json")
        return output

    @app.get("/api/trajectory/{key}/{index}/{repeat}/{agent}")
    def trajectory_view(key: str, index: int, repeat: int, agent: str):
        from .motion import trajectory

        job, case, seed = resolve("run", key, index)
        if agent not in job["agents"] or not 1 <= repeat <= job["repeats"]:
            raise KeyError
        trial = jobs().location(job, agent) / f"case_{index + 1:04d}_r{repeat:03d}"
        if read(trial / "mapping.json") != {
            k: Path(n).stem for k, n in mapping(case, seed).items()
        }:
            raise ValueError("Разметка компонентов изменилась")
        return trajectory(case, seed, trial)

    @app.get("/api/results/{key}/{index}/{repeat}/{agent}/{artifact}")
    def result_file(key: str, index: int, repeat: int, agent: str, artifact: str):
        job, case, seed = resolve("run", key, index)
        if agent not in job["agents"] or not 1 <= repeat <= job["repeats"]:
            raise KeyError
        trial = jobs().location(job, agent) / f"case_{index + 1:04d}_r{repeat:03d}"
        if not (trial / "result.json").is_file():
            raise KeyError
        if artifact in ("answer.json", "result.json") and (trial / artifact).is_file():
            return FileResponse(trial / artifact, filename=agent + "-" + artifact)
        if artifact != "assembly.stl" or not (trial / "answer.json").is_file():
            raise KeyError
        import trimesh

        from assembly.harness.__main__ import load_task
        from assembly.harness.protocol import decode

        _, parts, names = load_task(case, seed)
        poses, _, _, _ = decode(
            (trial / "answer.json").read_text(encoding="utf-8"),
            names,
            case["allow_extras"],
        )
        mesh = trimesh.util.concatenate(
            [parts[p].apply_transform(m) for p, m in poses.items()]
        )
        return Response(
            mesh.export(file_type="stl"),
            media_type="model/stl",
            headers={
                "Content-Disposition": f'attachment; filename="{agent}-assembly.stl"'
            },
        )

    @app.get("/api/mesh/{kind}/{key}/{index}/{part}")
    def mesh(kind: str, key: str, index: int, part: str):
        _, case, seed = resolve(kind, key, index)
        path = asset(case, seed, part).resolve()
        if not any(
            path.is_relative_to(parent.resolve())
            for parent in (ROOT / "data", jobs().lib.uploads)
        ):
            raise HTTPException(403, "STL находится вне каталога данных")
        return FileResponse(path, media_type="model/stl", filename=path.name)

    dist = ROOT / "web/dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return app


app = create_app()
