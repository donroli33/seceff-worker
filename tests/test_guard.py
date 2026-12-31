"""Tests for guard.py. Local only: a test server on 127.0.0.1 replaces the provider."""
import base64, http.client, http.server, json, os, secrets, subprocess, sys, tempfile, threading, unittest, socketserver

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
SCRIPT = os.path.join(TOOLS, "guard.py")
TESTKEY = "TESTKEY-" + secrets.token_hex(8)
DUMMY = "seceff-dummy-" + secrets.token_hex(8)
SSE = (b'event: message_start\ndata: {"type":"message_start"}\n\n'
       b'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn"}}\n\n')


class QuickServer(http.server.ThreadingHTTPServer):
    """Without the reverse name lookup of HTTPServer: on some systems it takes 30 s."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class Provider:
    """Replaces the provider. Remembers path, key header and bytes of each request."""

    def __init__(self):
        self.requests, self.mode = [], "sse"
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                me.requests.append({"path": self.path, "x-api-key": self.headers.get("x-api-key"),
                                    "authorization": self.headers.get("authorization"), "bytes": len(body)})
                status, out = {
                    "sse": (200, SSE),
                    "filter": (400, json.dumps({"type": "error", "error": {"type": "content_filter"}}).encode()),
                    "refusal": (200, b'data: {"delta":{"stop_reason":"refusal"}}\n\n'),
                    "redirect": (307, b"moved"),
                    "key": (401, json.dumps({"type": "error", "error": {"type": "authentication_error"}}).encode()),
                }[me.mode]
                self.send_response(status)
                self.send_header("content-length", str(len(out)))
                if status == 307:
                    self.send_header("location", "http://127.0.0.1:9/v1/messages")
                self.end_headers()
                self.wfile.write(out)

        self.srv = QuickServer(("127.0.0.1", 0), H)
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()
        self.port = self.srv.server_address[1]


class GuardCase(unittest.TestCase):
    strict, allowed, auth = False, (), "x-api-key"
    entries = "# test list\nMustermann\nmax.muster@example.org\nMüller-Test\n"

    def setUp(self):
        self.folder = tempfile.TemporaryDirectory(prefix="seceff-guard-test-")
        self.log = os.path.join(self.folder.name, "guard.jsonl")
        self.list = os.path.join(self.folder.name, "personal.txt")
        if self.entries is not None:
            with open(self.list, "w", encoding="utf-8") as f:
                f.write(self.entries)
        self.provider = Provider()
        with open(os.path.join(self.folder.name, "providers.json"), "w", encoding="utf-8") as f:
            json.dump({"fake": {"label": "Fake", "url": f"http://127.0.0.1:{self.provider.port}", "models": ["fake-1", "fake-2", "a/b:c"],
                                "context": 200000, "effort": [], "auth": self.auth},
                       "nokey": {"label": "No key", "url": "https://no-key.invalid", "models": ["x"], "context": 200000}}, f)
        self.env = {**os.environ, "SECEFF_WORKER_CONFIG": self.folder.name}
        self.proc = subprocess.Popen(self.command(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                     stdin=subprocess.PIPE, env=self.env)
        self.proc.stdin.write(json.dumps({"key": "" if self.auth == "none" else TESTKEY, "strict": self.strict, "allowed": self.allowed}) + "\n")
        self.proc.stdin.close()
        line = self.proc.stdout.readline()
        if not line:
            self.fail(self.proc.stderr.read())
        self.port = json.loads(line)["port"]

    def command(self, **change):
        o = {"--placeholder": DUMMY, "--log": self.log, "--provider": "fake", "--personal": self.list, **change}
        return [sys.executable, SCRIPT, *(x for pair in o.items() for x in pair)]

    def tearDown(self):
        self.proc.terminate()
        self.proc.wait()
        self.proc.stdout.close()
        self.proc.stderr.close()
        self.provider.srv.shutdown()
        self.provider.srv.server_close()
        self.folder.cleanup()

    def send(self, text="Hello", model="fake-1", headers=None, path="/v1/messages?beta=true", method="POST"):
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": text}]}).encode()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request(method, path, body=body, headers=headers if headers is not None else {"x-api-key": DUMMY})
        r = c.getresponse()
        out = r.read()
        c.close()
        return r.status, out

    def log_lines(self):
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(z) for z in f]

    def blocked(self, alarm, **request):
        status, _ = self.send(**request)
        self.assertEqual(status, 403)
        self.assertEqual(self.provider.requests, [])
        self.assertEqual(self.log_lines()[0]["alarm"], alarm)
        self.assertEqual(self.log_lines()[0]["bytes_forwarded"], 0)


class TestGuard(GuardCase):
    def test_only_the_real_key_arrives(self):
        self.assertEqual(self.send(), (200, SSE))
        r = self.provider.requests[0]
        self.assertEqual(r["x-api-key"], TESTKEY)
        self.assertNotIn(DUMMY, json.dumps(r))
        with open(self.log, encoding="utf-8") as f:
            log = f.read()
        self.assertNotIn(TESTKEY, log)
        self.assertNotIn("Hello", log)

    def test_bearer_placeholder_is_replaced(self):
        self.assertEqual(self.send(headers={"authorization": "Bearer " + DUMMY})[0], 200)
        self.assertEqual((self.provider.requests[0]["x-api-key"], self.provider.requests[0]["authorization"]), (TESTKEY, None))

    def test_other_key_in_header(self):
        self.blocked("key in the header is not the placeholder", headers={"x-api-key": "sk-ant-" + "x" * 90})

    def test_two_keys_one_wrong(self):
        self.blocked("key in the header is not the placeholder",
                     headers={"x-api-key": DUMMY, "authorization": "Bearer sk-ant-abc"})

    def test_no_key(self):
        self.blocked("key in the header is not the placeholder", headers={})

    def test_double_header(self):
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        body = json.dumps({"model": "fake-2", "messages": []}).encode()
        c.putrequest("POST", "/v1/messages")
        for k, v in (("x-api-key", "sk-ant-OTHER"), ("x-api-key", DUMMY), ("content-length", str(len(body)))):
            c.putheader(k, v)
        c.endheaders(body)
        self.assertEqual(c.getresponse().status, 403)
        c.close()
        self.assertEqual(self.provider.requests, [])

    def test_key_pattern_in_content(self):
        self.blocked("secret in the content (Anthropic key)", text="Output: sk-ant-api03-WRONG")

    def test_real_key_in_content(self):
        self.blocked("the API key in the content", text="key " + TESTKEY)

    def test_other_secrets(self):
        body = "MIIEpAIBAAKCAQEA" + "a1B2" * 20
        for kind, text in (("GitHub token", "x ghp_" + "a1B2" * 9), ("AWS access key", "AKIA" + "ABCD1234EFGH5678"),
                           ("private key", f"-----BEGIN RSA PRIVATE KEY-----\n{body}\n"), ("OpenAI key", "sk-proj-" + "a1B2" * 8)):
            with self.subTest(kind=kind):
                self.blocked(f"secret in the content ({kind})", text=text)
                self.tearDown()
                self.setUp()

    def test_personal_data_passes_without_strict(self):
        self.assertEqual(self.send(text="erika@firma.de DE89 3704 0044 0532 0130 00")[0], 200)

    def test_surname(self):
        self.blocked("personal data in the content", text="Mr MUSTERMANN writes")

    def test_email(self):
        self.blocked("personal data in the content", text="Contact max.muster (at) example.org")

    def test_umlaut_spelling(self):
        self.blocked("personal data in the content", text="Mueller-Test")  # the request holds no umlaut

    def test_umlaut_escaped(self):
        self.blocked("personal data in the content", text="Müller-Test")  # json.dumps sends \\u00fc

    def test_base64(self):
        for clear in ("Max Mustermann\n", "Mr Mustermann", "Mustermann", "xx MUSTERMANN"):
            with self.subTest(clear=clear):
                self.blocked("personal data in the content (Base64)", text=base64.b64encode(clear.encode()).decode())
                self.tearDown()  # the guard blocks everything after the first alarm: start again
                self.setUp()

    def test_clean_base64_passes(self):
        self.assertEqual(self.send(text=base64.b64encode(b"Hello world, all is well\n").decode())[0], 200)

    def test_models(self):
        for m in ("fake-1[1m]", "fake-2", "a/b:c"):
            self.assertEqual(self.send(model=m)[0], 200, m)

    def test_other_model_never_in_log(self):
        self.blocked("model not permitted", model="secret text " * 30)
        with open(self.log, encoding="utf-8") as f:
            self.assertNotIn("secret", f.read())

    def test_other_path_without_alarm(self):
        self.assertEqual(self.send(path="/v1/models", method="GET")[0], 404)
        self.assertEqual(self.send(path="/v1/messages/../../v1/files")[0], 404)
        self.assertEqual(self.provider.requests, [])
        self.assertEqual(self.send()[0], 200)

    def test_all_blocked_after_alarm(self):
        self.send(text="sk-ant-api03-x")
        status, out = self.send()
        self.assertEqual(status, 403)
        self.assertIn("ended after an alarm", out.decode())
        self.assertEqual(self.provider.requests, [])

    def test_provider_filter(self):
        for mode in ("filter", "refusal"):
            with self.subTest(mode=mode):
                self.provider.mode = mode
                self.send()
                self.assertEqual(self.log_lines()[-1]["alarm"], "provider filter")
                self.tearDown()
                self.setUp()

    def test_wrong_key_ends_the_run(self):
        self.provider.mode = "key"
        self.assertEqual(self.send()[0], 401)
        self.assertIn("HTTP 401", self.log_lines()[-1]["alarm"])
        self.assertEqual(self.send()[0], 403)
        self.assertEqual(len(self.provider.requests), 1)

    def test_redirect_ends_the_run(self):
        """Claude Code would follow a redirect itself, past the guard."""
        self.provider.mode = "redirect"
        status, out = self.send()
        self.assertEqual(status, 502)
        self.assertNotIn("127.0.0.1:9", out.decode())
        self.assertIn("HTTP 307", self.log_lines()[-1]["alarm"])
        self.assertEqual(self.send()[0], 403)
        self.assertEqual(len(self.provider.requests), 1)

    def refused_start(self, text, first='{"key": "x"}', **change):
        p = subprocess.run(self.command(**change), capture_output=True, text=True, timeout=10, input=first + "\n", env=self.env)
        self.assertNotEqual(p.returncode, 0)
        self.assertIn(text, p.stderr)

    def test_refused_starts(self):
        self.refused_start("does not exist", **{"--provider": "nobody"})
        self.refused_start("must be JSON", first="TESTKEY")
        self.refused_start("placeholder", **{"--placeholder": "sk-ant-api03-xxxxxxxxxxxx"})
        self.refused_start("No API key for no-key.invalid", first="{}", **{"--provider": "nokey"})


class TestStrict(GuardCase):
    strict, allowed = True, [["email", "erika@firma.de"], ["IBAN", "DE89370400440532013000"]]

    def talk(self, *messages):
        body = json.dumps({"model": "fake-1", "system": "Mail of the system: noreply@anthropic.com, a@firma.de", "messages": messages}).encode()
        c = http.client.HTTPConnection("127.0.0.1", self.port, timeout=10)
        c.request("POST", "/v1/messages", body=body, headers={"x-api-key": DUMMY})
        status = c.getresponse().status
        c.close()
        return status

    @staticmethod
    def result(text):
        return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "t", "content": [{"type": "text", "text": text}]}]}

    def test_approved_values_pass(self):
        self.assertEqual(self.talk(self.result("Erika@Firma.de, DE89 3704 0044 0532 0130 00, info@example.org")), 200)

    def test_search_with_context_puts_the_file_name_in_front(self):
        self.assertEqual(self.talk(self.result("notes.txt-2-erika@firma.de notes.txt-erika@firma.de 2-erika@firma.de")), 200)
        self.assertEqual(self.talk(self.result("anna-erika@firma.de")), 403)

    def test_other_values_stop(self):
        for kind, text in (("email", "otto@firma.de"), ("IBAN", "GB82 WEST 1234 5698 7654 32"), ("credit card", "4111 1111 1111 1111")):
            with self.subTest(kind=kind):
                self.assertEqual(self.talk(self.result(text)), 403)
                self.assertEqual(self.log_lines()[-1]["alarm"], f"personal data in the content ({kind})")
                self.assertNotIn(text, json.dumps(self.log_lines()))
                self.assertEqual(self.provider.requests, [])
                self.tearDown()
                self.setUp()

    def test_what_the_model_wrote_is_no_leak(self):
        call = {"role": "assistant", "content": [{"type": "tool_use", "id": "t", "name": "Write", "input": {"content": "otto@firma.de"}}]}
        self.assertEqual(self.talk({"role": "user", "content": "Write a test"}, call, self.result("File holds otto@firma.de")), 200)

    def test_numbers_that_are_no_card_pass(self):
        self.assertEqual(self.talk(self.result("4111 1111 1111 1112 and DE00 1234 5678 9012 3456 78")), 200)


class TestBearerProvider(GuardCase):
    auth = "bearer"

    def test_key_goes_as_bearer(self):
        self.assertEqual(self.send()[0], 200)
        self.assertEqual((self.provider.requests[0]["x-api-key"], self.provider.requests[0]["authorization"]), (None, "Bearer " + TESTKEY))


class TestLocalModelWithoutKey(GuardCase):
    auth = "none"

    def test_runs_without_key(self):
        self.assertEqual(self.send()[0], 200)
        self.assertNotIn(DUMMY, json.dumps(self.provider.requests))


class TestWithoutList(GuardCase):
    entries = None

    def test_runs_with_warning(self):
        self.assertEqual(self.send(text="Mr Mustermann writes")[0], 200)
        self.assertIn("Warning: no personal list", self.proc.stderr.readline())

    def test_still_blocks_keys(self):
        self.blocked("secret in the content (Anthropic key)", text="sk-ant-api03-x")


class TestShortEntriesOnly(TestWithoutList):
    entries = "# only comments and short entries\nabc\n"


del GuardCase  # it is a base class, not a test

if __name__ == "__main__":
    unittest.main()
