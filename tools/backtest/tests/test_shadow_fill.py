from contextlib import ExitStack
from datetime import datetime, timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from tools.backtest.bin import backtest
from tools.backtest.lib import sector_leadership_intraday as sector
from tools.backtest.lib import shadow_fill, strategy_api, tmf_paper_candidates as paper
from tools.backtest.tests.test_strategy_api import SECTOR_PARAMETERS, sector_market, study, synthetic_market


def evidence_labels(bars):
    """The operational Session Evidence labels bars by start minute; the study by end minute."""
    return [{**bar, "timestamp": (datetime.fromisoformat(bar["timestamp"]) - timedelta(minutes=1)).isoformat()} for bar in bars]


class ShadowFillParityTests(unittest.TestCase):
    """Every traded study day must reproduce from the evidence-labelled bars."""

    def test_bank_and_fee_fills_match_the_study_on_every_traded_day(self):
        market = synthetic_market()
        minutes = {session["date"]: session["bars"] for session in market["tmf_minutes"]}
        for engine in (paper.BANK, paper.FEE):
            trades = study(engine, market)["round_trip_log"]
            self.assertGreater(len(trades), 2)
            for trade in trades:
                day = trade["entry_date"]
                result = shadow_fill.shadow_fill(engine_id=engine, day=day, side=trade["direction"], bars=evidence_labels(minutes[day]))
                with self.subTest(engine=engine, day=day):
                    self.assertEqual(result["status"], "filled")
                    self.assertEqual(result["fill_program"], "day_flat_fixed_stop_fill")
                    self.assertEqual(result["label_convention"], "source_minute_end_label")
                    for key in ("entry_price", "exit_price", "exit_reason", "entry_source_bar_label", "exit_source_bar_label", "gross_pnl_points", "cost_points", "net_pnl_points"):
                        self.assertEqual(result[key], trade[key], key)
                    self.assertEqual(result["net_pnl_twd"], trade["net_pnl_points"] * 10)
                    self.assertEqual(result["end_of_day_position"], 0)

    def test_sector_fill_matches_the_study_on_every_traded_day(self):
        tmf, rows, tx, tags, minutes = sector_market()
        config = {"status": "frozen", "mode": "research", "purpose": "tmf_provisional_transfer", "product": "TMF", "session": "day", "start_date": "2024-07-29", "evaluation_start_date": "2024-07-29", "end_date": "2026-08-19", "recent_oos_windows": [{"name": "tmf_available", "start": "2024-07-29", "end": "2026-08-19"}], "protective_stop_points": 380, "cost_points_per_side": 6, "earlier_exit_at": "13:43"}
        hypothesis = {"hypothesis_id": "tmf-twse-sector-relative-strength-sideway-reversal-provisional", "version": "0.1.2", "parameters": {key: value for key, value in SECTOR_PARAMETERS.items() if key != "force_flat_at"} | {"force_flat_at": "13:43"}}
        trades = sector.evaluate_sector_relative_reversal_intraday(tmf, rows, [], config, hypothesis, minutes, tx_series=tx, tx_regime_tags=tags)["round_trip_log"]
        sessions = {session["date"]: session["bars"] for session in minutes}
        self.assertGreater(len(trades), 5)
        stops = 0
        for trade in trades:
            day = trade["entry_date"]
            result = shadow_fill.shadow_fill(engine_id=shadow_fill.SECTOR_ENGINE, day=day, side=trade["direction"], bars=evidence_labels(sessions[day]))
            with self.subTest(day=day):
                self.assertEqual(result["status"], "filled")
                self.assertEqual(result["fill_program"], "sector_relative_minute_exit")
                self.assertEqual(result["exit_price"], trade["exit_price_proxy"])
                self.assertEqual(result["gross_pnl_points"], trade["gross_pnl_points"])
                self.assertEqual(result["net_pnl_points"], trade["net_pnl_points"])
                self.assertEqual(result["exit_reason"] == "protective_stop", trade["stop_triggered"])
                self.assertEqual(result["entry_source_bar_label"], "08:46")
                self.assertEqual(result["exit_source_bar_label"] == "13:42", not trade["stop_triggered"])
            stops += trade["stop_triggered"]
        self.assertGreater(stops, 0)


def flat_session(day="2026-10-29", count=300, price=24000.0):
    start = datetime.fromisoformat(day + "T08:45:00+08:00")
    return [{"timestamp": (start + timedelta(minutes=index)).isoformat(), "open": price, "high": price + 5, "low": price - 5, "close": price, "volume": 1} for index in range(count)]


class ShadowFillStatusTests(unittest.TestCase):
    def test_gap_guard_blocks_missing_bars_and_other_engines_are_reported_not_filled(self):
        bars = flat_session()
        blocked = shadow_fill.shadow_fill(engine_id=shadow_fill.SECTOR_ENGINE, day="2026-10-29", side="long", bars=bars, opening_gap_guard={"prior_close": 20000.0, "maximum_directional_gap_return": 0.10})
        self.assertEqual((blocked["status"], blocked["reason"]), ("blocked", "opening_gap_guard"))
        self.assertEqual(blocked["opening_gap_guard"]["opening"], 24000.0)
        allowed = shadow_fill.shadow_fill(engine_id=shadow_fill.SECTOR_ENGINE, day="2026-10-29", side="short", bars=bars, opening_gap_guard={"prior_close": 20000.0, "maximum_directional_gap_return": 0.10})
        self.assertEqual(allowed["status"], "filled")
        self.assertEqual(allowed["net_pnl_points"], -12.0)
        sparse = shadow_fill.shadow_fill(engine_id=shadow_fill.SECTOR_ENGINE, day="2026-10-29", side="long", bars=bars[:-1])
        self.assertEqual((sparse["status"], sparse["reason"]), ("not_observed", "sector_exit_minutes_missing"))
        truncated = shadow_fill.shadow_fill(engine_id=paper.BANK, day="2026-10-29", side="long", bars=bars[:200])
        self.assertEqual((truncated["status"], truncated["reason"]), ("not_observed", "execution_minutes_missing"))
        other = shadow_fill.shadow_fill(engine_id="tx-day-price-shock-night-reversal", day="2026-10-29", side="long", bars=bars)
        self.assertEqual((other["status"], other["reason"]), ("not_supported", "engine_fill_unsupported"))
        for record in (blocked, allowed, sparse, truncated, other):
            self.assertEqual([record[key] for key in ("order_effect", "paper_effect", "risk_effect", "broker_effect", "live_effect")], ["none"] * 5)
        with self.assertRaises(shadow_fill.ShadowFillError):
            shadow_fill.shadow_fill(engine_id=paper.BANK, day="2026-10-29", side="buy", bars=bars)
        with self.assertRaises(shadow_fill.ShadowFillError):
            shadow_fill.shadow_fill(engine_id=paper.BANK, day="2026-10-29", side="long", bars=[{"timestamp": "2026-10-29T08:45:00"}])

    def test_bank_stop_exits_at_the_touching_bar(self):
        bars = flat_session()
        bars[10]["low"] = 24000.0 - 380.0
        bars[10]["close"] = 23700.0
        result = shadow_fill.shadow_fill(engine_id=paper.BANK, day="2026-10-29", side="long", bars=bars)
        self.assertEqual((result["status"], result["exit_reason"], result["exit_price"]), ("filled", "protective_stop", 23620.0))
        self.assertEqual(result["exit_source_bar_label"], "08:56")
        self.assertEqual(result["net_pnl_twd"], -3920.0)


class ShadowFillCommandTests(unittest.TestCase):
    def artifact(self, root, **overrides):
        value = {"schema_version": "1", "signal_id": "sig-0123456789abcdef0123", "strategy_id": "bank", "strategy_version": "0.1.0", "purpose": "paper", "as_of": "2026-10-29", "data_product": "TMF", "raw_signal": "long", "effective_signal": "long", "regime_gate": {"passed": True, "reason": "market_regime_applicable"}, "signal_detail": {"as_of": "2026-10-29", "raw_signal": "long", "decision_reason": "government_net_buy_after_negative_tx_day", "execution_binding": {"execution_date": "2026-10-29", "contract": "202511"}}, "portfolio_decision": False, "risk_approved": False, "execution_authorized": False}
        value.update(overrides)
        directory = root / "2026-10-29"
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / (value["signal_id"] + ".json")
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_command_fills_from_the_artifact_and_near_contract_evidence(self):
        with TemporaryDirectory() as temporary:
            root = Path(temporary)
            path = self.artifact(root)
            envelope = {"data": {"contracts": [{"code": "TMFK5", "delivery_month": "202511", "bars": flat_session()}, {"code": "TMFL5", "delivery_month": "202512", "bars": []}]}}
            strategy = {"engine_id": paper.BANK}
            args = SimpleNamespace(strategy="bank", version="0.1.0", signal_artifact=str(path), session_evidence="workspace/data/market/session-evidence/tmf-2026-10-29-rel.json")
            with ExitStack() as stack:
                stack.enter_context(patch.object(backtest, "SIGNAL_ARTIFACT_ROOT", root))
                stack.enter_context(patch.object(backtest, "load_strategy", lambda *_: (strategy, Path("bank.yaml"), "a" * 64)))
                loader = stack.enter_context(patch.object(backtest, "load_operational_session_evidence", return_value=(envelope, Path("evidence.json"), "b" * 64)))
                result, code = backtest.command_shadow_fill(args)
                self.assertEqual(code, 0)
                self.assertEqual(loader.call_args.kwargs["product"], "TMF")
                self.assertEqual(loader.call_args.kwargs["as_of"].isoformat(), "2026-10-29")
                data = result["data"]
                self.assertEqual((data["strategy_id"], data["effective_signal"], data["fill"]["status"]), ("bank", "long", "filled"))
                self.assertEqual(data["fill"]["net_pnl_points"], -12.0)
                self.assertEqual((data["fill"]["near_contract"], data["fill"]["execution_contract"], data["fill"]["session_evidence_sha256"]), ("TMFK5", "202511", "b" * 64))
                self.assertEqual([data[key] for key in ("portfolio_decision", "risk_approved", "execution_authorized")], [False, False, False])
                self.assertEqual([item["type"] for item in result["evidence"]], ["strategy", "paper_signal_artifact", "operational_session_evidence"])

                envelope["data"]["contracts"][0]["delivery_month"] = "202512"
                mismatch, _ = backtest.command_shadow_fill(args)
                self.assertEqual((mismatch["data"]["fill"]["status"], mismatch["data"]["fill"]["reason"]), ("not_observed", "session_contract_mismatch"))

                self.artifact(root, raw_signal="long", effective_signal="flat", regime_gate={"passed": False, "reason": "market_regime_not_applicable"})
                gated, _ = backtest.command_shadow_fill(args)
                self.assertEqual((gated["data"]["fill"]["status"], gated["data"]["fill"]["reason"]), ("no_entry", "regime_gate:market_regime_not_applicable"))
                self.assertEqual([item["type"] for item in gated["evidence"]], ["strategy", "paper_signal_artifact"])

                self.artifact(root, raw_signal="flat", effective_signal="flat", signal_detail={"as_of": "2026-10-29", "raw_signal": "flat", "decision_reason": "signal_not_triggered"})
                quiet, _ = backtest.command_shadow_fill(args)
                self.assertEqual((quiet["data"]["fill"]["status"], quiet["data"]["fill"]["reason"]), ("no_entry", "signal_not_triggered"))

                for broken in ({"purpose": "research"}, {"strategy_version": "0.2.0"}, {"execution_authorized": True}, {"effective_signal": "buy"}):
                    self.artifact(root, **broken)
                    with self.subTest(broken=broken), self.assertRaises(backtest.CliError) as caught:
                        backtest.command_shadow_fill(args)
                    self.assertEqual(caught.exception.error_code, "shadow_signal_artifact_invalid")
                outside = root.parent / "outside.json"
                outside.write_text("{}", encoding="utf-8")
                with self.assertRaises(backtest.CliError) as caught:
                    backtest.command_shadow_fill(SimpleNamespace(strategy="bank", version="0.1.0", signal_artifact=str(outside), session_evidence="x"))
                self.assertEqual(caught.exception.error_code, "shadow_signal_artifact_path_invalid")


if __name__ == "__main__":
    unittest.main()
