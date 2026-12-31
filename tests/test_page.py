"""Tests for page.py: steps in a real Chromium on a local test page. Skipped if the browser is not installed."""
import http.server, os, subprocess, sys, threading, time, unittest, socketserver

TOOLS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools")
sys.path.insert(0, TOOLS)
import web_setup  # noqa: E402

PAGE = b"""<!doctype html><title>t</title><form action="/end">
<input name="q" placeholder="Search"><select name="s"><option value="1">one</option><option value="2">two</option></select>
<input type="checkbox" id="c" name="c"><button>Send</button></form>
<a id="hidden" href="#" style="display:none" onclick="document.body.append('HIDDEN-CLICKED');return false">h</a>
<form method="post" action="/order"><button id="order">Order</button></form>
<form method="post" action="/quick"><button id="covered" style="display:none">Hidden</button><button id="off" disabled>Off</button></form>
<p id="late"></p><script>setTimeout(() => { document.getElementById('late').textContent = 'LATE-TEXT' }, 300)</script>"""


class QuickServer(http.server.ThreadingHTTPServer):
    """Without the reverse name lookup of HTTPServer: on some systems it takes 30 s."""

    def server_bind(self):
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]


class H(http.server.BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    orders = 0

    def do_POST(self):
        H.orders += 1
        self.rfile.read(int(self.headers.get("content-length") or 0))
        time.sleep(2 if self.path == "/quick" else 7)
        self.path = "/end-order"
        self.do_GET()

    def do_GET(self):
        out = b"<body>END " + self.path.encode() if self.path.startswith("/end") else PAGE
        self.send_response(200)
        self.send_header("content-type", "text/html")
        self.end_headers()
        self.wfile.write(out)


@unittest.skipUnless(web_setup.status()["status"] == "ready", "the browser is not installed")
class TestPage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.srv = QuickServer(("127.0.0.1", 0), H)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.srv.server_address[1]}/"

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        cls.srv.server_close()

    def page(self, *steps, rc=0):
        p = subprocess.run([os.path.join(web_setup.VENV, "bin", "python"), os.path.join(TOOLS, "page.py"), self.url, *steps],
                           capture_output=True, text=True, timeout=60)
        self.assertEqual(p.returncode, rc, p.stderr)
        return p.stdout if rc == 0 else p.stderr

    def test_form(self):
        out = self.page("--fill", "input[name=q]=a=b", "--select", "select=2", "--check", "#c", "--click", "text=Send")
        self.assertIn("END /end?q=a%3Db&s=2&c=on", out)

    def test_hidden_element_wait_and_order(self):
        out = self.page("--text", "--wait", "text=LATE-TEXT", "--click", "#hidden", "--scroll", "bottom", "--text")
        first, last = out.split("Text after step 4")
        self.assertNotIn("LATE-TEXT", first)
        self.assertIn("LATE-TEXT", last)
        self.assertIn("HIDDEN-CLICKED", last)

    def test_slow_answer_gets_1_click(self):
        H.orders = 0
        self.assertIn("END /end-order", self.page("--click", "#order", "--wait", "text=END"))
        self.assertEqual(H.orders, 1)

    def test_hidden_button_that_loads_a_new_page(self):
        H.orders = 0
        self.assertIn("END /end-order", self.page("--click", "#covered"))
        self.assertEqual(H.orders, 1)

    def test_disabled_button(self):
        self.assertIn("disabled", self.page("--click", "#off", rc=1))

    def test_slow_page_says_that_the_click_was_sent(self):
        H.orders = 0
        self.assertIn("Do not repeat the click", self.page("--click", "#order", "--timeout", "3", rc=1))
        self.assertEqual(H.orders, 1)

    def test_elements(self):
        out = self.page("--elements")
        self.assertIn('input "Search" -> input[name="q"]', out)
        self.assertIn("-> #c", out)

    def test_errors(self):
        self.assertIn("Failed", self.page("--click", "#missing", "--timeout", "1", rc=1))
        self.assertIn("SEL=VALUE", self.page("--fill", "input", rc=2))


if __name__ == "__main__":
    unittest.main()
