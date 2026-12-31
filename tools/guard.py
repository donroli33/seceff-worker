"""Guard: the only way from the worker to the provider.

Listens only on 127.0.0.1. Checks each request: path, key in the header, model, content.
Only a clean request goes on. Only then the guard puts in the API key.
After the first alarm, it blocks each further request.
Log: 1 JSON line for each request (time, model, HTTP status, bytes, alarm). Never the key, never content.

seceff_worker.py starts it. First line on stdin: JSON {"key", "strict", "allowed"}. An empty key means: read the keychain.
"strict" means: also stop on an email address, an IBAN or a credit card that is not in "allowed".
First line on stdout: {"port": <n>}.
"""
import argparse, http.client, http.server, json, os, re, sys, threading, time, socketserver
from urllib.parse import urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import providers  # noqa: E402
import scan  # noqa: E402
import textmatch  # noqa: E402

TIMEOUT = 300  # seconds for each request to the provider
PATHS = ("/v1/messages", "/v1/messages/count_tokens")  # exact, without the query
IN_FRONT = re.compile(r"^\d+-$|-\d+-$|\.\w{1,8}-$")  # what grep puts in front of a line: "7-", "file-7-" or "file.txt-"
FORWARD_HEADERS = ("content-type", "accept", "anthropic-version", "anthropic-beta", "user-agent")


class QuickServer(http.server.ThreadingHTTPServer):
    """Without the reverse name lookup of HTTPServer: on some systems it takes 30 s."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


def texts(content):
    """All texts of a message, also inside tool calls and tool results. No pictures and no documents."""
    if isinstance(content, str):
        yield content
    elif isinstance(content, dict):
        for k, v in content.items():
            if not (k == "data" and content.get("type") == "base64"):
                yield from texts(v)
    elif isinstance(content, list):
        for v in content:
            yield from texts(v)


class Guard:
    def __init__(self, url, key, placeholder, models, entries, log, auth="x-api-key", strict=False, allowed=()):
        self.url, self.key, self.placeholder, self.auth = urlsplit(url), key, placeholder, auth
        self.strict, self.allowed = strict, {tuple(x) for x in allowed}
        self.models, self.log = set(models), log
        self.variants = textmatch.all_variants(entries)
        self.pieces = textmatch.base64_pieces(self.variants)
        self.alarm = None
        self.lock = threading.Lock()

    def write_log(self, **line):
        line = {"time": time.strftime("%Y-%m-%dT%H:%M:%S"), **line}
        with self.lock, open(self.log, "a", encoding="utf-8") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    def check(self, method, path, headers, body):
        """Returns (HTTP status, alarm, model). Status None means: forward."""
        if self.alarm:
            return 403, None, None
        if method != "POST" or urlsplit(path).path not in PATHS:
            return 404, None, None
        # Each value of each key header counts, also double headers
        given = list(headers.get("x-api-key", []))
        given += [a[7:] if a.lower().startswith("bearer ") else a for a in headers.get("authorization", [])]
        if not given or any(g != self.placeholder for g in given):
            return 403, "key in the header is not the placeholder", None
        text = body.decode("utf-8", "replace")
        if b"\\u" in body:  # also read JSON escapes as characters
            try:
                text += "\n" + json.dumps(json.loads(body), ensure_ascii=False)
            except ValueError:
                pass
        if self.key and self.key in text:
            return 403, "the API key in the content", None
        secret = scan.clear_secret(text)
        if secret:
            return 403, f"secret in the content ({secret})", None
        if self.variants:
            readings = textmatch.forms(text)
            if any(v in f for v in self.variants for f in readings):
                return 403, "personal data in the content", None
            flat = re.sub(r"\\n|\\r|\s", "", text)  # Base64 can hold line breaks
            if any(s in flat for s in self.pieces):
                return 403, "personal data in the content (Base64)", None
        try:
            request = json.loads(body)
            model = str(request.get("model", ""))
        except (ValueError, AttributeError):
            return 400, "content is not JSON", None
        if self.strict:
            found = self.new_values(request.get("messages"))
            if found:
                return 403, f"personal data in the content ({found})", None
        plain = model[:-4] if model.endswith("[1m]") else model
        if plain not in self.models:
            return 403, "model not permitted", None  # the model name never goes into the log
        return None, None, plain

    def new_values(self, messages):
        """Kind of the first value that the user did not approve. What the model wrote itself is no leak."""
        sides = {"user": [], "assistant": []}
        for m in messages if isinstance(messages, list) else ():
            if isinstance(m, dict) and m.get("role") in sides:
                sides[m["role"]] += texts(m.get("content"))
        found = scan.strict_values("\n".join(sides["user"])) - self.allowed
        if found:
            known = self.allowed | scan.strict_values("\n".join(sides["assistant"]))
            # A search with context puts "file-2-" in front of a line, and that looks like a part of the address
            found = {(k, v) for k, v in found if (k, v) not in known and not (
                k == "email" and any(kind == k and v.endswith("-" + x) and IN_FRONT.search(v[:-len(x)]) for kind, x in known))}
        return sorted(found)[0][0] if found else None


def build_handler(g):
    class H(http.server.BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def refuse(self, status, text):
            out = json.dumps({"type": "error", "error": {
                "type": "permission_error" if status == 403 else "invalid_request_error",
                "message": f"Guard blocked the request: {text}"}}, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        def handle_request(self):
            body = self.rfile.read(int(self.headers.get("content-length") or 0))
            headers = {}
            for k, v in self.headers.items():
                headers.setdefault(k.lower(), []).append(v)
            status, alarm, model = g.check(self.command, self.path, headers, body)
            if status is not None:
                if alarm and not g.alarm:
                    g.alarm = alarm
                reason = alarm or ("the run ended after an alarm" if g.alarm else "path not permitted")
                g.write_log(model=model, status=status, bytes_in=len(body), bytes_forwarded=0, alarm=alarm)
                return self.refuse(status, reason)
            self.forward(body, headers, model)

        do_POST = do_GET = do_PUT = do_DELETE = do_PATCH = handle_request

        def forward(self, body, headers, model):
            u = g.url
            conn = (http.client.HTTPSConnection if u.scheme == "https" else http.client.HTTPConnection)(u.netloc, timeout=TIMEOUT)
            send = {k: v[0] for k, v in headers.items() if k in FORWARD_HEADERS}
            send["content-length"] = str(len(body))
            if g.auth == "bearer":
                send["authorization"] = "Bearer " + g.key
            else:
                send["x-api-key"] = g.key or "none"
            alarm, status, n = None, 502, 0
            try:
                conn.request("POST", u.path.rstrip("/") + self.path, body=body, headers=send)
                r = conn.getresponse()
                status = r.status
                if status == 401:
                    alarm = "the provider refused the API key (HTTP 401)"
                if 300 <= status < 400:  # Claude Code would follow it past the guard
                    g.alarm = alarm = f"the provider redirects to another address (HTTP {status})"
                    g.write_log(model=model, status=status, bytes_in=len(body), bytes_forwarded=len(body), alarm=alarm)
                    self.close_connection = True
                    return self.refuse(502, alarm)
                self.send_response(r.status)
                for k, v in r.getheaders():
                    if k.lower() not in ("transfer-encoding", "content-length", "connection", "keep-alive"):
                        self.send_header(k, v)
                self.send_header("connection", "close")
                self.end_headers()
                rest = b""
                while True:
                    part = r.read1(65536)
                    if not part:
                        break
                    n += len(part)
                    view = rest + part
                    if (status == 400 and b"content_filter" in view) or b'"stop_reason":"refusal"' in view \
                            or b'"stop_reason": "refusal"' in view:
                        alarm = "provider filter"
                    rest = view[-64:]
                    self.wfile.write(part)
                    self.wfile.flush()
            except (OSError, http.client.HTTPException) as e:
                if n == 0 and status == 502:
                    self.refuse(502, f"provider not reachable ({type(e).__name__})")
            finally:
                conn.close()
            if alarm and not g.alarm:
                g.alarm = alarm
            g.write_log(model=model, status=status, bytes_in=len(body), bytes_forwarded=len(body), bytes_back=n, alarm=alarm)
            self.close_connection = True

    return H


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--placeholder", required=True, help="dummy key that the worker holds")
    ap.add_argument("--log", required=True)
    ap.add_argument("--provider", required=True, help="entry in the providers of the user")
    ap.add_argument("--personal", default=textmatch.DEFAULT_LIST, help="personal list, optional")
    ap.add_argument("--port", type=int, default=0)
    a = ap.parse_args()
    provider = providers.load().get(a.provider)
    if not provider:
        sys.exit("This provider does not exist.")
    if len(a.placeholder) < 16 or a.placeholder.startswith("sk-"):
        sys.exit("The placeholder is too short or looks like a real key.")
    entries, _ = textmatch.load_list(a.personal)
    if not entries:
        sys.stderr.write("Warning: no personal list. The guard does not check for names.\n")
        sys.stderr.flush()
    try:
        given = json.loads(sys.stdin.readline() or "{}")
        key, strict, allowed = str(given.get("key") or ""), bool(given.get("strict")), given.get("allowed") or []
    except (ValueError, AttributeError):
        sys.exit("The first line on stdin must be JSON.")
    if not key and provider["auth"] != "none":
        key = providers.read_key(a.provider, provider)
        if not key:
            sys.exit(f"No API key for {providers.host(provider['url'])}. Press “Enter key” in the section Models.")
    g = Guard(provider["url"], key, a.placeholder, provider["models"], entries, a.log, provider["auth"], strict, allowed)
    srv = QuickServer(("127.0.0.1", a.port), build_handler(g))
    print(json.dumps({"port": srv.server_address[1]}), flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
