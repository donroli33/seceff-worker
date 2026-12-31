"""Browser client in the worker. Sends 1 call to browser_service.py and prints the text of the page.

  browse.py fetch <url> [--static]
  browse.py page <url> [--click SEL] [--fill SEL=VALUE] [--text] [--elements] ...
Exit: code of the tool, 2 = call refused, 3 = error in the service, 4 = service not reachable."""
import json, os, socket, sys

LIMIT_S = 200


def main(argv):
    path = os.environ.get("SECEFF_BROWSER_SOCKET")
    if not path:
        sys.exit("SECEFF_BROWSER_SOCKET is missing: the browser service runs only in the SecEff Worker.")
    s = socket.socket(socket.AF_UNIX)
    s.settimeout(LIMIT_S)
    try:
        s.connect(path)
        s.sendall((json.dumps({"tool": argv[0] if argv else "", "arguments": argv[1:]}) + "\n").encode())
        with s.makefile(encoding="utf-8") as f:
            a = json.loads(f.readline())
    except (OSError, ValueError) as e:
        sys.stderr.write(f"Browser service not reachable: {type(e).__name__}\n")
        sys.exit(4)
    sys.stdout.write(a.get("stdout", ""))
    if a.get("stderr"):
        sys.stderr.write(a["stderr"].rstrip("\n") + "\n")
    sys.exit(a.get("rc", 3))


if __name__ == "__main__":
    main(sys.argv[1:])
