"""Check public PyPI files without executing the project or trusting lock timestamps."""

import datetime as dt
import json
import os
import pathlib
import re
import sys
import tomllib
import urllib.request


def verify(lock, now, release, uv, approvals=""):
    """Only an approved exact workspace constraint can relax a package cutoff."""
    delay = _cooldown(uv.get("exclude-newer", ""))
    exceptions = _exceptions(uv, approvals)
    if lock["version"] != 1 or not lock["package"]:
        raise ValueError("Expected a populated uv lockfile v1")
    latest = None
    for package in lock["package"]:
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
        files = list(package.get("wheels", []))
        if "sdist" in package:
            files.append(package["sdist"])
        if not files:
            raise ValueError(f"{name}: missing artifacts")
        records = {
            (item["url"], "sha256:" + item["digests"]["sha256"]): item
            for item in release(name, version)["urls"]
        }
        for file in files:
            record = records.get((file["url"], file["hash"]))
            if not record or record["yanked"] is not False:
                raise ValueError(f"{name} {version}: unknown or yanked file")
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", file["hash"]):
                raise ValueError(f"{name}: invalid SHA256 digest")
            if not file["url"].startswith("https://files.pythonhosted.org/"):
                raise ValueError(f"{name}: invalid PyPI artifact URL")
            uploaded = dt.datetime.fromisoformat(record["upload_time_iso_8601"])
            if uploaded.tzinfo is None:
                raise ValueError(f"{name}: missing upload timezone")
            if uploaded > now:
                raise ValueError(f"{name}: future upload time")
            if exceptions.get(name) == version:
                continue
            ready = uploaded + delay
            if ready > now and (latest is None or ready > latest[0]):
                latest = ready, name, version
    if latest:
        ready, name, version = latest
        raise ValueError(f"{name} {version}: recheck at {ready.isoformat()}")


def _cooldown(value):
    match = re.fullmatch(r"([0-9]+) (day|week)s?", value)
    if not match:
        raise ValueError("Set tool.uv.exclude-newer in whole days or weeks")
    count, unit = match.groups()
    delay = dt.timedelta(days=int(count) * (7 if unit == "week" else 1))
    if delay < dt.timedelta(days=3):
        raise ValueError("The workspace cooldown must be at least three days")
    return delay


def _exceptions(uv, approvals):
    constraints = uv.get("constraint-dependencies", [])
    if not isinstance(constraints, list):
        raise ValueError("Expected a list of workspace constraints")
    approved = {line.strip() for line in approvals.splitlines()} & set(constraints)
    exceptions = {}
    for name, cutoff in uv.get("exclude-newer-package", {}).items():
        pins = [pin for pin in approved if pin.startswith(f"{name}==")]
        if cutoff != "0 days" or len(pins) != 1:
            raise ValueError(f"{name}: expected one approved workspace pin and 0 days")
        version = pins[0].split("==", 1)[1]
        if not re.fullmatch(r"[0-9][a-zA-Z0-9.!+_-]*", version):
            raise ValueError(f"{name}: expected an exact version")
        exceptions[name] = version
    return exceptions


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
    path = pathlib.Path(sys.argv[1])
    try:
        if os.path.lexists(path.with_name("uv.toml")):
            raise ValueError("uv.toml overrides the workspace policy")
        uv = _read(path.with_name("pyproject.toml"))["tool"]["uv"]
        verify(
            _read(path),
            dt.datetime.now(dt.UTC),
            _release,
            uv,
            os.getenv("UV_APPROVED_PINS", ""),
        )
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f"Cannot verify uv.lock: {str(error)!r}")
    print("All locked PyPI artifacts satisfy the workspace cooldown policy")
