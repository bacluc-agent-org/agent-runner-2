"""In-process stdlib HTTP guard, chosen over nono and network-policy tools because
nono needs kernel/seccomp support unavailable per run here; this guard runs at the HTTP call site.
Callers must invoke check_request() or the CLI; clients that never do are a known residual gap.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
from urllib.parse import urlsplit


OWNED_OWNERS = {"bacluc", "bacluc-agent", "bacluc-agent-org"}
MUTATING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _denial_log(method, host, path, reason):
    # shortcut: one process-local append without locking, upgrade if concurrent writers share the log.
    destination = Path(os.environ.get("RUNNER_TEMP") or tempfile.gettempdir()) / "http_guard_denials.jsonl"
    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("a", encoding="utf-8") as log:
            log.write(json.dumps({
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "method": method,
                "host": host,
                "path": path,
                "reason": reason,
            }) + "\n")
    except OSError:
        pass


def check_request(method, url):
    method = method.upper()
    if method in {"GET", "HEAD", "OPTIONS"}:
        return True, None
    try:
        parsed = urlsplit(url)
        host = parsed.hostname or ""
        path = parsed.path
        port = parsed.port
        if (
            method in MUTATING_METHODS
            and parsed.scheme.lower() == "https"
            and host.lower() in {"github.com", "api.github.com"}
            and parsed.username is None
            and parsed.password is None
            and port in {None, 443}
        ):
            parts = path.split("/")[1:]
            if not parts or any(not part or part in {".", ".."} or "%" in part or "\\" in part for part in parts):
                raise ValueError("mutation URL path is not canonical")
            if host.lower() == "github.com":
                owner = parts[0] if len(parts) >= 2 else ""
            elif len(parts) >= 3 and parts[0] == "repos":
                owner = parts[1]
            elif len(parts) >= 2 and parts[0] == "orgs":
                owner = parts[1]
            else:
                owner = ""
            if owner.lower() in OWNED_OWNERS:
                return True, None
            raise ValueError("mutations require a github.com resource owned by a BacLuc organization")
        raise ValueError("mutations are allowed only to owned github.com resources over HTTPS")
    except (TypeError, ValueError) as error:
        reason = str(error) or "invalid mutation URL"
        try:
            host = parsed.hostname or ""
            path = parsed.path
        except (NameError, ValueError):
            host, path = "", ""
        _denial_log(method, host, path, reason)
        return False, reason


def main(args=None):
    args = sys.argv[1:] if args is None else args
    if len(args) != 2:
        print("usage: python scripts/http_guard.py METHOD URL", file=sys.stderr)
        return 2
    allowed, reason = check_request(args[0], args[1])
    if not allowed:
        print(reason, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
