import importlib.util
import base64
import copy
import gzip
import hashlib
import json
import math
import tempfile
import unittest
from argparse import Namespace
from datetime import date, datetime, timedelta
from pathlib import Path

import yaml

from tools.market.lib import historical_store


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("backtest_cli_under_test", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)


class BacktestHealthCapabilityTests(unittest.TestCase):
    def test_health_exposes_bear_friday_coverage_and_run_support(self):
        payload, code = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "bear_friday_exact_event_count"
            ]
        )
        self.assertNotIn(
            "tx-bear-friday-de-risking-intraday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertIn(
            "tx-bear-friday-de-risking-intraday",
            payload["data"]["supported_strategies"],
        )

    def test_health_exposes_txo_oi_center_migration_coverage_and_run_support(self):
        payload, code = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "txo_oi_center_migration_exact_event_count"
            ]
        )
        self.assertNotIn(
            "txo-oi-center-migration-regime-continuation-intraday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertIn(
            "txo-oi-center-migration-regime-continuation-intraday",
            payload["data"]["supported_strategies"],
        )

    def test_health_exposes_foreign_positioning_multiday_as_coverage_only(self):
        payload, code = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "foreign_positioning_multiday_exact_event_count"
            ]
        )
        self.assertIn(
            "tx-foreign-positioning-agreement-multiday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertNotIn(
            "tx-foreign-positioning-agreement-multiday",
            payload["data"]["supported_strategies"],
        )

    def test_health_exposes_gap_rejection_exact_event_count(self):
        (payload, code) = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "gap_rejection_exact_event_count"
            ]
        )

    def test_health_exposes_margin_deleveraging_coverage_without_run_support(self):
        (payload, code) = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "margin_deleveraging_exact_event_count"
            ]
        )
        self.assertIn(
            "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertNotIn(
            "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday",
            payload["data"]["supported_strategies"],
        )

    def test_health_exposes_institutional_disagreement_coverage_and_run_support(self):
        (payload, code) = BACKTEST.command_health(Namespace())

        self.assertEqual(code, 0)
        self.assertTrue(
            payload["data"]["research_regime_coverage_precheck"][
                "institutional_disagreement_exact_event_count"
            ]
        )
        self.assertNotIn(
            "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
            payload["data"]["coverage_only_engines"],
        )
        self.assertIn(
            "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
            payload["data"]["supported_strategies"],
        )


class TaifexClosingBidAskCoverageTests(unittest.TestCase):
    def test_sideway_candidate_preserves_both_directional_event_gates(self):
        candidate_path = (
            Path(__file__).resolve().parents[3]
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260829-taifex-closing-bid-ask-spread-sideway-reversal"
            / "candidates"
            / "taifex-closing-bid-ask-spread-sideway-reversal-0.1.0.yaml"
        )
        candidate, _, _ = BACKTEST.load_yaml(str(candidate_path), "Research Candidate")
        profile = BACKTEST.research_coverage_profile(candidate)
        self.assertEqual(profile["event_filter"]["minimum_long_events"], 30)
        self.assertEqual(profile["event_filter"]["minimum_short_events"], 30)

    def test_nearest_rank_uses_only_prior_complete_spreads(self):
        start = date(2024, 1, 1)
        series = []
        quote_rows = []
        for index in range(128):
            trading_day = start + timedelta(days=index)
            series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202406",
                    "open": 18000.0,
                    "close": 18010.0,
                    "trading_days_to_last_trading_day": 10,
                }
            )
            quote_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "202406",
                    "best_bid": 18000.0,
                    "best_ask": 18002.0 if index != 126 else 18040.0,
                }
            )
        profile = {
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bear",
                        "volatility": ["Normal"],
                        "allowed_positions": ["short"],
                    }
                ]
            },
            "event_filter": {
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "maximum_execution_calendar_gap_days": 4,
                "minimum_long_events": 0,
                "minimum_short_events": 1,
                "minimum_events_each_recent_window": 1,
                "direction_alignment": "Bear_short",
            },
        }
        result = BACKTEST.closing_bid_ask_spread_event_coverage(
            series,
            [{"direction": "Bear", "volatility": "Normal"}] * len(series),
            quote_rows,
            profile,
            start + timedelta(days=126),
            start + timedelta(days=127),
            3,
            [
                {
                    "name": "recent_oos_1",
                    "start": (start + timedelta(days=126)).isoformat(),
                    "end": (start + timedelta(days=127)).isoformat(),
                }
            ],
        )
        self.assertEqual(result["eligible_short_events"], 1)
        self.assertEqual(result["recent_window_event_counts"], {"recent_oos_1": 1})
        self.assertEqual(BACKTEST.nearest_rank_percentile([1.0, 2.0, 3.0, 4.0], 0.80), 4.0)

    def test_sideway_mapping_reverses_the_signal_day_direction(self):
        start = date(2024, 1, 1)
        series = []
        quote_rows = []
        for index in range(128):
            trading_day = start + timedelta(days=index)
            series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202406",
                    "open": 18000.0,
                    "close": 17990.0 if index == 126 else 18010.0,
                    "trading_days_to_last_trading_day": 10,
                }
            )
            quote_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "202406",
                    "best_bid": 18000.0,
                    "best_ask": 18002.0 if index != 126 else 18040.0,
                }
            )
        profile = {
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ]
            },
            "event_filter": {
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "maximum_execution_calendar_gap_days": 4,
                "minimum_long_events": 1,
                "minimum_short_events": 1,
                "minimum_events_each_recent_window": 1,
                "direction_alignment": "Sideway_negative_TX_long_positive_TX_short",
            },
        }
        result = BACKTEST.closing_bid_ask_spread_event_coverage(
            series,
            [{"direction": "Sideway", "volatility": "Normal"}] * len(series),
            quote_rows,
            profile,
            start + timedelta(days=126),
            start + timedelta(days=127),
            3,
            [
                {
                    "name": "recent_oos_1",
                    "start": (start + timedelta(days=126)).isoformat(),
                    "end": (start + timedelta(days=127)).isoformat(),
                }
            ],
        )
        self.assertEqual(result["eligible_long_events"], 1)
        self.assertEqual(result["eligible_short_events"], 0)
        self.assertEqual(result["minimum_long_events"], 1)


def operational_session_envelope(
    trading_date: date,
    sparse_next: bool = False,
) -> dict:
    contracts = []
    start = datetime.combine(
        trading_date,
        datetime.min.time(),
        tzinfo=BACKTEST.TAIPEI,
    ).replace(hour=8, minute=45)
    for code, delivery_month, offset in (
        ("TMFH6", "202608", 0),
        ("TMFI6", "202609", 10),
    ):
        bars = []
        for index in range(300):
            if sparse_next and offset and index % 10:
                continue
            open_value = 22000.0 + offset + index / 100
            bars.append(
                {
                    "timestamp": (start + timedelta(minutes=index)).isoformat(),
                    "open": open_value,
                    "high": open_value + 2,
                    "low": open_value - 2,
                    "close": open_value + 1,
                    "volume": float(10 + index) if offset == 0 else float(1 + index / 100),
                    "amount": float(1000 + index),
                    "source_timestamp_raw": str(index),
                    "timestamp_normalization": "taipei_wall_clock_epoch_repaired",
                }
            )
        bars_hash = hashlib.sha256(
            json.dumps(
                bars,
                ensure_ascii=False,
                separators=(",", ":"),
                sort_keys=True,
            ).encode("utf-8")
        ).hexdigest()
        contracts.append(
            {
                "code": code,
                "delivery_month": delivery_month,
                "canonical_contract": f"TMF{delivery_month}",
                "delivery_date": "",
                "bar_count": len(bars),
                "bar_coverage": "complete" if offset == 0 else "traded_bars",
                "first_bar_at": bars[0]["timestamp"],
                "last_bar_at": bars[-1]["timestamp"],
                "open": bars[0]["open"],
                "high": max(item["high"] for item in bars),
                "low": min(item["low"] for item in bars),
                "close": bars[-1]["close"],
                "volume": sum(item["volume"] for item in bars),
                "amount": sum(item["amount"] for item in bars),
                "timestamp_normalizations": [
                    "taipei_wall_clock_epoch_repaired"
                ],
                "bars_sha256": bars_hash,
                "bars": bars,
            }
        )
    pair_material = [
        {
            key: item[key]
            for key in (
                "code",
                "delivery_month",
                "canonical_contract",
                "bar_count",
                "bar_coverage",
                "first_bar_at",
                "last_bar_at",
                "open",
                "high",
                "low",
                "close",
                "volume",
                "bars_sha256",
            )
        }
        for item in contracts
    ]
    session_hash = hashlib.sha256(
        json.dumps(
            pair_material,
            ensure_ascii=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()
    return {
        "tool": "market",
        "command": "session-evidence",
        "status": "ok",
        "data": {
            "source": "sinopac_shioaji",
            "source_environment": "production_market_data",
            "product": "TMF",
            "date": trading_date.isoformat(),
            "session": "day",
            "session_complete": True,
            "contracts": contracts,
            "session_sha256": session_hash,
            "read_only": True,
            "account_queries": False,
            "subscribe_trade": False,
            "order_effect": "none",
        },
    }


def refresh_operational_session_hashes(envelope: dict, *, refresh_aggregates: bool = True) -> None:
    contracts = envelope["data"]["contracts"]
    for contract in contracts:
        bars = contract["bars"]
        contract["bar_count"] = len(bars)
        contract["first_bar_at"] = bars[0]["timestamp"] if bars else None
        contract["last_bar_at"] = bars[-1]["timestamp"] if bars else None
        contract["bars_sha256"] = hashlib.sha256(
            json.dumps(bars,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()
        ).hexdigest()
        if bars and refresh_aggregates:
            contract.update(open=bars[0]["open"],high=max(item["high"] for item in bars),
                            low=min(item["low"] for item in bars),close=bars[-1]["close"],
                            volume=sum(item["volume"] for item in bars))
    pair = [{key:item[key] for key in ("code","delivery_month","canonical_contract","bar_count","bar_coverage","first_bar_at","last_bar_at","open","high","low","close","volume","bars_sha256")} for item in contracts]
    envelope["data"]["session_sha256"] = hashlib.sha256(
        json.dumps(pair,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()
    ).hexdigest()


def operational_basis_envelope(trading_date: date, normalization: str = "taipei_wall_clock_epoch_repaired_bar_end", rehearsal: bool = False) -> dict:
    envelope = operational_session_envelope(trading_date)
    data = envelope["data"]
    data["product"] = "TX"
    data["historical_rehearsal"] = rehearsal
    for contract, (code, month) in zip(data["contracts"], (("TXFK6", "202611"), ("TXFL6", "202612"))):
        contract.update(code=code, delivery_month=month, canonical_contract=f"TXF{month}", timestamp_normalizations=[normalization])
        for bar in contract["bars"]:
            bar["timestamp_normalization"] = normalization
    refresh_operational_session_hashes(envelope)
    return envelope


class OperationalBasisEvidenceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        original = BACKTEST.SESSION_EVIDENCE_ROOT
        BACKTEST.SESSION_EVIDENCE_ROOT = self.root
        self.addCleanup(setattr, BACKTEST, "SESSION_EVIDENCE_ROOT", original)

    def write(self, name: str, envelope: dict) -> None:
        (self.root / name).write_text(json.dumps(envelope), encoding="utf-8")

    def test_the_start_labelled_1329_bar_is_the_minute_history_1330_price(self):
        # Evidence bars are start-labelled in either normalization: the
        # history's end-labelled 13:30 bar is the 13:29 slot (index 284).
        self.write("tx-basis-2026-11-04.json", operational_basis_envelope(date(2026, 11, 4)))
        self.write("tx-basis-2026-11-05.json", operational_basis_envelope(date(2026, 11, 5), normalization="taipei_wall_clock_epoch_repaired"))
        prices, evidence = BACKTEST.load_operational_basis_1330(date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual(prices, {"2026-11-04": ("202611", 22000.0 + 2.84 + 1), "2026-11-05": ("202611", 22000.0 + 2.84 + 1)})
        self.assertEqual([item["date"] for item in evidence], ["2026-11-04", "2026-11-05"])
        self.assertTrue(all(item["type"] == "operational_basis_session_evidence" and len(item["sha256"]) == 64 for item in evidence))

    def test_rehearsal_invalid_or_out_of_window_evidence_leaves_the_date_without_a_price(self):
        self.write("tx-basis-2026-11-04.json", operational_basis_envelope(date(2026, 11, 4), rehearsal=True))
        tampered = operational_basis_envelope(date(2026, 11, 5))
        tampered["data"]["contracts"][0]["bars"][284]["close"] = 1.0
        self.write("tx-basis-2026-11-05.json", tampered)
        self.write("tx-basis-2026-11-06.json", operational_basis_envelope(date(2026, 11, 7)))
        self.write("tx-basis-2026-12-01.json", operational_basis_envelope(date(2026, 12, 1)))
        self.write("tmf-2026-11-09-release.json", operational_basis_envelope(date(2026, 11, 9)))
        prices, evidence = BACKTEST.load_operational_basis_1330(date(2026, 11, 1), date(2026, 11, 30))
        self.assertEqual((prices, evidence), ({}, []))


class ProspectiveSignalWindowTests(unittest.TestCase):
    def setUp(self):
        self.originals = {
            "load_strategy": BACKTEST.load_strategy,
            "strategy_engine_id": BACKTEST.strategy_engine_id,
            "load_yaml": BACKTEST.load_yaml,
            "load_regime_spec": BACKTEST.load_regime_spec,
            "load_product_spec": BACKTEST.load_product_spec,
            "validate_product_alignment": BACKTEST.validate_product_alignment,
            "load_market": BACKTEST.load_market,
            "front_series": BACKTEST.front_series,
            "term_structure_series": BACKTEST.term_structure_series,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
            "load_official_market_calendar": BACKTEST.load_official_market_calendar,
            "apply_official_future_expiry_calendar": BACKTEST.apply_official_future_expiry_calendar,
            "evaluate_prior_day_intraday_signal": BACKTEST.evaluate_prior_day_intraday_signal,
        }
        self.fake_path = Path("workspace/fake.yaml")
        self.loaded_market_end = None
        BACKTEST.load_strategy = lambda *_args: (
            {"market": {"product": "TMF"}},
            self.fake_path,
            "strategy-hash",
        )
        BACKTEST.strategy_engine_id = (
            lambda *_args: "tx-prior-day-carry-intraday"
        )
        BACKTEST.load_yaml = lambda *_args: (
            {
                "start_date": "2026-01-01",
                "end_date": "2026-07-24",
                "session": "day",
            },
            self.fake_path,
            "config-hash",
        )
        BACKTEST.load_regime_spec = lambda *_args: (
            {"regime_spec_id": "test", "version": "1"},
            self.fake_path,
            "regime-hash",
        )
        BACKTEST.load_product_spec = lambda *_args: (
            {"product": "TMF"},
            self.fake_path,
            "product-hash",
        )
        BACKTEST.validate_product_alignment = lambda *_args: None

        def load_market(_product, _start, end):
            self.loaded_market_end = end
            return [], [{"type": "market_manifest", "sha256": "market-hash"}]

        BACKTEST.load_market = load_market
        BACKTEST.front_series = lambda *_args: []
        BACKTEST.term_structure_series = lambda *_args: []
        BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
        BACKTEST.load_official_market_calendar = lambda *_args: (
            {"holidays": []},
            self.fake_path,
            "calendar-hash",
        )
        BACKTEST.apply_official_future_expiry_calendar = lambda *_args: None
        BACKTEST.evaluate_prior_day_intraday_signal = (
            lambda *_args: {
                "as_of": "2026-07-27",
                "raw_signal": "flat",
            }
        )

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(BACKTEST, name, value)

    def args(self, *, as_of="2026-07-27", allow=False):
        return Namespace(
            strategy="tmf-prior-day-carry-intraday",
            version="0.1.0",
            data="TMF",
            config=str(self.fake_path),
            as_of=as_of,
            allow_prospective_as_of=allow,
        )

    def test_signal_rejects_after_config_end_by_default(self):
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_signal(self.args())
        self.assertEqual(error.exception.error_code, "signal_date_outside_config")
        self.assertIsNone(self.loaded_market_end)

    def test_signal_allows_explicit_prospective_extension_without_changing_config(self):
        payload, code = BACKTEST.command_signal(self.args(allow=True))
        self.assertEqual(code, 0)
        self.assertEqual(self.loaded_market_end, date(2026, 7, 27))
        window = payload["data"]["signal_window"]
        self.assertEqual(window["config_end_date"], "2026-07-24")
        self.assertEqual(window["as_of"], "2026-07-27")
        self.assertTrue(window["prospective_extension_requested"])
        self.assertTrue(window["prospective_extension_used"])
        self.assertTrue(window["historical_config_unchanged"])
        self.assertEqual(window["market_data_cutoff"], "2026-07-27")

    def test_prospective_extension_never_allows_date_before_config_start(self):
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_signal(
                self.args(as_of="2025-12-31", allow=True)
            )
        self.assertEqual(error.exception.error_code, "signal_date_outside_config")


class QualificationArtifactExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.original_run_root = BACKTEST.RUN_ROOT
        BACKTEST.RUN_ROOT = Path(self.temporary.name) / "runs"
        BACKTEST.RUN_ROOT.mkdir(parents=True)

    def tearDown(self):
        BACKTEST.RUN_ROOT = self.original_run_root
        self.temporary.cleanup()

    def test_export_reconstructs_only_the_exact_run_bytes(self):
        run_id = "bt-0123456789abcdefabcd"
        source = BACKTEST.RUN_ROOT / f"{run_id}.json"
        raw = json.dumps(
            {
                "run_id": run_id,
                "execution_status": "completed",
                "padding": "x" * 30000,
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        source.write_bytes(raw)

        first, code = BACKTEST.command_export(Namespace(run=run_id, chunk=0))

        self.assertEqual(code, 0)
        metadata = first["data"]
        chunks = [metadata["chunk"]]
        for index in range(1, metadata["chunk_count"]):
            payload, chunk_code = BACKTEST.command_export(
                Namespace(run=run_id, chunk=index)
            )
            self.assertEqual(chunk_code, 0)
            chunks.append(payload["data"]["chunk"])
        reconstructed = gzip.decompress(base64.b64decode("".join(chunks)))
        self.assertEqual(reconstructed, raw)
        self.assertEqual(metadata["artifact_id"], run_id)
        self.assertEqual(metadata["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(metadata["encoding"], "gzip+base64")
        self.assertTrue(metadata["read_only"])
        self.assertEqual(metadata["live_effect"], "none")

    def test_export_rejects_noncanonical_or_missing_run_ids(self):
        for run_id, code in (
            ("../../secret", "artifact_id_invalid"),
            ("bt-aaaaaaaaaaaaaaaaaaaa", "run_not_found"),
        ):
            with self.subTest(run_id=run_id):
                with self.assertRaises(BACKTEST.CliError) as error:
                    BACKTEST.command_export(Namespace(run=run_id, chunk=0))
                self.assertEqual(error.exception.error_code, code)

    def test_export_is_a_registered_public_cli_command(self):
        args = BACKTEST.build_parser().parse_args(
            ["export", "--run", "bt-0123456789abcdefabcd", "--chunk", "0"]
        )
        self.assertIs(args.handler, BACKTEST.command_export)

    def test_export_rejects_chunk_outside_the_artifact(self):
        run_id = "bt-0123456789abcdefabcd"
        (BACKTEST.RUN_ROOT / f"{run_id}.json").write_text(
            json.dumps({"run_id": run_id, "execution_status": "completed"}),
            encoding="utf-8",
        )
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_export(Namespace(run=run_id, chunk=99))
        self.assertEqual(error.exception.error_code, "chunk_not_found")

    def test_export_rejects_a_valid_named_symlink_leaving_the_run_root(self):
        run_id = "bt-0123456789abcdefabcd"
        outside = Path(self.temporary.name) / "outside.json"
        outside.write_text(
            json.dumps({"run_id": run_id, "execution_status": "completed"}),
            encoding="utf-8",
        )
        link = BACKTEST.RUN_ROOT / f"{run_id}.json"
        try:
            link.symlink_to(outside)
        except OSError as exc:
            self.skipTest(f"symlink unavailable: {exc}")
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_export(Namespace(run=run_id, chunk=0))
        self.assertEqual(error.exception.error_code, "artifact_source_not_allowed")


class InstitutionalSignalCommandTests(unittest.TestCase):
    def setUp(self):
        names = (
            "load_strategy",
            "strategy_engine_id",
            "load_yaml",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "load_market",
            "load_institutional_derivatives_market",
            "load_official_us_risk_market",
            "load_official_market_calendar",
            "apply_official_future_expiry_calendar",
            "apply_contract_expiry_calendar",
            "evaluate_institutional_signal",
        )
        self.originals = {name: getattr(BACKTEST, name, None) for name in names}
        self.fake_path = Path("workspace/fake.yaml")
        BACKTEST.load_strategy = lambda *_args: (
            {
                "market": {"product": "TMF"},
                "parameters": {"mechanism": "foreign_options_agreement_only"},
            },
            self.fake_path,
            "strategy-hash",
        )
        BACKTEST.strategy_engine_id = lambda *_args: "tx-foreign-positioning-global-intraday"
        BACKTEST.load_yaml = lambda *_args: (
            {"start_date": "2026-01-01", "end_date": "2026-08-10", "session": "day"},
            self.fake_path,
            "config-hash",
        )
        BACKTEST.load_regime_spec = lambda *_args: (
            {"regime_spec_id": "test", "version": "1"},
            self.fake_path,
            "regime-hash",
        )
        BACKTEST.load_product_spec = lambda *_args: (
            {"product": "TMF"},
            self.fake_path,
            "product-hash",
        )
        BACKTEST.validate_product_alignment = lambda *_args: None
        BACKTEST.load_market = lambda *_args: (
            [],
            [{"type": "market_manifest", "path": "market.json", "sha256": "market-hash"}],
        )
        BACKTEST.load_institutional_derivatives_market = lambda *_args: (
            [],
            [{"type": "institutional_market_manifest", "path": "institutional.json", "sha256": "institutional-hash"}],
        )
        BACKTEST.load_official_us_risk_market = lambda *_args: self.fail(
            "options-only signal must not require US data"
        )
        BACKTEST.load_official_market_calendar = lambda *_args: (
            {"holidays": []},
            self.fake_path,
            "calendar-hash",
        )
        BACKTEST.apply_official_future_expiry_calendar = lambda *_args: None
        BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
        BACKTEST.evaluate_institutional_signal = lambda *_args: {
            "as_of": "2026-08-11",
            "raw_signal": "short",
            "opening_gap_guard": {
                "execution_date": "2026-08-11",
                "contract": "202609",
                "prior_close": 45000.0,
                "maximum_directional_gap_return": 0.01,
            },
            "protective_stop_distance_points": 120.0,
            "end_of_day_flat": True,
        }

    def tearDown(self):
        for name, value in self.originals.items():
            if value is None:
                delattr(BACKTEST, name)
            else:
                setattr(BACKTEST, name, value)

    def test_signal_dispatches_options_only_rule_without_us_dependency(self):
        payload, code = BACKTEST.command_signal(
            Namespace(
                strategy="tmf-foreign-options-agreement-only",
                version="0.1.0",
                data="TMF",
                config=str(self.fake_path),
                as_of="2026-08-11",
                allow_prospective_as_of=True,
                session_evidence=None,
            )
        )

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["signal"]["raw_signal"], "short")
        self.assertEqual(
            payload["data"]["signal"]["opening_gap_guard"]["contract"],
            "202609",
        )
        self.assertTrue(
            any(item["type"] == "institutional_market_manifest" for item in payload["evidence"])
        )


class InstitutionalRegimeAttributionCommandTests(unittest.TestCase):
    def test_run_passes_versioned_historical_regimes_to_the_foreign_engine(self):
        names = (
            "RUN_ROOT",
            "load_run_subject",
            "strategy_engine_id",
            "load_yaml",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "load_market",
            "front_series",
            "contract_series",
            "load_minute_market",
            "load_official_us_risk_market",
            "load_institutional_derivatives_market",
            "tag_regimes",
            "evaluate_institutional_global_intraday",
        )
        originals = {name: getattr(BACKTEST, name) for name in names}
        captured = {}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_path = root / "input.yaml"
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.load_run_subject = lambda _args: (
                {
                    "stage": "idea",
                    "parameters": {},
                    "regime_spec": {
                        "id": "test-daily-two-dimensional",
                        "version": "1.0.0",
                        "path": "rules/test.yaml",
                    },
                },
                fake_path,
                "strategy-hash",
                "tmf-foreign-options-agreement-only",
                "0.1.0",
                "strategy",
            )
            BACKTEST.strategy_engine_id = (
                lambda *_args: "tx-foreign-positioning-global-intraday"
            )
            BACKTEST.load_yaml = lambda *_args: (
                {
                    "start_date": "2026-07-01",
                    "end_date": "2026-07-31",
                    "session": "day",
                },
                fake_path,
                "config-hash",
            )
            BACKTEST.load_regime_spec = lambda _strategy: (
                {
                    "regime_spec_id": "test-daily-two-dimensional",
                    "version": "1.0.0",
                },
                fake_path,
                "regime-hash",
            )
            BACKTEST.load_product_spec = lambda _strategy: (None, None, None)
            BACKTEST.validate_product_alignment = lambda *_args: None
            BACKTEST.load_market = lambda *_args: (
                [{"date": "2026-07-30"}],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            series = [
                {"date": "2026-07-30", "close": 100.0},
                {"date": "2026-07-31", "close": 90.0},
            ]
            BACKTEST.front_series = lambda _rows, _session: series
            BACKTEST.contract_series = lambda _rows, _session: []
            BACKTEST.load_minute_market = lambda *_args, **_kwargs: (
                [],
                [{"type": "minute_manifest", "sha256": "minute-hash"}],
            )
            BACKTEST.load_official_us_risk_market = lambda *_args: (
                [],
                [{"type": "us_manifest", "sha256": "us-hash"}],
            )
            BACKTEST.load_institutional_derivatives_market = lambda *_args: (
                [],
                [{"type": "institutional_manifest", "sha256": "institutional-hash"}],
            )
            expected_tags = [
                {
                    "date": "2026-07-30",
                    "direction": "Bear",
                    "volatility": "High",
                    "evidence": {},
                }
            ]
            BACKTEST.tag_regimes = lambda _series, _spec: expected_tags

            def evaluate(*_args, minute_days, regime_tags):
                captured["regime_tags"] = regime_tags
                return {
                    "metrics": {"round_trips": 0},
                    "regime_evidence": {
                        "attribution_lag": "prior_completed_day",
                        "uses_execution_day_regime": False,
                        "by_regime": {},
                    },
                    "period_log": [],
                    "trade_log": [],
                    "round_trip_log": [],
                    "warnings": [],
                }

            BACKTEST.evaluate_institutional_global_intraday = evaluate
            try:
                payload, exit_code = BACKTEST.command_run(
                    Namespace(
                        strategy="tmf-foreign-options-agreement-only",
                        version="0.1.0",
                        hypothesis_file=None,
                        data="TMF",
                        config=str(fake_path),
                    )
                )
                artifact = json.loads(
                    Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(exit_code, 0)
        self.assertEqual(captured["regime_tags"], expected_tags)
        self.assertEqual(
            artifact["result"]["regime_evidence"]["attribution_lag"],
            "prior_completed_day",
        )


class EngineFingerprintTests(unittest.TestCase):
    def test_registered_engine_fingerprint_is_deterministic(self):
        first, first_evidence = BACKTEST.build_engine_fingerprint(
            "tx-directional-carry"
        )
        second, second_evidence = BACKTEST.build_engine_fingerprint(
            "tx-directional-carry"
        )

        self.assertEqual(first["fingerprint"], second["fingerprint"])
        self.assertEqual(first["implementation_components"], second["implementation_components"])
        self.assertEqual(first["golden_tests"], second["golden_tests"])
        self.assertGreater(first["implementation_component_count"], 0)
        self.assertGreater(first["golden_test_count"], 0)
        self.assertTrue(first["full_file_hashes_excluded_from_fingerprint"])
        self.assertTrue(
            all(not item["included_in_fingerprint"] for item in first_evidence)
        )
        self.assertEqual(first_evidence, second_evidence)

    def test_engines_have_independent_behavior_surfaces(self):
        directional, _ = BACKTEST.build_engine_fingerprint("tx-directional-carry")
        confirmed, _ = BACKTEST.build_engine_fingerprint(
            "tx-sideway-confirmed-reversion"
        )

        self.assertNotEqual(directional["fingerprint"], confirmed["fingerprint"])
        self.assertIn(
            "run_term_structure_carry",
            directional["implementation_components"],
        )
        self.assertNotIn(
            "run_term_structure_carry",
            confirmed["implementation_components"],
        )
        self.assertIn(
            "run_confirmed_reversion",
            confirmed["implementation_components"],
        )

    def test_unregistered_engine_fails_closed(self):
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.build_engine_fingerprint("unknown-engine")

        self.assertEqual(
            context.exception.error_code,
            "fingerprint_engine_unsupported",
        )

    def test_missing_registered_component_fails_closed(self):
        original = BACKTEST.ENGINE_FINGERPRINT_SPECS["tx-directional-carry"]
        modified = json.loads(json.dumps(original))
        modified["implementation_components"].append("missing_component")
        BACKTEST.ENGINE_FINGERPRINT_SPECS["tx-directional-carry"] = modified
        try:
            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.build_engine_fingerprint("tx-directional-carry")
        finally:
            BACKTEST.ENGINE_FINGERPRINT_SPECS["tx-directional-carry"] = original

        self.assertEqual(
            context.exception.error_code,
            "fingerprint_component_missing",
        )

    def test_parser_routes_fingerprint_command(self):
        args = BACKTEST.build_parser().parse_args(
            ["fingerprint", "--engine", "tx-directional-carry"]
        )

        self.assertEqual(args.label, "fingerprint")
        self.assertEqual(args.engine, "tx-directional-carry")
        self.assertIs(args.handler, BACKTEST.command_fingerprint)


class TxUsLinkageDriftCoverageTests(unittest.TestCase):
    def _synthetic_rows(self, count):
        start = date(2016, 8, 12)
        sp500 = 2000.0
        nasdaq = 5000.0
        vix = 20.0
        tx_rows = []
        us_rows = []
        for offset in range(count):
            us_day = start + timedelta(days=offset)
            sp500 *= 1.0 + 0.001 * math.sin(offset / 7.0)
            nasdaq *= 1.0 + 0.0012 * math.cos(offset / 9.0)
            vix *= 1.0 + 0.002 * math.sin(offset / 11.0)
            us_rows.append(
                {
                    "date": us_day.isoformat(),
                    "sp500_close": sp500,
                    "nasdaq_close": nasdaq,
                    "vix_close": vix,
                    "observation_status": "complete",
                }
            )
            tx_day = us_day + timedelta(days=1)
            tx_rows.append(
                {
                    "date": tx_day.isoformat(),
                    "open": 100.0,
                    "close": 100.0 * (1.0 + 0.003 * math.sin(offset / 5.0)),
                }
            )
        return tx_rows, us_rows

    def _parameters(self):
        return {
            "feature_window": 20,
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "maximum_gap_days": 4,
            "trigger_percentile": 0.90,
            "historical_window": (date(2019, 1, 2), date(2022, 12, 30)),
            "recent_window": (date(2023, 1, 3), date(2025, 8, 19)),
        }

    def test_drift_calculation_does_not_use_future_rows(self):
        tx_rows, us_rows = self._synthetic_rows(700)
        first = BACKTEST.build_drift_coverage(
            tx_rows[:500], us_rows[:500], self._parameters()
        )
        extended = BACKTEST.build_drift_coverage(
            tx_rows, us_rows, self._parameters()
        )
        cutoff = tx_rows[499]["date"]
        self.assertEqual(
            first["drift_rows"],
            [row for row in extended["drift_rows"] if row["date"].isoformat() <= cutoff],
        )

    def test_drift_command_is_coverage_only(self):
        tx_rows, us_rows = self._synthetic_rows(3_300)
        market_rows = [
            {
                "date": row["date"],
                "contract_date": "202512",
                "trading_session": "position",
                "open": row["open"],
                "close": row["close"],
                "volume": 1000,
            }
            for row in tx_rows
            if row["date"] <= "2025-08-19"
        ]
        original_root = BACKTEST.ROOT
        original_market = BACKTEST.load_bounded_market_history
        original_us = BACKTEST.load_bounded_official_us_risk_market
        with tempfile.TemporaryDirectory() as temporary:
            BACKTEST.ROOT = Path(temporary)
            BACKTEST.load_bounded_market_history = lambda *_args: (
                market_rows,
                [{"type": "market_manifest", "sha256": "tx-bounded"}],
            )
            BACKTEST.load_bounded_official_us_risk_market = lambda *_args: (
                us_rows,
                [{"type": "official_us_market_manifest", "sha256": "us-bounded"}],
            )
            try:
                payload, code = BACKTEST.command_drift_coverage(
                    Namespace(
                        plan=str(
                            Path(__file__).resolve().parents[3]
                            / "workspace"
                            / "research"
                            / "cycles"
                            / "research-20260829-tx-us-linkage-drift-gate"
                            / "research-plan.yaml"
                        ),
                        output="workspace/research/cycles/drift/coverage.json",
                    )
                )
                artifact = json.loads(
                    Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                BACKTEST.ROOT = original_root
                BACKTEST.load_bounded_market_history = original_market
                BACKTEST.load_bounded_official_us_risk_market = original_us
        self.assertEqual(code, 0)
        self.assertFalse(payload["data"]["backtest_executed"])
        self.assertFalse(payload["data"]["signal_generated"])
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["direction_predicted"])
        self.assertFalse(artifact["position_sized"])

    def test_bounded_us_loader_rejects_only_future_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "official-us-close",
                        "dataset": "GlobalDailyClose",
                        "product": "US-RISK",
                        "snapshots": [
                            {
                                "requested_start": "2020-01-01",
                                "requested_end": "2026-01-01",
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.OFFICIAL_US_RISK_ROOT
            BACKTEST.OFFICIAL_US_RISK_ROOT = root
            try:
                with self.assertRaises(BACKTEST.CliError) as raised:
                    BACKTEST.load_bounded_official_us_risk_market(
                        date(2020, 1, 1), date(2025, 8, 19)
                    )
            finally:
                BACKTEST.OFFICIAL_US_RISK_ROOT = original_root
        self.assertEqual(raised.exception.error_code, "bounded_us_risk_missing")

    def test_drift_diagnostic_tags_existing_trades_without_filtering_them(self):
        drift_rows = [
            {"date": date(2025, 1, index + 1), "cash_only_research_gate": index < 10}
            for index in range(30)
        ]
        trades = [
            {
                "entry_date": date(2025, 1, index + 1).isoformat(),
                "net_pnl_points": -10.0 if index < 10 else 5.0,
            }
            for index in range(30)
        ]

        result = BACKTEST.diagnose_tx_us_linkage_drift_benchmark(
            trades,
            drift_rows,
            minimum_drift_tagged_round_trips=10,
            minimum_stable_round_trips=20,
        )

        self.assertEqual(result["decision"], "gate_warns_of_worse_trade_subset")
        self.assertEqual(result["drift_tagged_round_trips"], 10)
        self.assertEqual(result["stable_round_trips"], 20)
        self.assertFalse(result["filtered_counterfactual_calculated"])

    def test_parser_routes_drift_diagnostic_command(self):
        args = BACKTEST.build_parser().parse_args(
            [
                "drift-diagnostic",
                "--plan",
                "benchmark-plan.yaml",
                "--run",
                "bt-0123456789abcdefabcd",
                "--output",
                "workspace/research/cycles/drift/diagnostic.json",
            ]
        )
        self.assertIs(args.handler, BACKTEST.command_drift_diagnostic)


class ResearchCoveragePrecheckTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.originals = {
            "ROOT": BACKTEST.ROOT,
            "load_yaml": BACKTEST.load_yaml,
            "load_regime_spec": BACKTEST.load_regime_spec,
            "load_product_spec": BACKTEST.load_product_spec,
            "validate_product_alignment": BACKTEST.validate_product_alignment,
            "load_market": BACKTEST.load_market,
            "load_bounded_market_snapshot": BACKTEST.load_bounded_market_snapshot,
            "load_minute_market": BACKTEST.load_minute_market,
            "load_taiwan_top10_turnover_concentration": BACKTEST.load_taiwan_top10_turnover_concentration,
            "load_taiwan_down_turnover_share": BACKTEST.load_taiwan_down_turnover_share,
            "load_taiwan_day_trading_breadth": getattr(
                BACKTEST,
                "load_taiwan_day_trading_breadth",
                None,
            ),
            "load_taiwan_intraday_return_dispersion": getattr(
                BACKTEST,
                "load_taiwan_intraday_return_dispersion",
                None,
            ),
            "load_taiwan_gap_rejection_breadth": getattr(
                BACKTEST,
                "load_taiwan_gap_rejection_breadth",
                None,
            ),
            "TAIWAN_GAP_REJECTION_BREADTH_ROOT": getattr(
                BACKTEST,
                "TAIWAN_GAP_REJECTION_BREADTH_ROOT",
                None,
            ),
            "load_taiwan_weak_close_breadth": getattr(
                BACKTEST,
                "load_taiwan_weak_close_breadth",
                None,
            ),
            "load_taiwan_total_margin_purchase_money": getattr(
                BACKTEST,
                "load_taiwan_total_margin_purchase_money",
                None,
            ),
            "load_taiwan_loan_collateral_deleveraging_breadth": getattr(
                BACKTEST,
                "load_taiwan_loan_collateral_deleveraging_breadth",
                None,
            ),
            "load_taiwan_margin_short_covering_breadth": getattr(
                BACKTEST,
                "load_taiwan_margin_short_covering_breadth",
                None,
            ),
            "load_taiwan_leveraged_inverse_etf_attention": getattr(
                BACKTEST,
                "load_taiwan_leveraged_inverse_etf_attention",
                None,
            ),
            "load_twse_sector_total_return": getattr(
                BACKTEST,
                "load_twse_sector_total_return",
                None,
            ),
            "load_finmind_taiex_tpex_total_return": getattr(
                BACKTEST,
                "load_finmind_taiex_tpex_total_return",
                None,
            ),
            "load_finmind_government_bank_buy_sell_support": getattr(
                BACKTEST,
                "load_finmind_government_bank_buy_sell_support",
                None,
            ),
            "load_finmind_market_cap_narrow_leadership": getattr(
                BACKTEST,
                "load_finmind_market_cap_narrow_leadership",
                None,
            ),
            "load_txo_option_daily": getattr(
                BACKTEST,
                "load_txo_option_daily",
                None,
            ),
            "TXO_OPTION_DAILY_DATABASE": getattr(
                BACKTEST,
                "TXO_OPTION_DAILY_DATABASE",
                None,
            ),
            "load_taiwan_foreign_trust_disagreement_breadth": getattr(
                BACKTEST,
                "load_taiwan_foreign_trust_disagreement_breadth",
                None,
            ),
            "TAIWAN_WEAK_CLOSE_BREADTH_ROOT": getattr(
                BACKTEST,
                "TAIWAN_WEAK_CLOSE_BREADTH_ROOT",
                None,
            ),
            "front_series": BACKTEST.front_series,
            "term_structure_series": BACKTEST.term_structure_series,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
            "tag_regimes": BACKTEST.tag_regimes,
        }
        BACKTEST.ROOT = self.root
        self.candidate = {
            "candidate_schema_version": 5,
            "stage": "idea",
            "engine_id": "tx-sideway-confirmed-reversion",
            "market": {"product": "TMF"},
            "regime_spec": {
                "id": "tmf-daily-two-dimensional",
                "version": "1.0.0",
                "path": "rules/market-regime/tmf-daily-1.0.0.yaml",
            },
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Low"],
                        "allowed_positions": ["long", "short"],
                    }
                ]
            },
            "research_coverage": {"minimum_eligible_regime_observations": 12},
        }
        self.config = {
            "start_date": "2026-01-01",
            "end_date": "2026-01-15",
            "evaluation_start_date": "2026-01-01",
            "evaluation_end_date": "2026-01-15",
            "session": "day",
            "point_value_twd": 10,
            "minimum_trading_days_to_expiry": 3,
        }
        self.candidate_path = self.root / "candidate.yaml"
        self.config_path = self.root / "config.yaml"
        BACKTEST.load_yaml = lambda path, _label: (
            self.candidate if path == "candidate.yaml" else self.config,
            self.candidate_path if path == "candidate.yaml" else self.config_path,
            "candidate-hash" if path == "candidate.yaml" else "config-hash",
        )
        BACKTEST.load_regime_spec = lambda _candidate: (
            {"regime_spec_id": "tmf-daily-two-dimensional", "version": "1.0.0"},
            self.root / "regime.yaml",
            "regime-hash",
        )
        BACKTEST.load_product_spec = lambda _candidate: (
            {"product": "TMF", "point_value_twd": 10},
            self.root / "product.json",
            "product-hash",
        )
        BACKTEST.validate_product_alignment = lambda *_args: None
        BACKTEST.load_market = lambda *_args: ([], [{"type": "market_manifest", "sha256": "market-hash"}])
        self.series = [
            {"date": f"2026-01-{day:02d}", "close": 100.0}
            for day in range(1, 16)
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.apply_contract_expiry_calendar = lambda curves, _spec: [
            curve.update(
                {
                    "verified_last_trading_day": "2026-01-30",
                    "trading_days_to_last_trading_day": (
                        3 if curve["date"] == "2026-01-02" else 5
                    ),
                }
            )
            for curve in curves
        ]
        self.tags = [
            {"direction": "Sideway", "volatility": "Low"}
            if day <= 12
            else {"direction": "Bull", "volatility": "High"}
            for day in range(1, 16)
        ]
        BACKTEST.tag_regimes = lambda *_args: self.tags

    def tearDown(self):
        for name, value in self.originals.items():
            if value is None and not hasattr(BACKTEST, name):
                continue
            if value is None:
                delattr(BACKTEST, name)
            else:
                setattr(BACKTEST, name, value)
        self.temporary.cleanup()

    def args(self, name="coverage.json"):
        return Namespace(
            candidate="candidate.yaml",
            data="TMF",
            config="config.yaml",
            output=f"workspace/research/cycles/test/{name}",
        )

    def test_coverage_sufficient_is_immutable_and_has_no_performance_effect(self):
        payload, code = BACKTEST.command_coverage(self.args())
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 12)
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertFalse(artifact["strategy_registered"])
        again, again_code = BACKTEST.command_coverage(self.args())
        self.assertEqual(again_code, 0)
        self.assertEqual(payload["data"]["sha256"], again["data"]["sha256"])

    def test_coverage_insufficient_is_a_normal_research_stop(self):
        self.tags = [
            {"direction": "Sideway", "volatility": "Low"},
            *[{"direction": "Bull", "volatility": "High"} for _ in range(14)],
        ]
        payload, code = BACKTEST.command_coverage(self.args("insufficient.json"))
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_insufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 1)
        self.assertIn("不得登錄 Candidate", payload["warnings"][0])

    def test_coverage_can_use_only_the_prior_completed_day_regime(self):
        self.candidate["regime_attribution_lag"] = "prior_completed_day"
        self.tags = [
            {"direction": "Bull", "volatility": "High"},
            *[
                {"direction": "Sideway", "volatility": "Low"}
                for _ in range(14)
            ],
        ]

        payload, code = BACKTEST.command_coverage(self.args("prior-day.json"))

        self.assertEqual(code, 0)
        self.assertEqual(
            payload["data"]["coverage"]["eligible_regime_observations"],
            13,
        )
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertEqual(
            artifact["candidate_coverage_profile"]["regime_attribution_lag"],
            "prior_completed_day",
        )

    def test_coverage_requires_minimum_of_twelve_observations(self):
        self.candidate["research_coverage"]["minimum_eligible_regime_observations"] = 11
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_coverage(self.args("invalid.json"))
        self.assertEqual(error.exception.error_code, "research_coverage_minimum_invalid")

    def test_coverage_accepts_dealer_hedging_research_engine_without_running_performance(self):
        self.candidate["engine_id"] = "tx-dealer-hedging-pressure-intraday"

        payload, code = BACKTEST.command_coverage(self.args("dealer-hedging.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertFalse(payload["data"]["backtest_executed"])
        self.assertFalse(payload["data"]["strategy_registered"])

    def test_margin_deleveraging_coverage_counts_only_executable_bear_short_events(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(19)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
                        "source_name": "MarginPurchaseMoney",
                        "lookback_intervals": 5,
                        "minimum_negative_daily_changes": 3,
                        "require_negative_cumulative_change": True,
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_events_each_recent_window": 6,
                        "recent_windows": [
                            {
                                "name": "recent_oos_1",
                                "start": dates[6].isoformat(),
                                "end": dates[12].isoformat(),
                            },
                            {
                                "name": "recent_oos_2",
                                "start": dates[12].isoformat(),
                                "end": dates[18].isoformat(),
                            },
                        ],
                        "direction_alignment": "Bear_short",
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "data_start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[6].isoformat(),
                "evaluation_end_date": dates[18].isoformat(),
                "session": "day",
                "lookback_intervals": 5,
                "minimum_negative_daily_changes": 3,
                "require_negative_cumulative_change": True,
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": self.candidate["research_coverage"]["event_filter"]["recent_windows"],
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202502",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [
            {"direction": "Bear", "volatility": "Normal"}
            for _ in dates
        ]
        margin_rows = [
            {
                "date": trading_day.isoformat(),
                "name": "MarginPurchaseMoney",
                "today_balance_twd": 1_000_000 - 1_000 * index,
                "yesterday_balance_twd": 1_001_000 - 1_000 * index,
                "buy_twd": 0,
                "sell_twd": 1_000,
                "cash_repayment_twd": 0,
                "accounting_difference_twd": 0,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.load_taiwan_total_margin_purchase_money = lambda *_args: (
            margin_rows,
            [{"type": "market_manifest", "sha256": "margin-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("margin-deleveraging.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_loan_collateral_coverage_counts_prior_only_executable_bear_short_events(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(230)]
        windows = [
            {"name": "recent_oos_1", "start": dates[126].isoformat(), "end": dates[177].isoformat()},
            {"name": "recent_oos_2", "start": dates[178].isoformat(), "end": dates[-1].isoformat()},
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-loan-collateral-deleveraging-breadth-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 100,
                    "event_filter": {
                        "source_product": "TAIWAN-LOAN-COLLATERAL-BREADTH",
                        "source_dataset": "TaiwanStockLoanCollateralBalance",
                        "universe": "numeric_four_digit_common_stock",
                        "metric": "daily_deleveraging_breadth",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.70,
                        "percentile_method": "nearest_rank",
                        "minimum_long_events": 0,
                        "minimum_short_events": 100,
                        "minimum_events_each_recent_window": 40,
                        "recent_windows": windows,
                        "direction_alignment": "Bear_short",
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "data_start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[126].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "percentile_method": "nearest_rank",
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {"date": trading_day.isoformat(), "contract": "202509", "open": 100.0, "close": 99.0}
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bear", "volatility": "Normal"} for _ in dates]
        breadth_rows = [
            {
                "date": trading_day.isoformat(),
                "common_stock_count": 100,
                "deleveraging_stock_count": min(index, 100),
                "deleveraging_breadth": min(index, 100) / 100,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.load_taiwan_loan_collateral_deleveraging_breadth = lambda *_args: (
            breadth_rows,
            [{"type": "loan_collateral_database_batch", "sha256": "loan-collateral-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("loan-collateral.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 103)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 51, "recent_oos_2": 51},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_margin_maintenance_stress_coverage_counts_only_expanding_bear_short_events(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(19)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-margin-maintenance-stress-breadth-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-MARGIN-MAINTENANCE-ALL",
                        "stock_id_pattern": "^[1-9][0-9]{3}$",
                        "minimum_eligible_security_count": 100,
                        "stress_threshold_percent": 130.0,
                        "threshold_comparison": "strictly_less_than",
                        "require_stress_share_increase": True,
                        "prior_observation_maximum_calendar_gap_days": 4,
                        "require_negative_tx_signal_day_open_to_close": True,
                        "maximum_execution_calendar_gap_days": 4,
                        "direction_alignment": "Bear_short",
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_events_each_recent_window": 6,
                        "recent_windows": [
                            {"name": "recent_oos_1", "start": dates[6].isoformat(), "end": dates[12].isoformat()},
                            {"name": "recent_oos_2", "start": dates[12].isoformat(), "end": dates[18].isoformat()},
                        ],
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "data_start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[6].isoformat(),
                "evaluation_end_date": dates[18].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-MARGIN-MAINTENANCE-ALL",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "minimum_eligible_security_count": 100,
                "stress_threshold_percent": 130.0,
                "threshold_comparison": "strictly_less_than",
                "require_stress_share_increase": True,
                "prior_observation_maximum_calendar_gap_days": 4,
                "require_negative_tx_signal_day_open_to_close": True,
                "maximum_execution_calendar_gap_days": 4,
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": self.candidate["research_coverage"]["event_filter"]["recent_windows"],
            }
        )
        self.series = [
            {"date": trading_day.isoformat(), "contract": "202502", "open": 100.0, "close": 99.0}
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bear", "volatility": "Normal"} for _ in dates]
        stress_rows = [
            {
                "date": trading_day.isoformat(),
                "eligible_security_count": 100,
                "stress_security_count": index + 1,
                "stress_share": (index + 1) / 100,
                "stress_threshold_percent": 130.0,
                "threshold_comparison": "strictly_less_than",
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.load_taiwan_margin_maintenance_stress_breadth = lambda *_args: (
            stress_rows,
            [{"type": "margin_maintenance_market_database_batch", "sha256": "margin-maintenance-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("margin-maintenance-stress.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 6, "recent_oos_2": 6})
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_securities_lending_fee_crowding_coverage_counts_sideway_long_events(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(145)]
        windows = [
            {"name": "recent_oos_1", "start": dates[126].isoformat(), "end": dates[135].isoformat()},
            {"name": "recent_oos_2", "start": dates[135].isoformat(), "end": dates[144].isoformat()},
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [{"direction": "Sideway", "volatility": ["Low", "Normal"], "allowed_positions": ["long"]}]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 18,
                    "event_filter": {
                        "source_product": "TAIWAN-SECURITIES-LENDING-ALL",
                        "stock_id_pattern": "^[1-9][0-9]{3}$",
                        "minimum_unique_security_count": 100,
                        "per_stock_fee_aggregation": "volume_weighted_mean",
                        "daily_market_fee_aggregation": "cross_sectional_median",
                        "transaction_type_filter": "none",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.70,
                        "percentile_method": "nearest_rank",
                        "threshold_comparison": "at_or_above",
                        "maximum_execution_calendar_gap_days": 4,
                        "protective_stop_points": 380,
                        "direction_alignment": "Sideway_Low_Normal_long",
                        "minimum_long_events": 18,
                        "minimum_short_events": 0,
                        "minimum_events_each_recent_window": 9,
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "data_start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[126].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-SECURITIES-LENDING-ALL",
                "stock_id_pattern": "^[1-9][0-9]{3}$",
                "minimum_unique_security_count": 100,
                "per_stock_fee_aggregation": "volume_weighted_mean",
                "daily_market_fee_aggregation": "cross_sectional_median",
                "transaction_type_filter": "none",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "percentile_method": "nearest_rank",
                "threshold_comparison": "at_or_above",
                "maximum_execution_calendar_gap_days": 4,
                "minimum_trading_days_to_expiry": 3,
                "protective_stop_points": 380,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {"date": trading_day.isoformat(), "contract": "202512", "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.5}
            for trading_day in dates
        ]
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in dates]
        lending_rows = [
            {
                "date": trading_day.isoformat(),
                "unique_security_count": 120,
                "median_stock_fee_rate": float(index + 1),
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.load_taiwan_securities_lending_fee_crowding = lambda *_args: (
            lending_rows,
            [{"type": "securities_lending_market_database_batch", "sha256": "lending-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("securities-lending-fee.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 18)
        self.assertEqual(coverage["eligible_long_events"], 18)
        self.assertEqual(coverage["eligible_short_events"], 0)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 9, "recent_oos_2": 9})
        self.assertFalse(payload["data"]["backtest_executed"])

    def test_margin_short_covering_coverage_counts_only_executable_bear_long_events(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {
                "name": "recent_oos_1",
                "start": dates[1].isoformat(),
                "end": dates[7].isoformat(),
            },
            {
                "name": "recent_oos_2",
                "start": dates[7].isoformat(),
                "end": dates[13].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-MARGIN-SHORT-COVERING-BREADTH",
                        "minimum_active_security_count": 100,
                        "covering_breadth_threshold": 0.50,
                        "threshold_comparison": "strict_greater_than",
                        "require_positive_tx_signal_day_open_to_close": True,
                        "maximum_calendar_gap_days": 4,
                        "direction": "long",
                        "regime_direction": "Bear",
                        "minimum_direction_events": 12,
                        "minimum_events_each_recent_window": 6,
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "minimum_active_security_count": 100,
                "covering_breadth_threshold": 0.50,
                "threshold_comparison": "strict_greater_than",
                "require_positive_tx_signal_day_open_to_close": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202502",
                "open": 100.0,
                "close": 101.0,
            }
            for trading_day in dates
        ]
        self.tags = [
            {"direction": "Bear", "volatility": "Normal"}
            for _ in dates
        ]
        breadth_rows = [
            {
                "date": trading_day.isoformat(),
                "active_security_count": 100,
                "covering_security_count": 60,
                "new_shorting_security_count": 40,
                "margin_short_covering_breadth": 0.60,
            }
            for trading_day in dates
        ]
        BACKTEST.load_taiwan_margin_short_covering_breadth = lambda *_args, **_kwargs: (
            breadth_rows,
            [{"type": "market_manifest", "sha256": "margin-short-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("margin-short-covering.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 12)
        self.assertEqual(coverage["eligible_short_events"], 0)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_leveraged_inverse_etf_attention_coverage_counts_exact_sideway_reversals(self):
        dates = [date(2024, 1, 1) + timedelta(days=offset) for offset in range(265)]
        windows = [
            {
                "name": "recent_oos_1",
                "start": dates[252].isoformat(),
                "end": dates[258].isoformat(),
            },
            {
                "name": "recent_oos_2",
                "start": dates[258].isoformat(),
                "end": dates[264].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION",
                        "reference_window_complete_pair_days": 252,
                        "lower_percentile": 0.20,
                        "upper_percentile": 0.80,
                        "quantile_method": "nearest_rank",
                        "threshold_comparison": "strict",
                        "reference_excludes_current": True,
                        "require_same_direction_tx_signal_day": True,
                        "maximum_calendar_gap_days": 4,
                        "regime_direction": "Sideway",
                        "regime_volatility": ["Low", "Normal"],
                        "minimum_total_events": 12,
                        "minimum_long_events": 6,
                        "minimum_short_events": 6,
                        "minimum_events_each_recent_window": 6,
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[252].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[252].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "leveraged_etf": "00631L",
                "inverse_etf": "00632R",
                "value_field": "Trading_money",
                "reference_window_complete_pair_days": 252,
                "lower_percentile": 0.20,
                "upper_percentile": 0.80,
                "quantile_method": "nearest_rank",
                "threshold_comparison": "strict",
                "reference_excludes_current": True,
                "require_same_direction_tx_signal_day": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = []
        attention_rows = []
        for index, trading_day in enumerate(dates):
            if index < 252:
                share = 0.4 if index % 2 == 0 else 0.6
                open_price, close_price = 100.0, 100.0
            elif index < 264 and index % 2 == 0:
                share = 0.2
                open_price, close_price = 100.0, 99.0
            elif index < 264:
                share = 0.8
                open_price, close_price = 100.0, 101.0
            else:
                share = 0.5
                open_price, close_price = 100.0, 100.0
            self.series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202501",
                    "open": open_price,
                    "close": close_price,
                }
            )
            attention_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "leveraged_attention_share": share,
                }
            )
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"}
            for _ in dates
        ]
        BACKTEST.load_taiwan_leveraged_inverse_etf_attention = lambda *_args, **_kwargs: (
            attention_rows,
            [{"type": "market_manifest", "sha256": "etf-attention-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("etf-attention.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 6)
        self.assertEqual(coverage["eligible_short_events"], 6)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_twse_sector_relative_strength_coverage_counts_ai_era_sideway_reversals(self):
        dates = [date(2023, 1, 1) + timedelta(days=offset) for offset in range(266)]
        windows = [
            {
                "name": "ai_era_oos_1",
                "start": dates[253].isoformat(),
                "end": dates[259].isoformat(),
            },
            {
                "name": "ai_era_oos_2",
                "start": dates[259].isoformat(),
                "end": dates[265].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-twse-sector-relative-strength-sideway-reversal-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                        "electronic_field": "electronic_total_return_index",
                        "financial_field": "financial_insurance_total_return_index",
                        "signal_field": "electronic_return_minus_financial_return",
                        "reference_observations": 252,
                        "lower_percentile": 0.20,
                        "upper_percentile": 0.80,
                        "quantile_method": "nearest_rank",
                        "threshold_comparison": "strict",
                        "reference_excludes_current": True,
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Sideway_reverse_sector_relative_return",
                        "regime_direction": "Sideway",
                        "regime_volatility": ["Low", "Normal"],
                        "minimum_total_events": 12,
                        "minimum_long_events": 6,
                        "minimum_short_events": 6,
                        "minimum_recent_window_events": {
                            "ai_era_oos_1": 6,
                            "ai_era_oos_2": 5,
                        },
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[253].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[253].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                "electronic_field": "electronic_total_return_index",
                "financial_field": "financial_insurance_total_return_index",
                "signal_field": "electronic_return_minus_financial_return",
                "reference_observations": 252,
                "lower_percentile": 0.20,
                "upper_percentile": 0.80,
                "quantile_method": "nearest_rank",
                "threshold_comparison": "strict",
                "reference_excludes_current": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 100.0,
            }
            for trading_day in dates
        ]
        electronic_level = 1000.0
        sector_rows = []
        for index, trading_day in enumerate(dates):
            if index == 0:
                relative_return = 0.0
            elif index <= 252:
                relative_return = -0.01 if index % 2 == 0 else 0.01
            elif index < 265:
                relative_return = -0.03 if index % 2 == 0 else 0.03
            else:
                relative_return = 0.0
            electronic_level *= 1.0 + relative_return
            sector_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "electronic_total_return_index": electronic_level,
                    "financial_insurance_total_return_index": 1000.0,
                }
            )
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"}
            for _ in dates
        ]
        BACKTEST.load_twse_sector_total_return = lambda *_args, **_kwargs: (
            sector_rows,
            [{"type": "market_manifest", "sha256": "sector-total-return-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("sector-relative-strength.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 6)
        self.assertEqual(coverage["eligible_short_events"], 6)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"ai_era_oos_1": 6, "ai_era_oos_2": 6},
        )
        self.assertEqual(
            coverage["minimum_recent_window_events"],
            {"ai_era_oos_1": 6, "ai_era_oos_2": 5},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_twse_sector_five_day_leadership_coverage_counts_only_exact_sideway_continuations(self):
        dates = [date(2021, 1, 1) + timedelta(days=offset) for offset in range(18)]
        windows = [
            {
                "name": "recent_oos_1",
                "start": dates[4].isoformat(),
                "end": dates[10].isoformat(),
            },
            {
                "name": "recent_oos_2",
                "start": dates[10].isoformat(),
                "end": dates[17].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                        "electronic_field": "electronic_total_return_index",
                        "financial_field": "financial_insurance_total_return_index",
                        "signal_field": "electronic_five_day_return_minus_financial_five_day_return",
                        "lookback_complete_observations": 5,
                        "threshold": 0.0,
                        "threshold_comparison": "strict",
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Sideway_follow_sector_five_day_leadership",
                        "regime_direction": "Sideway",
                        "regime_volatility": ["Low", "Normal"],
                        "minimum_total_events": 12,
                        "minimum_long_events": 6,
                        "minimum_short_events": 6,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 6,
                            "recent_oos_2": 6,
                        },
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "data_start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[4].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                "electronic_field": "electronic_total_return_index",
                "financial_field": "financial_insurance_total_return_index",
                "signal_field": "electronic_five_day_return_minus_financial_five_day_return",
                "lookback_complete_observations": 5,
                "threshold": 0.0,
                "threshold_comparison": "strict",
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 100.0,
            }
            for trading_day in dates
        ]
        electronic_levels = [1000.0] * 4
        for index in range(4, len(dates)):
            direction = 1.0 if index % 2 == 0 else -1.0
            electronic_levels.append(electronic_levels[index - 4] * (1.0 + 0.01 * direction))
        sector_rows = [
            {
                "date": trading_day.isoformat(),
                "electronic_total_return_index": electronic_levels[index],
                "financial_insurance_total_return_index": 1000.0,
            }
            for index, trading_day in enumerate(dates)
        ]
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"}
            for _ in dates
        ]
        BACKTEST.load_twse_sector_total_return = lambda *_args, **_kwargs: (
            sector_rows,
            [{"type": "market_manifest", "sha256": "sector-total-return-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("sector-five-day-leadership.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 13)
        self.assertEqual(coverage["eligible_long_events"], 7)
        self.assertEqual(coverage["eligible_short_events"], 6)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 7},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_twse_limit_imbalance_coverage_counts_only_exact_regime_continuations(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(17)]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[8].isoformat()},
            {"name": "recent_oos_2", "start": dates[9].isoformat(), "end": dates[16].isoformat()},
        ]
        self.candidate.update(
            {
                "engine_id": "tx-twse-limit-imbalance-regime-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        },
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        },
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TWSE-BREADTH",
                        "advance_limit_field": "advance_limits",
                        "decline_limit_field": "decline_limits",
                        "comparison": "strict_greater_side_only",
                        "sideway_direction_mapping": "more_advance_limits_long_more_decline_limits_short",
                        "bear_direction_mapping": "more_decline_limits_short_otherwise_cash",
                        "equal_counts_result": "cash",
                        "minimum_limit_count": "none",
                        "percentile_or_rolling_threshold": "none",
                        "maximum_calendar_gap_days": 4,
                        "minimum_total_events": 12,
                        "minimum_long_events": 5,
                        "minimum_short_events": 7,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 4,
                            "recent_oos_2": 7,
                        },
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "data_start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TWSE-BREADTH",
                "advance_limit_field": "advance_limits",
                "decline_limit_field": "decline_limits",
                "comparison": "strict_greater_side_only",
                "sideway_direction_mapping": "more_advance_limits_long_more_decline_limits_short",
                "bear_direction_mapping": "more_decline_limits_short_otherwise_cash",
                "equal_counts_result": "cash",
                "minimum_limit_count": "none",
                "percentile_or_rolling_threshold": "none",
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {"date": trading_day.isoformat(), "contract": "202512", "open": 100.0, "close": 100.0}
            for trading_day in dates
        ]
        limit_pairs = [
            (2, 1), (2, 0), (0, 2), (0, 3), (3, 0), (1, 1), (0, 2), (4, 0),
            (0, 3), (0, 4), (3, 0), (0, 2), (2, 0), (0, 5), (4, 0), (0, 3), (1, 0),
        ]
        breadth_rows = [
            {
                "date": trading_day.isoformat(),
                "market": "TWSE",
                "scope": "stocks",
                "advances": 400,
                "advance_limits": advance_limits,
                "declines": 400,
                "decline_limits": decline_limits,
            }
            for trading_day, (advance_limits, decline_limits) in zip(dates, limit_pairs)
        ]
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Bear", "volatility": "Normal"},
            {"direction": "Bear", "volatility": "High"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Bull", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Low"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Bear", "volatility": "Low"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Low"},
            {"direction": "Bear", "volatility": "High"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Normal"},
            {"direction": "Sideway", "volatility": "Normal"},
        ]
        BACKTEST.load_twse_market_breadth = lambda *_args, **_kwargs: (
            breadth_rows,
            [{"type": "market_manifest", "sha256": "twse-limit-breadth-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("twse-limit-imbalance.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 5)
        self.assertEqual(coverage["eligible_short_events"], 7)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 4, "recent_oos_2": 7},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_taiex_tpex_relative_risk_appetite_coverage_counts_only_executable_bear_shorts(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {
                "name": "recent_oos_1",
                "start": dates[1].isoformat(),
                "end": dates[7].isoformat(),
            },
            {
                "name": "ai_era_oos_2",
                "start": dates[7].isoformat(),
                "end": dates[13].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
                        "taiex_field": "taiex_total_return_index",
                        "tpex_field": "tpex_total_return_index",
                        "signal_field": "tpex_return_minus_taiex_return",
                        "require_negative_relative_return": True,
                        "require_negative_tx_signal_day_open_to_close": True,
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Bear_short",
                        "minimum_total_events": 12,
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 6,
                            "ai_era_oos_2": 6,
                        },
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
                "taiex_field": "taiex_total_return_index",
                "tpex_field": "tpex_total_return_index",
                "signal_field": "tpex_return_minus_taiex_return",
                "require_negative_relative_return": True,
                "require_negative_tx_signal_day_open_to_close": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [
            {"direction": "Bear", "volatility": "Normal"}
            for _ in dates
        ]
        tpex_level = 1000.0
        paired_rows = []
        for trading_day in dates:
            paired_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "taiex_total_return_index": 1000.0,
                    "tpex_total_return_index": tpex_level,
                }
            )
            tpex_level *= 0.99
        BACKTEST.load_finmind_taiex_tpex_total_return = lambda *_args, **_kwargs: (
            paired_rows,
            [{"type": "market_manifest", "sha256": "taiex-tpex-total-return-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("taiex-tpex-risk-appetite.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "ai_era_oos_2": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_government_bank_support_coverage_counts_only_executable_sideway_longs(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {
                "name": "recent_oos_1",
                "start": dates[1].isoformat(),
                "end": dates[7].isoformat(),
            },
            {
                "name": "recent_oos_2",
                "start": dates[7].isoformat(),
                "end": dates[13].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-government-bank-support-sideway-rebound-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
                        "signal_field": "net_buy_amount_twd",
                        "require_positive_government_bank_net_buy": True,
                        "require_negative_tx_signal_day_open_to_close": True,
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Sideway_negative_TX_long",
                        "known_provider_missing_dates": [
                            "2023-01-11",
                            "2023-03-16",
                            "2023-04-06",
                            "2023-10-25",
                            "2025-03-26",
                        ],
                        "minimum_total_events": 12,
                        "minimum_long_events": 12,
                        "minimum_short_events": 0,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 6,
                            "recent_oos_2": 6,
                        },
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
                "signal_field": "net_buy_amount_twd",
                "require_positive_government_bank_net_buy": True,
                "require_negative_tx_signal_day_open_to_close": True,
                "known_provider_missing_dates": [
                    "2023-01-11",
                    "2023-03-16",
                    "2023-04-06",
                    "2023-10-25",
                    "2025-03-26",
                ],
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"}
            for _ in dates
        ]
        support_rows = [
            {
                "date": trading_day.isoformat(),
                "net_buy_amount_twd": 100.0,
            }
            for trading_day in dates
        ]
        BACKTEST.load_finmind_government_bank_buy_sell_support = (
            lambda *_args, **_kwargs: (
                support_rows,
                [{"type": "market_manifest", "sha256": "government-bank-hash"}],
            )
        )

        payload, code = BACKTEST.command_coverage(self.args("government-bank-support.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 12)
        self.assertEqual(coverage["eligible_short_events"], 0)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_market_cap_narrow_leadership_coverage_counts_only_executable_sideway_shorts(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {
                "name": "recent_oos_1",
                "start": dates[1].isoformat(),
                "end": dates[7].isoformat(),
            },
            {
                "name": "recent_oos_2",
                "start": dates[7].isoformat(),
                "end": dates[13].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                        "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                        "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                        "require_positive_market_cap_weighted_return": True,
                        "require_negative_cross_sectional_median_return": True,
                        "require_positive_tx_signal_day_open_to_close": True,
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Sideway_positive_TX_short",
                        "minimum_total_events": 12,
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 6,
                            "recent_oos_2": 6,
                        },
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                "require_positive_market_cap_weighted_return": True,
                "require_negative_cross_sectional_median_return": True,
                "require_positive_tx_signal_day_open_to_close": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 101.0,
            }
            for trading_day in dates
        ]
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"}
            for _ in dates
        ]
        leadership_rows = [
            {
                "date": trading_day.isoformat(),
                "market_cap_weighted_intraday_return": 0.01,
                "cross_sectional_median_intraday_return": -0.005,
            }
            for trading_day in dates
        ]
        BACKTEST.load_finmind_market_cap_narrow_leadership = (
            lambda *_args, **_kwargs: (
                leadership_rows,
                [{"type": "market_manifest", "sha256": "market-cap-leadership-hash"}],
            )
        )

        payload, code = BACKTEST.command_coverage(self.args("market-cap-leadership.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_market_cap_relative_breadth_coverage_counts_bear_shorts_without_absolute_sign_filter(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {"name": "recent_oos_1", "start": dates[1].isoformat(), "end": dates[7].isoformat()},
            {"name": "recent_oos_2", "start": dates[7].isoformat(), "end": dates[13].isoformat()},
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                        "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                        "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                        "require_market_cap_weighted_above_median": True,
                        "require_negative_tx_signal_day_open_to_close": True,
                        "absolute_sign_requirement": "none",
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Bear_negative_TX_short",
                        "minimum_total_events": 12,
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_recent_window_events": {"recent_oos_1": 6, "recent_oos_2": 6},
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                "require_market_cap_weighted_above_median": True,
                "require_negative_tx_signal_day_open_to_close": True,
                "absolute_sign_requirement": "none",
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bear", "volatility": "Normal"} for _ in dates]
        leadership_rows = [
            {
                "date": trading_day.isoformat(),
                "market_cap_weighted_intraday_return": -0.01,
                "cross_sectional_median_intraday_return": -0.02,
            }
            for trading_day in dates
        ]
        BACKTEST.load_finmind_market_cap_narrow_leadership = (
            lambda *_args, **_kwargs: (
                leadership_rows,
                [{"type": "market_manifest", "sha256": "market-cap-relative-breadth-hash"}],
            )
        )

        payload, code = BACKTEST.command_coverage(self.args("market-cap-relative-breadth.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 6, "recent_oos_2": 6})
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_market_cap_relative_breadth_coverage_counts_sideway_breakdown_shorts(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {"name": "recent_oos_1", "start": dates[1].isoformat(), "end": dates[7].isoformat()},
            {"name": "recent_oos_2", "start": dates[7].isoformat(), "end": dates[13].isoformat()},
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                        "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                        "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                        "require_market_cap_weighted_above_median": True,
                        "require_negative_tx_signal_day_open_to_close": True,
                        "absolute_sign_requirement": "none",
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Sideway_negative_TX_short",
                        "minimum_total_events": 12,
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_recent_window_events": {"recent_oos_1": 6, "recent_oos_2": 6},
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                "require_market_cap_weighted_above_median": True,
                "require_negative_tx_signal_day_open_to_close": True,
                "absolute_sign_requirement": "none",
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in dates]
        leadership_rows = [
            {
                "date": trading_day.isoformat(),
                "market_cap_weighted_intraday_return": -0.01,
                "cross_sectional_median_intraday_return": -0.02,
            }
            for trading_day in dates
        ]
        BACKTEST.load_finmind_market_cap_narrow_leadership = (
            lambda *_args, **_kwargs: (
                leadership_rows,
                [{"type": "market_manifest", "sha256": "market-cap-sideway-breakdown-hash"}],
            )
        )

        payload, code = BACKTEST.command_coverage(self.args("market-cap-sideway-breakdown.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 6, "recent_oos_2": 6})
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_cross_sectional_median_two_day_coverage_counts_sideway_breakdown_shorts(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(15)]
        windows = [
            {"name": "recent_oos_1", "start": dates[2].isoformat(), "end": dates[8].isoformat()},
            {"name": "recent_oos_2", "start": dates[8].isoformat(), "end": dates[14].isoformat()},
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                        "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                        "consecutive_negative_median_days": 2,
                        "median_threshold": 0,
                        "threshold_comparison": "strictly_less_than",
                        "require_negative_tx_on_second_signal_day": True,
                        "require_negative_tx_on_first_signal_day": False,
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Sideway_two_day_negative_median_negative_TX_short",
                        "minimum_total_events": 12,
                        "minimum_long_events": 0,
                        "minimum_short_events": 12,
                        "minimum_recent_window_events": {"recent_oos_1": 6, "recent_oos_2": 6},
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[2].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                "consecutive_negative_median_days": 2,
                "median_threshold": 0,
                "threshold_comparison": "strictly_less_than",
                "require_negative_tx_on_second_signal_day": True,
                "require_negative_tx_on_first_signal_day": False,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in dates]
        breadth_rows = [
            {
                "date": trading_day.isoformat(),
                "cross_sectional_median_intraday_return": -0.01,
            }
            for trading_day in dates
        ]
        BACKTEST.load_finmind_market_cap_narrow_leadership = (
            lambda *_args, **_kwargs: (
                breadth_rows,
                [{"type": "market_manifest", "sha256": "two-day-median-sideway-breakdown-hash"}],
            )
        )

        payload, code = BACKTEST.command_coverage(self.args("two-day-median-sideway-breakdown.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 12)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 6, "recent_oos_2": 6})
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("pnl", json.dumps(artifact).lower())

    def test_institutional_disagreement_coverage_counts_sideway_reversals_without_performance(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(14)]
        windows = [
            {
                "name": "recent_discovery",
                "start": dates[1].isoformat(),
                "end": dates[7].isoformat(),
            },
            {
                "name": "recent_validation",
                "start": dates[7].isoformat(),
                "end": dates[13].isoformat(),
            },
        ]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                        "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
                        "signal_day_tx_return": "nonzero",
                        "direction_alignment": "Sideway_reverse_signal_day_return",
                        "minimum_long_events": 0,
                        "minimum_short_events": 0,
                        "minimum_events_each_recent_window": 6,
                        "recent_windows": windows,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "session": "day",
                "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                "disagreement_rule": "disagreement_stock_count > agreement_stock_count",
                "signal_day_tx_return": "nonzero",
                "direction_rule": "reverse_signal_day_tx_return",
                "required_regime": "Sideway",
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202502",
                "open": 100.0,
                "close": 101.0 if index % 2 == 0 else 99.0,
            }
            for index, trading_day in enumerate(dates)
        ]
        self.tags = [
            {"direction": "Sideway", "volatility": "Normal"}
            for _ in dates
        ]
        disagreement_rows = [
            {
                "date": trading_day.isoformat(),
                "agreement_stocks": 40,
                "disagreement_stocks": 60,
                "eligible_stocks": 100,
                "disagreement_state": True,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for trading_day in dates[1:-1]
        ]
        BACKTEST.load_taiwan_foreign_trust_disagreement_breadth = lambda *_args: (
            disagreement_rows,
            [{"type": "market_manifest", "sha256": "disagreement-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("institutional-disagreement.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 6)
        self.assertEqual(coverage["eligible_short_events"], 6)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_discovery": 6, "recent_validation": 6},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_total_turnover_coverage_counts_exact_long_and_short_events_without_performance(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(140)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-total-turnover-participation-intraday",
                "market": {"product": "TX"},
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        },
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        },
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                        "signal_field": "total_turnover_money_twd",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.70,
                        "minimum_long_events": 6,
                        "minimum_short_events": 6,
                        "direction_alignment": "Bull_positive_long_Bear_negative_short",
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = []
        self.tags = []
        turnover_rows = []
        for index, trading_day in enumerate(dates):
            positive = index % 2 == 0
            self.series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202512",
                    "open": 100.0,
                    "close": 101.0 if positive else 99.0,
                }
            )
            self.tags.append(
                {
                    "direction": "Bull" if positive else "Bear",
                    "volatility": "Normal",
                }
            )
            turnover_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "total_turnover_money_twd": 100 if index < 126 else 200,
                }
            )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_turnover(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                turnover_rows,
                [{"type": "market_manifest", "sha256": "turnover-hash"}],
            )

        BACKTEST.load_taiwan_top10_turnover_concentration = load_turnover

        payload, code = BACKTEST.command_coverage(self.args("total-turnover.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 7)
        self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], 6)
        self.assertEqual(payload["data"]["coverage"]["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(row["date"]) for row in self.series},
        )
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_bull_total_turnover_coverage_counts_recent_long_events_without_performance(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(250)]
        split_date = dates[187]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "event_filter": {
                        "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                        "signal_field": "total_turnover_money_twd",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.70,
                        "require_positive_tx_signal_day_open_to_close": True,
                        "maximum_calendar_gap_days": 4,
                        "direction_alignment": "Bull_positive_long_only",
                        "minimum_total_events": 120,
                        "minimum_long_events": 120,
                        "minimum_short_events": 0,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 40,
                            "recent_oos_2": 40,
                        },
                        "recent_windows": [
                            {
                                "name": "recent_oos_1",
                                "start": dates[0].isoformat(),
                                "end": (split_date - timedelta(days=1)).isoformat(),
                            },
                            {
                                "name": "recent_oos_2",
                                "start": split_date.isoformat(),
                                "end": dates[-1].isoformat(),
                            },
                        ],
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "require_positive_tx_signal_day_open_to_close": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": self.candidate["research_coverage"]["event_filter"]["recent_windows"],
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 101.0,
            }
            for trading_day in dates
        ]
        self.tags = [
            {"direction": "Bull", "volatility": "Normal"}
            for _ in dates
        ]
        turnover_rows = [
            {
                "date": trading_day.isoformat(),
                "total_turnover_money_twd": 100 if index < 126 else 200,
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        BACKTEST.load_taiwan_top10_turnover_concentration = lambda *_args, **_kwargs: (
            turnover_rows,
            [{"type": "market_manifest", "sha256": "turnover-hash"}],
        )

        payload, code = BACKTEST.command_coverage(self.args("bull-total-turnover.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_regime_observations"], 123)
        self.assertEqual(coverage["eligible_long_events"], 123)
        self.assertEqual(coverage["eligible_short_events"], 0)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 61, "recent_oos_2": 62},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_down_turnover_dominance_sideway_coverage_counts_next_day_short_events_only(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(130)]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[64].isoformat()},
            {"name": "recent_oos_2", "start": dates[65].isoformat(), "end": dates[-1].isoformat()},
        ]
        event_filter = {
            "source_product": "TAIWAN-DOWN-TURNOVER-SHARE",
            "signal_field": "down_turnover_share",
            "denominator": "up_turnover_money_twd + down_turnover_money_twd",
            "short_threshold": 0.5,
            "threshold_comparison": "strictly_greater",
            "require_tx_signal_day_direction": False,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_down_turnover_dominance_short",
            "minimum_total_events": 120,
            "minimum_long_events": 0,
            "minimum_short_events": 120,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "source_product": event_filter["source_product"],
                "signal_field": event_filter["signal_field"],
                "denominator": event_filter["denominator"],
                "short_threshold": 0.5,
                "threshold_comparison": "strictly_greater",
                "require_tx_signal_day_direction": False,
                "minimum_directional_security_count": 100,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0 if index % 2 else 101.0,
            }
            for index, trading_day in enumerate(dates)
        ]
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in dates]
        down_turnover_rows = [
            {
                "date": trading_day.isoformat(),
                "up_turnover_money_twd": 40,
                "down_turnover_money_twd": 60,
                "down_turnover_share": 0.6,
                "directional_security_count": 500,
            }
            for trading_day in dates
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        BACKTEST.load_taiwan_down_turnover_share = lambda *_args: (
            down_turnover_rows,
            [{"type": "market_manifest", "sha256": "down-turnover-hash"}],
        )

        args = self.args("down-turnover-sideway.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_regime_observations"], 128)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 128)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 63, "recent_oos_2": 64})
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("metrics", artifact)

    def test_down_turnover_dominance_coverage_fails_closed_on_frozen_cash_conditions(self):
        dates = [
            date(2025, 1, 1) + timedelta(days=offset if offset <= 100 else offset + 4)
            for offset in range(140)
        ]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[69].isoformat()},
            {"name": "recent_oos_2", "start": dates[70].isoformat(), "end": dates[-1].isoformat()},
        ]
        event_filter = {
            "source_product": "TAIWAN-DOWN-TURNOVER-SHARE",
            "signal_field": "down_turnover_share",
            "denominator": "up_turnover_money_twd + down_turnover_money_twd",
            "short_threshold": 0.5,
            "threshold_comparison": "strictly_greater",
            "require_tx_signal_day_direction": False,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_down_turnover_dominance_short",
            "minimum_total_events": 120,
            "minimum_long_events": 0,
            "minimum_short_events": 120,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Sideway", "volatility": ["Low", "Normal"], "allowed_positions": ["short"]}
                    ]
                },
                "research_coverage": {"minimum_eligible_regime_observations": 120, "event_filter": event_filter},
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "source_product": event_filter["source_product"],
                "signal_field": event_filter["signal_field"],
                "denominator": event_filter["denominator"],
                "short_threshold": 0.5,
                "threshold_comparison": "strictly_greater",
                "require_tx_signal_day_direction": False,
                "minimum_directional_security_count": 100,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0 if index % 2 else 101.0,
            }
            for index, trading_day in enumerate(dates)
        ]
        self.series[71]["contract"] = "202601"
        self.series[91]["open"] = None
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in dates]
        self.tags[29] = {"direction": "Bull", "volatility": "Normal"}
        self.tags[39] = {"direction": "Bear", "volatility": "Normal"}
        self.tags[49] = {"direction": "Sideway", "volatility": "High"}
        self.tags[59] = {"direction": "uncertain", "volatility": "uncertain"}
        down_turnover_rows = [
            {
                "date": trading_day.isoformat(),
                "up_turnover_money_twd": 40,
                "down_turnover_money_twd": 60,
                "down_turnover_share": 0.6,
                "directional_security_count": 500,
            }
            for trading_day in dates
            if trading_day != dates[20]
        ]
        equality_row = next(row for row in down_turnover_rows if row["date"] == dates[10].isoformat())
        equality_row.update(
            {"up_turnover_money_twd": 50, "down_turnover_money_twd": 50, "down_turnover_share": 0.5}
        )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        BACKTEST.apply_contract_expiry_calendar = lambda curves, _spec: [
            curve.update(
                {
                    "verified_last_trading_day": "2025-12-31",
                    "trading_days_to_last_trading_day": 2 if curve["date"] == dates[81].isoformat() else 5,
                }
            )
            for curve in curves
        ]
        BACKTEST.load_taiwan_down_turnover_share = lambda *_args: (
            down_turnover_rows,
            [{"type": "market_manifest", "sha256": "down-turnover-hash"}],
        )

        args = self.args("down-turnover-cash-conditions.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_short_events"], 125)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 62, "recent_oos_2": 62})

    def test_bear_friday_coverage_counts_only_real_fridays_with_prior_bear(self):
        thursdays = [date(2010, 1, 7) + timedelta(days=7 * offset) for offset in range(90)]
        dates = [day for thursday in thursdays for day in (thursday, thursday + timedelta(days=1))]
        windows = [
            {"name": "old_stress", "start": dates[0].isoformat(), "end": dates[59].isoformat()},
            {"name": "recent_oos_1", "start": dates[60].isoformat(), "end": dates[119].isoformat()},
            {"name": "recent_oos_2", "start": dates[120].isoformat(), "end": dates[-1].isoformat()},
        ]
        event_filter = {
            "timezone": "Asia/Taipei",
            "eligible_iso_weekday": 5,
            "holiday_substitution": "none",
            "preholiday_filter": "none",
            "maximum_prior_regime_calendar_gap_days": 4,
            "direction_alignment": "prior_completed_Bear_Friday_short",
            "minimum_total_events": 80,
            "minimum_long_events": 0,
            "minimum_short_events": 80,
            "minimum_window_events": {"old_stress": 30, "recent_oos_1": 20, "recent_oos_2": 20},
            "windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "tx-bear-friday-de-risking-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Bear", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["short"]}
                    ]
                },
                "research_coverage": {"minimum_eligible_regime_observations": 80, "event_filter": event_filter},
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "timezone": "Asia/Taipei",
                "eligible_iso_weekday": 5,
                "holiday_substitution": "none",
                "preholiday_filter": "none",
                "minimum_trading_days_to_expiry": 3,
                "maximum_prior_regime_calendar_gap_days": 4,
                "evaluation_windows": windows,
            }
        )
        self.series = [
            {"date": trading_day.isoformat(), "contract": "201212", "open": 100.0, "close": 1.0}
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bear", "volatility": "Normal"} for _ in dates]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        BACKTEST.apply_contract_expiry_calendar = lambda curves, _spec: [
            curve.update(
                {"verified_last_trading_day": "2012-12-31", "trading_days_to_last_trading_day": 3}
            )
            for curve in curves
        ]

        args = self.args("bear-friday.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_regime_observations"], 90)
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 90)
        self.assertEqual(
            coverage["window_event_counts"],
            {"old_stress": 30, "recent_oos_1": 30, "recent_oos_2": 30},
        )
        self.assertEqual(coverage["failed_gates"], [])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_market_cap_leadership_bull_coverage_counts_next_day_long_events_without_tx_filter(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(130)]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[64].isoformat()},
            {"name": "recent_oos_2", "start": dates[65].isoformat(), "end": dates[-1].isoformat()},
        ]
        event_filter = {
            "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            "market_cap_weighted_field": "market_cap_weighted_intraday_return",
            "cross_sectional_median_field": "cross_sectional_median_intraday_return",
            "require_positive_market_cap_weighted_return": True,
            "require_market_cap_weighted_above_median": True,
            "require_tx_signal_day_direction": False,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Bull_positive_weighted_leadership_long",
            "minimum_total_events": 120,
            "minimum_long_events": 120,
            "minimum_short_events": 0,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Bull", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["long"]}
                    ]
                },
                "research_coverage": {"minimum_eligible_regime_observations": 120, "event_filter": event_filter},
            }
        )
        self.config.update(
            {
                "data_start_date": dates[0].isoformat(),
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "source_product": event_filter["source_product"],
                "market_cap_weighted_field": event_filter["market_cap_weighted_field"],
                "cross_sectional_median_field": event_filter["cross_sectional_median_field"],
                "require_positive_market_cap_weighted_return": True,
                "require_market_cap_weighted_above_median": True,
                "require_tx_signal_day_direction": False,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 99.0 if index % 2 else 101.0,
            }
            for index, trading_day in enumerate(dates)
        ]
        self.tags = [{"direction": "Bull", "volatility": "Normal"} for _ in dates]
        leadership_rows = [
            {
                "date": trading_day.isoformat(),
                "market_cap_weighted_intraday_return": 0.01,
                "cross_sectional_median_intraday_return": 0.0,
            }
            for trading_day in dates
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        BACKTEST.load_finmind_market_cap_narrow_leadership = lambda *_args, **_kwargs: (
            leadership_rows,
            [{"type": "market_manifest", "sha256": "market-cap-hash"}],
        )

        args = self.args("market-cap-bull.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_regime_observations"], 128)
        self.assertEqual(coverage["eligible_long_events"], 128)
        self.assertEqual(coverage["eligible_short_events"], 0)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 63, "recent_oos_2": 64})
        self.assertEqual(coverage["failed_gates"], [])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_opening_countermove_failure_coverage_counts_strict_bull_and_bear_events_without_performance(self):
        older_dates = [date(2021, 1, 4) + timedelta(days=offset) for offset in range(26)]
        recent_dates = [date(2024, 1, 2) + timedelta(days=offset) for offset in range(25)]
        dates = older_dates + recent_dates
        windows = [
            {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
            {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
        ]
        self.series = [
            {"date": trading_day.isoformat(), "contract": "202512", "open": 100.0, "close": 100.0}
            for trading_day in dates
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.load_bounded_market_snapshot = lambda *_args: (
            [],
            [{"type": "market_manifest", "sha256": "bounded-market-hash"}],
        )

        def minute_days(specialist):
            result = []
            for day_index, trading_day in enumerate(dates):
                if day_index == 3:
                    continue
                start_at = datetime.combine(trading_day, datetime.min.time(), tzinfo=BACKTEST.TAIPEI).replace(
                    hour=8,
                    minute=46,
                )
                bars = []
                for minute_index in range(300):
                    timestamp = (start_at + timedelta(minutes=minute_index)).isoformat()
                    close = 100.0
                    if minute_index == 14:
                        close = 99.0 if specialist == "bull_long" else 101.0
                    elif minute_index == 29:
                        close = 101.0 if specialist == "bull_long" else 99.0
                    if day_index == 1 and minute_index == 14:
                        close = 100.0
                    if day_index == 2 and minute_index == 29:
                        close = 100.0
                    bars.append(
                        {
                            "timestamp": timestamp,
                            "open": 100.0,
                            "high": 102.0,
                            "low": 98.0,
                            "close": close,
                            "volume": 1,
                        }
                    )
                result.append({"date": trading_day.isoformat(), "contract": "TXFR1", "bars": bars})
            return result

        for specialist, regime_direction, expected_long, expected_short in (
            ("bull_long", "Bull", 47, 0),
            ("bear_short", "Bear", 0, 47),
        ):
            with self.subTest(specialist=specialist):
                allowed_position = "long" if specialist == "bull_long" else "short"
                self.candidate.update(
                    {
                        "engine_id": "tx-regime-opening-countermove-failure-intraday",
                        "market": {"product": "TX", "contract": "TXFR1", "session": "day", "frequency": "1m"},
                        "parameters": {
                            "mechanism": "opening_countermove_failure",
                            "specialist": specialist,
                            "opening_reference_timestamp": "08:46",
                            "first_half_close_timestamp": "09:00",
                            "full_observation_close_timestamp": "09:15",
                            "entry_timestamp": "09:16",
                            "exit_timestamp": "13:45",
                        },
                        "regime_attribution_lag": "prior_complete_day",
                        "regime_eligibility": {
                            "applicable": [
                                {
                                    "direction": regime_direction,
                                    "volatility": ["Low", "Normal", "High"],
                                    "allowed_positions": [allowed_position],
                                }
                            ]
                        },
                        "research_coverage": {
                            "minimum_eligible_regime_observations": 40,
                            "event_filter": {
                                "specialist": specialist,
                                "minimum_total_events": 40,
                                "minimum_long_events": 40 if specialist == "bull_long" else 0,
                                "minimum_short_events": 40 if specialist == "bear_short" else 0,
                                "minimum_recent_window_events": {"recent_oos_1": 15, "recent_oos_2": 15},
                                "recent_windows": windows,
                            },
                        },
                    }
                )
                self.config.update(
                    {
                        "start_date": "2020-03-23",
                        "end_date": "2025-08-19",
                        "evaluation_start_date": "2020-03-23",
                        "evaluation_end_date": "2025-08-19",
                        "specialist": specialist,
                        "recent_oos_windows": windows,
                        "final_unseen_history": {
                            "start": "2025-08-20",
                            "end": "2026-08-19",
                            "access": "sealed",
                        },
                        "performance_metrics": "forbidden_in_coverage_scope",
                    }
                )
                self.tags = [
                    {"direction": regime_direction, "volatility": "Normal"}
                    for _ in dates
                ]
                BACKTEST.tag_regimes = lambda *_args: self.tags
                sealed_end_seen = None

                def load_minutes(_product, _start, _end, *, sealed_end, **_kwargs):
                    nonlocal sealed_end_seen
                    sealed_end_seen = sealed_end
                    return (
                        minute_days(specialist),
                        [{"type": "shioaji_futures_kbars_1m_manifest", "sha256": f"minute-{specialist}"}],
                    )

                BACKTEST.load_minute_market = load_minutes
                args = self.args(f"opening-countermove-{specialist}.json")
                args.data = "TX"
                payload, code = BACKTEST.command_coverage(args)
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))

                self.assertEqual(code, 0)
                self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
                self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], expected_long)
                self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], expected_short)
                self.assertEqual(
                    payload["data"]["coverage"]["recent_window_event_counts"],
                    {"recent_oos_1": 22, "recent_oos_2": 25},
                )
                self.assertEqual(sealed_end_seen, date(2025, 8, 19))
                self.assertFalse(artifact["performance_metrics_calculated"])
                self.assertFalse(artifact["signal_generated"])
                serialized = json.dumps(artifact, sort_keys=True).lower()
                self.assertNotIn("net_pnl", serialized)
                self.assertNotIn("win_rate", serialized)
                self.assertNotIn("sharpe", serialized)

    def test_txo_downside_skew_coverage_counts_only_prior_bear_next_day_shorts(self):
        dates = []
        cursor = date(2024, 1, 2)
        while len(dates) < 140:
            if cursor.weekday() < 5:
                dates.append(cursor)
            cursor += timedelta(days=1)
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[69].isoformat(), "minimum_events": 40},
            {"name": "recent_oos_2", "start": dates[70].isoformat(), "end": dates[-1].isoformat(), "minimum_events": 40},
        ]
        parameters = {
            "option_session": "position",
            "monthly_contract_only": True,
            "expiry_calendar_days": {"minimum": 15, "maximum": 45},
            "put_target_moneyness": 0.95,
            "call_target_moneyness": 1.05,
            "maximum_absolute_target_moneyness_error": 0.005,
            "option_price_field": "settlement_price",
            "minimum_open_interest": 1,
            "skew_formula": "natural_log_put_over_call",
            "skew_change_lookback": 5,
            "minimum_trading_days_to_expiry": 3,
        }
        event_filter = {
            "minimum_total_events": 100,
            "minimum_short_events": 100,
            "minimum_long_events": 0,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "txo-downside-skew-bear-continuation-intraday",
                "market": {"product": "TX", "signal_product": "TXO", "execution_product": "TX"},
                "parameters": parameters,
                "regime_attribution_lag": "prior_complete_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Bear", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["short"]}
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 100,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "minimum_calendar_days_to_option_expiry": 15,
                "maximum_calendar_days_to_option_expiry": 45,
                "put_target_moneyness": 0.95,
                "call_target_moneyness": 1.05,
                "maximum_absolute_target_moneyness_error": 0.005,
                "minimum_option_open_interest": 1,
                "skew_change_lookback": 5,
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": windows,
                "minimum_total_events": 100,
                "minimum_short_events": 100,
                "minimum_long_events": 0,
                "final_unseen_history": {
                    "start": date(2025, 8, 20),
                    "end": date(2026, 8, 19),
                    "access": "sealed",
                },
                "performance_metrics": "forbidden_in_coverage_scope",
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202412",
                "near_contract": "202412",
                "open": 100.0,
                "close": 99.0,
                "trading_days_to_last_trading_day": 10,
            }
            for trading_day in dates
        ]
        curve_series = []
        option_rows = []
        for index, trading_day in enumerate(dates):
            expiry_year = trading_day.year
            expiry_month = trading_day.month
            first = date(expiry_year, expiry_month, 1)
            expiry = first + timedelta(days=(2 - first.weekday()) % 7 + 14)
            if (expiry - trading_day).days < 15:
                expiry_month += 1
                if expiry_month == 13:
                    expiry_month = 1
                    expiry_year += 1
            contract = f"{expiry_year:04d}{expiry_month:02d}"
            curve_series.append(
                {
                    "date": trading_day.isoformat(),
                    "settlement_by_contract": {contract: 18000.0},
                    "close_by_contract": {contract: 18000.0},
                }
            )
            option_rows.extend(
                [
                    {
                        "date": trading_day.isoformat(),
                        "option_id": "TXO",
                        "contract_date": contract,
                        "strike_price": 17100.0,
                        "call_put": "put",
                        "settlement_price": 10.0 + index,
                        "open_interest": 100.0,
                        "trading_session": "position",
                    },
                    {
                        "date": trading_day.isoformat(),
                        "option_id": "TXO",
                        "contract_date": contract,
                        "strike_price": 18900.0,
                        "call_put": "call",
                        "settlement_price": 10.0,
                        "open_interest": 100.0,
                        "trading_session": "position",
                    },
                ]
            )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.load_bounded_market_snapshot = lambda *_args: (
            [],
            [{"type": "market_manifest", "sha256": "market-hash"}],
        )
        BACKTEST.term_structure_series = lambda *_args: curve_series
        BACKTEST.tag_regimes = lambda *_args: [
            {"direction": "Bear", "volatility": "Normal"} for _ in dates
        ]
        BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
        database = self.root / "workspace" / "data" / "market" / "research-history.duckdb"
        store = historical_store.HistoricalStore(database)
        safety_contract = {
            "provider_product": "TXO",
            "sessions": ["position"],
            "immutable": True,
            "read_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        store.ingest_option_daily(
            batch_id="bounded-batch",
            source="finmind",
            dataset="TaiwanOptionDaily",
            product="TXO-OPTION-DAILY",
            requested_start=dates[0],
            requested_end=dates[-1],
            fetched_at="2026-08-25T12:00:00+08:00",
            rows=option_rows,
            safety_contract=safety_contract,
        )
        sealed_row = dict(option_rows[-1])
        sealed_row["date"] = "2025-08-20"
        store.ingest_option_daily(
            batch_id="sealed-batch",
            source="finmind",
            dataset="TaiwanOptionDaily",
            product="TXO-OPTION-DAILY",
            requested_start=date(2025, 8, 20),
            requested_end=date(2025, 8, 20),
            fetched_at="2026-08-25T12:01:00+08:00",
            rows=[sealed_row],
            safety_contract=safety_contract,
        )
        BACKTEST.TXO_OPTION_DAILY_DATABASE = database

        args = self.args("txo-downside-skew.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertGreaterEqual(coverage["eligible_short_events"], 120)
        self.assertEqual(coverage["failed_gates"], [])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_txo_downside_skew_coverage_reads_past_sealed_end_only_with_batch2_decision(self):
        dates = []
        cursor = date(2024, 1, 2)
        while len(dates) < 140:
            if cursor.weekday() < 5:
                dates.append(cursor)
            cursor += timedelta(days=1)
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[69].isoformat(), "minimum_events": 40},
            {"name": "recent_oos_2", "start": dates[70].isoformat(), "end": "2026-10-28", "minimum_events": 40},
        ]
        parameters = {
            "option_session": "position",
            "monthly_contract_only": True,
            "expiry_calendar_days": {"minimum": 15, "maximum": 45},
            "put_target_moneyness": 0.95,
            "call_target_moneyness": 1.05,
            "maximum_absolute_target_moneyness_error": 0.005,
            "option_price_field": "settlement_price",
            "minimum_open_interest": 1,
            "skew_formula": "natural_log_put_over_call",
            "skew_change_lookback": 5,
            "minimum_trading_days_to_expiry": 3,
        }
        event_filter = {
            "minimum_total_events": 100,
            "minimum_short_events": 100,
            "minimum_long_events": 0,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "txo-downside-skew-bear-continuation-intraday",
                "market": {"product": "TX", "signal_product": "TXO", "execution_product": "TX"},
                "parameters": parameters,
                "regime_attribution_lag": "prior_complete_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Bear", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["short"]}
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 100,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": "2026-10-28",
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": "2026-10-28",
                "minimum_calendar_days_to_option_expiry": 15,
                "maximum_calendar_days_to_option_expiry": 45,
                "put_target_moneyness": 0.95,
                "call_target_moneyness": 1.05,
                "maximum_absolute_target_moneyness_error": 0.005,
                "minimum_option_open_interest": 1,
                "skew_change_lookback": 5,
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": windows,
                "minimum_total_events": 100,
                "minimum_short_events": 100,
                "minimum_long_events": 0,
                "final_unseen_history": {
                    "start": date(2025, 8, 20),
                    "end": date(2026, 10, 28),
                    "access": "opened_by_decision",
                    "decision": "workspace/plans/2026-10-30-research-batch-2.md",
                },
                "performance_metrics": "forbidden_in_coverage_scope",
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202412",
                "near_contract": "202412",
                "open": 100.0,
                "close": 99.0,
                "trading_days_to_last_trading_day": 10,
            }
            for trading_day in dates
        ]
        curve_series = []
        option_rows = []
        for index, trading_day in enumerate(dates):
            expiry_year = trading_day.year
            expiry_month = trading_day.month
            first = date(expiry_year, expiry_month, 1)
            expiry = first + timedelta(days=(2 - first.weekday()) % 7 + 14)
            if (expiry - trading_day).days < 15:
                expiry_month += 1
                if expiry_month == 13:
                    expiry_month = 1
                    expiry_year += 1
            contract = f"{expiry_year:04d}{expiry_month:02d}"
            curve_series.append(
                {
                    "date": trading_day.isoformat(),
                    "settlement_by_contract": {contract: 18000.0},
                    "close_by_contract": {contract: 18000.0},
                }
            )
            option_rows.extend(
                [
                    {
                        "date": trading_day.isoformat(),
                        "option_id": "TXO",
                        "contract_date": contract,
                        "strike_price": 17100.0,
                        "call_put": "put",
                        "settlement_price": 10.0 + index,
                        "open_interest": 100.0,
                        "trading_session": "position",
                    },
                    {
                        "date": trading_day.isoformat(),
                        "option_id": "TXO",
                        "contract_date": contract,
                        "strike_price": 18900.0,
                        "call_put": "call",
                        "settlement_price": 10.0,
                        "open_interest": 100.0,
                        "trading_session": "position",
                    },
                ]
            )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.load_bounded_market_snapshot = lambda *_args: (
            [],
            [{"type": "market_manifest", "sha256": "market-hash"}],
        )
        BACKTEST.term_structure_series = lambda *_args: curve_series
        BACKTEST.tag_regimes = lambda *_args: [
            {"direction": "Bear", "volatility": "Normal"} for _ in dates
        ]
        BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
        database = self.root / "workspace" / "data" / "market" / "research-history.duckdb"
        store = historical_store.HistoricalStore(database)
        safety_contract = {
            "provider_product": "TXO",
            "sessions": ["position"],
            "immutable": True,
            "read_only": True,
            "qualification_eligible": False,
            "account_queries": False,
            "order_effect": "none",
            "paper_effect": "none",
            "live_effect": "none",
        }
        store.ingest_option_daily(
            batch_id="bounded-batch",
            source="finmind",
            dataset="TaiwanOptionDaily",
            product="TXO-OPTION-DAILY",
            requested_start=dates[0],
            requested_end=date(2025, 8, 19),
            fetched_at="2026-08-25T12:00:00+08:00",
            rows=option_rows,
            safety_contract=safety_contract,
        )
        sealed_row = dict(option_rows[-1])
        sealed_row["date"] = "2025-08-20"
        store.ingest_option_daily(
            batch_id="sealed-batch",
            source="finmind",
            dataset="TaiwanOptionDaily",
            product="TXO-OPTION-DAILY",
            requested_start=date(2025, 8, 20),
            requested_end=date(2026, 10, 28),
            fetched_at="2026-08-25T12:01:00+08:00",
            rows=[sealed_row],
            safety_contract=safety_contract,
        )
        BACKTEST.TXO_OPTION_DAILY_DATABASE = database

        args = self.args("txo-downside-skew.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertGreaterEqual(coverage["eligible_short_events"], 120)
        self.assertEqual(coverage["failed_gates"], [])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertEqual(
            artifact["final_unseen_history"]["access"] if "final_unseen_history" in artifact else "opened_by_decision",
            "opened_by_decision",
        )

        # The same window without the named decision stays sealed at 2025-08-19.
        self.config["final_unseen_history"] = {
            "start": date(2025, 8, 20),
            "end": date(2026, 8, 19),
            "access": "sealed",
        }
        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.command_coverage(self.args("txo-downside-skew-sealed.json"))
        self.assertEqual(raised.exception.error_code, "research_coverage_holdout_forbidden")

        # A different decision path does not open the history either.
        self.config["final_unseen_history"] = {
            "start": date(2025, 8, 20),
            "end": date(2026, 10, 28),
            "access": "opened_by_decision",
            "decision": "workspace/plans/some-other-plan.md",
        }
        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.command_coverage(self.args("txo-downside-skew-other-decision.json"))
        self.assertEqual(raised.exception.error_code, "research_coverage_holdout_forbidden")


    def test_txo_atm_implied_move_coverage_counts_prior_only_bear_short_events_without_performance(self):
        dates = []
        cursor = date(2024, 1, 2)
        while len(dates) < 140:
            if cursor.weekday() < 5:
                dates.append(cursor)
            cursor += timedelta(days=1)
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[69].isoformat()},
            {"name": "recent_oos_2", "start": dates[70].isoformat(), "end": dates[-1].isoformat()},
        ]
        parameters = {
            "option_session": "position",
            "monthly_contract_only": True,
            "expiry_calendar_days": {"minimum": 15, "maximum": 45},
            "maximum_absolute_atm_moneyness_error": 0.005,
            "option_price_field": "settlement_price",
            "minimum_open_interest_each_leg": 1,
            "implied_move_formula": "atm_call_plus_put_divided_by_tx_reference",
            "premium_lookback_observations": 252,
            "minimum_prior_premium_observations": 126,
            "premium_percentile": 0.80,
            "premium_comparison": "strictly_above_prior_percentile",
            "minimum_trading_days_to_expiry": 3,
            "maximum_calendar_gap_days": 4,
            "protective_stop_points": 380,
        }
        event_filter = {
            "minimum_total_events": 100,
            "minimum_short_events": 100,
            "minimum_long_events": 0,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "txo-atm-implied-move-bear-continuation-intraday",
                "market": {"product": "TX", "signal_product": "TXO", "execution_product": "TX"},
                "parameters": parameters,
                "regime_attribution_lag": "prior_complete_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Bear", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["short"]}
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 100,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "minimum_calendar_days_to_option_expiry": 15,
                "maximum_calendar_days_to_option_expiry": 45,
                "maximum_absolute_atm_moneyness_error": 0.005,
                "minimum_option_open_interest_each_leg": 1,
                "premium_lookback_observations": 252,
                "minimum_prior_premium_observations": 126,
                "premium_percentile": 0.80,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "protective_stop_points": 380,
                "recent_oos_windows": windows,
                "minimum_total_events": 100,
                "minimum_short_events": 100,
                "minimum_long_events": 0,
                "performance_metrics": "forbidden_in_coverage_scope",
                "final_unseen_history": {
                    "start": date(2025, 8, 20),
                    "end": date(2026, 8, 19),
                    "access": "sealed",
                },
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202412",
                "near_contract": "202412",
                "open": 100.0,
                "close": 99.0,
                "trading_days_to_last_trading_day": 10,
            }
            for trading_day in dates
        ]
        futures_curve = []
        option_rows = []
        for index, trading_day in enumerate(dates):
            next_year = trading_day.year + int(trading_day.month == 12)
            next_month = 1 if trading_day.month == 12 else trading_day.month + 1
            contracts = [
                f"{trading_day.year:04d}{trading_day.month:02d}",
                f"{next_year:04d}{next_month:02d}",
            ]
            futures_curve.append(
                {
                    "date": trading_day.isoformat(),
                    "settlement_by_contract": {contract: 18000.0 for contract in contracts},
                    "close_by_contract": {contract: 18000.0 for contract in contracts},
                }
            )
            leg_price = 90.0 if index < 126 else 180.0
            for contract in contracts:
                for call_put in ("call", "put"):
                    option_rows.append(
                        {
                            "date": trading_day.isoformat(),
                            "option_id": "TXO",
                            "contract_date": contract,
                            "strike_price": 18000.0,
                            "call_put": call_put,
                            "settlement_price": leg_price,
                            "open_interest": 100.0,
                            "trading_session": "position",
                        }
                    )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.load_bounded_market_snapshot = lambda *_args: (
            [],
            [{"type": "market_manifest", "sha256": "market-hash"}],
        )
        BACKTEST.term_structure_series = lambda *_args: futures_curve
        BACKTEST.tag_regimes = lambda *_args: [
            {"direction": "Bear", "volatility": "Normal"} for _ in dates
        ]
        BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
        database = self.root / "workspace" / "data" / "market" / "research-history.duckdb"
        historical_store.HistoricalStore(database).ingest_option_daily(
            batch_id="atm-implied-move-batch",
            source="finmind",
            dataset="TaiwanOptionDaily",
            product="TXO-OPTION-DAILY",
            requested_start=dates[0],
            requested_end=dates[-1],
            fetched_at="2026-08-25T12:00:00+08:00",
            rows=option_rows,
            safety_contract={
                "provider_product": "TXO",
                "sessions": ["position"],
                "immutable": True,
                "read_only": True,
                "qualification_eligible": False,
                "account_queries": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
        )
        BACKTEST.TXO_OPTION_DAILY_DATABASE = database

        args = self.args("txo-atm-implied-move.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_insufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 4, coverage)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 0, "recent_oos_2": 4},
        )
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        serialized = json.dumps(artifact, sort_keys=True).lower()
        self.assertNotIn("net_pnl", serialized)
        self.assertNotIn("win_rate", serialized)
        self.assertNotIn("sharpe", serialized)

    def test_txo_oi_strike_magnet_coverage_counts_sideway_moves_toward_unique_magnet_without_performance(self):
        dates = [date(2024, 1, day) for day in (2, 3, 4, 5, 8, 9)]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[3].isoformat()},
            {"name": "recent_oos_2", "start": dates[4].isoformat(), "end": dates[-1].isoformat()},
        ]
        parameters = {
            "option_session": "position",
            "monthly_contract_only": True,
            "expiry_calendar_days": {"minimum": 5, "maximum": 20},
            "require_call_and_put_same_strike": True,
            "minimum_distinct_strikes": 10,
            "strike_open_interest_formula": "call_plus_put",
            "dominant_strike_rule": "unique_maximum_combined_open_interest",
            "minimum_absolute_distance_fraction": 0.005,
            "minimum_trading_days_to_expiry": 3,
            "maximum_calendar_gap_days": 4,
            "protective_stop_points": 380,
        }
        event_filter = {
            "minimum_total_events": 120,
            "minimum_long_events": 30,
            "minimum_short_events": 30,
            "minimum_recent_window_events": {"recent_oos_1": 40, "recent_oos_2": 40},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "txo-oi-strike-magnet-sideway-reversion-intraday",
                "market": {"product": "TX", "signal_product": "TXO", "execution_product": "TX"},
                "parameters": parameters,
                "regime_attribution_lag": "prior_complete_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Sideway", "volatility": ["Low", "Normal"], "allowed_positions": ["long", "short"]}
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "minimum_calendar_days_to_option_expiry": 5,
                "maximum_calendar_days_to_option_expiry": 20,
                "require_call_and_put_same_strike": True,
                "minimum_distinct_strikes": 10,
                "strike_open_interest_formula": "call_plus_put",
                "dominant_strike_rule": "unique_maximum_combined_open_interest",
                "minimum_absolute_distance_fraction": 0.005,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "protective_stop_points": 380,
                "recent_oos_windows": windows,
                "minimum_total_events": 120,
                "minimum_long_events": 30,
                "minimum_short_events": 30,
                "performance_metrics": "forbidden_in_coverage_scope",
                "final_unseen_history": {
                    "start": date(2025, 8, 20),
                    "end": date(2026, 8, 19),
                    "access": "sealed",
                },
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202401",
                "near_contract": "202401",
                "open": 18000.0,
                "close": 18000.0,
                "trading_days_to_last_trading_day": 10,
            }
            for trading_day in dates
        ]
        futures_curve = [
            {
                "date": trading_day.isoformat(),
                "settlement_by_contract": {"202401": 18000.0},
                "close_by_contract": {"202401": 18000.0},
            }
            for trading_day in dates
        ]
        option_rows = []
        strikes = [17000.0 + 200.0 * index for index in range(12)]
        magnets = [18000.0, 17800.0, 18200.0, None, 18200.0, 18000.0]
        for day_index, trading_day in enumerate(dates):
            for strike in strikes:
                combined_open_interest = 200.0
                if magnets[day_index] is not None and strike == magnets[day_index]:
                    combined_open_interest = 2000.0
                if magnets[day_index] is None and strike in {17800.0, 18200.0}:
                    combined_open_interest = 2000.0
                for call_put in ("call", "put"):
                    option_rows.append(
                        {
                            "date": trading_day.isoformat(),
                            "option_id": "TXO",
                            "contract_date": "202401",
                            "strike_price": strike,
                            "call_put": call_put,
                            "settlement_price": 10.0,
                            "open_interest": combined_open_interest / 2.0,
                            "trading_session": "position",
                        }
                    )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.load_bounded_market_snapshot = lambda *_args: (
            [],
            [{"type": "market_manifest", "sha256": "market-hash"}],
        )
        BACKTEST.term_structure_series = lambda *_args: futures_curve
        BACKTEST.tag_regimes = lambda *_args: [
            {"direction": "Sideway", "volatility": "Normal"} for _ in dates
        ]
        BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
        database = self.root / "workspace" / "data" / "market" / "research-history.duckdb"
        historical_store.HistoricalStore(database).ingest_option_daily(
            batch_id="oi-strike-magnet-batch",
            source="finmind",
            dataset="TaiwanOptionDaily",
            product="TXO-OPTION-DAILY",
            requested_start=dates[0],
            requested_end=dates[-1],
            fetched_at="2026-08-25T12:00:00+08:00",
            rows=option_rows,
            safety_contract={
                "provider_product": "TXO",
                "sessions": ["position"],
                "immutable": True,
                "read_only": True,
                "qualification_eligible": False,
                "account_queries": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
        )
        BACKTEST.TXO_OPTION_DAILY_DATABASE = database

        args = self.args("txo-oi-strike-magnet.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_insufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_long_events"], 2)
        self.assertEqual(coverage["eligible_short_events"], 1)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 2, "recent_oos_2": 1},
        )
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        serialized = json.dumps(artifact, sort_keys=True).lower()
        self.assertNotIn("net_pnl", serialized)
        self.assertNotIn("win_rate", serialized)
        self.assertNotIn("sharpe", serialized)

    def test_opening_countermove_failure_coverage_rejects_any_evaluation_after_sealed_end(self):
        self.candidate.update(
            {
                "engine_id": "tx-regime-opening-countermove-failure-intraday",
                "market": {"product": "TX", "contract": "TXFR1", "session": "day", "frequency": "1m"},
                "parameters": {
                    "mechanism": "opening_countermove_failure",
                    "specialist": "bull_long",
                    "opening_reference_timestamp": "08:46",
                    "first_half_close_timestamp": "09:00",
                    "full_observation_close_timestamp": "09:15",
                    "entry_timestamp": "09:16",
                    "exit_timestamp": "13:45",
                },
                "regime_attribution_lag": "prior_complete_day",
                "regime_eligibility": {
                    "applicable": [
                        {"direction": "Bull", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["long"]}
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 40,
                    "event_filter": {
                        "specialist": "bull_long",
                        "minimum_total_events": 40,
                        "minimum_long_events": 40,
                        "minimum_short_events": 0,
                        "minimum_recent_window_events": {"recent_oos_1": 15, "recent_oos_2": 15},
                        "recent_windows": [
                            {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
                            {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
                        ],
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": "2020-03-23",
                "end_date": "2025-08-20",
                "evaluation_start_date": "2020-03-23",
                "evaluation_end_date": "2025-08-20",
                "specialist": "bull_long",
                "recent_oos_windows": self.candidate["research_coverage"]["event_filter"]["recent_windows"],
            }
        )

        with self.assertRaises(BACKTEST.CliError) as raised:
            BACKTEST.command_coverage(self.args("opening-countermove-holdout-forbidden.json"))
        self.assertEqual(raised.exception.error_code, "research_coverage_holdout_forbidden")

    def test_opening_vwap_acceptance_coverage_uses_hlc3_volume_and_counts_bull_and_bear_without_performance(self):
        older_dates = [date(2021, 1, 4) + timedelta(days=offset) for offset in range(61)]
        recent_dates = [date(2024, 1, 2) + timedelta(days=offset) for offset in range(60)]
        dates = older_dates + recent_dates
        windows = [
            {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
            {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
        ]
        self.series = [
            {"date": trading_day.isoformat(), "contract": "202512", "open": 100.0, "close": 100.0}
            for trading_day in dates
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.load_bounded_market_snapshot = lambda *_args: (
            [],
            [{"type": "market_manifest", "sha256": "bounded-market-hash"}],
        )

        def minute_days(specialist):
            result = []
            for day_index, trading_day in enumerate(dates):
                if day_index == 3:
                    continue
                start_at = datetime.combine(trading_day, datetime.min.time(), tzinfo=BACKTEST.TAIPEI).replace(
                    hour=8,
                    minute=46,
                )
                bars = []
                for minute_index in range(300):
                    signal_close = 101.0 if specialist == "bull_long" else 99.0
                    close = signal_close if minute_index == 29 else 100.0
                    if day_index == 1:
                        close = 100.0
                    volume = 0.0 if day_index == 2 and minute_index < 30 else 1.0
                    bars.append(
                        {
                            "timestamp": (start_at + timedelta(minutes=minute_index)).isoformat(),
                            "open": 100.0,
                            "high": max(100.0, close),
                            "low": min(100.0, close),
                            "close": close,
                            "volume": volume,
                        }
                    )
                result.append({"date": trading_day.isoformat(), "contract": "TXFR1", "bars": bars})
            return result

        for specialist, regime_direction, expected_long, expected_short in (
            ("bull_long", "Bull", 117, 0),
            ("bear_short", "Bear", 0, 117),
        ):
            with self.subTest(specialist=specialist):
                comparison = (
                    "close_strictly_above_vwap"
                    if specialist == "bull_long"
                    else "close_strictly_below_vwap"
                )
                allowed_position = "long" if specialist == "bull_long" else "short"
                self.candidate.update(
                    {
                        "engine_id": "tx-regime-opening-vwap-acceptance-intraday",
                        "market": {"product": "TX", "contract": "TXFR1", "session": "day", "frequency": "1m"},
                        "parameters": {
                            "mechanism": "opening_vwap_acceptance",
                            "specialist": specialist,
                            "observation_start_timestamp": "08:46",
                            "observation_end_timestamp": "09:15",
                            "bar_price_formula": "typical_price_hlc3",
                            "weighting_field": "volume",
                            "signal_price_field": "close",
                            "comparison": comparison,
                            "entry_timestamp": "09:16",
                            "exit_timestamp": "13:45",
                        },
                        "regime_attribution_lag": "prior_complete_day",
                        "regime_eligibility": {
                            "applicable": [
                                {
                                    "direction": regime_direction,
                                    "volatility": ["Low", "Normal", "High"],
                                    "allowed_positions": [allowed_position],
                                }
                            ]
                        },
                        "research_coverage": {
                            "minimum_eligible_regime_observations": 100,
                            "event_filter": {
                                "specialist": specialist,
                                "minimum_total_events": 100,
                                "minimum_long_events": 100 if specialist == "bull_long" else 0,
                                "minimum_short_events": 100 if specialist == "bear_short" else 0,
                                "minimum_recent_window_events": {"recent_oos_1": 30, "recent_oos_2": 30},
                                "recent_windows": windows,
                            },
                        },
                    }
                )
                self.config.update(
                    {
                        "start_date": "2020-03-23",
                        "end_date": "2025-08-19",
                        "evaluation_start_date": "2020-03-23",
                        "evaluation_end_date": "2025-08-19",
                        "specialist": specialist,
                        "recent_oos_windows": windows,
                        "final_unseen_history": {
                            "start": "2025-08-20",
                            "end": "2026-08-19",
                            "access": "sealed",
                        },
                        "performance_metrics": "forbidden_in_coverage_scope",
                    }
                )
                self.tags = [
                    {"direction": regime_direction, "volatility": "Normal"}
                    for _ in dates
                ]
                BACKTEST.tag_regimes = lambda *_args: self.tags
                sealed_end_seen = None

                def load_minutes(_product, _start, _end, *, sealed_end, **_kwargs):
                    nonlocal sealed_end_seen
                    sealed_end_seen = sealed_end
                    return (
                        minute_days(specialist),
                        [{"type": "shioaji_futures_kbars_1m_manifest", "sha256": f"vwap-{specialist}"}],
                    )

                BACKTEST.load_minute_market = load_minutes
                args = self.args(f"opening-vwap-{specialist}.json")
                args.data = "TX"
                payload, code = BACKTEST.command_coverage(args)
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))

                self.assertEqual(code, 0)
                self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
                self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], expected_long)
                self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], expected_short)
                self.assertEqual(
                    payload["data"]["coverage"]["recent_window_event_counts"],
                    {"recent_oos_1": 57, "recent_oos_2": 60},
                )
                self.assertEqual(payload["data"]["coverage"]["zero_or_invalid_opening_volume_days"], 1)
                self.assertEqual(sealed_end_seen, date(2025, 8, 19))
                self.assertFalse(artifact["performance_metrics_calculated"])
                self.assertFalse(artifact["signal_generated"])
                serialized = json.dumps(artifact, sort_keys=True).lower()
                self.assertNotIn("net_pnl", serialized)
                self.assertNotIn("win_rate", serialized)
                self.assertNotIn("sharpe", serialized)

    def test_failed_breakout_coverage_counts_only_exact_same_contract_sideway_reversals(self):
        start_day = date(2025, 1, 1)
        dates = [start_day + timedelta(days=offset) for offset in range(42)]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[20].isoformat()},
            {"name": "recent_oos_2", "start": dates[21].isoformat(), "end": dates[-1].isoformat()},
        ]
        event_filter = {
            "source_product": "TX",
            "previous_reference_sessions": 1,
            "upper_break_comparison": "signal_high_strictly_greater_than_previous_high",
            "upper_recovery_comparison": "signal_close_less_than_or_equal_to_previous_high",
            "lower_break_comparison": "signal_low_strictly_less_than_previous_low",
            "lower_recovery_comparison": "signal_close_greater_than_or_equal_to_previous_low",
            "exactly_one_failed_side_required": True,
            "require_previous_signal_same_contract": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_failed_upper_short_failed_lower_long",
            "minimum_total_events": 12,
            "minimum_long_events": 6,
            "minimum_short_events": 6,
            "minimum_recent_window_events": {"recent_oos_1": 6, "recent_oos_2": 6},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "tx-prior-day-failed-breakout-sideway-reversal-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "previous_reference_sessions": 1,
                "upper_break_comparison": event_filter["upper_break_comparison"],
                "upper_recovery_comparison": event_filter["upper_recovery_comparison"],
                "lower_break_comparison": event_filter["lower_break_comparison"],
                "lower_recovery_comparison": event_filter["lower_recovery_comparison"],
                "exactly_one_failed_side_required": True,
                "require_previous_signal_same_contract": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = []
        for triple in range(14):
            contract = f"2025{triple + 1:02d}"
            reference = {
                "date": dates[triple * 3].isoformat(),
                "contract": contract,
                "open": 100.0,
                "high": 110.0,
                "low": 90.0,
                "close": 100.0,
            }
            if triple in (6, 13):
                signal = {"open": 100.0, "high": 111.0, "low": 89.0, "close": 100.0}
            elif triple % 2 == 0:
                signal = {"open": 100.0, "high": 111.0, "low": 95.0, "close": 110.0}
            else:
                signal = {"open": 100.0, "high": 105.0, "low": 89.0, "close": 90.0}
            signal.update({"date": dates[triple * 3 + 1].isoformat(), "contract": contract})
            execution = {
                "date": dates[triple * 3 + 2].isoformat(),
                "contract": contract,
                "open": 250.0,
                "high": signal["high"],
                "low": signal["low"],
                "close": 10.0,
            }
            self.series.extend((reference, signal, execution))
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in self.series]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags

        args = self.args("failed-breakout.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 6)
        self.assertEqual(coverage["eligible_short_events"], 6)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 6, "recent_oos_2": 6})
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("metrics", artifact)

    def test_range_contraction_coverage_counts_exact_sideway_reversals_without_pnl(self):
        start_day = date(2025, 1, 1)
        dates = [start_day + timedelta(days=offset) for offset in range(42)]
        windows = [
            {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[20].isoformat()},
            {"name": "recent_oos_2", "start": dates[21].isoformat(), "end": dates[-1].isoformat()},
        ]
        event_filter = {
            "source_product": "TX",
            "previous_reference_sessions": 1,
            "contraction_comparison": "signal_range_strictly_less_than_previous_range",
            "positive_body_direction": "short",
            "negative_body_direction": "long",
            "doji_result": "cash",
            "require_reference_signal_execution_same_contract": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_contracted_positive_short_negative_long",
            "minimum_total_events": 12,
            "minimum_long_events": 6,
            "minimum_short_events": 6,
            "minimum_recent_window_events": {"recent_oos_1": 6, "recent_oos_2": 6},
            "recent_windows": windows,
        }
        self.candidate.update(
            {
                "engine_id": "tx-prior-day-range-contraction-sideway-reversal-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": event_filter,
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "previous_reference_sessions": 1,
                "contraction_comparison": event_filter["contraction_comparison"],
                "positive_body_direction": "short",
                "negative_body_direction": "long",
                "doji_result": "cash",
                "require_reference_signal_execution_same_contract": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "recent_oos_windows": windows,
            }
        )
        self.series = []
        for triple in range(14):
            contract = f"2025{triple + 1:02d}"
            reference = {
                "date": dates[triple * 3].isoformat(),
                "contract": contract,
                "open": 100.0,
                "high": 110.0,
                "low": 90.0,
                "close": 100.0,
            }
            if triple == 6:
                signal = {"open": 100.0, "high": 112.0, "low": 92.0, "close": 104.0}
            elif triple == 13:
                signal = {"open": 100.0, "high": 105.0, "low": 95.0, "close": 100.0}
            elif triple % 2 == 0:
                signal = {"open": 100.0, "high": 106.0, "low": 96.0, "close": 104.0}
            else:
                signal = {"open": 100.0, "high": 104.0, "low": 94.0, "close": 96.0}
            signal.update({"date": dates[triple * 3 + 1].isoformat(), "contract": contract})
            execution = {
                "date": dates[triple * 3 + 2].isoformat(),
                "contract": contract,
                "open": 999.0,
                "high": 1000.0,
                "low": 1.0,
                "close": 2.0,
            }
            self.series.extend((reference, signal, execution))
        self.tags = [{"direction": "Sideway", "volatility": "Normal"} for _ in self.series]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags

        args = self.args("range-contraction.json")
        args.data = "TX"
        payload, code = BACKTEST.command_coverage(args)

        self.assertEqual(code, 0)
        coverage = payload["data"]["coverage"]
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(coverage["eligible_regime_observations"], 12)
        self.assertEqual(coverage["eligible_long_events"], 6)
        self.assertEqual(coverage["eligible_short_events"], 6)
        self.assertEqual(coverage["recent_window_event_counts"], {"recent_oos_1": 6, "recent_oos_2": 6})
        self.assertEqual(coverage["equal_or_expanded_range_cash_observations"], 1)
        self.assertEqual(coverage["doji_cash_observations"], 1)
        self.assertEqual(coverage["failed_gates"], [])
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])
        self.assertNotIn("metrics", artifact)

    def test_day_trading_breadth_coverage_counts_symmetric_reversal_events_without_performance(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(140)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
                "market": {"product": "TX"},
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        },
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        },
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-DAY-TRADING-BREADTH",
                        "signal_field": "day_trading_participation_breadth",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.80,
                        "minimum_short_events": 6,
                        "minimum_long_events": 6,
                        "direction_alignment": "Bull_positive_short_Bear_negative_long",
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = []
        self.tags = []
        breadth_rows = []
        for index, trading_day in enumerate(dates):
            positive = index % 2 == 0
            self.series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202512",
                    "open": 100.0,
                    "close": 101.0 if positive else 99.0,
                }
            )
            self.tags.append(
                {
                    "direction": "Bull" if positive else "Bear",
                    "volatility": "Normal",
                }
            )
            breadth_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "day_trading_participation_breadth": 0.10 if index < 126 else 0.30,
                }
            )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_day_trading_breadth(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                breadth_rows,
                [{"type": "market_manifest", "sha256": "day-trading-breadth-hash"}],
            )

        BACKTEST.load_taiwan_day_trading_breadth = load_day_trading_breadth

        payload, code = BACKTEST.command_coverage(self.args("day-trading-breadth.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], 7)
        self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 6)
        self.assertEqual(payload["data"]["coverage"]["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(row["date"]) for row in self.series},
        )
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_cross_sectional_coherence_coverage_counts_aligned_events_without_performance(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(140)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-cross-sectional-coherence-continuation-intraday",
                "market": {"product": "TX"},
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        },
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        },
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
                        "signal_field": "intraday_return_mad",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "lower_percentile": 0.30,
                        "minimum_long_events": 6,
                        "minimum_short_events": 6,
                        "direction_alignment": "Bull_positive_long_Bear_negative_short",
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "lower_percentile": 0.30,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = []
        self.tags = []
        dispersion_rows = []
        for index, trading_day in enumerate(dates):
            positive = index % 2 == 0
            self.series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202512",
                    "open": 100.0,
                    "close": 101.0 if positive else 99.0,
                }
            )
            self.tags.append(
                {
                    "direction": "Bull" if positive else "Bear",
                    "volatility": "Normal",
                }
            )
            dispersion_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "intraday_return_mad": 0.02 if index < 126 else 0.01,
                }
            )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_intraday_return_dispersion(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                dispersion_rows,
                [{"type": "market_manifest", "sha256": "dispersion-hash"}],
            )

        BACKTEST.load_taiwan_intraday_return_dispersion = load_intraday_return_dispersion

        payload, code = BACKTEST.command_coverage(self.args("coherence.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 7)
        self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], 6)
        self.assertEqual(payload["data"]["coverage"]["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(row["date"]) for row in self.series},
        )
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_high_dispersion_bear_reversal_coverage_counts_long_events_without_performance(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(140)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday",
                "market": {"product": "TX"},
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
                        "signal_field": "intraday_return_mad",
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.70,
                        "minimum_long_events": 12,
                        "minimum_short_events": 0,
                        "minimum_events_each_recent_window": 6,
                        "recent_windows": [
                            {
                                "name": "recent_oos_1",
                                "start": dates[126].isoformat(),
                                "end": dates[132].isoformat(),
                            },
                            {
                                "name": "recent_oos_2",
                                "start": dates[133].isoformat(),
                                "end": dates[139].isoformat(),
                            },
                        ],
                        "direction_alignment": "Bear_negative_long",
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "minimum_trading_days_to_expiry": 3,
                "recent_oos_windows": [
                    {
                        "name": "recent_oos_1",
                        "start": dates[126].isoformat(),
                        "end": dates[132].isoformat(),
                    },
                    {
                        "name": "recent_oos_2",
                        "start": dates[133].isoformat(),
                        "end": dates[139].isoformat(),
                    },
                ],
            }
        )
        self.series = []
        self.tags = []
        dispersion_rows = []
        for index, trading_day in enumerate(dates):
            self.series.append(
                {
                    "date": trading_day.isoformat(),
                    "contract": "202512",
                    "open": 100.0,
                    "close": 99.0 if index >= 126 else 101.0,
                }
            )
            self.tags.append(
                {
                    "direction": "Bear" if index >= 126 else "Bull",
                    "volatility": "Normal",
                }
            )
            dispersion_rows.append(
                {
                    "date": trading_day.isoformat(),
                    "intraday_return_mad": 0.02 if index >= 126 else 0.01,
                }
            )
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_intraday_return_dispersion(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                dispersion_rows,
                [{"type": "market_manifest", "sha256": "dispersion-hash"}],
            )

        BACKTEST.load_taiwan_intraday_return_dispersion = load_intraday_return_dispersion

        payload, code = BACKTEST.command_coverage(self.args("dispersion-reversal.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], 0)
        self.assertEqual(
            payload["data"]["coverage"]["recent_window_event_counts"],
            {"recent_oos_1": 6, "recent_oos_2": 6},
        )
        self.assertEqual(payload["data"]["coverage"]["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {
                date.fromisoformat(row["date"])
                for row in self.series
                if date.fromisoformat(row["date"]).weekday() < 5
            },
        )
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_gap_rejection_coverage_counts_predeclared_bull_long_events(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(140)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-gap-rejection-breadth-intraday",
                "market": {"product": "TX"},
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
                        "signal_field": "down_gap_rejection_share",
                        "gap_count_field": "down_gap_security_count",
                        "significant_gap_fraction": 0.005,
                        "minimum_gap_security_count": 50,
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.80,
                        "direction": "long",
                        "regime_direction": "Bull",
                        "minimum_direction_events": 12,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "significant_gap_fraction": 0.005,
                "minimum_gap_security_count": 50,
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 101.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bull", "volatility": "Normal"} for _ in dates]
        gap_rows = [
            {
                "date": trading_day.isoformat(),
                "down_gap_security_count": 50,
                "down_gap_rejection_share": 0.5 if index < 126 else 0.9,
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_gap_rejection(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                gap_rows,
                [{"type": "market_manifest", "sha256": "gap-rejection-hash"}],
            )

        BACKTEST.load_taiwan_gap_rejection_breadth = load_gap_rejection

        payload, code = BACKTEST.command_coverage(self.args("gap-rejection-bull.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_regime_observations"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 13)
        self.assertEqual(payload["data"]["coverage"]["eligible_short_events"], 0)
        self.assertEqual(payload["data"]["coverage"]["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(row["date"]) for row in self.series},
        )
        self.assertFalse(payload["data"]["backtest_executed"])

    def test_gap_rejection_coverage_reads_verified_immutable_market_snapshot(self):
        dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(140)]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-gap-rejection-breadth-intraday",
                "market": {"product": "TX"},
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "event_filter": {
                        "source_product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
                        "signal_field": "down_gap_rejection_share",
                        "gap_count_field": "down_gap_security_count",
                        "significant_gap_fraction": 0.005,
                        "minimum_gap_security_count": 50,
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.80,
                        "direction": "long",
                        "regime_direction": "Bull",
                        "minimum_direction_events": 12,
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "significant_gap_fraction": 0.005,
                "minimum_gap_security_count": 50,
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202512",
                "open": 100.0,
                "close": 101.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bull", "volatility": "Normal"} for _ in dates]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags

        market_root = self.root / "gap-rejection-market"
        market_root.mkdir()
        rows = [
            {
                "date": trading_day.isoformat(),
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_gap_rejection_breadth",
                "eligible_security_count": 500,
                "down_gap_security_count": 50,
                "down_gap_rejected_security_count": 25 if index < 126 else 45,
                "down_gap_rejection_share": 0.5 if index < 126 else 0.9,
                "up_gap_security_count": 50,
                "up_gap_rejected_security_count": 25,
                "up_gap_rejection_share": 0.5,
                "significant_gap_fraction": 0.005,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, trading_day in enumerate(dates)
        ]
        data_path = market_root / "gap-rejection.jsonl"
        data_path.write_text(
            "".join(json.dumps(row) + "\n" for row in rows),
            encoding="utf-8",
        )
        data_hash = BACKTEST.file_hash(data_path)
        manifest_path = market_root / "gap-rejection.manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceGapRejectionBreadth",
                    "product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
                    "provider_dataset": "TaiwanStockPrice",
                    "breadth_scope": "numeric_four_digit_gap_rejection_breadth",
                    "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                    "stock_id_pattern": "^[1-9][0-9]{3}$",
                    "previous_close_formula": "close - spread",
                    "significant_gap_fraction": 0.005,
                    "signal_fields": [
                        "down_gap_rejection_share",
                        "up_gap_rejection_share",
                    ],
                    "minimum_eligible_security_count": 500,
                    "historical_market_membership_join": "forbidden",
                    "decision_usable_from": "next_trading_day_only",
                    "exact_daily_finalization_time": "unknown",
                    "finalized_history_use": "exploratory_screening_only",
                    "qualification_eligible": False,
                    "research_only": True,
                    "immutable": True,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                    "data_path": str(data_path),
                    "sha256": data_hash,
                }
            ),
            encoding="utf-8",
        )
        (market_root / "latest-index.json").write_text(
            json.dumps(
                {
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceGapRejectionBreadth",
                    "product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
                    "snapshots": [
                        {
                            "requested_start": dates[0].isoformat(),
                            "requested_end": dates[-1].isoformat(),
                            "manifest_path": str(manifest_path),
                            "manifest_sha256": BACKTEST.file_hash(manifest_path),
                            "data_path": str(data_path),
                            "data_sha256": data_hash,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        BACKTEST.TAIWAN_GAP_REJECTION_BREADTH_ROOT = market_root

        payload, code = BACKTEST.command_coverage(self.args("gap-rejection-integrated.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        self.assertEqual(payload["data"]["coverage"]["eligible_long_events"], 13)

    def test_weak_close_coverage_counts_both_frozen_recent_windows_without_performance(self):
        warmup_dates = [date(2017, 8, 1) + timedelta(days=offset) for offset in range(126)]
        first_window_dates = [date(2018, 1, 2) + timedelta(days=offset) for offset in range(32)]
        second_window_dates = [date(2022, 1, 3) + timedelta(days=offset) for offset in range(32)]
        dates = [*warmup_dates, *first_window_dates, *second_window_dates]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-weak-close-breadth-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 60,
                    "event_filter": {
                        "source_product": "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
                        "close_location_threshold": 0.20,
                        "minimum_eligible_security_count": 500,
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.80,
                        "require_signal_day_tx_open_to_close_negative": True,
                        "direction": "short",
                        "regime_direction": "Bear",
                        "minimum_direction_events": 60,
                        "minimum_events_each_recent_window": 20,
                        "recent_windows": [
                            {"name": "recent_oos_1", "start": "2018-01-02", "end": "2021-12-30"},
                            {"name": "recent_oos_2", "start": "2022-01-03", "end": "2025-08-19"},
                        ],
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": "2025-08-19",
                "evaluation_start_date": "2018-01-02",
                "evaluation_end_date": "2025-08-19",
                "close_location_threshold": 0.20,
                "minimum_eligible_security_count": 500,
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "require_signal_day_tx_open_to_close_negative": True,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202612",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bear", "volatility": "Normal"} for _ in dates]
        weak_close_rows = [
            {
                "date": trading_day.isoformat(),
                "eligible_security_count": 500,
                "weak_close_share": 0.5 if index < 126 else 0.9,
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_weak_close(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                weak_close_rows,
                [{"type": "market_manifest", "sha256": "weak-close-hash"}],
            )

        BACKTEST.load_taiwan_weak_close_breadth = load_weak_close

        payload, code = BACKTEST.command_coverage(self.args("weak-close.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 62)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 31, "recent_oos_2": 31},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(row["date"]) for row in self.series},
        )
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_weak_close_coverage_accepts_the_batch2_extended_second_window(self):
        warmup_dates = [date(2017, 8, 1) + timedelta(days=offset) for offset in range(126)]
        first_window_dates = [date(2018, 1, 2) + timedelta(days=offset) for offset in range(32)]
        second_window_dates = [date(2026, 9, 1) + timedelta(days=offset) for offset in range(32)]
        dates = [*warmup_dates, *first_window_dates, *second_window_dates]
        self.candidate.update(
            {
                "engine_id": "tx-taiwan-weak-close-breadth-bear-continuation-intraday",
                "market": {"product": "TX"},
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["short"],
                        }
                    ]
                },
                "research_coverage": {
                    "minimum_eligible_regime_observations": 60,
                    "event_filter": {
                        "source_product": "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
                        "close_location_threshold": 0.20,
                        "minimum_eligible_security_count": 500,
                        "reference_observations": 252,
                        "minimum_prior_observations": 126,
                        "upper_percentile": 0.80,
                        "require_signal_day_tx_open_to_close_negative": True,
                        "direction": "short",
                        "regime_direction": "Bear",
                        "minimum_direction_events": 60,
                        "minimum_events_each_recent_window": 20,
                        "recent_windows": [
                            {"name": "recent_oos_1", "start": "2018-01-02", "end": "2021-12-30"},
                            {"name": "recent_oos_2", "start": "2022-01-03", "end": "2026-10-28"},
                        ],
                    },
                },
            }
        )
        self.config.update(
            {
                "start_date": dates[0].isoformat(),
                "end_date": "2026-10-28",
                "evaluation_start_date": "2018-01-02",
                "evaluation_end_date": "2026-10-28",
                "close_location_threshold": 0.20,
                "minimum_eligible_security_count": 500,
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.80,
                "require_signal_day_tx_open_to_close_negative": True,
                "minimum_trading_days_to_expiry": 3,
            }
        )
        self.series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202612",
                "open": 100.0,
                "close": 99.0,
            }
            for trading_day in dates
        ]
        self.tags = [{"direction": "Bear", "volatility": "Normal"} for _ in dates]
        weak_close_rows = [
            {
                "date": trading_day.isoformat(),
                "eligible_security_count": 500,
                "weak_close_share": 0.5 if index < 126 else 0.9,
            }
            for index, trading_day in enumerate(dates)
        ]
        BACKTEST.front_series = lambda *_args: self.series
        BACKTEST.tag_regimes = lambda *_args: self.tags
        required_dates_seen = None

        def load_weak_close(_start, _end, *, required_dates):
            nonlocal required_dates_seen
            required_dates_seen = required_dates
            return (
                weak_close_rows,
                [{"type": "market_manifest", "sha256": "weak-close-hash"}],
            )

        BACKTEST.load_taiwan_weak_close_breadth = load_weak_close

        payload, code = BACKTEST.command_coverage(self.args("weak-close-batch2.json"))

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "coverage_sufficient")
        coverage = payload["data"]["coverage"]
        self.assertEqual(coverage["eligible_long_events"], 0)
        self.assertEqual(coverage["eligible_short_events"], 62)
        self.assertEqual(
            coverage["recent_window_event_counts"],
            {"recent_oos_1": 31, "recent_oos_2": 31},
        )
        self.assertEqual(coverage["failed_gates"], [])
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(row["date"]) for row in self.series},
        )
        self.assertFalse(payload["data"]["backtest_executed"])
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertFalse(artifact["performance_metrics_calculated"])
        self.assertFalse(artifact["signal_generated"])

    def test_weak_close_loader_verifies_immutable_contract_and_hash(self):
        dates = [date(2025, 1, 2), date(2025, 1, 3)]
        market_root = self.root / "weak-close-market"
        market_root.mkdir()
        rows = [
            {
                "date": trading_day.isoformat(),
                "market": "TAIWAN_MIXED",
                "scope": "numeric_four_digit_weak_close_breadth",
                "eligible_security_count": 500,
                "weak_close_security_count": 100 + index,
                "weak_close_share": (100 + index) / 500,
                "close_location_threshold": 0.20,
                "observation_status": "complete",
                "decision_usable_from": "next_trading_day_only",
            }
            for index, trading_day in enumerate(dates)
        ]
        data_path = market_root / "weak-close.jsonl"
        data_path.write_text(
            "".join(json.dumps(row) + "\n" for row in rows),
            encoding="utf-8",
        )
        data_hash = BACKTEST.file_hash(data_path)
        manifest_path = market_root / "weak-close.manifest.json"
        manifest_path.write_text(
            json.dumps(
                {
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceWeakCloseBreadth",
                    "product": "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
                    "provider_dataset": "TaiwanStockPrice",
                    "breadth_scope": "numeric_four_digit_weak_close_breadth",
                    "market_scope": "twse_tpex_emerging_and_tdr_mixed",
                    "stock_id_pattern": "^[1-9][0-9]{3}$",
                    "close_location_formula": "(close - low) / (high - low)",
                    "close_location_threshold": 0.20,
                    "signal_field": "weak_close_share",
                    "minimum_eligible_security_count": 500,
                    "historical_market_membership_join": "forbidden",
                    "decision_usable_from": "next_trading_day_only",
                    "exact_daily_finalization_time": "unknown",
                    "finalized_history_use": "exploratory_screening_only",
                    "qualification_eligible": False,
                    "research_only": True,
                    "immutable": True,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                    "data_path": str(data_path),
                    "sha256": data_hash,
                }
            ),
            encoding="utf-8",
        )
        (market_root / "latest-index.json").write_text(
            json.dumps(
                {
                    "source": "finmind",
                    "dataset": "TaiwanStockPriceWeakCloseBreadth",
                    "product": "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
                    "snapshots": [
                        {
                            "requested_start": dates[0].isoformat(),
                            "requested_end": dates[-1].isoformat(),
                            "manifest_path": str(manifest_path),
                            "manifest_sha256": BACKTEST.file_hash(manifest_path),
                            "data_path": str(data_path),
                            "data_sha256": data_hash,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        BACKTEST.TAIWAN_WEAK_CLOSE_BREADTH_ROOT = market_root

        loaded, evidence = BACKTEST.load_taiwan_weak_close_breadth(
            dates[0],
            dates[-1],
            required_dates=set(dates),
        )

        self.assertEqual(loaded, rows)
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidence[0]["sha256"], data_hash)

        data_path.write_text(data_path.read_text(encoding="utf-8") + "{}\n", encoding="utf-8")
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.load_taiwan_weak_close_breadth(
                dates[0],
                dates[-1],
                required_dates=set(dates),
            )
        self.assertEqual(error.exception.error_code, "weak_close_integrity_failed")

    def test_night_coverage_rejects_missing_session_intersection_declaration(self):
        self.candidate["engine_id"] = "tx-day-price-shock-night-reversal"

        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.command_coverage(self.args("night-invalid.json"))

        self.assertEqual(
            error.exception.error_code,
            "research_coverage_session_intersection_invalid",
        )

    def test_night_coverage_counts_only_complete_expiry_safe_same_contract_intersections(self):
        self.candidate["engine_id"] = "tx-day-price-shock-night-reversal"
        self.candidate["research_coverage"]["session_intersection"] = {
            "signal_session": "day",
            "execution_session": "night",
            "contract_identity": "same_explicit_near_contract",
            "required_execution_prices": ["open", "close"],
            "position_after_session_close": 0,
        }
        day_curve = [
            {
                "date": item["date"],
                "near_contract": "202601",
                "open_by_contract": {"202601": 100.0},
                "high_by_contract": {"202601": 102.0},
                "low_by_contract": {"202601": 99.0},
                "close_by_contract": {"202601": 101.0},
            }
            for item in self.series
        ]
        night_curve = [
            {
                "date": item["date"],
                "near_contract": "202602" if item["date"] == "2026-01-01" else "202601",
                "open_by_contract": {"202601": 101.0},
                "close_by_contract": (
                    {} if item["date"] == "2026-01-03" else {"202601": 100.5}
                ),
            }
            for item in self.series
        ]
        BACKTEST.term_structure_series = lambda _rows, session: (
            day_curve if session == "day" else night_curve
        )

        payload, code = BACKTEST.command_coverage(self.args("night.json"))

        self.assertEqual(code, 0)
        self.assertEqual(
            payload["data"]["decision"],
            "coverage_insufficient",
        )
        self.assertEqual(
            payload["data"]["coverage"]["eligible_regime_observations"],
            9,
        )
        self.assertEqual(
            payload["data"]["coverage"]["session_intersection_observations"],
            12,
        )

    def test_parser_routes_coverage_command(self):
        args = BACKTEST.build_parser().parse_args(
            [
                "coverage",
                "--candidate",
                "candidate.yaml",
                "--data",
                "TMF",
                "--config",
                "config.yaml",
                "--output",
                "workspace/research/cycles/test/coverage.json",
            ]
        )
        self.assertIs(args.handler, BACKTEST.command_coverage)


class BullTotalTurnoverResearchRunTests(unittest.TestCase):
    def test_hypothesis_run_uses_prior_only_threshold_then_trades_next_day_bull_long_and_stays_day_flat(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_market": BACKTEST.load_market,
            "load_taiwan_top10_turnover_concentration": BACKTEST.load_taiwan_top10_turnover_concentration,
            "front_series": BACKTEST.front_series,
            "tag_regimes": BACKTEST.tag_regimes,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            BACKTEST.RUN_ROOT = root / "runs"
            dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(130)]
            series = [
                {
                    "date": trading_day.isoformat(),
                    "contract": "202512",
                    "open": 100.0,
                    "high": 103.0,
                    "low": 99.0,
                    "close": 102.0 if index == 126 else 99.0 if index > 126 else 101.0,
                }
                for index, trading_day in enumerate(dates)
            ]
            turnover_rows = [
                {
                    "date": trading_day.isoformat(),
                    "market": "TAIWAN_MIXED",
                    "scope": "numeric_four_digit_turnover_concentration",
                    "total_turnover_money_twd": 200 if index == 126 else 10_000 if index > 126 else 100,
                    "top_10_turnover_money_twd": 20,
                    "top_security_count": 10,
                    "positive_turnover_security_count": 600,
                    "valid_four_digit_security_count": 600,
                    "top_10_turnover_share": 0.1 if index != 126 else 0.05,
                    "turnover_hhi": 0.002,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
                for index, trading_day in enumerate(dates)
            ]
            hypothesis = {
                "research_hypothesis_schema_version": 1,
                "hypothesis_id": "taiwan-total-turnover-bull-continuation",
                "version": "0.1.0",
                "status": "frozen",
                "mode": "research",
                "engine_id": "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
                "market": {"product": "TX", "session": "day", "frequency": "daily"},
                "parameters": {
                    "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                    "source_dataset": "TaiwanStockPriceTurnoverConcentration",
                    "signal_field": "total_turnover_money_twd",
                    "reference_observations": 252,
                    "minimum_prior_observations": 126,
                    "upper_percentile": 0.70,
                    "require_positive_tx_signal_day_open_to_close": True,
                    "minimum_trading_days_to_expiry": 3,
                    "maximum_calendar_gap_days": 4,
                    "maximum_round_trips_per_day": 1,
                    "end_of_day_flat": True,
                },
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "product_spec": {
                    "id": "taifex-tx-monthly-contract",
                    "version": "1.0.0",
                    "path": "rules/product-specs/tx-1.0.0.json",
                },
                "signal_effect": "none",
                "paper_effect": "none",
                "risk_effect": "none",
                "broker_effect": "none",
                "live_effect": "none",
            }
            config = {
                "backtest_config_schema_version": 1,
                "status": "frozen",
                "mode": "research",
                "product": "TX",
                "session": "day",
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                "signal_field": "total_turnover_money_twd",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "require_positive_tx_signal_day_open_to_close": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "cost_points_per_side": 6,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "recent_oos_windows": [
                    {
                        "name": "recent_oos_1",
                        "start": dates[0].isoformat(),
                        "end": dates[126].isoformat(),
                    },
                    {
                        "name": "recent_oos_2",
                        "start": dates[127].isoformat(),
                        "end": dates[-1].isoformat(),
                    },
                ],
            }
            hypothesis_path = root / "hypothesis.yaml"
            config_path = root / "config.yaml"
            hypothesis_path.write_text(yaml.safe_dump(hypothesis, sort_keys=False), encoding="utf-8")
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            BACKTEST.load_market = lambda *_args: (
                [],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            BACKTEST.front_series = lambda *_args: series
            BACKTEST.tag_regimes = lambda *_args: [
                {
                    "date": trading_day.isoformat(),
                    "direction": "Bull",
                    "volatility": "Normal",
                }
                for trading_day in dates
            ]
            BACKTEST.apply_contract_expiry_calendar = lambda observations, _spec: [
                observation.update(
                    {
                        "verified_last_trading_day": "2025-12-17",
                        "trading_days_to_last_trading_day": 100,
                    }
                )
                for observation in observations
            ]
            required_dates_seen = None

            def load_turnover(_start, _end, *, required_dates):
                nonlocal required_dates_seen
                required_dates_seen = required_dates
                return (
                    turnover_rows,
                    [{"type": "market_manifest", "sha256": "turnover-hash"}],
                )

            BACKTEST.load_taiwan_top10_turnover_concentration = load_turnover
            try:
                payload, code = BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(hypothesis_path),
                        data="TX",
                        config=str(config_path),
                    )
                )
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(code, 0)
        self.assertEqual(artifact["subject_type"], "research_hypothesis")
        self.assertEqual(artifact["engine_id"], hypothesis["engine_id"])
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
        self.assertEqual(artifact["result"]["metrics"]["long_round_trips"], 1)
        self.assertEqual(artifact["result"]["metrics"]["short_round_trips"], 0)
        self.assertEqual(artifact["result"]["metrics"]["largest_winner_pnl_points"], -13.0)
        self.assertEqual(artifact["result"]["metrics"]["net_without_largest_winner_points"], 0.0)
        self.assertEqual(
            artifact["result"]["recent_oos_window_metrics"],
            {
                "recent_oos_1": {
                    "start": dates[0].isoformat(),
                    "end": dates[126].isoformat(),
                    "round_trips": 1,
                    "net_pnl_points": -13.0,
                },
                "recent_oos_2": {
                    "start": dates[127].isoformat(),
                    "end": dates[-1].isoformat(),
                    "round_trips": 0,
                    "net_pnl_points": 0,
                },
            },
        )
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], dates[126].isoformat())
        self.assertEqual(trade["entry_date"], dates[127].isoformat())
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["exit_reason"], "end_of_day_flat")
        self.assertEqual(trade["regime_information_date"], dates[125].isoformat())
        self.assertTrue(all(item["end_of_day_position"] == 0 for item in artifact["result"]["period_log"]))
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["risk_effect"], "none")
        self.assertEqual(artifact["broker_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")
        self.assertEqual(
            required_dates_seen,
            {date.fromisoformat(item["date"]) for item in series},
        )


class MarketCapLeadershipBullResearchRunTests(unittest.TestCase):
    def test_hypothesis_run_uses_completed_leadership_and_prior_bull_then_trades_next_day_long(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_market": BACKTEST.load_market,
            "load_finmind_market_cap_narrow_leadership": BACKTEST.load_finmind_market_cap_narrow_leadership,
            "front_series": BACKTEST.front_series,
            "tag_regimes": BACKTEST.tag_regimes,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            BACKTEST.RUN_ROOT = root / "runs"
            dates = [date(2025, 1, 6) + timedelta(days=offset) for offset in range(6)]
            series = [
                {
                    "date": trading_day.isoformat(),
                    "contract": "202502" if index == 5 else "202501",
                    "open": 100.0,
                    "high": 111.0,
                    "low": 89.0,
                    # The eligible signal day is negative: TX direction must not filter it.
                    "close": 90.0 if index == 1 else 110.0 if index == 2 else 100.0,
                }
                for index, trading_day in enumerate(dates)
            ]
            leadership_rows = [
                {
                    "date": trading_day.isoformat(),
                    "market_cap_weighted_intraday_return": (
                        0.02 if index in {1, 4} else 0.01 if index == 2 else -0.01
                    ),
                    "cross_sectional_median_intraday_return": (
                        0.01 if index in {1, 4} else 0.01 if index == 2 else -0.02
                    ),
                    "joined_security_count": 600,
                    "total_market_value_twd": 1_000_000_000.0,
                    "largest_security_weight": 0.1,
                    "observation_status": "complete",
                    "decision_usable_from": "next_trading_day_only",
                }
                for index, trading_day in enumerate(dates)
            ]
            hypothesis = {
                "research_hypothesis_schema_version": 1,
                "hypothesis_id": "taiwan-market-cap-leadership-bull-continuation",
                "version": "0.1.0",
                "status": "frozen",
                "mode": "research",
                "engine_id": "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
                "market": {"product": "TX", "session": "day", "frequency": "daily"},
                "parameters": {
                    "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                    "source_dataset": "TaiwanStockMarketCapLeadership",
                    "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                    "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                    "require_positive_market_cap_weighted_return": True,
                    "require_market_cap_weighted_above_median": True,
                    "require_tx_signal_day_direction": False,
                    "regime_gate_enabled": True,
                    "regime_attribution_lag": "prior_completed_day",
                    "minimum_trading_days_to_expiry": 3,
                    "maximum_calendar_gap_days": 4,
                    "maximum_round_trips_per_day": 1,
                    "end_of_day_flat": True,
                },
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_positions": ["long"],
                        }
                    ]
                },
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "product_spec": {
                    "id": "taifex-tx-monthly-contract",
                    "version": "1.0.0",
                    "path": "rules/product-specs/tx-1.0.0.json",
                },
                "signal_effect": "none",
                "paper_effect": "none",
                "risk_effect": "none",
                "broker_effect": "none",
                "live_effect": "none",
            }
            config = {
                "backtest_config_schema_version": 1,
                "status": "frozen",
                "mode": "research",
                "product": "TX",
                "session": "day",
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[1].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
                "market_cap_weighted_field": "market_cap_weighted_intraday_return",
                "cross_sectional_median_field": "cross_sectional_median_intraday_return",
                "require_positive_market_cap_weighted_return": True,
                "require_market_cap_weighted_above_median": True,
                "require_tx_signal_day_direction": False,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "cost_points_per_side": 6,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "recent_oos_windows": [
                    {"name": "recent_oos_1", "start": dates[1].isoformat(), "end": dates[2].isoformat()},
                    {"name": "recent_oos_2", "start": dates[3].isoformat(), "end": dates[-1].isoformat()},
                ],
            }
            hypothesis_path = root / "hypothesis.yaml"
            config_path = root / "config.yaml"
            hypothesis_path.write_text(yaml.safe_dump(hypothesis, sort_keys=False), encoding="utf-8")
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            BACKTEST.load_market = lambda *_args: (
                [],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            BACKTEST.front_series = lambda *_args: series
            BACKTEST.tag_regimes = lambda *_args: [
                {"date": trading_day.isoformat(), "direction": "Bull", "volatility": "Normal"}
                for trading_day in dates
            ]
            BACKTEST.apply_contract_expiry_calendar = lambda observations, _spec: [
                observation.update(
                    {
                        "verified_last_trading_day": "2025-01-15",
                        "trading_days_to_last_trading_day": 3,
                    }
                )
                for observation in observations
            ]
            required_dates_seen = None

            def load_leadership(_start, _end, *, required_dates):
                nonlocal required_dates_seen
                required_dates_seen = required_dates
                return (
                    leadership_rows,
                    [{"type": "market_manifest", "sha256": "leadership-hash"}],
                )

            BACKTEST.load_finmind_market_cap_narrow_leadership = load_leadership
            try:
                payload, code = BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(hypothesis_path),
                        data="TX",
                        config=str(config_path),
                    )
                )
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(code, 0)
        result = artifact["result"]
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["long_round_trips"], 1)
        self.assertEqual(result["metrics"]["short_round_trips"], 0)
        self.assertEqual(result["metrics"]["gross_pnl_points"], 10.0)
        self.assertEqual(result["metrics"]["total_cost_points"], 12.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], -2.0)
        self.assertEqual(result["metrics"]["largest_winner_pnl_points"], -2.0)
        self.assertEqual(result["metrics"]["net_without_largest_winner_points"], 0.0)
        self.assertEqual(result["recent_oos_window_metrics"]["recent_oos_1"]["round_trips"], 1)
        self.assertEqual(result["recent_oos_window_metrics"]["recent_oos_2"]["round_trips"], 0)
        trade = result["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], dates[1].isoformat())
        self.assertEqual(trade["entry_date"], dates[2].isoformat())
        self.assertEqual(trade["regime_information_date"], dates[0].isoformat())
        self.assertEqual(trade["direction"], "long")
        self.assertTrue(all(item["end_of_day_position"] == 0 for item in result["period_log"]))
        self.assertTrue(all(value == 0 for value in result["integrity"].values()))
        self.assertEqual(required_dates_seen, {date.fromisoformat(item["date"]) for item in series[1:]})


class OpeningVwapAcceptanceBullResearchRunTests(unittest.TestCase):
    def test_bear_exploratory_evaluator_trades_short_without_opening_holdout(self):
        repository = Path(__file__).resolve().parents[3]
        cycle = (
            repository
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260825-tx-regime-opening-vwap-acceptance"
        )
        hypothesis, _, _ = BACKTEST.load_yaml(
            str(cycle / "hypotheses" / "tx-bear-opening-vwap-acceptance-short-0.1.0.yaml"),
            "Research Hypothesis",
        )
        config, _, _ = BACKTEST.load_yaml(
            str(cycle / "configs" / "bear-recent-pre-holdout-baseline.yaml"),
            "Backtest Config",
        )
        dates = [date(2022, 12, 26) + timedelta(days=offset) for offset in range(5)]
        series = [
            {
                "date": trading_day.isoformat(),
                "contract": "202212",
                "open": 100.0,
                "high": 105.0,
                "low": 75.0,
                "close": 100.0,
            }
            for trading_day in dates
        ]
        minute_days = []
        for index, trading_day in enumerate(dates):
            start_at = datetime.combine(
                trading_day,
                datetime.min.time(),
                tzinfo=BACKTEST.TAIPEI,
            ).replace(hour=8, minute=46)
            bars = []
            for minute_index in range(300):
                close = 97.0 if index == 2 and minute_index == 29 else 100.0
                bar_open = 95.0 if index == 2 and minute_index == 30 else 100.0
                if index == 2 and minute_index == 299:
                    close = 80.0
                bars.append(
                    {
                        "timestamp": (start_at + timedelta(minutes=minute_index)).isoformat(),
                        "open": bar_open,
                        "high": max(bar_open, close),
                        "low": min(bar_open, close),
                        "close": close,
                        "volume": 1.0,
                    }
                )
            minute_days.append(
                {"date": trading_day.isoformat(), "contract": "TXFR1", "bars": bars}
            )
        regime_tags = [
            {
                "date": trading_day.isoformat(),
                "direction": "Bear",
                "volatility": "Normal",
            }
            for trading_day in dates
        ]

        result = BACKTEST.evaluate_opening_vwap_acceptance_bull_intraday(
            series,
            minute_days,
            regime_tags,
            config,
            hypothesis,
        )

        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["long_round_trips"], 0)
        self.assertEqual(result["metrics"]["short_round_trips"], 1)
        self.assertEqual(result["metrics"]["gross_pnl_points"], 15.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], 3.0)
        self.assertEqual(result["metrics"]["win_rate"], 1.0)
        self.assertEqual(result["round_trip_log"][0]["direction"], "short")
        self.assertEqual(result["round_trip_log"][0]["entry_timestamp"], "2022-12-28T09:16:00+08:00")
        self.assertEqual(result["round_trip_log"][0]["exit_timestamp"], "2022-12-28T13:45:00+08:00")
        self.assertEqual(result["integrity"]["post_sealed_history_observations_used"], 0)

    def test_original_bear_near_miss_is_bound_as_exploratory_screen_only(self):
        repository = Path(__file__).resolve().parents[3]
        cycle = (
            repository
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260825-tx-regime-opening-vwap-acceptance"
        )
        hypothesis_path = (
            cycle
            / "hypotheses"
            / "tx-bear-opening-vwap-acceptance-short-0.1.0.yaml"
        )
        config_path = cycle / "configs" / "bear-recent-pre-holdout-baseline.yaml"
        hypothesis, resolved_hypothesis_path, hypothesis_hash = BACKTEST.load_yaml(
            str(hypothesis_path),
            "Research Hypothesis",
        )
        config, _, _ = BACKTEST.load_yaml(str(config_path), "Backtest Config")

        binding, evidence = BACKTEST.load_opening_vwap_coverage_binding(
            hypothesis,
            resolved_hypothesis_path,
            hypothesis_hash,
            config,
        )

        self.assertEqual(binding["decision"], "coverage_insufficient")
        self.assertEqual(binding["evidence_use"], "exploratory_performance_screen_only")
        self.assertEqual(binding["lifecycle_effect"], "none")
        self.assertEqual(binding["eligible_long_events"], 0)
        self.assertEqual(binding["eligible_short_events"], 97)
        self.assertEqual(
            binding["recent_window_event_counts"],
            {"recent_oos_1": 73, "recent_oos_2": 24},
        )
        self.assertEqual(len(evidence), 3)

        tampered_config = dict(config)
        tampered_config["end_date"] = date(2026, 8, 19)
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.load_opening_vwap_coverage_binding(
                hypothesis,
                resolved_hypothesis_path,
                hypothesis_hash,
                tampered_config,
            )
        self.assertEqual(context.exception.error_code, "opening_vwap_coverage_binding_invalid")

    def test_public_hypothesis_run_requires_bound_coverage_and_trades_0916_to_1345_long(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_bounded_market_snapshot": BACKTEST.load_bounded_market_snapshot,
            "load_minute_market": BACKTEST.load_minute_market,
            "front_series": BACKTEST.front_series,
            "tag_regimes": BACKTEST.tag_regimes,
        }
        with tempfile.TemporaryDirectory() as temporary:
            cycle = Path(temporary)
            (cycle / "hypotheses").mkdir()
            (cycle / "candidates").mkdir()
            (cycle / "configs").mkdir()
            (cycle / "coverage").mkdir()
            BACKTEST.RUN_ROOT = cycle / "runs"
            dates = [date(2022, 12, 26) + timedelta(days=offset) for offset in range(5)]
            series = [
                {
                    "date": trading_day.isoformat(),
                    "contract": "202508",
                    "open": 100.0,
                    "high": 125.0,
                    "low": 95.0,
                    "close": 100.0,
                }
                for trading_day in dates
            ]
            parameters = {
                "mechanism": "opening_vwap_acceptance",
                "specialist": "bull_long",
                "observation_start_timestamp": "08:46",
                "observation_end_timestamp": "09:15",
                "bar_price_formula": "typical_price_hlc3",
                "weighting_field": "volume",
                "signal_price_field": "close",
                "comparison": "close_strictly_above_vwap",
                "entry_timestamp": "09:16",
                "exit_timestamp": "13:45",
                "equality_or_zero_volume_result": "cash",
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
            }
            common_references = {
                "regime_attribution_lag": "prior_complete_day",
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "product_spec": {
                    "id": "taifex-tx-monthly-contract",
                    "version": "1.0.0",
                    "path": "rules/product-specs/tx-1.0.0.json",
                },
            }
            hypothesis = {
                "research_hypothesis_schema_version": 1,
                "hypothesis_id": "tx-bull-opening-vwap-acceptance-long",
                "version": "0.1.0",
                "status": "frozen",
                "mode": "research",
                "engine_id": "tx-regime-opening-vwap-acceptance-intraday",
                "market": {"product": "TX", "contract": "TXFR1", "session": "day", "frequency": "1m"},
                "parameters": parameters,
                "regime_contract": {
                    "attribution_lag": "prior_complete_day",
                    "applicable": [{"direction": "Bull", "volatility": ["Low", "Normal", "High"], "allowed_positions": ["long"]}],
                    "all_other_regimes": "cash",
                },
                **common_references,
                "execution_contract": {
                    "entry": "09:16 bar open",
                    "exit": "13:45 bar close",
                    "stop_loss": "none",
                    "take_profit": "none",
                    "overnight_exposure": "forbidden",
                    "end_of_day_position": 0,
                },
                "coverage_gate": {"minimum_total": 100, "recent_oos_1": 30, "recent_oos_2": 30},
                "signal_effect": "none",
                "paper_effect": "none",
                "risk_effect": "none",
                "broker_effect": "none",
                "live_effect": "none",
            }
            hypothesis_path = cycle / "hypotheses" / "tx-bull-opening-vwap-acceptance-long-0.1.0.yaml"
            hypothesis_path.write_text(yaml.safe_dump(hypothesis, sort_keys=False), encoding="utf-8")
            windows = [
                {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
                {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
            ]
            candidate = {
                "candidate_schema_version": 5,
                "strategy_id": hypothesis["hypothesis_id"],
                "version": "0.1.0",
                "stage": "idea",
                "engine_id": hypothesis["engine_id"],
                "market": hypothesis["market"],
                "parameters": {key: parameters[key] for key in (
                    "mechanism", "specialist", "observation_start_timestamp", "observation_end_timestamp",
                    "bar_price_formula", "weighting_field", "signal_price_field", "comparison",
                    "entry_timestamp", "exit_timestamp",
                )},
                "regime_attribution_lag": "prior_complete_day",
                "regime_eligibility": {"applicable": hypothesis["regime_contract"]["applicable"]},
                **{key: common_references[key] for key in ("regime_spec", "product_spec")},
                "research_lineage": {"hypothesis_fingerprint": BACKTEST.file_hash(hypothesis_path)},
                "research_coverage": {
                    "minimum_eligible_regime_observations": 100,
                    "event_filter": {
                        "specialist": "bull_long",
                        "minimum_total_events": 100,
                        "minimum_long_events": 100,
                        "minimum_short_events": 0,
                        "minimum_recent_window_events": {"recent_oos_1": 30, "recent_oos_2": 30},
                        "recent_windows": windows,
                    },
                },
            }
            candidate_path = cycle / "candidates" / hypothesis_path.name
            candidate_path.write_text(yaml.safe_dump(candidate, sort_keys=False), encoding="utf-8")
            coverage_config = {
                "backtest_config_schema_version": 1,
                "status": "frozen",
                "mode": "research",
                "product": "TX",
                "session": "day",
                "start_date": date(2020, 3, 23),
                "end_date": date(2025, 8, 19),
                "evaluation_start_date": date(2020, 3, 23),
                "evaluation_end_date": date(2025, 8, 19),
                "specialist": "bull_long",
                "recent_oos_windows": windows,
                "final_unseen_history": {"start": date(2025, 8, 20), "end": date(2026, 8, 19), "access": "sealed"},
                "performance_metrics": "forbidden_in_coverage_scope",
            }
            coverage_config_path = cycle / "configs" / "bull-recent-pre-holdout-coverage.yaml"
            coverage_config_path.write_text(yaml.safe_dump(coverage_config, sort_keys=False), encoding="utf-8")
            profile = BACKTEST.research_coverage_profile(candidate)
            coverage_artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": profile,
                "candidate_coverage_profile_sha256": BACKTEST.canonical_sha256(profile),
                "candidate_source": {"path": str(candidate_path), "sha256": BACKTEST.file_hash(candidate_path)},
                "config": {"path": str(coverage_config_path), "sha256": BACKTEST.file_hash(coverage_config_path)},
                "coverage": {
                    "eligible_regime_observations": 100,
                    "eligible_long_events": 100,
                    "eligible_short_events": 0,
                    "recent_window_event_counts": {"recent_oos_1": 30, "recent_oos_2": 70},
                    "failed_gates": [],
                },
                "performance_metrics_calculated": False,
                "signal_generated": False,
            }
            coverage_path = cycle / "coverage" / "bull-recent-pre-holdout-coverage.json"
            coverage_path.write_text(json.dumps(coverage_artifact, sort_keys=True), encoding="utf-8")
            expected_coverage_hash = BACKTEST.file_hash(coverage_path)
            baseline = {
                **{key: coverage_config[key] for key in (
                    "backtest_config_schema_version", "status", "mode", "product", "session", "start_date",
                    "end_date", "evaluation_start_date", "evaluation_end_date", "specialist",
                    "recent_oos_windows", "final_unseen_history",
                )},
                "cost_points_per_side": 6,
                "parameter_search": "forbidden",
            }
            baseline_path = cycle / "configs" / "bull-recent-pre-holdout-baseline.yaml"
            baseline_path.write_text(yaml.safe_dump(baseline, sort_keys=False), encoding="utf-8")

            minute_days = []
            for index, trading_day in enumerate(dates):
                start_at = datetime.combine(trading_day, datetime.min.time(), tzinfo=BACKTEST.TAIPEI).replace(hour=8, minute=46)
                bars = []
                for minute_index in range(300):
                    close = 103.0 if index == 2 and minute_index == 29 else 100.0
                    final_close = 120.0 if index == 2 and minute_index == 299 else close
                    bar_open = 105.0 if index == 2 and minute_index == 30 else 100.0
                    bars.append({
                        "timestamp": (start_at + timedelta(minutes=minute_index)).isoformat(),
                        "open": bar_open,
                        "high": max(bar_open, final_close),
                        "low": min(bar_open, final_close),
                        "close": final_close,
                        "volume": 1.0,
                    })
                minute_days.append({"date": trading_day.isoformat(), "contract": "TXFR1", "bars": bars})

            BACKTEST.load_bounded_market_snapshot = lambda *_args: ([], [{"type": "market_manifest", "sha256": "daily-hash"}])
            BACKTEST.front_series = lambda *_args: series
            BACKTEST.tag_regimes = lambda *_args: [
                {"date": day.isoformat(), "direction": direction, "volatility": "Normal"}
                for day, direction in zip(dates, ("uncertain", "Bull", "Bull", "Sideway", "Bull"))
            ]
            sealed_end_seen = None

            def load_minutes(_product, _start, _end, *, sealed_end, **_kwargs):
                nonlocal sealed_end_seen
                sealed_end_seen = sealed_end
                return minute_days, [{"type": "shioaji_futures_kbars_1m_manifest", "sha256": "minute-hash"}]

            BACKTEST.load_minute_market = load_minutes
            try:
                payload, code = BACKTEST.command_run(Namespace(
                    strategy=None,
                    version=None,
                    hypothesis_file=str(hypothesis_path),
                    data="TX",
                    config=str(baseline_path),
                ))
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(code, 0)
        result = artifact["result"]
        self.assertEqual(result["metrics"]["round_trips"], 1)
        self.assertEqual(result["metrics"]["gross_pnl_points"], 15.0)
        self.assertEqual(result["metrics"]["total_cost_points"], 12.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], 3.0)
        self.assertEqual(result["metrics"]["win_rate"], 1.0)
        self.assertEqual(result["metrics"]["largest_winner_share_of_positive_pnl"], 1.0)
        self.assertEqual(result["round_trip_log"][0]["entry_timestamp"], "2022-12-28T09:16:00+08:00")
        self.assertEqual(result["round_trip_log"][0]["exit_timestamp"], "2022-12-28T13:45:00+08:00")
        self.assertEqual(result["recent_oos_window_metrics"]["recent_oos_1"]["net_pnl_points"], 3.0)
        self.assertTrue(all(value == 0 for value in result["integrity"].values()))
        self.assertEqual(artifact["coverage_binding"]["decision"], "coverage_sufficient")
        self.assertEqual(artifact["coverage_binding"]["coverage_artifact_sha256"], expected_coverage_hash)
        self.assertEqual(sealed_end_seen, date(2025, 8, 19))


class OiStrikeMagnetResearchRunTests(unittest.TestCase):
    def test_public_hypothesis_run_binds_coverage_applies_stop_and_stays_day_flat(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_bounded_market_snapshot": BACKTEST.load_bounded_market_snapshot,
            "load_txo_option_daily": BACKTEST.load_txo_option_daily,
            "front_series": BACKTEST.front_series,
            "term_structure_series": BACKTEST.term_structure_series,
            "tag_regimes": BACKTEST.tag_regimes,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
        }
        repository_root = Path(__file__).resolve().parents[3]
        cycle = repository_root / "workspace" / "research" / "cycles" / "research-20260825-txo-oi-strike-magnet-sideway-reversion"
        hypothesis_path = cycle / "hypotheses" / "txo-oi-strike-magnet-sideway-reversion-0.1.1.yaml"
        config_path = cycle / "configs" / "recent-pre-holdout-baseline.yaml"
        expected_coverage_hash = BACKTEST.file_hash(cycle / "coverage" / "recent-pre-holdout-0.1.1.json")
        with tempfile.TemporaryDirectory() as temporary:
            BACKTEST.RUN_ROOT = Path(temporary) / "runs"
            dates = [date(2024, 1, day) for day in (2, 3, 4, 5, 8, 9)]
            series = [
                {
                    "date": trading_day.isoformat(),
                    "contract": "202401",
                    "near_contract": "202401",
                    "open": 18000.0,
                    "high": 18050.0,
                    "low": 17950.0,
                    "close": 18000.0,
                    "trading_days_to_last_trading_day": 10,
                }
                for trading_day in dates
            ]
            series[2].update({"low": 17500.0, "close": 17900.0})
            series[3].update({"high": 18100.0, "low": 17800.0, "close": 17900.0})
            series[5].update({"high": 18250.0, "close": 18200.0})
            futures_curve = [
                {
                    "date": trading_day.isoformat(),
                    "settlement_by_contract": {"202401": 18000.0},
                    "close_by_contract": {"202401": 18000.0},
                }
                for trading_day in dates
            ]
            option_rows = []
            strikes = [17000.0 + 200.0 * index for index in range(12)]
            magnets = [18000.0, 18200.0, 17800.0, None, 18200.0, 18000.0]
            for day_index, trading_day in enumerate(dates):
                for strike in strikes:
                    combined_open_interest = 200.0
                    if magnets[day_index] is not None and strike == magnets[day_index]:
                        combined_open_interest = 2000.0
                    if magnets[day_index] is None and strike in {17800.0, 18200.0}:
                        combined_open_interest = 2000.0
                    for call_put in ("call", "put"):
                        option_rows.append(
                            {
                                "date": trading_day.isoformat(),
                                "option_id": "TXO",
                                "contract_date": "202401",
                                "strike_price": strike,
                                "call_put": call_put,
                                "settlement_price": 10.0,
                                "open_interest": combined_open_interest / 2.0,
                                "trading_session": "position",
                            }
                        )
            BACKTEST.load_bounded_market_snapshot = lambda *_args: (
                [],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            BACKTEST.load_txo_option_daily = lambda *_args: (
                option_rows,
                [{"type": "txo_option_daily_market_database_batch", "sha256": "option-hash"}],
            )
            BACKTEST.front_series = lambda *_args: series
            BACKTEST.term_structure_series = lambda *_args: futures_curve
            BACKTEST.tag_regimes = lambda *_args: [
                {"date": trading_day.isoformat(), "direction": "Sideway", "volatility": "Normal"}
                for trading_day in dates
            ]
            BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
            try:
                payload, code = BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(hypothesis_path),
                        data="TX",
                        config=str(config_path),
                    )
                )
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(code, 0)
        result = artifact["result"]
        self.assertEqual(result["metrics"]["round_trips"], 3)
        self.assertEqual(result["metrics"]["long_round_trips"], 2)
        self.assertEqual(result["metrics"]["short_round_trips"], 1)
        self.assertEqual(result["metrics"]["gross_pnl_points"], -80.0)
        self.assertEqual(result["metrics"]["total_cost_points"], 36.0)
        self.assertEqual(result["metrics"]["net_pnl_points"], -116.0)
        self.assertEqual(result["metrics"]["largest_winner_pnl_points"], 188.0)
        self.assertEqual(result["metrics"]["net_without_largest_winner_points"], -304.0)
        self.assertTrue(result["round_trip_log"][0]["stop_triggered"])
        self.assertEqual(result["round_trip_log"][0]["net_pnl_points"], -392.0)
        self.assertTrue(all(item["end_of_day_position"] == 0 for item in result["period_log"]))
        self.assertTrue(all(value == 0 for value in result["integrity"].values()))
        self.assertEqual(artifact["coverage_binding"]["decision"], "coverage_sufficient")
        self.assertEqual(artifact["coverage_binding"]["coverage_artifact_sha256"], expected_coverage_hash)


class SidewayRangeContractionResearchRunTests(unittest.TestCase):
    def test_hypothesis_run_reverses_contracted_body_next_day_and_stays_day_flat(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_market": BACKTEST.load_market,
            "front_series": BACKTEST.front_series,
            "tag_regimes": BACKTEST.tag_regimes,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            BACKTEST.RUN_ROOT = root / "runs"
            dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(9)]
            series = []
            for triple, contract in enumerate(("202501", "202502", "202503")):
                base = triple * 3
                reference = {
                    "date": dates[base].isoformat(),
                    "contract": contract,
                    "open": 100.0,
                    "high": 110.0,
                    "low": 90.0,
                    "close": 100.0,
                }
                if triple == 0:
                    signal = {"open": 100.0, "high": 106.0, "low": 96.0, "close": 104.0}
                    execution_close = 90.0
                elif triple == 1:
                    signal = {"open": 100.0, "high": 104.0, "low": 94.0, "close": 96.0}
                    execution_close = 110.0
                else:
                    signal = {"open": 100.0, "high": 112.0, "low": 92.0, "close": 104.0}
                    execution_close = 1.0
                signal.update({"date": dates[base + 1].isoformat(), "contract": contract})
                execution = {
                    "date": dates[base + 2].isoformat(),
                    "contract": contract,
                    "open": 100.0,
                    "high": 120.0,
                    "low": 80.0,
                    "close": execution_close,
                }
                series.extend((reference, signal, execution))
            hypothesis = {
                "research_hypothesis_schema_version": 1,
                "hypothesis_id": "tx-sideway-range-contraction-reversal",
                "version": "0.1.0",
                "status": "frozen",
                "mode": "research",
                "engine_id": "tx-prior-day-range-contraction-sideway-reversal-intraday",
                "market": {"product": "TX", "session": "day", "frequency": "daily"},
                "parameters": {
                    "previous_reference_sessions": 1,
                    "contraction_comparison": "signal_range_strictly_less_than_previous_range",
                    "positive_body_direction": "short",
                    "negative_body_direction": "long",
                    "doji_result": "cash",
                    "require_reference_signal_execution_same_contract": True,
                    "minimum_trading_days_to_expiry": 3,
                    "maximum_calendar_gap_days": 4,
                    "maximum_round_trips_per_day": 1,
                    "end_of_day_flat": True,
                },
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "product_spec": {
                    "id": "taifex-tx-monthly-contract",
                    "version": "1.0.0",
                    "path": "rules/product-specs/tx-1.0.0.json",
                },
                "signal_effect": "none",
                "paper_effect": "none",
                "risk_effect": "none",
                "broker_effect": "none",
                "live_effect": "none",
            }
            config = {
                "backtest_config_schema_version": 1,
                "status": "frozen",
                "mode": "research",
                "product": "TX",
                "session": "day",
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[0].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "previous_reference_sessions": 1,
                "contraction_comparison": "signal_range_strictly_less_than_previous_range",
                "positive_body_direction": "short",
                "negative_body_direction": "long",
                "doji_result": "cash",
                "require_reference_signal_execution_same_contract": True,
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "cost_points_per_side": 6,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "recent_oos_windows": [
                    {"name": "recent_oos_1", "start": dates[0].isoformat(), "end": dates[1].isoformat()},
                    {"name": "recent_oos_2", "start": dates[2].isoformat(), "end": dates[-1].isoformat()},
                ],
            }
            hypothesis_path = root / "hypothesis.yaml"
            config_path = root / "config.yaml"
            hypothesis_path.write_text(yaml.safe_dump(hypothesis, sort_keys=False), encoding="utf-8")
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            BACKTEST.load_market = lambda *_args: (
                [],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            BACKTEST.front_series = lambda *_args: series
            BACKTEST.tag_regimes = lambda *_args: [
                {
                    "date": trading_day.isoformat(),
                    "direction": "Sideway" if index % 3 == 0 else "Bear",
                    "volatility": "Normal" if index % 3 == 0 else "High",
                }
                for index, trading_day in enumerate(dates)
            ]
            BACKTEST.apply_contract_expiry_calendar = lambda observations, _spec: [
                observation.update(
                    {
                        "verified_last_trading_day": "2025-12-17",
                        "trading_days_to_last_trading_day": 100,
                    }
                )
                for observation in observations
            ]
            try:
                payload, code = BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(hypothesis_path),
                        data="TX",
                        config=str(config_path),
                    )
                )
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(code, 0)
        self.assertEqual(artifact["subject_type"], "research_hypothesis")
        self.assertEqual(artifact["engine_id"], hypothesis["engine_id"])
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 2)
        self.assertEqual(artifact["result"]["metrics"]["long_round_trips"], 1)
        self.assertEqual(artifact["result"]["metrics"]["short_round_trips"], 1)
        self.assertEqual(artifact["result"]["metrics"]["gross_pnl_points"], 20.0)
        self.assertEqual(artifact["result"]["metrics"]["net_pnl_points"], -4.0)
        self.assertEqual(
            [trade["direction"] for trade in artifact["result"]["round_trip_log"]],
            ["short", "long"],
        )
        self.assertEqual(
            [trade["regime_information_date"] for trade in artifact["result"]["round_trip_log"]],
            [dates[0].isoformat(), dates[3].isoformat()],
        )
        self.assertEqual(
            artifact["result"]["recent_oos_window_metrics"],
            {
                "recent_oos_1": {
                    "start": dates[0].isoformat(),
                    "end": dates[1].isoformat(),
                    "round_trips": 0,
                    "net_pnl_points": 0,
                },
                "recent_oos_2": {
                    "start": dates[2].isoformat(),
                    "end": dates[-1].isoformat(),
                    "round_trips": 1,
                    "net_pnl_points": -2.0,
                },
            },
        )
        self.assertTrue(all(item["end_of_day_position"] == 0 for item in artifact["result"]["period_log"]))
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["risk_effect"], "none")
        self.assertEqual(artifact["broker_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


class TwseSectorFiveDayLeadershipResearchRunTests(unittest.TestCase):
    def test_hypothesis_run_follows_prior_only_sector_leadership_next_day_and_stays_day_flat(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_market": BACKTEST.load_market,
            "load_twse_sector_total_return": BACKTEST.load_twse_sector_total_return,
            "front_series": BACKTEST.front_series,
            "tag_regimes": BACKTEST.tag_regimes,
            "apply_contract_expiry_calendar": BACKTEST.apply_contract_expiry_calendar,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            BACKTEST.RUN_ROOT = root / "runs"
            dates = [date(2025, 1, 1) + timedelta(days=offset) for offset in range(8)]
            series = [
                {
                    "date": trading_day.isoformat(),
                    "contract": "202512",
                    "open": 100.0,
                    "high": 112.0,
                    "low": 88.0,
                    "close": 110.0 if index in (5, 7) else 90.0 if index == 6 else 100.0,
                }
                for index, trading_day in enumerate(dates)
            ]
            electronic_levels = [100.0, 100.0, 100.0, 100.0, 110.0, 90.0, 110.0, 9999.0]
            sector_rows = [
                {
                    "date": trading_day.isoformat(),
                    "electronic_total_return_index": electronic_levels[index],
                    "financial_insurance_total_return_index": 100.0,
                }
                for index, trading_day in enumerate(dates)
            ]
            hypothesis = {
                "research_hypothesis_schema_version": 1,
                "hypothesis_id": "twse-sector-five-day-leadership-sideway-continuation",
                "version": "0.1.0",
                "status": "frozen",
                "mode": "research",
                "engine_id": "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
                "market": {"product": "TX", "execution_session": "day", "frequency": "daily"},
                "parameters": {
                    "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                    "source_dataset": "TwseSectorTotalReturn",
                    "electronic_field": "electronic_total_return_index",
                    "financial_field": "financial_insurance_total_return_index",
                    "signal_field": "electronic_five_day_return_minus_financial_five_day_return",
                    "lookback_complete_observations": 5,
                    "threshold": 0.0,
                    "threshold_comparison": "strict",
                    "minimum_trading_days_to_expiry": 3,
                    "maximum_calendar_gap_days": 4,
                    "maximum_round_trips_per_day": 1,
                    "end_of_day_flat": True,
                },
                "regime_attribution_lag": "prior_completed_day",
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Sideway",
                            "volatility": ["Low", "Normal"],
                            "allowed_positions": ["long", "short"],
                        }
                    ]
                },
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "product_spec": {
                    "id": "taifex-tx-monthly-contract",
                    "version": "1.0.0",
                    "path": "rules/product-specs/tx-1.0.0.json",
                },
                "signal_effect": "none",
                "paper_effect": "none",
                "risk_effect": "none",
                "broker_effect": "none",
                "live_effect": "none",
            }
            config = {
                "backtest_config_schema_version": 1,
                "status": "frozen",
                "mode": "research",
                "product": "TX",
                "session": "day",
                "start_date": dates[0].isoformat(),
                "end_date": dates[-1].isoformat(),
                "evaluation_start_date": dates[4].isoformat(),
                "evaluation_end_date": dates[-1].isoformat(),
                "sector_data_start_date": dates[0].isoformat(),
                "source_product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
                "electronic_field": "electronic_total_return_index",
                "financial_field": "financial_insurance_total_return_index",
                "signal_field": "electronic_five_day_return_minus_financial_five_day_return",
                "lookback_complete_observations": 5,
                "threshold": 0.0,
                "threshold_comparison": "strict",
                "minimum_trading_days_to_expiry": 3,
                "maximum_calendar_gap_days": 4,
                "cost_points_per_side": 6,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "recent_oos_windows": [
                    {"name": "recent_oos_1", "start": dates[4].isoformat(), "end": dates[5].isoformat()},
                    {"name": "recent_oos_2", "start": dates[6].isoformat(), "end": dates[7].isoformat()},
                ],
            }
            hypothesis_path = root / "hypothesis.yaml"
            config_path = root / "config.yaml"
            hypothesis_path.write_text(yaml.safe_dump(hypothesis, sort_keys=False), encoding="utf-8")
            config_path.write_text(yaml.safe_dump(config, sort_keys=False), encoding="utf-8")
            BACKTEST.load_market = lambda *_args: (
                [],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            BACKTEST.front_series = lambda *_args: series
            regime_tags = [
                {"date": trading_day.isoformat(), "direction": "Sideway", "volatility": "Normal"}
                for trading_day in dates
            ]
            BACKTEST.tag_regimes = lambda *_args: regime_tags
            BACKTEST.apply_contract_expiry_calendar = lambda observations, _spec: [
                observation.update(
                    {"verified_last_trading_day": "2025-12-17", "trading_days_to_last_trading_day": 100}
                )
                for observation in observations
            ]
            BACKTEST.load_twse_sector_total_return = lambda *_args, **_kwargs: (
                sector_rows,
                [{"type": "market_manifest", "sha256": "sector-hash"}],
            )
            try:
                payload, code = BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(hypothesis_path),
                        data="TX",
                        config=str(config_path),
                    )
                )
                artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
                future_mutation = [dict(row) for row in sector_rows]
                future_mutation[-1]["electronic_total_return_index"] = 0.01
                mutated = BACKTEST.evaluate_sector_five_day_leadership_intraday(
                    series,
                    future_mutation,
                    regime_tags,
                    config,
                    hypothesis,
                )
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(code, 0)
        self.assertEqual(artifact["engine_id"], hypothesis["engine_id"])
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 3)
        self.assertEqual(artifact["result"]["metrics"]["long_round_trips"], 2)
        self.assertEqual(artifact["result"]["metrics"]["short_round_trips"], 1)
        self.assertEqual(artifact["result"]["metrics"]["gross_pnl_points"], 30.0)
        self.assertEqual(artifact["result"]["metrics"]["net_pnl_points"], -6.0)
        self.assertEqual(
            [trade["direction"] for trade in artifact["result"]["round_trip_log"]],
            ["long", "short", "long"],
        )
        self.assertEqual(
            artifact["result"]["round_trip_log"],
            mutated["round_trip_log"],
        )
        self.assertTrue(all(item["end_of_day_position"] == 0 for item in artifact["result"]["period_log"]))
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["risk_effect"], "none")
        self.assertEqual(artifact["broker_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")


class RegimeTests(unittest.TestCase):
    def setUp(self):
        self.spec = {
            "dimensions": {
                "direction": {
                    "close_sma_window": 120,
                    "return_lookback": 60,
                    "bull": {"minimum_return": 0.05},
                    "bear": {"maximum_return": -0.05},
                },
                "volatility": {
                    "realized_window": 20,
                    "annualization_periods": 252,
                    "trailing_reference_window": 252,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            }
        }
        self.eligibility = {
            "applicable": [
                {
                    "direction": "Bull",
                    "volatility": ["Normal", "High"],
                    "allowed_positions": ["long"],
                },
                {
                    "direction": "Bear",
                    "volatility": ["Normal", "High"],
                    "allowed_positions": ["short"],
                },
            ]
        }

    def test_historical_tag_does_not_use_future_price(self):
        series = [
            {
                "date": f"2020-01-{(index % 28) + 1:02d}",
                "contract": "202001",
                "close": 1000 + index * 2 + (index % 7) * 3,
                "volume": 100,
            }
            for index in range(420)
        ]
        original = BACKTEST.tag_regimes(series, self.spec)
        changed = [dict(row) for row in series]
        changed[-1]["close"] *= 3
        recalculated = BACKTEST.tag_regimes(changed, self.spec)
        self.assertEqual(original[350], recalculated[350])

    def test_regime_gate_requires_direction_and_signal_agreement(self):
        long_position = BACKTEST.regime_position(
            1,
            {"direction": "Bull", "volatility": "High"},
            self.eligibility,
        )
        conflict = BACKTEST.regime_position(
            -1,
            {"direction": "Bull", "volatility": "High"},
            self.eligibility,
        )
        prohibited = BACKTEST.regime_position(
            1,
            {"direction": "Sideway", "volatility": "Normal"},
            self.eligibility,
        )
        self.assertEqual(long_position, (1, True, "regime_and_signal_match"))
        self.assertEqual(conflict, (0, True, "signal_conflicts_with_regime"))
        self.assertEqual(prohibited, (0, False, "regime_not_applicable"))

    def test_regime_gate_rejects_conflicting_canonical_and_legacy_directions(self):
        eligibility = {
            "applicable": [
                {
                    "direction": "Bull",
                    "volatility": ["High"],
                    "allowed_positions": ["long"],
                    "allowed_position": "short",
                }
            ]
        }
        with self.assertRaises(BACKTEST.CliError) as error:
            BACKTEST.regime_position(
                1,
                {"direction": "Bull", "volatility": "High"},
                eligibility,
            )
        self.assertEqual(error.exception.error_code, "regime_eligibility_invalid")

    def test_validation_run_lookup_isolated_by_strategy_version(self):
        original_root = BACKTEST.RUN_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            temp = Path(temporary)
            config = temp / "config.yaml"
            config.write_text("name: test\n", encoding="utf-8")
            digest = BACKTEST.file_hash(config)
            BACKTEST.RUN_ROOT = temp
            for version in ("0.1.0", "0.2.0"):
                artifact = {
                    "strategy_id": "tx-trend-following",
                    "strategy_version": version,
                    "evidence": [{"type": "config", "sha256": digest}],
                }
                (temp / f"bt-{version}.json").write_text(
                    json.dumps(artifact),
                    encoding="utf-8",
                )
            run, _ = BACKTEST.find_run_for_config(
                str(config),
                "tx-trend-following",
                "0.2.0",
            )
            self.assertEqual(run["strategy_version"], "0.2.0")
        BACKTEST.RUN_ROOT = original_root

    def test_autonomous_strategy_can_reuse_registered_engine_without_reusing_id(self):
        self.assertEqual(
            BACKTEST.strategy_engine_id(
                {"engine_id": "tx-directional-carry"},
                "tx-autonomous-carry",
            ),
            "tx-directional-carry",
        )


class TrendFollowingEvidenceTests(unittest.TestCase):
    def test_run_preserves_complete_multi_day_round_trips(self):
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 90.0, 89.0, 88.0]
        contracts = ["202601"] * 5 + ["202602"] * 3
        series = [
            {
                "date": f"2026-01-{index + 1:02d}",
                "contract": contract,
                "close": close,
                "close_by_contract": {contract: close},
            }
            for index, (close, contract) in enumerate(zip(closes, contracts))
        ]
        result = BACKTEST.run_trend(
            series,
            {
                "fast_window": 2,
                "slow_window": 3,
                "comparison_warmup": 3,
                "cost_points_per_side": 1,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "max_holding_days": 2,
            },
            {
                "parameter_space": {
                    "fast_window": [2],
                    "slow_window": [3],
                    "max_holding_days": [2],
                }
            },
            None,
        )

        self.assertEqual(result["metrics"]["round_trips"], 2)
        self.assertEqual(result["metrics"]["long_round_trips"], 1)
        self.assertEqual(result["metrics"]["short_round_trips"], 1)
        self.assertEqual(result["metrics"]["average_holding_days"], 2)
        self.assertEqual(
            [trade["exit_reason"] for trade in result["round_trip_log"]],
            ["max_holding_exit", "end_of_sample_exit"],
        )
        self.assertTrue(
            all(trade["holding_periods"] == 2 for trade in result["round_trip_log"])
        )
        self.assertEqual(
            result["contract_integrity_evidence"]["same_period_reversals"],
            0,
        )

    def test_roll_exit_marks_the_original_contract_without_substitution(self):
        rows = []
        for index in range(6):
            trading_day = f"2026-02-{index + 1:02d}"
            rows.extend(
                [
                    {
                        "date": trading_day,
                        "contract_date": "202603",
                        "trading_session": "position",
                        "close": 100.0 + index,
                        "volume": 100 if index < 3 else 50,
                    },
                    {
                        "date": trading_day,
                        "contract_date": "202604",
                        "trading_session": "position",
                        "close": 200.0 + index,
                        "volume": 50 if index < 3 else 200,
                    },
                ]
            )
        series = BACKTEST.trend_front_series(rows, "day")

        result = BACKTEST.run_trend(
            series,
            {
                "fast_window": 2,
                "slow_window": 3,
                "comparison_warmup": 3,
                "cost_points_per_side": 0,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "max_holding_days": 10,
            },
            {
                "parameter_space": {
                    "fast_window": [2],
                    "slow_window": [3],
                    "max_holding_days": [10],
                }
            },
            None,
        )

        first_trade = result["round_trip_log"][0]
        self.assertEqual(first_trade["contract"], "202603")
        self.assertEqual(first_trade["exit_reason"], "contract_change_exit")
        self.assertEqual(first_trade["exit_price"], 103.0)
        self.assertEqual(first_trade["gross_pnl_points"], 1.0)
        roll_period = next(
            item
            for item in result["period_log"]
            if item["decision_reason"] == "contract_change_exit"
        )
        self.assertEqual(roll_period["position"], 0)
        self.assertFalse(roll_period["same_period_reversal"])

    def test_expiry_threshold_exits_the_held_contract_and_keeps_cash(self):
        closes = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]
        expiry_days = [7, 6, 5, 4, 3, 2]
        series = [
            {
                "date": f"2026-03-{index + 2:02d}",
                "contract": "202603",
                "close": close,
                "close_by_contract": {"202603": close},
                "verified_last_trading_day": "2026-03-18",
                "trading_days_to_last_trading_day": days,
            }
            for index, (close, days) in enumerate(zip(closes, expiry_days))
        ]
        result = BACKTEST.run_trend(
            series,
            {
                "fast_window": 2,
                "slow_window": 3,
                "comparison_warmup": 3,
                "cost_points_per_side": 0,
                "annualization_periods": 252,
                "point_value_twd": 200,
                "max_holding_days": 10,
                "minimum_trading_days_to_expiry": 3,
            },
            {
                "product_spec": {"id": "test"},
                "parameter_space": {
                    "fast_window": [2],
                    "slow_window": [3],
                    "max_holding_days": [10],
                    "minimum_trading_days_to_expiry": [3],
                },
            },
            None,
        )

        self.assertEqual(len(result["round_trip_log"]), 1)
        self.assertEqual(
            result["round_trip_log"][0]["exit_reason"],
            "expiry_safety_exit",
        )
        expiry_period = next(
            item
            for item in result["period_log"]
            if item["decision_reason"] == "expiry_safety_exit"
        )
        self.assertEqual(expiry_period["position"], 0)
        self.assertEqual(
            result["contract_integrity_evidence"]["expiry_unsafe_exposure_observations"],
            0,
        )

    def test_run_command_applies_versioned_expiry_calendar_before_trend_engine(self):
        names = (
            "RUN_ROOT",
            "load_run_subject",
            "strategy_engine_id",
            "load_yaml",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "load_market",
            "trend_front_series",
            "apply_contract_expiry_calendar",
            "run_trend",
        )
        originals = {name: getattr(BACKTEST, name) for name in names}
        captured = {}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_path = root / "input.yaml"
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.load_run_subject = lambda _args: (
                {
                    "stage": "idea",
                    "market": {"product": "TX"},
                    "product_spec": {"id": "test"},
                },
                fake_path,
                "strategy-hash",
                "tx-slow-trend",
                "0.2.0",
                "strategy",
            )
            BACKTEST.strategy_engine_id = lambda *_args: "tx-trend-following"
            BACKTEST.load_yaml = lambda *_args: (
                {
                    "start_date": "2026-03-01",
                    "end_date": "2026-03-18",
                    "session": "day",
                },
                fake_path,
                "config-hash",
            )
            BACKTEST.load_regime_spec = lambda _strategy: (None, None, None)
            product_spec = {
                "product_spec_id": "test",
                "version": "1",
                "product": "TX",
            }
            BACKTEST.load_product_spec = lambda _strategy: (
                product_spec,
                fake_path,
                "product-hash",
            )
            BACKTEST.validate_product_alignment = lambda *_args: None
            BACKTEST.load_market = lambda *_args: (
                [],
                [{"type": "market_manifest", "sha256": "market-hash"}],
            )
            series = [
                {"date": "2026-03-17", "contract": "202603", "close": 100.0},
                {"date": "2026-03-18", "contract": "202603", "close": 101.0},
            ]
            BACKTEST.trend_front_series = lambda *_args: series

            def apply_calendar(observations, spec):
                captured["calendar_spec"] = spec
                observations[0]["verified_last_trading_day"] = "2026-03-18"
                observations[0]["trading_days_to_last_trading_day"] = 1

            BACKTEST.apply_contract_expiry_calendar = apply_calendar

            def run_trend(observations, *_args):
                captured["series"] = observations
                return {
                    "metrics": {"round_trips": 0},
                    "period_log": [],
                    "trade_log": [],
                    "round_trip_log": [],
                    "warnings": [],
                }

            BACKTEST.run_trend = run_trend
            try:
                payload, exit_code = BACKTEST.command_run(
                    Namespace(
                        strategy="tx-slow-trend",
                        version="0.2.0",
                        hypothesis_file=None,
                        data="TX",
                        config=str(fake_path),
                    )
                )
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(captured["calendar_spec"], product_spec)
        self.assertEqual(
            captured["series"][0]["trading_days_to_last_trading_day"],
            1,
        )


class MeanReversionTests(unittest.TestCase):
    def setUp(self):
        self.decision_args = {
            "entry_z": 1.5,
            "exit_z": 0.25,
            "stop_z": 3.0,
            "max_holding_days": 10,
        }

    def test_stateful_entry_and_exit_reasons(self):
        self.assertEqual(
            BACKTEST.mean_reversion_decision(
                0, 0, -1.5, True, **self.decision_args
            ),
            (1, "long_entry"),
        )
        self.assertEqual(
            BACKTEST.mean_reversion_decision(
                1, 3, 0.2, True, **self.decision_args
            ),
            (0, "mean_exit"),
        )
        self.assertEqual(
            BACKTEST.mean_reversion_decision(
                -1, 3, 3.1, True, **self.decision_args
            ),
            (0, "stop_exit"),
        )
        self.assertEqual(
            BACKTEST.mean_reversion_decision(
                1, 10, -1.0, True, **self.decision_args
            ),
            (0, "max_holding_exit"),
        )
        self.assertEqual(
            BACKTEST.mean_reversion_decision(
                -1, 2, 1.0, False, **self.decision_args
            ),
            (0, "regime_exit"),
        )
        self.assertEqual(
            BACKTEST.mean_reversion_decision(
                0, 0, -3.1, True, **self.decision_args
            ),
            (0, "stop_boundary_cash"),
        )

    def test_open_position_cannot_reverse_in_same_period(self):
        position, reason = BACKTEST.mean_reversion_decision(
            1,
            2,
            2.0,
            True,
            **self.decision_args,
        )
        self.assertEqual(position, 1)
        self.assertEqual(reason, "hold")

    def test_rolling_statistics_do_not_use_future_value(self):
        values = [100 + math.sin(index) for index in range(30)]
        original_mean = BACKTEST.moving_average(values, 20, 15)
        original_deviation = BACKTEST.rolling_standard_deviation(values, 20, 15)
        values[-1] = 9999
        self.assertEqual(original_mean, BACKTEST.moving_average(values, 20, 15))
        self.assertEqual(
            original_deviation,
            BACKTEST.rolling_standard_deviation(values, 20, 15),
        )

    def test_engine_outputs_round_trips_and_zero_forbidden_exposure(self):
        pattern = [100, 100, 100, 100, 95, 100, 100, 100, 105, 100]
        start = date(2020, 1, 1)
        series = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "contract": "202001",
                "close": float(pattern[index % len(pattern)]),
                "volume": 100,
            }
            for index in range(180)
        ]
        config = {
            "lookback": 15,
            "entry_z": 1.5,
            "exit_z": 0.25,
            "stop_z": 3.0,
            "max_holding_days": 5,
            "comparison_warmup": 15,
            "cost_points_per_side": 2,
            "point_value_twd": 200,
            "annualization_periods": 252,
            "evaluation_start_date": series[14]["date"],
            "evaluation_end_date": series[-1]["date"],
        }
        strategy = {
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Low", "Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ]
            },
            "parameter_space": {
                "lookback": [15, 20, 30],
                "entry_z": [1.25, 1.5, 2.0],
                "exit_z": [0, 0.25, 0.5],
                "stop_z": [2.5, 3.0],
                "max_holding_days": [5, 10, 15],
            },
        }
        original_tagger = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = lambda rows, _: [
            {
                "date": row["date"],
                "direction": "Sideway",
                "volatility": "Normal",
                "evidence": {},
            }
            for row in rows
        ]
        try:
            result = BACKTEST.run_mean_reversion(
                series,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original_tagger
        metrics = result["metrics"]
        self.assertGreater(metrics["long_round_trips"], 0)
        self.assertGreater(metrics["short_round_trips"], 0)
        self.assertEqual(
            metrics["round_trips"],
            metrics["long_round_trips"] + metrics["short_round_trips"],
        )
        self.assertEqual(metrics["forbidden_regime_exposure_ratio"], 0)
        self.assertEqual(metrics["uncertain_regime_exposure_ratio"], 0)
        self.assertTrue(
            all(item["holding_periods"] <= 5 for item in result["round_trip_log"])
        )
        self.assertTrue(
            all(
                abs(item["to_position"] - item["from_position"]) <= 1
                for item in result["trade_log"]
            )
        )

    def test_rejects_parameters_outside_frozen_space(self):
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.validate_parameter_space(
                {"parameter_space": {"lookback": [15, 20, 30]}},
                {"lookback": 21},
            )
        self.assertEqual(context.exception.error_code, "parameter_outside_frozen_space")

class ConfirmedReversionTests(unittest.TestCase):
    def setUp(self):
        self.transition_args = {
            "minimum_regime_days": 3,
            "arm_z": 2.0,
            "confirmation_z": 1.25,
            "exit_z": 0.25,
            "stop_z": 3.0,
            "arm_expiry_days": 5,
            "max_holding_days": 10,
        }

    def transition(
        self,
        previous_position=0,
        holding_periods=0,
        armed_direction=0,
        armed_age=0,
        z_score=0.0,
        regime_applicable=True,
        regime_streak=3,
    ):
        return BACKTEST.confirmed_reversion_transition(
            previous_position,
            holding_periods,
            armed_direction,
            armed_age,
            z_score,
            regime_applicable,
            regime_streak,
            **self.transition_args,
        )

    def test_requires_regime_persistence_before_arming(self):
        self.assertEqual(
            self.transition(z_score=-2.1, regime_streak=2),
            (0, 0, 0, "cash"),
        )
        self.assertEqual(
            self.transition(z_score=-2.1, regime_streak=3),
            (0, 1, 0, "long_armed"),
        )

    def test_arming_and_confirmation_must_span_periods(self):
        armed = self.transition(z_score=-2.1)
        self.assertEqual(armed, (0, 1, 0, "long_armed"))
        waiting = self.transition(
            armed_direction=armed[1],
            armed_age=armed[2],
            z_score=-1.5,
        )
        self.assertEqual(waiting, (0, 1, 1, "armed_wait"))
        confirmed = self.transition(
            armed_direction=waiting[1],
            armed_age=waiting[2],
            z_score=-1.0,
        )
        self.assertEqual(confirmed, (1, 0, 0, "long_confirmed_entry"))

    def test_arm_cancellation_reasons_and_priority(self):
        self.assertEqual(
            self.transition(armed_direction=1, z_score=-1.0, regime_applicable=False),
            (0, 0, 0, "regime_arm_cancel"),
        )
        self.assertEqual(
            self.transition(armed_direction=1, z_score=-3.1),
            (0, 0, 0, "stop_boundary_arm_cancel"),
        )
        self.assertEqual(
            self.transition(armed_direction=1, armed_age=5, z_score=-1.0),
            (0, 0, 0, "arm_expired"),
        )
        self.assertEqual(
            self.transition(armed_direction=1, z_score=0.0),
            (0, 0, 0, "mean_cross_arm_cancel"),
        )

    def test_exit_period_cannot_rearm_or_reverse(self):
        self.assertEqual(
            self.transition(
                previous_position=1,
                holding_periods=4,
                z_score=0.0,
            ),
            (0, 0, 0, "mean_exit"),
        )

    def test_parameter_constraint_is_enforced(self):
        BACKTEST.validate_confirmed_reversion_constraints(
            exit_z=0.25,
            confirmation_z=1.25,
            arm_z=2.0,
            stop_z=3.0,
        )
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.validate_confirmed_reversion_constraints(
                exit_z=0.25,
                confirmation_z=2.1,
                arm_z=2.0,
                stop_z=3.0,
            )
        self.assertEqual(context.exception.error_code, "parameter_constraint_failed")

    def test_candidate_must_declare_frozen_constraint(self):
        BACKTEST.validate_confirmed_reversion_declaration(
            {
                "parameter_constraints": [
                    "exit_z < confirmation_z < arm_z < stop_z"
                ]
            }
        )
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.validate_confirmed_reversion_declaration({})
        self.assertEqual(context.exception.error_code, "parameter_constraints_invalid")

    def test_engine_records_arms_confirmations_cancellations_and_round_trips(self):
        z_pattern = [
            0.0,
            0.0,
            -2.1,
            -1.5,
            -1.0,
            -0.1,
            0.0,
            2.1,
            1.5,
            1.0,
            0.1,
            -2.1,
            -3.1,
            0.0,
        ]
        z_scores = (z_pattern * 12) + [0.0]
        start = date(2020, 1, 1)
        series = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "contract": "202001",
                "close": 100.0 + z_score,
                "volume": 100,
            }
            for index, z_score in enumerate(z_scores)
        ]
        config = {
            "lookback": 2,
            "minimum_regime_days": 2,
            "arm_z": 2.0,
            "confirmation_z": 1.25,
            "exit_z": 0.25,
            "stop_z": 3.0,
            "arm_expiry_days": 3,
            "max_holding_days": 5,
            "comparison_warmup": 2,
            "cost_points_per_side": 0,
            "point_value_twd": 200,
            "annualization_periods": 252,
            "evaluation_start_date": series[1]["date"],
            "evaluation_end_date": series[-1]["date"],
        }
        strategy = {
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Low", "Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ]
            },
            "parameter_space": {
                "lookback": [2],
                "minimum_regime_days": [2],
                "arm_z": [2.0],
                "confirmation_z": [1.25],
                "exit_z": [0.25],
                "stop_z": [3.0],
                "arm_expiry_days": [3],
                "max_holding_days": [5],
            },
            "parameter_constraints": [
                "exit_z < confirmation_z < arm_z < stop_z",
                "armed state 必須至少跨一個期間才可確認進場",
            ],
            "data_reuse_policy": {"historical_data_through": "2019-12-31"},
        }
        original_tagger = BACKTEST.tag_regimes
        original_mean = BACKTEST.moving_average
        original_deviation = BACKTEST.rolling_standard_deviation
        BACKTEST.tag_regimes = lambda rows, _: [
            {
                "date": row["date"],
                "direction": "Sideway",
                "volatility": "Normal",
                "evidence": {},
            }
            for row in rows
        ]
        BACKTEST.moving_average = lambda _values, _index, _window: 100.0
        BACKTEST.rolling_standard_deviation = (
            lambda _values, _index, _window: 1.0
        )
        try:
            result = BACKTEST.run_confirmed_reversion(
                series,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original_tagger
            BACKTEST.moving_average = original_mean
            BACKTEST.rolling_standard_deviation = original_deviation
        metrics = result["metrics"]
        self.assertGreater(metrics["long_arms"], 0)
        self.assertGreater(metrics["short_arms"], 0)
        self.assertGreater(metrics["long_round_trips"], 0)
        self.assertGreater(metrics["short_round_trips"], 0)
        self.assertEqual(metrics["confirmed_entries"], metrics["round_trips"])
        self.assertGreater(metrics["confirmation_rate"], 0)
        self.assertLess(metrics["confirmation_rate"], 1)
        self.assertGreater(
            result["arm_cancellation_counts"]["stop_boundary_arm_cancel"],
            0,
        )
        self.assertEqual(metrics["forbidden_regime_exposure_ratio"], 0)
        self.assertEqual(metrics["uncertain_regime_exposure_ratio"], 0)
        events = [item["event"] for item in result["state_log"]]
        self.assertIn("long_armed", events)
        self.assertIn("long_confirmed_entry", events)
        self.assertIn("short_armed", events)
        self.assertIn("short_confirmed_entry", events)
        self.assertIn("stop_boundary_arm_cancel", events)
        self.assertIsNotNone(result["data_reuse_evidence"])
        self.assertTrue(any("完全未見資料" in item for item in result["warnings"]))
        self.assertTrue(
            all(
                not (item["to_position"] and item["to_armed_direction"])
                for item in result["state_log"]
            )
        )


class HighVolatilityBreakoutTests(unittest.TestCase):
    def setUp(self):
        self.strategy = {
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bull",
                        "volatility": ["High"],
                        "allowed_positions": ["long"],
                    },
                    {
                        "direction": "Bear",
                        "volatility": ["High"],
                        "allowed_positions": ["short"],
                    },
                ]
            },
            "parameter_space": {
                "entry_lookback": [3],
                "exit_lookback": [1],
                "atr_lookback": [2],
                "atr_stop_multiple": [2.0],
                "max_holding_days": [5],
            },
            "parameter_constraints": [
                "exit_lookback < entry_lookback",
                "ATR 與 Donchian 通道不得包含訊號日之後的資料",
                "多單只允許 Bull × High，空單只允許 Bear × High",
            ],
            "data_reuse_policy": {"historical_data_through": "2019-12-31"},
        }

    def test_front_series_preserves_real_ohlc(self):
        rows = [
            {
                "date": "2020-01-02",
                "contract_date": "202001",
                "trading_session": "position",
                "open": 100,
                "max": 112,
                "min": 97,
                "close": 108,
                "volume": 200,
            },
            {
                "date": "2020-01-02",
                "contract_date": "202002",
                "trading_session": "position",
                "open": 101,
                "max": 109,
                "min": 99,
                "close": 106,
                "volume": 100,
            },
        ]
        series = BACKTEST.front_series(rows, "day")
        self.assertEqual(len(series), 1)
        self.assertEqual(series[0]["contract"], "202001")
        self.assertEqual(
            (
                series[0]["open"],
                series[0]["high"],
                series[0]["low"],
                series[0]["close"],
            ),
            (100.0, 112.0, 97.0, 108.0),
        )

    def test_donchian_channel_excludes_signal_and_future_days(self):
        series = [
            {"high": 10.0 + index, "low": 5.0 + index}
            for index in range(7)
        ]
        original = BACKTEST.trailing_channel(series, 4, 3)
        series[4]["high"] = 999.0
        series[4]["low"] = -999.0
        series[6]["high"] = 2000.0
        self.assertEqual(original, BACKTEST.trailing_channel(series, 4, 3))
        self.assertEqual(original, (13.0, 6.0))

    def test_atr_does_not_use_future_observation(self):
        series = [
            {
                "close": 100.0 + index,
                "high": 102.0 + index,
                "low": 98.0 + index,
            }
            for index in range(8)
        ]
        original = BACKTEST.average_true_range(series, 5, 3)
        series[7]["high"] = 9999.0
        series[7]["low"] = -9999.0
        self.assertEqual(original, BACKTEST.average_true_range(series, 5, 3))

    def test_state_machine_respects_entry_direction_and_exit_priority(self):
        long_entry = BACKTEST.breakout_transition(
            0,
            0,
            110,
            105,
            90,
            104,
            95,
            3,
            1,
            None,
            atr_stop_multiple=2.0,
            max_holding_days=5,
        )
        self.assertEqual(long_entry, (1, 110, "long_breakout_entry"))
        long_exit = BACKTEST.breakout_transition(
            1,
            2,
            99,
            120,
            80,
            115,
            100,
            3,
            -1,
            112,
            atr_stop_multiple=2.0,
            max_holding_days=5,
        )
        self.assertEqual(long_exit, (0, None, "exit_channel"))
        short_entry = BACKTEST.breakout_transition(
            0,
            0,
            85,
            110,
            90,
            105,
            95,
            3,
            -1,
            None,
            atr_stop_multiple=2.0,
            max_holding_days=5,
        )
        self.assertEqual(short_entry, (-1, 85, "short_breakout_entry"))
        conflict = BACKTEST.breakout_transition(
            0,
            0,
            110,
            105,
            90,
            104,
            95,
            3,
            -1,
            None,
            atr_stop_multiple=2.0,
            max_holding_days=5,
        )
        self.assertEqual(conflict, (0, None, "cash"))

    def test_engine_records_long_short_round_trips_and_zero_forbidden_exposure(self):
        start = date(2020, 1, 1)
        closes = [
            100,
            100,
            100,
            110,
            112,
            107,
            105,
            100,
            90,
            88,
            93,
            95,
            100,
            100,
            100,
            100,
        ]
        series = [
            {
                "date": (start + timedelta(days=index)).isoformat(),
                "contract": "202001",
                "open": float(close),
                "high": float(close + 2),
                "low": float(close - 2),
                "close": float(close),
                "volume": 100,
            }
            for index, close in enumerate(closes)
        ]
        config = {
            "entry_lookback": 3,
            "exit_lookback": 1,
            "atr_lookback": 2,
            "atr_stop_multiple": 2.0,
            "max_holding_days": 5,
            "comparison_warmup": 4,
            "cost_points_per_side": 0,
            "point_value_twd": 200,
            "annualization_periods": 252,
            "evaluation_start_date": series[3]["date"],
            "evaluation_end_date": series[-1]["date"],
        }
        original_tagger = BACKTEST.tag_regimes
        original_channel = BACKTEST.trailing_channel
        original_atr = BACKTEST.average_true_range

        def fake_tags(rows, _):
            result = []
            for index, row in enumerate(rows):
                if 3 <= index <= 6:
                    direction, volatility = "Bull", "High"
                elif 8 <= index <= 11:
                    direction, volatility = "Bear", "High"
                else:
                    direction, volatility = "Sideway", "Normal"
                result.append(
                    {
                        "date": row["date"],
                        "direction": direction,
                        "volatility": volatility,
                        "evidence": {},
                    }
                )
            return result

        def fake_channel(_rows, index, window):
            if window == 3:
                if index == 3:
                    return 105.0, 90.0
                if index == 8:
                    return 110.0, 95.0
                return 200.0, 0.0
            if index == 5:
                return 120.0, 108.0
            if index == 10:
                return 92.0, 80.0
            return 200.0, 0.0

        BACKTEST.tag_regimes = fake_tags
        BACKTEST.trailing_channel = fake_channel
        BACKTEST.average_true_range = lambda _rows, _index, _window: 2.0
        try:
            result = BACKTEST.run_high_volatility_breakout(
                series,
                config,
                self.strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original_tagger
            BACKTEST.trailing_channel = original_channel
            BACKTEST.average_true_range = original_atr
        metrics = result["metrics"]
        self.assertEqual(metrics["long_round_trips"], 1)
        self.assertEqual(metrics["short_round_trips"], 1)
        self.assertEqual(metrics["round_trips"], 2)
        self.assertEqual(metrics["forbidden_regime_exposure_ratio"], 0)
        self.assertEqual(metrics["uncertain_regime_exposure_ratio"], 0)
        self.assertEqual(result["exit_reason_counts"]["exit_channel"], 2)
        self.assertFalse(result["ohlc_evidence"]["entry_channel_includes_signal_day"])
        self.assertTrue(
            all(
                abs(item["to_position"] - item["from_position"]) <= 1
                for item in result["trade_log"]
            )
        )

    def test_rejects_missing_ohlc(self):
        series = [
            {
                "date": (date(2020, 1, 1) + timedelta(days=index)).isoformat(),
                "contract": "202001",
                "open": 100.0,
                "high": None,
                "low": 99.0,
                "close": 100.0,
                "volume": 100,
            }
            for index in range(10)
        ]
        config = {
            "entry_lookback": 3,
            "exit_lookback": 1,
            "atr_lookback": 2,
            "atr_stop_multiple": 2.0,
            "max_holding_days": 5,
            "comparison_warmup": 4,
            "cost_points_per_side": 0,
            "point_value_twd": 200,
            "annualization_periods": 252,
        }
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.run_high_volatility_breakout(
                series,
                config,
                self.strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        self.assertEqual(context.exception.error_code, "ohlc_data_missing")


class DayFlatFeatureResearchTests(unittest.TestCase):
    def make_curve(self):
        rows = []
        closes = [101, 99, 103, 97, 105, 95, 104, 96]
        volumes = [100, 100, 100, 100, 100, 200, 80, 220]
        for index, (close, volume) in enumerate(zip(closes, volumes)):
            day = date(2020, 1, 2) + timedelta(days=index)
            rows.append(
                {
                    "date": day.isoformat(),
                    "complete": True,
                    "near_contract": "202002",
                    "near_settlement": float(close),
                    "near_volume": float(volume),
                    "near_open_interest": 1000.0,
                    "operational_contract_identity_verified": False,
                    "open_by_contract": {"202002": 100.0},
                    "high_by_contract": {"202002": float(max(106, close))},
                    "low_by_contract": {"202002": float(min(94, close))},
                    "close_by_contract": {"202002": float(close)},
                    "verified_last_trading_day": "2020-02-19",
                    "trading_days_to_last_trading_day": 20,
                }
            )
        return rows

    def build(self, curve, family="prior_return"):
        return BACKTEST.build_feature_observations(
            curve,
            signal_family=family,
            reference_observations=4,
            minimum_reference_observations=3,
            entry_percentile=0.75,
            volume_lookback=3,
            minimum_volume_ratio=1.5,
            minimum_expiry_days=1,
        )

    def test_feature_history_excludes_current_and_future_observations(self):
        curve = self.make_curve()
        first = self.build(curve[:6])
        extended = self.build(curve)
        self.assertEqual(first, extended[:6])
        self.assertEqual(first[3]["reference_count"], 3)
        self.assertAlmostEqual(first[3]["entry_boundary"], 0.02)

    def test_feature_families_and_fixed_direction_mapping(self):
        curve = self.make_curve()
        close_location = self.build(curve, "close_location")
        volume_confirmed = self.build(curve, "volume_confirmed_return")
        self.assertGreater(close_location[0]["signed_feature"], 0)
        self.assertFalse(volume_confirmed[4]["volume_filter_passed"])
        self.assertTrue(volume_confirmed[5]["volume_filter_passed"])
        self.assertEqual(BACKTEST.position_for_signal(0.1, "continuation"), 1)
        self.assertEqual(BACKTEST.position_for_signal(0.1, "reversal"), -1)

    def test_run_forces_cash_on_contract_change_and_flattens_every_day(self):
        curve = self.make_curve()
        curve[6]["near_contract"] = "202003"
        curve[6]["open_by_contract"] = {"202003": 100.0}
        curve[6]["high_by_contract"] = {"202003": 106.0}
        curve[6]["low_by_contract"] = {"202003": 94.0}
        curve[6]["close_by_contract"] = {"202003": 104.0}
        regime = [
            {"date": item["date"], "close": item["near_settlement"]}
            for item in curve
        ]
        strategy = {
            "strategy_role": "regime_specialist",
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {
                    "direction": ["uncertain"],
                    "volatility": ["uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
            },
            "parameters": {
                "minimum_reference_observations": 3,
                "signal_family": "prior_return",
                "signal_direction": "continuation",
            },
            "parameter_space": {
                "reference_observations": [4],
                "entry_percentile": [0.75],
                "volume_lookback": [3],
                "minimum_volume_ratio": [1.5],
                "minimum_trading_days_to_expiry": [1],
            },
            "parameter_constraints": sorted(BACKTEST.DAY_FLAT_FEATURE_CONSTRAINTS),
            "data_reuse_policy": {"role": "exploratory_only"},
        }
        config = {
            "signal_family": "prior_return",
            "signal_direction": "continuation",
            "reference_observations": 4,
            "entry_percentile": 0.75,
            "volume_lookback": 3,
            "minimum_volume_ratio": 1.5,
            "minimum_trading_days_to_expiry": 1,
            "comparison_warmup": 4,
            "cost_points_per_side": 2,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = lambda rows, spec: [
            {"date": item["date"], "direction": "Sideway", "volatility": "Normal"}
            for item in rows
        ]
        try:
            result = BACKTEST.run_day_flat_feature_intraday(
                curve,
                regime,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
                {"product_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertGreater(
            result["metrics"]["execution_contract_change_cash_observations"],
            0,
        )
        self.assertTrue(
            all(item["end_of_day_position"] == 0 for item in result["period_log"])
        )
        self.assertEqual(
            result["intraday_integrity_evidence"]["overnight_exposure_observations"],
            0,
        )

    def test_run_honors_predeclared_long_only_exposure_and_flattens_every_day(self):
        curve = self.make_curve()
        curve[4]["near_volume"] = 200.0
        regime = [
            {"date": item["date"], "close": item["near_settlement"]}
            for item in curve
        ]
        strategy = {
            "strategy_role": "regime_specialist",
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Normal"],
                        "allowed_positions": ["long"],
                    }
                ],
                "prohibited": {
                    "direction": ["uncertain"],
                    "volatility": ["uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
            },
            "parameters": {
                "minimum_reference_observations": 3,
                "signal_family": "volume_confirmed_return",
                "signal_direction": "continuation",
            },
            "parameter_space": {
                "reference_observations": [4],
                "entry_percentile": [0.75],
                "volume_lookback": [3],
                "minimum_volume_ratio": [1.5],
                "minimum_trading_days_to_expiry": [1],
            },
            "parameter_constraints": sorted(BACKTEST.DAY_FLAT_FEATURE_CONSTRAINTS),
            "data_reuse_policy": {"role": "exploratory_only"},
        }
        config = {
            "signal_family": "volume_confirmed_return",
            "signal_direction": "continuation",
            "reference_observations": 4,
            "entry_percentile": 0.75,
            "volume_lookback": 3,
            "minimum_volume_ratio": 1.5,
            "minimum_trading_days_to_expiry": 1,
            "comparison_warmup": 4,
            "cost_points_per_side": 2,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = lambda rows, spec: [
            {"date": item["date"], "direction": "Sideway", "volatility": "Normal"}
            for item in rows
        ]
        try:
            result = BACKTEST.run_day_flat_feature_intraday(
                curve,
                regime,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
                {"product_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertGreater(result["metrics"]["long_round_trips"], 0)
        self.assertEqual(result["metrics"]["short_round_trips"], 0)
        self.assertGreater(
            result["metrics"]["direction_filter_cash_observations"],
            0,
        )
        self.assertTrue(
            all(item["position"] in (0, 1) for item in result["period_log"])
        )
        self.assertTrue(
            all(item["end_of_day_position"] == 0 for item in result["period_log"])
        )


class TermStructureCarryTests(unittest.TestCase):
    def setUp(self):
        allowed = ["long_calendar_spread", "short_calendar_spread"]
        self.strategy = {
            "strategy_role": "return_seeking",
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": direction,
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_positions": allowed,
                    }
                    for direction in ("Bull", "Bear", "Sideway")
                ]
            },
            "parameters": {
                "minimum_reference_observations": 3,
                "maximum_next_to_near_volume_ratio": 1.0,
            },
            "parameter_space": {
                "reference_observations": [5],
                "lower_entry_percentile": [0.1],
                "upper_entry_percentile": [0.9],
                "lower_exit_percentile": [0.3],
                "upper_exit_percentile": [0.7],
                "minimum_next_to_near_volume_ratio": [0.01],
                "max_holding_days": [10],
            },
            "parameter_constraints": [
                "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
                "lower_entry_percentile + upper_entry_percentile = 1",
                "lower_exit_percentile + upper_exit_percentile = 1",
                "minimum_reference_observations <= reference_observations",
                "所有滾動分位只使用訊號日前合格觀察",
                "每個 Calendar Spread 固定一比一兩腿，不建立單邊裸露部位",
            ],
            "data_reuse_policy": {"historical_data_through": "2019-12-31"},
        }
        self.config = {
            "reference_observations": 5,
            "lower_entry_percentile": 0.1,
            "upper_entry_percentile": 0.9,
            "lower_exit_percentile": 0.3,
            "upper_exit_percentile": 0.7,
            "minimum_next_to_near_volume_ratio": 0.01,
            "max_holding_days": 10,
            "comparison_warmup": 4,
            "cost_points_per_side": 2,
            "annualization_periods": 252,
            "point_value_twd": 200,
        }

    def make_curve_series(self):
        start = date(2020, 1, 1)
        slopes = [-0.01, -0.005, 0.0, 0.005, 0.0, -0.02, 0.0, 0.02, 0.0, 0.0]
        result = []
        for index, slope in enumerate(slopes):
            near = 1000.0
            next_price = near * (1 + slope)
            result.append(
                {
                    "date": (start + timedelta(days=index)).isoformat(),
                    "complete": True,
                    "incomplete_reason": None,
                    "pair": ("202001", "202002"),
                    "near_contract": "202001",
                    "next_contract": "202002",
                    "near_settlement": near,
                    "next_settlement": next_price,
                    "near_volume": 1000.0,
                    "next_volume": 100.0,
                    "near_open_interest": 5000.0,
                    "next_open_interest": 1000.0,
                    "volume_ratio": 0.1,
                    "monthly_slope": slope,
                    "settlement_by_contract": {
                        "202001": near,
                        "202002": next_price,
                    },
                }
            )
        return result

    def make_regime_series(self, curve_series):
        return [
            {
                "date": item["date"],
                "contract": "202001",
                "close": 1000.0 + index,
                "volume": 1000,
            }
            for index, item in enumerate(curve_series)
        ]

    def make_directional_strategy(self):
        strategy = json.loads(json.dumps(self.strategy))
        strategy["strategy_id"] = "tx-directional-carry"
        for rule in strategy["regime_eligibility"]["applicable"]:
            rule["allowed_positions"] = ["long", "short"]
        strategy["parameter_constraints"].remove(
            "每個 Calendar Spread 固定一比一兩腿，不建立單邊裸露部位"
        )
        strategy["parameter_constraints"].append(
            "每日只能持有單一明確 near 契約，不以主力契約替換持有契約"
        )
        return strategy

    def constant_tags(self, rows, _spec):
        return [
            {
                "date": row["date"],
                "direction": "Sideway",
                "volatility": "Normal",
                "evidence": {},
            }
            for row in rows
        ]

    def test_term_structure_series_excludes_spread_and_uses_adjacent_settlements(self):
        rows = [
            {
                "date": "2020-01-10",
                "contract_date": contract,
                "trading_session": "position",
                "close": price,
                "settlement_price": price,
                "volume": volume,
                "open_interest": 1000,
            }
            for contract, price, volume in (
                ("202001", 1000, 5000),
                ("202002", 1010, 500),
                ("202001/202002", 10, 10000),
            )
        ]

        series = BACKTEST.term_structure_series(rows, "day")

        self.assertEqual(len(series), 1)
        self.assertTrue(series[0]["complete"])
        self.assertEqual(series[0]["pair"], ("202001", "202002"))
        self.assertAlmostEqual(series[0]["monthly_slope"], 0.01)

    def test_transition_forces_cash_when_contract_pair_changes(self):
        result = BACKTEST.term_structure_transition(
            1,
            2,
            slope=-0.01,
            lower_entry_boundary=-0.02,
            upper_entry_boundary=0.02,
            lower_exit_boundary=-0.005,
            upper_exit_boundary=0.005,
            curve_eligible=True,
            regime_applicable=True,
            pair_changed=True,
            max_holding_days=10,
        )
        cooldown = BACKTEST.term_structure_transition(
            0,
            0,
            slope=-0.03,
            lower_entry_boundary=-0.02,
            upper_entry_boundary=0.02,
            lower_exit_boundary=-0.005,
            upper_exit_boundary=0.005,
            curve_eligible=True,
            regime_applicable=True,
            pair_changed=True,
            max_holding_days=10,
        )
        self.assertEqual(result, (0, "contract_pair_change_exit"))
        self.assertEqual(cooldown, (0, "contract_pair_change_cash"))

    def test_product_spec_loader_verifies_declared_id_and_version(self):
        original_root = BACKTEST.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec_path = root / "rules" / "tx.json"
            spec_path.parent.mkdir(parents=True)
            spec_path.write_text(
                json.dumps(
                    {
                        "product_spec_id": "taifex-tx-monthly-contract",
                        "version": "1.0.0",
                        "product": "TX",
                    }
                ),
                encoding="utf-8",
            )
            BACKTEST.ROOT = root
            try:
                value, loaded_path, digest = BACKTEST.load_product_spec(
                    {
                        "product_spec": {
                            "id": "taifex-tx-monthly-contract",
                            "version": "1.0.0",
                            "path": "rules/tx.json",
                        }
                    }
                )
                self.assertEqual(value["product"], "TX")
                self.assertEqual(loaded_path, spec_path)
                self.assertEqual(digest, BACKTEST.file_hash(spec_path))
                with self.assertRaises(BACKTEST.CliError) as context:
                    BACKTEST.load_product_spec(
                        {
                            "product_spec": {
                                "id": "wrong-id",
                                "version": "1.0.0",
                                "path": "rules/tx.json",
                            }
                        }
                    )
                self.assertEqual(context.exception.error_code, "product_spec_mismatch")
            finally:
                BACKTEST.ROOT = original_root

    def test_contract_calendar_uses_nominal_and_next_trading_day_adjustment(self):
        series = [
            {"date": value, "near_contract": contract}
            for value, contract in (
                ("2012-02-14", "201202"),
                ("2012-02-15", "201202"),
                ("2012-06-19", "201206"),
                ("2012-06-21", "201206"),
            )
        ]
        spec = {
            "product_spec_id": "taifex-tx-monthly-contract",
            "version": "1.0.0",
            "product": "TX",
        }

        BACKTEST.apply_contract_expiry_calendar(series, spec)

        self.assertEqual(series[0]["verified_last_trading_day"], "2012-02-15")
        self.assertEqual(series[0]["trading_days_to_last_trading_day"], 1)
        self.assertEqual(series[2]["nominal_last_trading_day"], "2012-06-20")
        self.assertEqual(series[2]["verified_last_trading_day"], "2012-06-21")
        self.assertEqual(
            series[2]["expiry_calendar_status"],
            "adjusted_to_next_local_trading_day",
        )

    def test_tmf_contract_calendar_uses_same_official_expiry_rule(self):
        series = [
            {"date": value, "near_contract": "202608"}
            for value in ("2026-08-18", "2026-08-19")
        ]
        spec = {
            "product_spec_id": "taifex-tmf-monthly-contract",
            "version": "1.0.0",
            "product": "TMF",
        }

        BACKTEST.apply_contract_expiry_calendar(series, spec)

        self.assertEqual(series[0]["verified_last_trading_day"], "2026-08-19")
        self.assertEqual(series[0]["trading_days_to_last_trading_day"], 1)

    def test_schema_v4_alias_uses_directional_carry_constraints(self):
        strategy = {
            "strategy_id": "tmf-directional-carry",
            "engine_id": "tx-directional-carry",
            "strategy_role": "return_seeking",
            "parameter_constraints": [
                "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
                "lower_entry_percentile + upper_entry_percentile = 1",
                "lower_exit_percentile + upper_exit_percentile = 1",
                "所有滾動分位只使用訊號日前合格觀察",
                "每日只能持有單一明確 near 契約，不以主力契約替換持有契約",
                "minimum_trading_days_to_expiry >= 1",
            ],
            "product_spec": {"id": "taifex-tmf-monthly-contract"},
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": direction,
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_positions": ["long", "short"],
                    }
                    for direction in ("Bull", "Bear", "Sideway")
                ]
            },
        }

        BACKTEST.validate_term_structure_declaration(strategy)

    def test_directional_regime_specialist_accepts_subset_and_filters_other_regimes(self):
        strategy = {
            "strategy_id": "tx-directional-carry",
            "engine_id": "tx-directional-carry",
            "strategy_role": "regime_specialist",
            "parameter_constraints": [
                "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
                "lower_entry_percentile + upper_entry_percentile = 1",
                "lower_exit_percentile + upper_exit_percentile = 1",
                "所有滾動分位只使用訊號日前合格觀察",
                "每日只能持有單一明確 near 契約，不以主力契約替換持有契約",
            ],
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bull",
                        "volatility": ["Normal", "High"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {
                    "direction": ["uncertain"],
                    "volatility": ["Low", "uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
            },
        }
        BACKTEST.validate_term_structure_declaration(strategy)
        self.assertTrue(
            BACKTEST.term_structure_regime_applicable(
                {"direction": "Bull", "volatility": "High"},
                strategy["regime_eligibility"],
                directional=True,
            )
        )
        self.assertFalse(
            BACKTEST.term_structure_regime_applicable(
                {"direction": "Sideway", "volatility": "Low"},
                strategy["regime_eligibility"],
                directional=True,
            )
        )

    def test_calendar_spread_regime_specialist_accepts_subset_and_filters_other_regimes(self):
        strategy = json.loads(json.dumps(self.strategy))
        strategy["strategy_role"] = "regime_specialist"
        strategy["regime_eligibility"] = {
            "applicable": [
                {
                    "direction": "Sideway",
                    "volatility": ["Low", "Normal"],
                    "allowed_positions": [
                        "long_calendar_spread",
                        "short_calendar_spread",
                    ],
                }
            ],
            "prohibited": {
                "direction": ["Bull", "Bear", "uncertain"],
                "volatility": ["High", "uncertain"],
            },
            "signal_conflict_result": "cash",
            "no_matching_regime_result": "cash",
        }

        BACKTEST.validate_term_structure_declaration(strategy)

        self.assertTrue(
            BACKTEST.term_structure_regime_applicable(
                {"direction": "Sideway", "volatility": "Normal"},
                strategy["regime_eligibility"],
            )
        )
        self.assertFalse(
            BACKTEST.term_structure_regime_applicable(
                {"direction": "Bull", "volatility": "Normal"},
                strategy["regime_eligibility"],
            )
        )

    def test_calendar_spread_regime_specialist_run_has_zero_forbidden_exposure(self):
        curves = self.make_curve_series()
        regimes = self.make_regime_series(curves)
        strategy = json.loads(json.dumps(self.strategy))
        strategy["strategy_role"] = "regime_specialist"
        strategy["regime_eligibility"] = {
            "applicable": [
                {
                    "direction": "Sideway",
                    "volatility": ["Low", "Normal"],
                    "allowed_positions": [
                        "long_calendar_spread",
                        "short_calendar_spread",
                    ],
                }
            ],
            "prohibited": {
                "direction": ["Bull", "Bear", "uncertain"],
                "volatility": ["High", "uncertain"],
            },
            "signal_conflict_result": "cash",
            "no_matching_regime_result": "cash",
        }

        def specialist_tags(rows, _spec):
            return [
                {
                    "date": row["date"],
                    "direction": "Sideway" if index in (5, 6) else "Bull",
                    "volatility": "Normal",
                    "evidence": {},
                }
                for index, row in enumerate(rows)
            ]

        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = specialist_tags
        try:
            result = BACKTEST.run_term_structure_carry(
                curves,
                regimes,
                self.config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original

        self.assertGreater(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["forbidden_regime_exposure_ratio"], 0)
        self.assertTrue(
            all(
                item["regime_direction"] == "Sideway"
                for item in result["state_log"]
                if item["to_position"] != 0
            )
        )

    def test_directional_regime_specialist_rejects_hedge_role(self):
        strategy = self.make_directional_strategy()
        strategy["strategy_role"] = "hedge"
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.validate_term_structure_declaration(strategy)
        self.assertEqual(context.exception.error_code, "strategy_role_invalid")

    def make_prior_day_intraday_strategy(self):
        return {
            "strategy_id": "tmf-prior-day-carry-intraday",
            "engine_id": "tx-prior-day-carry-intraday",
            "strategy_role": "regime_specialist",
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {
                    "direction": ["uncertain"],
                    "volatility": ["uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
            },
            "parameters": {
                "minimum_reference_observations": 3,
                "maximum_next_to_near_volume_ratio": 1.0,
            },
            "parameter_space": {
                "reference_observations": [5],
                "lower_entry_percentile": [0.1],
                "upper_entry_percentile": [0.9],
                "minimum_next_to_near_volume_ratio": [0.01],
                "minimum_trading_days_to_expiry": [1],
            },
            "parameter_constraints": [
                "lower_entry_percentile < upper_entry_percentile",
                "lower_entry_percentile + upper_entry_percentile = 1",
                "minimum_reference_observations <= reference_observations",
                "minimum_trading_days_to_expiry >= 1",
                "所有滾動分位只使用訊號日前合格觀察",
                "每筆部位只存在於下一個完整日盤，日盤收盤後部位必須為零",
                "日內損益只使用訊號日明確 near 契約在執行日的 open 與 close",
            ],
            "data_reuse_policy": {"role": "exploratory_only"},
        }

    def make_prior_day_intraday_curve(self):
        series = self.make_curve_series()
        for index, item in enumerate(series):
            item["open_by_contract"] = {"202001": 1000.0}
            item["close_by_contract"] = {"202001": 1005.0 if index % 2 else 995.0}
            item["verified_last_trading_day"] = "2020-02-20"
            item["trading_days_to_last_trading_day"] = 20
        return series

    def test_prior_day_intraday_forces_zero_position_after_every_session(self):
        curve = self.make_prior_day_intraday_curve()
        regime = self.make_regime_series(curve)
        config = {
            "reference_observations": 5,
            "lower_entry_percentile": 0.1,
            "upper_entry_percentile": 0.9,
            "minimum_next_to_near_volume_ratio": 0.01,
            "minimum_trading_days_to_expiry": 1,
            "comparison_warmup": 4,
            "cost_points_per_side": 2,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_prior_day_carry_intraday(
                curve,
                regime,
                config,
                self.make_prior_day_intraday_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertGreater(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertTrue(
            all(item["end_of_day_position"] == 0 for item in result["period_log"])
        )
        self.assertEqual(
            result["intraday_integrity_evidence"]["position_after_day_close"],
            0,
        )

    def test_prior_day_intraday_fails_when_active_contract_open_is_missing(self):
        curve = self.make_prior_day_intraday_curve()
        for item in curve:
            item["open_by_contract"] = {}
        regime = self.make_regime_series(curve)
        config = {
            "reference_observations": 5,
            "lower_entry_percentile": 0.1,
            "upper_entry_percentile": 0.9,
            "minimum_next_to_near_volume_ratio": 0.01,
            "minimum_trading_days_to_expiry": 1,
            "comparison_warmup": 4,
            "cost_points_per_side": 2,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.run_prior_day_carry_intraday(
                    curve,
                    regime,
                    config,
                    self.make_prior_day_intraday_strategy(),
                    {"regime_spec_id": "test", "version": "1"},
                    {
                        "product_spec_id": "taifex-tmf-monthly-contract",
                        "version": "1.0.0",
                    },
                )
            self.assertEqual(
                context.exception.error_code,
                "intraday_contract_price_missing",
            )
        finally:
            BACKTEST.tag_regimes = original

    def make_price_shock_strategy(self):
        return {
            "strategy_id": "tmf-price-shock-intraday-reversal",
            "engine_id": "tx-prior-day-price-shock-intraday-reversal",
            "strategy_role": "regime_specialist",
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {
                    "direction": ["uncertain"],
                    "volatility": ["uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
            },
            "parameters": {"minimum_reference_observations": 3},
            "parameter_space": {
                "reference_observations": [5],
                "shock_percentile": [0.8],
                "atr_lookback": [3],
                "minimum_true_range_atr_ratio": [0.5],
                "minimum_trading_days_to_expiry": [1],
            },
            "parameter_constraints": [
                "0 < shock_percentile < 1",
                "minimum_reference_observations <= reference_observations",
                "atr_lookback >= 2",
                "minimum_true_range_atr_ratio > 0",
                "minimum_trading_days_to_expiry >= 1",
                "衝擊分位與ATR只使用訊號日前合格觀察",
                "正報酬衝擊映射次日日盤空單，負報酬衝擊映射次日日盤多單",
                "執行日契約改變或到期不安全時維持現金",
                "每筆部位只存在於下一個完整日盤，日盤收盤後部位必須為零",
                "日內損益只使用訊號日明確 near 契約在執行日的 open 與 close",
            ],
            "data_reuse_policy": {"role": "prospective_required"},
        }

    def make_price_shock_curve(self):
        curve = self.make_curve_series()
        returns = [
            0.001,
            -0.001,
            0.002,
            -0.002,
            0.001,
            0.050,
            -0.060,
            0.001,
            0.055,
            -0.050,
        ]
        for index, item in enumerate(curve):
            open_price = 1000.0
            close_price = open_price * (1 + returns[index])
            item["open_by_contract"] = {"202001": open_price}
            item["high_by_contract"] = {
                "202001": max(open_price, close_price) + 2
            }
            item["low_by_contract"] = {
                "202001": min(open_price, close_price) - 2
            }
            item["close_by_contract"] = {"202001": close_price}
            item["verified_last_trading_day"] = "2020-02-20"
            item["trading_days_to_last_trading_day"] = 20
        return curve

    def make_price_shock_night_strategy(self):
        strategy = self.make_price_shock_strategy()
        strategy["strategy_id"] = "tmf-day-price-shock-night-reversal"
        strategy["engine_id"] = "tx-day-price-shock-night-reversal"
        strategy["parameter_constraints"] = [
            "0 < shock_percentile < 1",
            "minimum_reference_observations <= reference_observations",
            "atr_lookback >= 2",
            "minimum_true_range_atr_ratio > 0",
            "minimum_trading_days_to_expiry >= 1",
            "衝擊分位與ATR只使用訊號日前合格觀察",
            "正報酬衝擊映射同一交易日夜盤空單，負報酬衝擊映射同一交易日夜盤多單",
            "日盤與夜盤明確near契約不同或到期不安全時維持現金",
            "每筆部位只存在於同一交易日夜盤，次日05:00夜盤收盤後部位必須為零",
            "夜盤損益只使用訊號日明確 near 契約在同一交易日夜盤的 open 與 close",
        ]
        return strategy

    def make_price_shock_cross_session_strategy(self):
        strategy = self.make_price_shock_strategy()
        strategy["strategy_id"] = "tmf-day-price-shock-cross-session-reversal"
        strategy["engine_id"] = "tx-day-price-shock-cross-session-reversal"
        strategy["parameter_space"]["protective_stop_points"] = [300]
        strategy["parameter_constraints"] = [
            "0 < shock_percentile < 1",
            "minimum_reference_observations <= reference_observations",
            "atr_lookback >= 2",
            "minimum_true_range_atr_ratio > 0",
            "minimum_trading_days_to_expiry >= 1",
            "protective_stop_points > 0",
            "衝擊分位與ATR只使用訊號日前合格觀察",
            "正報酬衝擊映射同一交易日夜盤空單，負報酬衝擊映射同一交易日夜盤多單",
            "訊號日夜盤與下一完整日盤必須使用同一明確near契約",
            "下一日曆日不是交易日、契約改變或到期不安全時維持現金",
            "05:00至08:45停損不可執行，跳空穿越停損時以下一日盤open保守成交",
            "每筆部位自夜盤15:00持有，最晚於下一完整日盤13:45歸零",
            "損益分列夜盤、閉市跳空與下一日盤，且不得替換或補值持有契約",
        ]
        return strategy

    def price_shock_config(self):
        return {
            "reference_observations": 5,
            "shock_percentile": 0.8,
            "atr_lookback": 3,
            "minimum_true_range_atr_ratio": 0.5,
            "minimum_trading_days_to_expiry": 1,
            "comparison_warmup": 4,
            "cost_points_per_side": 2,
            "annualization_periods": 252,
            "point_value_twd": 10,
        }

    def price_shock_cross_session_config(self):
        config = self.price_shock_config()
        config["protective_stop_points"] = 300
        return config

    def make_price_shock_night_curve(self, day_curve):
        night_curve = json.loads(json.dumps(day_curve))
        for index, item in enumerate(night_curve):
            item["open_by_contract"] = {"202001": 1000.0}
            item["high_by_contract"] = {"202001": 1020.0}
            item["low_by_contract"] = {"202001": 980.0}
            item["close_by_contract"] = {
                "202001": 990.0 if index % 2 else 1010.0
            }
        return night_curve

    def test_price_shock_signal_maps_positive_to_short_and_negative_to_long(self):
        curve = self.make_price_shock_curve()
        regime = self.make_regime_series(curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            positive = BACKTEST.evaluate_price_shock_intraday_signal(
                curve[:6],
                regime[:6],
                self.price_shock_config(),
                self.make_price_shock_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                date.fromisoformat(curve[5]["date"]),
            )
            negative = BACKTEST.evaluate_price_shock_intraday_signal(
                curve[:7],
                regime[:7],
                self.price_shock_config(),
                self.make_price_shock_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                date.fromisoformat(curve[6]["date"]),
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(positive["raw_signal"], "short")
        self.assertEqual(positive["decision_reason"], "positive_shock_intraday_short_next_session")
        self.assertEqual(negative["raw_signal"], "long")
        self.assertEqual(negative["decision_reason"], "negative_shock_intraday_long_next_session")
        self.assertFalse(positive["future_execution_prices_read"])

    def test_price_shock_night_uses_next_exchange_date_and_flattens_at_0500(self):
        day_curve = self.make_price_shock_curve()
        night_curve = json.loads(json.dumps(day_curve))
        for index, item in enumerate(night_curve):
            item["open_by_contract"] = {"202001": 1000.0}
            item["close_by_contract"] = {
                "202001": 990.0 if index % 2 else 1010.0
            }
        regime = self.make_regime_series(day_curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            signal = BACKTEST.evaluate_price_shock_intraday_signal(
                day_curve[:6],
                regime[:6],
                self.price_shock_config(),
                self.make_price_shock_night_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                date.fromisoformat(day_curve[5]["date"]),
                execution_session="night",
            )
            result = BACKTEST.run_price_shock_intraday_reversal(
                day_curve,
                regime,
                self.price_shock_config(),
                self.make_price_shock_night_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
                execution_curve_series=night_curve,
                execution_session="night",
            )
        finally:
            BACKTEST.tag_regimes = original
        first_shock = next(item for item in result["round_trip_log"] if item["signal_date"] == day_curve[5]["date"])
        self.assertEqual(first_shock["entry_date"], day_curve[6]["date"])
        self.assertEqual(first_shock["exit_price"], 1010.0)
        self.assertEqual(
            signal["effective_session"],
            "next_exchange_trading_date_night_session_1500_to_0500",
        )
        self.assertTrue(signal["calendar_midnight_within_session"])
        self.assertGreater(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["post_session_exposure_observations"], 0)
        self.assertEqual(
            result["metrics"]["calendar_midnight_exposure_observations"],
            result["metrics"]["round_trips"],
        )
        self.assertTrue(
            all(
                item["signal_date"] < item["entry_date"] == item["exit_date"]
                for item in result["round_trip_log"]
            )
        )
        self.assertTrue(
            all(
                item["exit_reason"] == "night_session_close_0500"
                for item in result["round_trip_log"]
            )
        )

    def test_price_shock_cross_session_attributes_night_gap_and_day_pnl(self):
        day_curve = self.make_price_shock_curve()
        night_curve = self.make_price_shock_night_curve(day_curve)
        regime = self.make_regime_series(day_curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_price_shock_cross_session_reversal(
                day_curve,
                regime,
                night_curve,
                self.price_shock_cross_session_config(),
                self.make_price_shock_cross_session_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertGreater(result["metrics"]["round_trips"], 0)
        self.assertGreater(
            result["metrics"]["cross_session_exposure_observations"],
            0,
        )
        self.assertTrue(
            all(
                math.isclose(
                    item["gross_pnl_points"],
                    item["night_pnl_points"]
                    + item["closed_gap_pnl_points"]
                    + item["next_day_pnl_points"],
                )
                for item in result["period_log"]
            )
        )
        self.assertTrue(
            all(
                item["position_after_next_day_close"] == 0
                for item in result["period_log"]
            )
        )

    def test_price_shock_cross_session_weekend_and_holiday_stay_cash(self):
        day_curve = self.make_price_shock_curve()
        for index in range(6, len(day_curve)):
            day_curve[index]["date"] = (
                date.fromisoformat(day_curve[index]["date"]) + timedelta(days=1)
            ).isoformat()
        night_curve = self.make_price_shock_night_curve(day_curve)
        regime = self.make_regime_series(day_curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_price_shock_cross_session_reversal(
                day_curve,
                regime,
                night_curve,
                self.price_shock_cross_session_config(),
                self.make_price_shock_cross_session_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertGreater(
            result["metrics"]["weekend_holiday_cash_observations"],
            0,
        )
        self.assertEqual(result["metrics"]["weekend_exposure_observations"], 0)

    def test_price_shock_cross_session_gap_stop_uses_next_open(self):
        day_curve = self.make_price_shock_curve()
        night_curve = self.make_price_shock_night_curve(day_curve)
        day_curve[6]["open_by_contract"]["202001"] = 1400.0
        day_curve[6]["high_by_contract"]["202001"] = 1410.0
        day_curve[6]["low_by_contract"]["202001"] = 1390.0
        day_curve[6]["close_by_contract"]["202001"] = 1400.0
        regime = self.make_regime_series(day_curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_price_shock_cross_session_reversal(
                day_curve,
                regime,
                night_curve,
                self.price_shock_cross_session_config(),
                self.make_price_shock_cross_session_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        gap_exits = [
            item
            for item in result["round_trip_log"]
            if item["exit_reason"] == "protective_stop_closed_gap_next_open"
        ]
        self.assertTrue(gap_exits)
        self.assertEqual(gap_exits[0]["exit_price"], 1400.0)
        self.assertGreater(gap_exits[0]["gap_stop_slippage_points"], 0)

    def test_price_shock_cross_session_contract_change_stays_cash(self):
        day_curve = self.make_price_shock_curve()
        night_curve = self.make_price_shock_night_curve(day_curve)
        night_curve[5]["near_contract"] = "202002"
        regime = self.make_regime_series(day_curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_price_shock_cross_session_reversal(
                day_curve,
                regime,
                night_curve,
                self.price_shock_cross_session_config(),
                self.make_price_shock_cross_session_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertIn(
            "cross_session_contract_changed_cash",
            {item["entry_event"] for item in result["state_log"]},
        )

    def test_price_shock_cross_session_missing_price_is_integrity_failure(self):
        day_curve = self.make_price_shock_curve()
        night_curve = self.make_price_shock_night_curve(day_curve)
        day_curve[6]["open_by_contract"] = {}
        regime = self.make_regime_series(day_curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.run_price_shock_cross_session_reversal(
                    day_curve,
                    regime,
                    night_curve,
                    self.price_shock_cross_session_config(),
                    self.make_price_shock_cross_session_strategy(),
                    {"regime_spec_id": "test", "version": "1"},
                    {
                        "product_spec_id": "taifex-tmf-monthly-contract",
                        "version": "1.0.0",
                    },
                )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(
            context.exception.error_code,
            "cross_session_contract_price_missing",
        )

    def test_price_shock_cross_session_signal_holds_after_0500_without_future_prices(self):
        curve = self.make_price_shock_curve()
        regime = self.make_regime_series(curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            signal = BACKTEST.evaluate_price_shock_intraday_signal(
                curve[:6],
                regime[:6],
                self.price_shock_cross_session_config(),
                self.make_price_shock_cross_session_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                date.fromisoformat(curve[5]["date"]),
                execution_session="cross_session",
                official_calendar={
                    "year": 2020,
                    "scheduled_non_trading_dates": [],
                    "extraordinary_non_trading_dates": [],
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(signal["raw_signal"], "short")
        self.assertTrue(signal["ohlc_complete"])
        self.assertEqual(signal["target_position_after_night_close"], -1)
        self.assertEqual(signal["target_position_after_next_day_close"], 0)
        self.assertTrue(signal["post_session_position_allowed"])
        self.assertFalse(signal["future_execution_prices_read"])

    def test_price_shock_cross_session_forbidden_regime_has_zero_exposure(self):
        day_curve = self.make_price_shock_curve()
        night_curve = self.make_price_shock_night_curve(day_curve)
        regime = self.make_regime_series(day_curve)

        def uncertain_tags(rows, _spec):
            return [
                {
                    "date": row["date"],
                    "direction": "uncertain",
                    "volatility": "uncertain",
                    "evidence": {},
                }
                for row in rows
            ]

        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = uncertain_tags
        try:
            result = BACKTEST.run_price_shock_cross_session_reversal(
                day_curve,
                regime,
                night_curve,
                self.price_shock_cross_session_config(),
                self.make_price_shock_cross_session_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["forbidden_regime_exposure_ratio"], 0)
        self.assertEqual(result["metrics"]["uncertain_regime_exposure_ratio"], 0)

    def test_price_shock_references_exclude_current_and_future_observations(self):
        curve = self.make_price_shock_curve()
        baseline = BACKTEST.build_price_shock_observations(
            curve,
            reference_observations=5,
            minimum_reference_observations=3,
            shock_percentile=0.8,
            atr_lookback=3,
            minimum_expiry_days=1,
        )
        changed = json.loads(json.dumps(curve))
        changed[-1]["close_by_contract"]["202001"] = 5000.0
        changed[-1]["high_by_contract"]["202001"] = 5100.0
        recalculated = BACKTEST.build_price_shock_observations(
            changed,
            reference_observations=5,
            minimum_reference_observations=3,
            shock_percentile=0.8,
            atr_lookback=3,
            minimum_expiry_days=1,
        )
        self.assertEqual(
            baseline[8]["shock_boundary"],
            recalculated[8]["shock_boundary"],
        )
        self.assertEqual(baseline[8]["prior_atr"], recalculated[8]["prior_atr"])
        self.assertNotEqual(
            recalculated[-1]["absolute_intraday_return"],
            baseline[-1]["absolute_intraday_return"],
        )

    def test_price_shock_run_is_eod_flat_and_charges_two_sides(self):
        curve = self.make_price_shock_curve()
        regime = self.make_regime_series(curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_price_shock_intraday_reversal(
                curve,
                regime,
                self.price_shock_config(),
                self.make_price_shock_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertGreater(result["metrics"]["long_round_trips"], 0)
        self.assertGreater(result["metrics"]["short_round_trips"], 0)
        self.assertEqual(result["metrics"]["overnight_exposure_observations"], 0)
        self.assertTrue(
            all(item["end_of_day_position"] == 0 for item in result["period_log"])
        )
        self.assertTrue(
            all(item["cost_points"] == 4 for item in result["period_log"] if item["position"])
        )
        self.assertFalse(
            result["intraday_integrity_evidence"]["shock_reference_includes_current"]
        )

    def test_price_shock_forbidden_and_uncertain_regime_has_zero_exposure(self):
        curve = self.make_price_shock_curve()
        regime = self.make_regime_series(curve)

        def uncertain_tags(rows, _spec):
            return [
                {
                    "date": row["date"],
                    "direction": "uncertain",
                    "volatility": "uncertain",
                    "evidence": {},
                }
                for row in rows
            ]

        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = uncertain_tags
        try:
            result = BACKTEST.run_price_shock_intraday_reversal(
                curve,
                regime,
                self.price_shock_config(),
                self.make_price_shock_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(result["metrics"]["round_trips"], 0)
        self.assertEqual(result["metrics"]["forbidden_regime_exposure_ratio"], 0)
        self.assertEqual(result["metrics"]["uncertain_regime_exposure_ratio"], 0)

    def test_price_shock_contract_change_and_expiry_unsafe_stay_cash(self):
        curve = self.make_price_shock_curve()
        curve[6]["near_contract"] = "202002"
        curve[9]["trading_days_to_last_trading_day"] = 1
        regime = self.make_regime_series(curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_price_shock_intraday_reversal(
                curve,
                regime,
                self.price_shock_config(),
                self.make_price_shock_strategy(),
                {"regime_spec_id": "test", "version": "1"},
                {
                    "product_spec_id": "taifex-tmf-monthly-contract",
                    "version": "1.0.0",
                },
            )
        finally:
            BACKTEST.tag_regimes = original
        self.assertIn(
            "execution_contract_changed_cash",
            {item["event"] for item in result["state_log"]},
        )
        self.assertIn(
            "expiry_safety_cash",
            {item["event"] for item in result["state_log"]},
        )
        self.assertTrue(
            all(
                item["held_contract"] in (None, "202001")
                for item in result["period_log"]
            )
        )

    def test_price_shock_missing_execution_open_is_integrity_failure(self):
        curve = self.make_price_shock_curve()
        curve[6]["open_by_contract"] = {}
        regime = self.make_regime_series(curve)
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.run_price_shock_intraday_reversal(
                    curve,
                    regime,
                    self.price_shock_config(),
                    self.make_price_shock_strategy(),
                    {"regime_spec_id": "test", "version": "1"},
                    {
                        "product_spec_id": "taifex-tmf-monthly-contract",
                        "version": "1.0.0",
                    },
                )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(
            context.exception.error_code,
            "intraday_contract_price_missing",
        )

    def test_product_alignment_rejects_wrong_point_value(self):
        with self.assertRaises(BACKTEST.CliError) as context:
            BACKTEST.validate_product_alignment(
                {"market": {"product": "TMF"}},
                {"product": "TMF", "point_value_twd": 10},
                "TMF",
                {"point_value_twd": 200},
            )
        self.assertEqual(context.exception.error_code, "point_value_mismatch")

    def test_foreign_tmf_transfer_binds_the_active_product_point_value(self):
        hypothesis_path = (
            BACKTEST.ROOT
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260812-foreign-positioning-global"
            / "hypotheses"
            / "tmf-foreign-options-agreement-only-transfer-0.1.0.yaml"
        )
        config_path = hypothesis_path.parents[1] / "configs" / "tmf-holdout-transfer.yaml"
        hypothesis, _, _ = BACKTEST.load_yaml(str(hypothesis_path), "Research Hypothesis")
        config, _, _ = BACKTEST.load_yaml(str(config_path), "Backtest Config")
        product_spec, _, _ = BACKTEST.load_product_spec(hypothesis)

        self.assertIsNotNone(product_spec)
        BACKTEST.validate_product_alignment(hypothesis, product_spec, "TMF", config)
        self.assertEqual(config["point_value_twd"], 10)

    def test_readiness_execution_profile_verifies_mapped_product_point_value(self):
        original_root = BACKTEST.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            spec_path = root / "rules" / "tmf.json"
            profile_path = root / "rules" / "profile.yaml"
            spec_path.parent.mkdir(parents=True)
            spec_path.write_text(
                json.dumps(
                    {
                        "product_spec_id": "tmf-spec",
                        "version": "1",
                        "product": "TMF",
                        "point_value_twd": 10,
                    }
                ),
                encoding="utf-8",
            )
            spec_hash = BACKTEST.file_hash(spec_path)
            profile_path.write_text(
                yaml.safe_dump(
                    {
                        "execution_profile_id": "tx-to-tmf",
                        "version": "1",
                        "status": "validated_for_paper_planning",
                        "signal_product": "TX",
                        "execution_product": "TMF",
                        "eligible_strategies": [
                            {"strategy_id": "strategy-a", "version": "1"}
                        ],
                        "execution_product_spec": {
                            "id": "tmf-spec",
                            "version": "1",
                            "path": "rules/tmf.json",
                            "sha256": spec_hash,
                        },
                        "accounting": {"point_value_twd": 10},
                    },
                    allow_unicode=True,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            profile_hash = BACKTEST.file_hash(profile_path)
            BACKTEST.ROOT = root
            try:
                values = BACKTEST.load_readiness_execution_profile(
                    {
                        "execution_instrument_model": {
                            "profile": {
                                "id": "tx-to-tmf",
                                "version": "1",
                                "path": "rules/profile.yaml",
                                "sha256": profile_hash,
                            }
                        }
                    },
                    {
                        "strategy_id": "strategy-a",
                        "strategy_version": "1",
                        "data_product": "TX",
                    },
                )
            finally:
                BACKTEST.ROOT = original_root
        self.assertEqual(values[0]["execution_product"], "TMF")
        self.assertEqual(values[3]["point_value_twd"], 10)

    def test_official_future_calendar_verifies_scheduled_expiry_without_future_prices(self):
        series = [
            {
                "date": "2026-07-24",
                "near_contract": "202608",
                "expiry_calendar_status": "future_unverified",
            }
        ]
        calendar = {
            "year": 2026,
            "scheduled_non_trading_dates": ["2026-09-25"],
            "extraordinary_non_trading_dates": [
                {"date": "2026-07-10", "reason": "颱風休市"}
            ],
        }

        BACKTEST.apply_official_future_expiry_calendar(series, calendar)

        self.assertEqual(series[0]["verified_last_trading_day"], "2026-08-19")
        self.assertEqual(series[0]["expiry_calendar_status"], "official_schedule_nominal")
        self.assertEqual(series[0]["trading_days_to_last_trading_day"], 18)

    def test_transition_prioritizes_expiry_safety_exit_and_cash(self):
        common = {
            "slope": -0.03,
            "lower_entry_boundary": -0.02,
            "upper_entry_boundary": 0.02,
            "lower_exit_boundary": -0.005,
            "upper_exit_boundary": 0.005,
            "curve_eligible": False,
            "regime_applicable": True,
            "pair_changed": True,
            "max_holding_days": 10,
            "expiry_safe": False,
        }
        self.assertEqual(
            BACKTEST.term_structure_transition(1, 2, **common),
            (0, "expiry_safety_exit"),
        )
        self.assertEqual(
            BACKTEST.term_structure_transition(0, 0, **common),
            (0, "expiry_safety_cash"),
        )

    def test_expiry_exit_prevents_next_day_missing_held_leg_failure(self):
        trading_days = [
            "2012-02-03",
            "2012-02-06",
            "2012-02-07",
            "2012-02-08",
            "2012-02-09",
            "2012-02-10",
            "2012-02-13",
            "2012-02-14",
            "2012-02-15",
            "2012-02-16",
        ]
        slopes = [-0.01, -0.005, 0.0, 0.005, 0.0, -0.02, -0.02, -0.02, 0, 0]
        curves = []
        for index, (trading_day, slope) in enumerate(zip(trading_days, slopes)):
            near = 1000.0
            next_price = near * (1 + slope)
            settlements = {"201202": near, "201203": next_price}
            if trading_day == "2012-02-15":
                settlements = {"201203": next_price}
            curves.append(
                {
                    "date": trading_day,
                    "complete": True,
                    "pair": ("201202", "201203"),
                    "near_contract": "201202",
                    "next_contract": "201203",
                    "near_settlement": near,
                    "next_settlement": next_price,
                    "near_volume": 1000.0,
                    "next_volume": 100.0,
                    "near_open_interest": 5000.0,
                    "next_open_interest": 1000.0,
                    "volume_ratio": 0.1,
                    "monthly_slope": slope,
                    "settlement_by_contract": settlements,
                }
            )
        product_spec = {
            "product_spec_id": "taifex-tx-monthly-contract",
            "version": "1.0.0",
            "product": "TX",
        }
        BACKTEST.apply_contract_expiry_calendar(curves, product_spec)
        regimes = self.make_regime_series(curves)
        strategy = json.loads(json.dumps(self.strategy))
        strategy["product_spec"] = {
            "id": "taifex-tx-monthly-contract",
            "version": "1.0.0",
            "path": "rules/product-specs/tx-1.0.0.json",
        }
        strategy["parameter_constraints"].append(
            "minimum_trading_days_to_expiry >= 1"
        )
        strategy["parameter_space"]["minimum_trading_days_to_expiry"] = [1]
        config = dict(self.config)
        config["minimum_trading_days_to_expiry"] = 1
        config["evaluation_start_date"] = "2012-02-10"
        config["evaluation_end_date"] = "2012-02-16"
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_term_structure_carry(
                curves,
                regimes,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
                product_spec,
            )
        finally:
            BACKTEST.tag_regimes = original

        exit_state = next(
            item for item in result["state_log"] if item["signal_date"] == "2012-02-14"
        )
        self.assertEqual(exit_state["event"], "expiry_safety_exit")
        self.assertEqual(exit_state["trading_days_to_last_trading_day"], 1)
        self.assertEqual(result["metrics"]["expiry_unsafe_exposure_observations"], 0)
        self.assertEqual(result["exit_reason_counts"]["expiry_safety_exit"], 1)
        feb_15 = next(
            item for item in result["state_log"] if item["signal_date"] == "2012-02-15"
        )
        self.assertEqual(feb_15["event"], "expiry_safety_cash")
        self.assertEqual(
            feb_15["reference_count"],
            exit_state["reference_count"],
        )

    def test_directional_carry_uses_one_side_cost_and_explicit_near_pnl(self):
        curves = self.make_curve_series()
        for index, curve in enumerate(curves):
            near = 1000.0 + index * 3
            next_price = near * (1 + curve["monthly_slope"])
            curve["near_settlement"] = near
            curve["next_settlement"] = next_price
            curve["settlement_by_contract"] = {
                "202001": near,
                "202002": next_price,
            }
        regimes = self.make_regime_series(curves)
        config = dict(self.config)
        config["evaluation_start_date"] = curves[5]["date"]
        config["evaluation_end_date"] = curves[-1]["date"]
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_term_structure_carry(
                curves,
                regimes,
                config,
                self.make_directional_strategy(),
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original

        self.assertEqual(result["metrics"]["round_trips"], 2)
        self.assertEqual(result["metrics"]["turnover_sides"], 4)
        self.assertEqual(result["metrics"]["turnover_leg_sides"], 4)
        self.assertTrue(
            all(item["cost_points"] == 2 for item in result["trade_log"])
        )
        self.assertEqual(
            result["curve_integrity_evidence"]["pnl_method"],
            "explicit_near_contract_settlement_to_settlement",
        )
        self.assertEqual(
            result["parameters"]["cost_interpretation"],
            "per_outright_side",
        )
        self.assertEqual(
            len(result["period_log"]),
            result["sample"]["observations"],
        )
        self.assertAlmostEqual(
            sum(item["net_pnl_points"] for item in result["period_log"]),
            result["metrics"]["total_pnl_points"],
        )

    def test_directional_signal_uses_as_of_only_and_does_not_force_end_exit(self):
        curves = self.make_curve_series()
        for index, curve in enumerate(curves):
            curve["verified_last_trading_day"] = "2020-01-31"
            curve["nominal_last_trading_day"] = "2020-01-15"
            curve["expiry_calendar_status"] = "verified_nominal"
            curve["trading_days_to_last_trading_day"] = 20 - index
        regimes = self.make_regime_series(curves)
        config = dict(self.config)
        config["minimum_trading_days_to_expiry"] = 1
        config["evaluation_start_date"] = curves[5]["date"]
        strategy = self.make_directional_strategy()
        strategy["parameter_space"]["minimum_trading_days_to_expiry"] = [1]
        strategy["parameter_constraints"].append(
            "minimum_trading_days_to_expiry >= 1"
        )
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            signal = BACKTEST.evaluate_directional_carry_signal(
                curves,
                regimes,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
                date.fromisoformat(curves[-1]["date"]),
            )
        finally:
            BACKTEST.tag_regimes = original

        self.assertEqual(signal["as_of"], curves[-1]["date"])
        self.assertEqual(signal["effective_session"], "next_complete_day_session")
        self.assertIn(signal["raw_signal"], ("long", "short", "flat"))
        self.assertNotEqual(signal["decision_reason"], "end_of_sample_exit")
        self.assertEqual(signal["reference_count"], 5)

    def test_directional_carry_ignores_unheld_next_leg_but_rejects_missing_near(self):
        curves = self.make_curve_series()
        regimes = self.make_regime_series(curves)
        config = dict(self.config)
        config["evaluation_start_date"] = curves[5]["date"]
        config["evaluation_end_date"] = curves[-1]["date"]
        strategy = self.make_directional_strategy()
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            missing_next = [dict(item) for item in curves]
            missing_next[6] = dict(missing_next[6])
            missing_next[6]["settlement_by_contract"] = {"202001": 1000.0}
            result = BACKTEST.run_term_structure_carry(
                missing_next,
                regimes,
                config,
                strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
            self.assertEqual(
                result["metrics"]["missing_held_contract_price_observations"],
                0,
            )

            missing_near = [dict(item) for item in curves]
            missing_near[6] = dict(missing_near[6])
            missing_near[6]["settlement_by_contract"] = {"202002": 1000.0}
            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.run_term_structure_carry(
                    missing_near,
                    regimes,
                    config,
                    strategy,
                    {"regime_spec_id": "test", "version": "1"},
                )
            self.assertEqual(
                context.exception.error_code,
                "held_contract_price_missing",
            )
            self.assertEqual(
                context.exception.details["held_contract"],
                "202001",
            )
        finally:
            BACKTEST.tag_regimes = original

    def test_readiness_statistics_capture_non_normality(self):
        values = [-0.03, -0.01, 0.0, 0.01, 0.08]
        self.assertGreater(BACKTEST.sample_skewness(values), 0)
        self.assertGreater(BACKTEST.sample_pearson_kurtosis(values), 1)
        self.assertIsNotNone(BACKTEST.sharpe_ratio(values, 252))

    def test_engine_uses_two_leg_costs_and_records_both_spread_directions(self):
        curves = self.make_curve_series()
        regimes = self.make_regime_series(curves)
        config = dict(self.config)
        config["evaluation_start_date"] = curves[5]["date"]
        config["evaluation_end_date"] = curves[-1]["date"]
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            result = BACKTEST.run_term_structure_carry(
                curves,
                regimes,
                config,
                self.strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original

        metrics = result["metrics"]
        self.assertEqual(metrics["round_trips"], 2)
        self.assertEqual(metrics["long_round_trips"], 1)
        self.assertEqual(metrics["short_round_trips"], 1)
        self.assertEqual(metrics["turnover_leg_sides"], 8)
        self.assertEqual(metrics["total_pnl_points"], 24)
        self.assertEqual(metrics["single_leg_exposure_observations"], 0)
        self.assertEqual(metrics["uncertain_regime_exposure_ratio"], 0)
        self.assertFalse(result["curve_integrity_evidence"]["reference_includes_current"])
        self.assertTrue(
            all(item["cost_points"] == 4 for item in result["trade_log"])
        )

    def test_rolling_boundaries_do_not_use_future_curve(self):
        curves = self.make_curve_series()
        regimes = self.make_regime_series(curves)
        config = dict(self.config)
        config["evaluation_start_date"] = curves[5]["date"]
        config["evaluation_end_date"] = curves[-1]["date"]
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            baseline = BACKTEST.run_term_structure_carry(
                curves,
                regimes,
                config,
                self.strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
            changed = [dict(item) for item in curves]
            changed[-1] = dict(changed[-1])
            changed[-1]["monthly_slope"] = 9.0
            changed[-1]["next_settlement"] = 10000.0
            changed[-1]["settlement_by_contract"] = {
                "202001": 1000.0,
                "202002": 10000.0,
            }
            recalculated = BACKTEST.run_term_structure_carry(
                changed,
                regimes,
                config,
                self.strategy,
                {"regime_spec_id": "test", "version": "1"},
            )
        finally:
            BACKTEST.tag_regimes = original
        first = baseline["state_log"][0]
        second = recalculated["state_log"][0]
        self.assertEqual(
            (
                first["lower_entry_boundary"],
                first["upper_entry_boundary"],
                first["reference_count"],
            ),
            (
                second["lower_entry_boundary"],
                second["upper_entry_boundary"],
                second["reference_count"],
            ),
        )

    def test_missing_held_leg_price_is_integrity_error(self):
        curves = self.make_curve_series()
        curves[6] = dict(curves[6])
        curves[6]["settlement_by_contract"] = {"202001": 1000.0}
        regimes = self.make_regime_series(curves)
        config = dict(self.config)
        config["evaluation_start_date"] = curves[5]["date"]
        config["evaluation_end_date"] = curves[-1]["date"]
        original = BACKTEST.tag_regimes
        BACKTEST.tag_regimes = self.constant_tags
        try:
            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.run_term_structure_carry(
                    curves,
                    regimes,
                    config,
                    self.strategy,
                    {"regime_spec_id": "test", "version": "1"},
                )
        finally:
            BACKTEST.tag_regimes = original
        self.assertEqual(context.exception.error_code, "held_leg_price_missing")
        self.assertEqual(context.exception.details["valuation_date"], curves[6]["date"])
        self.assertEqual(context.exception.details["missing_legs"], ["next"])
        self.assertEqual(context.exception.details["near_contract"], "202001")
        self.assertEqual(context.exception.details["next_contract"], "202002")

    def test_command_run_persists_failed_integrity_artifact_without_metrics(self):
        originals = {
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "load_strategy": BACKTEST.load_strategy,
            "load_yaml": BACKTEST.load_yaml,
            "load_regime_spec": BACKTEST.load_regime_spec,
            "load_market": BACKTEST.load_market,
            "front_series": BACKTEST.front_series,
            "term_structure_series": BACKTEST.term_structure_series,
            "run_term_structure_carry": BACKTEST.run_term_structure_carry,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_path = root / "artifact.yaml"
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.load_strategy = lambda _strategy, _version: (
                {"stage": "idea", "market": {"product": "TX"}},
                fake_path,
                "strategy-hash",
            )
            BACKTEST.load_yaml = lambda _path, _label: (
                {
                    "start_date": "2020-01-01",
                    "end_date": "2020-12-31",
                    "session": "day",
                },
                fake_path,
                "config-hash",
            )
            BACKTEST.load_regime_spec = lambda _strategy: (
                {"regime_spec_id": "test", "version": "1"},
                fake_path,
                "regime-hash",
            )
            BACKTEST.load_market = lambda _product, _start, _end: (
                [],
                [{"type": "market_manifest", "sha256": "data-hash"}],
            )
            BACKTEST.front_series = lambda _rows, _session: []
            BACKTEST.term_structure_series = lambda _rows, _session: []

            def fail(*_args):
                raise BACKTEST.CliError(
                    4,
                    "held_leg_price_missing",
                    "missing",
                    {"valuation_date": "2020-02-19"},
                )

            BACKTEST.run_term_structure_carry = fail
            try:
                payload, exit_code = BACKTEST.command_run(
                    type(
                        "Args",
                        (),
                        {
                            "strategy": "tx-term-structure-carry",
                            "version": "0.1.0",
                            "data": "TX",
                            "config": str(fake_path),
                        },
                    )()
                )
                artifact = json.loads(
                    Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)
        self.assertEqual(exit_code, 4)
        self.assertEqual(payload["status"], "failed")
        self.assertEqual(artifact["execution_status"], "failed")
        self.assertIsNone(artifact["result"])
        self.assertEqual(
            artifact["integrity_failure"]["code"],
            "held_leg_price_missing",
        )

    def test_validate_short_circuits_failed_run_to_rejected(self):
        original_run_root = BACKTEST.RUN_ROOT
        original_validation_root = BACKTEST.VALIDATION_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.VALIDATION_ROOT = root / "validation"
            BACKTEST.RUN_ROOT.mkdir()
            failed = {
                "run_id": "bt-failed",
                "execution_status": "failed",
                "strategy_id": "tx-term-structure-carry",
                "strategy_version": "0.1.0",
                "regime_spec_id": "test",
                "regime_spec_version": "1",
                "integrity_failure": {
                    "code": "held_leg_price_missing",
                    "message": "missing",
                    "details": {"valuation_date": "2020-02-19"},
                },
            }
            (BACKTEST.RUN_ROOT / "bt-failed.json").write_text(
                json.dumps(failed),
                encoding="utf-8",
            )
            plan = root / "plan.yaml"
            plan.write_text(
                "\n".join(
                    (
                        "strategy_id: tx-term-structure-carry",
                        "strategy_version: 0.1.0",
                        "regime_spec_id: test",
                        "regime_spec_version: '1'",
                        "validation_policy:",
                        "  id: strategy-validation-policy",
                        "  version: 2.0.0",
                        "  strategy_role: return_seeking",
                        "evidence_configs:",
                        "  walk_forward: [missing.yaml]",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            try:
                payload, exit_code = BACKTEST.command_validate(
                    type(
                        "Args",
                        (),
                        {"run": "bt-failed", "plan": str(plan)},
                    )()
                )
            finally:
                BACKTEST.RUN_ROOT = original_run_root
                BACKTEST.VALIDATION_ROOT = original_validation_root
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "rejected")
        self.assertEqual(payload["data"]["short_circuit_reason"], "integrity_failure")
        self.assertEqual(
            payload["data"]["unexecuted_evidence_groups"],
            ["walk_forward", "parameter_stability", "cost_stress"],
        )


def validation_run(
    run_id,
    total_return,
    sharpe=0.6,
    drawdown=-0.2,
    cost=2,
    round_trips=12,
):
    return {
        "run_id": run_id,
        "config": {"cost_points_per_side": cost},
        "result": {
            "metrics": {
                "total_return_price_normalized": total_return,
                "sharpe_zero_rate": sharpe,
                "max_drawdown": drawdown,
                "round_trips": round_trips,
                "long_round_trips": 5,
                "short_round_trips": 5,
                "applicable_regime_observations": 200,
                "forbidden_regime_exposure_ratio": 0,
                "uncertain_regime_exposure_ratio": 0,
            }
        },
    }


def policy_v2_plan():
    return {
        "validation_policy": {
            "id": "strategy-validation-policy",
            "version": "2.0.0",
            "strategy_role": "regime_specialist",
        },
        "aggregate_thresholds": {
            "minimum_total_return": 0,
            "minimum_sharpe": 0.3,
            "maximum_drawdown": -0.35,
        },
        "walk_forward_thresholds": {
            "minimum_positive_window_ratio": 0.5,
            "maximum_consecutive_negative_windows": 2,
            "maximum_window_drawdown": -0.45,
            "activity_metric": "round_trips",
            "minimum_activity_per_window": 10,
        },
        "parameter_stability_thresholds": {
            "minimum_positive_variant_ratio": 0.66,
        },
        "cost_resilience_thresholds": {
            "realistic_cost_points_per_side": 4,
            "realistic_cost_must_remain_positive": True,
            "extreme_stress_cost_points_per_side": 8,
            "extreme_stress_is_hard_gate": False,
        },
        "regime_thresholds": {
            "maximum_forbidden_regime_exposure_ratio": 0,
            "maximum_uncertain_regime_exposure_ratio": 0,
            "minimum_applicable_regime_observations": 100,
        },
        "direction_evidence": {
            "both_long_and_short_must_have_trades": True,
        },
    }


def run_minute_research_cli_fixture(
    strategy_id,
    parameters,
    day_prices,
    *,
    evaluation_start=None,
    evaluation_end=None,
    use_hypothesis_file=False,
    engine_id="tx-prior-day-minute-structure-intraday",
    minute_bars_by_date=None,
    night_rows_by_date=None,
    us_rows=None,
    hypothesis_fields=None,
    regime_spec=None,
):
    originals = {
        "ROOT": BACKTEST.ROOT,
        "LIBRARY": BACKTEST.LIBRARY,
        "MARKET_ROOT": BACKTEST.MARKET_ROOT,
        "RUN_ROOT": BACKTEST.RUN_ROOT,
        "SHIOAJI_MINUTE_ROOT": getattr(BACKTEST, "SHIOAJI_MINUTE_ROOT", None),
        "OFFICIAL_US_RISK_ROOT": getattr(BACKTEST, "OFFICIAL_US_RISK_ROOT", None),
    }
    temporary = tempfile.TemporaryDirectory()
    root = Path(temporary.name)
    library = root / "strategies"
    market_root = root / "daily"
    minute_root = root / "minute"
    official_us_root = root / "official-us"
    strategy_dir = library / strategy_id
    hypothesis_path = root / "research" / "hypothesis.yaml"
    if use_hypothesis_file:
        hypothesis_path.parent.mkdir(parents=True)
        hypothesis = {
            "research_hypothesis_schema_version": 1,
            "hypothesis_id": strategy_id,
            "version": "0.1.0",
            "status": "frozen",
            "mode": "research",
            "engine_id": engine_id,
            "market": {
                "product": "TX",
                "session": "day",
                "frequency": "1m",
            },
            "parameters": parameters,
            "signal_effect": "none",
            "paper_effect": "none",
            "risk_effect": "none",
            "broker_effect": "none",
            "live_effect": "none",
        }
        if hypothesis_fields:
            hypothesis.update(hypothesis_fields)
        hypothesis_path.write_text(
            yaml.safe_dump(hypothesis, sort_keys=False),
            encoding="utf-8",
        )
    else:
        strategy_dir.mkdir(parents=True)
        (strategy_dir / "0.1.0.yaml").write_text(
            yaml.safe_dump(
                {
                    "candidate": {
                        "stage": "idea",
                        "engine_id": engine_id,
                        "market": {
                            "product": "TX",
                            "session": "day",
                            "frequency": "1m",
                        },
                        "parameters": parameters,
                    }
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
    config_path = root / "config.yaml"
    config = {
        "start_date": day_prices[0][0].isoformat(),
        "end_date": day_prices[-1][0].isoformat(),
        "session": "day",
        "cost_points_per_side": 6,
        "annualization_periods": 252,
        "point_value_twd": 200,
    }
    if evaluation_start is not None:
        config["evaluation_start_date"] = evaluation_start
    if evaluation_end is not None:
        config["evaluation_end_date"] = evaluation_end
    config_path.write_text(
        yaml.safe_dump(config),
        encoding="utf-8",
    )
    if regime_spec is not None:
        regime_path = root / "rules" / "market-regime" / "test-daily.yaml"
        regime_path.parent.mkdir(parents=True)
        regime_path.write_text(yaml.safe_dump(regime_spec), encoding="utf-8")
        if engine_id == "tx-global-risk-night-response-intraday":
            engine_source = root / "tools" / "backtest" / "lib" / "global_risk_intraday.py"
            engine_source.parent.mkdir(parents=True)
            engine_source.write_bytes(
                (originals["ROOT"] / "tools" / "backtest" / "lib" / "global_risk_intraday.py").read_bytes()
            )
        if engine_id == "tx-regime-transition-intraday":
            engine_source = root / "tools" / "backtest" / "lib" / "regime_transition_intraday.py"
            engine_source.parent.mkdir(parents=True)
            engine_source.write_bytes(
                (originals["ROOT"] / "tools" / "backtest" / "lib" / "regime_transition_intraday.py").read_bytes()
            )
    daily_product = market_root / "TX"
    daily_product.mkdir(parents=True)
    daily_data_path = daily_product / "calendar.jsonl"
    daily_data_path.write_text(
        "\n".join(
            json.dumps(
                {
                    "date": trading_day.isoformat(),
                    "contract_date": "202608",
                    "trading_session": "position",
                    "open": session_open,
                    "max": max(session_open, session_close),
                    "min": min(session_open, session_close),
                    "close": session_close,
                    "volume": 1000,
                },
                sort_keys=True,
            )
            for trading_day, session_open, _opening_close, session_close in day_prices
        )
        + (
            "\n"
            + "\n".join(
                json.dumps(
                    {
                        "date": night_date,
                        "contract_date": "202608",
                        "trading_session": "after_market",
                        "open": values["open"],
                        "max": values["high"],
                        "min": values["low"],
                        "close": values["close"],
                        "volume": values.get("volume", 1000),
                    },
                    sort_keys=True,
                )
                for night_date, values in sorted(night_rows_by_date.items())
            )
            if night_rows_by_date
            else ""
        )
        + "\n",
        encoding="utf-8",
    )
    (daily_product / "calendar.manifest.json").write_text(
        json.dumps(
            {
                "data_path": str(daily_data_path),
                "sha256": BACKTEST.file_hash(daily_data_path),
            }
        ),
        encoding="utf-8",
    )
    minute_product = minute_root / "TX"
    minute_product.mkdir(parents=True)
    minute_rows = []
    coverage = {}
    for trading_day, session_open, opening_close, session_close in day_prices:
        start = datetime.combine(
            trading_day,
            datetime.min.time(),
            tzinfo=BACKTEST.TAIPEI,
        ).replace(hour=8, minute=46)
        supplied_bars = (
            minute_bars_by_date.get(trading_day.isoformat())
            if minute_bars_by_date is not None
            else None
        )
        for index in range(300):
            supplied = supplied_bars[index] if supplied_bars is not None else None
            close = (
                float(supplied["close"])
                if supplied is not None
                else opening_close if index < 299 else session_close
            )
            bar_open = (
                float(supplied["open"])
                if supplied is not None
                else session_open if index == 0 else close
            )
            minute_rows.append(
                {
                    "source": "shioaji",
                    "dataset": "FuturesKbars1m",
                    "product": "TX",
                    "contract": "TXFR1",
                    "continuous_contract": True,
                    "research_role": "signal_source",
                    "signal_eligible": True,
                    "trading_date": trading_day.isoformat(),
                    "session": "day",
                    "timestamp": (start + timedelta(minutes=index)).isoformat(),
                    "open": bar_open,
                    "high": (
                        float(supplied["high"])
                        if supplied is not None
                        else max(session_open, close)
                    ),
                    "low": (
                        float(supplied["low"])
                        if supplied is not None
                        else min(session_open, close)
                    ),
                    "close": close,
                    "volume": (
                        float(supplied.get("volume", 1.0))
                        if supplied is not None
                        else 1.0
                    ),
                }
            )
        coverage[trading_day.isoformat()] = {
            "status": "complete",
            "expected_bar_count": 300,
            "observed_bar_count": 300,
            "missing_bar_count": 0,
        }
    minute_data_path = minute_product / "snapshot.jsonl"
    minute_data_path.write_text(
        "\n".join(json.dumps(item, sort_keys=True) for item in minute_rows) + "\n",
        encoding="utf-8",
    )
    minute_manifest_path = minute_product / "snapshot.manifest.json"
    minute_manifest_path.write_text(
        json.dumps(
            {
                "schema_version": "1",
                "snapshot_id": "test-snapshot",
                "source": "shioaji",
                "dataset": "FuturesKbars1m",
                "product": "TX",
                "requested_start": day_prices[0][0].isoformat(),
                "requested_end": day_prices[-1][0].isoformat(),
                "contract_coverage": {
                    "TXFR1": {
                        "role": "signal_source",
                        "signal_eligible": True,
                        "requires_complete_day": True,
                        "dates": coverage,
                    }
                },
                "data_path": str(minute_data_path),
                "sha256": BACKTEST.file_hash(minute_data_path),
                "immutable": True,
                "read_only": True,
                "account_queries": False,
                "subscribe_trade": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    (minute_product / "latest-index.json").write_text(
        json.dumps(
            {
                "schema_version": "1",
                "source": "shioaji",
                "dataset": "FuturesKbars1m",
                "product": "TX",
                "snapshots": [
                    {
                        "snapshot_id": "test-snapshot",
                        "requested_start": day_prices[0][0].isoformat(),
                        "requested_end": day_prices[-1][0].isoformat(),
                        "manifest_path": str(minute_manifest_path),
                        "manifest_sha256": BACKTEST.file_hash(minute_manifest_path),
                        "data_path": str(minute_data_path),
                        "data_sha256": BACKTEST.file_hash(minute_data_path),
                    }
                ],
            },
            sort_keys=True,
        ),
        encoding="utf-8",
    )
    if us_rows is not None:
        official_us_root.mkdir(parents=True)
        us_data_path = official_us_root / "snapshot.jsonl"
        us_data_path.write_text(
            "\n".join(json.dumps(item, sort_keys=True) for item in us_rows) + "\n",
            encoding="utf-8",
        )
        us_manifest_path = official_us_root / "snapshot.manifest.json"
        us_manifest_path.write_text(
            json.dumps(
                {
                    "source": "official-us-close",
                    "dataset": "GlobalDailyClose",
                    "product": "US-RISK",
                    "series": ["SP500", "NASDAQCOM", "VIX"],
                    "requested_start": day_prices[0][0].isoformat(),
                    "requested_end": day_prices[-1][0].isoformat(),
                    "data_path": str(us_data_path),
                    "sha256": BACKTEST.file_hash(us_data_path),
                    "immutable": True,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                    "operational_availability_before_taiwan_open": "UNKNOWN",
                },
                sort_keys=True,
            ),
            encoding="utf-8",
        )
        (official_us_root / "latest-index.json").write_text(
            json.dumps(
                {
                    "source": "official-us-close",
                    "dataset": "GlobalDailyClose",
                    "product": "US-RISK",
                    "snapshots": [
                        {
                            "requested_start": day_prices[0][0].isoformat(),
                            "requested_end": day_prices[-1][0].isoformat(),
                            "manifest_path": str(us_manifest_path),
                            "manifest_sha256": BACKTEST.file_hash(us_manifest_path),
                            "data_path": str(us_data_path),
                            "data_sha256": BACKTEST.file_hash(us_data_path),
                        }
                    ],
                },
                sort_keys=True,
            ),
            encoding="utf-8",
        )
    if regime_spec is not None:
        BACKTEST.ROOT = root
    BACKTEST.LIBRARY = library
    BACKTEST.MARKET_ROOT = market_root
    BACKTEST.SHIOAJI_MINUTE_ROOT = minute_root
    BACKTEST.OFFICIAL_US_RISK_ROOT = official_us_root
    BACKTEST.RUN_ROOT = root / "runs"
    try:
        payload, exit_code = BACKTEST.command_run(
            Namespace(
                strategy=None if use_hypothesis_file else strategy_id,
                version=None if use_hypothesis_file else "0.1.0",
                hypothesis_file=(
                    str(hypothesis_path) if use_hypothesis_file else None
                ),
                data="TX",
                config=str(config_path),
            )
        )
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        return payload, exit_code, artifact
    finally:
        BACKTEST.ROOT = originals["ROOT"]
        BACKTEST.LIBRARY = originals["LIBRARY"]
        BACKTEST.MARKET_ROOT = originals["MARKET_ROOT"]
        BACKTEST.RUN_ROOT = originals["RUN_ROOT"]
        if originals["SHIOAJI_MINUTE_ROOT"] is None:
            delattr(BACKTEST, "SHIOAJI_MINUTE_ROOT")
        else:
            BACKTEST.SHIOAJI_MINUTE_ROOT = originals["SHIOAJI_MINUTE_ROOT"]
        if originals["OFFICIAL_US_RISK_ROOT"] is None:
            delattr(BACKTEST, "OFFICIAL_US_RISK_ROOT")
        else:
            BACKTEST.OFFICIAL_US_RISK_ROOT = originals["OFFICIAL_US_RISK_ROOT"]
        temporary.cleanup()


class MinuteStructureResearchCliTests(unittest.TestCase):
    def test_confirmed_bull_transition_enters_next_day_open_and_exits_day_close(self):
        trading_days = [date(2026, 8, day) for day in range(3, 11)]
        closes = (100, 101, 102, 103, 100, 102, 104, 110)
        day_prices = [
            (trading_day, close - 1, close, close)
            for trading_day, close in zip(trading_days, closes)
        ]
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }
        hypothesis_fields = {
            "regime_spec": {
                "id": "test-daily-two-dimensional",
                "version": "1.0.0",
                "path": "rules/market-regime/test-daily.yaml",
            },
            "regime_eligibility": {
                "applicable": [
                    {"transition": "BullTransitionConfirmed", "allowed_position": "long"},
                    {"transition": "BearTransitionConfirmed", "allowed_position": "short"},
                ],
                "all_other_or_uncertain": "cash",
            },
        }
        parameters = {
            "mechanism": "confirmed_direction_transition_continuation",
            "confirmation_days": 2,
            "transition_prior_state": "not_target_and_not_uncertain",
            "applicable_volatility": ["Low", "Normal", "High"],
            "entry": "next_complete_day_open",
            "exit": "same_day_close",
            "maximum_round_trips_per_day": 1,
            "end_of_day_flat": True,
        }

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-confirmed-direction-transition-continuation-test",
            parameters,
            day_prices,
            evaluation_start="2026-08-10",
            evaluation_end="2026-08-10",
            use_hypothesis_file=True,
            engine_id="tx-regime-transition-intraday",
            hypothesis_fields=hypothesis_fields,
            regime_spec=regime_spec,
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["transition"], "BullTransitionConfirmed")
        self.assertEqual(trade["regime_sequence"], ["Bear", "Bull", "Bull"])
        self.assertEqual(trade["signal_date"], "2026-08-09")
        self.assertEqual(trade["execution_date"], "2026-08-10")
        self.assertEqual(trade["entry_price"], 109.0)
        self.assertEqual(trade["exit_price"], 110.0)
        self.assertEqual(trade["exit_reason"], "day_close")
        self.assertEqual(trade["end_of_day_position"], 0)
        self.assertFalse(artifact["result"]["regime_evidence"]["uses_execution_day_regime"])

    def test_confirmed_bear_transition_enters_next_day_short(self):
        trading_days = [date(2026, 8, day) for day in range(3, 11)]
        closes = (100, 101, 102, 103, 110, 108, 106, 100)
        day_prices = [
            (trading_day, close + 1, close, close)
            for trading_day, close in zip(trading_days, closes)
        ]
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-confirmed-bear-transition-test",
            {
                "mechanism": "confirmed_direction_transition_continuation",
                "confirmation_days": 2,
                "transition_prior_state": "not_target_and_not_uncertain",
                "applicable_volatility": ["Low", "Normal", "High"],
                "entry": "next_complete_day_open",
                "exit": "same_day_close",
                "maximum_round_trips_per_day": 1,
                "end_of_day_flat": True,
            },
            day_prices,
            evaluation_start="2026-08-10",
            evaluation_end="2026-08-10",
            use_hypothesis_file=True,
            engine_id="tx-regime-transition-intraday",
            hypothesis_fields={
                "regime_spec": {
                    "id": "test-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/test-daily.yaml",
                },
                "regime_eligibility": {
                    "applicable": [
                        {"transition": "BullTransitionConfirmed", "allowed_position": "long"},
                        {"transition": "BearTransitionConfirmed", "allowed_position": "short"},
                    ],
                    "all_other_or_uncertain": "cash",
                },
            },
            regime_spec=regime_spec,
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["transition"], "BearTransitionConfirmed")
        self.assertEqual(trade["regime_sequence"], ["Bull", "Bear", "Bear"])
        self.assertEqual(trade["execution_date"], "2026-08-10")
        self.assertEqual(trade["entry_price"], 101.0)
        self.assertEqual(trade["exit_price"], 100.0)
        self.assertEqual(trade["end_of_day_position"], 0)

    def test_regime_shock_flip_waits_for_0915_confirmation_before_short_entry(self):
        trading_days = [date(2026, 8, day) for day in range(3, 9)]
        day_prices = [
            (trading_day, 100.0, 100.0, close)
            for trading_day, close in zip(trading_days, (100, 102, 104, 106, 108, 80))
        ]
        signal_bars = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 100.0 - 11.0 * (index + 1) / 30
            elif index == 30:
                close = 88.0
            else:
                close = 80.0
            signal_bars.append(
                {
                    "open": previous,
                    "high": max(previous, close),
                    "low": min(previous, close),
                    "close": close,
                    "volume": 1.0,
                }
            )
            previous = close
        flat_bars = [
            {"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1.0}
            for _ in range(300)
        ]
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }
        hypothesis_fields = {
            "regime_spec": {
                "id": "test-daily-two-dimensional",
                "version": "1.0.0",
                "path": "rules/market-regime/test-daily.yaml",
            },
            "regime_eligibility": {
                "applicable": [
                    {
                        "direction": "Bull",
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_position": "short",
                    }
                ],
                "forbidden": ["Bear", "Sideway", "uncertain"],
                "signal_conflict": "cash",
                "missing_prior_complete_regime": "cash",
            },
        }
        parameters = {
            "mechanism": "regime_shock_flip_opening_confirmation",
            "minimum_prior_us_observations": 2,
            "minimum_prior_night_observations": 2,
            "strong_move_lookback_observations": 3,
            "strong_move_percentile": 0.80,
            "maximum_calendar_gap_days": 4,
            "require_equity_direction_agreement": True,
            "require_vix_confirmation": True,
            "observation_minutes": 30,
            "require_opening_direction_agreement": True,
            "require_break_of_completed_night_extreme": True,
            "exit_on_close_back_inside_night_range": True,
            "emergency_stop_opening_range_multiple": 0.50,
            "take_profit": "none",
            "end_of_day_flat": True,
        }
        us_rows = [
            {"date": "2026-08-03", "sp500_close": 100, "nasdaq_close": 200, "vix_close": 20, "observation_status": "complete"},
            {"date": "2026-08-04", "sp500_close": 101, "nasdaq_close": 202, "vix_close": 19, "observation_status": "complete"},
            {"date": "2026-08-05", "sp500_close": 102, "nasdaq_close": 204, "vix_close": 18, "observation_status": "complete"},
            {"date": "2026-08-06", "sp500_close": 104, "nasdaq_close": 208, "vix_close": 17, "observation_status": "complete"},
            {"date": "2026-08-07", "sp500_close": 90, "nasdaq_close": 180, "vix_close": 25, "observation_status": "complete"},
        ]
        night_rows = {
            "2026-08-04": {"open": 100, "high": 102, "low": 99, "close": 101},
            "2026-08-05": {"open": 100, "high": 103, "low": 99, "close": 102},
            "2026-08-06": {"open": 100, "high": 104, "low": 99, "close": 103},
            "2026-08-07": {"open": 100, "high": 101, "low": 90, "close": 90},
        }

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-bull-regime-shock-flip-short-test",
            parameters,
            day_prices,
            evaluation_start="2026-08-08",
            evaluation_end="2026-08-08",
            use_hypothesis_file=True,
            engine_id="tx-global-risk-night-response-intraday",
            minute_bars_by_date={
                trading_day.isoformat(): signal_bars if trading_day == trading_days[-1] else flat_bars
                for trading_day in trading_days
            },
            night_rows_by_date=night_rows,
            us_rows=us_rows,
            hypothesis_fields=hypothesis_fields,
            regime_spec=regime_spec,
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["regime_information_date"], "2026-08-07")
        self.assertEqual(trade["regime_direction"], "Bull")
        self.assertEqual(trade["information_cutoff"], "2026-08-08T09:15:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-08T09:16:00+08:00")
        self.assertEqual(trade["exit_reason"], "day_close")
        self.assertEqual(trade["end_of_day_position"], 0)

    def test_intraday_mechanism_reports_only_the_configured_evaluation_window(self):
        flat_day = [
            {"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1.0}
            for _ in range(300)
        ]
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-intraday-evaluation-window-test",
            {
                "mechanism": "compression_breakout_continuation",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_balance_to_prior_day_range_ratio": 0.20,
                    "breakout_bar_minimum_volume_to_prior_median_ratio": 1.20,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 60,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [
                (date(2026, 8, 3), 100, 100, 200),
                (date(2026, 8, 4), 100, 100, 200),
                (date(2026, 8, 5), 100, 100, 200),
            ],
            evaluation_start="2026-08-05",
            evaluation_end="2026-08-05",
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={
                "2026-08-03": flat_day,
                "2026-08-04": flat_day,
                "2026-08-05": flat_day,
            },
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            artifact["result"]["sample"],
            {"start": "2026-08-05", "end": "2026-08-05", "observations": 1},
        )

    def test_intraday_compression_breakout_confirms_on_close_and_enters_next_open(self):
        def linear_day(start_price, end_price):
            bars = []
            previous = float(start_price)
            for index in range(300):
                close = float(start_price) + (float(end_price) - float(start_price)) * (index + 1) / 300
                bars.append(
                    {
                        "open": previous,
                        "high": max(previous, close),
                        "low": min(previous, close),
                        "close": close,
                        "volume": 1.0,
                    }
                )
                previous = close
            return bars

        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 100.0 + 8.0 * (index + 1) / 30
                volume = 1.0
            elif index == 30:
                close = 110.0
                volume = 2.0
            elif index == 31:
                close = 111.0
                volume = 1.0
            elif index == 32:
                close = 112.0
                volume = 1.0
            else:
                close = 112.0
                volume = 1.0
            signal_day.append(
                {
                    "open": previous,
                    "high": max(previous, close),
                    "low": min(previous, close),
                    "close": close,
                    "volume": volume,
                }
            )
            previous = close

        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-compression-breakout-test",
            {
                "mechanism": "compression_breakout_continuation",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_balance_to_prior_day_range_ratio": 0.20,
                    "breakout_bar_minimum_volume_to_prior_median_ratio": 1.20,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 2,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [
                (date(2026, 8, 3), 100, 150, 200),
                (date(2026, 8, 4), 100, 108, 112),
            ],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={
                "2026-08-03": linear_day(100, 200),
                "2026-08-04": signal_day,
            },
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "ok")
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], "2026-08-04")
        self.assertEqual(trade["information_cutoff"], "2026-08-04T09:16:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-04T09:17:00+08:00")
        self.assertEqual(trade["entry_price"], 110.0)
        self.assertEqual(trade["exit_timestamp"], "2026-08-04T09:18:00+08:00")
        self.assertEqual(trade["exit_price"], 112.0)
        self.assertEqual(trade["exit_reason"], "maximum_holding")
        self.assertEqual(trade["end_of_day_position"], 0)
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
        engine_sources = [
            item for item in artifact["evidence"] if item["type"] == "engine_source"
        ]
        self.assertEqual(len(engine_sources), 2)
        self.assertEqual(
            {Path(item["path"]).name for item in engine_sources},
            {"backtest.py", "intraday_mechanisms.py"},
        )
        expected_source_hash = hashlib.sha256(
            "|".join(item["sha256"] for item in engine_sources).encode("utf-8")
        ).hexdigest()
        self.assertEqual(
            artifact["input_fingerprint"]["engine_source_sha256"],
            expected_source_hash,
        )

    def test_intraday_trailing_stop_tightens_and_gap_exits_at_next_open(self):
        prior_day = [
            {
                "open": 100.0 if index == 0 else 100.0 + 100.0 * index / 300,
                "high": 100.0 + 100.0 * (index + 1) / 300,
                "low": 100.0 + 100.0 * index / 300,
                "close": 100.0 + 100.0 * (index + 1) / 300,
                "volume": 1.0,
            }
            for index in range(300)
        ]
        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                bar = {"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1.0}
            elif index == 30:
                bar = {"open": 100.0, "high": 110.0, "low": 100.0, "close": 110.0, "volume": 2.0}
            elif index == 31:
                bar = {"open": 110.0, "high": 112.0, "low": 110.0, "close": 112.0, "volume": 1.0}
            elif index == 32:
                bar = {"open": 108.0, "high": 109.0, "low": 107.0, "close": 108.0, "volume": 1.0}
            else:
                bar = {"open": previous, "high": previous, "low": previous, "close": previous, "volume": 1.0}
            signal_day.append(bar)
            previous = float(bar["close"])

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-compression-trailing-stop-test",
            {
                "mechanism": "compression_breakout_continuation",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_balance_to_prior_day_range_ratio": 0.20,
                    "breakout_bar_minimum_volume_to_prior_median_ratio": 1.20,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.0,
                    "trailing_stop_atr_multiple": 1.0,
                    "maximum_holding_minutes": 10,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [
                (date(2026, 8, 3), 100, 150, 200),
                (date(2026, 8, 4), 100, 100, 108),
            ],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["exit_timestamp"], "2026-08-04T09:18:00+08:00")
        self.assertEqual(trade["exit_price"], 108.0)
        self.assertEqual(trade["exit_reason"], "trailing_stop_gap")
        self.assertGreater(trade["final_stop_price"], trade["initial_stop_price"])
        self.assertTrue(trade["trailing_stop_never_loosened"])

    def test_intraday_reentry_requires_reset_and_stops_after_two_round_trips(self):
        prior_day = []
        previous = 100.0
        for index in range(300):
            close = 100.0 + 100.0 * (index + 1) / 300
            prior_day.append(
                {"open": previous, "high": close, "low": previous, "close": close, "volume": 1.0}
            )
            previous = close

        signal_day = []
        previous = 100.0
        signal_closes = {30: 110.0, 61: 120.0, 92: 130.0}
        entry_closes = {31: 111.0, 62: 121.0, 93: 131.0}
        for index in range(300):
            if index in signal_closes:
                close = signal_closes[index]
                volume = 2.0
            elif index in entry_closes:
                close = entry_closes[index]
                volume = 1.0
            elif index < 30:
                close = 100.0
                volume = 1.0
            elif index < 61:
                close = 110.0
                volume = 1.0
            elif index < 92:
                close = 120.0
                volume = 1.0
            else:
                close = 130.0
                volume = 1.0
            signal_day.append(
                {
                    "open": previous,
                    "high": max(previous, close),
                    "low": min(previous, close),
                    "close": close,
                    "volume": volume,
                }
            )
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-compression-two-entry-test",
            {
                "mechanism": "compression_breakout_continuation",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_balance_to_prior_day_range_ratio": 0.20,
                    "breakout_bar_minimum_volume_to_prior_median_ratio": 1.20,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 1,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [(date(2026, 8, 3), 100, 150, 200), (date(2026, 8, 4), 100, 100, 130)],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual(len(trades), 2)
        self.assertEqual(trades[0]["entry_timestamp"], "2026-08-04T09:17:00+08:00")
        self.assertEqual(trades[1]["entry_timestamp"], "2026-08-04T09:48:00+08:00")
        self.assertEqual(artifact["result"]["metrics"]["maximum_daily_round_trips_observed"], 2)
        self.assertEqual(artifact["result"]["metrics"]["round_trip_limit_violations"], 0)

    def test_intraday_daily_loss_limit_blocks_second_entry(self):
        prior_day = []
        previous = 100.0
        for index in range(300):
            close = 100.0 + 100.0 * (index + 1) / 300
            prior_day.append(
                {"open": previous, "high": close, "low": previous, "close": close, "volume": 1.0}
            )
            previous = close
        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close, volume, low = 100.0, 1.0, 100.0
            elif index == 30:
                close, volume, low = 110.0, 2.0, 100.0
            elif index == 31:
                close, volume, low = 100.0, 1.0, 100.0
            elif index < 61:
                close, volume, low = 100.0, 1.0, 100.0
            elif index == 61:
                close, volume, low = 120.0, 2.0, 100.0
            else:
                close, volume, low = 120.0, 1.0, 120.0
            signal_day.append(
                {
                    "open": previous,
                    "high": max(previous, close),
                    "low": min(previous, close, low),
                    "close": close,
                    "volume": volume,
                }
            )
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-compression-daily-loss-test",
            {
                "mechanism": "compression_breakout_continuation",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_balance_to_prior_day_range_ratio": 0.20,
                    "breakout_bar_minimum_volume_to_prior_median_ratio": 1.20,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 5,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.10,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [(date(2026, 8, 3), 100, 150, 200), (date(2026, 8, 4), 100, 100, 120)],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(len(artifact["result"]["round_trip_log"]), 1)
        self.assertEqual(artifact["result"]["metrics"]["daily_loss_limit_blocks"], 1)

    def test_intraday_chop_filter_blocks_breakout_after_back_and_forth_market(self):
        prior_day = []
        previous = 100.0
        for index in range(300):
            close = 100.0 + 100.0 * (index + 1) / 300
            prior_day.append(
                {"open": previous, "high": close, "low": previous, "close": close, "volume": 1.0}
            )
            previous = close
        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 110.0 if index % 2 else 100.0
                volume = 1.0
            elif index == 30:
                close = 111.0
                volume = 2.0
            else:
                close = 111.0
                volume = 1.0
            signal_day.append(
                {
                    "open": previous,
                    "high": max(previous, close),
                    "low": min(previous, close),
                    "close": close,
                    "volume": volume,
                }
            )
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-compression-chop-filter-test",
            {
                "mechanism": "compression_breakout_continuation",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_balance_to_prior_day_range_ratio": 0.20,
                    "breakout_bar_minimum_volume_to_prior_median_ratio": 1.20,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 5,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [(date(2026, 8, 3), 100, 150, 200), (date(2026, 8, 4), 100, 100, 111)],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 0)
        self.assertGreater(artifact["result"]["metrics"]["chop_filter_blocks"], 0)

    def test_intraday_failed_breakout_reverses_only_after_close_returns_inside_balance(self):
        prior_day = []
        previous = 100.0
        for index in range(300):
            close = 100.0 + 100.0 * (index + 1) / 300
            prior_day.append({"open": previous, "high": close, "low": previous, "close": close, "volume": 1.0})
            previous = close
        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 100.0 + 10.0 * (index + 1) / 30
            elif index == 30:
                close = 112.0
            elif index == 31:
                close = 106.0
            elif index == 32:
                close = 105.0
            else:
                close = 105.0
            signal_day.append({"open": previous, "high": max(previous, close), "low": min(previous, close), "close": close, "volume": 1.0})
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-failed-breakout-test",
            {
                "mechanism": "failed_breakout_reversal",
                "mechanism_parameters": {
                    "balance_lookback_minutes": 30,
                    "maximum_failure_confirmation_bars": 5,
                    "reentry_inside_balance_required": True,
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 1,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [(date(2026, 8, 3), 100, 150, 200), (date(2026, 8, 4), 100, 110, 104)],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["information_cutoff"], "2026-08-04T09:17:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-04T09:18:00+08:00")
        self.assertEqual(trade["entry_price"], 106.0)

    def test_intraday_trend_pullback_enters_only_after_completed_resume_confirmation(self):
        prior_day = []
        previous = 100.0
        for index in range(300):
            close = 100.0 + 100.0 * (index + 1) / 300
            prior_day.append({"open": previous, "high": close, "low": previous, "close": close, "volume": 1.0})
            previous = close
        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 60:
                close = 100.0 + 60.0 * (index + 1) / 60
            elif index < 70:
                close = 160.0 - 15.0 * (index - 59) / 10
            elif index == 70:
                close = 155.0
            elif index == 71:
                close = 156.0
            else:
                close = 156.0
            signal_day.append({"open": previous, "high": max(previous, close), "low": min(previous, close), "close": close, "volume": 1.0})
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-trend-pullback-test",
            {
                "mechanism": "trend_pullback_continuation",
                "mechanism_parameters": {
                    "trend_lookback_minutes": 60,
                    "minimum_trend_directional_efficiency": 0.40,
                    "pullback_lookback_minutes": 10,
                    "minimum_pullback_fraction": 0.25,
                    "maximum_pullback_fraction": 0.60,
                    "resume_confirmation": "close_beyond_preceding_bar_extreme",
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 1,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [(date(2026, 8, 3), 100, 150, 200), (date(2026, 8, 4), 100, 160, 156)],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["information_cutoff"], "2026-08-04T09:56:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-04T09:57:00+08:00")
        self.assertEqual(trade["entry_price"], 155.0)

    def test_intraday_overnight_alignment_uses_prior_only_night_context_then_day_confirmation(self):
        def flat_day(value):
            return [
                {"open": value, "high": value, "low": value, "close": value, "volume": 1.0}
                for _ in range(300)
            ]

        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 100.0 + 5.0 * (index + 1) / 30
            elif index == 30:
                close = 106.0
            elif index == 31:
                close = 107.0
            else:
                close = 107.0
            signal_day.append({"open": previous, "high": max(previous, close), "low": min(previous, close), "close": close, "volume": 1.0})
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-overnight-alignment-test",
            {
                "mechanism": "overnight_aligned_day_breakout_continuation",
                "mechanism_parameters": {
                    "minimum_prior_night_observations": 2,
                    "overnight_absolute_return_percentile": 0.70,
                    "opening_window_minutes": 30,
                    "require_opening_return_same_direction": True,
                    "trigger": "first_close_beyond_opening_range_in_overnight_direction",
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 1,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [
                (date(2026, 8, 3), 100, 100, 200),
                (date(2026, 8, 4), 100, 100, 200),
                (date(2026, 8, 5), 100, 100, 200),
                (date(2026, 8, 6), 100, 105, 107),
            ],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={
                "2026-08-03": flat_day(100.0),
                "2026-08-04": flat_day(100.0),
                "2026-08-05": flat_day(100.0),
                "2026-08-06": signal_day,
            },
            night_rows_by_date={
                "2026-08-03": {"open": 100, "high": 101, "low": 100, "close": 101, "volume": 1000},
                "2026-08-04": {"open": 100, "high": 102, "low": 100, "close": 102, "volume": 1000},
                "2026-08-05": {"open": 100, "high": 105, "low": 100, "close": 105, "volume": 1000},
            },
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["night_context_date"], "2026-08-05")
        self.assertEqual(trade["night_reference_count"], 2)
        self.assertFalse(trade["night_reference_includes_current"])
        self.assertEqual(trade["information_cutoff"], "2026-08-06T09:16:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-06T09:17:00+08:00")

    def test_intraday_overnight_rejection_trades_in_day_direction_after_completed_break(self):
        def flat_day(value):
            return [{"open": value, "high": value, "low": value, "close": value, "volume": 1.0} for _ in range(300)]

        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 100.0 - 5.0 * (index + 1) / 30
            elif index == 30:
                close = 94.0
            elif index == 31:
                close = 93.0
            else:
                close = 93.0
            signal_day.append({"open": previous, "high": max(previous, close), "low": min(previous, close), "close": close, "volume": 1.0})
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-overnight-rejection-test",
            {
                "mechanism": "overnight_rejection_day_reversal",
                "mechanism_parameters": {
                    "minimum_prior_night_observations": 2,
                    "overnight_absolute_return_percentile": 0.70,
                    "opening_window_minutes": 30,
                    "require_opening_return_opposite_direction": True,
                    "minimum_opening_to_overnight_absolute_return_ratio": 0.25,
                    "trigger": "first_close_beyond_opening_range_in_day_direction",
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 1,
                    "final_entry_time": "12:00",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [
                (date(2026, 8, 3), 100, 100, 200),
                (date(2026, 8, 4), 100, 100, 200),
                (date(2026, 8, 5), 100, 100, 200),
                (date(2026, 8, 6), 100, 95, 93),
            ],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={
                "2026-08-03": flat_day(100.0),
                "2026-08-04": flat_day(100.0),
                "2026-08-05": flat_day(100.0),
                "2026-08-06": signal_day,
            },
            night_rows_by_date={
                "2026-08-03": {"open": 100, "high": 101, "low": 100, "close": 101, "volume": 1000},
                "2026-08-04": {"open": 100, "high": 102, "low": 100, "close": 102, "volume": 1000},
                "2026-08-05": {"open": 100, "high": 105, "low": 100, "close": 105, "volume": 1000},
            },
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["night_context_date"], "2026-08-05")
        self.assertEqual(trade["entry_timestamp"], "2026-08-06T09:17:00+08:00")

    def test_intraday_high_volume_absorption_waits_for_reversal_confirmation(self):
        prior_day = [
            {"open": 100.0, "high": 100.0, "low": 100.0, "close": 100.0, "volume": 1.0}
            for _ in range(300)
        ]
        signal_day = []
        previous = 100.0
        for index in range(300):
            if index < 30:
                close = 100.0 + 10.0 * (index + 1) / 30
                high = max(previous, close)
                low = min(previous, close)
                volume = 1.0
            elif index == 30:
                close = 109.0
                high = 115.0
                low = 108.0
                volume = 3.0
            elif index == 31:
                close = 108.0
                high = previous
                low = close
                volume = 1.0
            else:
                close = 108.0
                high = max(previous, close)
                low = min(previous, close)
                volume = 1.0
            signal_day.append(
                {
                    "open": previous,
                    "high": high,
                    "low": low,
                    "close": close,
                    "volume": volume,
                }
            )
            previous = close

        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-high-volume-absorption-test",
            {
                "mechanism": "high_volume_absorption_reversal",
                "mechanism_parameters": {
                    "reference_lookback_minutes": 30,
                    "minimum_event_volume_to_prior_median_ratio": 2.50,
                    "extension_beyond_reference_required": True,
                    "close_back_inside_reference_required": True,
                    "maximum_confirmation_bars": 3,
                    "confirmation": "close_beyond_event_open_in_reversal_direction",
                },
                "common": {
                    "chop_lookback_minutes": 30,
                    "minimum_directional_efficiency": 0.25,
                    "atr_lookback_minutes": 30,
                    "initial_stop_atr_multiple": 1.50,
                    "trailing_stop_atr_multiple": 2.00,
                    "maximum_holding_minutes": 1,
                    "final_entry_time": "12:15",
                    "maximum_round_trips_per_day": 2,
                    "signal_reset_bars": 5,
                    "daily_loss_limit_prior_day_range_multiple": 0.50,
                    "entry_confirmation": "completed_bar_close",
                    "entry_execution": "next_bar_open",
                    "end_of_day_flat": True,
                },
            },
            [(date(2026, 8, 3), 100, 100, 200), (date(2026, 8, 4), 100, 110, 108)],
            use_hypothesis_file=True,
            engine_id="tx-intraday-mechanism-research",
            minute_bars_by_date={"2026-08-03": prior_day, "2026-08-04": signal_day},
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["information_cutoff"], "2026-08-04T09:17:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-04T09:18:00+08:00")

    def test_same_day_opening_signal_enters_next_bar_and_uses_frozen_holding_exit(self):
        def minute_bars(opening_move, first_held_close, second_held_close):
            bars = []
            previous = 100.0
            for index in range(300):
                if index < 15:
                    close = 100.0 + opening_move * (index + 1) / 15
                elif index == 15:
                    close = first_held_close
                elif index == 16:
                    close = second_held_close
                else:
                    close = second_held_close
                bars.append(
                    {
                        "open": previous,
                        "high": max(previous, close),
                        "low": min(previous, close),
                        "close": close,
                        "volume": 1.0,
                    }
                )
                previous = close
            return bars

        day_prices = [
            (date(2026, 8, 3), 100, 101, 101),
            (date(2026, 8, 4), 100, 102, 102),
            (date(2026, 8, 5), 100, 110, 114),
        ]
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-opening-impulse-15m-continuation",
            {
                "signal_family": "opening_impulse",
                "signal_direction": "continuation",
                "observation_minutes": 15,
                "minimum_prior_observations": 2,
                "feature_percentile": 0.8,
                "exit": {"type": "fixed_holding", "holding_minutes": 2},
            },
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                day.isoformat(): minute_bars(move, held_one, held_two)
                for (day, _open, move_close, _session_close), move, held_one, held_two in zip(
                    day_prices,
                    (1, 2, 10),
                    (101, 102, 112),
                    (101, 102, 114),
                )
            },
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "ok")
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["signal_date"], "2026-08-05")
        self.assertEqual(trade["information_cutoff"], "2026-08-05T09:00:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-05T09:01:00+08:00")
        self.assertEqual(trade["entry_price"], 110.0)
        self.assertEqual(trade["exit_timestamp"], "2026-08-05T09:02:00+08:00")
        self.assertEqual(trade["exit_price"], 114.0)
        self.assertEqual(trade["exit_reason"], "fixed_holding")
        self.assertEqual(trade["end_of_day_position"], 0)
        self.assertEqual(len(artifact["result"]["round_trip_log"]), 1)
        self.assertEqual(artifact["result"]["feature_log"][2]["reference_count"], 2)
        self.assertFalse(
            artifact["result"]["minute_integrity_evidence"]["reference_includes_current"]
        )

    def test_same_day_opening_bull_specialist_uses_prior_complete_day_regime(self):
        def minute_bars(opening_move, held_close):
            bars = []
            previous = 100.0
            for index in range(300):
                close = (
                    100.0 + opening_move * (index + 1) / 15
                    if index < 15
                    else held_close
                )
                bars.append(
                    {
                        "open": previous,
                        "high": max(previous, close),
                        "low": min(previous, close),
                        "close": close,
                        "volume": 1.0,
                    }
                )
                previous = close
            return bars

        trading_days = [date(2026, 8, day) for day in range(3, 9)]
        daily_closes = [100, 102, 104, 106, 108, 90]
        opening_moves = [1, 2, 3, 4, 5, 10]
        day_prices = [
            (trading_day, 100, 100 + opening_move, daily_close)
            for trading_day, opening_move, daily_close in zip(
                trading_days, opening_moves, daily_closes
            )
        ]
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-opening-bull-specialist-test",
            {
                "signal_family": "opening_impulse",
                "signal_direction": "continuation",
                "observation_minutes": 15,
                "minimum_prior_observations": 2,
                "feature_percentile": 0.8,
                "exit": {"type": "day_close"},
            },
            day_prices,
            evaluation_start="2026-08-08",
            evaluation_end="2026-08-08",
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                trading_day.isoformat(): minute_bars(opening_move, 112)
                for trading_day, opening_move in zip(trading_days, opening_moves)
            },
            hypothesis_fields={
                "regime_spec": {
                    "id": "test-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/test-daily.yaml",
                },
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bull",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_position": "long",
                        }
                    ]
                },
            },
            regime_spec=regime_spec,
        )

        self.assertEqual(exit_code, 0)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["regime_information_date"], "2026-08-07")
        self.assertEqual(trade["regime_direction"], "Bull")
        self.assertEqual(
            artifact["result"]["regime_integrity_evidence"],
            {
                "gate_uses_prior_complete_day": True,
                "same_day_regime_use": False,
                "future_regime_use": False,
                "forbidden_or_uncertain_exposure_observations": 0,
            },
        )

    def test_same_day_opening_rejects_a_non_specialist_regime_gate(self):
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }
        with self.assertRaises(BACKTEST.CliError) as raised:
            run_minute_research_cli_fixture(
                "tx-opening-not-a-specialist-test",
                {
                    "signal_family": "opening_impulse",
                    "signal_direction": "continuation",
                    "observation_minutes": 15,
                    "minimum_prior_observations": 2,
                    "feature_percentile": 0.8,
                    "exit": {"type": "day_close"},
                },
                [
                    (date(2026, 8, 3), 100, 101, 101),
                    (date(2026, 8, 4), 100, 102, 102),
                    (date(2026, 8, 5), 100, 103, 103),
                ],
                use_hypothesis_file=True,
                engine_id="tx-same-day-opening-intraday",
                hypothesis_fields={
                    "regime_spec": {
                        "id": "test-daily-two-dimensional",
                        "version": "1.0.0",
                        "path": "rules/market-regime/test-daily.yaml",
                    },
                    "regime_eligibility": {
                        "applicable": [
                            {
                                "direction": "Bull",
                                "volatility": ["Low", "Normal", "High"],
                                "allowed_position": "long",
                            },
                            {
                                "direction": "Bear",
                                "volatility": ["Low", "Normal", "High"],
                                "allowed_position": "short",
                            },
                        ]
                    },
                },
                regime_spec=regime_spec,
            )

        self.assertEqual(raised.exception.error_code, "opening_regime_gate_invalid")

    def test_same_day_opening_bear_specialist_shorts_and_keeps_opposite_signal_cash(self):
        def minute_bars(opening_move, held_close):
            bars = []
            previous = 100.0
            for index in range(300):
                close = (
                    100.0 + opening_move * (index + 1) / 15
                    if index < 15
                    else held_close
                )
                bars.append(
                    {
                        "open": previous,
                        "high": max(previous, close),
                        "low": min(previous, close),
                        "close": close,
                        "volume": 1.0,
                    }
                )
                previous = close
            return bars

        trading_days = [date(2026, 8, day) for day in range(3, 10)]
        daily_closes = [110, 108, 106, 104, 102, 100, 98]
        opening_moves = [1, -2, -3, -4, -5, 10, -12]
        day_prices = [
            (trading_day, 100, 100 + opening_move, daily_close)
            for trading_day, opening_move, daily_close in zip(
                trading_days, opening_moves, daily_closes
            )
        ]
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-opening-bear-specialist-test",
            {
                "signal_family": "opening_impulse",
                "signal_direction": "continuation",
                "observation_minutes": 15,
                "minimum_prior_observations": 2,
                "feature_percentile": 0.8,
                "exit": {"type": "day_close"},
            },
            day_prices,
            evaluation_start="2026-08-08",
            evaluation_end="2026-08-09",
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                trading_day.isoformat(): minute_bars(opening_move, 80)
                for trading_day, opening_move in zip(trading_days, opening_moves)
            },
            hypothesis_fields={
                "regime_spec": {
                    "id": "test-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/test-daily.yaml",
                },
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_position": "short",
                        }
                    ]
                },
            },
            regime_spec=regime_spec,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(
            [item["position"] for item in artifact["result"]["period_log"]],
            [0, -1],
        )
        self.assertEqual(len(artifact["result"]["round_trip_log"]), 1)
        trade = artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["regime_information_date"], "2026-08-08")
        self.assertEqual(trade["regime_direction"], "Bear")

    def test_same_day_opening_protective_exit_uses_stop_first_and_gap_open(self):
        def minute_bars(opening_move, held_bar):
            bars = []
            previous = 100.0
            for index in range(300):
                if index < 15:
                    close = 100.0 + opening_move * (index + 1) / 15
                    bar = {
                        "open": previous,
                        "high": max(previous, close),
                        "low": min(previous, close),
                        "close": close,
                        "volume": 1.0,
                    }
                elif index == 15:
                    bar = dict(held_bar)
                    close = float(bar["close"])
                else:
                    close = previous
                    bar = {
                        "open": previous,
                        "high": previous,
                        "low": previous,
                        "close": previous,
                        "volume": 1.0,
                    }
                bars.append(bar)
                previous = close
            return bars

        day_prices = [
            (date(2026, 8, 3), 100, 101, 101),
            (date(2026, 8, 4), 100, 102, 102),
            (date(2026, 8, 5), 100, 110, 110),
        ]
        common = {
            "signal_family": "opening_impulse",
            "signal_direction": "continuation",
            "observation_minutes": 15,
            "minimum_prior_observations": 2,
            "feature_percentile": 0.8,
            "exit": {"type": "fixed_holding", "holding_minutes": 5},
            "stop_loss_opening_range_multiple": 0.5,
            "take_profit_opening_range_multiple": 0.5,
        }
        prior_bars = {
            "2026-08-03": minute_bars(1, {"open": 101, "high": 101, "low": 101, "close": 101, "volume": 1}),
            "2026-08-04": minute_bars(2, {"open": 102, "high": 102, "low": 102, "close": 102, "volume": 1}),
        }
        _, _, ambiguous = run_minute_research_cli_fixture(
            "tx-opening-protective-ambiguous",
            common,
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                **prior_bars,
                "2026-08-05": minute_bars(
                    10,
                    {"open": 110, "high": 116, "low": 104, "close": 112, "volume": 1},
                ),
            },
        )
        ambiguous_trade = ambiguous["result"]["round_trip_log"][0]
        self.assertEqual(ambiguous_trade["exit_reason"], "stop_loss")
        self.assertEqual(ambiguous_trade["exit_price"], 105.0)

        gap_day_bars = minute_bars(
            10,
            {"open": 110, "high": 110, "low": 110, "close": 110, "volume": 1},
        )
        gap_day_bars[16] = {
            "open": 100,
            "high": 102,
            "low": 99,
            "close": 101,
            "volume": 1,
        }
        _, _, gap = run_minute_research_cli_fixture(
            "tx-opening-protective-gap",
            common,
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                **prior_bars,
                "2026-08-05": gap_day_bars,
            },
        )
        gap_trade = gap["result"]["round_trip_log"][0]
        self.assertEqual(gap_trade["exit_reason"], "stop_loss_gap")
        self.assertEqual(gap_trade["exit_price"], 100.0)

    # --- opening_range_breakout family (Engine 3.6.0) -------------------------------------
    @staticmethod
    def _breakout_parameters(**overrides):
        parameters = {
            "signal_family": "opening_range_breakout",
            "signal_direction": "continuation",
            "observation_minutes": 15,
            "latest_trigger_time": "11:30",
            "stop_rule": "nearer_of_opening_range_opposite_side_and_protective_points",
            "protective_stop_points": 380,
            "exit": {"type": "fixed_time_close", "time": "13:43"},
        }
        parameters.update(overrides)
        return parameters

    @staticmethod
    def _breakout_day(trigger_index=None, trigger_close=None, entry_open=None, post_entry=None, exit_close=120.0):
        """08:46–09:00 range 100..110; closes 105 inside until ``trigger_index``; flat after."""
        bars = []
        for index in range(300):
            if index < 15:
                high, low, close = 110.0, 100.0, 105.0
                bar = {"open": 105.0, "high": high, "low": low, "close": close, "volume": 1.0}
            elif trigger_index is not None and index == trigger_index:
                bar = {"open": 105.0, "high": max(105.0, trigger_close), "low": min(105.0, trigger_close), "close": trigger_close, "volume": 1.0}
            elif trigger_index is not None and index == trigger_index + 1:
                price = entry_open if entry_open is not None else trigger_close
                bar = {"open": price, "high": price, "low": price, "close": price, "volume": 1.0}
            elif trigger_index is not None and post_entry is not None and index == trigger_index + 2:
                bar = dict(post_entry)
            elif index == 297:
                bar = {"open": exit_close, "high": exit_close, "low": exit_close, "close": exit_close, "volume": 1.0}
            elif index > 297:
                bar = {"open": 130.0, "high": 130.0, "low": 130.0, "close": 130.0, "volume": 1.0}
            else:
                price = 105.0 if trigger_index is None or index < trigger_index else (
                    entry_open if entry_open is not None else trigger_close
                )
                bar = {"open": price, "high": price, "low": price, "close": price, "volume": 1.0}
            bars.append(bar)
        return bars

    def test_opening_range_breakout_enters_bar_after_first_close_outside_range_and_exits_at_1343(self):
        day_prices = [
            (date(2026, 8, 3), 100, 105, 105),
            (date(2026, 8, 4), 100, 105, 105),
            (date(2026, 8, 5), 100, 105, 120),
        ]
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-opening-range-breakout-test",
            self._breakout_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                "2026-08-03": self._breakout_day(),
                "2026-08-04": self._breakout_day(trigger_index=15, trigger_close=110.0),  # equals the high: not outside
                "2026-08-05": self._breakout_day(trigger_index=20, trigger_close=111.0, entry_open=112.0),
            },
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "ok")
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["signal_date"], "2026-08-05")
        self.assertEqual(trade["information_cutoff"], "2026-08-05T09:06:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-05T09:07:00+08:00")
        self.assertEqual(trade["entry_price"], 112.0)
        self.assertEqual(trade["stop_price"], 100.0)
        self.assertEqual(trade["exit_timestamp"], "2026-08-05T13:43:00+08:00")
        self.assertEqual(trade["exit_price"], 120.0)
        self.assertEqual(trade["exit_reason"], "fixed_time_close")
        self.assertEqual(trade["net_pnl_points"], 8.0 - 12.0)
        self.assertEqual(trade["end_of_day_position"], 0)
        features = {item["date"]: item for item in artifact["result"]["feature_log"]}
        self.assertFalse(features["2026-08-03"]["triggered"])
        self.assertFalse(features["2026-08-04"]["triggered"])
        self.assertIsNone(features["2026-08-04"]["breakout_trigger_timestamp"])
        self.assertEqual(features["2026-08-05"]["breakout_trigger_clock"], "09:06")
        self.assertIsNone(features["2026-08-05"]["feature_boundary"])
        evidence = artifact["result"]["minute_integrity_evidence"]
        self.assertEqual(evidence["signal_contract"], "TXFR1")
        self.assertTrue(evidence["entry_uses_next_bar_open"])
        self.assertEqual(evidence["breakout_latest_trigger_time"], "11:30")
        self.assertEqual(evidence["fixed_exit_time"], "13:43")
        self.assertEqual(artifact["result"]["metrics"]["end_of_day_open_position_observations"], 0)
        self.assertEqual(artifact["input_fingerprint"]["engine_version"], BACKTEST.ENGINE_VERSION)

    def test_opening_range_breakout_ignores_a_breakout_after_the_latest_trigger_clock(self):
        day_prices = [
            (date(2026, 8, 3), 100, 105, 105),
            (date(2026, 8, 4), 100, 105, 105),
            (date(2026, 8, 5), 100, 105, 105),
        ]
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-opening-range-breakout-late-test",
            self._breakout_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                "2026-08-03": self._breakout_day(),
                "2026-08-04": self._breakout_day(trigger_index=164, trigger_close=99.0),  # 11:30 close below the low
                "2026-08-05": self._breakout_day(trigger_index=165, trigger_close=99.0),  # 11:31: too late
            },
        )

        self.assertEqual(exit_code, 0)
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual([item["signal_date"] for item in trades], ["2026-08-04"])
        self.assertEqual(trades[0]["direction"], "short")
        self.assertEqual(trades[0]["information_cutoff"], "2026-08-04T11:30:00+08:00")
        self.assertEqual(trades[0]["entry_timestamp"], "2026-08-04T11:31:00+08:00")
        self.assertEqual(trades[0]["stop_price"], 110.0)
        features = {item["date"]: item for item in artifact["result"]["feature_log"]}
        self.assertFalse(features["2026-08-05"]["triggered"])
        self.assertIsNone(features["2026-08-05"]["breakout_trigger_timestamp"])

    def test_opening_range_breakout_stop_uses_the_nearer_of_range_side_and_protective_points(self):
        day_prices = [
            (date(2026, 8, 3), 100, 105, 105),
            (date(2026, 8, 4), 100, 105, 105),
        ]
        # entry 112; range low 100 is 12 points away, protective 5 points is nearer -> stop 107
        _, _, points_artifact = run_minute_research_cli_fixture(
            "tx-opening-range-breakout-points-stop",
            self._breakout_parameters(protective_stop_points=5),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                "2026-08-03": self._breakout_day(),
                "2026-08-04": self._breakout_day(
                    trigger_index=20,
                    trigger_close=111.0,
                    entry_open=112.0,
                    post_entry={"open": 112.0, "high": 113.0, "low": 106.0, "close": 108.0, "volume": 1.0},
                ),
            },
        )
        trade = points_artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["stop_price"], 107.0)
        self.assertEqual(trade["exit_reason"], "stop_loss")
        self.assertEqual(trade["exit_price"], 107.0)
        self.assertEqual(trade["exit_timestamp"], "2026-08-04T09:08:00+08:00")

        # same bars with 380 protective points -> range low 100 is nearer; low 106 does not touch it
        _, _, range_artifact = run_minute_research_cli_fixture(
            "tx-opening-range-breakout-range-stop",
            self._breakout_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                "2026-08-03": self._breakout_day(),
                "2026-08-04": self._breakout_day(
                    trigger_index=20,
                    trigger_close=111.0,
                    entry_open=112.0,
                    post_entry={"open": 112.0, "high": 113.0, "low": 106.0, "close": 108.0, "volume": 1.0},
                ),
            },
        )
        trade = range_artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["stop_price"], 100.0)
        self.assertEqual(trade["exit_reason"], "fixed_time_close")

        # gap through the stop fills at the bar open, never at the stop price
        _, _, gap_artifact = run_minute_research_cli_fixture(
            "tx-opening-range-breakout-gap-stop",
            self._breakout_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                "2026-08-03": self._breakout_day(),
                "2026-08-04": self._breakout_day(
                    trigger_index=20,
                    trigger_close=111.0,
                    entry_open=112.0,
                    post_entry={"open": 95.0, "high": 96.0, "low": 94.0, "close": 95.0, "volume": 1.0},
                ),
            },
        )
        trade = gap_artifact["result"]["round_trip_log"][0]
        self.assertEqual(trade["exit_reason"], "stop_loss_gap")
        self.assertEqual(trade["exit_price"], 95.0)

    def test_opening_range_breakout_bear_specialist_shorts_breakdowns_and_keeps_breakouts_cash(self):
        trading_days = [date(2026, 8, day) for day in range(3, 9)]
        daily_closes = [100, 98, 96, 94, 92, 90]
        day_prices = [
            (trading_day, 100, 105, daily_close)
            for trading_day, daily_close in zip(trading_days, daily_closes)
        ]
        regime_spec = {
            "regime_spec_id": "test-daily-two-dimensional",
            "version": "1.0.0",
            "dimensions": {
                "direction": {
                    "close_sma_window": 2,
                    "return_lookback": 1,
                    "bull": {"minimum_return": 0.01},
                    "bear": {"maximum_return": -0.01},
                },
                "volatility": {
                    "realized_window": 2,
                    "annualization_periods": 252,
                    "trailing_reference_window": 2,
                    "reference_includes_current": False,
                    "low_percentile": 0.30,
                    "high_percentile": 0.70,
                },
            },
        }
        minute_bars_by_date = {day.isoformat(): self._breakout_day() for day in trading_days}
        minute_bars_by_date["2026-08-07"] = self._breakout_day(trigger_index=30, trigger_close=111.0, entry_open=112.0)
        minute_bars_by_date["2026-08-08"] = self._breakout_day(trigger_index=30, trigger_close=99.0, entry_open=98.0, exit_close=90.0)
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-opening-range-breakout-bear-specialist",
            self._breakout_parameters(),
            day_prices,
            evaluation_start="2026-08-07",
            evaluation_end="2026-08-08",
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date=minute_bars_by_date,
            hypothesis_fields={
                "regime_spec": {
                    "id": "test-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/test-daily.yaml",
                },
                "regime_eligibility": {
                    "applicable": [
                        {
                            "direction": "Bear",
                            "volatility": ["Low", "Normal", "High"],
                            "allowed_position": "short",
                        }
                    ]
                },
            },
            regime_spec=regime_spec,
        )

        self.assertEqual(exit_code, 0)
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual([item["signal_date"] for item in trades], ["2026-08-08"])
        trade = trades[0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["regime_information_date"], "2026-08-07")
        self.assertEqual(trade["regime_direction"], "Bear")
        self.assertEqual(trade["entry_price"], 98.0)
        self.assertEqual(trade["stop_price"], 110.0)
        self.assertEqual(trade["exit_price"], 90.0)
        features = {item["date"]: item for item in artifact["result"]["feature_log"]}
        self.assertEqual(features["2026-08-07"]["raw_position"], 1)
        self.assertEqual(features["2026-08-07"]["position_after_regime_gate"], 0)
        self.assertEqual(
            artifact["result"]["regime_integrity_evidence"],
            {
                "gate_uses_prior_complete_day": True,
                "same_day_regime_use": False,
                "future_regime_use": False,
                "forbidden_or_uncertain_exposure_observations": 0,
            },
        )

    def test_opening_range_breakout_rejects_percentile_thresholds_and_other_exits(self):
        day_prices = [
            (date(2026, 8, 3), 100, 105, 105),
            (date(2026, 8, 4), 100, 105, 105),
        ]
        for label, parameters in (
            ("percentile", self._breakout_parameters(feature_percentile=0.8, minimum_prior_observations=2)),
            ("day_close_exit", self._breakout_parameters(exit={"type": "day_close"})),
            ("exit_before_trigger", self._breakout_parameters(exit={"type": "fixed_time_close", "time": "11:00"})),
            ("missing_stop_rule", self._breakout_parameters(stop_rule=None)),
            ("range_multiple", self._breakout_parameters(stop_loss_opening_range_multiple=0.5)),
            ("reversal", self._breakout_parameters(signal_direction="reversal")),
            ("impulse_with_fixed_time", {
                "signal_family": "opening_impulse",
                "signal_direction": "continuation",
                "observation_minutes": 15,
                "minimum_prior_observations": 2,
                "feature_percentile": 0.8,
                "exit": {"type": "fixed_time_close", "time": "13:43"},
            }),
        ):
            with self.subTest(label), self.assertRaises(BACKTEST.CliError) as raised:
                run_minute_research_cli_fixture(
                    f"tx-opening-range-breakout-invalid-{label}",
                    parameters,
                    day_prices,
                    use_hypothesis_file=True,
                    engine_id="tx-same-day-opening-intraday",
                    minute_bars_by_date={day.isoformat(): self._breakout_day() for day, *_ in day_prices},
                )
            self.assertEqual(raised.exception.error_code, "opening_hypothesis_invalid")

    # --- settlement_day_closing_continuation family (Engine 3.7.0) --------------------------
    @staticmethod
    def _settlement_parameters(**overrides):
        parameters = {
            "signal_family": "settlement_day_closing_continuation",
            "signal_direction": "continuation",
            "observation_minutes": 255,
            "trading_day_filter": "monthly_settlement_day",
            "stop_rule": "protective_points",
            "protective_stop_points": 5,
            "exit": {"type": "fixed_time_close", "time": "13:30"},
        }
        parameters.update(overrides)
        return parameters

    @staticmethod
    def _settlement_day(session_open=100.0, close_1300=110.0, entry_open=None, post_entry=None, exit_1330=120.0):
        """Bar 0 opens at ``session_open``; bars 0..254 (08:46–13:00) close at ``close_1300``; bar 255 is 13:01."""
        bars = []
        for index in range(300):
            if index == 0:
                lo, hi = min(session_open, close_1300), max(session_open, close_1300)
                bar = {"open": session_open, "high": hi, "low": lo, "close": close_1300, "volume": 1.0}
            elif index < 255:
                bar = {"open": close_1300, "high": close_1300, "low": close_1300, "close": close_1300, "volume": 1.0}
            elif index == 255:
                price = entry_open if entry_open is not None else close_1300
                bar = {"open": price, "high": price, "low": price, "close": price, "volume": 1.0}
            elif index == 256 and post_entry is not None:
                bar = dict(post_entry)
            elif index == 284:
                bar = {"open": exit_1330, "high": exit_1330, "low": exit_1330, "close": exit_1330, "volume": 1.0}
            elif index > 284:
                bar = {"open": 999.0, "high": 999.0, "low": 999.0, "close": 999.0, "volume": 1.0}
            else:
                price = entry_open if entry_open is not None else close_1300
                bar = {"open": price, "high": price, "low": price, "close": price, "volume": 1.0}
            bars.append(bar)
        return bars

    def test_settlement_closing_continuation_trades_only_the_third_wednesday_from_1301_to_1330(self):
        # August 2026: the third Wednesday is 2026-08-19.
        trading_days = [date(2026, 8, 17), date(2026, 8, 18), date(2026, 8, 19), date(2026, 8, 20)]
        day_prices = [(day, 100, 110, 110) for day in trading_days]
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-settlement-closing-continuation-test",
            self._settlement_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                day.isoformat(): self._settlement_day(entry_open=111.0) for day in trading_days
            },
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "ok")
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual([item["signal_date"] for item in trades], ["2026-08-19"])
        trade = trades[0]
        self.assertEqual(trade["direction"], "long")
        self.assertEqual(trade["information_cutoff"], "2026-08-19T13:00:00+08:00")
        self.assertEqual(trade["entry_timestamp"], "2026-08-19T13:01:00+08:00")
        self.assertEqual(trade["entry_price"], 111.0)
        self.assertEqual(trade["stop_price"], 106.0)
        self.assertEqual(trade["exit_timestamp"], "2026-08-19T13:30:00+08:00")
        self.assertEqual(trade["exit_price"], 120.0)
        self.assertEqual(trade["exit_reason"], "fixed_time_close")
        self.assertEqual(trade["net_pnl_points"], 9.0 - 12.0)
        self.assertEqual(trade["end_of_day_position"], 0)
        features = {item["date"]: item for item in artifact["result"]["feature_log"]}
        for other in ("2026-08-17", "2026-08-18", "2026-08-20"):
            self.assertFalse(features[other]["settlement_day"])
            self.assertFalse(features[other]["triggered"])
            self.assertEqual(features[other]["raw_position"], 0)
        self.assertTrue(features["2026-08-19"]["settlement_day"])
        self.assertIsNone(features["2026-08-19"]["feature_boundary"])
        self.assertEqual(features["2026-08-19"]["feature_strength"], 10.0)
        evidence = artifact["result"]["minute_integrity_evidence"]
        self.assertEqual(evidence["trading_day_filter"], "monthly_settlement_day")
        self.assertEqual(evidence["trading_day_filter_cash_observations"], 3)
        self.assertEqual(evidence["monthly_settlement_days_in_calendar"], 1)
        self.assertEqual(evidence["fixed_exit_time"], "13:30")
        self.assertEqual(
            evidence["signal_information_cutoff"],
            "monthly_settlement_day_completed_session_direction_at_frozen_observation_end",
        )
        self.assertEqual(artifact["result"]["metrics"]["round_trips"], 1)
        self.assertEqual(artifact["result"]["metrics"]["end_of_day_open_position_observations"], 0)
        self.assertEqual(artifact["input_fingerprint"]["engine_version"], BACKTEST.ENGINE_VERSION)

    def test_settlement_closing_continuation_shorts_a_down_session_and_stops_before_1330(self):
        trading_days = [date(2026, 8, 18), date(2026, 8, 19)]
        day_prices = [(day, 110, 100, 100) for day in trading_days]
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-settlement-closing-continuation-short",
            self._settlement_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                "2026-08-18": self._settlement_day(session_open=110.0, close_1300=100.0),
                "2026-08-19": self._settlement_day(
                    session_open=110.0,
                    close_1300=100.0,
                    entry_open=99.0,
                    post_entry={"open": 100.0, "high": 106.0, "low": 99.0, "close": 105.0, "volume": 1.0},
                    exit_1330=80.0,
                ),
            },
        )
        self.assertEqual(exit_code, 0)
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual(len(trades), 1)
        trade = trades[0]
        self.assertEqual(trade["direction"], "short")
        self.assertEqual(trade["entry_price"], 99.0)
        self.assertEqual(trade["stop_price"], 104.0)
        self.assertEqual(trade["exit_timestamp"], "2026-08-19T13:02:00+08:00")
        self.assertEqual(trade["exit_price"], 104.0)
        self.assertEqual(trade["exit_reason"], "stop_loss")
        self.assertEqual(trade["net_pnl_points"], -5.0 - 12.0)

    def test_settlement_closing_continuation_stays_cash_when_1300_close_equals_the_open(self):
        trading_days = [date(2026, 8, 18), date(2026, 8, 19)]
        day_prices = [(day, 100, 100, 100) for day in trading_days]
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-settlement-closing-continuation-flat",
            self._settlement_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={
                day.isoformat(): self._settlement_day(session_open=100.0, close_1300=100.0) for day in trading_days
            },
        )
        self.assertEqual(exit_code, 0)
        self.assertEqual(artifact["result"]["round_trip_log"], [])
        features = {item["date"]: item for item in artifact["result"]["feature_log"]}
        self.assertTrue(features["2026-08-19"]["settlement_day"])
        self.assertFalse(features["2026-08-19"]["triggered"])

    def test_settlement_closing_continuation_moves_to_the_next_trading_day_when_the_third_wednesday_is_closed(self):
        # 2026-08-19 is absent from the verified calendar, so settlement falls on 2026-08-20.
        trading_days = [date(2026, 8, 17), date(2026, 8, 18), date(2026, 8, 20), date(2026, 8, 21)]
        day_prices = [(day, 100, 110, 110) for day in trading_days]
        _, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-settlement-closing-continuation-holiday",
            self._settlement_parameters(),
            day_prices,
            use_hypothesis_file=True,
            engine_id="tx-same-day-opening-intraday",
            minute_bars_by_date={day.isoformat(): self._settlement_day() for day in trading_days},
        )
        self.assertEqual(exit_code, 0)
        trades = artifact["result"]["round_trip_log"]
        self.assertEqual([item["signal_date"] for item in trades], ["2026-08-20"])
        features = {item["date"]: item for item in artifact["result"]["feature_log"]}
        self.assertFalse(features["2026-08-21"]["settlement_day"])
        self.assertEqual(artifact["result"]["minute_integrity_evidence"]["monthly_settlement_days_in_calendar"], 1)

    def test_settlement_closing_continuation_rejects_missing_filter_percentiles_and_breakout_fields(self):
        day_prices = [(date(2026, 8, 18), 100, 110, 110), (date(2026, 8, 19), 100, 110, 110)]
        for label, parameters in (
            ("missing_filter", {k: v for k, v in self._settlement_parameters().items() if k != "trading_day_filter"}),
            ("wrong_filter", self._settlement_parameters(trading_day_filter="every_day")),
            ("percentile", self._settlement_parameters(feature_percentile=0.8, minimum_prior_observations=2)),
            ("latest_trigger", self._settlement_parameters(latest_trigger_time="13:00")),
            ("range_stop_rule", self._settlement_parameters(stop_rule="nearer_of_opening_range_opposite_side_and_protective_points")),
            ("day_close_exit", self._settlement_parameters(exit={"type": "day_close"})),
            ("reversal", self._settlement_parameters(signal_direction="reversal")),
            ("filter_on_breakout", self._breakout_parameters(trading_day_filter="monthly_settlement_day")),
        ):
            with self.subTest(label), self.assertRaises(BACKTEST.CliError) as raised:
                run_minute_research_cli_fixture(
                    f"tx-settlement-closing-continuation-invalid-{label}",
                    parameters,
                    day_prices,
                    use_hypothesis_file=True,
                    engine_id="tx-same-day-opening-intraday",
                    minute_bars_by_date={day.isoformat(): self._settlement_day() for day, *_ in day_prices},
                )
            self.assertEqual(raised.exception.error_code, "opening_hypothesis_invalid")

    def test_monthly_settlement_days_helper_follows_the_third_wednesday_and_holiday_shift(self):
        calendar = ["2026-07-15", "2026-07-16", "2026-08-18", "2026-08-20", "2026-09-16", "2026-10-21"]
        self.assertEqual(
            BACKTEST.monthly_settlement_days(calendar),
            {"2026-07-15", "2026-08-20", "2026-09-16", "2026-10-21"},
        )
        self.assertEqual(BACKTEST.monthly_settlement_days([]), set())

    def test_run_parser_accepts_research_hypothesis_without_strategy_version(self):
        args = BACKTEST.build_parser().parse_args(
            [
                "run",
                "--hypothesis-file",
                "workspace/research/cycles/example/hypothesis.yaml",
                "--data",
                "TX",
                "--config",
                "config.yaml",
            ]
        )

        self.assertIsNone(args.strategy)
        self.assertIsNone(args.version)
        self.assertEqual(
            args.hypothesis_file,
            "workspace/research/cycles/example/hypothesis.yaml",
        )

    def test_run_accepts_frozen_research_hypothesis_without_strategy_registration(self):
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-research-hypothesis",
            {
                "signal_family": "late_session_volume_momentum",
                "signal_direction": "continuation",
                "minimum_prior_observations": 2,
                "return_percentile": 0.8,
                "volume_share_percentile": 0.7,
            },
            [
                (date(2026, 8, 3), 100, 101, 102),
                (date(2026, 8, 4), 102, 103, 104),
                (date(2026, 8, 5), 104, 105, 106),
                (date(2026, 8, 6), 106, 107, 108),
            ],
            use_hypothesis_file=True,
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(artifact["subject_type"], "research_hypothesis")
        self.assertEqual(artifact["strategy_id"], "tx-research-hypothesis")
        self.assertEqual(artifact["strategy_version"], "0.1.0")
        self.assertIsNone(artifact["strategy_stage"])
        self.assertEqual(artifact["lifecycle_effect"], "none")
        self.assertEqual(artifact["signal_effect"], "none")
        self.assertEqual(artifact["paper_effect"], "none")
        self.assertEqual(artifact["risk_effect"], "none")
        self.assertEqual(artifact["broker_effect"], "none")
        self.assertEqual(artifact["live_effect"], "none")
        self.assertEqual(artifact["evidence"][0]["type"], "research_hypothesis")
        self.assertEqual(
            artifact["input_fingerprint"]["subject_sha256"],
            artifact["evidence"][0]["sha256"],
        )
        self.assertEqual(
            artifact["input_fingerprint"]["config_sha256"],
            artifact["evidence"][1]["sha256"],
        )
        self.assertEqual(len(artifact["input_fingerprint"]["data_sha256"]), 64)
        self.assertEqual(artifact["input_fingerprint"]["engine_version"], BACKTEST.ENGINE_VERSION)
        self.assertTrue(payload["data"]["formal_strategy_state_unchanged"])

    def test_run_rejects_research_hypothesis_with_any_trading_effect(self):
        with tempfile.TemporaryDirectory() as temporary:
            hypothesis_path = Path(temporary) / "hypothesis.yaml"
            hypothesis_path.write_text(
                yaml.safe_dump(
                    {
                        "research_hypothesis_schema_version": 1,
                        "hypothesis_id": "tx-unsafe-research-hypothesis",
                        "version": "0.1.0",
                        "status": "frozen",
                        "mode": "research",
                        "engine_id": "tx-prior-day-minute-structure-intraday",
                        "signal_effect": "none",
                        "paper_effect": "enabled",
                        "risk_effect": "none",
                        "broker_effect": "none",
                        "live_effect": "none",
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )

            with self.assertRaises(BACKTEST.CliError) as context:
                BACKTEST.command_run(
                    Namespace(
                        strategy=None,
                        version=None,
                        hypothesis_file=str(hypothesis_path),
                        data="TX",
                        config="unused.yaml",
                    )
                )

        self.assertEqual(context.exception.error_code, "research_hypothesis_invalid")

    def test_run_uses_prior_complete_minute_day_and_exits_next_day_at_close(self):
        originals = {
            "LIBRARY": BACKTEST.LIBRARY,
            "MARKET_ROOT": BACKTEST.MARKET_ROOT,
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "SHIOAJI_MINUTE_ROOT": getattr(BACKTEST, "SHIOAJI_MINUTE_ROOT", None),
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            library = root / "strategies"
            market_root = root / "daily"
            minute_root = root / "minute"
            run_root = root / "runs"
            strategy_id = "tx-prior-day-late-session-volume-momentum"
            strategy_dir = library / strategy_id
            strategy_dir.mkdir(parents=True)
            (strategy_dir / "0.1.0.yaml").write_text(
                yaml.safe_dump(
                    {
                        "candidate": {
                            "stage": "idea",
                            "engine_id": "tx-prior-day-minute-structure-intraday",
                            "market": {"product": "TX", "session": "day", "frequency": "1m"},
                            "parameters": {
                                "signal_family": "late_session_volume_momentum",
                                "minimum_prior_observations": 2,
                                "return_percentile": 0.8,
                                "volume_share_percentile": 0.7,
                            },
                        }
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            config_path = root / "config.yaml"
            config_path.write_text(
                yaml.safe_dump(
                    {
                        "start_date": "2026-08-03",
                        "end_date": "2026-08-06",
                        "session": "day",
                        "cost_points_per_side": 6,
                        "annualization_periods": 252,
                        "point_value_twd": 200,
                    }
                ),
                encoding="utf-8",
            )

            daily_product = market_root / "TX"
            daily_product.mkdir(parents=True)
            daily_rows = [
                {
                    "date": day,
                    "contract_date": "202608",
                    "trading_session": "position",
                    "open": 100,
                    "max": 120,
                    "min": 90,
                    "close": 110,
                    "volume": 1000,
                }
                for day in ("2026-08-03", "2026-08-04", "2026-08-05", "2026-08-06")
            ]
            daily_data_path = daily_product / "calendar.jsonl"
            daily_data_path.write_text(
                "\n".join(json.dumps(item, sort_keys=True) for item in daily_rows) + "\n",
                encoding="utf-8",
            )
            (daily_product / "calendar.manifest.json").write_text(
                json.dumps(
                    {
                        "data_path": rf"C:\source\TX\{daily_data_path.name}",
                        "sha256": BACKTEST.file_hash(daily_data_path),
                    }
                ),
                encoding="utf-8",
            )

            minute_product = minute_root / "TX"
            minute_product.mkdir(parents=True)
            minute_rows = []
            day_specs = (
                (date(2026, 8, 3), 0.01, 2.25, 100.0, 101.0),
                (date(2026, 8, 4), 0.02, 27 / 7, 100.0, 102.0),
                (date(2026, 8, 5), 0.03, 6.0, 100.0, 103.0),
                (date(2026, 8, 6), 0.00, 1.0, 100.0, 120.0),
            )
            coverage = {}
            for trading_day, late_return, late_volume, session_open, session_close in day_specs:
                start = datetime.combine(
                    trading_day,
                    datetime.min.time(),
                    tzinfo=BACKTEST.TAIPEI,
                ).replace(hour=8, minute=46)
                late_base = session_close / (1 + late_return) if late_return else session_close
                for index in range(300):
                    close = late_base
                    if index == 299:
                        close = session_close
                    minute_rows.append(
                        {
                            "source": "shioaji",
                            "dataset": "FuturesKbars1m",
                            "product": "TX",
                            "contract": "TXFR1",
                            "continuous_contract": True,
                            "research_role": "signal_source",
                            "signal_eligible": True,
                            "trading_date": trading_day.isoformat(),
                            "session": "day",
                            "timestamp": (start + timedelta(minutes=index)).isoformat(),
                            "open": session_open if index == 0 else close,
                            "high": max(session_open, close),
                            "low": min(session_open, close),
                            "close": close,
                            "volume": late_volume if index >= 270 else 1.0,
                        }
                    )
                coverage[trading_day.isoformat()] = {
                    "status": "complete",
                    "expected_bar_count": 300,
                    "observed_bar_count": 300,
                    "missing_bar_count": 0,
                }
            minute_data_path = minute_product / "snapshot.jsonl"
            minute_data_path.write_text(
                "\n".join(json.dumps(item, sort_keys=True) for item in minute_rows) + "\n",
                encoding="utf-8",
            )
            minute_manifest_path = minute_product / "snapshot.manifest.json"
            minute_manifest = {
                "schema_version": "1",
                "snapshot_id": "test-snapshot",
                "source": "shioaji",
                "dataset": "FuturesKbars1m",
                "product": "TX",
                "requested_start": "2026-08-03",
                "requested_end": "2026-08-06",
                "data_start": "2026-08-03",
                "data_end": "2026-08-06",
                "contract_coverage": {
                    "TXFR1": {
                        "role": "signal_source",
                        "signal_eligible": True,
                        "requires_complete_day": True,
                        "dates": coverage,
                    }
                },
                "data_path": rf"C:\source\TX\{minute_data_path.name}",
                "sha256": BACKTEST.file_hash(minute_data_path),
                "immutable": True,
                "read_only": True,
                "account_queries": False,
                "subscribe_trade": False,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            }
            minute_manifest_path.write_text(
                json.dumps(minute_manifest, sort_keys=True),
                encoding="utf-8",
            )
            (minute_product / "latest-index.json").write_text(
                json.dumps(
                    {
                        "schema_version": "1",
                        "source": "shioaji",
                        "dataset": "FuturesKbars1m",
                        "product": "TX",
                        "snapshots": [
                            {
                                "snapshot_id": "test-snapshot",
                                "requested_start": "2026-08-03",
                                "requested_end": "2026-08-06",
                                "manifest_path": rf"C:\source\TX\{minute_manifest_path.name}",
                                "manifest_sha256": BACKTEST.file_hash(minute_manifest_path),
                                "data_path": rf"C:\source\TX\{minute_data_path.name}",
                                "data_sha256": BACKTEST.file_hash(minute_data_path),
                            }
                        ],
                    },
                    sort_keys=True,
                ),
                encoding="utf-8",
            )

            BACKTEST.LIBRARY = library
            BACKTEST.MARKET_ROOT = market_root
            BACKTEST.SHIOAJI_MINUTE_ROOT = minute_root
            BACKTEST.RUN_ROOT = run_root
            try:
                payload, exit_code = BACKTEST.command_run(
                    Namespace(
                        strategy=strategy_id,
                        version="0.1.0",
                        data="TX",
                        config=str(config_path),
                    )
                )
                artifact = json.loads(
                    Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
                )
            finally:
                BACKTEST.LIBRARY = originals["LIBRARY"]
                BACKTEST.MARKET_ROOT = originals["MARKET_ROOT"]
                BACKTEST.RUN_ROOT = originals["RUN_ROOT"]
                if originals["SHIOAJI_MINUTE_ROOT"] is None:
                    delattr(BACKTEST, "SHIOAJI_MINUTE_ROOT")
                else:
                    BACKTEST.SHIOAJI_MINUTE_ROOT = originals["SHIOAJI_MINUTE_ROOT"]

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["metrics"]["round_trips"], 1)
        self.assertAlmostEqual(payload["data"]["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(artifact["result"]["trade_log"][0]["signal_date"], "2026-08-05")
        self.assertEqual(artifact["result"]["trade_log"][0]["entry_date"], "2026-08-06")
        self.assertEqual(artifact["result"]["period_log"][-1]["end_of_day_position"], 0)

    def test_run_follows_a_rejected_opening_drive_on_the_next_day(self):
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-prior-day-failed-opening-drive-continuation",
            {
                "signal_family": "failed_opening_drive_continuation",
                "minimum_prior_observations": 2,
                "opening_drive_percentile": 0.8,
            },
            (
                (date(2026, 8, 3), 100.0, 101.0, 99.0),
                (date(2026, 8, 4), 100.0, 102.0, 99.0),
                (date(2026, 8, 5), 100.0, 103.0, 99.0),
                (date(2026, 8, 6), 100.0, 100.0, 80.0),
            ),
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["metrics"]["round_trips"], 1)
        self.assertEqual(payload["data"]["metrics"]["short_round_trips"], 1)
        self.assertAlmostEqual(payload["data"]["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(artifact["result"]["trade_log"][0]["signal_date"], "2026-08-05")
        self.assertEqual(artifact["result"]["trade_log"][0]["direction"], "short")
        self.assertEqual(artifact["result"]["period_log"][-1]["end_of_day_position"], 0)

    def test_run_can_freeze_the_opposite_direction_before_oos_validation(self):
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-discovery-informed-late-session-volume-mean-reversion",
            {
                "signal_family": "late_session_volume_momentum",
                "signal_direction": "reversal",
                "minimum_prior_observations": 2,
                "return_percentile": 0.8,
                "volume_share_percentile": 0.7,
            },
            (
                (date(2026, 8, 3), 100.0, 100.0, 101.0),
                (date(2026, 8, 4), 100.0, 100.0, 102.0),
                (date(2026, 8, 5), 100.0, 100.0, 103.0),
                (date(2026, 8, 6), 100.0, 100.0, 80.0),
            ),
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["metrics"]["round_trips"], 1)
        self.assertEqual(payload["data"]["metrics"]["short_round_trips"], 1)
        self.assertAlmostEqual(payload["data"]["metrics"]["total_pnl_points"], 8.0)
        self.assertEqual(artifact["result"]["trade_log"][0]["direction"], "short")

    def test_run_uses_prior_history_but_scores_only_the_evaluation_window(self):
        payload, exit_code, artifact = run_minute_research_cli_fixture(
            "tx-discovery-informed-late-session-volume-mean-reversion",
            {
                "signal_family": "late_session_volume_momentum",
                "signal_direction": "reversal",
                "minimum_prior_observations": 2,
                "return_percentile": 0.8,
                "volume_share_percentile": 0.7,
            },
            (
                (date(2026, 8, 3), 100.0, 100.0, 101.0),
                (date(2026, 8, 4), 100.0, 100.0, 102.0),
                (date(2026, 8, 5), 100.0, 100.0, 103.0),
                (date(2026, 8, 6), 100.0, 100.0, 80.0),
                (date(2026, 8, 7), 100.0, 100.0, 120.0),
            ),
            evaluation_start="2026-08-06",
            evaluation_end="2026-08-06",
        )

        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["metrics"]["round_trips"], 1)
        self.assertEqual(artifact["result"]["sample"]["start"], "2026-08-06")
        self.assertEqual(artifact["result"]["sample"]["end"], "2026-08-06")
        self.assertEqual(artifact["result"]["sample"]["observations"], 1)


class ValidationPolicyV2Tests(unittest.TestCase):
    def evidence(self, walk_returns):
        return {
            "walk_forward": [
                validation_run(f"wf-{index}", value)
                for index, value in enumerate(walk_returns)
            ],
            "parameter_stability": [
                validation_run("param-1", 0.10),
                validation_run("param-2", 0.05),
                validation_run("param-3", -0.01),
            ],
            "cost_stress": [
                validation_run("cost-2", 0.10, cost=2),
                validation_run("cost-4", 0.05, cost=4),
                validation_run("cost-8", -0.02, cost=8),
            ],
        }

    def test_policy_v2_allows_some_negative_windows_and_extreme_cost_failure(self):
        baseline = validation_run("baseline", 0.15)
        checks, decision = BACKTEST.evaluate_validation_v2(
            baseline,
            self.evidence([0.05, -0.02, 0.04, 0.03]),
            policy_v2_plan(),
        )
        self.assertEqual(decision, "validated_candidate")
        stress = next(
            item for item in checks if item["rule"] == "extreme_stress_cost_positive"
        )
        self.assertFalse(stress["passed"])
        self.assertEqual(stress["failure_effect"], "informational")

    def test_policy_v2_rejects_missing_aggregate_edge(self):
        baseline = validation_run("baseline", -0.01)
        _, decision = BACKTEST.evaluate_validation_v2(
            baseline,
            self.evidence([0.05, -0.02, 0.04, 0.03]),
            policy_v2_plan(),
        )
        self.assertEqual(decision, "rejected")

    def test_policy_v2_marks_weak_walk_forward_as_needs_revision(self):
        baseline = validation_run("baseline", 0.15)
        _, decision = BACKTEST.evaluate_validation_v2(
            baseline,
            self.evidence([0.05, -0.02, -0.03, -0.01]),
            policy_v2_plan(),
        )
        self.assertEqual(decision, "needs_revision")

    def test_policy_v2_rejects_missing_required_metric(self):
        baseline = validation_run("baseline", 0.15)
        plan = policy_v2_plan()
        plan["required_metrics"] = ["win_rate"]
        checks, decision = BACKTEST.evaluate_validation_v2(
            baseline,
            self.evidence([0.05, -0.02, 0.04, 0.03]),
            plan,
        )
        self.assertEqual(decision, "rejected")
        required = next(
            item for item in checks if item["rule"] == "required_metric_win_rate"
        )
        self.assertFalse(required["passed"])

    def test_policy_v2_supports_total_activity_and_direction_minimums(self):
        plan = policy_v2_plan()
        plan["walk_forward_thresholds"][
            "minimum_total_activity_across_windows"
        ] = 40
        plan["direction_evidence"].update(
            {
                "minimum_long_round_trips": 10,
                "minimum_short_round_trips": 10,
            }
        )
        baseline = validation_run("baseline", 0.15)
        baseline["result"]["metrics"]["long_round_trips"] = 9
        baseline["result"]["metrics"]["short_round_trips"] = 12
        evidence = self.evidence([0.05, 0.04, 0.03, 0.02])
        for run in evidence["walk_forward"]:
            run["result"]["metrics"]["round_trips"] = 8
        checks, decision = BACKTEST.evaluate_validation_v2(
            baseline,
            evidence,
            plan,
        )
        self.assertEqual(decision, "needs_revision")
        total_activity = next(
            item
            for item in checks
            if item["rule"] == "minimum_total_walk_forward_activity"
        )
        long_direction = next(
            item for item in checks if item["rule"] == "minimum_long_round_trips"
        )
        self.assertEqual(total_activity["actual"], 32)
        self.assertFalse(total_activity["passed"])
        self.assertFalse(long_direction["passed"])


class PortfolioCompareTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.originals = {
            "ROOT": BACKTEST.ROOT,
            "RUN_ROOT": BACKTEST.RUN_ROOT,
            "PORTFOLIO_COMPARISON_ROOT": BACKTEST.PORTFOLIO_COMPARISON_ROOT,
        }
        self.addCleanup(self.restore_globals)
        BACKTEST.ROOT = self.root
        BACKTEST.RUN_ROOT = self.root / "workspace" / "backtests" / "runs"
        BACKTEST.PORTFOLIO_COMPARISON_ROOT = (
            self.root / "workspace" / "validation" / "portfolio-comparisons"
        )
        BACKTEST.RUN_ROOT.mkdir(parents=True)
        self.market = self.write_json(
            "workspace/data/market.json",
            {"source": "test"},
        )
        self.regime = self.write_yaml(
            "rules/regime.yaml",
            {"regime_spec_id": "test", "version": "1"},
        )
        self.product = self.write_json(
            "rules/product.json",
            {"product_spec_id": "test", "version": "1", "product": "TMF"},
        )
        self.profile = self.write_yaml(
            "rules/profile.yaml",
            {
                "execution_profile_id": "tmf-direct",
                "version": "1.1.0",
                "status": "validated_for_paper_planning",
                "eligible_strategies": [
                    {"strategy_id": "carry", "version": "0.1.0"},
                    {"strategy_id": "shock", "version": "0.1.0"},
                ],
                "accounting": {"point_value_twd": 10},
            },
        )
        self.dates = [
            "2026-07-20",
            "2026-07-21",
            "2026-07-22",
            "2026-07-23",
        ]
        self.run_specs = [
            {
                "role": "incumbent_carry",
                "run_id": "bt-carry",
                "strategy_id": "carry",
                "positions": [1, 0, 1, -1],
                "pnl": [10, 0, -5, 8],
                "contracts": ["202608", None, "202608", "202608"],
            },
            {
                "role": "candidate_shock",
                "run_id": "bt-shock",
                "strategy_id": "shock",
                "positions": [0, 1, -1, -1],
                "pnl": [0, 7, 5, 8],
                "contracts": [None, "202608", "202608", "202608"],
            },
        ]
        for spec in self.run_specs:
            self.write_state(spec["strategy_id"])
            self.write_run(spec)
        self.plan_path = self.write_plan()

    def restore_globals(self):
        for name, value in self.originals.items():
            setattr(BACKTEST, name, value)

    def write_json(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(value, ensure_ascii=False),
            encoding="utf-8",
        )
        return path

    def write_yaml(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return path

    def write_state(self, strategy_id):
        return self.write_json(
            f"strategies/state/{strategy_id}/0.1.0.json",
            {
                "strategy_id": strategy_id,
                "version": "0.1.0",
                "stage": "experimental_paper",
                "portfolio_eligible": True,
            },
        )

    def write_run(self, spec):
        rows = [
            {
                "execution_date": day,
                "position": position,
                "held_contract": contract,
                "net_pnl_points": pnl,
                "end_of_day_position": 0,
            }
            for day, position, contract, pnl in zip(
                self.dates,
                spec["positions"],
                spec["contracts"],
                spec["pnl"],
            )
        ]
        return self.write_json(
            f"workspace/backtests/runs/{spec['run_id']}.json",
            {
                "run_id": spec["run_id"],
                "execution_status": "completed",
                "integrity_failure": None,
                "strategy_id": spec["strategy_id"],
                "strategy_version": "0.1.0",
                "data_product": "TMF",
                "result": {
                    "metrics": {
                        "overnight_exposure_observations": 0,
                        "end_of_day_open_position_observations": 0,
                    },
                    "period_log": rows,
                },
                "evidence": [
                    {
                        "type": "market_manifest",
                        "data_path": str(self.market),
                        "sha256": BACKTEST.file_hash(self.market),
                    },
                    {
                        "type": "regime_spec",
                        "path": str(self.regime),
                        "sha256": BACKTEST.file_hash(self.regime),
                    },
                    {
                        "type": "product_spec",
                        "path": str(self.product),
                        "sha256": BACKTEST.file_hash(self.product),
                    },
                ],
            },
        )

    def plan_value(self):
        run_references = []
        for spec in self.run_specs:
            run_path = (
                self.root
                / "workspace"
                / "backtests"
                / "runs"
                / f"{spec['run_id']}.json"
            )
            state_path = (
                self.root / "strategies" / "state" / spec["strategy_id"] / "0.1.0.json"
            )
            run_references.append(
                {
                    "role": spec["role"],
                    "run_id": spec["run_id"],
                    "strategy_id": spec["strategy_id"],
                    "strategy_version": "0.1.0",
                    "artifact": str(run_path),
                    "sha256": BACKTEST.file_hash(run_path),
                    "lifecycle_state": {
                        "artifact": str(state_path),
                        "sha256": BACKTEST.file_hash(state_path),
                    },
                }
            )
        return {
            "portfolio_comparison_schema_version": 1,
            "plan_id": "portfolio-test",
            "status": "frozen_before_comparison",
            "historical_data_role": "exploratory_only",
            "comparison": {
                "product": "TMF",
                "start_date": self.dates[0],
                "end_date": self.dates[-1],
                "alignment": "exact_common_execution_dates",
                "minimum_common_observations": 4,
            },
            "runs": run_references,
            "execution_profile": {
                "id": "tmf-direct",
                "version": "1.1.0",
                "artifact": str(self.profile),
                "sha256": BACKTEST.file_hash(self.profile),
            },
            "account": {
                "initial_equity_twd": 200000,
                "point_value_twd": 10,
                "estimated_margin_per_contract_twd": 31800,
                "maximum_total_contracts": 1,
                "maximum_margin_utilization": 0.40,
                "maximum_daily_loss_twd": 15000,
                "maximum_drawdown_twd": 40000,
            },
            "scenario_policies": [
                {
                    "scenario_id": "agreement",
                    "policy": "agreement_then_cash",
                    "priority_order": ["carry:0.1.0", "shock:0.1.0"],
                    "primary_for_qualification": True,
                },
                {
                    "scenario_id": "carry_priority",
                    "policy": "priority",
                    "priority_order": ["carry:0.1.0", "shock:0.1.0"],
                    "primary_for_qualification": False,
                },
            ],
            "qualification_gates": {
                "maximum_active_union_pnl_correlation": 0.90,
                "maximum_overlap_ratio_of_active_union": 0.60,
                "minimum_candidate_only_active_days": 1,
                "primary_scenario_total_pnl_must_exceed_incumbent": True,
                "primary_scenario_sharpe_must_not_be_below_incumbent": True,
                "primary_scenario_maximum_drawdown_twd": 30000,
                "primary_scenario_worst_daily_pnl_twd": -15000,
                "maximum_contract_mismatch_days": 0,
                "maximum_daily_total_contracts": 1,
            },
        }

    def write_plan(self, mutate=None):
        value = self.plan_value()
        if mutate is not None:
            mutate(value)
        return self.write_yaml("workspace/plan.yaml", value)

    def command(self):
        return BACKTEST.command_portfolio_compare(
            type(
                "Args",
                (),
                {
                    "runs": "bt-carry,bt-shock",
                    "plan": str(self.plan_path),
                },
            )()
        )

    def test_agreement_policy_uses_signals_not_ex_post_pnl_and_caps_one_contract(self):
        payload, exit_code = self.command()
        self.assertEqual(exit_code, 0)
        self.assertEqual(
            payload["data"]["decision"],
            "qualified_for_portfolio_agent_review",
        )
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )
        daily = artifact["scenario_results"]["agreement"]["daily_log"]
        self.assertIsNone(daily[2]["selected_strategy"])
        self.assertEqual(daily[2]["net_pnl_points"], 0)
        self.assertEqual(daily[3]["selected_strategy"], "carry:0.1.0")
        self.assertEqual(
            artifact["scenario_results"]["agreement"]["metrics"][
                "maximum_daily_total_contracts"
            ],
            1,
        )

    def test_missing_execution_date_fails_closed(self):
        shock = self.run_specs[1]
        shock["positions"] = shock["positions"][:-1]
        shock["pnl"] = shock["pnl"][:-1]
        shock["contracts"] = shock["contracts"][:-1]
        original_dates = self.dates
        self.dates = self.dates[:-1]
        self.write_run(shock)
        self.dates = original_dates
        self.plan_path = self.write_plan()
        with self.assertRaises(BACKTEST.CliError) as context:
            self.command()
        self.assertEqual(
            context.exception.error_code,
            "portfolio_date_alignment_failed",
        )

    def test_overlap_contract_mismatch_fails_closed(self):
        shock = self.run_specs[1]
        shock["contracts"][-1] = "202609"
        self.write_run(shock)
        self.plan_path = self.write_plan()
        with self.assertRaises(BACKTEST.CliError) as context:
            self.command()
        self.assertEqual(
            context.exception.error_code,
            "portfolio_contract_alignment_failed",
        )

    def test_ex_post_best_pnl_policy_is_rejected(self):
        self.plan_path = self.write_plan(
            lambda value: value["scenario_policies"][0].update(
                {"policy": "best_pnl"}
            )
        )
        with self.assertRaises(BACKTEST.CliError) as context:
            self.command()
        self.assertEqual(
            context.exception.error_code,
            "portfolio_scenarios_invalid",
        )

    def test_same_evidence_reuses_immutable_artifact(self):
        first, first_exit = self.command()
        second, second_exit = self.command()
        self.assertEqual(first_exit, 0)
        self.assertEqual(second_exit, 0)
        self.assertEqual(first["data"]["artifact"], second["data"]["artifact"])
        self.assertEqual(first["data"]["sha256"], second["data"]["sha256"])


class OperationalSessionEvidenceTests(unittest.TestCase):
    def test_operational_session_loader_accepts_complete_exchange_session_grid(self):
        trading_date = date(2026, 7, 30)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            evidence_root = root / "workspace" / "data" / "market" / "session-evidence"
            evidence_root.mkdir(parents=True)
            path = evidence_root / "valid.json"
            envelope = operational_session_envelope(trading_date)
            path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
            original_root = BACKTEST.ROOT
            original_evidence_root = BACKTEST.SESSION_EVIDENCE_ROOT
            BACKTEST.ROOT = root
            BACKTEST.SESSION_EVIDENCE_ROOT = evidence_root
            try:
                loaded, loaded_path, loaded_hash = BACKTEST.load_operational_session_evidence(
                    str(path),
                    product="TMF",
                    as_of=trading_date,
                )
            finally:
                BACKTEST.ROOT = original_root
                BACKTEST.SESSION_EVIDENCE_ROOT = original_evidence_root
        self.assertEqual(loaded["data"]["contracts"][0]["first_bar_at"], "2026-07-30T08:45:00+08:00")
        self.assertEqual(loaded["data"]["contracts"][0]["last_bar_at"], "2026-07-30T13:44:00+08:00")
        self.assertEqual(loaded_path, path.resolve())
        self.assertRegex(loaded_hash, r"^[a-f0-9]{64}$")

    def test_operational_session_loader_accepts_sparse_traded_bars_for_next_month(self):
        trading_date = date(2026, 7, 30)
        def load(value):
            temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup)
            root=Path(temporary.name);evidence_root=root/"workspace/data/market/session-evidence";evidence_root.mkdir(parents=True)
            path=evidence_root/"evidence.json";path.write_text(json.dumps(value,ensure_ascii=False),encoding="utf-8")
            original_root,original_evidence_root=BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT
            BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT=root,evidence_root
            try: return BACKTEST.load_operational_session_evidence(str(path),product="TMF",as_of=trading_date)[0]
            finally: BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT=original_root,original_evidence_root
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            evidence_root = root / "workspace" / "data" / "market" / "session-evidence"
            evidence_root.mkdir(parents=True)
            path = evidence_root / "sparse-next.json"
            envelope = operational_session_envelope(trading_date, sparse_next=True)
            path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
            original_root, original_evidence_root = BACKTEST.ROOT, BACKTEST.SESSION_EVIDENCE_ROOT
            BACKTEST.ROOT, BACKTEST.SESSION_EVIDENCE_ROOT = root, evidence_root
            try:
                loaded, _, _ = BACKTEST.load_operational_session_evidence(str(path), product="TMF", as_of=trading_date)
            finally:
                BACKTEST.ROOT, BACKTEST.SESSION_EVIDENCE_ROOT = original_root, original_evidence_root
        self.assertEqual(loaded["data"]["contracts"][0]["bar_count"], 300)
        self.assertEqual(loaded["data"]["contracts"][1]["bar_count"], 30)
        rows = BACKTEST.append_operational_day_session([], loaded)
        self.assertTrue(BACKTEST.term_structure_series(rows, "day")[0]["complete"])
        complete_front = BACKTEST.front_series(
            BACKTEST.append_operational_day_session([], operational_session_envelope(trading_date)), "day"
        )
        sparse_front = BACKTEST.front_series(rows, "day")
        self.assertEqual(sparse_front, complete_front)
        self.assertEqual(sparse_front[0]["contract"], "202608")
        tie=operational_session_envelope(trading_date,sparse_next=True)
        near_volume=tie["data"]["contracts"][0]["volume"]
        for bar in tie["data"]["contracts"][1]["bars"]: bar["volume"]=near_volume/len(tie["data"]["contracts"][1]["bars"])
        refresh_operational_session_hashes(tie)
        tie_front=BACKTEST.front_series(BACKTEST.append_operational_day_session([],load(tie)),"day")
        self.assertEqual(tie_front[0]["contract"],"202608")
        full_dominant=operational_session_envelope(trading_date)
        for bar in full_dominant["data"]["contracts"][1]["bars"]: bar["volume"]=10000.0
        refresh_operational_session_hashes(full_dominant)
        dominant_front=BACKTEST.front_series(BACKTEST.append_operational_day_session([],load(full_dominant)),"day")
        self.assertEqual(dominant_front[0]["contract"],"202609")

    def test_validated_operational_session_builds_eligible_day_observation(self):
        trading_date = date(2026, 7, 30)
        envelope = operational_session_envelope(trading_date)
        rows = BACKTEST.append_operational_day_session([], envelope)

        curve = BACKTEST.term_structure_series(rows, "day")

        self.assertEqual(len(curve), 1)
        self.assertTrue(curve[0]["complete"])
        self.assertTrue(curve[0]["operational_contract_identity_verified"])
        self.assertIsNone(curve[0]["near_open_interest"])
        curve[0]["verified_last_trading_day"] = "2026-08-19"
        curve[0]["trading_days_to_last_trading_day"] = 10
        previous = {
            **curve[0],
            "date": "2026-07-29",
            "operational_contract_identity_verified": False,
            "near_open_interest": 1000,
            "open_by_contract": {"202608": 21900.0},
            "high_by_contract": {"202608": 22000.0},
            "low_by_contract": {"202608": 21800.0},
            "close_by_contract": {"202608": 21950.0},
        }
        previous["verified_last_trading_day"] = "2026-08-19"
        previous["trading_days_to_last_trading_day"] = 11
        records = BACKTEST.build_price_shock_observations(
            [previous, curve[0]],
            reference_observations=10,
            minimum_reference_observations=2,
            shock_percentile=0.9,
            atr_lookback=2,
            minimum_expiry_days=2,
        )
        self.assertTrue(records[-1]["signal_contract_eligible"])
        self.assertTrue(records[-1]["ohlc_complete"])

    def test_operational_session_loader_rejects_missing_minute(self):
        trading_date = date(2026, 7, 30)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            evidence_root = root / "workspace" / "data" / "market" / "session-evidence"
            evidence_root.mkdir(parents=True)
            path = evidence_root / "invalid.json"
            envelope = operational_session_envelope(trading_date)
            envelope["data"]["contracts"][0]["bars"].pop()
            path.write_text(
                json.dumps(envelope, ensure_ascii=False),
                encoding="utf-8",
            )
            original_root = BACKTEST.ROOT
            original_evidence_root = BACKTEST.SESSION_EVIDENCE_ROOT
            BACKTEST.ROOT = root
            BACKTEST.SESSION_EVIDENCE_ROOT = evidence_root
            try:
                with self.assertRaises(BACKTEST.CliError) as raised:
                    BACKTEST.load_operational_session_evidence(
                        str(path),
                        product="TMF",
                        as_of=trading_date,
                    )
            finally:
                BACKTEST.ROOT = original_root
                BACKTEST.SESSION_EVIDENCE_ROOT = original_evidence_root
        self.assertEqual(
            raised.exception.error_code,
            "operational_session_evidence_incomplete",
        )

    def test_operational_session_loader_accepts_one_bounded_interior_gap(self):
        trading_date = date(2026, 7, 30)
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            evidence_root = root / "workspace" / "data" / "market" / "session-evidence"
            evidence_root.mkdir(parents=True)
            path = evidence_root / "bounded-sparse.json"
            envelope = operational_session_envelope(trading_date)
            envelope["data"]["contracts"][0]["bars"].pop(120)
            envelope["data"]["contracts"][0]["bar_coverage"] = "bounded_sparse"
            refresh_operational_session_hashes(envelope)
            path.write_text(json.dumps(envelope, ensure_ascii=False), encoding="utf-8")
            original_root = BACKTEST.ROOT
            original_evidence_root = BACKTEST.SESSION_EVIDENCE_ROOT
            BACKTEST.ROOT = root
            BACKTEST.SESSION_EVIDENCE_ROOT = evidence_root
            try:
                loaded, loaded_path, _ = BACKTEST.load_operational_session_evidence(
                    str(path),
                    product="TMF",
                    as_of=trading_date,
                )
            finally:
                BACKTEST.ROOT = original_root
                BACKTEST.SESSION_EVIDENCE_ROOT = original_evidence_root
        self.assertEqual(loaded["data"]["contracts"][0]["bar_count"], 299)
        self.assertEqual(loaded["data"]["contracts"][0]["bar_coverage"], "bounded_sparse")
        self.assertEqual(loaded_path, path.resolve())

    def test_operational_session_sparse_boundary_rejects_invalid_evidence(self):
        trading_date=date(2026,7,30)
        base=operational_session_envelope(trading_date,sparse_next=True)
        def near_sparse(value): value["data"]["contracts"][0]["bars"].pop()
        def near_two_gaps(value):
            bars=value["data"]["contracts"][0]["bars"];bars.pop(121);bars.pop(120)
            value["data"]["contracts"][0]["bar_coverage"]="bounded_sparse"
        def near_missing_open(value):
            value["data"]["contracts"][0]["bars"].pop(0)
            value["data"]["contracts"][0]["bar_coverage"]="bounded_sparse"
        def near_missing_close(value):
            value["data"]["contracts"][0]["bars"].pop()
            value["data"]["contracts"][0]["bar_coverage"]="bounded_sparse"
        def near_duplicate(value):
            bars=value["data"]["contracts"][0]["bars"];bars.pop(200);bars[121]["timestamp"]=bars[120]["timestamp"]
            value["data"]["contracts"][0]["bar_coverage"]="bounded_sparse"
        def near_reverse(value):
            bars=value["data"]["contracts"][0]["bars"];bars.pop(200);bars[120],bars[121]=bars[121],bars[120]
            value["data"]["contracts"][0]["bar_coverage"]="bounded_sparse"
        def near_outside_grid(value):
            bars=value["data"]["contracts"][0]["bars"];bars.pop(200);bars[120]["timestamp"]="2026-07-30T13:45:00+08:00"
            value["data"]["contracts"][0]["bar_coverage"]="bounded_sparse"
        def next_empty(value): value["data"]["contracts"][1]["bars"].clear()
        def next_duplicate(value): value["data"]["contracts"][1]["bars"][1]["timestamp"]=value["data"]["contracts"][1]["bars"][0]["timestamp"]
        def next_reverse(value): value["data"]["contracts"][1]["bars"][0],value["data"]["contracts"][1]["bars"][1]=value["data"]["contracts"][1]["bars"][1],value["data"]["contracts"][1]["bars"][0]
        def next_late(value): value["data"]["contracts"][1]["bars"][-1]["timestamp"]="2026-07-30T13:45:00+08:00"
        def next_day(value): value["data"]["contracts"][1]["bars"][-1]["timestamp"]="2026-07-31T08:45:00+08:00"
        def nonadjacent(value): value["data"]["contracts"][1].update(delivery_month="202610",canonical_contract="TMF202610")
        def coverage(value): value["data"]["contracts"][1]["bar_coverage"]="complete"
        def next_dominates(value):
            for bar in value["data"]["contracts"][1]["bars"]: bar["volume"]=10000.0
        for name,mutate in (("near_sparse",near_sparse),("near_two_gaps",near_two_gaps),("near_missing_open",near_missing_open),("near_missing_close",near_missing_close),("near_duplicate",near_duplicate),("near_reverse",near_reverse),("near_outside_grid",near_outside_grid),("next_empty",next_empty),("next_duplicate",next_duplicate),("next_reverse",next_reverse),("next_late",next_late),("next_day",next_day),("nonadjacent",nonadjacent),("coverage",coverage),("next_dominates",next_dominates)):
            with self.subTest(name=name),tempfile.TemporaryDirectory() as temp_dir:
                envelope=copy.deepcopy(base);mutate(envelope);refresh_operational_session_hashes(envelope)
                root=Path(temp_dir);evidence_root=root/"workspace/data/market/session-evidence";evidence_root.mkdir(parents=True)
                path=evidence_root/"invalid.json";path.write_text(json.dumps(envelope),encoding="utf-8")
                original_root,original_evidence_root=BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT
                BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT=root,evidence_root
                try:
                    with self.assertRaises(BACKTEST.CliError): BACKTEST.load_operational_session_evidence(str(path),product="TMF",as_of=trading_date)
                finally: BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT=original_root,original_evidence_root
        for name,mutate in (("hash",lambda value:value["data"]["contracts"][1].update(bars_sha256="0"*64)),("aggregate",lambda value:value["data"]["contracts"][1].update(close=1))):
            with self.subTest(name=name),tempfile.TemporaryDirectory() as temp_dir:
                envelope=copy.deepcopy(base);mutate(envelope)
                # Bind the forged field into the outer pair hash so the inner validator must reject it.
                pair=[{key:item[key] for key in ("code","delivery_month","canonical_contract","bar_count","bar_coverage","first_bar_at","last_bar_at","open","high","low","close","volume","bars_sha256")} for item in envelope["data"]["contracts"]]
                envelope["data"]["session_sha256"]=hashlib.sha256(json.dumps(pair,ensure_ascii=False,separators=(",",":"),sort_keys=True).encode()).hexdigest()
                root=Path(temp_dir);evidence_root=root/"workspace/data/market/session-evidence";evidence_root.mkdir(parents=True)
                path=evidence_root/"invalid.json";path.write_text(json.dumps(envelope),encoding="utf-8")
                original_root,original_evidence_root=BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT
                BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT=root,evidence_root
                try:
                    with self.assertRaises(BACKTEST.CliError): BACKTEST.load_operational_session_evidence(str(path),product="TMF",as_of=trading_date)
                finally: BACKTEST.ROOT,BACKTEST.SESSION_EVIDENCE_ROOT=original_root,original_evidence_root


class OfficialUsRiskLoaderTests(unittest.TestCase):
    def test_daily_loader_relocates_cross_platform_manifest_data_path(self):
        with tempfile.TemporaryDirectory() as temporary:
            market_root = Path(temporary)
            product_root = market_root / "TMF"
            product_root.mkdir(parents=True)
            row = {
                "date": "2026-07-30",
                "contract_date": "202608",
                "trading_session": "position",
            }
            data_path = product_root / "snapshot.jsonl"
            data_path.write_text(
                json.dumps(row, sort_keys=True) + "\n",
                encoding="utf-8",
            )
            manifest_path = product_root / "snapshot.manifest.json"
            manifest_path.write_text(
                json.dumps(
                    {
                        "data_path": r"C:\source\workspace\data\snapshot.jsonl",
                        "sha256": BACKTEST.file_hash(data_path),
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.MARKET_ROOT
            BACKTEST.MARKET_ROOT = market_root
            try:
                rows, evidence = BACKTEST.load_market(
                    "TMF",
                    date(2026, 7, 30),
                    date(2026, 7, 30),
                )
            finally:
                BACKTEST.MARKET_ROOT = original_root

        self.assertEqual(rows, [row])
        self.assertEqual(len(evidence), 1)

    def test_loader_verifies_read_only_manifest_and_deduplicates_latest_snapshot(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "US-RISK"
            root.mkdir(parents=True)
            snapshots = []
            for sequence, close in enumerate((100.0, 101.0)):
                data_path = root / f"snapshot-{sequence}.jsonl"
                data_path.write_text(
                    json.dumps(
                        {
                            "date": "2026-07-30",
                            "sp500_close": close,
                            "nasdaq_close": 200.0,
                            "vix_close": 18.0,
                            "observation_status": "complete",
                        },
                        sort_keys=True,
                    )
                    + "\n",
                    encoding="utf-8",
                )
                data_hash = BACKTEST.file_hash(data_path)
                manifest_path = root / f"snapshot-{sequence}.manifest.json"
                manifest = {
                    "schema_version": "1",
                    "source": "official-us-close",
                    "dataset": "GlobalDailyClose",
                    "product": "US-RISK",
                    "series": ["SP500", "NASDAQCOM", "VIX"],
                    "data_path": rf"C:\source\US-RISK\{data_path.name}",
                    "sha256": data_hash,
                    "immutable": True,
                    "read_only": True,
                    "order_effect": "none",
                    "paper_effect": "none",
                    "live_effect": "none",
                    "operational_availability_before_taiwan_open": "UNKNOWN",
                }
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                snapshots.append(
                    {
                        "requested_start": "2026-07-30",
                        "requested_end": "2026-07-30",
                        "manifest_path": rf"C:\source\US-RISK\{manifest_path.name}",
                        "manifest_sha256": BACKTEST.file_hash(manifest_path),
                        "data_path": rf"C:\source\US-RISK\{data_path.name}",
                        "data_sha256": data_hash,
                    }
                )
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "official-us-close",
                        "dataset": "GlobalDailyClose",
                        "product": "US-RISK",
                        "snapshots": snapshots,
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.OFFICIAL_US_RISK_ROOT
            BACKTEST.OFFICIAL_US_RISK_ROOT = root
            try:
                rows, evidence = BACKTEST.load_official_us_risk_market(
                    date(2026, 7, 30),
                    date(2026, 7, 30),
                )
            finally:
                BACKTEST.OFFICIAL_US_RISK_ROOT = original_root

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["sp500_close"], 101.0)
        self.assertEqual(len(evidence), 2)

    def test_institutional_loader_verifies_complete_foreign_directional_identities(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "TX-INSTITUTIONAL"
            root.mkdir(parents=True)
            rows = [
                {
                    "date": "2026-07-30",
                    "market": "futures",
                    "product": "TX",
                    "option_type": None,
                    "investor": "foreign",
                    "long_deal_volume": 12000,
                    "short_deal_volume": 10000,
                    "long_open_interest": 32000,
                    "short_open_interest": 28000,
                    "observation_status": "complete",
                },
                {
                    "date": "2026-07-30",
                    "market": "options",
                    "product": "TXO",
                    "option_type": "call",
                    "investor": "foreign",
                    "long_deal_volume": 80000,
                    "short_deal_volume": 70000,
                    "long_open_interest": 76000,
                    "short_open_interest": 56000,
                    "observation_status": "complete",
                },
                {
                    "date": "2026-07-30",
                    "market": "options",
                    "product": "TXO",
                    "option_type": "put",
                    "investor": "foreign",
                    "long_deal_volume": 60000,
                    "short_deal_volume": 65000,
                    "long_open_interest": 50000,
                    "short_open_interest": 62000,
                    "observation_status": "complete",
                },
            ]
            data_path = root / "snapshot.jsonl"
            data_path.write_text(
                "".join(json.dumps(row, sort_keys=True) + "\n" for row in rows),
                encoding="utf-8",
            )
            data_hash = BACKTEST.file_hash(data_path)
            manifest_path = root / "snapshot.manifest.json"
            manifest = {
                "schema_version": "1",
                "source": "finmind",
                "dataset": "InstitutionalDerivatives",
                "product": "TX-INSTITUTIONAL",
                "investor": "foreign",
                "markets": ["futures", "options"],
                "data_path": rf"C:\source\TX-INSTITUTIONAL\{data_path.name}",
                "sha256": data_hash,
                "immutable": True,
                "read_only": True,
                "order_effect": "none",
                "paper_effect": "none",
                "live_effect": "none",
            }
            manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
            (root / "latest-index.json").write_text(
                json.dumps(
                    {
                        "source": "finmind",
                        "dataset": "InstitutionalDerivatives",
                        "product": "TX-INSTITUTIONAL",
                        "snapshots": [
                            {
                                "requested_start": "2026-07-30",
                                "requested_end": "2026-07-30",
                                "manifest_path": rf"C:\source\TX-INSTITUTIONAL\{manifest_path.name}",
                                "manifest_sha256": BACKTEST.file_hash(manifest_path),
                                "data_path": rf"C:\source\TX-INSTITUTIONAL\{data_path.name}",
                                "data_sha256": data_hash,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            original_root = BACKTEST.INSTITUTIONAL_DERIVATIVES_ROOT
            BACKTEST.INSTITUTIONAL_DERIVATIVES_ROOT = root
            try:
                loaded, evidence = BACKTEST.load_institutional_derivatives_market(
                    date(2026, 7, 30),
                    date(2026, 7, 30),
                )
            finally:
                BACKTEST.INSTITUTIONAL_DERIVATIVES_ROOT = original_root

        self.assertEqual(loaded, rows)
        self.assertEqual(len(evidence), 1)


class ValidationPolicy210Tests(unittest.TestCase):
    """2.1.0 is accepted with the historical gates of 2.0.0 and a bound policy file."""

    def plan(self, version):
        plan = policy_v2_plan()
        plan["validation_policy"]["version"] = version
        return plan

    def evidence(self, walk_returns):
        return {
            "walk_forward": [
                validation_run(f"wf-{index}", value)
                for index, value in enumerate(walk_returns)
            ],
            "parameter_stability": [
                validation_run("param-1", 0.10),
                validation_run("param-2", 0.05),
                validation_run("param-3", -0.01),
            ],
            "cost_stress": [
                validation_run("cost-2", 0.10, cost=2),
                validation_run("cost-4", 0.05, cost=4),
                validation_run("cost-8", -0.02, cost=8),
            ],
        }

    def test_supported_versions_are_the_previous_and_the_active_policy(self):
        self.assertEqual(BACKTEST.SUPPORTED_VALIDATION_POLICY_VERSIONS, ("2.0.0", "2.1.0"))
        active = yaml.safe_load(
            (BACKTEST.ROOT / "rules/active-validation-policy.yaml").read_text(encoding="utf-8")
        )
        self.assertIn(active["version"], BACKTEST.SUPPORTED_VALIDATION_POLICY_VERSIONS)
        result = BACKTEST.command_health(Namespace())
        payload = result[0] if isinstance(result, tuple) else result
        self.assertEqual(
            payload["data"]["validation_policy_versions"], ["legacy-v1", "2.0.0", "2.1.0"]
        )

    def test_policy_2_1_0_record_binds_the_active_policy_file(self):
        record = BACKTEST.resolve_validation_policy(self.plan("2.1.0")["validation_policy"])
        active = yaml.safe_load(
            (BACKTEST.ROOT / "rules/active-validation-policy.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual(record["id"], "strategy-validation-policy")
        self.assertEqual(record["version"], "2.1.0")
        self.assertEqual(record["strategy_role"], "regime_specialist")
        self.assertEqual(record["path"], "rules/validation-policy-2.1.0.yaml")
        self.assertEqual(record["sha256"], active["sha256"])
        self.assertEqual(record["sha256"], BACKTEST.file_hash(BACKTEST.ROOT / record["path"]))
        # 2.0.0 never had a file in rules/: its record stays the Plan's own block.
        legacy = BACKTEST.resolve_validation_policy(self.plan("2.0.0")["validation_policy"])
        self.assertEqual(legacy, self.plan("2.0.0")["validation_policy"])
        self.assertNotIn("sha256", legacy)

    def test_policy_2_1_0_keeps_the_historical_gates_of_2_0_0(self):
        scenarios = (
            (validation_run("baseline", 0.15), [0.05, -0.02, 0.04, 0.03], "validated_candidate"),
            (validation_run("baseline", -0.01), [0.05, -0.02, 0.04, 0.03], "rejected"),
            (validation_run("baseline", 0.15), [0.05, -0.02, -0.03, -0.01], "needs_revision"),
        )
        for baseline, walk, expected in scenarios:
            with self.subTest(expected=expected):
                old_checks, old_decision = BACKTEST.evaluate_validation_v2(
                    baseline, self.evidence(walk), self.plan("2.0.0")
                )
                new_checks, new_decision = BACKTEST.evaluate_validation_v2(
                    baseline, self.evidence(walk), self.plan("2.1.0")
                )
                self.assertEqual(new_decision, expected)
                self.assertEqual(new_decision, old_decision)
                self.assertEqual(new_checks, old_checks)
        # The policy file states the effects the evaluator applies, and nothing else
        # decides a 2.x historical Validation.
        document = yaml.safe_load(
            (BACKTEST.ROOT / "rules/validation-policy-2.1.0.yaml").read_text(encoding="utf-8")
        )
        self.assertEqual(
            {key: document["historical_validation"][key] for key in BACKTEST.VALIDATION_V2_HISTORICAL_EFFECTS},
            BACKTEST.VALIDATION_V2_HISTORICAL_EFFECTS,
        )
        self.assertTrue(
            {item["failure_effect"] for item in old_checks} <= {"rejected", "needs_revision", "informational"}
        )

    def test_other_versions_and_drifted_policy_files_are_refused(self):
        for policy in (
            {"id": "strategy-validation-policy", "version": "2.2.0", "strategy_role": "return_seeking"},
            {"id": "other-policy", "version": "2.1.0", "strategy_role": "return_seeking"},
            "2.1.0",
            None,
        ):
            with self.subTest(policy=policy), self.assertRaises(BACKTEST.CliError) as raised:
                BACKTEST.resolve_validation_policy(policy)
            self.assertEqual(raised.exception.error_code, "validation_policy_unsupported")
        original_root = BACKTEST.VALIDATION_POLICY_ROOT
        source = (BACKTEST.ROOT / "rules/validation-policy-2.1.0.yaml").read_text(encoding="utf-8")
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            BACKTEST.VALIDATION_POLICY_ROOT = root
            try:
                with self.assertRaises(BACKTEST.CliError) as missing:
                    BACKTEST.resolve_validation_policy(self.plan("2.1.0")["validation_policy"])
                self.assertEqual(missing.exception.error_code, "validation_policy_unsupported")
                drifted_file = root / "validation-policy-2.1.0.yaml"
                drifted_file.write_text(
                    source.replace("instability_effect: needs_revision", "instability_effect: rejected"),
                    encoding="utf-8",
                )
                with self.assertRaises(BACKTEST.CliError) as drifted:
                    BACKTEST.resolve_validation_policy(self.plan("2.1.0")["validation_policy"])
                self.assertEqual(drifted.exception.error_code, "validation_policy_unsupported")
                drifted_file.write_text(source, encoding="utf-8")
                record = BACKTEST.resolve_validation_policy(self.plan("2.1.0")["validation_policy"])
                self.assertEqual(record["path"], str(drifted_file))
                self.assertEqual(record["sha256"], BACKTEST.file_hash(drifted_file))
            finally:
                BACKTEST.VALIDATION_POLICY_ROOT = original_root

    def test_command_validate_records_the_2_1_0_policy_binding(self):
        original_run_root = BACKTEST.RUN_ROOT
        original_validation_root = BACKTEST.VALIDATION_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.VALIDATION_ROOT = root / "validation"
            BACKTEST.RUN_ROOT.mkdir()
            failed = {
                "run_id": "bt-failed",
                "execution_status": "failed",
                "strategy_id": "tx-term-structure-carry",
                "strategy_version": "0.1.0",
                "regime_spec_id": "test",
                "regime_spec_version": "1",
                "integrity_failure": {
                    "code": "held_leg_price_missing",
                    "message": "missing",
                    "details": {"valuation_date": "2020-02-19"},
                },
            }
            (BACKTEST.RUN_ROOT / "bt-failed.json").write_text(json.dumps(failed), encoding="utf-8")
            plan = root / "plan.yaml"
            plan.write_text(
                "\n".join(
                    (
                        "strategy_id: tx-term-structure-carry",
                        "strategy_version: 0.1.0",
                        "regime_spec_id: test",
                        "regime_spec_version: '1'",
                        "validation_policy:",
                        "  id: strategy-validation-policy",
                        "  version: 2.1.0",
                        "  strategy_role: return_seeking",
                        "evidence_configs:",
                        "  walk_forward: [missing.yaml]",
                    )
                )
                + "\n",
                encoding="utf-8",
            )
            try:
                payload, exit_code = BACKTEST.command_validate(Namespace(run="bt-failed", plan=str(plan)))
                artifacts = [
                    json.loads(path.read_text(encoding="utf-8"))
                    for path in sorted((root / "validation").glob("*.json"))
                ]
            finally:
                BACKTEST.RUN_ROOT = original_run_root
                BACKTEST.VALIDATION_ROOT = original_validation_root
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["status"], "rejected")
        self.assertEqual(len(artifacts), 1)
        record = artifacts[0]["validation_policy"]
        self.assertEqual(record["version"], "2.1.0")
        self.assertEqual(record["strategy_role"], "return_seeking")
        self.assertEqual(record["path"], "rules/validation-policy-2.1.0.yaml")
        self.assertEqual(len(record["sha256"]), 64)


if __name__ == "__main__":
    unittest.main()
