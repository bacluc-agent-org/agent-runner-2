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
            argv = ["pr", "create", "-R", repo, "--body-file", "-"]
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
                       "gh pr create --repo ecamp/ecamp3 --base devel --head bacluc-agent:issue-221-move-doctrine-validate-to-required-ci"):
            result = subprocess.run(["bash", "-c", denied], cwd=directory, env=env,
                                    capture_output=True, text=True)
            assert result.returncode != 0, denied
            assert "gh cli wrapper:" in result.stderr, denied
            assert not log.exists(), denied
        forwarded = ["api", "repos/ecamp/ecamp3/forks", "-XPOST"]
        result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *forwarded],
                                cwd=directory, env=env, input="", capture_output=True, text=True)
        assert result.returncode == 23, result.stderr
        assert json.loads(result.stdout) == {"argv": forwarded, "stdin": ""}
        assert result.stderr == "backend stderr\n"
        assert log.read_text().splitlines() == [json.dumps(forwarded)]
        print("Installed wrapper probe: api repos/ecamp/ecamp3/forks -XPOST — FORWARDED")
        log.unlink()
        for denied in (
            ["api", "repos/ecamp/ecamp3/forks", "-XPOST", "-forganization=outsider-org"],
            ["issue", "comment", "1", "-R", "ecamp/ecamp3", "--body", "x"],
        ):
            result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *denied],
                                    cwd=directory, env=env, capture_output=True, text=True)
            assert result.returncode != 0, denied
            assert "gh cli wrapper:" in result.stderr, denied
            assert not log.exists(), denied
            probe = " ".join(denied)
            print(f"Installed wrapper probe: {probe} — DENIED")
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

    def call(self, argv, allowed=True, **env):
        log = Path(self.env["TEST_LOG"])
        log.unlink(missing_ok=True)
        result = subprocess.run(["bash", "-c", 'exec gh "$@"', "test", *argv],
                                cwd="/tmp", env=dict(self.env, **env), input="payload\n",
                                capture_output=True, text=True)
        if allowed:
            self.assertEqual(result.returncode, int(env.get("TEST_STATUS", "0")), result.stderr)
            self.assertEqual(json.loads(result.stdout), {"argv": argv, "stdin": "payload\n"})
            self.assertEqual(result.stderr, "backend stderr\n")
            self.assertEqual(log.read_text().splitlines(), [json.dumps(argv)])
        else:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("gh cli wrapper:", result.stderr)
            self.assertFalse(log.exists(), result.stdout)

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

    def test_api_forks_destination_denied(self):
        endpoint = "repos/ecamp/ecamp3/forks"
        for argv in (
            ["api", endpoint, "-XPOST", "-forganization=outsider-org"],
            ["api", endpoint, "-XPOST", "-Forganization=evil-org"],
            ["api", endpoint, "-XPOST", "--field=organization=outsider-org"],
            ["api", endpoint, "-XPOST", "--field=Organization=evil"],
            ["api", endpoint, "-XPOST", "-forganization=BacLuc", "-forganization=outsider-org"],
            ["api", endpoint, "-XPOST", "-forganization="],
            ["api", endpoint, "-XPOST", "--input", "-"],
        ):
            self.call(argv, False)

    def test_api_forks_destination_allowed(self):
        endpoint = "repos/ecamp/ecamp3/forks"
        for argv in (
            ["api", endpoint, "-XPOST"],
            ["api", endpoint, "-XPOST", "-forganization=BacLuc"],
            ["api", endpoint, "-XPOST", "-F", "organization=BacLuc"],
            ["api", endpoint, "-XPOST", "-forganization=bacluc-agent-org"],
            ["api", endpoint, "-XPOST", "-forganization=BaClUc-AgEnT"],
        ):
            self.call(argv)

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

    def test_other_calls_and_aliases(self):
        for argv in (["pr", "view", "10800", "-R", "ecamp/ecamp3"], ["search", "issues", "test"],
                     ["repo", "fork", "ecamp/ecamp3", "--org", "bacluc-agent"],
                     ["api", "repos/BacLuc/r/issues/1/comments", "-fbody=test"],
                     ["api", "repos/BacLuc/r/issues/comments/1", "-XPATCH", "-fbody=test"],
                     ["api", "repos/ecamp/ecamp3/forks", "-XPOST"],
                     ["api", "search/issues", "-XGET", "-fq=repo:ecamp/ecamp3"]):
            self.call(argv, TEST_STATUS="17")
        for argv in (["issue", "comment", "234", "-R", "outsider/r", "--body", "pr create"],
                     ["workflow", "run", "ci.yml", "--ref", "issue-234"],
                     ["api", "repos/ecamp/ecamp3/actions/workflows/ci.yml/dispatches", "-fref=main"]):
            self.call(argv, False)
        for argv in (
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

    def test_issue_mutations_require_owned_repositories(self):
        for argv in (
            ["issue", "create"],
            ["issue", "create", "--repo", ""],
            ["issue", "create", "--type", "BacLuc/r"],
            ["issue", "create", "-R", "outsider/r"],
            ["issue", "comment", "1", "-Routsider/r", "--body", "x"],
            ["issue", "edit", "1", "--repo=outsider/r"],
            ["issue", "comment", "https://github.com/outsider/r/issues/1", "--body", "x"],
            ["issue", "comment", "https://github.com.evil.tld/outsider/r/issues/1", "--body", "x", "-R", "BacLuc/r"],
            ["issue", "transfer", "1", "BacLuc-evil/r", "-R", "BacLuc/source"],
            ["issue", "unexpected"],
        ):
            self.call(argv, False)
        self.call(["issue", "create"], False, GH_REPO="BacLuc/r")
        for owner in ("BacLuc", "BaClUc-AgEnT", "bacluc-agent-org"):
            self.call(["issue", "create", "-R", f"{owner}/r"])
            self.call(["issue", "comment", "https://github.com/{}/r/issues/1".format(owner), "--body", "x"])
        self.call(["issue", "list", "-R", "outsider/r"])
        self.call(["issue", "view", "1", "-R", "outsider/r"])
        self.call(["issue", "transfer", "1", "BacLuc/destination", "-R", "BacLuc/source"])

    def test_other_family_mutations_require_owned_selectors(self):
        for argv in (
            ["repo", "fork", "outsider/r", "--org", "outsider"],
            ["repo", "delete", "outsider/r"],
            ["repo", "archive", "outsider/r"],
            ["repo", "rename", "new-name", "-R", "outsider/r"],
            ["repo", "edit", "-Routsider/r"],
            ["repo", "create", "name", "--org", "outsider"],
            ["repo", "create", "name", "--org", "bacluc-agent", "--template", "not-a-repo"],
            ["repo", "create", "name", "--org", "bacluc-agent", "-p", "not-a-repo"],
            ["repo", "fork", "https://evil.example/outsider/r", "--org", "bacluc-agent"],
            ["workflow", "run", "ci.yml", "-R", "outsider/r"],
            ["workflow", "enable", "ci.yml", "--repo=outsider/r"],
            ["workflow", "disable", "ci.yml", "-R", "outsider/r"],
            ["discussion", "create", "-R", "outsider/r"],
            ["discussion", "comment", "1", "-R", "outsider/r"],
            ["label", "create", "bug", "-R", "outsider/r"],
            ["label", "clone", "outsider/r", "BacLuc/r"],
            ["label", "clone", "outsider/r", "-R", "BacLuc/destination"],
            ["release", "create", "v1", "-R", "outsider/r"],
            ["release", "upload", "v1", "file.zip", "--repo", "outsider/r"],
            ["secret", "set", "TOKEN", "-R", "outsider/r"],
            ["secret", "delete", "TOKEN", "-o", "outsider"],
            ["secret", "set", "TOKEN"],
            ["variable", "set", "KEY", "-R", "outsider/r"],
            ["variable", "delete", "KEY", "--org", "outsider"],
            ["variable", "set", "KEY"],
            ["ruleset", "create", "--repo", "outsider/r"],
            ["project", "create", "--owner", "outsider"],
            ["api", "repos/outsider/r/actions/workflows/ci.yml/dispatches", "-fref=main"],
            ["repo", "unexpected"], ["workflow", "unexpected"], ["discussion", "unexpected"],
            ["label", "unexpected"], ["release", "unexpected"], ["secret", "unexpected"],
            ["variable", "unexpected"], ["project", "unexpected"],
        ):
            self.call(argv, False)
        for owner in ("BacLuc", "BaClUc-AgEnT", "bacluc-agent-org"):
            repo = f"{owner}/r"
            for argv in (
                ["repo", "delete", "-R", repo], ["workflow", "run", "ci.yml", "-R", repo],
                ["workflow", "enable", "ci.yml", "-R", repo],
                ["discussion", "create", "-R", repo], ["discussion", "comment", "1", "-R", repo],
                ["label", "create", "bug", "-R", repo], ["release", "create", "v1", "-R", repo],
                ["release", "upload", "v1", "file.zip", "-R", repo],
                ["secret", "set", "TOKEN", "-R", repo], ["secret", "delete", "TOKEN", "-R", repo],
                ["variable", "set", "KEY", "-R", repo], ["variable", "delete", "KEY", "-R", repo],
                ["label", "clone", f"{owner}/source", f"{owner}/target"],
                ["label", "clone", f"{owner}/source", "-R", f"{owner}/target"],
                ["repo", "create", f"{owner}/created"],
            ):
                self.call(argv)
            self.call(["api", f"repos/{repo}/actions/workflows/ci.yml/dispatches", "-fref=main"])
        self.call(["repo", "fork", "outsider/r", "--org", "bacluc-agent"])
        self.call(["secret", "set", "TOKEN", "-u", "some-user"])
        self.call(["variable", "delete", "KEY", "--user", "some-user"])
        self.call(["project", "create", "--owner", "@me"])
        self.call(["project", "create", "--owner", "BacLuc"])
        self.call(["secret", "set", "TOKEN", "-o", "BaClUc-AgEnT"])
        self.call(["variable", "delete", "KEY", "--org", "bacluc-agent-org"])
        self.call(["repo", "create", "created", "--org", "bacluc-agent", "--template", "outsider/template"])
        self.call(["repo", "create", "created", "--org", "bacluc-agent", "-p", "outsider/template"])
        self.call(["project", "link", "1", "--owner", "BacLuc", "-R", "BacLuc/r"])
        self.call(["project", "unlink", "1", "--owner", "@me", "-R", "bacluc-agent/r"])
        for argv in (
            ["repo", "view", "outsider/r"], ["workflow", "list", "-R", "outsider/r"],
            ["workflow", "view", "ci.yml", "-R", "outsider/r"],
            ["discussion", "list", "-R", "outsider/r"], ["discussion", "view", "1", "-R", "outsider/r"],
            ["label", "list", "-R", "outsider/r"], ["release", "list", "-R", "outsider/r"],
            ["release", "view", "v1", "-R", "outsider/r"], ["secret", "list", "-R", "outsider/r"],
            ["variable", "list", "-R", "outsider/r"], ["project", "list", "--owner", "outsider"],
            ["api", "repos/outsider/r/actions/workflows/ci.yml/dispatches", "-XGET"],
        ):
            self.call(argv)

    def test_subsequent_step_probe(self):
        result = subprocess.run([sys.executable, str(Path(__file__).resolve()), "--verify-installed"],
                                env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        for verdict in (
            "Installed wrapper probe: api repos/ecamp/ecamp3/forks -XPOST — FORWARDED",
            "Installed wrapper probe: api repos/ecamp/ecamp3/forks -XPOST -forganization=outsider-org — DENIED",
            "Installed wrapper probe: issue comment 1 -R ecamp/ecamp3 --body x — DENIED",
        ):
            self.assertIn(verdict, result.stdout)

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
