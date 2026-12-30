"""Run this from a networked shell to verify the two external services and LangSmith."""
import argparse
from contextlib import contextmanager
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
from urllib.request import urlopen

from dotenv import dotenv_values, load_dotenv
import requests

ROOT = Path(__file__).resolve().parent
WORK = ROOT / ".working"


def run(*args, **kwargs):
    subprocess.run(list(args), check=True, cwd=ROOT, **kwargs)


def available():
    try:
        with urlopen("http://127.0.0.1:11434/api/tags", timeout=2) as result:
            return {v["name"] for v in json.load(result)["models"]}
    except OSError:
        return None


@contextmanager
def ollama():
    process = None
    try:
        if os.environ.get("EXTRACTOR", "ollama") == "ollama":
            os.environ["EXTRACTOR"] = "ollama"
            if available() is None:
                process = subprocess.Popen(["ollama","serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                for _ in range(30):
                    if available() is not None:
                        break
                    time.sleep(1)
            model = os.getenv("MODEL", "qwen2.5-coder:7b-instruct-q4_K_M")
            if model not in (available() or set()):
                raise RuntimeError(f"Start Ollama and run ollama pull {model} first.")
        yield
    finally:
        if process is not None and process.poll() is None:
            process.terminate()
            process.wait(timeout=10)


def check_access(env):
    """Check only the configured LangSmith region. Never display the key or project list."""
    key = env.get("LANGSMITH_API_KEY", "").strip()
    if not key:
        raise RuntimeError("Set LANGSMITH_API_KEY in .env first.")
    endpoint = env.get("LANGSMITH_ENDPOINT", "https://api.smith.langchain.com").rstrip("/")
    if endpoint not in {f"https://{region}api.smith.langchain.com"
                        for region in ("", "eu.", "apac.", "aws.", "azure.")}:
        raise RuntimeError("Check LANGSMITH_ENDPOINT. This helper supports LangSmith Cloud only.")
    headers = {"X-API-Key": key}
    if env.get("LANGSMITH_WORKSPACE_ID"):
        headers["X-Tenant-Id"] = env["LANGSMITH_WORKSPACE_ID"]
    print("Checking LangSmith access at", endpoint, flush=True)
    try:
        response = requests.get(endpoint + "/sessions", params={"limit": 1}, headers=headers,
                                timeout=12, allow_redirects=False)
    except requests.RequestException:
        raise RuntimeError("Cannot connect to LangSmith. Check DNS and network access.") from None
    if response.status_code in (401, 403):
        raise RuntimeError(f"LangSmith denied project access (HTTP {response.status_code}). "
                           "Check the region, active personal token and default workspace. "
                           "No traces were uploaded during this check.")
    if response.status_code != 200:
        raise RuntimeError(f"LangSmith project check returned HTTP {response.status_code}.")
    print("Project access verified. Checking trace ingestion next.", flush=True)


def trace_check(region=None):
    # Use the selected project's credentials even if Windows has an older token.
    env = dict(os.environ, DATABASE_URL="sqlite:///.working/trace.sqlite", MONGO_URI="",
               LANGSMITH_TRACING="false")
    for k, value in dotenv_values(ROOT / ".env").items():
        if k in ("LANGSMITH_API_KEY", "LANGSMITH_ENDPOINT", "LANGSMITH_WORKSPACE_ID") and value:
            env[k] = value
    if region:
        prefix = "" if region == "us" else region + "."
        env["LANGSMITH_ENDPOINT"] = f"https://{prefix}api.smith.langchain.com"
    check_access(env)
    print("Tracing two mock calls privately in LangSmith.", flush=True)
    run(sys.executable, "run.py", "traces", "--online", "--output", ".working/hosted", env=env)
    print("Verified private links in .working/hosted. Review both runs before sharing.")


def database_check():
    if not shutil.which("docker"):
        raise RuntimeError("Install Docker Desktop or configure the database connections manually.")
    if subprocess.call(["docker","info"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL):
        run("docker","desktop","start","--timeout","120")
    run("docker","compose","up","-d","--wait")
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not python.exists():
        run(sys.executable, "-m", "venv", ".venv")
    run(str(python), "-m", "pip", "install", "-r", "requirements.txt")
    env = dict(os.environ, DATABASE_URL="postgresql+psycopg2://visitdesk:demo-local@127.0.0.1:55432/visitdesk",
               MONGO_URI="mongodb://127.0.0.1:57017/", LANGSMITH_TRACING="false", PYTEST_DISABLE_PLUGIN_AUTOLOAD="1")
    run(str(python), "-m", "pytest", "-q", env=env)
    run(str(python), "run.py", "evaluate", "--output", ".working/live", env=env)
    result = json.loads((WORK/"live/results.json").read_text(encoding="utf8"))
    if result["database"] != "postgresql" or result["mongo"] != "configured":
        raise RuntimeError("Live services are not ready.")
    with (WORK/"live/queries.txt").open("w", encoding="utf8") as out:
        run(str(python), "run.py", "inspect", "--campaign", result["campaign"],
            "--output", ".working/live", env=env, stdout=out)
    print("Database evidence saved under .working/live.")


def record_demo():
    from werkzeug.serving import make_server
    from threading import Thread
    from agent.web import make_app
    from agent.store import Store
    from agent.graph import build_graph

    video = WORK / "video"
    (video / "frames").mkdir(parents=True, exist_ok=True)
    settings = dotenv_values(ROOT / ".env.example")
    store = Store(settings["DATABASE_URL"], settings["MONGO_URI"])
    store.collection.database.command("ping")
    server = make_server("127.0.0.1", 5037, make_app(store, build_graph(store)), threaded=True)
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        run("node", "tools/capture.cjs")
    finally:
        server.shutdown()
        server.server_close()
    run(sys.executable, "tools/encode.py")
    print("Review", video / "VisitDesk-Live.mp4")


def main():
    os.chdir(ROOT)
    WORK.mkdir(exist_ok=True)
    load_dotenv(ROOT/".env")
    os.environ["PYTHONUTF8"] = "1"
    parser = argparse.ArgumentParser()
    parser.add_argument("check", choices=["traces", "databases", "all", "video", "web"], default="all", nargs="?")
    parser.add_argument("--region", choices=["us", "apac", "eu", "aws", "azure"])
    args = parser.parse_args()
    # Match run.py web on a fresh checkout with no model configuration.
    if args.check == "web":
        os.environ.setdefault("EXTRACTOR", "rules")
    failed = []
    with ollama():
        if args.check == "video":
            record_demo()
            return 0
        if args.check == "web":
            run(sys.executable, "run.py", "web")
            return 0
        for label, check in [("traces",lambda: trace_check(args.region)), ("databases",database_check)]:
            if args.check not in (label, "all"):
                continue
            try:
                check()
            except (RuntimeError, subprocess.CalledProcessError, OSError) as exc:
                print(f"{label} could not finish: {exc}")
                failed.append(label)
                (WORK / (label + ".status")).write_text(str(exc), encoding="utf8")
            else:
                (WORK / (label + ".status")).write_text("verified", encoding="utf8")
    return int(bool(failed))


if __name__ == "__main__":
    sys.exit(main())
