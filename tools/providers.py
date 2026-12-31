"""Providers and models of the user. The section "Models" in the pane calls this script.

  providers.py list             1 JSON line: providers of the user with the state of the key, and the presets
  providers.py save             reads 1 provider as JSON from stdin, checks it and stores it
  providers.py remove <id>      removes the provider and its key
  providers.py key <id>         asks for the API key in a macOS dialog and stores it in the keychain
  providers.py test <id> [model]  sends up to 3 small paid requests to the provider
  providers.py models <id>      the models of the provider that the user does not have
  providers.py add <id> <model> [context]  tests 1 more model of the provider and stores it if the test is ok

Each command prints 1 JSON line. An error is {"error": "..."}. No command prints a key.

File: ~/.config/seceff-worker/providers.json (another folder: SECEFF_WORKER_CONFIG). It holds no key.
The name of a key in the keychain holds the host of the provider. If the address changes to another host,
the old key does not go there.
"""
import json, os, re, subprocess, sys, time, urllib.error, urllib.request
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG = os.environ.get("SECEFF_WORKER_CONFIG") or os.path.expanduser("~/.config/seceff-worker")
FILE = os.path.join(CONFIG, "providers.json")
EFFORT = ("low", "medium", "high", "max")
AUTH = ("x-api-key", "bearer", "none")
LOOPBACK = ("127.0.0.1", "localhost", "::1")
ACCOUNT = "seceff-worker"
MODEL = r"[\w.:/@+-]{1,120}"


class Invalid(ValueError):
    """The text goes to the user."""


def presets():
    with open(os.path.join(HERE, "presets.json"), encoding="utf-8") as f:
        return json.load(f)


def load():
    """The providers of the user. A damaged entry is left out, so 1 error does not lock all others."""
    try:
        with open(FILE, encoding="utf-8") as f:
            raw = json.load(f)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as e:
        raise Invalid(f"The file {FILE} is not readable: {type(e).__name__}")
    out = {}
    for pid, p in (raw.items() if isinstance(raw, dict) else ()):
        try:
            out[pid] = check({**p, "id": pid})
        except (Invalid, TypeError, AttributeError):
            continue
    return out


def store(providers):
    os.makedirs(CONFIG, mode=0o700, exist_ok=True)
    temp = f"{FILE}.{os.getpid()}.new"
    with open(temp, "w", encoding="utf-8") as f:
        json.dump(providers, f, ensure_ascii=False, indent=1)
    os.replace(temp, FILE)


def clean_url(url):
    """The base address without /v1/messages. https only, http only for this Mac."""
    url = str(url or "").strip()
    if re.search(r"[\\\s\x00-\x1f\x7f]", url):
        raise Invalid("The address holds a space, a backslash or a control character.")
    try:
        u = urlsplit(url)
        host, port = u.hostname, u.port
    except ValueError:
        host = None
    if not host or u.scheme not in ("https", "http"):
        raise Invalid("The address must start with https:// and hold a host.")
    if u.username or u.password or u.query or u.fragment:
        raise Invalid("The address must hold no login, no ? and no #.")
    if u.scheme == "http" and host not in LOOPBACK:
        raise Invalid("Use https://. An address with http:// is permitted only for this Mac (127.0.0.1).")
    path = re.sub(r"(/v1(/messages)?)?/*$", "", u.path)
    netloc = (f"[{host}]" if ":" in host else host.lower()) + (f":{port}" if port else "")
    return f"{u.scheme}://{netloc}{path}"


def is_local(url):
    return urlsplit(url).hostname in LOOPBACK


def names(value):
    items = value if isinstance(value, list) else re.split(r"[,\n]", str(value or ""))
    return list(dict.fromkeys(str(x).strip() for x in items if str(x).strip()))


def number(value, standard=200000):
    try:
        n = int(str(value or "").replace(",", "").replace(".", "").replace("_", "").strip() or standard)
    except ValueError:
        raise Invalid("The context must be a number, for example 200000.")
    if not 8000 <= n <= 10_000_000:
        raise Invalid("The context must be between 8000 and 10000000 tokens.")
    return n


def levels(value):
    out = names(value)
    if any(x not in EFFORT for x in out):
        raise Invalid(f"Effort permits only: {', '.join(EFFORT)}. Leave it empty if the model has no levels.")
    return [x for x in EFFORT if x in out]


def check(p):
    """Returns a clean provider or raises Invalid."""
    label = " ".join(str(p.get("label") or "").split())
    if not 1 <= len(label) <= 40:
        raise Invalid("Give a name with 1 to 40 characters.")
    url = clean_url(p.get("url"))
    models = names(p.get("models"))
    if not models:
        raise Invalid("Give at least 1 model name, as the provider writes it.")
    bad = next((m for m in models if not re.fullmatch(MODEL, m)), None)
    if bad:
        raise Invalid(f"This is no model name: {bad[:60]}")
    auth = p.get("auth") if p.get("auth") in AUTH else "none" if is_local(url) else "x-api-key"
    if auth == "none" and not is_local(url):
        auth = "x-api-key"
    effort = levels(p.get("effort"))
    default = p.get("default") if p.get("default") in EFFORT else ""
    out = {"label": label, "url": url, "auth": auth, "context": number(p.get("context")), "models": models,
           "effort": effort, "default": default if default in effort or not effort and default else (effort[-1] if effort else "high")}
    details = {}
    for m, d in (p.get("details") or {}).items():
        if m in models and isinstance(d, dict):
            e = levels(d.get("effort"))
            details[m] = {"context": number(d.get("context"), out["context"]), "effort": e,
                          "default": d.get("default") if d.get("default") in EFFORT else (e[-1] if e else "high")}
    if details:
        out["details"] = details
    return out


def slug(label):
    return re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")[:30] or "provider"


def save(p):
    providers = load()
    clean = check(p)
    pid = str(p.get("id") or "")
    if pid and pid not in providers:
        raise Invalid("This provider does not exist any more.")
    if not pid:
        base = pid = slug(clean["label"])
        n = 2
        while pid in providers:
            pid, n = f"{base}-{n}", n + 1
    old = providers.get(pid)
    if old and host(old["url"]) == host(clean["url"]) and "auth" not in p:
        clean["auth"] = old["auth"]  # the connection test found it
    providers[pid] = clean
    store(providers)
    moved = bool(old) and host(old["url"]) != host(clean["url"])
    if moved:
        delete_key(pid, old)
    return {"ok": True, "id": pid, "host_changed": moved}


def host(url):
    return urlsplit(url).netloc


def details(provider, model):
    """Context, effort levels and default effort of 1 model."""
    return provider.get("details", {}).get(model) or {k: provider[k] for k in ("context", "effort", "default")}


# --- key ---

def service(pid, provider):
    return f"seceff-worker-{pid}@{host(provider['url'])}"


def has_key(pid, provider):
    p = subprocess.run(["security", "find-generic-password", "-s", service(pid, provider), "-a", ACCOUNT], capture_output=True)
    return p.returncode == 0


def read_key(pid, provider):
    p = subprocess.run(["security", "find-generic-password", "-s", service(pid, provider), "-a", ACCOUNT, "-w"],
                       capture_output=True, text=True)
    return "" if p.returncode else p.stdout.strip()


def store_key(pid, provider, key):
    """The key goes through stdin, never into the arguments of a process. Hex needs no quotes."""
    line = f'add-generic-password -U -a "{ACCOUNT}" -s "{service(pid, provider)}" -X {key.encode().hex()}\n'
    p = subprocess.run(["security", "-i"], input=line, capture_output=True, text=True)
    return p.returncode == 0 and read_key(pid, provider) == key


def delete_key(pid, provider):
    subprocess.run(["security", "delete-generic-password", "-s", service(pid, provider), "-a", ACCOUNT], capture_output=True)


def ask_key(pid, provider):
    text = f"API key for {provider['label']}. The worker sends it only to {host(provider['url'])}."
    script = ['on run argv', 'activate', 'try',
              'set r to display dialog (item 1 of argv) default answer "" with hidden answer with title "SecEff Worker" '
              'buttons {"Cancel", "Save"} default button "Save" cancel button "Cancel"',
              'return "K" & text returned of r', 'on error number -128', 'return "C"', 'end try', 'end run']
    p = subprocess.run(["osascript", *(x for z in script for x in ("-e", z)), text], capture_output=True, text=True)
    if p.returncode:
        raise Invalid("The dialog for the key did not open.")
    answer = p.stdout.rstrip("\n")
    if answer == "C":
        return {"ok": False, "cancelled": True}
    key = answer[1:].strip()
    if not re.fullmatch(r"[\x21-\x7e]{8,1500}", key):
        raise Invalid("This is no API key. It must hold 8 to 1500 characters without spaces.")
    if not store_key(pid, provider, key):
        raise Invalid("The keychain did not store the key.")
    if provider["auth"] == "none":  # a local server that needs a key
        providers = load()
        providers[pid]["auth"] = "x-api-key"
        store(providers)
    return {"ok": True}


# --- connection test ---

class NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect could send the key to another host."""

    def redirect_request(self, *a):
        return None


def auth_order(provider):
    return [provider["auth"]] + [a for a in ("x-api-key", "bearer") if a != provider["auth"] and provider["auth"] != "none"]


def key_header(auth, key):
    return {"bearer": {"authorization": "Bearer " + key}, "x-api-key": {"x-api-key": key}}.get(auth, {})


def request(provider, key, auth, model, more=None):
    body = {"model": model, "max_tokens": 2000, **(more or {}), "messages": [
        {"role": "user", "content": "How many prime numbers are between 1 and 50? Answer only with the number."}]}
    headers = {"anthropic-version": "2023-06-01", "content-type": "application/json", "user-agent": "seceff-worker",
               **key_header(auth, key)}
    req = urllib.request.Request(provider["url"] + "/v1/messages", data=json.dumps(body).encode(), method="POST", headers=headers)
    try:
        with urllib.request.build_opener(NoRedirect).open(req, timeout=90) as r:
            d = json.loads(r.read())
            if not isinstance(d, dict) or not isinstance(d.get("content"), list):
                return r.status, "the answer has not the form of the Anthropic Messages API"
            return 200, ""
    except urllib.error.HTTPError as e:
        text = " ".join(e.read(4000).decode(errors="replace").split())
        return e.code, (text.replace(key, "[key]") if key else text)[:200]
    except (OSError, ValueError) as e:
        return 0, f"{type(e).__name__}: {getattr(e, 'reason', e)}"[:200]


def writes_text(m):
    """False for a model that makes only pictures, sound or vectors, if the list says so."""
    parts = m.get("architecture") if isinstance(m.get("architecture"), dict) else m
    out = parts.get("output_modalities")
    return "text" in out if isinstance(out, list) and out else True


def available(pid, provider):
    """The models of the provider that the user does not have, the newest first. The requests are free.

    Some providers have the list beside the Anthropic interface, on the same host. Some need the version header,
    others give other names with it. So the first requests go without it."""
    key, base = read_key(pid, provider), provider["url"]
    if not key and provider["auth"] != "none":
        raise Invalid(f"No API key for {host(base)}. Press “Enter key”.")
    places = [(b + "/v1/models", {}) for b in dict.fromkeys((base, re.sub(r"/anthropic$", "", base)))]
    places.append((base + "/v1/models?limit=1000", {"anthropic-version": "2023-06-01"}))
    refused = 0
    for auth in auth_order(provider):
        for url, version in places:
            req = urllib.request.Request(url, headers={"user-agent": "seceff-worker", **version, **key_header(auth, key)})
            try:
                with urllib.request.build_opener(NoRedirect).open(req, timeout=20) as r:
                    data = json.loads(r.read())["data"]
                found = [m for m in data if re.fullmatch(MODEL, str(m.get("id") or "")) and writes_text(m)]
            except urllib.error.HTTPError as e:
                refused = e.code if e.code in (401, 403) else refused
                continue
            except OSError as e:
                raise Invalid(f"The provider is not reachable. {type(e).__name__}: {getattr(e, 'reason', e)}"[:200])
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            if found:
                found.sort(key=lambda m: m["created"] if isinstance(m.get("created"), (int, float)) else 0, reverse=True)
                context = {m["id"]: next((m[k] for k in ("context_length", "max_input_tokens") if isinstance(m.get(k), int)), 0) for m in found}
                return {"ok": True, "models": [{"id": i, "context": c} for i, c in context.items() if i not in provider["models"]]}
    if refused:
        raise Invalid(f"The provider refused the key (HTTP {refused}).")
    raise Invalid("The provider gives no list of its models. Add the name of the model with “Change”.")


def add(pid, provider, model="", context=""):
    """Tests 1 more model and stores it only if the test is ok. The limits come from the preset, then from the list."""
    if not re.fullmatch(MODEL, model):
        raise Invalid(f"This is no model name: {model[:60]}")
    if model in provider["models"]:
        return {"ok": True, "text": f"{model} is already in your models."}
    limits = next((p["details"][model] for p in presets().values()
                   if host(p["url"]) == host(provider["url"]) and model in p.get("details", {})), None)
    if not limits:
        try:
            tokens = number(context, provider["context"])
        except Invalid:  # a value in the list that makes no sense
            tokens = provider["context"]
        limits = {"context": tokens, "effort": provider["effort"], "default": provider["default"]}

    def extended(p):
        return check({**p, "models": [*p["models"], model], "details": {**p.get("details", {}), model: limits}})

    r = test(pid, extended(provider), model)
    if not r["ok"]:
        return {**r, "text": f"{model} was not added. {r['text']}"}
    providers = load()
    if pid in providers and model not in providers[pid]["models"]:
        providers[pid] = extended(providers[pid])
        store(providers)
    return {**r, "text": f"{model} works and is in your models now."}


def test(pid, provider, model=None):
    model = model if model in provider["models"] else provider["models"][0]
    key = read_key(pid, provider)
    if not key and provider["auth"] != "none":
        raise Invalid(f"No API key for {host(provider['url'])}. Press “Enter key”.")
    t, sent = time.time(), 0
    for auth in auth_order(provider):
        code, text = request(provider, key, auth, model)
        sent += 1
        if code not in (401, 403):
            break
    if code == 200 and not text:
        d = details(provider, model)
        code, text = request(provider, key, auth, model, {
            "thinking": {"type": "adaptive"}, "output_config": {"effort": d["effort"][0] if d["effort"] else d["default"]}})
        sent += 1
        if auth != provider["auth"]:
            providers = load()
            if pid in providers:
                providers[pid]["auth"] = auth
                store(providers)
        if code != 200 or text:
            text = f"A simple request works, but the form of Claude Code does not (HTTP {code}). {text}"
    reasons = {401: "The provider refused the key (HTTP 401).", 403: "The provider refused the access (HTTP 403).",
               404: "Address or model not found (HTTP 404).", 429: "Too many requests or no credit (HTTP 429).",
               0: "The provider is not reachable."}
    ok = code == 200 and not text
    return {"ok": ok, "model": model, "requests": sent, "seconds": round(time.time() - t, 1),
            "text": "Connection works." if ok else f"{reasons.get(code, f'HTTP {code}.')} {text}".strip()}


def overview():
    out = {}
    for pid, p in load().items():
        out[pid] = {**p, "host": host(p["url"]), "key": "not needed" if p["auth"] == "none" else ("stored" if has_key(pid, p) else "missing")}
    return {"providers": out, "presets": presets()}


def main(args):
    command, pid = args[0] if args else "", args[1] if len(args) > 1 else ""
    try:
        if command == "list":
            return overview()
        if command == "save":
            data = json.loads(sys.stdin.read())
            if not isinstance(data, dict):
                raise Invalid("The input is no provider.")
            return save(data)
        providers = load()
        if command not in ("remove", "key", "test", "models", "add"):
            sys.exit(__doc__)
        if pid not in providers:
            raise Invalid("This provider does not exist.")
        if command == "key":
            return ask_key(pid, providers[pid])
        if command == "test":
            return test(pid, providers[pid], args[2] if len(args) > 2 else None)
        if command == "models":
            return available(pid, providers[pid])
        if command == "add":
            return add(pid, providers[pid], *args[2:4])
        delete_key(pid, providers[pid])
        del providers[pid]
        store(providers)
        return {"ok": True}
    except Invalid as e:
        return {"error": str(e)}
    except (OSError, ValueError) as e:
        return {"error": f"{type(e).__name__}: {str(e)[:200]}"}


if __name__ == "__main__":
    print(json.dumps(main(sys.argv[1:]), ensure_ascii=False))
