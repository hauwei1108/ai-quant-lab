"""Exercise the real session-evidence CLI around an isolated KBar transport."""
from __future__ import annotations

import contextlib
import io
import json
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from tools.market.tests.test_market_cli import complete_day_kbars, market_cli


class SessionEvidenceRecoveryTests(unittest.TestCase):
    def run_cli(self, responses, clock=None, sleep=None, retry_interval=0):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        root = Path(temporary.name)
        context = root / "context.yaml"
        context.write_text("status: active\n", encoding="utf-8")
        output = root / "session-evidence" / "probe.json"
        near = SimpleNamespace(code="TMFJ6", delivery_month="202610", delivery_date="2026/10/21")
        far = SimpleNamespace(code="TMFK6", delivery_month="202611", delivery_date="2026/11/18")
        api = SimpleNamespace(
            Contracts=SimpleNamespace(Futures=SimpleNamespace(TMF=SimpleNamespace(TMFJ6=near, TMFK6=far))),
            kbars=Mock(side_effect=responses),
        )

        @contextlib.contextmanager
        def session():
            yield api, "1.7.3"

        argv = ["market", "session-evidence", "--product", "TMF", "--near-contract", "TMFJ6",
                "--next-contract", "TMFK6", "--date", "2026-10-06", "--context", str(context),
                "--output", str(output), "--retry-interval-seconds", str(retry_interval)]
        captured = io.StringIO()
        with patch.object(market_cli, "DATA_ROOT", root), \
                patch.object(market_cli, "require_read_only_shioaji_context", return_value=({}, context, "a" * 64)), \
                patch.object(market_cli, "realtime_market_session", side_effect=session), \
                patch.object(market_cli, "current_time", return_value=datetime(2026, 10, 6, 15, 0, tzinfo=market_cli.TAIPEI)), \
                patch.object(market_cli.sys, "argv", argv), \
                patch.object(market_cli.time_module, "sleep", side_effect=sleep or (lambda seconds: None)), \
                patch.object(market_cli.time_module, "monotonic", side_effect=clock or (lambda: 0.0)), contextlib.redirect_stdout(captured):
            code = market_cli.main()
        envelope = json.loads(captured.getvalue())
        self.assertEqual(json.loads(output.read_text(encoding="utf-8")), envelope)
        self.assertNotIn("PRIVATE_TRANSPORT_DETAIL", captured.getvalue())
        return code, envelope, api.kbars

    def bars(self, offset=0):
        return complete_day_kbars(date(2026, 10, 6), close_offset=offset)

    def test_current_mode_recovers_a_readonly_transport_timeout(self):
        code, result, request = self.run_cli([
            TimeoutError("PRIVATE_TRANSPORT_DETAIL"), self.bars(), self.bars(10),
        ])
        self.assertEqual(code, 0, result.get("error"))
        self.assertEqual(request.call_count, 3)
        self.assertFalse(result["data"]["historical_rehearsal"])
        self.assertTrue(result["data"]["session_complete"])
        self.assertEqual(result["data"]["contracts"][0]["bar_count"], 300)
        self.assertEqual(result["data"]["attempts"][0]["error_code"], "market_data_service_error")

    def test_exhaustion_preserves_stage_and_type_without_raw_error(self):
        code, result, request = self.run_cli([TimeoutError("PRIVATE_TRANSPORT_DETAIL")] * 3)
        self.assertEqual(code, 6)
        self.assertEqual(request.call_count, 3)
        self.assertEqual(result["error"]["code"], "day_session_evidence_unavailable")
        details = result["error"]["details"]["last_error_details"]
        self.assertEqual(details["failure_stage"], "kbars_request")
        self.assertEqual(details["exception_type"], "TimeoutError")

    def test_programming_error_is_diagnosable_and_not_retried(self):
        code, result, request = self.run_cli([TypeError("PRIVATE_TRANSPORT_DETAIL")])
        self.assertEqual(code, 6)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(result["error"]["code"], "internal_error")
        self.assertEqual(result["error"]["details"], {
            "failure_stage": "kbars_request", "exception_type": "TypeError",
        })

    def test_near_next_and_retries_share_one_bounded_deadline(self):
        elapsed = [0.0]
        def transport(contract, **kwargs):
            elapsed[0] += kwargs["timeout"] / 1000
            if contract.code == "TMFK6":
                raise TimeoutError("PRIVATE_TRANSPORT_DETAIL")
            return self.bars()
        code, result, request = self.run_cli(transport, clock=lambda: elapsed[0])
        self.assertEqual(code, 6)
        self.assertEqual(elapsed[0], 100.0)
        self.assertEqual([call.kwargs["timeout"] for call in request.call_args_list], [30000, 30000, 30000, 10000])
        self.assertEqual(result["error"]["code"], "day_session_evidence_unavailable")

    def test_next_contract_transport_failure_recovers_without_accepting_partial_evidence(self):
        code, result, request = self.run_cli([self.bars(), ConnectionResetError("PRIVATE_TRANSPORT_DETAIL"), self.bars(), self.bars(10)])
        self.assertEqual(code, 0, result.get("error"))
        self.assertEqual(request.call_count, 4)
        self.assertEqual(len(result["data"]["contracts"]), 2)

    def test_untrusted_exception_class_name_is_not_persisted(self):
        private_error = type("PRIVATE_TRANSPORT_DETAIL", (Exception,), {})
        code, result, request = self.run_cli([private_error("PRIVATE_TRANSPORT_DETAIL")])
        self.assertEqual(code, 6)
        self.assertEqual(request.call_count, 1)
        self.assertEqual(result["error"]["details"]["exception_type"], "OtherError")

    def test_retry_waits_consume_the_same_deadline(self):
        elapsed, waits = [0.0], []
        def transport(contract, **kwargs):
            elapsed[0] += kwargs["timeout"] / 1000
            raise TimeoutError("PRIVATE_TRANSPORT_DETAIL")
        def sleep(seconds):
            waits.append(seconds)
            elapsed[0] += seconds
        code, _, request = self.run_cli(transport, clock=lambda: elapsed[0], sleep=sleep, retry_interval=10)
        self.assertEqual(code, 6)
        self.assertEqual(elapsed[0], 100.0)
        self.assertEqual(waits, [10, 10])
        self.assertEqual([call.kwargs["timeout"] for call in request.call_args_list], [30000, 30000, 20000])


if __name__ == "__main__":
    unittest.main()
