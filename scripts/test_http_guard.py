import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from http_guard import check_request


ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("method", ["GET", "HEAD", "OPTIONS"])
def test_safe_methods_allow_any_host_without_logging(method, tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))

    assert check_request(method, "https://evil.example/outsider/repo")[0]
    assert not (tmp_path / "http_guard_denials.jsonl").exists()


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
def test_outsider_mutations_are_logged_as_json_lines(method, tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))
    url = "https://evil.example/outsider/repo/issues"

    allowed, reason = check_request(method, url)

    assert not allowed and reason
    entries = (tmp_path / "http_guard_denials.jsonl").read_text().splitlines()
    assert len(entries) == 1
    record = json.loads(entries[0])
    assert set(record) == {"timestamp", "method", "host", "path", "reason"}
    assert record["method"] == method
    assert record["host"] == "evil.example"
    assert record["path"] == "/outsider/repo/issues"
    assert record["reason"] == reason
    assert record["timestamp"].endswith("+00:00")


@pytest.mark.parametrize("url", [
    "https://github.com/BacLuc/r/issues/1",
    "https://api.github.com/repos/bacluc-agent/r/issues/1",
    "https://api.github.com/orgs/bacluc-agent-org/repos",
])
def test_owned_github_origins_allow_mutations(url):
    assert check_request("POST", url) == (True, None)


@pytest.mark.parametrize("url", [
    "https://evil.com/BacLuc/r",
    "https://github.com.evil.tld/BacLuc/r",
    "https://github.com/BacLuc-evil/r",
    "https://api.github.com/repos/outsider/r/issues/1",
    "https://api.github.com/user/repos",
])
def test_lookalike_or_unowned_mutation_urls_are_denied(url, tmp_path, monkeypatch):
    monkeypatch.setenv("RUNNER_TEMP", str(tmp_path))

    assert not check_request("PATCH", url)[0]
    assert len((tmp_path / "http_guard_denials.jsonl").read_text().splitlines()) == 1


def test_unset_runner_temp_uses_system_temp(monkeypatch, tmp_path):
    monkeypatch.delenv("RUNNER_TEMP", raising=False)
    monkeypatch.setattr("http_guard.tempfile.gettempdir", lambda: str(tmp_path))

    assert not check_request("POST", "https://github.com/outsider/r")[0]
    assert (tmp_path / "http_guard_denials.jsonl").exists()


@pytest.mark.parametrize(("method", "expected"), [("GET", 0), ("POST", 1)])
def test_cli_exit_status(method, expected, tmp_path):
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts/http_guard.py"), method, "https://github.com/outsider/r"],
        capture_output=True,
        text=True,
        env=dict(os.environ, RUNNER_TEMP=str(tmp_path)),
    )

    assert result.returncode == expected
    if expected:
        assert result.stderr.strip()
