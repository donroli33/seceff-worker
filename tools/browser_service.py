"""Browser service of the worker. Chromium does not start in the sandbox of Claude Code.
So the browser runs outside of it, in its own cage (cage.sb).

Listens only on 1 Unix socket. Runs only fetch.py and page.py, each in the cage.
seceff_worker.py starts it: browser_service.py --socket <path> --work <work copy> --temp <temp folder>
"""
import argparse, json, os, socket, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import netcheck  # noqa: E402
import web_setup  # noqa: E402

HOME = os.path.expanduser("~")
CAGE = os.path.join(HERE, "cage.sb")
TOOLS = {"fetch": "fetch.py", "page": "page.py"}
LIMIT_S = 180  # for each call
MAX_CHARS = 200_000  # text to the worker


def refuse_reason(a):
    """None if the call is permitted, else the reason."""
    if not isinstance(a, dict) or a.get("tool") not in TOOLS:
        return "Tool not permitted (only fetch, page)"
    args = a.get("arguments")
    if not isinstance(args, list) or not args or not all(isinstance(x, str) for x in args):
        return "Arguments are missing"
    if not args[0].startswith(("http://", "https://")):
        return "The first argument must be a URL with http:// or https://"
    return netcheck.local_reason(args[0])  # both tools refuse a second address


def cage(work, temp):
    values = {"HOME": HOME, "WORK": work, "TMP": temp, "TOOLS": HERE,
              "CACHE": os.path.realpath(web_setup.BROWSER_CACHE),
              "VENV": os.path.realpath(web_setup.VENV), "PYTHON": web_setup.python_home()}
    cmd = ["sandbox-exec", "-f", CAGE]
    for k, v in values.items():
        cmd += ["-D", f"{k}={v}"]
    return cmd


def execute(a, work, temp):
    reason = refuse_reason(a)
    if reason:
        return {"rc": 2, "stdout": "", "stderr": reason}
    env = {"PATH": "/usr/bin:/bin:/opt/homebrew/bin:/usr/local/bin", "HOME": HOME, "TMPDIR": temp,
           "MAC_CHROMIUM_TMPDIR": temp, "LANG": "en_US.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}
    python = os.path.join(os.path.realpath(web_setup.VENV), "bin", "python")
    cmd = cage(work, temp) + [python, os.path.join(HERE, TOOLS[a["tool"]])] + a["arguments"]
    try:
        p = subprocess.run(cmd, cwd=work, capture_output=True, text=True, timeout=LIMIT_S, env=env,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        return {"rc": 3, "stdout": "", "stderr": f"Time limit of {LIMIT_S} s"}
    return {"rc": p.returncode, "stdout": p.stdout[:MAX_CHARS], "stderr": p.stderr[-2000:]}


def serve(path, work, temp):
    s = socket.socket(socket.AF_UNIX)
    s.bind(path)
    os.chmod(path, 0o600)
    s.listen(4)
    print(json.dumps({"socket": path}), flush=True)
    while True:
        c, _ = s.accept()
        with c:
            try:
                with c.makefile(encoding="utf-8") as f:
                    answer = execute(json.loads(f.readline()), work, temp)
            except Exception as e:  # noqa: BLE001
                answer = {"rc": 3, "stdout": "", "stderr": f"Error in the service: {type(e).__name__}"}
            try:
                c.sendall((json.dumps(answer, ensure_ascii=False) + "\n").encode())
            except OSError:
                pass


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--socket", required=True)
    ap.add_argument("--work", required=True)
    ap.add_argument("--temp", required=True)
    x = ap.parse_args()
    serve(x.socket, os.path.realpath(x.work), os.path.realpath(x.temp))
