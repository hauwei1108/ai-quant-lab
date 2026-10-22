"""SDK-shaped exceptions must remain actionable without exporting provider text."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch, Mock

from tools.broker.tests.test_broker_cli import broker_cli, FakeSimulationApi, fake_simulation_session, snapshot_args, write_context


class SnapshotFailureContractTests(unittest.TestCase):
    def test_typed_login_timeout_does_not_depend_on_provider_message(self):
        fault = type("ShioajiTimeoutError", (TimeoutError,), {"__module__": "shioaji"})
        for message in ("Request expired", "token authorization timed out", "PRIVATE_ACCOUNT PRIVATE_SECRET"):
            with self.subTest(message=message), tempfile.TemporaryDirectory() as directory:
                api = SimpleNamespace(login=Mock(side_effect=fault(message)), logout=Mock())
                sdk = SimpleNamespace(__version__="1.7.3", Shioaji=Mock(return_value=api))
                context = write_context(directory, mode="simulation")
                args = snapshot_args(context, Path(directory) / "workspace/risk/snapshots/login.json", dry_run=False)
                with patch.object(broker_cli, "require_secrets", return_value=("fixture", "fixture")), patch.object(broker_cli, "quiet_import_shioaji", return_value=sdk):
                    with self.assertRaises(broker_cli.CliError) as raised:
                        broker_cli.command_simulation_snapshot(args)
                self.assertEqual(raised.exception.error_code, "broker_timeout")
                self.assertEqual(raised.exception.details["failure_stage"], "session_login")
                self.assertEqual(raised.exception.details["failure_kind"], "timeout")
                self.assertNotIn("PRIVATE", repr(raised.exception.details))
                self.assertEqual(api.login.call_count, 1)

    def test_sdk_errors_keep_safe_meaning_through_real_snapshot_command(self):
        cases = [
            ("ShioajiTimeoutError", TimeoutError, "timeout", None),
            # Shioaji 1.7.7 additions: both subclass the built-in that the
            # isinstance fallback used to report, so the kind is unchanged.
            ("ShioajiConnectionError", ConnectionError, "connection", None),
            ("ShioajiPermissionError", PermissionError, "local_io", None),
            ("TokenError", Exception, "authentication", 401),
            ("SystemMaintenance", Exception, "maintenance", 503),
            ("ValidationError", Exception, "invalid_data", 422),
            ("ServerError", Exception, "provider", None),
            ("UnknownProviderError", Exception, "unknown", None),
        ]
        for name, base, kind, provider_code in cases:
            with self.subTest(name=name), tempfile.TemporaryDirectory() as directory:
                fault = type(name, (base,), {"__module__": "shioaji"})
                account = SimpleNamespace(account_type="F", signed=False)
                api = FakeSimulationApi(account)
                context = write_context(directory, mode="simulation")
                output = Path(directory) / "workspace/risk/snapshots/failure.json"
                args = snapshot_args(context, output, dry_run=False)
                args.check_orders = True
                with patch.object(broker_cli, "simulation_session", side_effect=lambda **_: fake_simulation_session(account, api)), patch.object(api, "update_status", side_effect=fault("PRIVATE_ACCOUNT PRIVATE_SECRET")) as read:
                    with self.assertRaises(broker_cli.CliError) as raised:
                        broker_cli.command_simulation_snapshot(args)
                details = raised.exception.details
                self.assertEqual(details["failure_stage"], "orders_refresh")
                self.assertEqual(details["failure_kind"], kind)
                self.assertEqual(details.get("provider_code"), provider_code)
                self.assertIsInstance(details["elapsed_ms"], int)
                self.assertNotIn("PRIVATE", repr(details))
                self.assertEqual(read.call_count, 1)  # retry belongs to one Runtime read policy
                self.assertEqual(api.place_order_calls + api.cancel_order_calls, 0)
                self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
