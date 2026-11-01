import hashlib
import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from datetime import date, timedelta
from pathlib import Path

from tools.backtest.lib import bias_check


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "backtest.py"
SPEC = importlib.util.spec_from_file_location("backtest_bias_check_under_test", MODULE_PATH)
BACKTEST = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(BACKTEST)

DAYS = [date(2025, 1, 1) + timedelta(days=index) for index in range(240)]
PRICES = []
_state = 12345
for _ in DAYS:
    _state = (_state * 1103515245 + 12345) % 2**31
    PRICES.append((PRICES[-1] if PRICES else 100.0) + (_state % 21) - 10)
BASE_CONFIG = {
    "start_date": DAYS[0].isoformat(),
    "end_date": DAYS[-1].isoformat(),
    "evaluation_start_date": DAYS[120].isoformat(),
    "evaluation_end_date": DAYS[-1].isoformat(),
}


def sign(value):
    return 1 if value > 0 else -1 if value < 0 else 0


def clean_engine(index, first, last):
    window = PRICES[max(first, index - 5):index]
    return sign(PRICES[index - 1] - sum(window) / len(window)) if len(window) == 5 else 0


def lookahead_engine(index, first, last):
    # Classic shift(-1) bug: today's position reads tomorrow's close.
    return sign(PRICES[index + 1] - PRICES[index]) if index + 1 <= last else 0


def recursive_engine(index, first, last):
    # Expanding mean over everything loaded, so the data start leaks into decisions.
    window = PRICES[first:index]
    return sign(PRICES[index - 1] - sum(window) / len(window)) if window else 0


def fake_run(engine, fingerprint, failing_ends=()):
    def command_run(args):
        config = {**BASE_CONFIG, **args.bias_probe["config_overrides"]}
        if config["end_date"] in failing_ends:
            raise BACKTEST.CliError(4, "held_contract_price_missing", "missing")
        first = DAYS.index(date.fromisoformat(config["start_date"]))
        last = DAYS.index(date.fromisoformat(config["end_date"]))
        evaluation = DAYS.index(date.fromisoformat(config["evaluation_start_date"]))
        args.bias_probe["artifact"] = {
            "input_fingerprint": fingerprint,
            "result": {"period_log": period_log(engine, first, last, evaluation)},
        }
        return {"status": "ok"}, 0

    return command_run


def calendar_engine(index, first, last):
    # Month-end entry needs the next trading date, which is calendar knowledge,
    # not price data; at the data end it declares the row undecidable.
    if index == last:
        return 0, True
    return (1 if DAYS[index + 1].month != DAYS[index].month else 0), False


def period_log(engine, first, last, evaluation):
    rows = []
    for index in range(evaluation, last + 1):
        decided = engine(index, first, last)
        position, undecidable = decided if isinstance(decided, tuple) else (decided, False)
        row = {"execution_date": DAYS[index].isoformat(), "position": position, "net_pnl_points": 1.0}
        if undecidable:
            row["undecidable_at_data_end"] = True
        rows.append(row)
    return rows


class BiasCheckCommandTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        self.originals = {name: getattr(BACKTEST, name) for name in ("RUN_ROOT", "BIAS_CHECK_ROOT", "command_run")}
        BACKTEST.RUN_ROOT = root / "runs"
        BACKTEST.BIAS_CHECK_ROOT = root / "bias-checks"
        BACKTEST.RUN_ROOT.mkdir()
        self.config_path = root / "config.yaml"
        self.config_path.write_text("start_date: 2025-01-01\n", encoding="utf-8")

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(BACKTEST, name, value)
        self.temporary.cleanup()

    def store_run(self, engine, *, tamper=False):
        log = period_log(engine, 0, len(DAYS) - 1, 120)
        if tamper:
            log[-10]["position"] = 99
        run = {
            "run_id": "bt-0123456789abcdef0123",
            "execution_status": "completed",
            "strategy_id": "fake-strategy",
            "strategy_version": "0.1.0",
            "subject_type": "formal_strategy",
            "engine_id": "fake-engine",
            "data_product": "TX",
            "config": BASE_CONFIG,
            "input_fingerprint": {"engine": "fake"},
            "evidence": [
                {
                    "type": "config",
                    "path": str(self.config_path),
                    "sha256": hashlib.sha256(self.config_path.read_bytes()).hexdigest(),
                }
            ],
            "result": {"period_log": log},
        }
        (BACKTEST.RUN_ROOT / f"{run['run_id']}.json").write_text(json.dumps(run), encoding="utf-8")
        return run

    def check(self, engine, **kwargs):
        run = self.store_run(engine, tamper=kwargs.pop("tamper", False))
        BACKTEST.command_run = fake_run(engine, kwargs.pop("fingerprint", run["input_fingerprint"]), **kwargs)
        payload, code = BACKTEST.command_bias_check(
            Namespace(run=run["run_id"], max_cuts=6, start_shift_days="30,90", tail_observations=40)
        )
        self.assertEqual(code, 0)
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertEqual(artifact["decision"], payload["data"]["decision"])
        self.assertFalse(artifact["qualification_authority"])
        return artifact

    def test_clean_engine_passes_every_probe(self):
        artifact = self.check(clean_engine)

        self.assertEqual(artifact["decision"], "passed")
        self.assertEqual(artifact["reproduction"]["status"], "matched")
        self.assertEqual(len(artifact["lookahead"]), 6)
        self.assertTrue(all(item["status"] == "matched" for item in artifact["lookahead"]))
        self.assertEqual([item["status"] for item in artifact["recursive"]], ["matched", "matched"])

    def test_calendar_engine_flagging_its_data_end_row_passes(self):
        artifact = self.check(calendar_engine)

        self.assertEqual(artifact["decision"], "passed")
        excluded = [probe["undecidable_at_data_end_excluded"] for probe in artifact["lookahead"]]
        self.assertTrue(all(item == [probe["cut_date"]] for item, probe in zip(excluded, artifact["lookahead"])))
        self.assertEqual(artifact["settings"]["undecidable_field"], "undecidable_at_data_end")

    def test_engine_reading_tomorrow_fails_lookahead(self):
        artifact = self.check(lookahead_engine)

        self.assertEqual(artifact["decision"], "failed")
        self.assertIn("lookahead_bias_detected", artifact["reasons"])
        mismatch = next(item for item in artifact["lookahead"] if item["status"] == "mismatch")
        self.assertEqual(mismatch["mismatches"]["first_date"], mismatch["cut_date"])

    def test_engine_depending_on_data_start_fails_recursive(self):
        artifact = self.check(recursive_engine)

        self.assertEqual(artifact["decision"], "failed")
        self.assertEqual(artifact["reasons"], ["recursive_dependence_detected"])
        self.assertTrue(all(item["status"] == "matched" for item in artifact["lookahead"]))

    def no_warm_up(self):
        # Evaluation starts with the data, as a product launched on its data start does.
        global BASE_CONFIG
        saved = BASE_CONFIG
        BASE_CONFIG = {**saved, "evaluation_start_date": saved["start_date"]}

        def restore():
            global BASE_CONFIG
            BASE_CONFIG = saved

        self.addCleanup(restore)

    def test_no_warm_up_config_shifts_the_evaluation_window_for_recursive_probes(self):
        self.no_warm_up()
        artifact = self.check(clean_engine)

        self.assertEqual(artifact["decision"], "passed")
        self.assertEqual([item["status"] for item in artifact["recursive"]], ["matched", "matched"])
        self.assertTrue(all(item["evaluation_window_shifted"] for item in artifact["recursive"]))
        self.assertTrue(all(item["start_date"] > BASE_CONFIG["start_date"] for item in artifact["recursive"]))

    def test_no_warm_up_config_still_catches_data_start_dependence(self):
        self.no_warm_up()
        artifact = self.check(recursive_engine)

        self.assertEqual(artifact["decision"], "failed")
        self.assertEqual(artifact["reasons"], ["recursive_dependence_detected"])

    def test_warm_up_config_keeps_the_scored_window_fixed(self):
        artifact = self.check(clean_engine)

        self.assertFalse(any(item["evaluation_window_shifted"] for item in artifact["recursive"]))

    def test_unreproducible_run_is_inconclusive_without_probes(self):
        artifact = self.check(clean_engine, tamper=True)

        self.assertEqual(artifact["decision"], "inconclusive")
        self.assertEqual(artifact["reproduction"]["status"], "decisions_changed")
        self.assertEqual(artifact["lookahead"], [])

    def test_changed_engine_inputs_are_inconclusive(self):
        artifact = self.check(clean_engine, fingerprint={"engine": "edited"})

        self.assertEqual(artifact["decision"], "inconclusive")
        self.assertEqual(artifact["reasons"], ["reproduction_input_fingerprint_changed"])

    def test_failed_probe_blocks_a_pass(self):
        cuts = bias_check.select_cut_dates(
            bias_check.decision_view(period_log(clean_engine, 0, len(DAYS) - 1, 120), "execution_date"), 6
        )
        artifact = self.check(clean_engine, failing_ends=(cuts[0],))

        self.assertEqual(artifact["decision"], "inconclusive")
        self.assertIn("probe_failed", artifact["reasons"])
        self.assertEqual(artifact["lookahead"][0]["error_code"], "held_contract_price_missing")

    def test_rerun_replays_the_same_immutable_artifact(self):
        first = self.check(clean_engine)
        second = self.check(clean_engine)

        self.assertEqual(first["bias_check_id"], second["bias_check_id"])
        self.assertEqual(first["created_at"], second["created_at"])
        self.assertEqual(len(list(BACKTEST.BIAS_CHECK_ROOT.iterdir())), 1)


class BiasProbeRunHookTests(unittest.TestCase):
    def test_probe_overrides_config_dates_and_persists_nothing(self):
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
            "record_trial_summary",
        )
        originals = {name: getattr(BACKTEST, name) for name in names}
        captured = {}
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            fake_path = root / "input.yaml"
            BACKTEST.RUN_ROOT = root / "runs"
            BACKTEST.load_run_subject = lambda _args: (
                {"stage": "idea", "market": {"product": "TX"}, "product_spec": {"id": "test"}},
                fake_path,
                "strategy-hash",
                "tx-slow-trend",
                "0.2.0",
                "formal_strategy",
            )
            BACKTEST.strategy_engine_id = lambda *_args: "tx-trend-following"
            BACKTEST.load_yaml = lambda *_args: (
                {"start_date": "2026-03-01", "end_date": "2026-03-18", "session": "day"},
                fake_path,
                "config-hash",
            )
            BACKTEST.load_regime_spec = lambda _strategy: (None, None, None)
            BACKTEST.load_product_spec = lambda _strategy: (
                {"product_spec_id": "test", "version": "1", "product": "TX"},
                fake_path,
                "product-hash",
            )
            BACKTEST.validate_product_alignment = lambda *_args: None

            def load_market(product, start, end):
                captured["window"] = (start, end)
                return [], [{"type": "market_manifest", "sha256": "market-hash"}]

            BACKTEST.load_market = load_market
            BACKTEST.trend_front_series = lambda *_args: [
                {"date": "2026-03-17", "contract": "202603", "close": 100.0}
            ]
            BACKTEST.apply_contract_expiry_calendar = lambda *_args: None
            BACKTEST.run_trend = lambda *_args: {
                "metrics": {"round_trips": 0},
                "period_log": [{"execution_date": "2026-03-17", "position": 0}],
                "trade_log": [],
                "round_trip_log": [],
                "warnings": [],
            }

            def record_trial_summary(*_args):
                raise AssertionError("bias probes must not be recorded as trials")

            BACKTEST.record_trial_summary = record_trial_summary
            probe = {"config_overrides": {"end_date": "2026-03-17"}}
            try:
                payload, exit_code = BACKTEST.command_run(
                    Namespace(
                        strategy="tx-slow-trend",
                        version="0.2.0",
                        hypothesis_file=None,
                        data="TX",
                        config=str(fake_path),
                        bias_probe=probe,
                    )
                )
            finally:
                for name, value in originals.items():
                    setattr(BACKTEST, name, value)
            persisted = list((root / "runs").glob("*")) if (root / "runs").exists() else []

        self.assertEqual(exit_code, 0)
        self.assertTrue(payload["data"]["bias_probe"])
        self.assertEqual(captured["window"], (date(2026, 3, 1), date(2026, 3, 17)))
        self.assertEqual(probe["artifact"]["config"]["end_date"], "2026-03-17")
        self.assertEqual(probe["artifact"]["result"]["period_log"][0]["position"], 0)
        self.assertEqual(persisted, [])


    def test_probe_reads_the_minute_source_the_run_recorded(self):
        original = BACKTEST.bias_check_source_path
        BACKTEST.bias_check_source_path = lambda path, sha256, label: Path(path)
        try:
            evidence = [
                {"type": "config", "path": "c.yaml", "sha256": "0"},
                {"type": "research_hypothesis", "path": "h.yaml", "sha256": "0"},
            ]
            base = {"subject_type": "research_hypothesis", "data_product": "TMF", "evidence": evidence}
            tick = BACKTEST.bias_check_probe_args({**base, "minute_market_source": "finmind-tick"})
            default = BACKTEST.bias_check_probe_args(base)
        finally:
            BACKTEST.bias_check_source_path = original
        self.assertEqual(tick.minute_source, "finmind-tick")
        self.assertEqual(default.minute_source, "shioaji")


class BiasCheckLibraryTests(unittest.TestCase):
    def test_cut_dates_are_spread_over_decision_changes_after_the_first_quarter(self):
        view = {f"2026-01-{day:02d}": {"position": day % 2} for day in range(1, 29)}

        cuts = bias_check.select_cut_dates(view, 4)

        self.assertEqual(len(cuts), 4)
        self.assertGreaterEqual(min(cuts), "2026-01-08")
        self.assertLess(max(cuts), "2026-01-28")
        self.assertEqual(cuts, sorted(cuts))

    def test_missing_decision_field_counts_as_a_difference(self):
        mismatches = bias_check.compare_decisions(
            {"2026-01-02": {"position": 1, "held_contract": "202601"}},
            {"2026-01-02": {"position": 1}},
            ["2026-01-02"],
        )

        self.assertEqual(mismatches[0]["field"], "held_contract")

    def test_only_the_cut_date_may_be_excluded_as_undecidable(self):
        view = bias_check.decision_view(
            [
                {"date": "2026-01-29", "position": 0, "undecidable_at_data_end": True},
                {"date": "2026-01-30", "position": 0, "undecidable_at_data_end": True},
            ],
            "date",
        )

        self.assertEqual(bias_check.undecidable_cut_dates(view, "2026-01-30"), ["2026-01-30"])
        self.assertEqual(bias_check.undecidable_cut_dates(view, "2026-01-28"), [])
        mismatches = bias_check.compare_decisions({"2026-01-29": {"position": 1}}, view, ["2026-01-29"])
        self.assertEqual([item["field"] for item in mismatches], ["position"])

    def test_period_log_without_unique_dates_is_rejected(self):
        with self.assertRaises(bias_check.BiasCheckError) as raised:
            bias_check.decision_date_key([{"position": 0}, {"position": 1}])

        self.assertEqual(raised.exception.code, "decision_date_key_missing")

    def test_no_checked_recursive_shift_is_inconclusive(self):
        decision, reasons = bias_check.decide(
            reproduction={"status": "matched"},
            lookahead=[{"status": "matched"}],
            recursive=[{"status": "skipped"}],
        )

        self.assertEqual((decision, reasons), ("inconclusive", ["no_recursive_shift_checked"]))


if __name__ == "__main__":
    unittest.main()
