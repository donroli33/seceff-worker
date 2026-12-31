"""Finds addresses of this Mac and of local networks."""
import ipaddress, re, socket
from urllib.parse import urlsplit


def local_reason(url):
    """None if each address of the host is on the internet, else the reason."""
    if re.search(r"[\\\s\x00-\x1f\x7f]", url):  # a browser reads these characters in another way than urlsplit
        return "the address holds a backslash, a space or a control character."
    try:
        host = urlsplit(url).hostname or ""
        last = host.rstrip(".").rsplit(".", 1)[-1].lower()
        if last.isdigit() or last.startswith("0x"):
            ipaddress.IPv4Address(host)  # a number as host: only 4 decimal parts with no leading zero, a browser also reads octal
        addresses = {i[4][0] for i in socket.getaddrinfo(host, None)} if host else set()
    except (ValueError, OSError, UnicodeError):
        addresses = set()
    if not addresses:
        return "the address is not checkable."
    if any(not ipaddress.ip_address(a.split("%")[0]).is_global for a in addresses):
        return "local address. Only addresses on the internet are permitted."
    return None
