"""Tests for scan.py. All names, keys and numbers are invented."""
import os, sys, tempfile, time, unittest, zipfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "tools"))
import scan  # noqa: E402

PRIVATE = "-----BEGIN RSA PRIVATE " + "KEY-----\nMIIEpAIBAAKCAQEA" + "a1B2" * 12
SECRETS = {
    "Anthropic key": "sk-ant-" + "api03-a1B2c3", "OpenAI key": "sk-proj-" + "a1B2" * 8, "OpenRouter key": "sk-or-v1-" + "a1b2" * 16,
    "GitHub token": "ghp_" + "a1B2" * 9, "GitLab token": "glpat-" + "a1B2" * 5, "AWS access key": "AKIA" + "ABCD1234EFGH5678",
    "Slack token": "xoxb-" + "1a2b3c4d-" * 3, "Google key": "AIza" + "a1B2c3D" * 5, "Stripe key": "sk_live_" + "a1B2" * 6,
    "Hugging Face token": "hf_" + "a1B2" * 9, "private key": PRIVATE}


def kinds(text, level=None, **more):
    return [f["kind"] for f in scan.find(text, **more) if level in (None, f["level"])]


class TestSecrets(unittest.TestCase):
    def test_clear_secrets(self):
        for kind, value in SECRETS.items():
            with self.subTest(kind=kind):
                self.assertEqual(kinds(f"value: {value} end"), [kind])
                self.assertEqual(scan.clear_secret(f"x {value}"), kind)
                self.assertNotIn(value, str(scan.find(value)))  # the pane never gets the full secret

    def test_private_key_in_a_request(self):
        self.assertEqual(scan.clear_secret(PRIVATE.replace("\n", "\\n")), "private key")

    def test_passwords_and_tokens(self):
        for text in ("password = 'Sommer2026!'", '"api_key": "x1y2z3"', "DB_PASSWORD=hunter22x", "Passwort: Geheim123", "client_secret: 'abc-def-ghi'",
                     "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxIn0.abcDEF", "postgres://admin:s3cr3t@db.firma.de/x",
                     "DB_PASSWORD=Sommerregen", "DB_PASSWORD=Abc12345 # prod", "DB_PASSWORD=P@ss$w0rd1", "password=Tr0ub4dor;", "API_TOKEN=" + "abcd1234efgh5678",
                     "export SECRET='two words here'", "DB_PASS=123456", "  - DB_PASSWORD=Sommerregen", "ENV DB_PASSWORD=Sommerregen",
                     "DB_PASSWORD=P@ss(w0rd1", "DB_PASSWORD=aB3{xK9mQ2", "DB_PASSWORD = Sommerregen", "  DB_PASSWORD: Sommerregen"):
            self.assertEqual(kinds(text, "lock")[:1] != [], True, text)
            self.assertIsNone(scan.clear_secret(text), text)  # the guard does not stop on these

    def test_code_is_no_secret(self):
        for text in ("password = getpass()", "password: string", "api_key = os.environ['KEY']", "api_key: str", "secret = settings.SECRET_1",
                     'password = "your-password"', "PASSWORD=${DB_PASSWORD}", "The password must have 12 characters.", "token = '<token>'",
                     "sk-learn and sk-ant-", "-----BEGIN PRIVATE KEY-----", "AKIAIOSFODNN7" + "EXAMPLE", "https://github.com/a/b@v1", "api_key=api_key",
                     "    password=password,", "    token=user_token", "MAX_TOKEN=4096000", "TOKEN=$(cat x)", "TOKENIZER=abc12345", "PASSWORD=changeme",
                     "PASSWORD_FILE=/run/secrets/x1", "if token==other1:", "DB_PASSWORD=/run/secrets/db",
                     "CSRF_TOKEN=disabled", "COMPASS=northeast", "API_TOKEN = get_token1()", "PASSWORD: The password must have 12 characters.", "TOKEN_KEY = os.environ[X1]"):
            self.assertEqual(kinds(text, "lock"), [], text)


class TestMentions(unittest.TestCase):
    def test_outside_of_the_work_copy(self):
        for text in ("@/etc/hosts", "see @~/x", 'a @"/b c"', "@../x", "@in/../../x", '@"in d/../../x"', "a\u00a0@/etc/x", "a\n@/b",
                     "look 、@/etc/hosts", "\ufeff@/etc/hosts", '@" /path"', '@"\n/path"', '@"a\n/../../x"'):
            self.assertEqual(len(scan.mentions(text)), 1, text)

    def test_harmless(self):
        for text in ("@in.txt", "a@b.de", 'import x from "@/components"', "@dataclass", "mail @anna..", "npm i @types/node"):
            self.assertEqual(scan.mentions(text), [], text)


class TestPersonalData(unittest.TestCase):
    def test_findings(self):
        for kind, texts in {
            "email": ["mail jane.doe@firma.de now"], "IBAN": ["DE89 3704 0044 0532 0130 00", "GB82WEST12345698765432"],
            "credit card": ["4111 1111 1111 1111", "378282246310005"], "phone": ["+49 170 1234567", "030 / 1234567-8", "(0)170-1234567 0170 1234567"],
            "birth date": ["geb. 12.03.1980", "Geburtsdatum: 1980-03-12", "Date of birth: March 12, 1980", "geboren am 3. Mai 1975"],
            "address": ["Musterstr. 7", "Musterstrasse 12, 10115 Berlin", "Gartenweg 3a", "Lange Straße 5", "12 Baker Street", "Am Markt 5, 10115 Berlin"]}.items():
            for text in texts:
                self.assertIn(kind, kinds(text, "ask"), text)

    def test_line_and_value(self):
        f = scan.find("a\nmail x@y.de")
        self.assertEqual([(x["line"], x["value"]) for x in f], [(2, "x@y.de")])

    def test_iban_is_no_phone_and_no_card(self):
        self.assertEqual(kinds("DE89 3704 0044 0532 0130 00"), ["IBAN"])
        self.assertEqual(kinds("4111 1111 1111 1111"), ["credit card"])

    def test_no_false_findings(self):
        for text in ("def f(x):\n    return x + 1\nDate 2026-11-12", "python@3.14", "DE00 1234 5678 9012 3456 78", "4111 1111 1111 1112", "0123456789",
                     "1   127   127", "version 1.2.3.4", "127.0.0.1", "Kosten 1.234.567,89 EUR", "2026-12-29T15:46:47", "id 550e8400-e29b-41d4-a716-446655440000",
                     "The meeting is on 12.03.2026", "@decorator.name", "jane@example.org", "git@github.com:a/b"):
            self.assertEqual(kinds(text), [], text)

    def test_personal_list(self):
        self.assertEqual(kinds("Herr MUELLER kommt", variants={"mueller"}), ["personal list"])

    def test_ip_is_a_hint(self):
        self.assertEqual([(f["kind"], f["level"]) for f in scan.find("host 192.168.178.21")], [("IP address", "hint")])

    def test_strict_values(self):
        self.assertEqual(scan.strict_values("Jane@Firma.DE. DE89 3704 0044 0532 0130 00 noreply@anthropic.com a@example.org 4111-1111-1111-1111"),
                         {("email", "jane@firma.de"), ("IBAN", "DE89370400440532013000"), ("credit card", "4111111111111111")})

    def test_long_lines_are_fast(self):
        for piece in ("a", "1 ", "password ", "a.b@", "-", "A1 ", "geb ", "eyJ", "0-", "A b ", "://a:"):
            t = time.time()
            scan.find(piece * (200000 // len(piece)))
            self.assertLess(time.time() - t, 3, piece)


class TestFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="seceff-scan-test-")
        self.addCleanup(tmp.cleanup)
        self.folder = tmp.name

    def file(self, name, data):
        p = os.path.join(self.folder, name)
        with open(p, "wb") as f:
            f.write(data)
        return p

    def office(self, name, **parts):
        p = os.path.join(self.folder, name)
        with zipfile.ZipFile(p, "w") as z:
            for k, v in parts.items():
                z.writestr(k.replace("__", "/"), v)
        return p

    def levels(self, path, **more):
        r = scan.scan_file(path, **more)
        return r["readable"], [(f["kind"], f["level"]) for f in r["findings"]]

    def test_text_codings(self):
        for coding in ("utf-8", "utf-8-sig", "utf-16", "cp1252"):
            self.assertEqual(self.levels(self.file("a.csv", "Müllér; jane@firma.de".encode(coding)), with_names=False), (True, [("email", "ask")]), coding)

    def test_binary_is_not_checkable(self):
        self.assertEqual(self.levels(self.file("a.png", b"\x89PNG\x00\x01")), (False, [("not checkable", "ask")]))
        self.assertEqual(self.levels(self.file("a.docx", b"PK\x03\x04 damaged")), (False, [("not checkable", "ask")]))

    def test_word_with_a_split_value(self):
        p = self.office("a.docx", word__document="", **{"word__document.xml": "<w:p><w:r><w:t>jane@</w:t></w:r><w:r><w:t>firma.de</w:t></w:r></w:p>",
                                                        "word__comments.xml": "<w:p><w:t>DE89 3704 0044 0532 0130 00</w:t></w:p>"})
        self.assertEqual(self.levels(p, with_names=False), (True, [("email", "ask"), ("IBAN", "ask")]))

    def test_excel(self):
        p = self.office("a.xlsx", **{"xl__sharedStrings.xml": "<sst><si><t>jane@firma.de</t></si><si><t>x</t></si></sst>"})
        self.assertEqual(self.levels(p, with_names=False), (True, [("email", "ask")]))

    def test_pictures_in_word_are_named(self):
        p = self.office("a.docx", **{"word__document.xml": "<w:p>x</w:p>", "word__media__1.png": "x"})
        self.assertEqual(self.levels(p, with_names=False), (True, [("not checked in full", "ask")]))

    def test_value_in_the_file_name(self):
        self.assertEqual(self.levels(self.file("jane@firma.de.txt", b"x"), with_names=False)[1], [("email in the file name", "ask")])
        self.assertEqual(self.levels(self.file("mustermann.txt", b"x"), variants={"mustermann"}, with_names=False)[1],
                         [("personal list in the file name", "lock")])

    @unittest.skipUnless(sys.platform == "darwin", "only macOS")
    def test_pdf(self):
        objects = ["<</Type/Catalog/Pages 2 0 R>>", "<</Type/Pages/Kids[3 0 R]/Count 1>>",
                   "<</Type/Page/Parent 2 0 R/MediaBox[0 0 600 300]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>",
                   "<</Length 52>>stream\nBT /F1 12 Tf 20 200 Td (Mail jane@firma.de) Tj ET    \nendstream", "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>"]
        out, places = "%PDF-1.4\n", []
        for i, o in enumerate(objects, 1):
            places.append(len(out))
            out += f"{i} 0 obj{o}endobj\n"
        start = len(out)
        out += f"xref\n0 6\n0000000000 65535 f \n" + "".join(f"{p:010} 00000 n \n" for p in places) + f"trailer<</Size 6/Root 1 0 R>>\nstartxref\n{start}\n%%EOF"
        self.assertEqual(self.levels(self.file("a.pdf", out.encode()), with_names=False), (True, [("email", "ask")]))
        self.assertEqual(self.levels(self.file("b.pdf", b"%PDF-1.4 damaged")), (False, [("not checkable", "ask")]))

    @unittest.skipUnless(sys.platform == "darwin", "only macOS")
    def test_names_are_hints(self):
        found = scan.names("Gruß 😀\nThe report was written by Sarah Connor in London.\n")
        if not found:
            self.skipTest("this Mac has no data for the recognition of names")
        self.assertEqual(found, [{"line": 2, "kind": "possible name", "value": "Sarah Connor", "level": "hint"}])


if __name__ == "__main__":
    unittest.main()
