#!/usr/bin/env python3
import os
from pathlib import Path
import re
import subprocess
import sys


def deny(reason):
    raise ValueError(reason)


def owned_owner(owner):
    if owner.lower() not in {"bacluc", "bacluc-agent", "bacluc-agent-org"}:
        deny("owner is not an allowed BacLuc organization")


def owned_repo(repo):
    repo = re.sub(r"^(https://)?github\.com/", "", repo, flags=re.IGNORECASE)
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo):
        deny("use an explicit github.com OWNER/REPO")
    owner, name = repo.split("/")
    if name in {".", ".."}:
        deny("create the PR in the bacluc-agent fork, not the upstream repository")
    owned_owner(owner)


SELECTOR_VALUE_OPTIONS = {
    "--title", "-t", "--body", "-b", "--body-file", "-F", "--assignee", "-a",
    "--milestone", "-m", "--label", "-l", "--project", "-p", "--reason",
    "--comment", "--category", "--name", "--description", "--homepage", "--visibility",
    "--source", "--template", "--target", "--branch", "--ref", "--limit", "--state",
    "--sort", "--order", "--json", "--jq", "--format", "--color", "--resolution",
    "--field", "-f", "--raw-field", "-F", "--default-branch", "--team",
    "--type", "--parent", "--blocked-by", "--blocking", "--add-sub-issue", "--remove-sub-issue",
    "--add-blocked-by", "--remove-blocked-by", "--add-blocking", "--remove-blocking",
    "--attach", "--notes", "--notes-file", "--discussion-category", "--gitignore", "--license",
    "--fork-name", "--remote-name", "--env", "--app", "--watch", "--output", "-o",
}
SELECTOR_SWITCH_OPTIONS = {
    "-h", "--help", "--web", "--editor", "--dry-run", "--yes", "--force", "--close",
    "--open", "--browser", "--draft", "--prerelease", "--latest", "--public", "--private",
    "--internal", "--push", "--clone", "--add-readme", "--disable-issues", "--disable-wiki",
    "--include-all-branches", "--remote", "--default-branch-only", "--answered", "--comments",
    "--edit-last", "--delete-last", "--create-if-none", "--verify-tag", "--generate-notes",
    "--watch", "--admin", "--auto", "--fill", "--fill-first", "--fill-verbose",
}


def selectors(args):
    positional, repos, owners, users, branch_repos = [], [], [], [], []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        key, separator, value = arg.partition("=")
        if arg.startswith("-") and not arg.startswith("--") and len(arg) > 2:
            key, separator, value = arg[:2], "=", arg[2:].removeprefix("=")
        target = {
            "-R": repos, "--repo": repos,
            "-o": owners, "--org": owners, "--owner": owners,
            "-u": users, "--user": users,
            "--branch-repo": branch_repos,
        }.get(key)
        if target is not None:
            if not separator:
                if index == len(args):
                    deny(f"missing value for {key}")
                value = args[index]
                index += 1
            target.append(value)
        elif arg.startswith("-"):
            if not separator and arg in SELECTOR_VALUE_OPTIONS:
                if index == len(args):
                    deny(f"missing value for {arg}")
                index += 1
            elif (
                not separator
                and arg not in SELECTOR_SWITCH_OPTIONS
                and index < len(args)
                and not args[index].startswith("-")
            ):
                index += 1
        else:
            positional.append(arg)
    return positional, repos, owners, users, branch_repos


def positional_repos(positional, family):
    found = []
    for value in positional:
        if re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value):
            found.append(value)
        elif value.lower().startswith(("http://", "https://")):
            if family == "issue":
                pattern = r"https://github\.com/([^/]+)/([^/]+)/(?:issues|pull)/[0-9]+"
            elif family == "discussion":
                pattern = r"https://github\.com/([^/]+)/([^/]+)/discussions/[0-9]+"
            elif family == "repo":
                pattern = r"https://github\.com/([^/]+)/([^/]+)"
            else:
                pattern = None
            match = re.fullmatch(pattern, value, flags=re.IGNORECASE) if pattern else None
            if not match:
                deny("use a canonical github.com URL")
            found.append(f"{match.group(1)}/{match.group(2)}")
    return found


def require_owned_repositories(repos, positional, family, count=1):
    candidates = repos + positional_repos(positional, family)
    if len(candidates) != count:
        deny("mutation requires an explicit repository selector")
    for repo in candidates:
        owned_repo(repo)
    return candidates


def require_owned_owner_flags(owners):
    if len(owners) > 1:
        deny("use exactly one explicit owner selector")
    for owner in owners:
        owned_owner(owner)


def repo_template_values(args):
    values = []
    index = 0
    while index < len(args):
        arg = args[index]
        index += 1
        if arg.startswith("--template=") or arg.startswith("-p="):
            values.append(arg.partition("=")[2])
        elif arg in {"--template", "-p"}:
            if index == len(args):
                deny(f"missing value for {arg}")
            values.append(args[index])
            index += 1
        elif arg.startswith("-p") and len(arg) > 2:
            values.append(arg[2:].removeprefix("="))
    return values


def validate_issue(args):
    reads = {"list", "view", "status"}
    mutations = {
        "create", "new", "comment", "edit", "close", "reopen", "lock", "unlock", "pin",
        "unpin", "delete", "transfer", "develop",
    }
    if not args or args[0] not in reads | mutations:
        deny("unsupported issue subcommand")
    if args[0] in reads:
        return
    positional, repos, owners, _, branch_repos = selectors(args[1:])
    if args[0] == "transfer":
        if len(positional) < 2 or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", positional[1]):
            deny("issue transfer requires an explicit OWNER/REPO destination")
        owned_repo(positional[1])
        positional = positional[:1] + positional[2:]
    if args[0] == "develop":
        for repo in branch_repos:
            owned_repo(repo)
    require_owned_repositories(repos, positional, "issue")


def validate_repo(args):
    reads = {"list", "view", "clone", "set-default"}
    mutations = {"create", "delete", "rename", "edit", "archive", "unarchive", "fork", "sync"}
    if not args or args[0] not in reads | mutations:
        deny("unsupported repo subcommand")
    command = args[0]
    if command in reads:
        return
    positional, repos, owners, _, _ = selectors(args[1:])
    require_owned_owner_flags(owners)
    if command == "fork":
        if len(positional) != 1 or not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", positional[0]):
            deny("repo fork requires a canonical OWNER/REPO source")
        for repo in repos:
            owned_repo(repo)
        return
    if command == "create":
        target_names = [value for value in positional if "/" in value]
        if any(not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value) for value in target_names):
            deny("repo create accepts NAME or OWNER/NAME")
        for value in target_names:
            owned_repo(value)
        for value in repo_template_values(args[1:]):
            if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value):
                deny("repo template must use canonical OWNER/REPO syntax")
        if not owners and not target_names:
            deny("repo create requires an explicit owned owner or OWNER/NAME")
        return
    if command == "rename":
        if any("/" in value and not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", value) for value in positional):
            deny("repo rename target name must not contain a slash")
        for value in positional:
            if "/" not in value and value.startswith("http"):
                deny("repo rename target name must not contain a slash")
    require_owned_repositories(repos, positional, "repo")


def validate_workflow(args):
    if not args or args[0] not in {"list", "view", "run", "enable", "disable"}:
        deny("unsupported workflow subcommand")
    if args[0] in {"list", "view"}:
        return
    _, repos, _, _, _ = selectors(args[1:])
    require_owned_repositories(repos, [], "workflow")


def validate_discussion(args):
    reads = {"list", "view"}
    mutations = {"create", "comment", "edit", "delete", "close", "reopen", "lock", "unlock", "pin", "unpin", "transfer"}
    if not args or args[0] not in reads | mutations:
        deny("unsupported discussion subcommand")
    if args[0] in reads:
        return
    _, repos, _, _, _ = selectors(args[1:])
    require_owned_repositories(repos, [], "discussion")


def validate_label(args):
    if not args or args[0] not in {"list", "create", "edit", "delete", "clone"}:
        deny("unsupported label subcommand")
    if args[0] == "list":
        return
    positional, repos, _, _, _ = selectors(args[1:])
    if args[0] == "clone":
        candidates = positional_repos(positional, "repo")
        if repos:
            if len(candidates) != 1 or len(repos) != 1:
                deny("label clone requires an explicit source and destination repository")
            require_owned_repositories(repos, positional, "repo", 2)
        else:
            require_owned_repositories([], positional, "repo", 2)
        return
    require_owned_repositories(repos, [], "label")


def validate_release(args):
    reads = {"download", "list", "view", "verify", "verify-asset"}
    mutations = {"create", "delete", "delete-asset", "edit", "upload"}
    if not args or args[0] not in reads | mutations:
        deny("unsupported release subcommand")
    if args[0] in reads:
        return
    _, repos, _, _, _ = selectors(args[1:])
    require_owned_repositories(repos, [], "release")


def validate_secret_or_variable(args, family):
    if not args or args[0] not in {"list", "set", "delete"}:
        deny(f"unsupported {family} subcommand")
    if args[0] == "list":
        return
    _, repos, owners, users, _ = selectors(args[1:])
    if len(repos) + len(owners) + len(users) != 1:
        deny(f"{family} mutations require exactly one explicit repository, organization, or user scope")
    for repo in repos:
        owned_repo(repo)
    require_owned_owner_flags(owners)


def validate_ruleset(args):
    if args and args[0] in {"check", "list", "view"}:
        return
    _, repos, _, _, _ = selectors(args[1:] if args else [])
    require_owned_repositories(repos, [], "ruleset")


def validate_project(args):
    reads = {"list", "view", "field-list", "item-list"}
    mutations = {
        "close", "copy", "create", "delete", "edit", "field-create", "field-delete", "item-add",
        "item-archive", "item-create", "item-delete", "item-edit", "link", "mark-template", "unlink",
    }
    if not args or args[0] not in reads | mutations:
        deny("unsupported project subcommand")
    if args[0] in reads:
        return
    _, repos, owners, _, _ = selectors(args[1:])
    if len(owners) != 1:
        deny("project mutations require exactly one explicit --owner")
    if owners[0] != "@me":
        owned_owner(owners[0])
    if args[0] in {"link", "unlink"}:
        if len(repos) != 1:
            deny("project link and unlink require exactly one explicit -R/--repo")
        owned_repo(repos[0])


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
        "body": ("-f", "--raw-field", "-F", "--field"), "input": ("--input",),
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
    method = parsed.get("method", ["POST" if parsed.get("body") or parsed.get("input") else "GET"])[0]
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
            if len(parts) == 4 and parts[3].lower() == "forks":
                if parsed.get("input"):
                    deny("REST fork destinations cannot be checked when --input is used")
                for field in parsed.get("body", []):
                    key, separator, value = field.partition("=")
                    if separator and key.lower() == "organization":
                        owned_owner(value)
                return
            if len(parts) < 3:
                deny("REST mutations require an owned repos/OWNER/REPO endpoint")
            owned_repo("/".join(parts[1:3]))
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
        "discussion",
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
    elif args[0] == "issue":
        validate_issue(args[1:])
    elif args[0] == "repo":
        validate_repo(args[1:])
    elif args[0] == "workflow":
        validate_workflow(args[1:])
    elif args[0] == "discussion":
        validate_discussion(args[1:])
    elif args[0] == "label":
        validate_label(args[1:])
    elif args[0] == "release":
        validate_release(args[1:])
    elif args[0] == "secret":
        validate_secret_or_variable(args[1:], "secret")
    elif args[0] == "variable":
        validate_secret_or_variable(args[1:], "variable")
    elif args[0] == "ruleset":
        validate_ruleset(args[1:])
    elif args[0] == "project":
        validate_project(args[1:])
    os.execv(backend, [backend, *args])


if __name__ == "__main__":
    try:
        main()
    except (ValueError, OSError) as error:
        print(f"gh cli wrapper: {error}", file=sys.stderr)
        sys.exit(1)
