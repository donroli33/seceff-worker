"""Gets 1 web page with Scrapling and prints its text.

  fetch.py <url>            browser with JavaScript and stealth (default)
  fetch.py <url> --static   plain request, only for pages without JavaScript

Exit 0 = text on stdout. Exit 1 = failed, the reason is on stderr.
PDF needs pdftotext (brew install poppler). DOCX needs pandoc (brew install pandoc).
"""
import argparse, io, os, random, shutil, subprocess, sys, tempfile, time, zipfile

try:
    from scrapling.fetchers import Fetcher, StealthyFetcher
except ImportError:
    sys.exit("Scrapling is not installed. Press “Install browser” in the pane SecEff Worker.")

NOISE_TAGS = ["script", "style", "noscript", "template"]
FINAL_STATUS = {404, 410}  # the page does not exist: no second attempt
MIN_CHARS = 200  # shorter text plus a marker means: block page or login page
TEXT_MARKERS = (
    "log in", "login", "sign in", "sign up", "just a moment", "verifying", "checking your browser", "captcha",
    "access denied", "are you a robot", "enable javascript",
    "anmelden", "einloggen", "registrieren", "einen moment", "zugriff verweigert", "javascript aktivieren",
)
URL_MARKERS = ("/login", "/signin", "/sign-in", "/anmelden", "/challenge", "captcha")
BINARY_TYPES = ("application/pdf", "application/msword", "application/vnd.openxmlformats-officedocument",
                "application/vnd.ms-", "application/vnd.oasis.opendocument", "application/rtf", "application/zip",
                "application/gzip", "application/x-", "image/", "audio/", "video/", "font/")
TEXT_TYPES = ("application/x-ndjson", "application/x-yaml", "application/x-javascript", "image/svg+xml")
MAGIC = {b"%PDF": "PDF", b"PK\x03\x04": "ZIP or Office", b"\xd0\xcf\x11\xe0": "old Office", b"\x89PNG": "PNG",
         b"\xff\xd8\xff": "JPEG", b"GIF8": "GIF", b"\x1f\x8b": "gzip", b"Rar!": "RAR", b"7z\xbc\xaf": "7z"}
MAX_REPLACEMENT = 0.10  # share of U+FFFD in the text, above it is not text
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CONVERTERS = {
    "pdf": ("pdftotext", ["-enc", "UTF-8", "-q", "{file}", "-"], "brew install poppler"),
    "docx": ("pandoc", ["-f", "docx", "-t", "plain", "--wrap=none", "{file}"], "brew install pandoc"),
}


class FinalError(RuntimeError):
    """A second attempt does not change this error."""


def content_type(page):
    for key, value in (getattr(page, "headers", None) or {}).items():
        if str(key).lower() == "content-type":
            return str(value).split(";")[0].strip().lower()
    return ""


def raw(page):
    body = getattr(page, "body", b"") or b""
    return body.encode("utf-8", "replace") if isinstance(body, str) else body


def document_kind(page):
    """'pdf' or 'docx' if fetch.py can convert the answer to text, else an empty string."""
    kind, body = content_type(page), raw(page)
    if kind == "application/pdf" or body[:16].lstrip().startswith(b"%PDF"):
        return "pdf"
    if kind == DOCX_TYPE or body.startswith(b"PK\x03\x04"):
        try:
            with zipfile.ZipFile(io.BytesIO(body)) as z:
                if "word/document.xml" in z.namelist():
                    return "docx"
        except zipfile.BadZipFile:
            pass
    return ""


def binary_reason(page):
    kind = content_type(page)
    if kind.startswith(BINARY_TYPES) and not kind.startswith(TEXT_TYPES):
        return f"The content is not text ({kind})."
    head = raw(page)[:16].lstrip()
    for magic, name in MAGIC.items():
        if head.startswith(magic):
            return f"The content is not text ({name})."
    return ""


def convert(page, kind):
    tool, arguments, install = CONVERTERS[kind]
    path = shutil.which(tool)
    if not path:
        raise FinalError(f"{kind.upper()}: {tool} is missing ({install}).")
    with tempfile.TemporaryDirectory() as folder:
        file = os.path.join(folder, f"document.{kind}")
        with open(file, "wb") as f:
            f.write(raw(page))
        try:
            r = subprocess.run([path] + [a.replace("{file}", file) for a in arguments], capture_output=True, timeout=120)
        except subprocess.TimeoutExpired:
            raise FinalError(f"{kind.upper()} not readable ({tool}: time limit).")
    text = r.stdout.decode("utf-8", "replace").strip()
    if len(text) < MIN_CHARS:
        raise FinalError(f"{kind.upper()} holds no text layer ({len(text)} characters, {tool} exit {r.returncode}).")
    return text


def block_reason(text, url):
    if len(text) >= MIN_CHARS:
        return ""
    low, low_url = text.lower(), (url or "").lower()
    for marker in TEXT_MARKERS:
        if marker in low:
            return f"marker '{marker}' in the text"
    return next((f"final URL {url}" for m in URL_MARKERS if m in low_url), "")


def page_text(page):
    if page.status in FINAL_STATUS:
        raise FinalError(f"HTTP {page.status}")
    if page.status >= 400:
        raise RuntimeError(f"HTTP {page.status}")
    kind = document_kind(page)
    if kind:
        return convert(page, kind)
    reason = binary_reason(page)
    if reason:
        raise FinalError(reason)
    text = page.get_all_text(strip=True, ignore_tags=NOISE_TAGS)
    if text and text.count("\ufffd") / len(text) > MAX_REPLACEMENT:
        raise FinalError("The content is not text (unknown encoding).")
    reason = block_reason(text, getattr(page, "url", ""))
    if reason:
        raise RuntimeError(f"Block page or login page ({len(text)} characters, {reason})")
    return text


def stealth(url, wait, idle):
    options = dict(headless=True, network_idle=idle, timeout=60000, wait=wait, solve_cloudflare=True)
    return page_text(StealthyFetcher.fetch(url, **options))


def static(url):
    return page_text(Fetcher.get(url, impersonate="chrome", stealthy_headers=True))


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("url")
    ap.add_argument("--static", action="store_true", help="plain request without JavaScript")
    a = ap.parse_args()
    # The second attempt waits longer. network_idle is slow on pages with ads, so it is not the default.
    attempts = [static] if a.static else [lambda u: stealth(u, 3000, False), lambda u: stealth(u, 8000, True)]
    for i, attempt in enumerate(attempts):
        try:
            text = attempt(a.url)
            if text and text.strip():
                print(text)
                return
            sys.stderr.write(f"Attempt {i + 1} failed: no text\n")
        except FinalError as e:
            sys.stderr.write(f"Attempt {i + 1} failed: {e}\n")
            break
        except Exception as e:  # noqa: BLE001
            sys.stderr.write(f"Attempt {i + 1} failed: {e}\n")
        if i < len(attempts) - 1:
            time.sleep(random.uniform(5, 10))
    sys.exit(f"{a.url} failed. Use another source or an official API.")


if __name__ == "__main__":
    main()
