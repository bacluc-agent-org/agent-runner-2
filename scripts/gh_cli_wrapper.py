#!/usr/bin/env python3
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def deny(reason):
    raise ValueError(reason)


def owned_repo(repo):
    repo = re.sub(r"^(https://)?github\.com/", "", repo, flags=re.IGNORECASE)
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        deny("use an explicit github.com OWNER/REPO")
    owner, name = repo.split("/")
    if owner.lower() not in {"bacluc", "bacluc-agent", "bacluc-agent-org"} or name in {".", ".."}:
        deny("use an owned repository (BacLuc, bacluc-agent or bacluc-agent-org); "
             "for outsider repositories open the PR in the bacluc-agent fork")


MARKER = "<!-- agent-progress -->"
REPORT_HEADING = "### Management summary"


def is_progress_report(text):
    non_empty = 0
    for line in text.splitlines():
        stripped = line.strip().lstrip("\ufeff")
        if not stripped:
            continue
        non_empty += 1
        if stripped == MARKER or stripped.startswith("<!-- agent-progress:"):
            return True
        if non_empty <= 10 and stripped.startswith(REPORT_HEADING):
            return True
    return False


_STDIN = None


def stdin_bytes():
    global _STDIN
    if _STDIN is None:
        _STDIN = sys.stdin.buffer.read()
    return _STDIN


def read_body_source(path):
    try:
        if path == "-":
            return stdin_bytes().decode("utf-8")
        return Path(path).read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        deny(f"cannot read issue body from {path or '<empty path>'}")


def deny_progress_body():
    deny(
        "issue bodies must not be overwritten with an agent progress report; "
        "update the progress comment instead with "
        "`gh api -X PATCH repos/<owner>/<repo>/issues/comments/<id> -F body=@<file>` "
        "and edit an issue body only when the task asks for it"
    )


def is_issue_body_route(method, parts):
    if len(parts) < 4 or parts[0].lower() != "repos" or parts[3].lower() != "issues":
        return False
    if method in {"POST", "PATCH", "PUT"} and len(parts) == 4:
        return True
    if method in {"PATCH", "PUT"} and len(parts) == 5 and (
        parts[4].isdigit() or parts[4] == "{number}"
    ):
        return True
    return False


def validate_issue_body(parsed):
    for text in parsed.get("body", []):
        if is_progress_report(text):
            deny_progress_body()
    for path in parsed.get("body-file", []):
        if not path:
            deny("cannot read issue body from an empty path")
        if is_progress_report(read_body_source(path)):
            deny_progress_body()


def validate_api_issue_body(parsed):
    for entry in parsed.get("raw-field", []) + parsed.get("field", []):
        key, _, value = entry.partition("=")
        if key != "body":
            continue
        if value.startswith("@"):
            path = value[1:]
            if not path:
                deny("cannot read issue body from an empty path")
            text = read_body_source(path)
        else:
            text = value
        if is_progress_report(text):
            deny_progress_body()
    for path in parsed.get("input", []):
        try:
            payload = json.loads(read_body_source(path))
        except json.JSONDecodeError:
            deny("issue body payload must be valid JSON")
        if not isinstance(payload, dict):
            deny("issue body payload must be a JSON object")
        body = payload.get("body")
        if body is None:
            continue
        if not isinstance(body, str):
            deny("issue body must be a JSON string")
        if is_progress_report(body):
            deny_progress_body()


def options(args, values, switches):
    positional, parsed = [], {}
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if not arg.startswith("-"):
            positional.append(arg)
            continue
        key, separator, value = arg.partition("=")
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 2:
            key, separator, value = arg[:2], "=", arg[2:].removeprefix("=")
        if key in values:
            if not separator:
                if index == len(args):
                    deny(f"missing value for {key}")
                value = args[index]
                index += 1
            parsed.setdefault(values[key], []).append(value)
        elif key in switches and (not separator or value in {"true", "false"}):
            continue
        else:
            deny(f"unsupported or ambiguous option {key}")
    return positional, parsed


def split_repo_prefix(args):
    prefix = []
    while args and (args[0] in {"-R", "--repo"} or args[0].startswith(("-R", "--repo="))):
        flag, *args = args
        prefix.append(flag)
        if flag in {"-R", "--repo"}:
            if not args:
                deny("missing repository")
            value, *args = args
            prefix.append(value)
    return prefix, args


def selector_repo(selector, endpoint):
    match = re.fullmatch(
        rf"https?://github\.com/([^/]+/[^/]+)/{endpoint}/[0-9]+/?", selector, re.IGNORECASE
    )
    if match:
        return match.group(1)
    if "://" in selector or selector.lower().startswith("github.com/"):
        deny(f"use a canonical github.com {endpoint} URL or an explicit -R/--repo")
    return None


def validate_target(prefix, args, label, values, switches, endpoint, minimum=0, maximum=None):
    positional, parsed = options(prefix + args[1:], values, switches)
    if len(positional) < minimum or (maximum is not None and len(positional) > maximum):
        deny(f"{label} requires the expected issue/PR selector")
    repos = parsed.get("repo", [])
    if len(repos) > 1:
        deny(f"{label} requires at most one explicit -R/--repo destination")
    if repos:
        owned_repo(repos[0])
    needs_repo = False
    for selector in positional:
        repo = selector_repo(selector, endpoint)
        if repo:
            owned_repo(repo)
        else:
            needs_repo = True
    if not repos and (needs_repo or not positional):
        deny(f"{label} requires an explicit -R/--repo destination or a github.com {endpoint} URL")
    return positional, parsed


PR_READ_ONLY = {"view", "list", "status", "checks", "diff", "checkout", "co"}

PR_SPECS = {
    "comment": (
        {"--attach": "attach", "-b": "body", "--body": "body",
         "-F": "body-file", "--body-file": "body-file"},
        {"-e", "--editor", "-w", "--web", "--create-if-none", "--delete-last",
         "--edit-last", "--yes"},
    ),
    "edit": (
        {"--add-assignee": "add-assignee", "--add-label": "add-label",
         "--add-project": "add-project", "--add-reviewer": "add-reviewer",
         "--attach": "attach", "-B": "base", "--base": "base", "-b": "body",
         "--body": "body", "-F": "body-file", "--body-file": "body-file",
         "-m": "milestone", "--milestone": "milestone",
         "--remove-assignee": "remove-assignee", "--remove-label": "remove-label",
         "--remove-project": "remove-project", "--remove-reviewer": "remove-reviewer",
         "-t": "title", "--title": "title"},
        {"--remove-milestone"},
    ),
    "close": ({"-c": "comment", "--comment": "comment"}, {"-d", "--delete-branch"}),
    "reopen": ({"-c": "comment", "--comment": "comment"}, set()),
    "review": (
        {"-b": "body", "--body": "body", "-F": "body-file", "--body-file": "body-file"},
        {"-a", "--approve", "-c", "--comment", "-r", "--request-changes"},
    ),
    "lock": ({"-r": "reason", "--reason": "reason"}, set()),
    "unlock": ({}, set()),
    "ready": ({}, {"--undo"}),
    "update-branch": ({}, {"--rebase"}),
}


def validate_pr(args):
    prefix, args = split_repo_prefix(args)
    if not args or args[0].startswith("-"):
        deny("use gh pr SUBCOMMAND followed by options")
    sub = args[0]
    if sub in {"merge", "revert"}:
        validate_pr_mutation(prefix, args)
        return
    if sub in {"create", "new"}:
        values = {key: "repo" for key in ("-R", "--repo")}
        values.update({key: key for key in (
            "-a", "--assignee", "--attach", "-B", "--base", "-b", "--body", "-F", "--body-file",
            "-H", "--head", "-l", "--label", "-m", "--milestone", "-p", "--project", "--recover",
            "-r", "--reviewer", "-T", "--template", "-t", "--title",
        )})
        positional, parsed = options(prefix + args[1:], values, {
            "-d", "--draft", "--dry-run", "-e", "--editor", "-f", "--fill", "--fill-first",
            "--fill-verbose", "--no-maintainer-edit", "-w", "--web", "--help",
        })
        if positional or len(parsed.get("repo", [])) != 1:
            deny("PR creation requires exactly one explicit -R/--repo destination")
        owned_repo(parsed["repo"][0])
        return
    if sub in PR_READ_ONLY:
        return
    if sub not in PR_SPECS:
        deny(f"unsupported pr subcommand {sub}")
    values, switches = PR_SPECS[sub]
    values = {"-R": "repo", "--repo": "repo", **values}
    validate_target(prefix, args, f"PR {sub}", values, switches | {"--help"}, "pull",
                    minimum=0, maximum=1)


def validate_pr_mutation(prefix, args):
    values = {key: "repo" for key in ("-R", "--repo")}
    values.update({key: key for key in ("-b", "--body", "-F", "--body-file", "-t", "--title")})
    positional, parsed = options(
        prefix + args[1:],
        values,
        {"-d", "--admin", "--auto", "--delete-branch", "--help"},
    )
    if len(positional) != 1:
        deny(f"PR {args[0]} requires exactly one PR number or github.com PR URL")
    repos = parsed.get("repo", [])
    if len(repos) > 1:
        deny(f"PR {args[0]} requires exactly one explicit -R/--repo destination")
    selector = positional[0]
    match = re.fullmatch(r"https?://github\.com/([^/]+/[^/]+)/pull/[0-9]+", selector, flags=re.IGNORECASE)
    url_repo = match.group(1) if match else None
    if repos:
        owned_repo(repos[0])
    if url_repo:
        owned_repo(url_repo)
    if not repos and not url_repo:
        deny(f"PR {args[0]} requires an explicit -R/--repo destination or a github.com PR URL")


ISSUE_READ_ONLY = {"list", "view", "status"}

ISSUE_SPECS = {
    "comment": (
        {"-b": "body", "--body": "body", "-F": "body-file", "--body-file": "body-file",
         "--attach": "attach"},
        {"-e", "--editor", "-w", "--web", "--create-if-none", "--delete-last",
         "--edit-last", "--yes"},
    ),
    "edit": (
        {"--add-assignee": "add-assignee", "--add-blocked-by": "add-blocked-by",
         "--add-blocking": "add-blocking", "--add-label": "add-label",
         "--add-project": "add-project", "--add-sub-issue": "add-sub-issue",
         "--attach": "attach", "-b": "body", "--body": "body", "-F": "body-file",
         "--body-file": "body-file", "-m": "milestone", "--milestone": "milestone",
         "--parent": "parent", "--remove-assignee": "remove-assignee",
         "--remove-blocked-by": "remove-blocked-by", "--remove-blocking": "remove-blocking",
         "--remove-label": "remove-label", "--remove-project": "remove-project",
         "--remove-sub-issue": "remove-sub-issue", "-t": "title", "--title": "title",
         "--type": "type"},
        {"--remove-milestone", "--remove-parent", "--remove-type"},
    ),
    "close": (
        {"-c": "comment", "--comment": "comment", "--duplicate-of": "duplicate-of",
         "-r": "reason", "--reason": "reason"},
        set(),
    ),
    "reopen": ({"-c": "comment", "--comment": "comment"}, set()),
    "lock": ({"-r": "reason", "--reason": "reason"}, set()),
    "unlock": ({}, set()),
    "pin": ({}, set()),
    "unpin": ({}, set()),
    "transfer": ({}, set()),
    "develop": (
        {"-b": "base", "--base": "base", "--branch-repo": "branch-repo",
         "-n": "name", "--name": "name", "--worktree": "worktree"},
        {"-c", "--checkout", "-l", "--list"},
    ),
    "delete": ({}, {"--yes"}),
}

CREATE_VALUES = {
    "-a": "assignee", "--assignee": "assignee", "--attach": "attach",
    "--blocked-by": "blocked-by", "--blocking": "blocking", "-b": "body", "--body": "body",
    "-F": "body-file", "--body-file": "body-file", "-l": "label", "--label": "label",
    "-m": "milestone", "--milestone": "milestone", "--parent": "parent",
    "-p": "project", "--project": "project", "--recover": "recover",
    "-T": "template", "--template": "template", "-t": "title", "--title": "title",
    "--type": "type",
}
CREATE_SWITCHES = {"-e", "--editor", "-w", "--web"}


def validate_issue(args):
    prefix, args = split_repo_prefix(args)
    if not args or args[0].startswith("-"):
        deny("use gh issue SUBCOMMAND followed by options")
    sub = args[0]
    if sub in ISSUE_READ_ONLY:
        return
    if sub in {"create", "new"}:
        positional, parsed = options(
            prefix + args[1:], {"-R": "repo", "--repo": "repo", **CREATE_VALUES},
            CREATE_SWITCHES | {"--help"},
        )
        if positional or len(parsed.get("repo", [])) != 1:
            deny("issue creation requires exactly one explicit -R/--repo destination")
        owned_repo(parsed["repo"][0])
        validate_issue_body(parsed)
        return
    if sub not in ISSUE_SPECS:
        deny(f"unsupported issue subcommand {sub}")
    values, switches = ISSUE_SPECS[sub]
    values = {"-R": "repo", "--repo": "repo", **values}
    switches = switches | {"--help"}
    if sub == "transfer":
        positional, parsed = options(prefix + args[1:], values, switches)
        if len(positional) != 2:
            deny("issue transfer requires an issue selector and a destination repository")
        if len(parsed.get("repo", [])) > 1:
            deny("issue transfer requires at most one explicit -R/--repo destination")
        if parsed.get("repo"):
            owned_repo(parsed["repo"][0])
        source = selector_repo(positional[0], "issues")
        if source:
            owned_repo(source)
        elif not parsed.get("repo"):
            deny("issue transfer requires an explicit -R/--repo destination or a github.com issue URL")
        owned_repo(positional[1])
        return
    _, parsed = validate_target(prefix, args, f"issue {sub}", values, switches, "issues",
                                minimum=1, maximum=None if sub == "edit" else 1)
    if sub == "edit":
        validate_issue_body(parsed)
    if sub == "develop":
        for repo in parsed.get("branch-repo", []):
            owned_repo(repo)


def validate_api(args):
    values = {key: key for key in ("--cache", "-q", "--jq", "-p", "--preview", "-t", "--template")}
    for name, flags in {
        "method": ("-X", "--method"), "host": ("--hostname",),
        "raw-field": ("-f", "--raw-field"), "field": ("-F", "--field"),
        "input": ("--input",), "header": ("-H", "--header"),
    }.items():
        values.update(dict.fromkeys(flags, name))
    positional, parsed = options(args, values, {
        "-i", "--include", "--paginate", "--silent", "--slurp", "--verbose",
        "--help", "--allow-escape-sequences",
    })
    if len(positional) != 1 or len(parsed.get("method", [])) > 1 or len(parsed.get("host", [])) > 1:
        deny("API calls require one unambiguous endpoint, method and host")
    if parsed.get("host", ["github.com"])[0].lower() != "github.com":
        deny("only github.com is supported")
    for header in parsed.get("header", []):
        if header.partition(":")[0].lower() not in {
            "accept", "authorization", "content-type", "x-github-api-version", "user-agent",
        }:
            deny("unsupported API header; routing overrides are not allowed")
    method = parsed.get("method", [
        "POST" if any(parsed.get(key) for key in ("raw-field", "field", "input")) else "GET"
    ])[0]
    if method not in {"GET", "HEAD", "OPTIONS", "POST", "PATCH", "PUT", "DELETE"}:
        deny("unsupported HTTP method")
    endpoint = positional[0]
    if endpoint.startswith("https://api.github.com/"):
        endpoint = endpoint.removeprefix("https://api.github.com/")
    else:
        endpoint = endpoint.removeprefix("/")
    path, query, _ = endpoint.partition("?")
    path = path.rstrip("/")
    if path.lower() == "graphql":
        deny("direct GraphQL is disabled; use guarded gh pr create -R or REST instead")
    if not re.fullmatch(r"[A-Za-z0-9_{}.-]+(?:/[A-Za-z0-9_{}.-]+)*", path) or any(
        part in {".", ".."} for part in path.split("/")
    ):
        deny("use a canonical github.com REST path without encoding or routing overrides")
    if method not in {"GET", "HEAD", "OPTIONS"}:
        if query:
            deny("put mutation parameters in fields, not the endpoint URL")
        parts = path.split("/")
        if parts[-1].lower() == "pulls":
            if len(parts) != 4 or parts[0] != "repos" or parts[3] != "pulls":
                deny("PR creation requires the canonical repos/OWNER/REPO/pulls endpoint")
            owned_repo("/".join(parts[1:3]))
        elif parts[-1].lower() == "reverts":
            if len(parts) != 6 or parts[0] != "repos" or parts[3].lower() != "pulls":
                deny("PR revert requires the canonical repos/OWNER/REPO/pulls/N/reverts endpoint")
            owned_repo("/".join(parts[1:3]))
        elif parts[0].lower() == "repos":
            if parts[-1].lower() == "forks" or (
                len(parts) >= 6
                and parts[3].lower() == "actions"
                and parts[-1].lower() == "dispatches"
            ):
                return
            if len(parts) < 3:
                deny("REST mutations require an owned repos/OWNER/REPO endpoint")
            owned_repo("/".join(parts[1:3]))
            if is_issue_body_route(method, parts):
                validate_api_issue_body(parsed)
        else:
            deny("REST mutations require an owned repos/OWNER/REPO endpoint")


def main():
    backend = Path(__file__).resolve().with_name("real-gh").read_text().strip()
    if not os.path.isabs(backend) or not os.access(backend, os.X_OK) or Path(backend).resolve() == Path(__file__).resolve():
        deny("real gh backend is missing or recursive; reinstall the guard")
    args = sys.argv[1:]
    if not args or args[0] not in {
        "api", "auth", "browse", "cache", "codespace", "completion", "config", "gist", "gpg-key",
        "help", "issue", "label", "org", "pr", "project", "release", "repo", "ruleset", "run",
        "search", "secret", "ssh-key", "status", "variable", "workflow", "version", "--version", "--help",
    }:
        deny("only builtin commands are supported; aliases and extensions are disabled")
    aliases = subprocess.run([backend, "alias", "list"], capture_output=True, text=True)
    if aliases.returncode:
        deny("cannot check configured gh aliases")
    if any(line.split(":", 1)[0].strip() == args[0] for line in aliases.stdout.splitlines()):
        deny("configured alias execution is disabled; use the builtin command explicitly")
    if os.environ.get("GH_HOST", "github.com").lower() != "github.com":
        deny("only github.com is supported")
    if args[0] == "pr":
        validate_pr(args[1:])
    elif args[0] == "issue":
        validate_issue(args[1:])
    elif args[0] == "api":
        validate_api(args[1:])
    if _STDIN is not None:
        sys.exit(subprocess.run([backend, *args], input=_STDIN).returncode)
    os.execv(backend, [backend, *args])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(f"gh cli wrapper: {error}", file=sys.stderr)
        sys.exit(1)
