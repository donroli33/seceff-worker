"""Scan: finds secrets and personal data in files and texts. It runs on this Mac and sends nothing.

3 levels:
  lock  API keys, tokens, private keys, passwords, entries of the personal list. The file cannot go to a worker.
  ask   email, IBAN, credit card, phone, birth date, address, not checkable. The file is off until the user switches it on.
  hint  possible names and IP addresses. The pane only shows them.

Readable: each text in UTF-8, PDF with text, DOCX and XLSX. All others are "not checkable".
"""
import html, os, re, subprocess, sys, tempfile, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import textmatch  # noqa: E402

B = r"(?<![A-Za-z0-9_-])"  # start of a token
E = r"(?![A-Za-z0-9_-])"  # end of a token
# Clear patterns. The guard also stops a run on each of them.
CLEAR = {
    "Anthropic key": r"sk-ant-[\w-]{6,300}",
    "OpenAI key": B + r"sk-(?:proj|svcacct|admin)-[\w-]{20,300}|" + B + r"sk-[A-Za-z0-9]{32,64}" + E,
    "OpenRouter key": B + r"sk-or-v1-[0-9a-f]{40,80}" + E,
    "GitHub token": B + r"gh[pousr]_[A-Za-z0-9]{36,255}" + E + "|" + B + r"github_pat_\w{40,255}",
    "GitLab token": B + r"glpat-[\w-]{20,100}",
    "AWS access key": r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])",
    "Slack token": B + r"xox[abeoprs]-[A-Za-z0-9-]{15,300}",
    "Google key": B + r"AIza[\w-]{35}" + E,
    "Stripe key": B + r"[rs]k_live_[A-Za-z0-9]{16,200}",
    "Hugging Face token": B + r"hf_[A-Za-z0-9]{30,60}" + E,
    # In a request, a line break stands as \n
    "private key": r"-----BEGIN [A-Z ]{0,30}PRIVATE KEY-----(?:\\[nr]|\s){0,4}(?:[\w-]{1,40}: [^\n\\]{1,100}(?:\\[nr]|\s){1,4}){0,3}[A-Za-z0-9+/=]{40}",
}
CLEAR = {k: re.compile(v) for k, v in CLEAR.items()}
# These need the context of a file, so the guard does not use them
SECRET = {
    "token (JWT)": re.compile(B + r"eyJ[\w-]{10,2000}\.eyJ[\w-]{2,4000}\.[\w-]{5,1000}"),
    "password or key": re.compile(
        r"""(?i)(?:pass(?:word|wort|wd|phrase)|kennwort|secret|api[_-]?key|access[_-]?key|auth[_-]?token|access[_-]?token|client[_-]?secret)["']?\s{0,5}(?:=|:)\s{0,5}(?:"([^"\s]{6,200})"|'([^'\s]{6,200})'|([^\s"'(){}\[\],;<>$]{6,200})\s*$)"""),
    # A line of an .env file, a shell script, a Dockerfile or a compose file
    "password or token": re.compile(
        r"""(?i)^\s*(?:(?:-|export|set|ENV|ARG)\s+)?["']?((?:[\w.-]*[_.-])?pass(?:_(?:prod|dev|test|staging|\d+))?|[\w.-]*(?:pass(?:word|wort|wd|phrase)|pwd|kennwort|secret|token|api_?key|access_?key|private_?key)(?:_(?:prod|dev|test|staging|\d+))?)(\s*=(?!=)\s*|:\s+)(\S.*)$"""),
    "login in an address": re.compile(r"\b[a-z][a-z0-9+.-]{1,20}://[^\s:/@]{1,60}:([^\s:/@]{3,100})@"),
}
PLACEHOLDER = re.compile(r"(?i)^(?:x{3,}|\*{3,}|\.{3,}|<.*>|\$.*|\{.*|%.*|your[_ -].*|example.*|changeme|placeholder|none|null|true|false|disabled|enabled|undefined|string|required|optional|"
                         r"(?:os|process|env|self|config|settings|options|args|this|request|req|data)\..*|[a-z_]+\(.*)$")
MONTH = r"(?:Jan|Feb|M[aä]r|Apr|Ma[iy]|Jun|Jul|Aug|Sep|Okt|Oct|Nov|De[cz])[a-zä]{0,6}\.?"
DATE = rf"(?:\d{{1,2}}[./-]\s?\d{{1,2}}[./-]\s?(?:19|20)\d\d|(?:19|20)\d\d-\d\d-\d\d|\d{{1,2}}\.? {MONTH} (?:19|20)\d\d|{MONTH} \d{{1,2}},? (?:19|20)\d\d)"
PERSONAL = {
    "email": re.compile(r"[\w.+-]{1,64}@(?:[\w-]{1,63}\.){1,6}[A-Za-z]{2,24}(?![\w@])"),
    "IBAN": re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?\b"),
    "credit card": re.compile(r"(?<![\w.-])[3-6]\d{3}[ -]?\d{4}[ -]?\d{4}[ -]?\d{1,4}(?![\w-])|(?<![\w.-])3[47]\d{2}[ -]?\d{6}[ -]?\d{5}(?![\w-])"),
    "birth date": re.compile(rf"(?i)\b(?:geb(?:oren)?\.?(?: am)?|geburtsdatum|geburtstag|born(?: on)?|date of birth|birth ?date|birthday|dob)\s{{0,3}}[:=]?\s{{0,3}}{DATE}"),
    "address": re.compile(
        r"\b[A-ZÄÖÜ][\wäöüß.-]{1,40}(?:str(?:aße|asse|\.)|[Ss]traße|[Ss]trasse|weg|platz|allee|gasse|ring|ufer|damm) ?\d{1,4} ?[a-z]?\b"
        r"|\b[A-ZÄÖÜ][\wäöüß.-]{1,40} (?:Straße|Strasse|Str\.|Weg|Platz|Allee|Gasse|Ring|Ufer|Damm) \d{1,4} ?[a-z]?\b"
        r"|\b(?:Am|An der|Im|In der|Auf dem|Zum|Zur) [A-ZÄÖÜ][\wäöüß-]{2,30} \d{1,4} ?[a-z]?,? +\d{5}\b"
        r"|\b\d{1,5} (?:[A-Z][\w'-]{1,25} ){1,3}(?:Street|St|Road|Rd|Avenue|Ave|Lane|Ln|Drive|Dr|Boulevard|Blvd|Court|Ct|Square|Sq)\b"),
    "phone": re.compile(r"(?<![\w.-])(?:\+\d|\(?0)(?:[ /()-]{0,3}\d){7,14}(?!\w|\.\d|-\w)|(?<![\w.-])(?:1[ -])?\(?[2-9]\d\d\)?[ -]\d{3}-\d{4}(?![\w-])"),
}
IP = re.compile(r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?![\w.]|/\d)")
HARMLESS_IP = re.compile(r"^(?:127\.|0\.|255\.|1\.1\.1\.1$|8\.8\.[48]\.[48]$)")
# Addresses for examples (RFC 2606) and the address that Claude Code names in its own instructions
HARMLESS_MAIL = re.compile(r"(?i)@(?:[\w.-]+\.)?(?:example\.(?:com|org|net)|example|invalid|test|localhost)$|@anthropic\.com$|^git@")
PROSE = {".md", ".txt", ".csv", ".tsv", ".pdf", ".docx", ".xlsx", ".html", ".htm", ".eml", ".rtf", ".log", ".json", ""}
NAME_CHARS = 60_000  # the search for names reads at most this part of a text
MAX_BYTES = 30_000_000


def iban_ok(value):
    s = re.sub(r"\s", "", value).upper()
    return 15 <= len(s) <= 34 and int("".join(str(int(c, 36)) for c in s[4:] + s[:4])) % 97 == 1


def card_ok(value):
    d = [int(c) for c in value if c.isdigit()]
    return 13 <= len(d) <= 16 and len(set(d)) > 1 and sum(x if i % 2 == 0 else sum(divmod(2 * x, 10)) for i, x in enumerate(reversed(d))) % 10 == 0


def hide(value):
    """A secret never goes to the pane in full."""
    return value[:8] + "…" if len(value) > 12 else value[:3] + "…"


def clear_secret(text):
    """Kind of the first clear secret, or None. The guard calls this for each request."""
    for kind, pattern in CLEAR.items():
        for m in pattern.finditer(text):
            if not m.group(0).endswith("EXAMPLE"):  # key in the AWS documentation
                return kind
    return None


def strict_values(text):
    """Email, IBAN and credit card in 1 form each, for the comparison in the guard."""
    out = {("email", m.group(0).lower().rstrip(".")) for m in PERSONAL["email"].finditer(text) if not HARMLESS_MAIL.search(m.group(0).rstrip("."))}
    for kind, ok in (("IBAN", iban_ok), ("credit card", card_ok)):
        out |= {(kind, re.sub(r"[\s-]", "", m.group(0)).upper()) for m in PERSONAL[kind].finditer(text) if ok(m.group(0))}
    return out


def find(text, variants=()):
    """Each finding with line, kind, value and level. Only the pane on this Mac shows it."""
    out = []

    def add(no, kind, value, level):
        out.append({"line": no, "kind": kind, "value": value.strip()[:120], "level": level})

    keys = PERSONAL["phone"], PERSONAL["IBAN"], PERSONAL["credit card"]
    m = CLEAR["private key"].search(text)
    if m:
        add(text.count("\n", 0, m.start()) + 1, "private key", "-----BEGIN…", "lock")
    for no, line in enumerate(text.splitlines(), 1):
        rest = line
        for kind, pattern in CLEAR.items():
            for m in pattern.finditer(line) if kind != "private key" else ():
                if not m.group(0).endswith("EXAMPLE"):
                    add(no, kind, hide(line[m.start():m.start() + 60].split()[0]), "lock")
                    rest = rest.replace(m.group(0), " ")
        for kind, pattern in SECRET.items():
            for m in pattern.finditer(rest):
                if kind == "password or token":
                    value = env_secret(*m.groups())
                    if value and not any(f["line"] == no and f["level"] == "lock" for f in out):
                        add(no, kind, hide(value), "lock")
                    continue
                value = next((g for g in m.groups() if g), m.group(0)) if m.groups() else m.group(0)
                if kind == "token (JWT)" or not PLACEHOLDER.match(value) and (kind != "password or key" or likely_secret(value, m.group(3))):
                    add(no, kind, hide(value), "lock")
        for kind, pattern in PERSONAL.items():
            for m in pattern.finditer(rest):
                value = m.group(0)
                if kind == "email" and HARMLESS_MAIL.search(value):
                    continue
                if kind == "IBAN" and not iban_ok(value) or kind == "credit card" and not card_ok(value):
                    continue
                if kind == "phone" and ("0123456789" in value or "  " in value):
                    continue
                add(no, kind, value, "ask")
            if pattern in keys:  # the digits of an IBAN or a card are no phone number
                ok = {"IBAN": iban_ok, "credit card": card_ok}.get(kind)
                if ok:
                    rest = pattern.sub(lambda m: " " if ok(m.group(0)) else m.group(0), rest)
        forms = textmatch.forms(line) if variants else ()
        hits = sorted(v for v in variants if any(v in f for f in forms))
        if hits:
            add(no, "personal list", hits[0], "lock")
        for m in IP.finditer(line):
            if not HARMLESS_IP.match(m.group(0)) and "version" not in line.lower():
                add(no, "IP address", m.group(0), "hint")
    return out


def likely_secret(value, bare):
    """A value without quotes is often code or prose. It counts only with a digit and a letter."""
    if bare:
        return bool(re.search(r"\d", value) and re.search(r"[A-Za-z]", value))
    return True


def env_secret(name, sep, value):
    """The secret in a line NAME=value, or None. A comment at the end does not count."""
    upper = name == name.upper()
    if sep != "=" and not upper:
        return None  # code and prose. The pattern "password or key" covers the clear forms
    quoted = re.match(r"""(["'])(.*?)\1""", value)
    value = quoted.group(2) if quoted else re.split(r"\s+#", value)[0].rstrip().rstrip(";\"'")
    if len(value) < 6 or PLACEHOLDER.match(value) or re.match(r"\.{0,2}/(?:[\w.-]+/)+[\w.-]*$|https?://", value):
        return None  # too short, an example, a path or an address
    if not quoted and (value.endswith(",") or re.search(r"\s", value) or re.match(r"(?:[A-Za-z_][\w.]*)?[(\[]|\{" if upper else r".*[(\[{]", value)):
        return None  # code
    password = re.search(r"(?i)pass|pwd|kennwort|secret", name)
    if not (upper and password or quoted and password or password and value.isdigit()) and not likely_secret(value, True):
        return None  # password=user_password, CSRF_TOKEN=disabled
    return value


# Claude Code itself puts the content of a file with @ into the request, before any check. Inside the work copy that is fine.
# It takes an @ after white space and after some characters outside of ASCII, so each of these counts here.
MENTION = re.compile(r"""(?<![!-~])@(?:"[\s\ufeff]*(?:[~/]|(?:[^"]*/)?\.\.(?:/|\s*"))[^"]*"?|(?:[~/]|(?:\S*/)?\.\.(?:/|\s|$))\S*)""")


def mentions(text):
    """Files that a task names with @ and that are outside of the work copy."""
    return [{"line": text.count("\n", 0, m.start()) + 1, "kind": "file with @", "value": m.group(0)[:120], "level": "lock"} for m in MENTION.finditer(text)]


# --- names ---

NAMES_JS = r"""
ObjC.import('NaturalLanguage'); ObjC.import('Foundation');
function run(a){
  const s=$.NSString.stringWithContentsOfFileEncodingError(a[0],4,null);
  const t=$.NLTagger.alloc.initWithTagSchemes($([$.NLTagSchemeNameType])); t.string=s;
  const k=$.NLTokenizer.alloc.initWithUnit(0); k.string=s;
  const v=k.tokensForRange($.NSMakeRange(0,s.length)); const out=[];
  for(let i=0;i<v.count;i++){const g=v.objectAtIndex(i).rangeValue;
    if(ObjC.unwrap(t.tagAtIndexUnitSchemeTokenRange(g.location,0,$.NLTagSchemeNameType,null))==='PersonalName') out.push(g.location+' '+g.length)}
  return out.join('\n')}
"""


def names(text):
    """Possible names of persons, with the recognition that macOS brings along. Only 2 or more words side by side count."""
    if sys.platform != "darwin" or not text.strip():
        return []
    part = text[:NAME_CHARS]
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", suffix=".txt", delete=False) as f:
        f.write(part)
    try:
        p = subprocess.run(["osascript", "-l", "JavaScript", "-e", NAMES_JS, f.name], capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired):
        return []
    finally:
        os.unlink(f.name)
    raw, spans = part.encode("utf-16-le"), []  # macOS counts in UTF-16 units
    cut = lambda a, b: raw[2 * a:2 * b].decode("utf-16-le", "replace")
    for z in p.stdout.splitlines():
        if not z.strip():
            continue
        a, n = map(int, z.split())
        if spans and re.fullmatch(r"[ .-]{1,2}", cut(spans[-1][1], a) or "x"):
            spans[-1] = (spans[-1][0], a + n, spans[-1][2] + 1)
        else:
            spans.append((a, a + n, 1))
    out, seen = [], set()
    for a, b, words in spans:
        value = cut(a, b)
        if words > 1 and value not in seen and not re.search(r"\d", value):
            seen.add(value)
            out.append({"line": cut(0, a).count("\n") + 1, "kind": "possible name", "value": value[:120], "level": "hint"})
    return out


# --- files ---

PDF_JS = ("ObjC.import('PDFKit'); function run(a){const d=$.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0]));"
          "if(d.isNil()||d.isLocked) return ''; let empty=0; for(let i=0;i<d.pageCount;i++){const s=ObjC.unwrap(d.pageAtIndex(i).string);"
          "if(!s||!s.trim()) empty++} return empty+'\\n'+(ObjC.unwrap(d.string)||'')}")


class NotCheckable(ValueError):
    pass


def xml_text(raw, end):
    """Text of an Office XML part. `end` names the elements that end a line."""
    s = raw.decode("utf-8", "replace")
    s = re.sub(rf"</(?:{end})>|<w:br\b[^>]*>", "\n", s)
    s = re.sub(r"<w:tab\b[^>]*>|</(?:c|w:tc)>", " ", s)
    return html.unescape(re.sub(r"<[^>]*>", "", s))


def office_text(path):
    try:
        with zipfile.ZipFile(path) as z:
            infos = [i for i in z.infolist() if re.search(r"\.(xml|rels)$", i.filename)]
            if sum(i.file_size for i in infos) > 4 * MAX_BYTES:
                raise NotCheckable("too large")
            if any(re.search(r"/(media|embeddings)/", i.filename) for i in z.infolist()):
                picture = True
            else:
                picture = False
            parts = []
            for i in infos:
                raw = z.read(i)
                parts.append(xml_text(raw, "w:p|row|si|a:p|t") if i.filename.endswith(".xml") else
                             "\n".join(re.findall(r'Target="(mailto:[^"]+)"', raw.decode("utf-8", "replace"))))
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as e:
        raise NotCheckable(f"damaged or locked file ({type(e).__name__})")
    return "\n".join(x for x in parts if x.strip()), "holds pictures or embedded files, they are not checked" if picture else ""


def pdf_text(path):
    try:
        p = subprocess.run(["osascript", "-l", "JavaScript", "-e", PDF_JS, path], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        raise NotCheckable("PDF is not readable")
    empty, _, text = p.stdout.partition("\n")
    if p.returncode or not text.strip():
        raise NotCheckable("PDF without text, for example a scan, or locked")
    return text, f"{empty} pages without text, they are not checked" if empty.isdigit() and int(empty) else ""


def read_text(path):
    """Returns (text, note). Raises NotCheckable or OSError."""
    ext = os.path.splitext(path)[1].lower()
    if os.path.getsize(path) > MAX_BYTES:
        raise NotCheckable("larger than 30 MB")
    with open(path, "rb") as f:
        raw = f.read()
    if raw.startswith(b"%PDF"):
        return pdf_text(path)
    if ext in (".docx", ".xlsx", ".pptx", ".docm", ".xlsm") and raw.startswith(b"PK"):
        return office_text(path)
    for mark, coding in ((b"\xff\xfe", "utf-16"), (b"\xfe\xff", "utf-16")):
        if raw.startswith(mark):
            return raw.decode(coding, "replace"), ""
    if b"\x00" in raw:
        raise NotCheckable("binary file")
    try:
        return raw.decode("utf-8-sig"), ""
    except UnicodeDecodeError:
        text = raw.decode("cp1252", "replace")
        if sum(c < " " and c not in "\t\r\n\f" for c in text) > len(text) / 100:
            raise NotCheckable("binary file")
        return text, ""


def is_document(path):
    """A document whose text the worker cannot read without a script."""
    return os.path.splitext(path)[1].lower() in (".pdf", ".docx", ".xlsx", ".pptx", ".docm", ".xlsm")


def scan_file(path, variants=(), with_names=True):
    """1 result for the pane: {readable, findings}. The name of the file counts too."""
    findings = [{**f, "line": 0, "kind": f"{f['kind']} in the file name"} for f in find(os.path.basename(path), variants) if f["level"] != "hint"]
    try:
        text, note = read_text(path)
    except NotCheckable as e:
        return {"readable": False, "findings": findings + [{"line": 0, "kind": "not checkable", "value": str(e), "level": "ask"}]}
    except OSError as e:
        return {"readable": False, "findings": [{"line": 0, "kind": "missing", "value": type(e).__name__, "level": "lock"}]}
    findings += find(text, variants)
    if note:
        findings.append({"line": 0, "kind": "not checked in full", "value": note, "level": "ask"})
    if with_names and os.path.splitext(path)[1].lower() in PROSE:
        findings += names(text)
    return {"readable": True, "findings": findings}
