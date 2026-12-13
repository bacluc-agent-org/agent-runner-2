"""Guard the before-push uv formatting rule in the injected prompt block.

opencode.yml injects scripts/progress-reporting.txt verbatim into every run,
so the rule requiring uv/pyproject config files to be formatted in uv's
canonical layout before pushing must stay present there.
"""

from pathlib import Path

PROGRESS_RULES = Path(__file__).parent / "progress-reporting.txt"


def test_progress_reporting_requires_uv_format_before_push():
    text = PROGRESS_RULES.read_text()
    for substring in [
        "pyproject.toml",
        "uv.lock",
        "one entry per line",
        "before pushing",
    ]:
        assert substring in text, f"missing substring: {substring!r}"
