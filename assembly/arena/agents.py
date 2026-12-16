"""Only registered providers may be selected by the browser."""

import json
import re
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

from pydantic import BaseModel, ConfigDict, Field

import run_qwen
from assembly.harness.cloud import CF_MODEL, GROQ_MODEL, GROQ_SMALL, MODELS
from assembly.harness.codex_cli import CODEX_MODEL, executable, login_status
from assembly.harness.credentials import credentials

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Agent:
    name: str
    model: str = ""
    cloud: bool = False
    mode: str = "python"

    def status(self, port):
        if self.model == CODEX_MODEL:
            return login_status(executable())
        if self.model in MODELS:
            provider = self.model.split("/", 1)[0]
            return "configured" if credentials(provider) else "unconfigured"
        if self.cloud:
            installed = (
                ROOT.parent / "tools/node_modules/@opencode/cli/bin/opencode.exe"
            ).is_file() or shutil.which("opencode")
            return "external" if installed else "missing"
        if not self.model:
            return "ready"
        return "listening" if port else "autostart" if lms_path() else "missing"


def lms_path():
    cli = Path.home() / ".lmstudio/bin/lms.exe"
    return shutil.which("lms") or (str(cli) if cli.is_file() else None)


def registry():
    result = {
        "python": Agent("Python"),
        "codex-luna": Agent("GPT-6 Luna · Low", CODEX_MODEL, True, "direct"),
        "cf-glm-flash": Agent("GLM 4.7 Flash", CF_MODEL, True, "direct"),
        "groq-oss-20b": Agent("GPT-OSS 20B", GROQ_SMALL, True, "direct"),
        "groq-oss-120b": Agent("GPT-OSS 120B", GROQ_MODEL, True, "direct"),
        "qwen": Agent("Qwen 3.8 · 9B", run_qwen.MODEL, False, "direct"),
    }
    models = json.loads((ROOT / "configs/models.json").read_text(encoding="utf-8-sig"))
    for model in models:
        if not re.fullmatch(r"opencode/[a-zA-Z0-9._-]+", model):
            raise ValueError("Invalid model ID in configs/models.json")
        key = model.split("/")[1]
        result[key] = Agent(key.removesuffix("-free"), model, True, "direct")
        if key.startswith("deepseek-"):
            result["coding"] = Agent("DeepSeek · Coding", model, True, "agent")
    return result


AGENTS = registry()


class Experiment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    dataset: str = Field(pattern=r"^[a-zA-Z0-9_-]{1,60}$")
    agents: list[str] = Field(min_length=1, max_length=6)
    case: int | None = Field(default=None, ge=0)
    limit: int | None = Field(default=None, ge=1, strict=True)
    seconds: int = Field(default=180, ge=1, le=1800)
    rounds: int = Field(default=6, ge=1, le=32)
    repeats: int = Field(default=1, ge=1, le=10)
    choices: int = Field(default=2, ge=1, le=32)
    tolerance: float = Field(default=0, ge=0, le=1e6, allow_inf_nan=False)
    metric: str = Field(default="triangles", pattern="^(triangles|surface)$")
    compact: bool = False
    refine_qwen: bool = True
    prompt: str = Field(default="", max_length=8000)
    online: bool = False

    def validate_agents(self):
        if self.limit is not None and self.case is not None:
            raise ValueError(
                "Выберите либо конкретную сборку, либо количество первых сборок"
            )
        if (
            len(set(self.agents)) != len(self.agents)
            or not set(self.agents) <= AGENTS.keys()
        ):
            raise ValueError("Выберите разных решателей из списка")
        if any(AGENTS[a].cloud for a in self.agents) and not self.online:
            raise ValueError("Для облачных моделей подтвердите отправку данных")
        for key in self.agents:
            agent = AGENTS[key]
            if agent.model == CODEX_MODEL and agent.status(False) != "chatgpt":
                raise ValueError(
                    "Для GPT-6 Luna нужен вход через ChatGPT в приложении Codex. Ключ API не используется."
                )
            if agent.model in MODELS and agent.status(False) == "unconfigured":
                raise ValueError(f"{agent.name} требует настройки ключа на сервере")
        if "\x00" in self.prompt:
            raise ValueError("Недопустимый символ в инструкции")


def invoke(folder: Path, key: str, spec: Experiment, env):
    spec.validate_agents()
    agent = AGENTS[key]
    dest = folder / key
    flags = [
        "run",
        "--manifest",
        str(folder / "tasks.json"),
        "--out",
        str(dest),
        "--solver",
        agent.mode,
        "--metric",
        spec.metric,
    ]
    for field in ("seconds", "rounds", "repeats", "choices", "tolerance"):
        flags += ["--" + field, str(getattr(spec, field))]
    if spec.refine_qwen and key == "qwen":
        flags.append("--refine")
    if spec.compact and agent.mode == "direct":
        flags.append("--compact")
    if agent.model:
        flags += ["--model", agent.model]
        if agent.cloud:
            flags += ["--online"]
        else:
            flags += ["--local-port", str(run_qwen.start(env))]
        if spec.prompt.strip() and agent.mode == "direct":
            flags += ["--prompt", str(folder / "prompt.txt")]
    if (dest / "config.json").is_file():
        flags.append("--resume")
    elif dest.exists() and not any(dest.iterdir()):
        # A stopped process may have left an empty folder before creating config.json.
        dest.rmdir()
    if (dest / "config.json").exists() and not (dest / "manifest.json").exists():
        # Interrupted between the two initial atomic writes.
        from assembly.harness.dataset import digest, load_manifest, read, write

        manifest = load_manifest(folder / "tasks.json")
        if digest(manifest) == read(dest / "config.json")["protocol"]["manifest"]:
            write(dest / "manifest.json", manifest)
    from assembly.harness.__main__ import parse_args, run_steps

    return (yield from run_steps(parse_args(flags)))


if __name__ == "__main__":
    import os

    directory = Path(sys.argv[1])
    request = Experiment.model_validate_json(
        (directory / "experiment.json").read_bytes()
    )
    worker = invoke(directory, sys.argv[2], request, os.environ.copy())
    while True:
        try:
            next(worker)
        except StopIteration as done:
            raise SystemExit(done.value)
