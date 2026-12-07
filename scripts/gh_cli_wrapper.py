#!/usr/bin/env python3
import os
from pathlib import Path
import re
import subprocess
import sys
import json


def deny(reason):
    raise ValueError(reason)


def owned_repo(repo):
    repo = re.sub(r"^(https://)?github\.com/", "", repo, flags=re.IGNORECASE)
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        deny("use an explicit github.com OWNER/REPO")
    owner, name = repo.split("/")
    if owner.lower() not in {"bacluc", "bacluc-agent", "bacluc-agent-org"} or name in {".", ".."}:
        deny("create the PR in the bacluc-agent fork, not the upstream repository")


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


def validate_pr(args):
    prefix = []
    while args and (args[0] in {"-R", "--repo"} or args[0].startswith(("-R", "--repo="))):
        flag, *args = args
        prefix.append(flag)
        if flag in {"-R", "--repo"}:
            if not args:
                deny("missing repository")
            value, *args = args
            prefix.append(value)
    if not args or args[0].startswith("-"):
        deny("use gh pr SUBCOMMAND followed by options")
    if args[0] in {"merge", "revert"}:
        validate_pr_mutation(prefix, args)
        return
    if args[0] not in {"create", "new"}:
        return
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


def validate_api(args):
    values = {key: key for key in ("--cache", "-q", "--jq", "-p", "--preview", "-t", "--template")}
    for name, flags in {
        "method": ("-X", "--method"), "host": ("--hostname",),
        "body": ("-f", "--raw-field", "-F", "--field", "--input"),
        "header": ("-H", "--header"),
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
    method = parsed.get("method", ["POST" if parsed.get("body") else "GET"])[0]
    if method not in {"GET", "HEAD", "OPTIONS", "POST", "PATCH", "PUT", "DELETE"}:
        deny("unsupported HTTP method")
    endpoint = positional[0]
    if endpoint.startswith("https://api.github.com/"):
        endpoint = endpoint.removeprefix("https://api.github.com/")
    else:
        endpoint = endpoint.removeprefix("/")
    path, query, _ = endpoint.partition("?")
    path = path.rstrip("/")
    if endpoint != "graphql":
        if path.lower() == "graphql":
            deny("GraphQL requires the canonical graphql endpoint")
    if path == "graphql":
        validate_graphql(parsed)
        return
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
        else:
            deny("REST mutations require an owned repos/OWNER/REPO endpoint")


def validate_graphql(parsed):
    if set(parsed) - {"body", "method"} or parsed.get("method", ["POST"]) != ["POST"]:
        deny("GraphQL accepts only the canonical POST fields")
    fields = parsed.get("body", [])
    values = {}
    for field in fields:
        key, separator, value = field.partition("=")
        if not separator or key not in {"query", "variables"} or key in values:
            deny("GraphQL accepts exactly one query and one variables field")
        values[key] = value
    if set(values) != {"query", "variables"}:
        deny("GraphQL requires query and variables fields")
    try:
        def reject_duplicate_pairs(pairs):
            result = {}
            for key, value in pairs:
                if key in result:
                    raise ValueError("duplicate variable")
                result[key] = value
            return result

        variables = json.loads(values["variables"], object_pairs_hook=reject_duplicate_pairs)
    except (TypeError, ValueError):
        deny("GraphQL variables must be a JSON object")
    if not isinstance(variables, dict):
        deny("GraphQL variables must be a JSON object")

    def tokens(text):
        pattern = re.compile(r"\$?[A-Za-z_][A-Za-z0-9_]*|[0-9]+|\.\.\.|[{}():!,]")
        result = []
        end = 0
        for match in pattern.finditer(text):
            if text[end:match.start()].strip():
                deny("malformed GraphQL document")
            result.append(match.group())
            end = match.end()
        if text[end:].strip():
            deny("malformed GraphQL document")
        return result

    query = tokens(values["query"])
    read_shape = tokens(
        "query($organization: String!, $projectNumber: Int!, $after: String) { "
        "organization(login: $organization) { projectV2(number: $projectNumber) { "
        "items(first: 100, after: $after) { nodes { id fieldValues(first: 20) { nodes { "
        "... on ProjectV2ItemFieldSingleSelectValue { field { ... on ProjectV2SingleSelectField { "
        "name } } name optionId } } } pageInfo { hasNextPage endCursor } } } } }"
    )
    mutation_shape = tokens(
        "mutation($projectId: ID!, $itemId: ID!, $afterId: ID) { updateProjectV2ItemPosition("
        "input: { projectId: $projectId, itemId: $itemId, afterId: $afterId }) { "
        "projectV2Item { id } } }"
    )
    if query == read_shape:
        expected = {"organization", "projectNumber", "after"}
        if set(variables) != expected or not isinstance(variables["organization"], str) or not isinstance(variables["projectNumber"], int) or isinstance(variables["projectNumber"], bool) or not (variables["after"] is None or isinstance(variables["after"], str)):
            deny("project-v2 query variables are malformed or not exactly approved")
        return
    if query == mutation_shape:
        expected = {"projectId", "itemId", "afterId"}
        if set(variables) != expected or any(not isinstance(variables[key], str) for key in ("projectId", "itemId")) or not (variables["afterId"] is None or isinstance(variables["afterId"], str)):
            deny("project-v2 mutation variables are malformed or not exactly approved")
        return
    deny("only the canonical project-v2 item order and priority operations are supported")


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
    elif args[0] == "api":
        validate_api(args[1:])
    os.execv(backend, [backend, *args])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(f"gh cli wrapper: {error}", file=sys.stderr)
        sys.exit(1)
