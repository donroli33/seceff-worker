"""Start script of the SecEff Worker.

Flow: check the arguments, build a work copy with the approved files only, scan it again, start the guard,
start `claude -p` in the sandbox, watch the log of the guard, copy the results to --out, delete the work copy.

The pane "SecEff Worker" starts this script. Approval of the files happens there.
The last line on stdout is 1 JSON line. Its status is ok, blocked, filter, timeout, stopped or error.
"""
import argparse, hashlib, json, os, secrets, shlex, shutil, signal, subprocess, sys, tempfile, time, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import netcheck  # noqa: E402
import providers  # noqa: E402
import scan  # noqa: E402
import textmatch  # noqa: E402
import web_setup  # noqa: E402

GUARD = os.path.join(HERE, "guard.py")
BROWSER = os.path.join(HERE, "browser_service.py")
CLIENT = os.path.join(HERE, "browse.py")
CLAUDE = next(filter(None, (shutil.which(p) for p in (
    "claude", os.path.expanduser("~/.local/bin/claude"), "/opt/homebrew/bin/claude", "/usr/local/bin/claude"))), None)
SWITCHES = ("scripts", "packages", "web", "browser")
PACKAGE_HOSTS = ["pypi.org", "files.pythonhosted.org"]  # packages on, web off: only the package index
NOT_COPIED_BACK = {".tmp", ".venv", "venv", "__pycache__", "node_modules", ".git", ".pytest_cache", ".mypy_cache"}
NOT_TAKEN = NOT_COPIED_BACK | {"seceff"}  # "seceff" holds the tasks and results of other workers
MAX_FILES = 500  # in 1 folder
MAX_SHOWN = 40  # findings for each file in the pane. The pane gets the number of all
MAX_ANSWER = 4000  # characters of the last text of the worker in the report
PROGRESS_FILE = None  # --progress: each status line also goes to this file, the pane reads it


def show(text):
    print(text, flush=True)
    if PROGRESS_FILE:
        try:
            with open(PROGRESS_FILE, "a", encoding="utf-8") as f:
                f.write(text + "\n")
        except OSError:
            pass


def finish(status, reason="", **more):
    result = {"status": status, "reason": reason, **more}
    show(json.dumps(result, ensure_ascii=False))
    return result


def expand(paths):
    """Returns (files, notes). A folder gives all its files. A link is left out, because it can lead out of the folder."""
    files, notes = [], []
    for p in paths:
        p = os.path.abspath(os.path.expanduser(p))
        if not os.path.isdir(p):
            files.append((p, None))
            continue
        inside, links = [], 0
        for root, folders, names in os.walk(p):
            links += sum(os.path.islink(os.path.join(root, x)) for x in folders + names)
            folders[:] = sorted(x for x in folders if x not in NOT_TAKEN and not os.path.islink(os.path.join(root, x)))
            inside += [os.path.join(root, n) for n in sorted(names) if n != ".DS_Store" and os.path.isfile(os.path.join(root, n))
                       and not os.path.islink(os.path.join(root, n))]
            if len(inside) > MAX_FILES:
                break
        if len(inside) > MAX_FILES:
            notes.append({"path": p, "text": f"This folder holds more than {MAX_FILES} files. Add a smaller folder."})
            continue
        if links:
            notes.append({"path": p, "text": f"{links} links are left out."})
        if not inside:
            notes.append({"path": p, "text": "This folder holds no files."})
        files += [(f, p) for f in inside]
    return files, notes


def layout(paths, roots=()):
    """Place of each file in the work copy: {path: relative path}. A file of a folder keeps its place in the folder.
    2 single files with the same name get the name of their parent folder in front. Upper and lower case count as the same,
    because a Mac volume does not keep them apart."""
    same = lambda rel: unicodedata.normalize("NFC", rel).casefold()  # noqa: E731
    roots = sorted((os.path.abspath(r).rstrip("/") for r in roots), key=len)
    out = {}
    for p in dict.fromkeys(os.path.abspath(x) for x in paths):
        root = next((r for r in roots if p.startswith(r + "/")), None)
        out[p] = os.path.relpath(p, os.path.dirname(root)) if root else os.path.basename(p)
    for depth in range(2, 12):
        places = [same(rel) for rel in out.values()]
        double = [p for p, rel in out.items() if places.count(same(rel)) > 1]
        if not double:
            break
        for p in double:
            out[p] = "/".join(p.strip("/").split("/")[-depth:])
    else:
        raise ValueError(f"2 files need the same place in the work copy: {os.path.basename(double[0])}")
    return out


def checked(path, name, root, variants, with_names):
    """1 file for the pane. The digest changes as soon as other personal data is in the file."""
    try:
        r = scan.scan_file(path, variants, with_names)
    except Exception as e:  # noqa: BLE001 - 1 strange file must not stop the check of the others
        r = {"readable": False, "findings": [{"line": 0, "kind": "not checkable", "value": type(e).__name__, "level": "ask"}]}
    order = {"lock": 0, "ask": 1, "hint": 2}
    found = sorted(r["findings"], key=lambda f: order[f["level"]])
    asked = sorted({f"{f['kind']} {f['value']}" for f in found if f["level"] == "ask"})
    return {"path": path, "name": name, "root": root, "readable": r["readable"], "findings": found[:MAX_SHOWN],
            "counts": {k: sum(f["level"] == k for f in found) for k in order},
            "digest": hashlib.sha256("\n".join(asked).encode()).hexdigest()[:16]}


def check_json(a):
    """Check mode for the pane: findings for each file as 1 JSON line. Starts nothing."""
    entries, ignored = textmatch.load_list(a.personal)
    variants = textmatch.all_variants(entries)
    files, notes = expand(a.files)
    with_names = len(files) <= 60  # each search for names starts a process
    task = checked(a.task, "", None, variants, True)
    with open(a.task, encoding="utf-8") as f:
        task["findings"] = scan.mentions(f.read()) + task["findings"]
    out = [checked(p, os.path.relpath(p, os.path.dirname(root)) if root else os.path.basename(p), root, variants, with_names)
           for p, root in files]
    print(json.dumps({"task": task, "files": out, "notes": notes, "list_entries": len(entries), "list_ignored": ignored,
                      "list_path": a.personal.replace(os.path.expanduser("~"), "~", 1)}, ensure_ascii=False))


def scan_copy(work, task):
    """The last check, on the bytes that the worker gets. Returns (reason against the start, values that the user approved)."""
    allowed = scan.strict_values(task)
    if any(f["level"] == "lock" for f in scan.find(task)):
        return "The task holds a secret. Remove it from the text.", []
    if scan.mentions(task):
        return "The task names a file outside of the approved files with @. Remove the @ and add the file in the pane.", []
    for root, _, names in os.walk(work):
        for n in names:
            p = os.path.join(root, n)
            try:
                text, _ = scan.read_text(p)
            except (scan.NotCheckable, OSError):
                continue
            if any(f["level"] == "lock" for f in scan.find(text)):
                return f"The file {os.path.relpath(p, work)} holds a secret. The worker did not start.", []
            allowed |= scan.strict_values(text)
            if scan.is_document(p) and not os.path.exists(p + ".txt"):
                with open(p + ".txt", "w", encoding="utf-8") as f:  # so the worker can read it without a script
                    f.write(text)
    return None, sorted(allowed)


def rules_text(browse=None):
    with open(os.path.join(HERE, "rules.md"), encoding="utf-8") as f:
        parts = [f.read().strip()]
    if browse:
        parts.append(
            "## Browser in this worker\n"
            "Another browser does not start in this sandbox. Use these 2 commands:\n"
            f"- `{browse} fetch <url> [--static]`: gives the text of the page. Use --static only for pages without JavaScript.\n"
            f"- `{browse} page <url> [--click SEL] [--fill SEL=VALUE] [--check SEL] [--select SEL=VALUE] "
            "[--scroll bottom|PIXELS] [--wait SEL|MS] [--text] [--elements]`: runs a browser with JavaScript. "
            "Steps run in the order of the command line.\n"
            "Run each command alone, without a pipe and without a redirect. "
            "Each call has a limit of 180 s. Exit 2 means: the call was refused.")
    parts.append("Write results only into the work folder.")
    return "\n\n".join(parts) + "\n"


def settings(work, socket_path=None, temp=None, switches=None, browse=None):
    """Sandbox and permissions of the worker. No switches means: all off."""
    s = switches or {k: False for k in SWITCHES}
    domains = ["*"] if s["web"] else (PACKAGE_HOSTS if s["packages"] else [])
    network = {"allowedDomains": domains, "allowLocalBinding": False}
    if socket_path:
        network["allowUnixSockets"] = [socket_path]
    only_browser = bool(browse) and not s["scripts"]  # Bash only for the 2 browser commands
    allow = ["Write(./**)", "Edit(./**)"]
    allow += ["Bash"] if s["scripts"] else ([f"Bash({browse} *)"] if only_browser else [])
    allow += ["WebFetch(domain:*)", "WebSearch"] if s["web"] else []
    # The second barrier against a file with @ in the task. The first one is scan.mentions
    deny = ["Bash(security *)", *(f"Read({p}/**)" for p in ("~", "//Users", "//Volumes", "//private/tmp"))]
    # The rule also counts for scripts, and curl and git need /etc/ssl
    deny += [] if s["scripts"] else ["Read(//etc/**)", "Read(//private/etc/**)"]
    deny += [] if s["scripts"] or only_browser else ["Bash"]
    deny += [] if s["web"] else ["WebFetch", "WebSearch"]
    deny += [] if s["packages"] else ["Bash(pip *)", "Bash(pip3 *)", "Bash(python3 -m pip *)", "Bash(uv *)"]
    return {
        "includeGitInstructions": False,  # an approved .git would put the history of the real repo into the request
        "permissions": {"allow": allow, "deny": deny, "defaultMode": "dontAsk"},
        # WebFetch runs outside the sandbox, so a hook blocks local addresses
        "hooks": {"PreToolUse": [{"matcher": "WebFetch", "hooks": [
            {"type": "command",
             "command": f"{shlex.quote(sys.executable)} -I {shlex.quote(os.path.abspath(__file__))} --check-webfetch"}]}]},
        "sandbox": {"enabled": True, "failIfUnavailable": True, "allowUnsandboxedCommands": False,
                    "autoAllowBashIfSandboxed": bool(s["scripts"]),
                    # Temp folders are blocked too: they hold work copies and files of other sessions
                    "filesystem": {"denyRead": ["~/", "/Users", "/Volumes", "/private/tmp", "/private/var/folders"],
                                   "allowRead": [work, *([temp] if temp else []), os.path.realpath(sys.base_prefix)]},
                    "network": network},
    }


class Progress:
    """Reads the stream-json log of the worker from the last position and shows each step as 1 line."""

    def __init__(self, path):
        self.path, self.position, self.end, self.answer = path, 0, None, ""

    @staticmethod
    def short(x, n=160):
        x = " ".join(str(x).split())
        return x if len(x) <= n else x[:n] + " …"

    def lines(self, d):
        if d.get("type") == "assistant":
            for b in d.get("message", {}).get("content", []):
                if b.get("type") == "tool_use":
                    i = b.get("input", {})
                    target = i.get("command") or i.get("file_path") or i.get("url") or i.get("query") or i
                    yield f"[Step] {b.get('name')}: {self.short(target)}"
                elif b.get("type") == "text" and b.get("text", "").strip():
                    yield f"[Model] {self.short(b['text'], 300)}"
        elif d.get("type") == "user":
            for b in d.get("message", {}).get("content", []):
                if isinstance(b, dict) and b.get("type") == "tool_result":
                    content = b.get("content")
                    if isinstance(content, list):
                        content = " ".join(c.get("text", "") for c in content if isinstance(c, dict))
                    yield f"[Result{' error' if b.get('is_error') else ''}] {self.short(content, 120)}"
        elif d.get("type") == "result":
            self.end, self.answer = d.get("subtype"), str(d.get("result") or "")
            yield f"[End] {d.get('subtype')}, {d.get('num_turns')} turns"

    def update(self):
        try:
            with open(self.path, encoding="utf-8") as f:
                f.seek(self.position)
                for z in iter(f.readline, ""):
                    if not z.endswith("\n"):
                        break  # this line is not complete yet
                    self.position = f.tell()
                    try:
                        for text in self.lines(json.loads(z)):
                            show(text)
                    except (ValueError, AttributeError):
                        pass
        except OSError:
            pass


def stop(proc):
    if proc and proc.poll() is None:
        try:
            os.killpg(proc.pid, signal.SIGTERM)
            proc.wait(10)
        except (OSError, subprocess.TimeoutExpired):
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except OSError:
                pass


def read_alarm(path):
    try:
        with open(path, encoding="utf-8") as f:
            for z in f:
                alarm = json.loads(z).get("alarm")
                if alarm:
                    return alarm
    except (OSError, ValueError):
        pass
    return None


def alarm_status(alarm):
    if "HTTP 401" in alarm:
        return "error", f"Guard: {alarm}. Enter a new key in the section Models"
    return ("filter" if alarm == "provider filter" else "blocked"), f"Guard: {alarm}"


def validate(a):
    """Returns (switches, error)."""
    if sys.platform != "darwin" or os.environ.get("CLAUDE_CODE_REMOTE"):
        return None, "The SecEff Worker runs only on a Mac, not in the cloud"
    if not a.approved:
        return None, "Start the worker with the button in the pane SecEff Worker"
    if not a.out:
        return None, "--out is missing"
    if os.path.exists(a.out) and (not os.path.isdir(a.out) or os.listdir(a.out)):
        return None, "--out must be new or empty"
    provider = providers.load().get(a.provider)
    if not provider:
        return None, "Unknown provider. Add it in the section Models"
    if a.model not in provider["models"]:
        return None, f"Model not permitted. Permitted: {', '.join(provider['models'])}"
    try:
        given = json.loads(a.switches) if a.switches else {k: False for k in SWITCHES}
        switches = {k: bool(given[k]) for k in SWITCHES}
    except (ValueError, KeyError, TypeError):
        return None, f"--switches needs JSON with {', '.join(SWITCHES)}"
    for p in [a.task] + a.files:
        if not os.path.isfile(p):
            return None, f"File is missing: {p}"
    if switches["browser"] and web_setup.status()["status"] != "ready":
        return None, "The browser is not installed. Press “Install browser” in the pane, or switch Browser off"
    if not CLAUDE:
        return None, "The command claude is missing. Install Claude Code for the terminal: https://code.claude.com/docs/en/setup"
    return switches, None


def run(a):
    show("[SecEff Worker] Preparing the files …")
    # The key comes through stdin and goes on through stdin. A script of the worker could read an environment.
    key = sys.stdin.readline().strip() if a.key_stdin else ""
    switches, error = validate(a)
    if error:
        return finish("error", error)
    entries, _ = textmatch.load_list(a.personal)
    provider = providers.load()[a.provider]
    places = layout(a.files, a.roots)
    names = sorted(places.values())

    work = os.path.realpath(tempfile.mkdtemp(prefix="seceff-work-"))
    cfg = os.path.realpath(tempfile.mkdtemp(prefix="seceff-cfg-"))
    # Short path: the sandbox accepts CLAUDE_CODE_TMPDIR/claude-<uid> only up to 44 bytes
    temp = os.path.realpath(tempfile.mkdtemp(prefix="dw-", dir="/tmp"))
    guard = worker = service = None
    out = os.path.abspath(a.out)
    os.makedirs(out, exist_ok=True)
    guard_log = os.path.join(cfg, "guard.jsonl")
    protocol = os.path.join(cfg, "worker_protocol.jsonl")
    results = os.path.join(out, "results")  # files of the worker go only here
    try:
        for p, rel in places.items():
            os.makedirs(os.path.dirname(os.path.join(work, rel)), exist_ok=True)
            shutil.copy2(p, os.path.join(work, rel))
        with open(a.task, encoding="utf-8") as f:
            task = f.read()
        refused, allowed = scan_copy(work, task)
        if refused:
            return finish("blocked", refused)
        before = {os.path.relpath(os.path.join(r, n), work): os.stat(os.path.join(r, n)).st_mtime_ns for r, _, ns in os.walk(work) for n in ns}

        placeholder = "seceff-dummy-" + secrets.token_hex(12)
        guard_cmd = [sys.executable, GUARD, "--placeholder", placeholder, "--log", guard_log,
                     "--personal", a.personal, "--provider", a.provider]
        guard = subprocess.Popen(guard_cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                 text=True, start_new_session=True)
        try:
            strict = not switches["web"] and not switches["browser"]
            guard.stdin.write(json.dumps({"key": key, "strict": strict, "allowed": allowed}) + "\n")
            guard.stdin.close()
        except OSError:
            pass  # the guard ended already, its reason follows
        line = guard.stdout.readline()
        if not line:
            return finish("error", "The guard does not start: " + (guard.stderr.read().strip().splitlines() or [""])[-1][:300])
        port = json.loads(line)["port"]

        sock = browse = None
        if switches["browser"]:
            sock = os.path.join(temp, "browser.sock")
            client = shutil.copy(CLIENT, os.path.join(temp, "browse.py"))
            # The real path: a virtual environment in the home folder is not readable in the sandbox
            browse = f"{shlex.quote(os.path.realpath(sys.executable))} {client}"
            service = subprocess.Popen([sys.executable, BROWSER, "--socket", sock, "--work", work, "--temp", temp],
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, start_new_session=True)
            if not service.stdout.readline():
                return finish("error", "The browser service does not start: " + service.stderr.read()[:300])
        settings_file = os.path.join(cfg, "worker-settings.json")
        with open(settings_file, "w", encoding="utf-8") as f:
            json.dump(settings(work, socket_path=sock, temp=temp, switches=switches, browse=browse), f)
        env = {k: os.environ[k] for k in ("HOME", "PATH", "TERM", "LANG") if k in os.environ}
        env["TMPDIR"] = env["CLAUDE_CODE_TMPDIR"] = temp
        if sock:
            env["SECEFF_BROWSER_SOCKET"] = sock
        if switches["packages"]:
            env["PIP_USE_DEPRECATED"] = "legacy-certs"  # pip needs this in the sandbox
        context = providers.details(provider, a.model)["context"]
        env.update({"ANTHROPIC_BASE_URL": f"http://127.0.0.1:{port}", "ANTHROPIC_API_KEY": placeholder,
                    "CLAUDE_CONFIG_DIR": cfg, "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
                    "CLAUDE_CODE_MAX_CONTEXT_TOKENS": str(context),
                    **{v: a.model for v in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                                            "ANTHROPIC_DEFAULT_SONNET_MODEL", "ANTHROPIC_DEFAULT_OPUS_MODEL",
                                            "CLAUDE_CODE_SUBAGENT_MODEL")}})
        # Only the settings of this script count. A `.claude` folder or an `.mcp.json` in the approved files could start commands
        # outside of the sandbox or send the content to another address.
        cmd = [CLAUDE, "-p", "--setting-sources", "user", "--strict-mcp-config", "--settings", settings_file, "--max-turns", str(a.turns),
               "--permission-mode", "dontAsk", "--output-format", "stream-json", "--verbose",
               "--effort", a.effort, "--append-system-prompt", rules_text(browse)]
        on = [k for k in SWITCHES if switches[k]]
        show(f"[SecEff Worker] {provider['label']}, model {a.model}, effort {a.effort}, switches on: {', '.join(on) or 'none'}, "
             f"files: {', '.join(names) or 'none'}")
        if not entries:
            show(f"[Warning] No personal list ({a.personal}). The guard does not check for names.")
        show("[Task] " + task.strip()[:2000].replace("\n", "\n[Task] "))
        progress = Progress(protocol)
        if a.stop_file and os.path.exists(a.stop_file):
            return finish("stopped", "The user stopped the run")
        with open(protocol, "w", encoding="utf-8") as log, tempfile.TemporaryFile() as text:
            # Through stdin, because a text can start with "-". A "/" at the start would be a command of Claude Code.
            text.write((("Task:\n" if task.lstrip().startswith("/") else "") + task).encode())
            text.seek(0)
            worker = subprocess.Popen(cmd, env=env, cwd=work, stdout=log, stderr=subprocess.DEVNULL,
                                      stdin=text, start_new_session=True)
            deadline = time.time() + a.minutes * 60
            status, reason = "ok", ""
            while worker.poll() is None:
                progress.update()
                alarm = read_alarm(guard_log)
                if alarm:
                    stop(worker)
                    status, reason = alarm_status(alarm)
                    break
                if a.stop_file and os.path.exists(a.stop_file):
                    stop(worker)
                    status, reason = "stopped", "The user stopped the run"
                    break
                if time.time() > deadline:
                    stop(worker)
                    status, reason = "timeout", f"Time limit of {a.minutes:g} min"
                    break
                time.sleep(0.5)
        progress.update()
        alarm = read_alarm(guard_log)
        if status == "ok" and alarm:
            status, reason = alarm_status(alarm)
        if status == "ok" and progress.end == "error_max_turns":
            status, reason = "error", f"Limit of {a.turns} turns reached. Change max_turns in the plugin configuration"
        elif status == "ok" and worker.returncode:
            status, reason = "error", f"The worker ended with code {worker.returncode}"

        new = []
        for root, folders, files in os.walk(work):
            folders[:] = [o for o in folders if o not in NOT_COPIED_BACK]
            for d in files:
                source = os.path.join(root, d)
                rel = os.path.relpath(source, work)
                if os.path.islink(source) or not os.path.isfile(source) or before.get(rel) == os.stat(source).st_mtime_ns:
                    continue
                os.makedirs(os.path.join(results, os.path.dirname(rel)), exist_ok=True)
                shutil.copy2(source, os.path.join(results, rel))
                new.append(rel)
        for source in (guard_log, protocol):
            if os.path.exists(source):
                shutil.copy2(source, out)
        tokens = {}
        try:
            with open(protocol, encoding="utf-8") as f:
                for z in f:
                    d = json.loads(z)
                    if d.get("type") == "result":
                        tokens = {k: d.get("usage", {}).get(k) for k in ("input_tokens", "output_tokens")}
                        tokens["turns"] = d.get("num_turns")
        except (OSError, ValueError):
            pass
        report = {"status": status, "reason": reason, "provider": a.provider, "model": a.model, "effort": a.effort,
                  "switches": switches, "personal_list_entries": len(entries), "files_approved": names,
                  "files_new": sorted(new), "tokens": tokens, "answer": progress.answer[:MAX_ANSWER]}
        with open(os.path.join(out, "report.json"), "w", encoding="utf-8") as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        return finish(status, reason, out=out, results=results, files_new=sorted(new), tokens=tokens, answer=progress.answer[:MAX_ANSWER])
    finally:
        for proc in (worker, guard, service):
            stop(proc)
        for folder in (work, cfg, temp):
            shutil.rmtree(folder, ignore_errors=True)


def check_webfetch():
    """PreToolUse hook of the worker for WebFetch: blocks addresses of this Mac and of local networks.
    Exit 2 means: blocked."""
    try:
        url = str(json.load(sys.stdin).get("tool_input", {}).get("url", ""))
    except (ValueError, AttributeError):
        url = ""
    reason = netcheck.local_reason(url)
    if reason:
        sys.stderr.write(f"WebFetch blocked: {reason}\n")
        sys.exit(2)
    sys.exit(0)


def main():
    if sys.argv[1:] == ["--check-webfetch"]:
        return check_webfetch()
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--task", required=True, help="file with the task text")
    ap.add_argument("--files", nargs="*", default=[], help="approved files")
    ap.add_argument("--roots", nargs="*", default=[], help="folders that the user added. Their files keep their place")
    ap.add_argument("--stop-file", help="the run ends as soon as this file exists")
    ap.add_argument("--out", help="new or empty folder for the results")
    ap.add_argument("--provider", help="entry in the providers of the user")
    ap.add_argument("--model")
    ap.add_argument("--effort", default="max", choices=providers.EFFORT)
    ap.add_argument("--switches", help=f"JSON with {', '.join(SWITCHES)} (true/false). Default: all off")
    ap.add_argument("--approved", action="store_true", help="the user approved the files in the pane")
    ap.add_argument("--key-stdin", action="store_true", help="read the API key from the first line of stdin, not from the keychain")
    ap.add_argument("--check", action="store_true", help="print the findings as JSON, start nothing")
    ap.add_argument("--turns", type=int, default=30)
    ap.add_argument("--minutes", type=float, default=45)
    ap.add_argument("--progress", help="also write the status lines to this file")
    ap.add_argument("--personal", default=textmatch.DEFAULT_LIST, help="personal list, optional")
    a = ap.parse_args()
    global PROGRESS_FILE
    PROGRESS_FILE = a.progress
    if a.check:
        return check_json(a)
    try:
        result = run(a)
    except Exception as e:  # noqa: BLE001 - the pane waits for the last line
        result = finish("error", f"{type(e).__name__}: {str(e)[:300]}")
    sys.exit(0 if result["status"] == "ok" else 1)


if __name__ == "__main__":
    main()
