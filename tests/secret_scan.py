"""Exercise the pinned executable with disposable, never-valid credentials."""

import base64
import hashlib
import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path

scanner = sys.argv[1]
action = json.loads(Path(sys.argv[2]).read_text())
workflow = json.loads(Path(sys.argv[3]).read_text())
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
    assert all(value.encode() not in result.stdout for value in (secret, second))
    assert b"SENSITIVE_CONTEXT" not in result.stdout
    data = json.loads(result.stdout)
    assert set(data) == {"status", "findings"}
    for finding in data["findings"]:
        assert set(finding) == {"path", "line", "rule"}
    return data


def check_build_action(temporary):
    # Substitute only the Nix CLI so command ordering and cache scope can be
    # exercised without rebuilding tools or contacting Cachix.
    directory = Path(temporary) / "action"
    directory.mkdir()
    binary = directory / "nix"
    binary.write_text(
        "#!" + sys.executable + "\n"
        "import json, os, sys\n"
        "with open(os.environ['TEST_NIX_LOG'], 'a') as log:\n"
        "    log.write(json.dumps(sys.argv[1:]) + '\\n')\n"
        "if sys.argv[1] == 'build':\n"
        "    if '--print-out-paths' in sys.argv:\n"
        "        print(os.environ['TEST_OUTPUT_PATH'])\n"
        "    sys.exit(int(os.environ['TEST_BUILD_EXIT']))\n"
        "if sys.argv[1] == 'run':\n"
        "    sys.exit(int(os.environ['TEST_PUSH_EXIT']))\n"
    )
    binary.chmod(0o755)
    step = next(
        s
        for s in action["runs"]["steps"]
        if s["name"] == "Build pinned offline scanner"
    )
    log = directory / "commands.jsonl"
    build = ["build", "/action/../..#secret-scan", "--no-link"]
    cache_args = [
        "--option",
        "extra-substituters",
        "https://nix-tooling.cachix.org",
        "--option",
        "extra-trusted-public-keys",
        "nix-tooling.cachix.org-1:q3dyJkdaJoBbqdEyBGjlRxSNPw51xiSM/28Q43fwK+8=",
    ]
    cases = [
        ("true", 0, [build + cache_args]),
        ("false", 0, [build]),
        ("true", 19, [build + cache_args]),
    ]
    env = os.environ | {
        "PATH": str(directory) + os.pathsep + os.environ["PATH"],
        "GITHUB_ACTION_PATH": "/action",
        "TEST_NIX_LOG": str(log),
        "TEST_OUTPUT_PATH": scanner.removesuffix("/bin/secret-scan"),
    }
    for enabled, build_exit, expected in cases:
        log.write_text("")
        env |= {
            "CACHE_ENABLED": enabled,
            "TEST_BUILD_EXIT": str(build_exit),
        }
        result = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", step["run"]],
            env=env,
            capture_output=True,
            check=False,
        )
        assert result.returncode == build_exit
        assert [json.loads(line) for line in log.read_text().splitlines()] == expected

    publisher = workflow["jobs"]["nix"]["steps"][-1]
    subprocess.run(
        ["shellcheck", "--shell=bash", "-"], input=publisher["run"].encode(), check=True
    )
    publish_build = ["build", ".#secret-scan", "--no-link", "--print-out-paths"]
    publish_push = [
        "run",
        "--inputs-from",
        ".",
        "nixpkgs#cachix",
        "--",
        "push",
        "nix-tooling",
        env["TEST_OUTPUT_PATH"],
    ]
    cases = [
        ("", 0, 0, 1, []),
        ("disposable-test-token", 0, 0, 0, [publish_build, publish_push]),
        ("disposable-test-token", 19, 0, 19, [publish_build]),
        ("disposable-test-token", 0, 23, 23, [publish_build, publish_push]),
    ]
    for token, build_exit, push_exit, status, expected in cases:
        log.write_text("")
        env |= {
            "CACHIX_AUTH_TOKEN": token,
            "TEST_BUILD_EXIT": str(build_exit),
            "TEST_PUSH_EXIT": str(push_exit),
        }
        result = subprocess.run(
            ["bash", "-euo", "pipefail", "-c", publisher["run"]],
            env=env,
            capture_output=True,
            check=False,
        )
        assert result.returncode == status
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
    second = "ghp_" + secret[4:][::-1]
    assert scan(repository, 0)["status"] == "complete"
    checksums = Path(temporary) / "checksums"
    git(repository, "clone", "--no-hardlinks", ".", str(checksums))
    digest = base64.b64encode(hashlib.sha256(b"0").digest()).decode()
    sums = checksums / "go.sum"
    record = f"example.org/key v1.2.3 h1:{digest}"
    sums.write_text(record + "\n")
    package = checksums / "package.nix"
    package.write_text(f'  vendorHash = "sha256-{digest}";\n')
    nonce = base64.b64encode(b"the sample nonce").decode()
    recipient = "age1" + ("qpzry9x8gf2tvdw0s3jn54khce6mua7l" * 2)[:58]
    references = checksums / "references.txt"
    references.write_text(
        f"Sec-WebSocket-Key: {nonce}\n"
        f"# public key: {recipient}\n"
        'password = "/run/secrets/plan/database-password"\n'
        'password = "${DATABASE_PASSWORD}"\n'
    )
    clean = commit(checksums)
    scan(checksums, 0, "--mode", "changes", "--base", base, "--head", clean)
    scan(checksums, 0)  # Stored blobs have no path.
    patch_line = f"+{record}\n"
    (checksums / "update.patch").write_text(patch_line)
    (checksums / "update.txt").write_text(patch_line)
    secret_path = "/run/secrets/" + secret
    references.write_text(
        f"Sec-WebSocket-Key: {nonce[:-3]}A==\n"
        f"# public key: {recipient[:-1]}b\n"
        f'password = "{secret_path}"\n'
    )
    sums.write_text(record[:-1] + "\n" + record + " " + secret + "\n")
    package.write_text(f'  vendorHash = "{secret}";\n')
    dirty = commit(checksums)
    hits = scan(checksums, 1, "--mode", "changes", "--base", clean, "--head", dirty)
    detected = {(f["path"], f["line"], f["rule"]) for f in hits["findings"]}
    assert not any(path == "update.patch" for path, _, _ in detected)
    assert detected >= {
        ("update.txt", 1, "generic-api-key"),
        ("references.txt", 1, "generic-api-key"),
        ("references.txt", 2, "generic-api-key"),
        ("references.txt", 3, "github-pat"),
        ("go.sum", 1, "generic-api-key"),
        ("go.sum", 2, "github-pat"),
        ("package.nix", 1, "github-pat"),
    }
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
    # A different finding's filename must not repeat the first credential.
    nested = Path(temporary) / "changes"
    git(repository, "clone", "--no-hardlinks", ".", str(nested))
    (nested / (secret + ".txt")).write_text(second + "\n")
    changed = commit(nested)
    for args in ((), ("--mode", "changes", "--base", base, "--head", changed)):
        findings = scan(nested, 1, *args)["findings"]
        assert any(f["path"] == "REDACTED" for f in findings)
        assert any(f["path"] == "credential.txt" for f in findings)

    # Prior findings must not mask the result of a binary-only change.
    for name in ("binary.dat", "image.png"):
        binary = nested / name
        binary.write_bytes(b"\x00\n" + second.encode() + b"\n")
        added = commit(nested)
        binary.write_bytes(b"\x00\nclean\n")
        cleaned = commit(nested)
        findings = scan(
            nested, 1, "--mode", "changes", "--base", changed, "--head", cleaned
        )["findings"]
        assert any(f["path"] == name and f["rule"] == "github-pat" for f in findings)
        scan(nested, 0, "--mode", "changes", "--base", added, "--head", cleaned)
        changed = cleaned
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
    for value in ("true", "yes", "on", "1"):
        git(repository, "config", "remote.origin.promisor", value)
        assert scan(repository, 2)["status"] == "incomplete"
    git(repository, "config", "--unset", "remote.origin.promisor")
    # Corrupt a separate copy so no coverage warning can mask the missing blob.
    broken = Path(temporary) / "broken"
    git(repository, "clone", "--no-hardlinks", ".", str(broken))
    scan(broken, 1)
    blob = git(broken, "rev-parse", head + ":credential.txt")
    (broken / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    assert scan(broken, 2)["status"] == "incomplete"
    # Betterleaks treats oversized blobs as warnings, not incomplete scans.
    # The adapter must promote that coverage gap to a failure.
    with (repository / "large.txt").open("wb") as stream:
        stream.truncate(65 * 1024 * 1024)
    commit(repository)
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
