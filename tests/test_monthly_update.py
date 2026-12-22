"""scripts/monthly_update.sh, run for real against a throwaway copy of the repo and a local stand-in for
GitHub. A fake .venv/bin/python plays the update, revenue and test steps, so nothing is downloaded,
and everything (including done-markers) lives under pytest's tmp_path."""
import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "monthly_update.sh"

FAKE_PYTHON = """#!/bin/bash
# $2 is "quantbase" or "pytest"; $3 is "update" or "revenue"
case "$2" in quantbase) step=$3;; *) step=tests;; esac
echo "fake $step" >> "$FAKE_CALLS"
[ "${FAKE_FAIL:-}" = "$step" ] && { echo "fake $step failed"; exit 1; }
if [ "$step" = update ] && [ -n "${FAKE_NEW:-}" ]; then echo "$FAKE_NEW" > site/data/patterns.json; fi
exit 0
"""


def git(cwd, *args):
    return subprocess.run(["git", *args], cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("needs git")
    remote, work = tmp_path / "github.git", tmp_path / "work"
    git(tmp_path, "init", "-q", "--bare", "-b", "main", str(remote))
    git(tmp_path, "clone", "-q", str(remote), str(work))
    for k, v in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false")):
        git(work, "config", k, v)
    (work / "scripts").mkdir()
    shutil.copy(SCRIPT, work / "scripts" / "monthly_update.sh")
    (work / "site" / "data").mkdir(parents=True)
    (work / "site" / "data" / "patterns.json").write_text("v1\n")
    (work / ".gitignore").write_text("/data/\n.venv/\n")
    py = work / ".venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text(FAKE_PYTHON)
    py.chmod(0o755)
    git(work, "add", ".")
    git(work, "commit", "-q", "-m", "start")
    git(work, "push", "-q", "-u", "origin", "main")
    yield tmp_path, remote, work
    shutil.rmtree(tmp_path, ignore_errors=True)  # pytest keeps recent tmp dirs; leave no test markers behind


def run(tmp, work, today, **env):
    calls, notes = tmp / "calls.txt", tmp / "notes.txt"
    calls.write_text(""), notes.write_text("")
    e = {k: v for k, v in os.environ.items() if not k.startswith(("QUANTBASE_", "FAKE_", "DRY_RUN", "FORCE"))}
    e |= {"QUANTBASE_TODAY": today, "QUANTBASE_NOTIFY_LOG": str(notes), "FAKE_CALLS": str(calls), **env}
    r = subprocess.run(["bash", "scripts/monthly_update.sh"], cwd=work, env=e, capture_output=True, text=True)
    return r.returncode, calls.read_text().split("\n")[:-1], notes.read_text().strip(), r.stdout


def remote_log(remote):
    """Commit subjects on GitHub's main, newest first. Also checks no message carries a Co-Authored-By."""
    assert "co-authored-by" not in git(remote, "log", "--format=%B", "main").lower()
    return git(remote, "log", "--format=%s", "main").split("\n")


def test_dry_run_failure_retry_success_then_skip(repo):
    tmp, remote, work = repo
    done = work / "data" / "state" / "done-2027-01"

    # A dry run with new data: runs every step, changes site/data, commits nothing, isn't counted as done.
    code, calls, notes, _ = run(tmp, work, "2027-01-03", DRY_RUN="1", FAKE_NEW="v2")
    assert code == 0 and calls == ["fake update", "fake revenue", "fake tests"] and notes == ""
    assert not done.exists() and remote_log(remote) == ["start"]
    assert git(work, "status", "--short") == "M site/data/patterns.json"

    # The 3rd: tests fail. Nothing is published, no marker, and it says when it tries next.
    # The dry run's leftover site/data change didn't block the pull.
    code, calls, notes, _ = run(tmp, work, "2027-01-03", FAKE_NEW="v2", FAKE_FAIL="tests")
    assert code == 1 and calls == ["fake update", "fake revenue", "fake tests"]
    assert notes.startswith("Monthly update failed: tests") and "Next try: day 4 at 16:20" in notes
    assert not done.exists() and remote_log(remote) == ["start"]

    # The 4th: succeeds, despite the failed try's leftovers. Published with a plain message, marker written.
    code, calls, notes, _ = run(tmp, work, "2027-01-04", FAKE_NEW="v2")
    assert code == 0 and notes == "Monthly update published. GitHub is rebuilding the site."
    assert remote_log(remote) == ["Monthly data update 2027-01", "start"]
    assert git(remote, "show", "main:site/data/patterns.json") == "v2"
    assert done.read_text().endswith("published\n")

    # The 5th: already done, so it skips before running anything, even a step that would fail.
    code, calls, notes, out = run(tmp, work, "2027-01-05", FAKE_FAIL="update")
    assert code == 0 and calls == [] and notes == "" and "already done for 2027-01" in out

    # A dry run still runs in a month that's done, and doesn't touch the marker.
    before = done.read_text()
    code, calls, _, _ = run(tmp, work, "2027-01-06", DRY_RUN="1")
    assert code == 0 and calls == ["fake update", "fake revenue", "fake tests"] and done.read_text() == before


def test_nothing_new_counts_as_done(repo):
    tmp, remote, work = repo
    code, calls, notes, _ = run(tmp, work, "2027-02-03")
    assert code == 0 and calls == ["fake update", "fake revenue", "fake tests"]
    assert notes == "Monthly update done: no new reports this month."
    assert (work / "data" / "state" / "done-2027-02").read_text().endswith("nothing new\n")
    assert remote_log(remote) == ["start"]


def test_commit_whose_push_failed_is_pushed_next_try(repo):
    tmp, remote, work = repo
    done = work / "data" / "state" / "done-2027-03"
    hook = remote / "hooks" / "pre-receive"
    hook.write_text("#!/bin/sh\necho 'rejected for the test'; exit 1\n")
    hook.chmod(0o755)

    # The 3rd: committed, but the push is refused.
    code, _, notes, _ = run(tmp, work, "2027-03-03", FAKE_NEW="v2")
    assert code == 1 and notes.startswith("Monthly update failed: git push") and not done.exists()
    assert git(work, "log", "-1", "--format=%s") == "Monthly data update 2027-03"

    # Meanwhile something else lands on GitHub (another file), and the push block is lifted.
    hook.unlink()
    other = tmp / "other"
    git(tmp, "clone", "-q", str(remote), str(other))
    for k, v in (("user.name", "Test"), ("user.email", "test@example.invalid"), ("commit.gpgsign", "false")):
        git(other, "config", k, v)
    (other / "README.md").write_text("hi\n")
    git(other, "add", "README.md")
    git(other, "commit", "-q", "-m", "readme")
    git(other, "push", "-q")

    # The 4th: no newer data, but the stuck commit goes out on top of GitHub's new commit.
    code, _, notes, _ = run(tmp, work, "2027-03-04", FAKE_NEW="v2")
    assert code == 0 and notes == "Monthly update published. GitHub is rebuilding the site."
    assert remote_log(remote) == ["Monthly data update 2027-03", "readme", "start"]
    assert done.exists()


def test_last_try_says_the_month_was_missed(repo):
    tmp, _, work = repo
    code, _, notes, _ = run(tmp, work, "2027-04-10", FAKE_FAIL="update")
    assert code == 1 and notes.startswith("This month's update was missed. The last try failed: update")
    assert not (work / "data" / "state" / "done-2027-04").exists()


def test_dry_run_failure_is_labelled_and_leaves_no_marker(repo):
    tmp, _, work = repo
    code, _, notes, _ = run(tmp, work, "2027-05-03", DRY_RUN="1", FAKE_FAIL="revenue")
    assert code == 1 and notes.startswith("Dry run failed: revenue")
    assert not (work / "data" / "state" / "done-2027-05").exists()
