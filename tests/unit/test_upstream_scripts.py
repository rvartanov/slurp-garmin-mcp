"""The upstream scripts write to this fork only, never to the original project."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"

pytestmark = pytest.mark.skipif(
    not (shutil.which("bash") and shutil.which("git")), reason="needs bash and git"
)


@pytest.fixture
def run(tmp_path):
    """Run a script in a small repository that is one commit behind, with a gh that only takes notes."""
    repo, tools, log = tmp_path / "repo", tmp_path / "bin", tmp_path / "gh.log"
    repo.mkdir()
    tools.mkdir()
    gh = tools / "gh"
    gh.write_text(f'#!/bin/sh\necho "$GH_REPO $1 $2" >> "{log}"\n')
    gh.chmod(0o755)
    env = {
        "PATH": f"{tools}{os.pathsep}{os.environ['PATH']}",
        "HOME": str(tmp_path),
        "GIT_CONFIG_NOSYSTEM": "1",
    }
    commit = ["git", "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, env=env, check=True)
    subprocess.run([*commit, "one"], cwd=repo, env=env, check=True)
    subprocess.run([*commit, "two"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "update-ref", "refs/remotes/upstream/main", "HEAD"], cwd=repo, env=env, check=True)
    subprocess.run(["git", "reset", "-q", "--hard", "HEAD~1"], cwd=repo, env=env, check=True)

    def start(script, *args, **extra):
        result = subprocess.run(
            ["bash", str(SCRIPTS / script), *args],
            cwd=repo, env=env | extra, capture_output=True, text=True, timeout=30,
        )
        return result.returncode, log.read_text().splitlines() if log.exists() else []

    return start


def test_issue_goes_to_the_fork(run):
    code, calls = run("check_upstream.sh", GITHUB_REPOSITORY="someone/fork")
    assert code == 0
    assert "someone/fork issue create" in calls
    assert all(call.startswith("someone/fork ") for call in calls)


@pytest.mark.parametrize("script, args", [("check_upstream.sh", ()), ("merge_upstream.sh", ("publish",))])
@pytest.mark.parametrize("target", [{}, {"GH_REPO": "taxuspt/Garmin_MCP"}])
def test_refuses_without_a_fork_to_write_to(run, script, args, target):
    assert run(script, *args, **target) == (2, [])


def test_dry_run_needs_no_target(run):
    assert run("check_upstream.sh", DRY_RUN="1") == (0, [])
