"""Fail-closed, offline Betterleaks adapter. Only projected metadata leaves this process."""

import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("changes", "full"), default="full")
    parser.add_argument("--base", default="")
    parser.add_argument("--head", default="")
    parser.add_argument("repository", type=Path)
    args = parser.parse_args()
    repository = args.repository.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="secret-scan-") as temporary:
        os.chmod(temporary, 0o700)
        env = {
            "HOME": temporary,
            "LC_ALL": "C",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": "/dev/null",
            "GIT_NO_LAZY_FETCH": "1",
        }

        def git(*arguments):
            result = subprocess.run(
                ["@git@", "-C", str(repository), *arguments],
                env=env,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                check=True,
            )
            return result.stdout.decode().strip()

        if git("rev-parse", "--is-shallow-repository") != "false":
            raise ValueError("shallow repository")
        # Git accepts several spellings of true, including a bare promisor key.
        for key in git("config", "--local", "--name-only", "--list").splitlines():
            if key == "extensions.partialclone" or (
                key.startswith("remote.")
                and key.endswith(".promisor")
                and git("config", "--local", "--bool", "--get", key) == "true"
            ):
                raise ValueError("partial repository")
        selection = []
        if args.mode == "changes":
            if not all(
                re.fullmatch(r"[0-9a-f]{40}", x) for x in (args.base, args.head)
            ):
                raise ValueError("full commit IDs required")
            for revision in (args.base, args.head):
                git("cat-file", "-e", revision + "^{commit}")
            selection = [
                "--revision=" + args.base + ".." + args.head,
                "--include=merges,commit-messages",
            ]
        else:
            if args.base or args.head:
                raise ValueError("range not valid for full scan")
            selection = ["--include=merges,commit-messages,notes,tag-messages,objects"]
        # Upstream redacts each finding independently. Keep the JSON in a private
        # pipe so we can screen paths against matches from *other* findings too.
        diagnostics = Path(temporary) / "diagnostics"
        with diagnostics.open("wb") as errors:
            result = subprocess.run(
                [
                    *_sandbox(repository),
                    "@betterleaks@",
                    "git",
                    "/repository",
                    *selection,
                    "--config=@config@",
                    "--validate=false",
                    "--analyze=false",
                    "--no-allow-signatures",
                    "--log-level=warn",
                    "--no-color",
                    "--silent",
                    "--platform=none",
                    "--output=-",
                ],
                env=env,
                check=False,
                stdout=subprocess.PIPE,
                stderr=errors,
            )
        data = json.loads(result.stdout)
        scan = data["scan"]
        findings = data["findings"]
        # v2.0.3 logs its findings count at warning level. This exact summary
        # is not a coverage warning; every other diagnostic fails closed.
        unexpected_diagnostics = [
            line
            for line in diagnostics.read_text().splitlines()
            if not re.fullmatch(
                r"\d{1,2}:\d{2}(?:AM|PM) WRN leaks found: " + str(len(findings)), line
            )
        ]
        complete = (
            data["schema_version"] == "1"
            and scan["state"] == "complete"
            and scan["betterleaks_version"] == "@version@"
            and scan["num_findings"] == len(findings)
            and result.returncode == (1 if findings else 0)
            and not unexpected_diagnostics
        )
        # Incomplete reports cannot establish the full set of sensitive values.
        metadata = _metadata(findings) if complete else []
        print(
            json.dumps(
                {
                    "status": "complete" if complete else "incomplete",
                    "findings": metadata,
                },
                ensure_ascii=True,
            )
        )
        return (1 if findings else 0) if complete else 2


def _metadata(findings):
    values = set()
    for item in findings:
        values.add(item["match"]["value"])
        for group in item.get("component_sets", []):
            values.update(part["match"]["value"] for part in group["components"])
    values.discard("")

    paths = {}
    metadata = []
    for item in findings:
        location = item.get("location", {})
        path = location.get("path", "")
        if path not in paths:
            paths[path] = "REDACTED" if any(v in path for v in values) else path
        metadata.append(
            {
                "path": paths[path],
                "line": location.get("start_line", 0),
                "rule": item["rule_id"],
            }
        )
    return metadata


def _sandbox(repository):
    """Expose only immutable tools, the read-only target, and private scratch space."""
    return [
        "@bubblewrap@",
        "--unshare-all",
        "--die-with-parent",
        "--new-session",
        "--cap-drop",
        "ALL",
        "--ro-bind",
        "/nix/store",
        "/nix/store",
        "--ro-bind",
        str(repository),
        "/repository",
        "--proc",
        "/proc",
        "--dev",
        "/dev",
        "--tmpfs",
        "/tmp",
        "--dir",
        "/home",
        "--setenv",
        "HOME",
        "/home",
        "--chdir",
        "/repository",
        "--",
    ]


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 -- Exceptions can contain secret-bearing report data.
        print('{"status":"incomplete","findings":[]}')
        sys.exit(2)
