import json
import re
from pathlib import Path


ROOT = Path(__file__).parents[1]
FILES = (
    ".github/actions/setup-opencode/action.yml",
    "scripts/openai-oauth-proxy.ts",
)


def as_regex(pattern, *, delimited=False):
    if delimited:
        assert pattern.startswith("/") and pattern.endswith("/")
        pattern = pattern[1:-1]
    return re.compile(pattern.replace("(?<", "(?P<"))


def test_renovate_updates_both_opencode_cli_versions():
    manager = next(
        manager
        for manager in json.loads((ROOT / "renovate.json").read_text())["customManagers"]
        if manager.get("depNameTemplate") == "@opencode/cli"
    )
    file_patterns = [
        as_regex(pattern, delimited=True)
        for pattern in manager["managerFilePatterns"]
    ]
    match_patterns = [as_regex(pattern) for pattern in manager["matchStrings"]]
    versions = {}
    for path in FILES:
        assert any(pattern.search(path) for pattern in file_patterns), path
        content = (ROOT / path).read_text()
        found = [
            match["currentValue"]
            for pattern in match_patterns
            for match in pattern.finditer(content)
        ]
        assert len(found) == 1, (path, found)
        versions[path] = found[0]
    assert versions[FILES[0]] == versions[FILES[1]], versions
