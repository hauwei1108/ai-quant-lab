"""Deterministic, offline Python oracle replay for the Directional Carry golden corpus."""

from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import math
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
BACKTEST_PATH = ROOT / "tools" / "backtest" / "bin" / "backtest.py"
FIXTURE_PATH = ROOT / "tests" / "strategyengine" / "testdata" / "directional_carry_golden.json"


def load_backtest_module():
    spec = importlib.util.spec_from_file_location("ai_quant_lab_backtest_oracle", BACKTEST_PATH)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load oracle source: {BACKTEST_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def constant_tags(rows, _spec, direction="Sideway"):
    return [
        {"date": row["date"], "direction": direction, "volatility": "Normal", "evidence": {}}
        for row in rows
    ]


def build_case_inputs(case, corpus):
    slopes = list(case.get("slopes", [])) + list(case.get("future_slopes", []))
    observations = []
    for index, slope in enumerate(slopes):
        near, next_contract = "202001", "202002"
        if case.get("pair_change_at") is not None and index >= case["pair_change_at"]:
            near, next_contract = "202002", "202003"
        settlements = {near: 1000.0, next_contract: 1000.0 * (1.0 + slope)}
        if case.get("pair_change_at") is not None and index >= case["pair_change_at"]:
            settlements["202001"] = 1000.0
        if case.get("missing_near_settlement_at") == index:
            missing_contract = "202001" if case.get("pair_change_at") is not None and index >= case["pair_change_at"] else near
            settlements.pop(missing_contract, None)
        observations.append(
            {
                "date": f"2020-01-{index + 1:02d}",
                "complete": True,
                "near_open_interest": 5000.0,
                "next_open_interest": 1000.0,
                "volume_ratio": 0.1,
                "monthly_slope": slope,
                "pair": [near, next_contract],
                "near_contract": near,
                "next_contract": next_contract,
                "settlement_by_contract": settlements,
                "expiry_calendar_status": "verified_nominal",
                "verified_last_trading_day": "2020-02-15",
                "trading_days_to_last_trading_day": 20 - index,
            }
        )
    regime = [{"date": item["date"], "close": 1000.0 + index} for index, item in enumerate(observations)]
    parameters = corpus["parameters"]
    strategy = {
        "strategy_id": corpus["engine_id"],
        "engine_id": corpus["engine_id"],
        "strategy_role": "regime_specialist",
        "parameters": {
            "minimum_reference_observations": parameters["minimum_reference_observations"],
            "maximum_next_to_near_volume_ratio": parameters["maximum_next_to_near_volume_ratio"],
            "max_holding_days": parameters["max_holding_days"],
        },
        "parameter_space": {name: [value] for name, value in {
            "reference_observations": parameters["reference_observations"],
            "lower_entry_percentile": parameters["lower_entry_percentile"],
            "upper_entry_percentile": parameters["upper_entry_percentile"],
            "lower_exit_percentile": parameters["lower_exit_percentile"],
            "upper_exit_percentile": parameters["upper_exit_percentile"],
            "minimum_next_to_near_volume_ratio": parameters["minimum_next_to_near_volume_ratio"],
            "minimum_trading_days_to_expiry": 1,
            "max_holding_days": parameters["max_holding_days"],
            "comparison_warmup": parameters["comparison_warmup"],
        }.items()},
        "parameter_constraints": [
            "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
            "lower_entry_percentile + upper_entry_percentile = 1",
            "lower_exit_percentile + upper_exit_percentile = 1",
            "所有滾動分位只使用訊號日前合格觀察",
            "每日只能持有單一明確 near 契約，不以主力契約替換持有契約",
        ],
        "regime_eligibility": {
            "applicable": [{"direction": "Sideway", "volatility": ["Normal"], "allowed_positions": ["long", "short"]}],
            "prohibited": {"direction": ["uncertain"], "volatility": ["uncertain"]},
            "signal_conflict_result": "cash",
            "no_matching_regime_result": "cash",
        },
    }
    config = {**parameters, "minimum_trading_days_to_expiry": 1, "evaluation_start_date": corpus["evaluation_start_date"]}
    return observations, regime, config, strategy


def replay() -> dict[str, object]:
    corpus = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    backtest = load_backtest_module()
    original_tag_regimes = backtest.tag_regimes
    try:
        for case in corpus["cases"]:
            backtest.tag_regimes = lambda rows, spec, direction=case.get("regime_direction", "Sideway"): constant_tags(rows, spec, direction)
            curves, regimes, config, strategy = build_case_inputs(case, corpus)
            try:
                result = backtest.evaluate_directional_carry_signal(
                    curves,
                    regimes,
                    config,
                    strategy,
                    {"regime_spec_id": "directional-carry-oracle", "version": "1"},
                    dt.date.fromisoformat(case["as_of"]),
                )
            except backtest.CliError as error:
                if error.error_code != case.get("expected_error_code"):
                    raise AssertionError(f"{case['name']}: error={error.error_code!r}") from error
                continue
            if case.get("expected_error_code"):
                raise AssertionError(f"{case['name']}: expected {case['expected_error_code']!r}")
            expected = case["expected"]
            fields = (
                "action", "from_position", "target_position", "target_contract", "raw_signal",
                "decision_reason", "holding_periods_after_signal", "reference_count",
                "lower_entry_boundary", "upper_entry_boundary", "lower_exit_boundary", "upper_exit_boundary",
                "expiry_safe", "regime_applicable", "effective_session",
            )
            for field in fields:
                result_field = "regime_applicable_evidence" if field == "regime_applicable" else field
                actual, want = result.get(result_field), expected.get(field)
                equal = math.isclose(actual, want, rel_tol=0, abs_tol=1e-12) if isinstance(actual, float) and isinstance(want, (int, float)) else actual == want
                if not equal:
                    raise AssertionError(f"{case['name']}: {field}={result.get(field)!r}, want {expected.get(field)!r}")
    finally:
        backtest.tag_regimes = original_tag_regimes
    return {"status": "pass", "case_count": len(corpus["cases"])}


def main() -> int:
    try:
        payload = replay()
    except Exception as error:  # pragma: no cover - exercised by the CLI contract
        print(json.dumps({"status": "fail", "case_count": 0, "error": str(error)}, ensure_ascii=False))
        return 1
    print(json.dumps(payload, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    with contextlib.redirect_stderr(io.StringIO()):
        raise SystemExit(main())
