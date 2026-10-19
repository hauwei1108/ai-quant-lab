"""The paired upgrade request generator emits only the bounded seven-field object."""

from datetime import datetime, timedelta, timezone
from importlib.util import module_from_spec, spec_from_file_location
import contextlib
import hashlib
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[2]
SPEC = spec_from_file_location("paper_upgrade_request", ROOT / "scripts/paper-upgrade-request.py")
MODULE = module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
TAIPEI = timezone(timedelta(hours=8))
IMAGE_OLD = "123456789012.dkr.ecr.ap-northeast-1.amazonaws.com/ai-quant-lab@sha256:" + "a" * 64
IMAGE_NEW = "123456789012.dkr.ecr.ap-northeast-1.amazonaws.com/ai-quant-lab@sha256:" + "c" * 64
BEFORE = {"release_id": "paper-2026-10-16", "context_sha256": "1" * 64, "program_sha256": "2" * 64, "image_digest": IMAGE_OLD}


def taipei(*parts):
    return datetime(*parts, tzinfo=TAIPEI)


def build(now, **overrides):
    values = {"before": dict(BEFORE), "target_release_id": "paper-2026-10-24", "target_image_digest": IMAGE_NEW,
              "host_bundle_sha256": "d" * 64, "now": now}
    values.update(overrides)
    return MODULE.build_request(**values)


class LastCompletedTradingDateTests(unittest.TestCase):
    def test_takeover_weekend_and_holiday_slots_use_friday(self):
        for now in (taipei(2026, 10, 24, 5, 30), taipei(2026, 10, 24, 14, 30), taipei(2026, 10, 25, 14, 30), taipei(2026, 10, 26, 7, 0)):
            with self.subTest(now=now):
                self.assertEqual(MODULE.last_completed_trading_date(now).isoformat(), "2026-10-23")

    def test_trading_date_completes_only_after_the_day_session_close(self):
        self.assertEqual(MODULE.last_completed_trading_date(taipei(2026, 10, 27, 6, 0)).isoformat(), "2026-10-23")
        self.assertEqual(MODULE.last_completed_trading_date(taipei(2026, 10, 27, 13, 44, 59)).isoformat(), "2026-10-23")
        self.assertEqual(MODULE.last_completed_trading_date(taipei(2026, 10, 27, 13, 45)).isoformat(), "2026-10-27")
        # The clock is read in Asia/Taipei even when the caller passes UTC.
        self.assertEqual(MODULE.last_completed_trading_date(datetime(2026, 10, 27, 6, 30, tzinfo=timezone.utc)).isoformat(), "2026-10-27")

    def test_extraordinary_closure_is_not_a_trading_date(self):
        self.assertEqual(MODULE.last_completed_trading_date(taipei(2026, 7, 11, 10, 0)).isoformat(), "2026-07-09")

    def test_unknown_year_fails_closed(self):
        with self.assertRaisesRegex(MODULE.RequestError, "official trading calendar required"):
            MODULE.last_completed_trading_date(taipei(2027, 1, 4, 14, 30))

    def test_year_boundary_reads_the_previous_versioned_year(self):
        with tempfile.TemporaryDirectory() as directory:
            calendars = Path(directory)
            shutil.copy(ROOT / "rules/calendars/taifex-2026.json", calendars / "taifex-2026.json")
            calendar = json.loads((calendars / "taifex-2026.json").read_text(encoding="utf-8"))
            calendar.update(year=2027, known_through="2027-01-31", scheduled_non_trading_dates=["2027-01-01"], extraordinary_non_trading_dates=[])
            (calendars / "taifex-2027.json").write_text(json.dumps(calendar), encoding="utf-8")
            self.assertEqual(MODULE.last_completed_trading_date(taipei(2027, 1, 2, 14, 30), calendars).isoformat(), "2026-12-31")
            calendar["runtime_policy"]["unknown_year_effect"] = "assume_open"
            (calendars / "taifex-2027.json").write_text(json.dumps(calendar), encoding="utf-8")
            with self.assertRaisesRegex(MODULE.RequestError, "calendar invalid"):
                MODULE.last_completed_trading_date(taipei(2027, 1, 4, 14, 30), calendars)

    def test_naive_clock_is_rejected(self):
        with self.assertRaises(MODULE.RequestError):
            MODULE.last_completed_trading_date(datetime(2026, 10, 24, 14, 30))


class BuildRequestTests(unittest.TestCase):
    def test_weekend_request_has_exact_seven_fields_and_two_field_target(self):
        raw, body = build(taipei(2026, 10, 24, 14, 30, 12, 345678))
        self.assertEqual(json.loads(raw), body)
        self.assertTrue(raw.endswith(b"\n"))
        self.assertLessEqual(len(raw), 8192)
        self.assertEqual(set(body), {"paper_upgrade_schema_version", "expected_before", "target", "host_bundle_sha256", "issued_at", "expires_at", "night_input_date"})
        self.assertEqual(body["paper_upgrade_schema_version"], 1)
        self.assertEqual(body["expected_before"], BEFORE)
        self.assertEqual(body["target"], {"release_id": "paper-2026-10-24", "image_digest": IMAGE_NEW})
        self.assertEqual(body["night_input_date"], "2026-10-23")
        self.assertEqual(body["issued_at"], "2026-10-24T14:30:12+08:00")
        issued, expires = datetime.fromisoformat(body["issued_at"]), datetime.fromisoformat(body["expires_at"])
        self.assertEqual(expires - issued, timedelta(minutes=30))

    def test_validity_is_bounded_by_the_go_cap(self):
        _, body = build(taipei(2026, 10, 24, 14, 30), validity_minutes=20)
        self.assertEqual(datetime.fromisoformat(body["expires_at"]) - datetime.fromisoformat(body["issued_at"]), timedelta(minutes=20))
        for minutes in (0, -1, 31, 60, True):
            with self.subTest(minutes=minutes), self.assertRaises(MODULE.RequestError):
                build(taipei(2026, 10, 24, 14, 30), validity_minutes=minutes)

    def test_night_input_older_than_go_bound_is_refused(self):
        # Lunar New Year: the last completed trading date is 9 days old.
        with self.assertRaisesRegex(MODULE.RequestError, "older than 7 days"):
            build(taipei(2026, 2, 20, 14, 30))
        # A lease that crosses midnight is measured at its latest Host date.
        with self.assertRaisesRegex(MODULE.RequestError, "older than 7 days"):
            build(taipei(2026, 2, 18, 23, 50))

    def test_bindings_are_validated_before_anything_is_written(self):
        cases = {
            "before_extra": {"before": {**BEFORE, "extra": "x"}},
            "before_sha": {"before": {**BEFORE, "context_sha256": "A" * 64}},
            "before_image": {"before": {**BEFORE, "image_digest": "ai-quant-lab:latest"}},
            "target_release": {"target_release_id": "-bad"},
            "target_image": {"target_image_digest": IMAGE_NEW.replace("@sha256:", ":")},
            "bundle": {"host_bundle_sha256": "d" * 63},
            "naive_clock": {"now": datetime(2026, 10, 24, 14, 30)},
        }
        for name, override in cases.items():
            with self.subTest(name=name), self.assertRaises(MODULE.RequestError):
                build(override.pop("now", taipei(2026, 10, 24, 14, 30)), **override)


class CommandLineTests(unittest.TestCase):
    def arguments(self, output):
        return ["--before-release-id", BEFORE["release_id"], "--before-context-sha256", BEFORE["context_sha256"],
                "--before-program-sha256", BEFORE["program_sha256"], "--before-image-digest", BEFORE["image_digest"],
                "--target-release-id", "paper-2026-10-24", "--target-image-digest", IMAGE_NEW,
                "--host-bundle-sha256", "d" * 64, "--output", str(output)]

    def test_writes_once_and_reports_the_exact_file_sha(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "paper-upgrade.json"
            stdout = io.StringIO()
            with contextlib.redirect_stdout(stdout):
                code = MODULE.main(self.arguments(output), now=taipei(2026, 10, 24, 14, 30))
            self.assertEqual(code, 0)
            summary = json.loads(stdout.getvalue())
            raw = output.read_bytes()
            self.assertEqual(summary["request_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(summary["night_input_date"], "2026-10-23")
            self.assertIs(summary["offsession_replay"], True)
            self.assertIs(summary["uploaded"], False)
            self.assertIs(summary["transaction_authority"], False)
            stderr = io.StringIO()
            with contextlib.redirect_stderr(stderr):
                code = MODULE.main(self.arguments(output), now=taipei(2026, 10, 24, 14, 35))
            self.assertEqual(code, 2)
            self.assertEqual(output.read_bytes(), raw, "existing request was replaced")
            self.assertIs(json.loads(stderr.getvalue())["written"], False)

    def test_refused_request_writes_nothing(self):
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "paper-upgrade.json"
            with contextlib.redirect_stderr(io.StringIO()):
                code = MODULE.main(self.arguments(output) + ["--validity-minutes", "45"], now=taipei(2026, 10, 24, 14, 30))
            self.assertEqual(code, 2)
            self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
