"""Exercise the pinned executable with disposable, never-valid credentials."""

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

scanner = sys.argv[1]


def git(repository, *args):
    return (
        subprocess.check_output(
            ["git", "-C", str(repository), *args], stderr=subprocess.DEVNULL
        )
        .decode()
        .strip()
    )


def commit(repository):
    git(repository, "add", ".")
    git(
        repository,
        "-c",
        "user.name=Test",
        "-c",
        "user.email=test@invalid.example",
        "commit",
        "-qm",
        "Disposable scanner fixture",
    )
    return git(repository, "rev-parse", "HEAD")


def scan(repository, expected, *args):
    result = subprocess.run(
        [scanner, *args, str(repository)], capture_output=True, check=False
    )
    assert result.returncode == expected, (result.returncode, expected)
    assert not result.stderr
    assert secret.encode() not in result.stdout
    assert b"SENSITIVE_CONTEXT" not in result.stdout
    data = json.loads(result.stdout)
    assert set(data) == {"status", "findings"}
    for finding in data["findings"]:
        assert set(finding) == {"path", "line", "rule"}
    return data


with tempfile.TemporaryDirectory() as temporary:
    repository = Path(temporary) / "repository"
    repository.mkdir()
    git(repository, "init", "-q")
    (repository / "clean").write_text("Nothing confidential here.\n")
    base = commit(repository)
    # Construct rather than commit a credential-shaped string to this project.
    secret = "ghp_" + "aB3dE5fG7hI9jK1mN3pQ5rS7tU9vW1xY3zA5"
    assert scan(repository, 0)["status"] == "complete"
    (repository / "credential.txt").write_text(
        "SENSITIVE_CONTEXT " + secret + " # betterleaks:allow gitleaks:allow\n"
    )
    # Invalid local policies would fail if automatically discovered. They must
    # neither alter the pinned rules nor suppress our disposable finding.
    (repository / ".betterleaks.toml").write_text("not a valid configuration\n")
    (repository / ".betterleaksignore").write_text("not a valid fingerprint\n")
    head = commit(repository)
    data = scan(repository, 1, "--mode", "changes", "--base", base, "--head", head)
    assert any(
        f == {"path": "credential.txt", "line": 1, "rule": "github-pat"}
        for f in data["findings"]
    )
    # Inherited settings cannot enable analysis, change rules, or hide findings.
    os.environ.update(
        BETTERLEAKS_ANALYZE="true",
        BETTERLEAKS_VALIDATE="true",
        BETTERLEAKS_CONFIG="/nonexistent",
        BETTERLEAKS_IGNORE_FILE="/nonexistent",
    )
    scan(repository, 1)
    del os.environ["BETTERLEAKS_ANALYZE"]
    del os.environ["BETTERLEAKS_VALIDATE"]
    (repository / "credential.txt").unlink()
    clean_head = commit(repository)
    scan(repository, 0, "--mode", "changes", "--base", head, "--head", clean_head)
    scan(repository, 1)  # Deletion must not hide historical secrets.
    scan(repository, 2, "--mode", "changes", "--base", "0" * 40, "--head", clean_head)
    scan(repository, 2, "--mode", "changes", "--base", "HEAD", "--head", clean_head)
    scan(repository / "missing", 2)
    (repository / ".git" / "shallow").write_text(base + "\n")
    assert scan(repository, 2)["status"] == "incomplete"
    (repository / ".git" / "shallow").unlink()
    git(repository, "config", "remote.origin.promisor", "true")
    assert scan(repository, 2)["status"] == "incomplete"
    git(repository, "config", "--unset", "remote.origin.promisor")
    # Betterleaks treats oversized blobs as warnings, not incomplete scans.
    # The adapter must promote that coverage gap to a failure.
    with (repository / "large.txt").open("wb") as stream:
        stream.truncate(65 * 1024 * 1024)
    commit(repository)
    assert scan(repository, 2)["status"] == "incomplete"
    # An actually missing object is an upstream incomplete scan, not just a
    # preflight rejection or a recoverable warning.
    blob = git(repository, "rev-parse", head + ":credential.txt")
    (repository / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    assert scan(repository, 2)["status"] == "incomplete"

# Verify the actual installed filter, independently of provider defaults.
code = """
import errno, runpy, socket, subprocess, sys
module = runpy.run_path(sys.argv[1], run_name='network_test')
module['_block_network']()
try:
    socket.socket()
except OSError as error:
    assert error.errno == errno.EPERM
else:
    raise AssertionError('network socket was allowed')
result = subprocess.run(
    [sys.executable, '-c', 'import socket; socket.socket()'],
    capture_output=True, check=False,
)
assert result.returncode != 0 and b'Operation not permitted' in result.stderr
"""
subprocess.run([sys.executable, "-c", code, scanner], check=True)
print(
    "Pinned Betterleaks detection, history, failures, redaction and network denial passed"
)
