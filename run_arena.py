"""Open the local Assembly Arena on the loopback interface."""

import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parent
CLOUD_QUEUE = "--cloud-queue" in sys.argv
PORT = 8766 if CLOUD_QUEUE else 8765
URL = f"http://127.0.0.1:{PORT}/"


def ready():
    try:
        with urlopen(URL + "api/datasets", timeout=1) as r:
            return (
                r.status == 200 and r.headers.get_content_type() == "application/json"
            )
    except OSError:
        return False


def launch():
    py = ROOT / ".venv/Scripts/python.exe"
    if py.is_file() and py.resolve() != Path(sys.executable).resolve():
        return subprocess.call([str(py), "-B", __file__, *sys.argv[1:]], cwd=ROOT)
    os.chdir(ROOT)
    tmp = ROOT / "runs/temp"
    tmp.mkdir(exist_ok=True, parents=True)
    os.environ.update(TEMP=str(tmp), TMP=str(tmp), PYTHONDONTWRITEBYTECODE="1")
    if ready():
        if "--no-browser" not in sys.argv:
            webbrowser.open(URL)
        print(URL)
        return 0
    import uvicorn

    if not (ROOT / "web/dist/index.html").exists() or "--build" in sys.argv:
        npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
        if not npm:
            raise SystemExit("Install Node.js and build web first")
        env = dict(os.environ, npm_config_cache=str(tmp / "npm-cache"))
        if not (ROOT / "web/node_modules").is_dir():
            subprocess.run(
                [npm, "ci", "--ignore-scripts", "--no-audit", "--no-fund"],
                cwd="web",
                env=env,
                check=True,
            )
        subprocess.run([npm, "run", "build"], cwd="web", env=env, check=True)

    def open_browser():
        for _ in range(60):
            if ready():
                webbrowser.open(URL)
                return
            time.sleep(0.25)

    if "--no-browser" not in sys.argv:
        threading.Thread(target=open_browser, daemon=True).start()
    from assembly.arena.api import create_app

    app = create_app(ROOT / "runs/arena-cloud") if CLOUD_QUEUE else create_app()
    uvicorn.run(app, host="127.0.0.1", port=PORT, proxy_headers=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(launch())
