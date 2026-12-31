#!@python@ -I
"""Fail-closed, offline Betterleaks adapter. Only projected metadata leaves this process."""

import argparse
import ctypes
import errno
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
    # seccomp is inherited across exec and does not depend on privileged network
    # namespaces (which GitHub's Ubuntu runners restrict). Fail if unavailable.
    _block_network()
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
        # A partial clone can silently fetch missing objects. No such fetch is
        # permitted, and a full local object inventory is required instead.
        configuration = git("config", "--local", "--list").lower()
        if (
            "promisor=true" in configuration
            or "extensions.partialclone=" in configuration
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
        report = Path(temporary) / "report.json"
        diagnostics = Path(temporary) / "diagnostics"
        with diagnostics.open("wb") as errors:
            result = subprocess.run(
                [
                    "@betterleaks@",
                    "git",
                    str(repository),
                    *selection,
                    "--validate=false",
                    "--analyze=false",
                    "--redact=100",
                    "--no-allow-signatures",
                    "--log-level=warn",
                    "--no-color",
                    "--silent",
                    "--platform=none",
                    "--output=" + str(report),
                ],
                env=env,
                check=False,
                stdout=subprocess.DEVNULL,
                stderr=errors,
            )
        data = json.loads(report.read_text())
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
        # Never forward scanner diagnostics, descriptions, matches, context,
        # attributes, fingerprints or exception text, even on malformed reports.
        metadata = [
            {
                "path": item.get("location", {}).get("path", ""),
                "line": item.get("location", {}).get("start_line", 0),
                "rule": item["rule_id"],
            }
            for item in findings
        ]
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


def _block_network():
    library = ctypes.CDLL("@seccomp@", use_errno=True)
    library.seccomp_init.argtypes = [ctypes.c_uint32]
    library.seccomp_init.restype = ctypes.c_void_p
    library.seccomp_syscall_resolve_name.argtypes = [ctypes.c_char_p]
    library.seccomp_rule_add.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_int,
        ctypes.c_uint,
    ]
    library.seccomp_load.argtypes = [ctypes.c_void_p]
    library.seccomp_release.argtypes = [ctypes.c_void_p]
    context = library.seccomp_init(0x7FFF0000)  # SCMP_ACT_ALLOW
    if not context:
        raise RuntimeError("seccomp unavailable")
    try:
        for name in (b"socket", b"socketpair"):
            syscall = library.seccomp_syscall_resolve_name(name)
            if syscall < 0 or library.seccomp_rule_add(
                context, 0x00050000 | errno.EPERM, syscall, 0
            ):
                raise RuntimeError("seccomp rule failed")
        if library.seccomp_load(context):
            raise RuntimeError("seccomp load failed")
    finally:
        library.seccomp_release(context)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:  # noqa: BLE001 -- Exceptions can contain secret-bearing report data.
        print('{"status":"incomplete","findings":[]}')
        sys.exit(2)
