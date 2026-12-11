import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("transport_retry.py")

TRANSPORT_LINE = (
    "Error: Transport: ECONNRESET: The socket connection was closed unexpectedly."
)

FAIL_ONCE = f"""
import sys
from pathlib import Path

counter = Path(sys.argv[1])
attempt = int(counter.read_text()) + 1 if counter.exists() else 1
counter.write_text(str(attempt))
if attempt == 1:
    print({TRANSPORT_LINE!r}, flush=True)
    sys.exit(7)
print("retry-ok", flush=True)
"""

ALWAYS_TRANSPORT = f"""
import sys
from pathlib import Path

counter = Path(sys.argv[1])
counter.write_text(str(int(counter.read_text()) + 1 if counter.exists() else 1))
print({TRANSPORT_LINE!r}, flush=True)
sys.exit(3)
"""

ALWAYS_OTHER = """
import sys
from pathlib import Path

counter = Path(sys.argv[1])
counter.write_text(str(int(counter.read_text()) + 1 if counter.exists() else 1))
print("Error: context length exceeded", flush=True)
sys.exit(5)
"""

CLOSED_SOCKET = """
import sys
from pathlib import Path

counter = Path(sys.argv[1])
counter.write_text(str(int(counter.read_text()) + 1 if counter.exists() else 1))
print("socket connection was closed unexpectedly", flush=True)
sys.exit(9)
"""


def invoke(tmp_path, fake, *options):
    counter = tmp_path / "counter"
    out = tmp_path / "run.out"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--output",
            str(out),
            "--backoff-seconds",
            "0",
            *options,
            "--",
            sys.executable,
            "-c",
            fake,
            str(counter),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    return result, out, counter


def test_transport_failure_is_retried_and_last_attempt_replaces_log(tmp_path):
    result, out, counter = invoke(tmp_path, FAIL_ONCE)

    assert result.returncode == 0
    assert counter.read_text() == "2"
    assert out.read_text() == "retry-ok\n"


def test_second_transport_failure_writes_transport_marker(tmp_path):
    marker = tmp_path / "fatal.json"
    result, out, counter = invoke(
        tmp_path,
        ALWAYS_TRANSPORT,
        "--model",
        "opencode/big-pickle",
        "--stage",
        "coordinator",
        "--marker",
        str(marker),
    )

    assert result.returncode == 3
    assert counter.read_text() == "2"
    data = json.loads(marker.read_text())
    assert data["reason"] == "transport"
    assert data["model"] == "opencode/big-pickle"
    assert data["provider"] == "opencode"
    assert data["provider_wide"] is False
    assert data["sessionID"] == "unknown"
    assert data["stage"] == "coordinator"
    assert data["error"] == data["message"]
    assert "Transport: ECONNRESET" in data["error"]
    assert data["at"].endswith("Z")


def test_non_transport_failure_runs_once_without_marker(tmp_path):
    marker = tmp_path / "fatal.json"
    result, _, counter = invoke(tmp_path, ALWAYS_OTHER, "--marker", str(marker))

    assert result.returncode == 5
    assert counter.read_text() == "1"
    assert not marker.exists()


def test_stale_marker_is_removed_before_retry(tmp_path):
    marker = tmp_path / "fatal.json"
    marker.write_text('{"reason": "balance"}')

    result, _, _ = invoke(
        tmp_path,
        FAIL_ONCE,
        "--model",
        "opencode/big-pickle",
        "--marker",
        str(marker),
    )

    assert result.returncode == 0
    assert not marker.exists()


def test_timeout_exit_code_is_preserved(tmp_path):
    if shutil.which("timeout") is None:
        pytest.skip("timeout is not installed")

    out = tmp_path / "run.out"
    result = subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--output",
            str(out),
            "--backoff-seconds",
            "0",
            "--timeout",
            "0.1s",
            "--",
            sys.executable,
            "-c",
            "import time; time.sleep(5)",
        ],
        capture_output=True,
        text=True,
        check=False,
    )

    assert result.returncode == 124


def test_model_without_slash_is_its_own_provider(tmp_path):
    marker = tmp_path / "fatal.json"
    result, _, _ = invoke(
        tmp_path,
        ALWAYS_TRANSPORT,
        "--model",
        "solo",
        "--marker",
        str(marker),
    )

    assert result.returncode == 3
    data = json.loads(marker.read_text())
    assert data["provider"] == "solo"
    assert data["model"] == "solo"


def test_closed_socket_message_counts_as_transport(tmp_path):
    marker = tmp_path / "fatal.json"
    result, _, _ = invoke(
        tmp_path,
        CLOSED_SOCKET,
        "--model",
        "opencode/big-pickle",
        "--marker",
        str(marker),
    )

    assert result.returncode == 9
    data = json.loads(marker.read_text())
    assert data["reason"] == "transport"
    assert data["message"] == "socket connection was closed unexpectedly"
