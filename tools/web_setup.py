"""Installs the browser of the worker: a Python environment with Scrapling, and Chromium.

  web_setup.py status    1 JSON line: {"status": "ready" | "missing" | "installing" | "failed", "detail": ...}
  web_setup.py install   installs and writes the status. The button "Install browser" in the pane starts it.

Location: ~/.local/share/seceff-worker (another folder: SECEFF_WORKER_DATA). Delete this folder to uninstall.
Chromium goes to the shared cache of Playwright (~/Library/Caches/ms-playwright).
"""
import json, os, shutil, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.environ.get("SECEFF_WORKER_DATA") or os.path.expanduser("~/.local/share/seceff-worker")
VENV = os.path.join(DATA, "venv")
STATE = os.path.join(DATA, "web_setup.json")
LOG = os.path.join(DATA, "web_setup.log")
REQUIREMENTS = os.path.join(HERE, "requirements-web.txt")
BROWSER_CACHE = os.path.expanduser("~/Library/Caches/ms-playwright")
MIN_PYTHON = (3, 10)


def python_home():
    """Folder of the Python that the environment uses. The cage must be able to read it."""
    return os.path.dirname(os.path.dirname(os.path.realpath(os.path.join(VENV, "bin", "python"))))


def write_state(status, detail=""):
    os.makedirs(DATA, exist_ok=True)
    temp = STATE + ".new"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump({"status": status, "detail": detail, "pid": os.getpid()}, f)
    os.replace(temp, STATE)


def alive(pid):
    try:
        os.kill(int(pid), 0)
        return True
    except (OSError, TypeError, ValueError):
        return False


def status():
    try:
        with open(STATE, encoding="utf-8") as f:
            s = json.load(f)
    except (OSError, ValueError):
        return {"status": "missing", "detail": ""}
    if s.get("status") == "installing" and not alive(s.get("pid")):
        return {"status": "failed", "detail": f"The installation stopped. Log: {LOG}"}
    if s.get("status") == "ready" and not os.path.exists(os.path.join(VENV, "bin", "python")):
        return {"status": "missing", "detail": ""}
    return {"status": s.get("status", "missing"), "detail": s.get("detail", "")}


def find_python():
    names = ["python3"] + [f"python3.{n}" for n in range(14, MIN_PYTHON[1] - 1, -1)]
    for folder in ("", "/opt/homebrew/bin/", "/usr/local/bin/"):
        for name in names:
            path = shutil.which(folder + name)
            if path and subprocess.run([path, "-c", f"import sys; sys.exit(sys.version_info < {MIN_PYTHON})"],
                                       capture_output=True).returncode == 0:
                return path
    return None


def install():
    if status()["status"] == "installing":
        return status()
    write_state("installing")
    python = os.path.join(VENV, "bin", "python")
    try:
        uv = shutil.which("uv") or shutil.which(os.path.expanduser("~/.local/bin/uv"))
        base = find_python()
        if not uv and not base:
            raise RuntimeError("Python 3.10 or newer is missing. Install it from python.org or with Homebrew")
        if uv:
            steps = [[uv, "venv", "--clear", "--python", base or "3.12", VENV],
                     [uv, "pip", "install", "--python", python, "-r", REQUIREMENTS]]
        else:
            steps = [[base, "-m", "venv", "--clear", VENV], [python, "-m", "pip", "install", "-r", REQUIREMENTS]]
        steps += [[python, "-m", "playwright", "install", "chromium"], [python, "-m", "patchright", "install", "chromium"],
                  [python, "-c", "import playwright.async_api, scrapling.fetchers"]]
        with open(LOG, "w", encoding="utf-8") as log:
            for step in steps:
                log.write("$ " + " ".join(step) + "\n")
                log.flush()
                subprocess.run(step, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, check=True)
        write_state("ready")
    except subprocess.CalledProcessError as e:
        write_state("failed", f"Step failed: {' '.join(os.path.basename(x) for x in e.cmd[:4])}. Log: {LOG}")
    except (OSError, RuntimeError) as e:
        write_state("failed", str(e))
    return status()


if __name__ == "__main__":
    if sys.argv[1:] not in (["status"], ["install"]):
        sys.exit(__doc__)
    result = install() if sys.argv[1] == "install" else status()
    print(json.dumps(result))
    sys.exit(0 if sys.argv[1] == "status" or result["status"] == "ready" else 1)
