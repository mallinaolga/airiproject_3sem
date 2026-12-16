"""One local FIFO. Each experiment runs in one cancellable process."""

import os
import queue
import signal
import sqlite3
import subprocess
import sys
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path

from assembly.harness.dataset import read, write
from run_deepseek import environment

from .agents import ROOT, Experiment
from .library import Library, case_info


def terminate(proc):
    if proc.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(
            ["taskkill.exe", "/T", "/F", "/PID", str(proc.pid)],
            capture_output=True,
            timeout=15,
            check=False,
        )
    else:
        os.killpg(proc.pid, signal.SIGTERM)
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait()


class Jobs:
    def __init__(self, base: Path, legacy=ROOT / "runs/qwen"):
        self.base = base
        self.lib = Library(base)
        self.legacy = legacy
        self.db = self.lib.db
        self.q = queue.Queue()
        self.stopping = threading.Event()
        self.lock = threading.RLock()
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, created REAL, state TEXT, active TEXT)"
            )
            db.execute(
                "CREATE TABLE IF NOT EXISTS experiment_names (id TEXT PRIMARY KEY, title TEXT NOT NULL)"
            )
            db.execute(
                "UPDATE jobs SET state='stopped',active='' WHERE state in ('running','queued','stopping')"
            )
        self.worker = threading.Thread(target=self.process, daemon=True)
        self.worker.start()

    def close(self):
        self.stopping.set()
        self.q.put(None)
        self.worker.join(timeout=25)

    def history(self):
        with closing(sqlite3.connect(self.db)) as db:
            rows = db.execute(
                "SELECT id, created, state, active FROM jobs ORDER BY created DESC"
            ).fetchall()
            titles = dict(db.execute("SELECT id,title FROM experiment_names"))
        for key, created, state, active in rows:
            folder = self.base / key
            if (folder / "experiment.json").is_file():
                cfg = read(folder / "experiment.json")
                progress = folder / "progress.json"
                try:
                    step = read(progress) if state == "running" else {}
                except FileNotFoundError:
                    step = {}
                yield {
                    "id": key,
                    "trial": step.get("trial"),
                    "title": titles.get(key, ""),
                    "folder": folder,
                    "created": created,
                    "state": state,
                    "active": step.get("agent", active),
                    "dataset": cfg["dataset"],
                    "agents": cfg["agents"],
                    "repeats": cfg["repeats"],
                    "task": folder / "tasks.json",
                    "legacy": False,
                }
        for folder in sorted(self.legacy.glob("*"), reverse=True):
            task = folder / "direct/manifest.json"
            if not task.is_file() or not (folder / "comparison/summary.json").is_file():
                continue
            if not (folder / "python/config.json").exists():
                continue
            if (
                read(folder / "direct/config.json")["protocol"]
                != read(folder / "python/config.json")["protocol"]
            ):
                continue
            yield {
                "id": "old-" + folder.name,
                "title": titles.get("old-" + folder.name, ""),
                "folder": folder,
                "created": task.stat().st_mtime,
                "state": "done",
                "active": "",
                "dataset": folder.name,
                "agents": ["python", "qwen"],
                "repeats": 1,
                "task": task,
                "legacy": True,
            }

    def get(self, key):
        for job in self.history():
            if job["id"] == key:
                return job
        raise KeyError(key)

    @staticmethod
    def location(job, agent):
        return job["folder"] / (
            "direct" if job["legacy"] and agent == "qwen" else agent
        )

    def summary(self, job):
        return {k: v for k, v in job.items() if k not in ("task", "folder")}

    def incompatible(self, job):
        from assembly.harness.__main__ import fingerprints

        code, _ = fingerprints()
        for agent in job["agents"]:
            path = self.location(job, agent) / "config.json"
            if path.exists() and read(path)["code"] != code:
                return True
        return False

    def detail(self, job):
        result = self.summary(job)
        data = read(job["task"])
        result.update(
            cases=list(map(case_info, data["cases"])),
            solutions={},
            issues={},
            done=0,
            total=len(data["cases"]) * len(job["agents"]) * job["repeats"],
        )
        if not job["legacy"]:
            result["config"] = read(job["folder"] / "experiment.json")
            if job["state"] in ("failed", "interrupted", "stopped"):
                result["resume_blocked"] = self.incompatible(job)
        else:
            # Historical runs have distinct prompt variants and page sizes.
            old = read(job["folder"] / "direct/config.json")
            first = job["folder"] / "direct/case_0001_r001/turn_01/task.json"
            prompt = (
                read(first).get("additional_instructions", "")
                if first.is_file()
                else ""
            )
            for name in ("demo", "pilot4", "archive100"):
                if (
                    name in self.lib.datasets()
                    and self.lib.load(name)["cases"] == data["cases"]
                ):
                    result["config"] = dict(
                        dataset=name,
                        case=None,
                        agents=job["agents"],
                        online=False,
                        rounds=old["rounds"],
                        prompt=prompt,
                        **{
                            k: old["protocol"][k]
                            for k in (
                                "seconds",
                                "repeats",
                                "choices",
                                "metric",
                                "tolerance",
                            )
                        },
                    )
                    break
        for a in job["agents"]:
            root = self.location(job, a)
            rows = {}
            for p in root.glob("case_*/result.json"):
                row = read(p)
                rows[p.parent.name] = row
            result["solutions"][a] = rows
            result["done"] += len(rows)
            problem = root.parent / (root.name + ".issue")
            if not problem.exists() and not (job["folder"] / "progress.json").exists():
                problem = root.with_suffix(".issue")
            if problem.exists():
                result["issues"][a] = read(problem)
            if job["active"] == a and job.get("trial"):
                turns = sorted(
                    (root / job["trial"]).glob("turn_*/task.json"),
                    key=lambda p: p.stat().st_mtime,
                )
                if turns:
                    result["turn"] = turns[-1].parent.name
                    if a == "qwen" and result.get("config", {}).get("refine_qwen"):
                        # The worker may still be writing the next observation.
                        try:
                            repair = read(turns[-1]).get("repair", {})
                            result["repair_parts"] = list(repair.get("check_parts", {}))[:5]
                        except (OSError, ValueError):
                            pass
        result["report"] = (job["folder"] / "comparison/trials.csv").is_file()
        return result

    def rename(self, key, title):
        self.get(key)
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "INSERT INTO experiment_names(id,title) VALUES(?,?) "
                "ON CONFLICT(id) DO UPDATE SET title=excluded.title",
                (key, title),
            )

    def submit(self, spec: Experiment, *, title="", dataset_title=""):
        spec.validate_agents()
        data = self.lib.load(spec.dataset)
        if spec.case is not None:
            data["cases"] = [data["cases"][spec.case]]
        elif spec.limit is not None:
            if spec.limit > len(data["cases"]):
                raise ValueError("Количество сборок превышает размер датасета")
            data["cases"] = data["cases"][: spec.limit]
        if not data["cases"] or any(
            not Path(c["reference"]).is_file() or not Path(c["inputs"]).is_dir()
            for c in data["cases"]
        ):
            raise ValueError("Набор STL недоступен. Проверьте импорт данных")
        key = uuid.uuid4().hex
        folder = self.base / key
        folder.mkdir()
        write(folder / "tasks.json", data)
        config = spec.model_dump()
        if dataset_title:
            config.update(dataset="s-" + uuid.uuid4().hex, case=None, limit=None)
        write(folder / "experiment.json", config)
        (folder / "prompt.txt").write_text(spec.prompt, encoding="utf-8")
        with closing(sqlite3.connect(self.db)) as db, db:
            if dataset_title:
                self.lib.save_selection(db, config["dataset"], dataset_title, data)
            if title:
                db.execute(
                    "INSERT INTO experiment_names(id,title) VALUES(?,?)", (key, title)
                )
            db.execute(
                "INSERT INTO jobs VALUES (?,?,?,?)", (key, time.time(), "queued", "")
            )
        self.q.put(key)
        return key

    def update(self, key, state, active=""):
        with closing(sqlite3.connect(self.db)) as db, db:
            db.execute(
                "UPDATE jobs SET state=?,active=? WHERE id=?", (state, active, key)
            )

    def control(self, key, action):
        with self.lock:
            job = self.get(key)
            if job["legacy"]:
                raise ValueError("Сохранённый запуск доступен только для просмотра")
            if action == "resume" and job["state"] in (
                "failed",
                "interrupted",
                "stopped",
            ):
                if self.incompatible(job):
                    raise ValueError(
                        "Изменилась версия кода. Выберите «Повторить» для нового запуска."
                    )
                self.update(key, "queued")
                self.q.put(key)
            elif action == "cancel" and job["state"] in ("running", "queued"):
                self.update(key, "stopping" if job["state"] == "running" else "stopped")
            else:
                raise ValueError("Действие недоступно для этого состояния")

    def process(self):
        while not self.stopping.is_set():
            key = self.q.get()
            if key is None:
                break
            try:
                with self.lock:
                    job = self.get(key)
                    if job["state"] != "queued":
                        continue
                    (job["folder"] / "progress.json").unlink(missing_ok=True)
                    self.update(key, "running")
                state = self.run(job)
            except Exception:  # noqa: BLE001 - keep the queue alive and save the complete traceback
                state = "failed"
                import traceback

                (self.base / key / "worker.log").write_text(
                    traceback.format_exc(), encoding="utf-8"
                )
            with self.lock:
                self.update(
                    key, "stopped" if self.get(key)["state"] == "stopping" else state
                )

    def run(self, job):
        key, folder = job["id"], job["folder"]
        env = environment()
        env["PYTHONUNBUFFERED"] = "1"
        with (folder / "worker.log").open("ab") as log:
            proc = subprocess.Popen(
                [sys.executable, "-B", "-m", "assembly.arena.schedule", str(folder)],
                env=env,
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                start_new_session=os.name != "nt",
            )
            while proc.poll() is None:
                if self.stopping.wait(0.25) or self.get(key)["state"] == "stopping":
                    terminate(proc)
                    return "stopped"
        return {0: "done", 3: "interrupted"}.get(proc.returncode, "failed")
