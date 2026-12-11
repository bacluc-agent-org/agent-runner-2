"""Run an agent command and retry it once after a transport reset."""

import argparse
import json
import re
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

TRANSPORT_RE = re.compile(
    r"transport:\s*(econnreset|econnrefused|etimedout|eai_again|epipe)"
    r"|socket connection was closed unexpectedly",
    re.IGNORECASE,
)


def run_once(command: list[str], output: str, timeout: str | None):
    argv = ["timeout", timeout, *command] if timeout else list(command)
    try:
        proc = subprocess.Popen(
            argv,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
    except OSError as error:
        print(f"transport_retry: cannot run {argv[0]}: {error}", file=sys.stderr)
        return 127, None

    matched = None
    with open(output, "w", encoding="utf-8") as log:
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            log.write(line)
            log.flush()
            if matched is None and TRANSPORT_RE.search(line):
                matched = line.strip()
    return proc.wait(), matched


def write_marker(path: str, model: str, message: str, stage: str) -> None:
    marker = {
        "reason": "transport",
        "model": model,
        "provider": model.split("/", 1)[0],
        "provider_wide": False,
        "sessionID": "unknown",
        "error": message,
        "message": message,
        "stage": stage,
        "at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
    }
    try:
        Path(path).write_text(json.dumps(marker) + "\n", encoding="utf-8")
    except OSError as error:
        print(f"transport_retry: cannot write marker {path}: {error}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True)
    parser.add_argument("--marker")
    parser.add_argument("--model", default="unknown")
    parser.add_argument("--stage", default="unknown")
    parser.add_argument("--timeout")
    parser.add_argument("--backoff-seconds", type=float, default=10)
    parser.add_argument("command", nargs=argparse.REMAINDER)
    args = parser.parse_args(argv)

    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        print("transport_retry: no command given", file=sys.stderr)
        return 2

    code, matched = run_once(command, args.output, args.timeout)
    if code == 0 or matched is None:
        return code

    print(
        f"transport_retry: transport reset, retrying once after "
        f"{args.backoff_seconds}s: {matched}",
        file=sys.stderr,
    )
    time.sleep(args.backoff_seconds)
    if args.marker:
        Path(args.marker).unlink(missing_ok=True)
    code, matched = run_once(command, args.output, args.timeout)
    if code != 0 and matched is not None and args.marker:
        write_marker(args.marker, args.model, matched, args.stage)
    return code


if __name__ == "__main__":
    sys.exit(main())
