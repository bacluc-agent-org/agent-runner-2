import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
FAKE = '''#!/usr/bin/env python3
import json, os, sys
from pathlib import Path
if sys.argv[1:] == ["alias", "list"]:
    print(os.environ.get("TEST_ALIASES", ""), end="")
    sys.exit(int(os.environ.get("TEST_ALIAS_STATUS", "0")))
with Path(os.environ["TEST_LOG"]).open("a") as log:
    log.write(json.dumps(sys.argv[1:]) + "\\n")
print(json.dumps({"argv": sys.argv[1:], "stdin": sys.stdin.read()}))
print("backend stderr", file=sys.stderr)
sys.exit(int(os.environ.get("TEST_STATUS", "0")))
'''


def prepare_backend(directory):
    backend = directory / "bin" / "gh"
    backend.parent.mkdir(parents=True, exist_ok=True)
    backend.write_text(FAKE)
    backend.chmod(0o755)
    return backend


def verify_installed():
    with tempfile.TemporaryDirectory() as directory:
        env = dict(os.environ, TEST_LOG=str(Path(directory) / "log"), TEST_STATUS="23")
        log = Path(env["TEST_LOG"])
        for repo in ("BaClUc-AgEnT/ecamp3", "bacluc-agent-org/r"):
            for argv in (
                ["pr", "create", "-R", repo, "--body-file", "-"],
                ["issue", "comment", "1", "-R", repo, "--body-file", "-"],
                ["pr", "comment", "1", "-R", repo, "--body-file", "-"],
            ):
                result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *argv],
                                        cwd=directory, env=env, input="body from stdin",
                                        capture_output=True, text=True)
                assert result.returncode == 23, result.stderr
                assert json.loads(result.stdout) == {"argv": argv, "stdin": "body from stdin"}
                assert result.stderr == "backend stderr\n"
                log.unlink()
        result = subprocess.run(["bash", "-c", 'gh pr create -R ecamp/ecamp3 --base devel --head bacluc-agent:issue-221-move-doctrine-validate-to-required-ci'],
                                cwd=directory, env=env, capture_output=True, text=True)
        assert result.returncode != 0
        assert "gh cli wrapper:" in result.stderr
        assert not log.exists()
        for denied in ("gh pr create -R ecamp/ecamp3 --repo ecamp/ecamp3",
                       "gh pr create -R bacluc-agent-orgevil/r",
                       "gh pr create --repo ecamp/ecamp3 --base devel --head bacluc-agent:issue-221-move-doctrine-validate-to-required-ci",
                       "gh issue comment 1 -R ecamp/ecamp3 --body report",
                       "gh issue comment 1 -R BacLuc-evil/r --body report",
                       "gh issue edit https://github.com/ecamp/ecamp3/issues/1 --title report",
                       "gh pr comment 1 -R ecamp/ecamp3 --body report",
                       "gh pr comment 1 -R evil.com/BacLuc/r --body report",
                       "gh pr edit https://github.com/ecamp/ecamp3/pull/1 --title report",
                       "gh api repos/ecamp/ecamp3/discussions/1/comments -XPOST -fbody=report"):
            result = subprocess.run(["bash", "-c", denied], cwd=directory, env=env,
                                    capture_output=True, text=True)
            assert result.returncode != 0, denied
            assert "gh cli wrapper:" in result.stderr, denied
            assert not log.exists(), denied
        marker = Path(directory) / "report.md"
        marker.write_text("<!-- agent-progress -->\n\n### Management summary\n")
        denied = ["issue", "edit", "1", "-R", "bacluc-agent-org/r", "--body-file", str(marker)]
        result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *denied],
                                cwd=directory, env=env, input="", capture_output=True, text=True)
        assert result.returncode != 0, result.stdout
        assert "gh cli wrapper:" in result.stderr
        assert not log.exists()
        allowed = ["issue", "edit", "1", "-R", "bacluc-agent-org/r", "--body", "## Goal\nkeep"]
        result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *allowed],
                                cwd=directory, env=env, input="", capture_output=True, text=True)
        assert result.returncode == 23, result.stderr
        assert json.loads(result.stdout) == {"argv": allowed, "stdin": ""}
    print("Installed composite wrapper: forwarding and historical denial passed")


class CliWrapperTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.backend = prepare_backend(self.directory)
        self.env = dict(os.environ, RUNNER_TEMP=str(self.directory),
                        GITHUB_PATH=str(self.directory / "path"),
                        PATH=f"{self.backend.parent}:{os.environ['PATH']}",
                        TEST_LOG=str(self.directory / "log"), GH_HOST="github.com")
        result = subprocess.run(["bash", str(ROOT / "scripts/install-gh-cli-wrapper.sh")],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.env["PATH"] = f"{(self.directory / 'path').read_text().strip()}:{self.env['PATH']}"

    def call(self, argv, allowed=True, stdin="payload\n", **env):
        log = Path(self.env["TEST_LOG"])
        log.unlink(missing_ok=True)
        result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *argv],
                                cwd="/tmp", env=dict(self.env, **env), input=stdin,
                                capture_output=True, text=True)
        if allowed:
            self.assertEqual(result.returncode, int(env.get("TEST_STATUS", "0")), result.stderr)
            self.assertEqual(json.loads(result.stdout), {"argv": argv, "stdin": stdin})
            self.assertEqual(result.stderr, "backend stderr\n")
            self.assertEqual(log.read_text().splitlines(), [json.dumps(argv)])
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("gh cli wrapper:", result.stderr)
            self.assertFalse(log.exists(), result.stdout)
        return result

    def test_creation(self):
        self.call(["pr", "create", "-R", "ecamp/ecamp3", "--base", "devel", "--head",
                   "bacluc-agent:issue-221-move-doctrine-validate-to-required-ci"], False)
        self.call(["pr", "create", "-R", "bacluc-agent-org/r"])
        for command in ("create", "new"):
            for repo in ("BacLuc/r", "BaClUc-AgEnT/r", "github.com/BacLuc/r", "https://github.com/BacLuc/r"):
                for flags in (["-R", repo], ["-R" + repo], ["-R=" + repo], ["--repo", repo], ["--repo=" + repo]):
                    self.call(["pr", command, *flags, "--title", "--repo=outsider/r", "--body", "-Rbad/r"])
            for flags in ([], ["-R", "outsider/r"], ["-R", "BacLuc-evil/r"],
                          ["-R", "evil.com/BacLuc/r"], ["-R", "BacLuc/r", "--repo", "BacLuc/r"],
                          ["-R", "ecamp/ecamp3", "--repo", "ecamp/ecamp3"], ["--repo", "ecamp/ecamp3"],
                          ["--body", "--repo=BacLuc/r"], ["--title=-RBacLuc/r"],
                          ["-R", "BacLuc/r", "--unknown"], ["-R"], ["--", "-R", "BacLuc/r"]):
                self.call(["pr", command, *flags], False)
        self.call(["pr", "-RBacLuc/r", "create", "--body=-Rbad/r"])
        self.call(["pr", "create", "-RBacLuc/r"], False, GH_HOST="evil.com")

    def test_api(self):
        for endpoint in ("repos/ecamp/ecamp3/pulls", "/repos/ecamp/ecamp3/pulls", "https://api.github.com/repos/ecamp/ecamp3/pulls"):
            for flags in (["-X", "POST"], ["--method=POST"], ["-XPOST"], ["-f", "title=test"], ["-Ftitle=test"], ["--input", "-"]):
                self.call(["api", endpoint, *flags], False)
                self.call(["api", endpoint.replace("ecamp/ecamp3", "BaClUc-AgEnT/r"), *flags])
            self.call(["api", endpoint])
            self.call(["api", endpoint, "-XGET", "-f", "q=hello"])
        for endpoint in ("graphql", "/graphql", "https://api.github.com/graphql", "repos/{owner}/{repo}/pulls",
                         "repos/ecamp/ecamp3/pulls/", "repos/BacLuc/r/../r/pulls", "repos/BacLuc/r/%70ulls",
                         "repos/BacLuc/r//pulls", "repos/BacLuc/r/pulls?x=1", "https://evil.com/repos/BacLuc/r/pulls",
                         "https://api.github.com//repos/BacLuc/r/pulls", "repositories/123/pulls",
                         "api/v3/repos/BacLuc/r/pulls"):
            self.call(["api", endpoint, "--input=-"], False)
        for flags in (["--hostname", "evil.com"], ["--hostname=github.com", "--hostname=github.com"],
                      ["-XPOST", "-XGET"], ["-HHost:evil.com"], ["-HX-HTTP-Method-Override:POST"],
                      ["--unknown"], ["repos/BacLuc/r/pulls"]):
            self.call(["api", "repos/ecamp/ecamp3/pulls", *flags], False)
        self.call(["api", "repos/BacLuc/r/pulls/", "-X", "POST", "-f", "title=test"])
        self.call(["api", "repos/BacLuc/r/contents/", "--jq", ".[].name"])
        self.call(["api", "graphql", "-XGET"], False)
        self.call(["api", "repos/BacLuc/r/pulls", "-f", "body=--hostname=evil.com", "--hostname=github.com"])

    def test_revert(self):
        for argv in (
            ["pr", "revert", "123", "-R", "ecamp/ecamp3", "--title", "Revert change", "--body", "Revert change"],
            ["pr", "-R", "ecamp/ecamp3", "revert", "123"],
            ["pr", "--repo=ecamp/ecamp3", "revert", "123"],
            ["pr", "revert", "https://github.com/ecamp/ecamp3/pull/123"],
            ["pr", "revert", "123"],
            ["pr", "revert", "123", "-R", "BacLuc/r", "-R", "ecamp/ecamp3"],
            ["pr", "revert", "-R", "BacLuc/r"],
            ["pr", "revert", "--help"],
            ["pr", "revert", "123", "-R", "BacLuc/r", "--unknown"],
            ["api", "repos/ecamp/ecamp3/pulls/123/reverts", "-XPOST"],
            ["api", "repos/ecamp/ecamp3/pulls/123/reverts", "-f", "title=test"],
        ):
            self.call(argv, False)
        for argv in (
            ["pr", "revert", "123", "-R", "BaClUc-AgEnT/r", "--title", "Revert change", "--body", "Revert change"],
            ["pr", "revert", "https://github.com/BacLuc/r/pull/123"],
            ["pr", "-R", "BacLuc/r", "revert", "123"],
            ["api", "repos/BacLuc/r/pulls/123/reverts", "-XPOST"],
            ["api", "repos/ecamp/ecamp3/pulls/123/reverts", "-XGET"],
        ):
            self.call(argv)

    def test_merge(self):
        for argv in (
            ["pr", "merge", "123"],
            ["pr", "merge", "123", "-R", "ecamp/ecamp3"],
            ["pr", "merge", "https://github.com/ecamp/ecamp3/pull/123"],
            ["pr", "merge", "123", "-R", "BacLuc/r", "-R", "BacLuc/r"],
            ["pr", "merge", "123", "-R", "ecamp/ecamp3", "--unknown"],
        ):
            self.call(argv, False)
        for argv in (
            ["pr", "merge", "123", "-R", "BacLuc/r", "--admin"],
            ["pr", "merge", "https://github.com/bacluc-agent/r/pull/123", "--auto"],
        ):
            self.call(argv)

    def test_issue_mutations(self):
        for argv in (
            ["issue", "comment", "234", "-R", "ecamp/ecamp3", "--body", "x"],
            ["issue", "comment", "https://github.com/ecamp/ecamp3/issues/1", "--body", "x"],
            ["issue", "comment", "234", "--body", "x"],
            ["issue", "comment", "234", "-R", "BacLuc/r", "-R", "BacLuc/r"],
            ["issue", "comment", "234", "-R", "BacLuc-evil/r"],
            ["issue", "comment", "234", "-R", "evil.com/BacLuc/r"],
            ["issue", "comment", "234", "-R", "github.com/ecamp/ecamp3"],
            ["issue", "comment", "234", "-R", "BacLuc/r", "--unknown"],
            ["issue", "comment"],
            ["issue", "comment", "234", "235", "-R", "BacLuc/r"],
            ["issue", "edit", "1", "--title", "x"],
            ["issue", "edit", "1", "https://github.com/ecamp/ecamp3/issues/2", "-R", "BacLuc/r"],
            ["issue", "edit", "https://github.com/ecamp/ecamp3/issues/1", "--title", "x"],
            ["issue", "close", "1", "-R", "ecamp/ecamp3", "--comment", "bye"],
            ["issue", "reopen", "1", "-R", "ecamp/ecamp3"],
            ["issue", "lock", "1", "-R", "ecamp/ecamp3"],
            ["issue", "unlock", "1", "-R", "ecamp/ecamp3"],
            ["issue", "pin", "1", "-R", "ecamp/ecamp3"],
            ["issue", "unpin", "1", "-R", "ecamp/ecamp3"],
            ["issue", "transfer", "1", "ecamp/ecamp3", "-R", "BacLuc/r"],
            ["issue", "transfer", "1", "evil.com/BacLuc/r", "-R", "BacLuc/r"],
            ["issue", "develop", "1", "--branch-repo", "ecamp/ecamp3", "-R", "BacLuc/r"],
            ["issue", "delete", "1", "-R", "ecamp/ecamp3", "--yes"],
            ["issue", "create", "-R", "ecamp/ecamp3", "--title", "x", "--body", "y"],
            ["issue", "new", "-R", "BacLuc-evil/r", "--title", "x"],
            ["issue", "create", "--title", "x"],
            ["issue", "create", "-R", "BacLuc/r", "-R", "BacLuc/r"],
            ["issue", "artifact", "list", "1", "-R", "BacLuc/r"],
            ["issue", "bogus", "1"],
        ):
            self.call(argv, False)
        for argv in (
            ["issue", "view", "1", "-R", "ecamp/ecamp3"],
            ["issue", "list", "-R", "ecamp/ecamp3"],
            ["issue", "status", "-R", "ecamp/ecamp3"],
            ["issue", "comment", "234", "-R", "BacLuc/r", "--body", "hi"],
            ["issue", "comment", "234", "-RBacLuc/r", "-b", "hi"],
            ["issue", "comment", "234", "--repo=BacLuc/r", "--body-file", "-"],
            ["issue", "comment", "https://github.com/BaClUc-AgEnT/r/issues/1", "--body", "hi"],
            ["issue", "comment", "1", "-R", "bacluc-agent-org/r", "--attach", "x.png#alt",
             "--edit-last", "--create-if-none", "--yes"],
            ["issue", "edit", "1", "2", "-R", "BacLuc/r", "--add-label", "bug",
             "--remove-label", "wontfix", "--title", "x"],
            ["issue", "edit", "https://github.com/BacLuc/r/issues/1", "--body-file", "-"],
            ["issue", "close", "1", "-R", "BacLuc/r", "--comment", "done", "--reason", "completed"],
            ["issue", "reopen", "1", "-R", "BacLuc/r", "--comment", "again"],
            ["issue", "lock", "1", "-R", "BacLuc/r", "--reason", "spam"],
            ["issue", "unlock", "1", "-R", "BacLuc/r"],
            ["issue", "pin", "1", "-R", "BacLuc/r"],
            ["issue", "unpin", "1", "-R", "BacLuc/r"],
            ["issue", "transfer", "1", "bacluc-agent/r", "-R", "BacLuc/r"],
            ["issue", "develop", "1", "--branch-repo", "bacluc-agent/r", "-R", "BacLuc/r",
             "--base", "main", "-n", "x", "-c"],
            ["issue", "delete", "1", "-R", "BacLuc/r", "--yes"],
            ["issue", "create", "-R", "BacLuc/r", "--title", "x", "--body", "y"],
            ["issue", "new", "--repo=BaClUc/r", "--title", "x"],
            ["issue", "-RBacLuc/r", "comment", "1", "--body", "hi"],
        ):
            self.call(argv)

    def test_progress_report_issue_body(self):
        report = "<!-- agent-progress -->\n\n### Management summary\nrun report\n"
        heading = "### Management summary\nrun report\n"
        tenth = "\n".join([f"line {index}" for index in range(1, 10)] + [heading])
        eleventh = "\n".join([f"line {index}" for index in range(1, 11)] + [heading])
        clean = "## Goal\nkeep the body\n"
        bom = "\ufeff"
        directory = self.directory / "bodies"
        directory.mkdir()
        marker_file = directory / "marker.md"
        marker_file.write_text(report)
        bom_heading_file = directory / "bom-heading.md"
        bom_heading_file.write_text(bom + heading)
        report_json = directory / "report.json"
        report_json.write_text(json.dumps({"body": report}))
        clean_json = directory / "clean.json"
        clean_json.write_text(json.dumps({"body": clean}))
        invalid_json = directory / "invalid.json"
        invalid_json.write_text("{")
        list_json = directory / "list.json"
        list_json.write_text(json.dumps([report]))
        number_json = directory / "number.json"
        number_json.write_text(json.dumps({"body": 1}))
        for argv in (
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", report],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body-file", str(marker_file)],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body-file", "-"],
            ["issue", "edit", "1", "-R", "BacLuc/r", "-F-"],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", heading],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", bom + report],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body-file", str(bom_heading_file)],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", tenth],
            ["issue", "create", "-R", "BacLuc/r", "--title", "x", "--body-file", str(marker_file)],
            ["issue", "new", "-R", "BacLuc/r", "--body", report],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", "<!-- agent-progress: x -->"],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "-F", f"body=@{marker_file}"],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "-f", f"body=@{marker_file}"],
            ["api", "repos/BacLuc/r/issues", "-f", f"body={report}"],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", str(report_json)],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "-F", "body=@-"],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", str(invalid_json)],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", str(list_json)],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", str(number_json)],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body-file", str(directory / "missing.md")],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body-file", str(directory)],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "-F", "body=@"],
        ):
            self.call(argv, False, stdin=report)
        self.call(["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", "-"], False,
                  stdin=report_json.read_text())
        denied = self.call(["issue", "edit", "1", "-R", "BacLuc/r", "--body", report], False)
        self.assertIn("repos/<owner>/<repo>/issues/comments/<id>", denied.stderr)
        self.assertIn("only when the task asks", denied.stderr)
        for argv in (
            ["api", "-XPATCH", "repos/BacLuc/r/issues/comments/1", "-F", f"body=@{marker_file}"],
            ["api", "repos/BacLuc/r/issues/1/comments", "-XPOST", "-f", f"body=@{marker_file}"],
            ["issue", "comment", "1", "-R", "BacLuc/r", "--body-file", str(marker_file)],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", clean],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", bom + clean],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body",
             "mention `<!-- agent-progress -->` inline"],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--add-label", "bug"],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", str(clean_json)],
            ["api", "repos/BacLuc/r/issues/1", "-XGET"],
            ["api", "repos/BacLuc/r/issues/1", "-XPATCH", "-F", "body=clean"],
            ["issue", "edit", "1", "-R", "BacLuc/r", "--body", eleventh],
        ):
            self.call(argv)
        self.call(["issue", "edit", "1", "-R", "BacLuc/r", "--body-file", "-"], stdin=clean,
                  TEST_STATUS="17")
        self.call(["api", "repos/BacLuc/r/issues/1", "-XPATCH", "--input", "-"],
                  stdin=clean_json.read_text())

    def test_pr_mutations(self):
        for argv in (
            ["pr", "comment", "1", "-R", "ecamp/ecamp3", "--body", "x"],
            ["pr", "comment", "1", "--body", "x"],
            ["pr", "comment", "https://github.com/ecamp/ecamp3/pull/1", "--body", "x"],
            ["pr", "comment", "1", "-R", "BacLuc/r", "-R", "BacLuc/r"],
            ["pr", "comment", "1", "-R", "BacLuc-evil/r", "--body", "x"],
            ["pr", "edit", "1", "-R", "ecamp/ecamp3", "--title", "x"],
            ["pr", "edit", "1", "--title", "x"],
            ["pr", "edit", "https://github.com/ecamp/ecamp3/pull/1", "--add-label", "bug"],
            ["pr", "review", "1", "-R", "ecamp/ecamp3", "--approve", "--body", "x"],
            ["pr", "review", "1", "--body", "x"],
            ["pr", "close", "1", "-R", "ecamp/ecamp3", "-c", "bye"],
            ["pr", "reopen", "1", "-R", "ecamp/ecamp3"],
            ["pr", "lock", "1", "-R", "ecamp/ecamp3"],
            ["pr", "unlock", "1", "-R", "ecamp/ecamp3"],
            ["pr", "ready", "1", "-R", "ecamp/ecamp3", "--undo"],
            ["pr", "update-branch", "1", "-R", "ecamp/ecamp3", "--rebase"],
            ["pr", "comment", "1", "-R", "BacLuc/r", "--unknown"],
            ["pr", "bogus", "1", "-R", "BacLuc/r"],
        ):
            self.call(argv, False)
        for argv in (
            ["pr", "view", "10800", "-R", "ecamp/ecamp3"],
            ["pr", "list", "-R", "ecamp/ecamp3"],
            ["pr", "checks", "1", "-R", "ecamp/ecamp3"],
            ["pr", "diff", "1", "-R", "ecamp/ecamp3"],
            ["pr", "checkout", "1", "-R", "ecamp/ecamp3"],
            ["pr", "comment", "1", "-R", "BaClUc/r", "--body", "x"],
            ["pr", "comment", "1", "-R", "BacLuc/r", "--body-file", "-"],
            ["pr", "comment", "https://github.com/bacluc-agent/r/pull/1", "--body", "x"],
            ["pr", "comment", "-R", "BacLuc/r", "--body", "x"],
            ["pr", "comment", "feature/branch", "-R", "BacLuc/r", "--body", "x"],
            ["pr", "edit", "1", "-R", "BacLuc/r", "--add-reviewer", "@me",
             "--remove-label", "x", "--title", "y"],
            ["pr", "edit", "https://github.com/BacLuc/r/pull/1", "--body-file", "-"],
            ["pr", "review", "1", "-R", "BacLuc/r", "--approve", "--body", "ok"],
            ["pr", "close", "1", "-R", "BacLuc/r", "-c", "done", "-d"],
            ["pr", "reopen", "1", "-R", "BacLuc/r", "-c", "again"],
            ["pr", "lock", "1", "-R", "BacLuc/r", "-r", "spam"],
            ["pr", "unlock", "1", "-R", "BacLuc/r"],
            ["pr", "ready", "1", "-R", "BacLuc/r", "--undo=false"],
            ["pr", "update-branch", "1", "-R", "BacLuc/r", "--rebase=false"],
        ):
            self.call(argv)

    def test_discussion_comments(self):
        for argv in (
            ["api", "repos/ecamp/ecamp3/discussions/1/comments", "-XPOST", "-fbody=x"],
            ["api", "repos/ecamp/ecamp3/discussions/1/comments", "-fbody=x"],
            ["api", "repos/ecamp/ecamp3/discussions/comments/1", "-XPATCH", "-fbody=x"],
            ["api", "repos/ecamp/ecamp3/discussions/comments/1", "-XDELETE"],
        ):
            self.call(argv, False)
        for argv in (
            ["api", "repos/BacLuc/r/discussions/1/comments", "-XPOST", "-fbody=x"],
            ["api", "repos/BacLuc/r/discussions/comments/1", "-XPATCH", "-fbody=x"],
            ["api", "repos/ecamp/ecamp3/discussions/1/comments"],
            ["api", "repos/ecamp/ecamp3/discussions/1"],
        ):
            self.call(argv)

    def test_other_calls_and_aliases(self):
        for argv in (["pr", "view", "10800", "-R", "ecamp/ecamp3"], ["search", "issues", "test"],
                     ["repo", "fork", "ecamp/ecamp3", "--org", "bacluc-agent"],
                     ["workflow", "run", "ci.yml", "--ref", "issue-234"],
                      ["api", "repos/BacLuc/r/issues/1/comments", "-fbody=test"],
                      ["api", "repos/BacLuc/r/issues/comments/1", "-XPATCH", "-fbody=test"],
                      ["api", "repos/ecamp/ecamp3/forks", "-XPOST"],
                     ["api", "search/issues", "-XGET", "-fq=repo:ecamp/ecamp3"],
                     ["api", "repos/ecamp/ecamp3/actions/workflows/ci.yml/dispatches", "-fref=main"]):
            self.call(argv, TEST_STATUS="17")
        for argv in (
            ["issue", "comment", "234", "-R", "outsider/r", "--body", "pr create"],
            ["api", "repos/ecamp/ecamp3/issues/1/comments", "-XPOST", "-fbody=test"],
            ["api", "repos/ecamp/ecamp3/git/refs", "-XPOST", "-fref=refs/heads/x"],
            ["api", "user/repos", "-XPOST", "-fname=test"],
        ):
            self.call(argv, False)
        for argv in (["alias", "set", "p", "pr create"], ["extension", "exec", "p"], ["extensions", "exec", "p"],
                     ["custom"], ["--repo=BacLuc/r", "pr", "create"]):
            self.call(argv, False)
        self.call(["pr", "view"], False, TEST_ALIASES="pr: !echo bypass\n")
        self.call(["pr", "view"], False, TEST_ALIAS_STATUS="1")
        self.call(["pr", "view"], TEST_ALIASES="co: pr checkout\n")

    def test_subsequent_step_probe(self):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--verify-installed"],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_installer_recursion_and_missing_backend(self):
        result = subprocess.run(["bash", str(ROOT / "scripts/install-gh-cli-wrapper.sh")],
                                env=self.env, capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gh cli wrapper:", result.stderr)
        self.backend.unlink()
        self.call(["pr", "view"], False)
        empty = self.directory / "empty"
        empty.mkdir()
        result = subprocess.run(["/bin/bash", str(ROOT / "scripts/install-gh-cli-wrapper.sh")],
                                env=dict(self.env, PATH=str(empty)), capture_output=True, text=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("gh cli wrapper:", result.stderr)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--prepare-backend":
        print(prepare_backend(Path(sys.argv[2])).parent)
    elif sys.argv[1:] == ["--verify-installed"]:
        verify_installed()
    else:
        unittest.main()
