import datetime as dt
import pathlib
import runpy
import tempfile
import unittest

_root = pathlib.Path(__file__).resolve().parents[1]
_check = runpy.run_path(_root / "actions/verify-uv-lock/verify_uv_lock.py")["check"]

_url = "https://files.pythonhosted.org/example.whl"
_digest = "a" * 64
_package = f"""
[[package]]
name = "transitive"
version = "1.0"
source = {{ registry = "https://pypi.org/simple" }}
wheels = [
    {{ url = "{_url}", hash = "sha256:{_digest}", upload-time = "2020-01-01T00:00:00Z" }},
]
"""
_lock = "version = 1\n" + _package
_week = 'exclude-newer = "1 week"\n'
_constraint = 'constraint-dependencies = ["transitive==1.0"]\n'
_cutoff = 'exclude-newer-package = { transitive = "0 days" }\n'


class VerifyLockTest(unittest.TestCase):
    def setUp(self):
        root = pathlib.Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = root / "uv.lock"
        self.path.write_text(_lock)
        self.project = root / "pyproject.toml"
        self.policy(_week)
        self.now = dt.datetime(2026, 12, 28, tzinfo=dt.UTC)
        self.record = {
            "url": _url,
            "digests": {"sha256": _digest},
            "upload_time_iso_8601": self.now.isoformat(),
            "yanked": False,
        }

    def policy(self, settings):
        self.project.write_text("[tool.uv]\n" + settings)

    def release(self, name, version):
        self.assertEqual((name, version), ("transitive", "1.0"))
        return {"urls": [self.record]}

    def test_registry_time_overrides_forged_timestamp(self):
        with self.assertRaisesRegex(ValueError, "2027-01-04"):
            _check(self.path, self.now, self.release)
        _check(self.path, self.now + dt.timedelta(days=7), self.release)

    def test_online_requires_pypi_but_not_lock_timestamps(self):
        def unavailable(*_):
            raise OSError("PyPI unavailable")

        with self.assertRaises(OSError):
            _check(self.path, self.now, unavailable)

        self.path.write_text(
            _lock.replace(', upload-time = "2020-01-01T00:00:00Z"', "")
        )
        with self.assertRaisesRegex(ValueError, "recheck"):
            _check(self.path, self.now, self.release)
        _check(self.path, self.now + dt.timedelta(days=7), self.release)

    def offline(self, approval=""):
        def unexpected_request(*_):
            self.fail("Offline verification requested PyPI metadata")

        _check(self.path, self.now, unexpected_request, approval, offline=True)

    def test_offline_uses_latest_wheel_or_sdist_without_fetching(self):
        self.offline()
        recent = f'{{ url = "{_url}.other", hash = "sha256:{_digest}", upload-time = "2026-12-28T01:00:00+01:00" }}'
        for lock in [
            _lock + "sdist = " + recent,
            _lock.replace("wheels = [", f"wheels = [{recent},"),
        ]:
            self.path.write_text(lock)
            with (
                self.subTest(lock=lock),
                self.assertRaisesRegex(ValueError, "2027-01-04"),
            ):
                self.offline()

        self.policy(_week + _constraint + _cutoff)
        self.offline("transitive==1.0")

    def test_offline_exception_still_requires_valid_times(self):
        self.policy(_week + _constraint + _cutoff)
        for field in [
            "",
            ', upload-time = "bad"',
            ', upload-time = "2020-01-01T00:00:00"',
            ', upload-time = "2099-01-01T00:00:00Z"',
        ]:
            self.path.write_text(
                _lock
                + f'sdist = {{ url = "{_url}.tar.gz", hash = "sha256:{_digest}"{field} }}'
            )
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.offline("transitive==1.0")

    def test_minimum_and_longer_cooldowns(self):
        later = self.now + dt.timedelta(days=3)
        self.policy('exclude-newer = "3 days"')
        _check(self.path, later, self.release)
        for policy in ["", 'exclude-newer = "2 days"', _week]:
            self.policy(policy)
            with self.subTest(policy=policy), self.assertRaises(ValueError):
                _check(self.path, later, self.release)

    def test_security_exception_requires_both_pins_and_matching_lock(self):
        pin = "transitive==1.0"
        settings = _constraint + _cutoff
        self.policy(_week + settings)
        _check(self.path, self.now, self.release, pin)
        for approval in ["", "transitive==1.1", "transitive>=1.0"]:
            with self.subTest(approval=approval), self.assertRaises(ValueError):
                _check(self.path, self.now, self.release, approval)
        for partial in [_cutoff, _constraint, settings.replace("0 days", "1 day")]:
            self.policy(_week + partial)
            with self.subTest(partial=partial), self.assertRaises(ValueError):
                _check(self.path, self.now, self.release, pin)
        self.policy(_week + settings.replace("1.0", "1.1"))
        with self.assertRaisesRegex(ValueError, "recheck"):
            _check(self.path, self.now, self.release, "transitive==1.1")

    def test_approved_pin_still_requires_artifact_verification(self):
        self.policy(_week + _constraint + _cutoff)
        self.record["digests"]["sha256"] = "b" * 64
        with self.assertRaisesRegex(ValueError, "unknown"):
            _check(self.path, self.now, self.release, "transitive==1.0")

    def test_added_sdist_must_match(self):
        self.path.write_text(
            _lock + f'sdist = {{ url = "{_url}.tar.gz", hash = "sha256:{_digest}" }}'
        )
        with self.assertRaisesRegex(ValueError, "unknown"):
            _check(self.path, self.now, self.release)

    def test_unverifiable_files_fail_even_after_cooldown(self):
        later = self.now + dt.timedelta(days=8)
        for change in [
            {"url": _url + ".other"},
            {"yanked": True},
            {"yanked": None},
            {"upload_time_iso_8601": "2020-01-01"},
            {"upload_time_iso_8601": "2099-01-01T00:00:00Z"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                _check(self.path, later, lambda *_: {"urls": [self.record | change]})

    def test_missing_upload_time(self):
        del self.record["upload_time_iso_8601"]
        with self.assertRaises(KeyError):
            _check(self.path, self.now, self.release)

    def test_invalid_late_package_prevents_all_requests(self):
        def unexpected_request(name, version):
            self.fail(f"Requested {name} {version} before validating the whole lock")

        late = _package.replace("transitive", "late")
        for invalid in [
            late.replace("pypi.org", "example.org"),
            late.replace("registry =", "url ="),
            late.replace(_digest, "invalid"),
            late.replace(_url, "https://example.org/file.whl"),
        ]:
            self.path.write_text(_lock + invalid)
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                _check(self.path, self.now, unexpected_request)


if __name__ == "__main__":
    unittest.main()
