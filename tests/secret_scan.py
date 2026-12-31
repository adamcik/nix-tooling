"""Exercise the pinned executable with disposable, never-valid credentials."""

import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

scanner = sys.argv[1]
action = json.loads(Path(sys.argv[2]).read_text())
for step in action["runs"]["steps"]:
    if "run" in step:
        subprocess.run(
            ["shellcheck", "--shell=bash", "-"],
            input=step["run"].encode(),
            check=True,
        )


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


def check_build_action(temporary):
    # Substitute only the Nix CLI so command ordering and cache scope can be
    # exercised without rebuilding tools or contacting GitHub's cache service.
    directory = Path(temporary) / "action"
    directory.mkdir()
    binary = directory / "nix"
    binary.write_text(
        "#!" + sys.executable + "\n"
        "import json, os, sys\n"
        "with open(os.environ['TEST_NIX_LOG'], 'a') as log:\n"
        "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1] == 'build':\n"
        "    sys.exit(int(os.environ['TEST_BUILD_EXIT']))\n"
        "if sys.argv[1:3] == ['copy', '--from']:\n"
        "    sys.exit(int(os.environ['TEST_IMPORT_EXIT']))\n"
    )
    binary.chmod(0o755)
    step = next(
        s
        for s in action["runs"]["steps"]
        if s["name"] == "Build pinned offline scanner"
    )
    log = directory / "commands.jsonl"
    build = ["build", "/action/../..#secret-scan", "--no-link"]
    restore = [
        "copy",
        "--from",
        "file:///cache",
        "--no-check-sigs",
        scanner.removesuffix("/bin/secret-scan"),
    ]
    save = ["copy", "--to", "file:///cache", scanner.removesuffix("/bin/secret-scan")]
    cases = [
        ("true", "", 0, 0, [build, save]),
        ("true", "true", 0, 0, [restore, build]),
        ("true", "true", 0, 1, [restore, build]),
        ("false", "", 0, 0, [build]),
        ("true", "", 19, 0, [build]),
    ]
    for enabled, hit, build_exit, import_exit, expected in cases:
        log.write_text("")
        env = os.environ | {
            "PATH": str(directory) + os.pathsep + os.environ["PATH"],
            "SCANNER": scanner.removesuffix("/bin/secret-scan"),
            "GITHUB_ACTION_PATH": "/action",
            "CACHE_DIRECTORY": "/cache",
            "CACHE_ENABLED": enabled,
            "CACHE_HIT": hit,
            "TEST_NIX_LOG": str(log),
            "TEST_BUILD_EXIT": str(build_exit),
            "TEST_IMPORT_EXIT": str(import_exit),
        }
        result = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", step["run"]],
            env=env,
            capture_output=True,
            check=False,
        )
        assert result.returncode == build_exit
        assert [json.loads(line) for line in log.read_text().splitlines()] == expected


with tempfile.TemporaryDirectory() as temporary:
    check_build_action(temporary)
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

    # Verify the installed sandbox policy independently of provider defaults.
    module = runpy.run_path(scanner, run_name="sandbox_test")
    network_namespace = os.readlink("/proc/self/ns/net")
    code = """
import errno, os, pathlib, socket, sys
assert os.readlink('/proc/self/ns/net') != sys.argv[1]
assert not any(line.split()[1] == '00000000'
               for line in pathlib.Path('/proc/net/route').read_text().splitlines()[1:])
with socket.socket() as connection:
    assert connection.connect_ex(('192.0.2.1', 9)) == errno.ENETUNREACH
try:
    pathlib.Path('/repository/clean').write_text('must not write')
except OSError as error:
    assert error.errno == errno.EROFS
else:
    raise AssertionError('repository was writable')
pathlib.Path('/tmp/private').write_text('scratch works')
assert not pathlib.Path(sys.argv[2]).exists()
"""
    outside = Path(temporary) / "not-mounted"
    outside.write_text("host file must not be visible")
    subprocess.run(
        [
            *module["_sandbox"](repository),
            sys.executable,
            "-I",
            "-c",
            code,
            network_namespace,
            str(outside),
        ],
        env={},
        check=True,
    )
print(
    "Pinned Betterleaks detection, history, failures, redaction and sandbox isolation passed"
)
