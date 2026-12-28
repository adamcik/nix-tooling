"""Check public PyPI artifact cooldowns without executing the project."""

import argparse
import datetime as dt
import json
import os
import pathlib
import re
import sys
import tomllib
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class Policy:
    delay: dt.timedelta
    exceptions: frozenset[str]


@dataclass(frozen=True)
class Artifact:
    url: str
    sha256: str


@dataclass(frozen=True)
class Package:
    name: str
    version: str
    files: tuple[Artifact, ...]
    locked_upload: dt.datetime | None


def check(
    path: pathlib.Path,
    now: dt.datetime,
    fetch: Callable[[str, str], dict],
    approvals: str = "",
    *,
    offline: bool = False,
) -> None:
    if os.path.lexists(path.with_name("uv.toml")):
        raise ValueError("uv.toml overrides the workspace policy")

    policy = _policy(_read(path.with_name("pyproject.toml"))["tool"]["uv"], approvals)
    packages = _packages(_read(path), offline)

    def latest_upload(package: Package) -> dt.datetime:
        if offline:
            if package.locked_upload is None:
                raise ValueError(f"{package.name}: missing upload-time")

            return package.locked_upload

        return _latest_upload(package, fetch(package.name, package.version))

    verify(packages, policy, now, latest_upload)


def verify(
    packages: tuple[Package, ...],
    policy: Policy,
    now: dt.datetime,
    latest_upload: Callable[[Package], dt.datetime],
) -> None:
    latest = None
    for package in packages:
        uploaded = latest_upload(package)
        if uploaded > now:
            raise ValueError(f"{package.name}: future upload time")

        if f"{package.name}=={package.version}" in policy.exceptions:
            continue

        ready = uploaded + policy.delay
        if ready > now and (latest is None or ready > latest[0]):
            latest = ready, package.name, package.version
    if latest:
        ready, name, version = latest
        raise ValueError(f"{name} {version}: recheck at {ready.isoformat()}")


def _packages(lock: dict, offline: bool) -> tuple[Package, ...]:
    entries = lock["package"]
    if (
        type(lock["version"]) is not int
        or lock["version"] != 1
        or not isinstance(entries, list)
        or not entries
    ):
        raise ValueError("Expected a populated uv lockfile v1")

    packages = []
    for package in entries:
        source = package["source"]
        if source in ({"editable": "."}, {"virtual": "."}):
            if "wheels" in package or "sdist" in package:
                raise ValueError("Local project has remote files")

            continue

        if source != {"registry": "https://pypi.org/simple"}:
            raise ValueError("Only public PyPI and the local project are supported")

        name, version = package["name"], package["version"]
        if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9._-]*", name) or not re.fullmatch(
            r"[0-9][a-zA-Z0-9.!+_-]*", version
        ):
            raise ValueError("Invalid PyPI release identifier")

        wheels = package.get("wheels", [])
        if not isinstance(wheels, list):
            raise ValueError(f"{name}: expected a list of wheels")

        files = wheels.copy()
        if "sdist" in package:
            files.append(package["sdist"])
        if not files:
            raise ValueError(f"{name}: missing artifacts")

        artifacts = tuple(_artifact(file) for file in files)
        latest = max(_locked_time(file) for file in files) if offline else None
        packages.append(Package(name, version, artifacts, latest))
    return tuple(packages)


def _locked_time(file: dict) -> dt.datetime:
    value = file.get("upload-time")
    if isinstance(value, str) and re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-5][0-9])",
        value,
    ):
        value = dt.datetime.fromisoformat(value)
    if not isinstance(value, dt.datetime) or value.tzinfo is None:
        raise ValueError("Expected upload-time with timezone for every locked artifact")

    return value


def _artifact(file: dict) -> Artifact:
    url, digest = file["url"], file["hash"]
    if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("Invalid SHA256 digest")

    if not re.fullmatch(r"https://files\.pythonhosted\.org/\S+", url):
        raise ValueError("Invalid PyPI artifact URL")

    return Artifact(url, digest.removeprefix("sha256:"))


def _policy(uv: dict, approvals: str) -> Policy:
    if not isinstance(uv, dict):
        raise ValueError("Expected a tool.uv table")

    value = uv.get("exclude-newer", "")
    match = re.fullmatch(r"([0-9]+) (day|week)s?", value)
    if not match:
        raise ValueError("Set tool.uv.exclude-newer in whole days or weeks")

    count, unit = match.groups()
    delay = dt.timedelta(days=int(count) * (7 if unit == "week" else 1))
    if delay < dt.timedelta(days=3):
        raise ValueError("The workspace cooldown must be at least three days")

    return Policy(delay, _exceptions(uv, approvals))


def _exceptions(uv: dict, approvals: str) -> frozenset[str]:
    constraints = uv.get("constraint-dependencies", [])
    if not isinstance(constraints, list) or not all(
        isinstance(c, str) for c in constraints
    ):
        raise ValueError("Expected a list of workspace constraints")

    approved = {line.strip() for line in approvals.splitlines()} & set(constraints)
    cutoffs = uv.get("exclude-newer-package", {})
    if not isinstance(cutoffs, dict):
        raise ValueError("Expected a table of package cutoffs")

    exceptions = set()
    for name, cutoff in cutoffs.items():
        pins = [pin for pin in approved if pin.startswith(f"{name}==")]
        if cutoff != "0 days" or len(pins) != 1:
            raise ValueError(f"{name}: expected one approved workspace pin and 0 days")

        version = pins[0].split("==", 1)[1]
        if not re.fullmatch(r"[0-9][a-zA-Z0-9.!+_-]*", version):
            raise ValueError(f"{name}: expected an exact version")

        exceptions.add(pins[0])
    return frozenset(exceptions)


def _latest_upload(package: Package, release: dict) -> dt.datetime:
    records = {
        Artifact(item["url"], item["digests"]["sha256"]): item
        for item in release["urls"]
    }
    uploads = []
    for file in package.files:
        record = records.get(file)
        if not record or record["yanked"] is not False:
            raise ValueError(
                f"{package.name} {package.version}: unknown or yanked file"
            )

        uploaded = dt.datetime.fromisoformat(record["upload_time_iso_8601"])
        if uploaded.tzinfo is None:
            raise ValueError(f"{package.name}: missing upload timezone")

        uploads.append(uploaded)
    return max(uploads)


def _release(name, version):
    with urllib.request.urlopen(
        f"https://pypi.org/pypi/{name}/{version}/json", timeout=15
    ) as response:
        return json.load(response)


def _read(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Expected a regular {path.name} file")

    with path.open("rb") as stream:
        return tomllib.load(stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("path", type=pathlib.Path)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Trust uv.lock upload times without checking URLs, hashes or yanked status against PyPI. Use only with trusted locks.",
    )
    args = parser.parse_args()
    if args.offline:
        print(
            "Offline: trusting uv.lock upload times. URLs, hashes and yanked status are not verified against PyPI.",
            flush=True,
        )
    try:
        check(
            args.path,
            dt.datetime.now(dt.UTC),
            _release,
            os.getenv("UV_APPROVED_PINS", ""),
            offline=args.offline,
        )
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        sys.exit(f"Cannot verify uv.lock: {str(error)!r}")

    print("All locked PyPI artifacts satisfy the workspace cooldown policy")
