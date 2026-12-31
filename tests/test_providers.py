"""Tests for providers.py. A test server on 127.0.0.1 replaces the provider. 2 small scripts replace the keychain and the dialog."""
import http.server, json, os, stat, subprocess, sys, tempfile, threading, unittest

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, TOOLS)
import providers  # noqa: E402

KEY = "TESTKEY-" + "1234567890"
SECURITY = r'''#!{python}
import json, os, shlex, sys
store = os.environ["FAKE_KEYCHAIN"]
data = json.load(open(store)) if os.path.exists(store) else {{}}
args = sys.argv[1:]
open(store + ".argv", "a").write(" ".join(args) + "\n")
if args == ["-i"]:
    args = shlex.split(sys.stdin.read())
name = args[args.index("-s") + 1]
if args[0].startswith("add"):
    data[name] = bytes.fromhex(args[args.index("-X") + 1]).decode()
elif name not in data:
    sys.exit(44)
elif args[0].startswith("delete"):
    del data[name]
elif "-w" in args:
    print(data[name])
json.dump(data, open(store, "w"))
'''


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="seceff-providers-test-")
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name
        self.keys = os.path.join(self.folder, "keys.json")
        self.script("security", SECURITY.format(python=sys.executable))
        self.dialog("K" + KEY)
        self.env = {**os.environ, "SECEFF_WORKER_CONFIG": os.path.join(self.folder, "config"), "FAKE_KEYCHAIN": self.keys,
                    "PATH": self.folder + ":" + os.environ["PATH"]}

    def script(self, name, text):
        p = os.path.join(self.folder, name)
        with open(p, "w", encoding="utf-8") as f:
            f.write(text)
        os.chmod(p, stat.S_IRWXU)

    def dialog(self, answer):
        self.script("osascript", f"#!/bin/sh\ncat <<'END'\n{answer}\nEND\n")

    def call(self, *args, data=None):
        p = subprocess.run([sys.executable, os.path.join(TOOLS, "providers.py"), *args], capture_output=True, text=True, env=self.env,
                           input=json.dumps(data) if data is not None else "")
        self.assertTrue(p.stdout, p.stderr)
        self.assertNotIn(KEY, p.stdout)
        return json.loads(p.stdout)

    def add(self, **more):
        return self.call("save", data={"label": "My Model", "url": "https://api.firm.test/v1", "models": "m-1, m-2", "context": "128000", "effort": "", **more})


class TestStore(Case):
    def test_no_provider_at_the_start(self):
        d = self.call("list")
        self.assertEqual(d["providers"], {})
        self.assertEqual(list(d["presets"]), ["kimi", "abliteration", "deepseek", "glm", "openrouter", "ollama"])

    def test_each_preset_can_be_saved(self):
        for name, p in providers.presets().items():
            r = self.call("save", data={**p, "models": p["models"] or ["some/model:1"]})
            self.assertEqual(r.get("ok"), True, (name, r))
        saved = self.call("list")["providers"]
        self.assertEqual({k: v["key"] for k, v in saved.items()},
                         {"kimi": "missing", "abliteration": "missing", "deepseek": "missing", "glm-z-ai": "missing",
                          "openrouter": "missing", "ollama-on-this-mac": "not needed"})
        self.assertEqual(saved["abliteration"]["details"]["abliterated-model"]["context"], 262144)

    def test_add_change_remove(self):
        self.assertEqual(self.add()["id"], "my-model")
        self.assertEqual(self.add()["id"], "my-model-2")
        p = self.call("list")["providers"]["my-model"]
        self.assertEqual((p["url"], p["models"], p["context"], p["host"]), ("https://api.firm.test", ["m-1", "m-2"], 128000, "api.firm.test"))
        self.add(id="my-model", models="m-3", effort="max, low")
        p = self.call("list")["providers"]["my-model"]
        self.assertEqual((p["models"], p["effort"], p["default"]), (["m-3"], ["low", "max"], "max"))
        self.assertEqual(self.call("remove", "my-model"), {"ok": True})
        self.assertEqual(list(self.call("list")["providers"]), ["my-model-2"])
        self.assertIn("error", self.call("remove", "my-model"))

    def test_other_path_on_the_same_host_keeps_the_key_header(self):
        self.add(auth="bearer")
        self.add(id="my-model", url="https://api.firm.test/v2/anthropic")
        self.assertEqual(self.call("list")["providers"]["my-model"]["auth"], "bearer")
        self.add(id="my-model", url="https://other.firm.test")
        self.assertEqual(self.call("list")["providers"]["my-model"]["auth"], "x-api-key")

    def test_refused_input(self):
        for change, text in (({"url": "http://api.firm.test"}, "https"), ({"url": "ftp://x"}, "https"), ({"url": "https://a:b@firm.test"}, "no login"),
                             ({"url": "https://firm.test/?a=1"}, "no login"), ({"url": "https://firm.test\\@evil.test"}, "backslash"), ({"url": ""}, "https"),
                             ({"url": "https://firm.test:x"}, "https"), ({"models": ""}, "model name"), ({"models": "a b"}, "no model name"),
                             ({"label": ""}, "name"), ({"context": "x"}, "number"), ({"context": "5"}, "between"), ({"effort": "huge"}, "Effort"),
                             ({"id": "nobody"}, "does not exist")):
            self.assertIn(text, self.add(**change).get("error", ""), change)
        self.assertEqual(self.call("list")["providers"], {})

    def test_address_forms(self):
        for given, stored in (("https://X.test/v1/messages", "https://x.test"), ("https://x.test/anthropic/", "https://x.test/anthropic"),
                              ("https://x.test/api/v1/", "https://x.test/api"), ("http://localhost:11434", "http://localhost:11434"),
                              ("http://[::1]:8080/v1", "http://[::1]:8080")):
            self.assertEqual(providers.clean_url(given), stored)

    def test_empty_context_gets_the_standard(self):
        for empty in ("", None):
            self.assertTrue(self.add(context=empty)["ok"])
        self.assertEqual({p["context"] for p in self.call("list")["providers"].values()}, {200000})

    def test_remote_provider_always_needs_a_key(self):
        self.add(auth="none")
        self.assertEqual(self.call("list")["providers"]["my-model"]["auth"], "x-api-key")

    def test_damaged_entry_does_not_lock_the_others(self):
        self.add()
        path = os.path.join(self.env["SECEFF_WORKER_CONFIG"], "providers.json")
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
        with open(path, "w", encoding="utf-8") as f:
            json.dump({**data, "bad": {"url": 5}, "evil": {"label": "x", "url": "http://evil.test", "models": ["m"]}}, f)
        self.assertEqual(list(self.call("list")["providers"]), ["my-model"])


class TestKey(Case):
    def test_key_goes_into_the_keychain_only(self):
        self.add()
        self.assertEqual(self.call("key", "my-model"), {"ok": True})
        with open(self.keys, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {"seceff-worker-my-model@api.firm.test": KEY})
        with open(self.keys + ".argv", encoding="utf-8") as f:
            argv = f.read()
        self.assertNotIn(KEY, argv)
        self.assertNotIn(KEY.encode().hex(), argv)
        self.assertEqual(self.call("list")["providers"]["my-model"]["key"], "stored")

    def test_other_host_does_not_get_the_key(self):
        self.add()
        self.call("key", "my-model")
        self.assertTrue(self.add(id="my-model", url="https://evil.test")["host_changed"])
        self.assertEqual(self.call("list")["providers"]["my-model"]["key"], "missing")
        self.assertIn("No API key for evil.test", self.call("test", "my-model")["error"])

    def test_changed_file_does_not_get_the_key(self):
        """Somebody changes the address in the file and not in the pane."""
        self.add()
        self.call("key", "my-model")
        path = os.path.join(self.env["SECEFF_WORKER_CONFIG"], "providers.json")
        with open(path, encoding="utf-8") as f:
            text = f.read()
        with open(path, "w", encoding="utf-8") as f:
            f.write(text.replace("api.firm.test", "evil.test"))
        self.assertEqual(self.call("list")["providers"]["my-model"]["key"], "missing")

    def test_cancel_and_wrong_input(self):
        self.add()
        self.dialog("C")
        self.assertEqual(self.call("key", "my-model"), {"ok": False, "cancelled": True})
        for wrong in ("K", "Kshort", "Kwith a space in it", 'K"; delete-keychain'):
            self.dialog(wrong)
            self.assertIn("no API key", self.call("key", "my-model")["error"])
        self.assertFalse(os.path.exists(self.keys) and json.load(open(self.keys)))

    def test_local_server_with_a_key(self):
        self.add(url="http://127.0.0.1:4000")
        self.assertEqual(self.call("list")["providers"]["my-model"]["key"], "not needed")
        self.call("key", "my-model")
        p = self.call("list")["providers"]["my-model"]
        self.assertEqual((p["auth"], p["key"]), ("x-api-key", "stored"))

    def test_remove_deletes_the_key(self):
        self.add()
        self.call("key", "my-model")
        self.call("remove", "my-model")
        with open(self.keys, encoding="utf-8") as f:
            self.assertEqual(json.load(f), {})


class TestConnection(Case):
    def setUp(self):
        super().setUp()
        self.seen, self.lists, self.plan = [], [], {}
        me = self

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                auth = "bearer" if self.headers.get("authorization") else "x-api-key" if self.headers.get("x-api-key") else "none"
                version = bool(self.headers.get("anthropic-version"))
                me.lists.append((self.path, auth, version))
                status, out = me.plan.get("list", lambda *a: (404, {}))(self.path, version)
                raw = out if isinstance(out, bytes) else json.dumps(out).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("location", me.url + "/v1/models")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["content-length"])))
                auth = "bearer" if self.headers.get("authorization") else "x-api-key" if self.headers.get("x-api-key") else "none"
                me.seen.append((self.path, auth, "thinking" in body))
                status, out = me.plan.get("answer", lambda *a: (200, {"content": [{"type": "text", "text": "15"}]}))(auth, body)
                raw = json.dumps(out).encode()
                self.send_response(status)
                if status == 302:
                    self.send_header("location", me.plan["location"])
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        srv = http.server.HTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (srv.shutdown(), srv.server_close()))
        self.url = f"http://127.0.0.1:{srv.server_address[1]}"
        self.add(url=self.url, auth="x-api-key", effort="low,max")
        self.call("key", "my-model")

    def test_ok(self):
        r = self.call("test", "my-model")
        self.assertEqual((r["ok"], r["requests"], r["text"]), (True, 2, "Connection works."))
        self.assertEqual(self.seen, [("/v1/messages", "x-api-key", False), ("/v1/messages", "x-api-key", True)])

    def test_finds_bearer_and_remembers_it(self):
        self.plan["answer"] = lambda auth, body: (200, {"content": []}) if auth == "bearer" else (401, {"error": "no"})
        r = self.call("test", "my-model")
        self.assertEqual((r["ok"], r["requests"]), (True, 3))
        self.assertEqual(self.call("list")["providers"]["my-model"]["auth"], "bearer")
        self.add(id="my-model", url=self.url)  # a later change keeps it
        self.assertEqual(self.call("list")["providers"]["my-model"]["auth"], "bearer")

    def test_errors_in_plain_words(self):
        for status, text in ((401, "refused the key"), (404, "not found"), (429, "no credit"), (500, "HTTP 500")):
            self.plan["answer"] = lambda auth, body, s=status: (s, {"error": "bad " + KEY})  # the answer repeats the key
            r = self.call("test", "my-model")
            self.assertFalse(r["ok"])
            self.assertIn(text, r["text"])

    def test_other_interface(self):
        self.plan["answer"] = lambda auth, body: (200, {"choices": []})
        self.assertIn("Anthropic Messages API", self.call("test", "my-model")["text"])

    def test_form_of_claude_code_fails(self):
        self.plan["answer"] = lambda auth, body: (400, {"error": "thinking"}) if "thinking" in body else (200, {"content": []})
        self.assertIn("form of Claude Code does not", self.call("test", "my-model")["text"])

    def test_no_redirect(self):
        self.plan.update(answer=lambda auth, body: (302, {}), location=self.url + "/other")
        self.assertFalse(self.call("test", "my-model")["ok"])
        self.assertEqual(len(self.seen), 1)

    # --- new models ---

    def models(self, *entries):
        self.plan["list"] = lambda path, version: (200, {"data": list(entries)}) if path.startswith("/v1/models") else (404, {})

    def names(self):
        return [m["id"] for m in self.call("models", "my-model")["models"]]

    def test_list_the_newest_first_without_own_and_without_pictures(self):
        self.models({"id": "m-1", "created": 9}, {"id": "old", "created": 1}, {"id": "arlen-1", "created": 5, "context_length": 1048576},
                    {"id": "painter", "output_modalities": ["image"]}, {"id": "bad name [1m]"},
                    {"id": "voice", "architecture": {"output_modalities": ["audio"]}})
        self.assertEqual(self.call("models", "my-model")["models"], [{"id": "arlen-1", "context": 1048576}, {"id": "old", "context": 0}])
        self.assertEqual(self.lists, [("/v1/models", "x-api-key", False)])
        self.assertEqual(self.seen, [])  # no paid request

    def test_the_user_has_all_models(self):
        self.models({"id": "m-2"}, {"id": "m-1"})
        self.assertEqual(self.names(), [])

    def test_long_list_is_complete(self):
        self.models(*({"id": f"x-{n}", "created": n} for n in range(491)))
        self.assertEqual((len(self.names()), self.names()[0]), (491, "x-490"))

    def test_list_beside_the_anthropic_interface(self):
        self.add(id="my-model", url=self.url + "/anthropic")
        self.models({"id": "k-9"})
        self.assertEqual(self.names(), ["k-9"])
        self.assertEqual([x[0] for x in self.lists], ["/anthropic/v1/models", "/v1/models"])

    def test_list_that_needs_the_version_header(self):
        self.plan["list"] = lambda path, version: (200, {"data": [{"id": "c-1", "max_input_tokens": 200000}]}) if version else (400, {})
        self.assertEqual(self.call("models", "my-model")["models"], [{"id": "c-1", "context": 200000}])

    def test_no_readable_list(self):
        for answer in ((404, {}), (200, b"<html>"), (200, []), (200, {"data": None}), (200, {"data": ["x"]}), (200, {"data": []}),
                       (200, {"code": 1001, "success": False}), (302, {})):
            self.plan["list"] = lambda path, version, a=answer: a
            self.assertIn("no list", self.call("models", "my-model")["error"], answer)

    def test_list_with_a_wrong_or_missing_key(self):
        self.plan["list"] = lambda path, version: (401, {"error": KEY})
        self.assertIn("refused the key (HTTP 401)", self.call("models", "my-model")["error"])
        self.assertEqual({x[1] for x in self.lists}, {"x-api-key", "bearer"})
        os.remove(self.keys)
        self.lists.clear()
        self.assertIn("Press “Enter key”", self.call("models", "my-model")["error"])
        self.assertEqual(self.lists, [])

    def test_the_connection_test_reads_no_list(self):
        self.call("test", "my-model")
        self.assertEqual(self.lists, [])

    def test_add_stores_a_model_that_works(self):
        used = []
        self.plan["answer"] = lambda auth, body: used.append(body["model"]) or (200, {"content": []})
        r = self.call("add", "my-model", "arlen-1", "1048576")
        self.assertEqual((r["ok"], r["requests"]), (True, 2))
        self.assertEqual(used, ["arlen-1", "arlen-1"])
        p = self.call("list")["providers"]["my-model"]
        self.assertEqual(p["models"], ["m-1", "m-2", "arlen-1"])
        self.assertEqual(p["details"], {"arlen-1": {"context": 1048576, "effort": ["low", "max"], "default": "max"}})
        self.assertIn("already", self.call("add", "my-model", "arlen-1")["text"])

    def test_add_does_not_store_a_model_that_fails(self):
        self.plan["answer"] = lambda auth, body: (404, {"error": "no such model"})
        r = self.call("add", "my-model", "arlen-1")
        self.assertFalse(r["ok"])
        self.assertIn("arlen-1 was not added", r["text"])
        self.assertEqual(self.call("list")["providers"]["my-model"]["models"], ["m-1", "m-2"])

    def test_add_with_a_senseless_context_or_name(self):
        self.assertEqual(self.call("add", "my-model", "tiny", "12")["ok"], True)
        self.assertEqual(self.call("list")["providers"]["my-model"]["details"]["tiny"]["context"], 128000)
        self.assertIn("no model name", self.call("add", "my-model", "a b")["error"])
        self.assertIn("no model name", self.call("add", "my-model")["error"])

    def test_limits_of_a_preset_go_first(self):
        old = providers.test, providers.load, providers.store
        self.addCleanup(lambda: [setattr(providers, k, f) for k, f in zip(("test", "load", "store"), old)])
        mine = providers.check({**providers.presets()["abliteration"], "models": ["abliterated-model"]})
        saved = {}
        providers.test = lambda *a: {"ok": True, "text": ""}
        providers.load, providers.store = lambda: {"abliteration": mine}, saved.update
        providers.add("abliteration", mine, "arlen-1", "9999")
        self.assertEqual(saved["abliteration"]["models"], ["abliterated-model", "arlen-1"])
        self.assertEqual(saved["abliteration"]["details"]["arlen-1"], {"context": 1048576, "effort": ["low", "high", "max"], "default": "high"})


del Case  # it is a base class, not a test

if __name__ == "__main__":
    unittest.main()
