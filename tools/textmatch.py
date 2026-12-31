"""Personal list: loads it and finds its entries in a text, also in other spellings.

The list is a plain text file with 1 entry for each line. A line that starts with # is a comment.
The list is optional. It holds only text: no code, no patterns.
"""
import base64, os, re, unicodedata
from urllib.parse import unquote_plus

DEFAULT_LIST = os.path.expanduser("~/.config/seceff-worker/personal.txt")
MIN_CHARS = 4  # a shorter entry matches in too many words


def load_list(path):
    """Returns (entries, number of ignored short entries). A missing file gives an empty list."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            lines = [z.strip() for z in f if z.strip() and not z.lstrip().startswith("#")]
    except (OSError, UnicodeDecodeError):
        return [], 0
    entries = [z for z in lines if variants(z)]
    return entries, len(lines) - len(entries)


def fold_long(s):
    s = unicodedata.normalize("NFC", s).lower()
    for a, b in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        s = s.replace(a, b)
    return s


def fold_short(s):
    s = unicodedata.normalize("NFKD", s.lower().replace("ß", "ss"))
    return "".join(c for c in s if not unicodedata.combining(c))


def forms(text):
    """All readings of a text in which an entry can stand: \\uXXXX, URL-encoded, umlauts, upper case."""
    raw = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text)
    out = set()
    for t in (raw, unquote_plus(raw)):
        out.add(fold_long(t))
        out.add(fold_short(t))
    return out


def variants(entry):
    e = entry.strip()
    spellings = {e}
    if "@" in e:
        local, _, domain = e.partition("@")
        spellings |= {f"{local}{at}{domain}" for at in ("(at)", "[at]", " (at) ", " [at] ", " at ")}
    out = {fold(v) for v in spellings for fold in (fold_long, fold_short)}
    return {v for v in out if len(v) >= MIN_CHARS}


def all_variants(entries):
    return set().union(*(variants(e) for e in entries))


def base64_pieces(all_v, minimum=6):
    """Base64 parts of each variant in the 3 possible offsets. Only characters that come from the variant
    alone. Shorter parts are left out, because they match in any Base64 data."""
    pieces = set()
    for v in {f for v in all_v for f in (v, v.upper(), v.capitalize(), v.title())}:
        raw = v.encode("utf-8")
        for o in range(3):
            start, end = -(-8 * o // 6), 8 * (o + len(raw)) // 6
            for encode in (base64.b64encode, base64.urlsafe_b64encode):
                s = encode(b"\0" * o + raw).decode()[start:end]
                if len(s) >= minimum:
                    pieces.add(s)
    return pieces
