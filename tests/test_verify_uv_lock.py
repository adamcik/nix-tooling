import datetime as dt
import pathlib
import runpy
import unittest

_root = pathlib.Path(__file__).resolve().parents[1]
_verify = runpy.run_path(_root / "actions/verify-uv-lock/verify_uv_lock.py")["verify"]


class VerifyLockTest(unittest.TestCase):
    def setUp(self):
        self.uv = {"exclude-newer": "1 week"}
        self.now = dt.datetime(2026, 12, 28, tzinfo=dt.UTC)
        self.file = {
            "url": "https://files.pythonhosted.org/example.whl",
            "hash": "sha256:" + "a" * 64,
            "upload-time": "2020-01-01T00:00:00Z",
        }
        self.package = {
            "source": {"registry": "https://pypi.org/simple"},
            "name": "transitive",
            "version": "1.0",
            "wheels": [self.file],
        }
        self.lock = {"version": 1, "package": [self.package]}
        self.record = {
            "url": self.file["url"],
            "digests": {"sha256": "a" * 64},
            "upload_time_iso_8601": self.now.isoformat(),
            "yanked": False,
        }

    def release(self, name, version):
        self.assertEqual((name, version), ("transitive", "1.0"))
        return {"urls": [self.record]}

    def test_registry_time_overrides_forged_timestamp(self):
        with self.assertRaisesRegex(ValueError, "2027-01-04"):
            _verify(self.lock, self.now, self.release, self.uv)
        _verify(self.lock, self.now + dt.timedelta(days=7), self.release, self.uv)

    def test_minimum_and_longer_cooldowns(self):
        later = self.now + dt.timedelta(days=3)
        _verify(self.lock, later, self.release, {"exclude-newer": "3 days"})
        for policy in [{}, {"exclude-newer": "2 days"}, self.uv]:
            with self.subTest(policy=policy), self.assertRaises(ValueError):
                _verify(self.lock, later, self.release, policy)

    def test_security_exception_requires_both_pins_and_matching_lock(self):
        self.uv["exclude-newer-package"] = {"transitive": "0 days"}
        pin = "transitive==1.0"
        with self.assertRaises(ValueError):
            _verify(self.lock, self.now, self.release, self.uv, pin)
        self.uv["constraint-dependencies"] = [pin]
        for approval in ["", "transitive==1.1", "transitive>=1.0"]:
            with self.subTest(approval=approval), self.assertRaises(ValueError):
                _verify(self.lock, self.now, self.release, self.uv, approval)
        _verify(self.lock, self.now, self.release, self.uv, pin)
        for cutoff in [{}, {"transitive": "1 day"}]:
            policy = dict(self.uv, **{"exclude-newer-package": cutoff})
            with self.subTest(cutoff=cutoff), self.assertRaises(ValueError):
                _verify(self.lock, self.now, self.release, policy, pin)
        self.uv["constraint-dependencies"] = ["transitive==1.1"]
        with self.assertRaisesRegex(ValueError, "recheck"):
            _verify(self.lock, self.now, self.release, self.uv, "transitive==1.1")

    def test_approved_pin_still_requires_artifact_verification(self):
        pin = "transitive==1.0"
        self.uv["constraint-dependencies"] = [pin]
        self.uv["exclude-newer-package"] = {"transitive": "0 days"}
        self.file["hash"] = "sha256:wrong"
        with self.assertRaisesRegex(ValueError, "unknown"):
            _verify(self.lock, self.now, self.release, self.uv, pin)

    def test_added_sdist_must_match(self):
        self.package["sdist"] = dict(self.file, hash="sha256:wrong")
        with self.assertRaisesRegex(ValueError, "unknown"):
            _verify(self.lock, self.now, self.release, self.uv)

    def test_unverifiable_files_fail_even_after_cooldown(self):
        later = self.now + dt.timedelta(days=8)
        for change in [
            {"url": self.file["url"] + ".other"},
            {"yanked": True},
            {"yanked": None},
            {"upload_time_iso_8601": "2020-01-01"},
            {"upload_time_iso_8601": "2099-01-01T00:00:00Z"},
        ]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                _verify(
                    self.lock,
                    later,
                    lambda *_: {"urls": [self.record | change]},
                    self.uv,
                )

    def test_missing_upload_time(self):
        del self.record["upload_time_iso_8601"]
        with self.assertRaises(KeyError):
            _verify(self.lock, self.now, self.release, self.uv)

    def test_unsupported_sources_never_trigger_a_request(self):
        for source in [{"url": self.file["url"]}, {"registry": "https://example.org"}]:
            self.package["source"] = source
            with (
                self.subTest(source=source),
                self.assertRaisesRegex(ValueError, "PyPI"),
            ):
                _verify(self.lock, self.now, None, self.uv)


if __name__ == "__main__":
    unittest.main()
