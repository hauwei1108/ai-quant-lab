#!/usr/bin/env python3
"""Backtest Tool CLI：可重現回測，不批准策略。"""

from __future__ import annotations

import argparse
import ast
import hashlib
import json
import math
import re
import statistics
import sys
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import NormalDist
from typing import Any
from zoneinfo import ZoneInfo

try:
    import yaml
except ImportError:
    yaml = None


TOOL_NAME = "backtest"
ENGINE_VERSION = "1.90.0"
COVERAGE_ONLY_ENGINES = {
    "tx-regime-opening-countermove-failure-intraday",
    "tx-bear-friday-de-risking-intraday",
    "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday",
    "tx-twse-limit-imbalance-regime-continuation-intraday",
    "tx-prior-day-failed-breakout-sideway-reversal-intraday",
    "tx-taiwan-cross-sectional-coherence-continuation-intraday",
    "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday",
    "tx-taiwan-large-holder-exit-diffusion-multiday",
    "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday",
    "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday",
    "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday",
    "tx-twse-sector-relative-strength-sideway-reversal-intraday",
    "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday",
    "tx-taiwan-government-bank-support-sideway-rebound-intraday",
    "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday",
    "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday",
    "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday",
    "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday",
    "tx-taiwan-total-turnover-participation-intraday",
    "tx-taiwan-weak-close-breadth-bear-continuation-intraday",
}
SUPPORTED_STRATEGIES = [
    "tx-trend-following",
    "tx-sideway-mean-reversion",
    "tx-sideway-confirmed-reversion",
    "tx-high-volatility-breakout",
    "tx-term-structure-carry",
    "tx-directional-carry",
    "tx-prior-day-carry-intraday",
    "tx-prior-day-price-shock-intraday-reversal",
    "tx-prior-day-session-feature-intraday",
    "tx-prior-day-minute-structure-intraday",
    "tx-same-day-opening-intraday",
    "tx-intraday-mechanism-research",
    "tx-global-risk-night-response-intraday",
    "tx-regime-transition-intraday",
    "tx-foreign-positioning-global-intraday",
    "tx-large-trader-open-interest-intraday",
    "tx-market-open-interest-intraday",
    "tx-market-wide-options-sentiment-intraday",
    "tx-day-price-shock-night-reversal",
    "tx-day-price-shock-cross-session-reversal",
    "tx-bull-pullback-recovery",
    "tx-twse-market-breadth-intraday",
    "tx-taiwan-four-digit-breadth-intraday",
    "tx-taiwan-foreign-buy-breadth-intraday",
    "tx-taiwan-foreign-trust-agreement-breadth-intraday",
    "tx-taiwan-foreign-trust-agreement-close-value-intraday",
    "tx-taiwan-total-margin-countertrend-crowding-intraday",
    "tx-taiwan-down-turnover-capitulation-intraday",
    "tx-taiwan-top10-turnover-concentration-intraday",
    "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
    "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
    "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
    "tx-taiwan-gap-rejection-breadth-intraday",
    "tx-taiwan-sbl-short-pressure-intraday",
    "tx-dealer-hedging-pressure-intraday",
    "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
    "tx-prior-day-range-contraction-sideway-reversal-intraday",
    "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
]
RESEARCH_HYPOTHESIS_ENGINES = {
    "tx-prior-day-minute-structure-intraday",
    "tx-same-day-opening-intraday",
    "tx-intraday-mechanism-research",
    "tx-global-risk-night-response-intraday",
    "tx-regime-transition-intraday",
    "tx-foreign-positioning-global-intraday",
    "tx-large-trader-open-interest-intraday",
    "tx-market-open-interest-intraday",
    "tx-market-wide-options-sentiment-intraday",
    "tx-bull-pullback-recovery",
    "tx-twse-market-breadth-intraday",
    "tx-taiwan-four-digit-breadth-intraday",
    "tx-taiwan-foreign-buy-breadth-intraday",
    "tx-taiwan-foreign-trust-agreement-breadth-intraday",
    "tx-taiwan-foreign-trust-agreement-close-value-intraday",
    "tx-taiwan-total-margin-countertrend-crowding-intraday",
    "tx-taiwan-down-turnover-capitulation-intraday",
    "tx-taiwan-top10-turnover-concentration-intraday",
    "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
    "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
    "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
    "tx-taiwan-gap-rejection-breadth-intraday",
    "tx-taiwan-sbl-short-pressure-intraday",
    "tx-dealer-hedging-pressure-intraday",
    "tx-prior-day-range-contraction-sideway-reversal-intraday",
    "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
}
RESEARCH_ONLY_ENGINES = {
    "tx-same-day-opening-intraday",
    "tx-intraday-mechanism-research",
    "tx-global-risk-night-response-intraday",
    "tx-regime-transition-intraday",
    "tx-large-trader-open-interest-intraday",
    "tx-market-open-interest-intraday",
    "tx-market-wide-options-sentiment-intraday",
    "tx-bull-pullback-recovery",
    "tx-twse-market-breadth-intraday",
    "tx-taiwan-four-digit-breadth-intraday",
    "tx-taiwan-foreign-buy-breadth-intraday",
    "tx-taiwan-foreign-trust-agreement-breadth-intraday",
    "tx-taiwan-foreign-trust-agreement-close-value-intraday",
    "tx-taiwan-total-margin-countertrend-crowding-intraday",
    "tx-taiwan-down-turnover-capitulation-intraday",
    "tx-taiwan-top10-turnover-concentration-intraday",
    "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
    "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
    "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
    "tx-taiwan-gap-rejection-breadth-intraday",
    "tx-taiwan-sbl-short-pressure-intraday",
    "tx-dealer-hedging-pressure-intraday",
    "tx-prior-day-range-contraction-sideway-reversal-intraday",
    "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
}
TAIPEI = ZoneInfo("Asia/Taipei")
ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from tools.common.cli_contract import make_envelope as common_make_envelope
from tools.common.evidence import resolve_relocated_artifact_path
from tools.common.qualification_export import (
    QualificationExportError,
    export_json_chunk,
)
from tools.backtest.lib.day_flat_features import (
    SIGNAL_DIRECTIONS,
    SIGNAL_FAMILIES,
    build_feature_observations,
    position_for_signal,
)
from tools.backtest.lib.intraday_mechanisms import (
    IntradayMechanismError,
    evaluate_intraday_hypothesis,
)
from tools.backtest.lib.global_risk_intraday import (
    GlobalRiskIntradayError,
    evaluate_global_risk_intraday,
)
from tools.backtest.lib.regime_transition_intraday import (
    RegimeTransitionIntradayError,
    evaluate_regime_transition_intraday,
)
from tools.backtest.lib.institutional_global_intraday import (
    InstitutionalGlobalIntradayError,
    evaluate_institutional_global_intraday,
    evaluate_institutional_signal,
)
from tools.backtest.lib.large_trader_intraday import (
    LargeTraderIntradayError,
    evaluate_large_trader_intraday,
)
from tools.backtest.lib.market_open_interest_intraday import (
    MarketOpenInterestIntradayError,
    evaluate_market_open_interest_intraday,
)
from tools.backtest.lib.txo_put_call_intraday import (
    TxoPutCallIntradayError,
    evaluate_txo_put_call_intraday,
)
from tools.backtest.lib.bull_pullback_recovery import (
    BullPullbackRecoveryError,
    evaluate_bull_pullback_recovery,
)
from tools.backtest.lib.dealer_hedging_pressure_intraday import (
    DealerHedgingPressureError,
    evaluate_dealer_hedging_pressure_intraday,
)
from tools.backtest.lib.twse_breadth_intraday import (
    TwseBreadthIntradayError,
    evaluate_twse_breadth_intraday,
)
from tools.backtest.lib.total_turnover_intraday import (
    TotalTurnoverIntradayError,
    evaluate_total_turnover_bull_intraday,
)
from tools.backtest.lib.market_cap_leadership_intraday import (
    MarketCapLeadershipIntradayError,
    evaluate_market_cap_leadership_bull_intraday,
)
from tools.backtest.lib.range_contraction_intraday import (
    RangeContractionIntradayError,
    evaluate_range_contraction_sideway_reversal,
)
from tools.backtest.lib.sector_leadership_intraday import (
    SectorLeadershipIntradayError,
    evaluate_sector_five_day_leadership_intraday,
)
from tools.backtest.lib.gap_rejection_intraday import (
    GapRejectionIntradayError,
    evaluate_gap_rejection_intraday,
)
from tools.backtest.lib.large_holder_exit_diffusion import (
    LargeHolderExitDiffusionError,
    evaluate_large_holder_exit_diffusion_coverage,
)
from tools.backtest.lib.institutional_disagreement_intraday import (
    InstitutionalDisagreementIntradayError,
    evaluate_institutional_disagreement_intraday,
)

LIBRARY = ROOT / "strategies" / "library"
MARKET_ROOT = ROOT / "workspace" / "data" / "market" / "finmind" / "TaiwanFuturesDaily"
SHIOAJI_MINUTE_ROOT = ROOT / "workspace" / "data" / "market" / "shioaji" / "FuturesKbars1m"
OFFICIAL_US_RISK_ROOT = (
    ROOT / "workspace" / "data" / "market" / "official" / "GlobalDailyClose" / "US-RISK"
)
INSTITUTIONAL_DERIVATIVES_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "InstitutionalDerivatives"
    / "TX-INSTITUTIONAL"
)
DEALER_HEDGING_DERIVATIVES_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "InstitutionalDerivatives"
    / "TX-DEALER-HEDGING"
)
LARGE_TRADER_OPEN_INTEREST_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "taifex"
    / "LargeTraderOpenInterest"
    / "TX-LARGE-TRADER"
)
TXO_PUT_CALL_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "taifex"
    / "PutCallRatio"
    / "TXO-PUT-CALL"
)
TWSE_MARKET_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "twse"
    / "MarketBreadth"
    / "TWSE-BREADTH"
)
TAIWAN_FOUR_DIGIT_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceBreadth"
    / "TAIWAN-FOUR-DIGIT-BREADTH"
)
TAIWAN_FOREIGN_BUY_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockInstitutionalInvestorsBuySellBreadth"
    / "TAIWAN-FOREIGN-BUY-BREADTH"
)
TAIWAN_FOREIGN_TRUST_AGREEMENT_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockInstitutionalAgreementBreadth"
    / "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH"
)
TAIWAN_FOREIGN_TRUST_AGREEMENT_CLOSE_VALUE_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockInstitutionalAgreementCloseValue"
    / "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE"
)
TAIWAN_TOTAL_MARGIN_PURCHASE_MONEY_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockTotalMarginPurchaseShortSale"
    / "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY"
)
TAIWAN_DOWN_TURNOVER_SHARE_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceDirectionalTurnover"
    / "TAIWAN-DOWN-TURNOVER-SHARE"
)
TAIWAN_TOP10_TURNOVER_CONCENTRATION_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceTurnoverConcentration"
    / "TAIWAN-TOP10-TURNOVER-CONCENTRATION"
)
TAIWAN_FOREIGN_TRUST_DISAGREEMENT_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockInstitutionalDisagreementBreadth"
    / "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH"
)
TAIWAN_DAY_TRADING_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockDayTradingBreadth"
    / "TAIWAN-DAY-TRADING-BREADTH"
)
TAIWAN_INTRADAY_RETURN_DISPERSION_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceIntradayReturnDispersion"
    / "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION"
)
TAIWAN_GAP_REJECTION_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceGapRejectionBreadth"
    / "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH"
)
TAIWAN_WEAK_CLOSE_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceWeakCloseBreadth"
    / "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH"
)
TAIWAN_SBL_SHORT_PRESSURE_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanDailyShortSaleBalances"
    / "TAIWAN-SBL-SHORT-PRESSURE"
)
TAIWAN_MARGIN_SHORT_COVERING_BREADTH_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanDailyShortSaleBalances"
    / "TAIWAN-MARGIN-SHORT-COVERING-BREADTH"
)
TAIWAN_LEVERAGED_INVERSE_ETF_ATTENTION_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockPriceLeveragedInverseEtfAttention"
    / "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION"
)
TWSE_SECTOR_TOTAL_RETURN_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "twse"
    / "TwseSectorTotalReturn"
    / "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"
)
FINMIND_TAIEX_TPEX_TOTAL_RETURN_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockTotalReturnIndex"
    / "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE"
)
FINMIND_GOVERNMENT_BANK_SUPPORT_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockGovernmentBankBuySellSupport"
    / "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"
)
FINMIND_MARKET_CAP_LEADERSHIP_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockMarketCapLeadership"
    / "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP"
)
FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES = [
    "2023-01-11",
    "2023-03-16",
    "2023-04-06",
    "2023-10-25",
    "2025-03-26",
]
TAIWAN_LARGE_HOLDER_SHARE_ROOT = (
    ROOT
    / "workspace"
    / "data"
    / "market"
    / "finmind"
    / "TaiwanStockHoldingSharesPerLargeHolderShare"
    / "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE"
)
SESSION_EVIDENCE_ROOT = ROOT / "workspace" / "data" / "market" / "session-evidence"
RUN_ROOT = ROOT / "workspace" / "backtests" / "runs"
VALIDATION_ROOT = ROOT / "workspace" / "validation" / "results"
READINESS_ROOT = ROOT / "workspace" / "validation" / "readiness"
PORTFOLIO_COMPARISON_ROOT = (
    ROOT / "workspace" / "validation" / "portfolio-comparisons"
)
CALENDAR_ROOT = ROOT / "rules" / "calendars"
OUTRIGHT_CONTRACT_PATTERN = re.compile(r"^\d{6}$")
SHA256_PATTERN = re.compile(r"^[0-9a-f]{64}$")
STRATEGY_INTEGRITY_FAILURE_CODES = {
    "held_leg_price_missing",
    "held_contract_price_missing",
    "single_leg_exposure",
    "intraday_contract_price_missing",
    "cross_session_contract_price_missing",
    "overnight_exposure",
}
DAY_FLAT_FEATURE_CONSTRAINTS = {
    "signal_family in {prior_return, close_location, volume_confirmed_return}",
    "signal_direction in {continuation, reversal}",
    "0 < entry_percentile < 1",
    "minimum_reference_observations <= reference_observations",
    "volume_lookback >= 2",
    "minimum_volume_ratio >= 1",
    "minimum_trading_days_to_expiry >= 1",
    "all rolling references exclude the signal day and future observations",
    "execution contract change or unsafe expiry results in cash",
    "each position exists only from next complete day-session open to close",
    "intraday pnl uses only the signal-day explicit near contract on execution-day open and close",
}
FINGERPRINT_SCHEMA_VERSION = "1"
ENGINE_FINGERPRINT_SPECS = {
    "tx-directional-carry": {
        "behavior_version": "1.0.0",
        "contract": {
            "signal": "adjacent_month_curve_trailing_only",
            "position": "single_explicit_near_contract",
            "pnl": "held_near_settlement_to_settlement",
            "cost": "per_outright_side",
            "expiry": "versioned_product_spec_and_official_calendar",
            "regime": "versioned_trailing_only_with_uncertain_cash",
            "contract_substitution": "forbidden",
        },
        "implementation_components": [
            "load_strategy",
            "strategy_engine_id",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "parse_day",
            "load_market",
            "front_series",
            "contract_month_index",
            "third_wednesday",
            "apply_contract_expiry_calendar",
            "load_official_market_calendar",
            "apply_official_future_expiry_calendar",
            "term_structure_series",
            "percentile",
            "tag_regimes",
            "validate_parameter_space",
            "validate_term_structure_declaration",
            "validate_term_structure_constraints",
            "term_structure_regime_applicable",
            "term_structure_transition",
            "max_drawdown",
            "run_term_structure_carry",
            "evaluate_directional_carry_signal",
        ],
        "golden_tests": [
            "TermStructureCarryTests.test_term_structure_series_excludes_spread_and_uses_adjacent_settlements",
            "TermStructureCarryTests.test_transition_forces_cash_when_contract_pair_changes",
            "TermStructureCarryTests.test_contract_calendar_uses_nominal_and_next_trading_day_adjustment",
            "TermStructureCarryTests.test_schema_v4_alias_uses_directional_carry_constraints",
            "TermStructureCarryTests.test_directional_regime_specialist_accepts_subset_and_filters_other_regimes",
            "TermStructureCarryTests.test_directional_regime_specialist_rejects_hedge_role",
            "TermStructureCarryTests.test_official_future_calendar_verifies_scheduled_expiry_without_future_prices",
            "TermStructureCarryTests.test_transition_prioritizes_expiry_safety_exit_and_cash",
            "TermStructureCarryTests.test_expiry_exit_prevents_next_day_missing_held_leg_failure",
            "TermStructureCarryTests.test_directional_carry_uses_one_side_cost_and_explicit_near_pnl",
            "TermStructureCarryTests.test_directional_signal_uses_as_of_only_and_does_not_force_end_exit",
            "TermStructureCarryTests.test_directional_carry_ignores_unheld_next_leg_but_rejects_missing_near",
            "TermStructureCarryTests.test_rolling_boundaries_do_not_use_future_curve",
        ],
    },
    "tx-sideway-confirmed-reversion": {
        "behavior_version": "1.0.0",
        "contract": {
            "signal": "zscore_arm_then_cross_period_confirmation",
            "position": "single_direction_no_same_period_reversal",
            "pnl": "front_contract_close_to_close",
            "cost": "per_position_change_side",
            "regime": "sideway_low_or_normal_trailing_only",
            "armed_state": "expiry_and_cancellation_priority_fixed",
        },
        "implementation_components": [
            "load_strategy",
            "strategy_engine_id",
            "load_regime_spec",
            "validate_product_alignment",
            "parse_day",
            "load_market",
            "front_series",
            "moving_average",
            "rolling_standard_deviation",
            "tag_regimes",
            "mean_reversion_regime_applicable",
            "confirmed_reversion_transition",
            "validate_parameter_space",
            "validate_confirmed_reversion_constraints",
            "validate_confirmed_reversion_declaration",
            "max_drawdown",
            "run_confirmed_reversion",
        ],
        "golden_tests": [
            "ConfirmedReversionTests.test_requires_regime_persistence_before_arming",
            "ConfirmedReversionTests.test_arming_and_confirmation_must_span_periods",
            "ConfirmedReversionTests.test_arm_cancellation_reasons_and_priority",
            "ConfirmedReversionTests.test_exit_period_cannot_rearm_or_reverse",
            "ConfirmedReversionTests.test_parameter_constraint_is_enforced",
            "ConfirmedReversionTests.test_candidate_must_declare_frozen_constraint",
            "ConfirmedReversionTests.test_engine_records_arms_confirmations_cancellations_and_round_trips",
        ],
    },
    "tx-day-price-shock-night-reversal": {
        "behavior_version": "1.1.0",
        "contract": {
            "signal": "complete_day_session_price_shock_trailing_only",
            "operational_market_evidence": "validated_read_only_shioaji_complete_day_session",
            "position": "same_explicit_near_contract_same_trading_date_night",
            "pnl": "night_session_open_to_close",
            "cost": "two_outright_sides_per_active_night",
            "expiry": "versioned_product_spec_and_official_calendar",
            "regime": "bull_normal_or_high_trailing_only_with_uncertain_cash",
            "session": "1500_to_0500_force_flat",
            "post_session_position": "forbidden",
            "contract_substitution": "forbidden",
        },
        "implementation_components": [
            "load_strategy",
            "strategy_engine_id",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "parse_day",
            "load_market",
            "load_operational_session_evidence",
            "append_operational_day_session",
            "front_series",
            "term_structure_series",
            "apply_contract_expiry_calendar",
            "load_official_market_calendar",
            "apply_official_future_expiry_calendar",
            "percentile",
            "tag_regimes",
            "validate_parameter_space",
            "validate_price_shock_night_declaration",
            "validate_price_shock_intraday_constraints",
            "build_price_shock_observations",
            "price_shock_expiry_safe",
            "term_structure_regime_applicable",
            "max_drawdown",
            "run_price_shock_intraday_reversal",
            "evaluate_price_shock_intraday_signal",
        ],
        "golden_tests": [
            "TermStructureCarryTests.test_price_shock_night_uses_same_trading_date_and_flattens_at_0500",
            "TermStructureCarryTests.test_price_shock_references_exclude_current_and_future_observations",
            "TermStructureCarryTests.test_price_shock_forbidden_and_uncertain_regime_has_zero_exposure",
            "TermStructureCarryTests.test_price_shock_contract_change_and_expiry_unsafe_stay_cash",
            "TermStructureCarryTests.test_price_shock_missing_execution_open_is_integrity_failure",
            "OperationalSessionEvidenceTests.test_validated_operational_session_builds_eligible_day_observation",
            "OperationalSessionEvidenceTests.test_operational_session_loader_rejects_missing_minute",
        ],
    },
    "tx-day-price-shock-cross-session-reversal": {
        "behavior_version": "1.0.0",
        "contract": {
            "signal": "complete_day_session_price_shock_trailing_only",
            "position": "same_explicit_near_contract_night_through_next_day",
            "pnl": "night_open_to_next_complete_day_exit_with_segment_attribution",
            "cost": "two_outright_sides_per_active_cross_session_trade",
            "protective_stop": "trading_session_stop_and_closed_gap_next_open_fill",
            "expiry": "versioned_product_spec_and_official_calendar",
            "regime": "bull_normal_or_high_trailing_only_with_uncertain_cash",
            "session": "1500_through_0500_closed_interval_to_next_day_1345",
            "weekend_and_holiday": "entry_forbidden",
            "final_position": "zero_after_next_complete_day_close",
            "contract_substitution": "forbidden",
        },
        "implementation_components": [
            "load_strategy",
            "strategy_engine_id",
            "load_regime_spec",
            "load_product_spec",
            "validate_product_alignment",
            "parse_day",
            "load_market",
            "front_series",
            "term_structure_series",
            "apply_contract_expiry_calendar",
            "load_official_market_calendar",
            "apply_official_future_expiry_calendar",
            "official_calendar_is_trading_day",
            "percentile",
            "tag_regimes",
            "validate_parameter_space",
            "validate_price_shock_cross_session_declaration",
            "validate_price_shock_intraday_constraints",
            "build_price_shock_observations",
            "price_shock_expiry_safe",
            "term_structure_regime_applicable",
            "max_drawdown",
            "run_price_shock_cross_session_reversal",
            "evaluate_price_shock_intraday_signal",
        ],
        "golden_tests": [
            "TermStructureCarryTests.test_price_shock_cross_session_attributes_night_gap_and_day_pnl",
            "TermStructureCarryTests.test_price_shock_cross_session_weekend_and_holiday_stay_cash",
            "TermStructureCarryTests.test_price_shock_cross_session_gap_stop_uses_next_open",
            "TermStructureCarryTests.test_price_shock_cross_session_contract_change_stays_cash",
            "TermStructureCarryTests.test_price_shock_cross_session_missing_price_is_integrity_failure",
            "TermStructureCarryTests.test_price_shock_cross_session_signal_holds_after_0500_without_future_prices",
            "TermStructureCarryTests.test_price_shock_cross_session_forbidden_regime_has_zero_exposure",
        ],
    },
}


class CliError(Exception):
    def __init__(
        self,
        code: int,
        error_code: str,
        message: str,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.exit_code = code
        self.error_code = error_code
        self.message = message
        self.details = details or {}


class Parser(argparse.ArgumentParser):
    def error(self, _: str) -> None:
        raise CliError(2, "invalid_input", "命令參數無效")


def now() -> str:
    return datetime.now(TAIPEI).isoformat()


def output(command: str, *, status="ok", data=None, evidence=None, warnings=None, error=None):
    return common_make_envelope(
        tool=TOOL_NAME,
        command=command,
        run_id=uuid.uuid4().hex,
        timestamp=now(),
        status=status,
        data=data or {},
        evidence=evidence or [],
        warnings=warnings or [],
        error=error,
    )


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def json_safe(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(key): json_safe(item) for key, item in value.items()}
    if isinstance(value, list):
        return [json_safe(item) for item in value]
    return value


def canonical_sha256(value: Any) -> str:
    encoded = json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def research_coverage_profile(candidate: dict[str, Any]) -> dict[str, Any]:
    """擷取不含證據指標的 Candidate 覆蓋率輸入指紋。"""
    if candidate.get("candidate_schema_version") != 5:
        raise CliError(
            2,
            "research_coverage_schema_required",
            "Regime 覆蓋率預檢只接受 Candidate Schema v5 草稿",
        )
    if candidate.get("stage") != "idea":
        raise CliError(2, "research_coverage_stage_invalid", "預檢 Candidate 必須是 idea")
    engine_id = candidate.get("engine_id")
    if not isinstance(engine_id, str) or engine_id not in (
        set(SUPPORTED_STRATEGIES) | COVERAGE_ONLY_ENGINES
    ):
        raise CliError(2, "research_coverage_engine_invalid", "預檢 Candidate 必須指定已支援 Engine")
    market = candidate.get("market")
    regime_spec = candidate.get("regime_spec")
    eligibility = candidate.get("regime_eligibility")
    coverage = candidate.get("research_coverage")
    if (
        not isinstance(market, dict)
        or not isinstance(market.get("product"), str)
        or not isinstance(regime_spec, dict)
        or not all(regime_spec.get(field) for field in ("id", "version", "path"))
        or not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not isinstance(coverage, dict)
    ):
        raise CliError(
            2,
            "research_coverage_incomplete",
            "預檢 Candidate 缺少市場、Regime 或覆蓋率需求",
        )
    minimum = coverage.get("minimum_eligible_regime_observations")
    if (
        not isinstance(minimum, int)
        or isinstance(minimum, bool)
        or minimum < 12
    ):
        raise CliError(
            2,
            "research_coverage_minimum_invalid",
            "最低適用 Regime 觀察數必須是至少 12 的整數",
        )
    regime_attribution_lag = candidate.get("regime_attribution_lag")
    allowed_regime_lags = (None, "prior_completed_day")
    if engine_id == "tx-regime-opening-countermove-failure-intraday":
        allowed_regime_lags = (*allowed_regime_lags, "prior_complete_day")
    if engine_id == "tx-taiwan-large-holder-exit-diffusion-multiday":
        allowed_regime_lags = (*allowed_regime_lags, "completed_daily_observation_at_entry_and_exit")
    if regime_attribution_lag not in allowed_regime_lags:
        raise CliError(
            2,
            "research_coverage_regime_lag_invalid",
            "Regime 覆蓋率只接受當日或前一完成日標籤",
        )
    profile = {
        "research_coverage_schema_version": 1,
        "engine_id": engine_id,
        "product": market["product"].upper(),
        "regime_spec": {
            "id": regime_spec["id"],
            "version": str(regime_spec["version"]),
            "path": regime_spec["path"],
        },
        "regime_eligibility": eligibility,
        "minimum_eligible_regime_observations": minimum,
    }
    if engine_id == "tx-regime-opening-countermove-failure-intraday":
        parameters = candidate.get("parameters")
        event_filter = coverage.get("event_filter")
        specialist = parameters.get("specialist") if isinstance(parameters, dict) else None
        expected_parameters = {
            "mechanism": "opening_countermove_failure",
            "specialist": specialist,
            "opening_reference_timestamp": "08:46",
            "first_half_close_timestamp": "09:00",
            "full_observation_close_timestamp": "09:15",
            "entry_timestamp": "09:16",
            "exit_timestamp": "13:45",
        }
        expected_direction = "Bull" if specialist == "bull_long" else "Bear"
        expected_position = "long" if specialist == "bull_long" else "short"
        expected_eligibility = {
            "applicable": [
                {
                    "direction": expected_direction,
                    "volatility": ["Low", "Normal", "High"],
                    "allowed_positions": [expected_position],
                }
            ]
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        expected_windows = [
            {"name": "recent_oos_1", "start": "2020-03-23", "end": "2022-12-30"},
            {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
        ]
        minimum_recent = event_filter.get("minimum_recent_window_events") if isinstance(event_filter, dict) else None
        if (
            specialist not in {"bull_long", "bear_short"}
            or not isinstance(parameters, dict)
            or any(parameters.get(key) != value for key, value in expected_parameters.items())
            or eligibility.get("applicable") != expected_eligibility["applicable"]
            or not isinstance(event_filter, dict)
            or event_filter.get("specialist") != specialist
            or event_filter.get("minimum_total_events") != 40
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != (40 if specialist == "bull_long" else 0)
            or event_filter.get("minimum_short_events") != (40 if specialist == "bear_short" else 0)
            or minimum_recent != {"recent_oos_1": 15, "recent_oos_2": 15}
            or normalized_windows != expected_windows
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "開盤逆勢失敗 Coverage 必須固定專家方向、嚴格時間邊界及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_parameters,
            "minimum_total_events": 40,
            "minimum_long_events": 40 if specialist == "bull_long" else 0,
            "minimum_short_events": 40 if specialist == "bear_short" else 0,
            "minimum_recent_window_events": dict(minimum_recent),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-total-turnover-participation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
            "signal_field": "total_turnover_money_twd",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.70,
            "direction_alignment": "Bull_positive_long_Bear_negative_short",
        }
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "總成交金額 Coverage 必須固定資料欄位、事前門檻及多空最低事件數",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
        }
    if engine_id == "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
            "signal_field": "total_turnover_money_twd",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.70,
            "require_positive_tx_signal_day_open_to_close": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Bull_positive_long_only",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != minimum
            or event_filter.get("minimum_short_events") != 0
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "Bull 總成交金額 Coverage 必須固定 prior-only 門檻、正向 TX、多方與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": minimum,
            "minimum_short_events": 0,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-prior-day-failed-breakout-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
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
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TX 假突破 Coverage 必須固定前一同契約邊界、雙向反轉及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-DOWN-TURNOVER-SHARE",
            "signal_field": "down_turnover_share",
            "denominator": "up_turnover_money_twd + down_turnover_money_twd",
            "short_threshold": 0.5,
            "threshold_comparison": "strictly_greater",
            "require_tx_signal_day_direction": False,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_down_turnover_dominance_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "下跌成交主導 Coverage 必須固定 50% 嚴格門檻、Sideway 空方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-bear-friday-de-risking-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "timezone": "Asia/Taipei",
            "eligible_iso_weekday": 5,
            "holiday_substitution": "none",
            "preholiday_filter": "none",
            "maximum_prior_regime_calendar_gap_days": 4,
            "direction_alignment": "prior_completed_Bear_Friday_short",
        }
        windows = event_filter.get("windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_window_events = event_filter.get("minimum_window_events") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["old_stress", "recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_window_events, dict)
            or list(minimum_window_events) != ["old_stress", "recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_window_events.values()
            )
            or any(
                parse_day(item["start"], "窗口開始日期") > parse_day(item["end"], "窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "Bear 星期五 Coverage 必須固定台北星期五、無假日替代、空方與三段事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_window_events": dict(minimum_window_events),
            "windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-market-cap-leadership-bull-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            "market_cap_weighted_field": "market_cap_weighted_intraday_return",
            "cross_sectional_median_field": "cross_sectional_median_intraday_return",
            "require_positive_market_cap_weighted_return": True,
            "require_market_cap_weighted_above_median": True,
            "require_tx_signal_day_direction": False,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Bull_positive_weighted_leadership_long",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != minimum
            or event_filter.get("minimum_short_events") != 0
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "Bull 市值領導 Coverage 必須固定正報酬、嚴格高於中位數、多方與兩段近期門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": minimum,
            "minimum_short_events": 0,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-prior-day-range-contraction-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TX",
            "previous_reference_sessions": 1,
            "contraction_comparison": "signal_range_strictly_less_than_previous_range",
            "positive_body_direction": "short",
            "negative_body_direction": "long",
            "doji_result": "cash",
            "require_reference_signal_execution_same_contract": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_contracted_positive_short_negative_long",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TX 區間收縮 Coverage 必須固定同契約兩日區間、反轉方向與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-DAY-TRADING-BREADTH",
            "signal_field": "day_trading_participation_breadth",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.80,
            "direction_alignment": "Bull_positive_short_Bear_negative_long",
        }
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "當沖廣度 Coverage 必須固定資料欄位、事前門檻及多空最低事件數",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
        }
    if engine_id == "tx-taiwan-cross-sectional-coherence-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
            "signal_field": "intraday_return_mad",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "lower_percentile": 0.30,
            "direction_alignment": "Bull_positive_long_Bear_negative_short",
        }
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "橫截面同步 Coverage 必須固定資料欄位、事前門檻及多空最低事件數",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
        }
    if engine_id == "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
            "signal_field": "intraday_return_mad",
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.70,
            "direction_alignment": "Bear_negative_long",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_each_window = event_filter.get("minimum_events_each_recent_window") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 1
            or event_filter.get("minimum_short_events") != 0
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or any(parse_day(item["start"], "近期窗口開始日期") > parse_day(item["end"], "近期窗口結束日期") for item in normalized_windows)
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "高分散 Bear 反轉 Coverage 必須固定資料欄位、事前門檻及只做多事件數",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": 0,
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
            "source_name": "MarginPurchaseMoney",
            "lookback_intervals": 5,
            "minimum_negative_daily_changes": 3,
            "require_negative_cumulative_change": True,
            "direction_alignment": "Bear_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_each_window = event_filter.get("minimum_events_each_recent_window") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_long_events") != 0
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 1
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "融資去槓桿 Coverage 必須固定五日下降規則、Bear 空方與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": 0,
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-MARGIN-SHORT-COVERING-BREADTH",
            "minimum_active_security_count": 100,
            "covering_breadth_threshold": 0.50,
            "threshold_comparison": "strict_greater_than",
            "require_positive_tx_signal_day_open_to_close": True,
            "maximum_calendar_gap_days": 4,
            "direction": "long",
            "regime_direction": "Bear",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_direction_events = event_filter.get("minimum_direction_events") if isinstance(event_filter, dict) else None
        minimum_each_window = event_filter.get("minimum_events_each_recent_window") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(minimum_direction_events, int)
            or isinstance(minimum_direction_events, bool)
            or minimum_direction_events < 1
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "融券回補廣度 Coverage 必須固定多數門檻、Bear 多方與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_direction_events": minimum_direction_events,
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": normalized_windows,
            "minimum_long_events": minimum_direction_events,
            "minimum_short_events": 0,
        }
    if engine_id == "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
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
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        integer_fields = (
            "minimum_total_events",
            "minimum_long_events",
            "minimum_short_events",
            "minimum_events_each_recent_window",
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or any(
                not isinstance(event_filter.get(field), int)
                or isinstance(event_filter.get(field), bool)
                or event_filter[field] < 1
                for field in integer_fields
            )
            or event_filter["minimum_total_events"] != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "槓反 ETF 注意力 Coverage 必須固定ETF配對、252日分位、Sideway雙向規則與兩段近期門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            **{field: event_filter[field] for field in integer_fields},
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-twse-sector-relative-strength-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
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
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        integer_fields = (
            "minimum_total_events",
            "minimum_long_events",
            "minimum_short_events",
        )
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or any(
                not isinstance(event_filter.get(field), int)
                or isinstance(event_filter.get(field), bool)
                or event_filter[field] < 1
                for field in integer_fields
            )
            or event_filter["minimum_total_events"] != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["ai_era_oos_1", "ai_era_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["ai_era_oos_1", "ai_era_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "AI 時代窗口開始日期")
                > parse_day(item["end"], "AI 時代窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TWSE 類股相對強弱 Coverage 必須固定官方報酬指數、252日分位、Sideway雙向反轉與兩段 AI 時代門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            **{field: event_filter[field] for field in integer_fields},
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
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
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        recent_minimums = event_filter.get("minimum_recent_window_events") if isinstance(event_filter, dict) else None
        integer_fields = ("minimum_total_events", "minimum_long_events", "minimum_short_events")
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or any(
                not isinstance(event_filter.get(field), int)
                or isinstance(event_filter.get(field), bool)
                or event_filter[field] < 1
                for field in integer_fields
            )
            or event_filter["minimum_total_events"] != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(recent_minimums, dict)
            or list(recent_minimums) != ["recent_oos_1", "recent_oos_2"]
            or any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in recent_minimums.values())
            or any(parse_day(item["start"], "近期窗口開始日期") > parse_day(item["end"], "近期窗口結束日期") for item in normalized_windows)
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TWSE 五日類股領先 Coverage 必須固定官方報酬指數、五日比較、Sideway 延續與兩段近期門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            **{field: event_filter[field] for field in integer_fields},
            "minimum_recent_window_events": dict(recent_minimums),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-twse-limit-imbalance-regime-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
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
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        recent_minimums = event_filter.get("minimum_recent_window_events") if isinstance(event_filter, dict) else None
        integer_fields = ("minimum_total_events", "minimum_long_events", "minimum_short_events")
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or any(
                not isinstance(event_filter.get(field), int)
                or isinstance(event_filter.get(field), bool)
                or event_filter[field] < 1
                for field in integer_fields
            )
            or event_filter["minimum_total_events"] != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(recent_minimums, dict)
            or list(recent_minimums) != ["recent_oos_1", "recent_oos_2"]
            or any(not isinstance(value, int) or isinstance(value, bool) or value < 1 for value in recent_minimums.values())
            or any(parse_day(item["start"], "近期窗口開始日期") > parse_day(item["end"], "近期窗口結束日期") for item in normalized_windows)
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TWSE 漲跌停失衡 Coverage 必須固定官方欄位、Bear／Sideway 延續方向與兩段近期門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            **{field: event_filter[field] for field in integer_fields},
            "minimum_recent_window_events": dict(recent_minimums),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
            "taiex_field": "taiex_total_return_index",
            "tpex_field": "tpex_total_return_index",
            "signal_field": "tpex_return_minus_taiex_return",
            "require_negative_relative_return": True,
            "require_negative_tx_signal_day_open_to_close": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Bear_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "ai_era_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "ai_era_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "TAIEX/TPEx 相對風險偏好 Coverage 必須固定雙指數符號、Bear 空方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-government-bank-support-sideway-rebound-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
            "signal_field": "net_buy_amount_twd",
            "require_positive_government_bank_net_buy": True,
            "require_negative_tx_signal_day_open_to_close": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_negative_TX_long",
            "known_provider_missing_dates": FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES,
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != minimum
            or event_filter.get("minimum_short_events") != 0
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "公股行庫承接 Coverage 必須固定正淨買超、Sideway Low／Normal 多方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": minimum,
            "minimum_short_events": 0,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            "market_cap_weighted_field": "market_cap_weighted_intraday_return",
            "cross_sectional_median_field": "cross_sectional_median_intraday_return",
            "require_positive_market_cap_weighted_return": True,
            "require_negative_cross_sectional_median_return": True,
            "require_positive_tx_signal_day_open_to_close": True,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_positive_TX_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int)
                or isinstance(value, bool)
                or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "市值窄幅領漲 Coverage 必須固定市值加權上漲、多數股票下跌、Sideway 空方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            "market_cap_weighted_field": "market_cap_weighted_intraday_return",
            "cross_sectional_median_field": "cross_sectional_median_intraday_return",
            "require_market_cap_weighted_above_median": True,
            "require_negative_tx_signal_day_open_to_close": True,
            "absolute_sign_requirement": "none",
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Bear_negative_TX_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "市值相對廣度 Bear Coverage 必須固定市值加權高於中位數、TX 下跌、Bear 空方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            "market_cap_weighted_field": "market_cap_weighted_intraday_return",
            "cross_sectional_median_field": "cross_sectional_median_intraday_return",
            "require_market_cap_weighted_above_median": True,
            "require_negative_tx_signal_day_open_to_close": True,
            "absolute_sign_requirement": "none",
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_negative_TX_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "市值相對廣度 Sideway 向下破壞 Coverage 必須固定市值加權高於中位數、TX 下跌、Sideway 空方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
            "cross_sectional_median_field": "cross_sectional_median_intraday_return",
            "consecutive_negative_median_days": 2,
            "median_threshold": 0,
            "threshold_comparison": "strictly_less_than",
            "require_negative_tx_on_second_signal_day": True,
            "require_negative_tx_on_first_signal_day": False,
            "maximum_calendar_gap_days": 4,
            "direction_alignment": "Sideway_two_day_negative_median_negative_TX_short",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {"name": item.get("name"), "start": str(item.get("start")), "end": str(item.get("end"))}
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_recent_window_events = (
            event_filter.get("minimum_recent_window_events")
            if isinstance(event_filter, dict)
            else None
        )
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or event_filter.get("minimum_total_events") != minimum
            or event_filter.get("minimum_long_events") != 0
            or event_filter.get("minimum_short_events") != minimum
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows] != ["recent_oos_1", "recent_oos_2"]
            or not isinstance(minimum_recent_window_events, dict)
            or list(minimum_recent_window_events) != ["recent_oos_1", "recent_oos_2"]
            or any(
                not isinstance(value, int) or isinstance(value, bool) or value < 1
                for value in minimum_recent_window_events.values()
            )
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "多數股票連續兩日轉弱 Coverage 必須固定兩日中位數低於零、第二日 TX 下跌、Sideway 空方及兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_total_events": minimum,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
            "minimum_recent_window_events": dict(minimum_recent_window_events),
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
            "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
            "signal_day_tx_return": "nonzero",
            "direction_alignment": "Sideway_reverse_signal_day_return",
        }
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_each_window = event_filter.get("minimum_events_each_recent_window") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or not isinstance(event_filter.get("minimum_long_events"), int)
            or isinstance(event_filter.get("minimum_long_events"), bool)
            or event_filter["minimum_long_events"] < 0
            or not isinstance(event_filter.get("minimum_short_events"), int)
            or isinstance(event_filter.get("minimum_short_events"), bool)
            or event_filter["minimum_short_events"] < 0
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
            or not isinstance(normalized_windows, list)
            or [item["name"] for item in normalized_windows]
            != ["recent_discovery", "recent_validation"]
            or any(
                parse_day(item["start"], "近期窗口開始日期")
                > parse_day(item["end"], "近期窗口結束日期")
                for item in normalized_windows
            )
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "法人分歧 Coverage 必須固定分歧定義、Sideway 反轉方向與兩段近期事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_long_events": event_filter["minimum_long_events"],
            "minimum_short_events": event_filter["minimum_short_events"],
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": normalized_windows,
        }
    if engine_id == "tx-taiwan-gap-rejection-breadth-intraday":
        event_filter = coverage.get("event_filter")
        expected_common = {
            "source_product": "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH",
            "significant_gap_fraction": 0.005,
            "minimum_gap_security_count": 50,
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.80,
        }
        allowed_direction_contracts = {
            ("long", "Bull"): (
                "down_gap_rejection_share",
                "down_gap_security_count",
            ),
            ("short", "Bear"): (
                "up_gap_rejection_share",
                "up_gap_security_count",
            ),
        }
        direction_key = (
            event_filter.get("direction") if isinstance(event_filter, dict) else None,
            event_filter.get("regime_direction") if isinstance(event_filter, dict) else None,
        )
        expected_fields = allowed_direction_contracts.get(direction_key)
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_common.items())
            or expected_fields is None
            or event_filter.get("signal_field") != expected_fields[0]
            or event_filter.get("gap_count_field") != expected_fields[1]
            or not isinstance(event_filter.get("minimum_direction_events"), int)
            or isinstance(event_filter.get("minimum_direction_events"), bool)
            or event_filter["minimum_direction_events"] < 1
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "跳空收回 Coverage 必須固定資料欄位、方向、Regime 與事前門檻",
            )
        minimum_direction_events = event_filter["minimum_direction_events"]
        profile["event_filter"] = {
            **expected_common,
            "signal_field": expected_fields[0],
            "gap_count_field": expected_fields[1],
            "direction": direction_key[0],
            "regime_direction": direction_key[1],
            "minimum_direction_events": minimum_direction_events,
            "minimum_long_events": minimum_direction_events if direction_key[0] == "long" else 0,
            "minimum_short_events": minimum_direction_events if direction_key[0] == "short" else 0,
        }
    if engine_id == "tx-taiwan-weak-close-breadth-bear-continuation-intraday":
        event_filter = coverage.get("event_filter")
        expected_fixed = {
            "source_product": "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH",
            "close_location_threshold": 0.20,
            "minimum_eligible_security_count": 500,
            "reference_observations": 252,
            "minimum_prior_observations": 126,
            "upper_percentile": 0.80,
            "require_signal_day_tx_open_to_close_negative": True,
            "direction": "short",
            "regime_direction": "Bear",
        }
        expected_windows = [
            {"name": "recent_oos_1", "start": "2018-01-02", "end": "2021-12-30"},
            {"name": "recent_oos_2", "start": "2022-01-03", "end": "2025-08-19"},
        ]
        windows = event_filter.get("recent_windows") if isinstance(event_filter, dict) else None
        normalized_windows = [
            {
                "name": item.get("name"),
                "start": str(item.get("start")),
                "end": str(item.get("end")),
            }
            for item in windows
        ] if isinstance(windows, list) and all(isinstance(item, dict) for item in windows) else None
        minimum_direction_events = event_filter.get("minimum_direction_events") if isinstance(event_filter, dict) else None
        minimum_each_window = event_filter.get("minimum_events_each_recent_window") if isinstance(event_filter, dict) else None
        if (
            not isinstance(event_filter, dict)
            or any(event_filter.get(key) != value for key, value in expected_fixed.items())
            or normalized_windows != expected_windows
            or not isinstance(minimum_direction_events, int)
            or isinstance(minimum_direction_events, bool)
            or minimum_direction_events < 1
            or not isinstance(minimum_each_window, int)
            or isinstance(minimum_each_window, bool)
            or minimum_each_window < 1
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "弱勢收盤廣度 Coverage 必須固定資料公式、Bear 空方、近期窗口及事前事件門檻",
            )
        profile["event_filter"] = {
            **expected_fixed,
            "minimum_direction_events": minimum_direction_events,
            "minimum_events_each_recent_window": minimum_each_window,
            "recent_windows": expected_windows,
            "minimum_long_events": 0,
            "minimum_short_events": minimum_direction_events,
        }
    if engine_id == "tx-day-price-shock-night-reversal":
        session_intersection = coverage.get("session_intersection")
        expected_intersection = {
            "signal_session": "day",
            "execution_session": "night",
            "contract_identity": "same_explicit_near_contract",
            "required_execution_prices": ["open", "close"],
            "position_after_session_close": 0,
        }
        if session_intersection != expected_intersection:
            raise CliError(
                2,
                "research_coverage_session_intersection_invalid",
                "夜盤 Coverage 必須聲明同一明確 near 契約、完整夜盤 open/close 與 05:00 後歸零",
            )
        profile["session_intersection"] = expected_intersection
    if engine_id == "tx-taiwan-large-holder-exit-diffusion-multiday":
        parameters = candidate.get("parameters")
        expected_parameters = {
            "source_product": "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
            "large_holder_threshold_shares": 400000,
            "per_stock_exit_threshold_percentage_points": 0.5,
            "minimum_cross_sectional_security_count": 500,
            "minimum_report_gap_calendar_days": 5,
            "maximum_report_gap_calendar_days": 10,
            "reference_observations": 52,
            "minimum_prior_observations": 26,
            "upper_percentile": 0.80,
            "availability_embargo_calendar_days": 2,
            "maximum_holding_trading_days": 10,
            "minimum_trading_days_to_expiry": 11,
        }
        minimum_recent = coverage.get("minimum_recent_oos_2_round_trips")
        if (
            not isinstance(parameters, dict)
            or any(parameters.get(key) != value for key, value in expected_parameters.items())
            or not isinstance(minimum_recent, int)
            or isinstance(minimum_recent, bool)
            or minimum_recent < 1
        ):
            raise CliError(
                2,
                "research_coverage_event_filter_invalid",
                "大戶撤退 Coverage 必須固定大戶定義、週頻門檻、持有上限與近期最低交易數",
            )
        profile["event_filter"] = {
            **expected_parameters,
            "minimum_recent_oos_2_round_trips": minimum_recent,
            "minimum_long_events": 0,
            "minimum_short_events": minimum,
        }
    if regime_attribution_lag is not None:
        profile["regime_attribution_lag"] = regime_attribution_lag
    return profile


def coverage_artifact_path(path_value: str) -> Path:
    path = Path(path_value)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    try:
        path.relative_to(ROOT / "workspace" / "research" / "cycles")
    except ValueError as exc:
        raise CliError(
            2,
            "research_coverage_output_invalid",
            "覆蓋率預檢 Artifact 必須位於 workspace/research/cycles/",
        ) from exc
    if path.suffix.lower() != ".json":
        raise CliError(
            2,
            "research_coverage_output_invalid",
            "覆蓋率預檢 Artifact 必須使用 .json 副檔名",
        )
    return path


def immutable_write_json(path: Path, artifact: dict[str, Any], error_code: str, message: str) -> None:
    """不可覆寫寫入；冪等重試只允許相同內容。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CliError(7, error_code, message) from exc
        if isinstance(existing, dict):
            artifact["created_at"] = existing.get("created_at")
    serialized = json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    if path.exists() and path.read_text(encoding="utf-8") != serialized:
        raise CliError(7, error_code, message)
    if not path.exists():
        path.write_text(serialized, encoding="utf-8")


def coverage_regime_applicable(tag: dict[str, Any], eligibility: dict[str, Any]) -> bool:
    """只判斷事前宣告的 Regime 是否適用，不產生訊號或部位。"""
    if tag.get("direction") == "uncertain" or tag.get("volatility") == "uncertain":
        return False
    for rule in eligibility.get("applicable", []):
        positions = rule.get("allowed_positions")
        if (
            tag.get("direction") == rule.get("direction")
            and tag.get("volatility") in rule.get("volatility", [])
            and isinstance(positions, list)
            and bool(positions)
        ):
            return True
    return False


def total_turnover_participation_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    turnover_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact next-day executable events without calculating returns or P&L."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    upper_fraction = float(event_filter["upper_percentile"])
    thresholds: dict[str, float] = {}
    totals: dict[str, float] = {}
    prior_totals: list[float] = []
    for row in sorted(turnover_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        total = float(row["total_turnover_money_twd"])
        if len(prior_totals) >= minimum_prior:
            thresholds[day_text] = percentile(prior_totals[-window:], upper_fraction)
        totals[day_text] = total
        prior_totals.append(total)

    long_events = 0
    short_events = 0
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        total = totals.get(str(observation["date"]))
        threshold = thresholds.get(str(observation["date"]))
        signal_field_ready += int(total is not None)
        threshold_ready += int(threshold is not None)
        if total is None or threshold is None or total < threshold or index + 1 >= len(series):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        direction = tag.get("direction")
        if not coverage_regime_applicable(tag, profile["regime_eligibility"]):
            continue
        signal_move = float(observation["close"]) - float(observation["open"])
        if direction == "Bull" and signal_move > 0:
            long_events += 1
        elif direction == "Bear" and signal_move < 0:
            short_events += 1
        else:
            continue
        applicable_by_regime[f"{direction}|{tag['volatility']}"] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def bull_total_turnover_participation_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    turnover_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact Bull-long next-day events by frozen recent window without P&L."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    upper_fraction = float(event_filter["upper_percentile"])
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    thresholds: dict[str, float] = {}
    totals: dict[str, float] = {}
    prior_totals: list[float] = []
    for row in sorted(turnover_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        total = float(row["total_turnover_money_twd"])
        if len(prior_totals) >= minimum_prior:
            thresholds[day_text] = percentile(prior_totals[-window:], upper_fraction)
        totals[day_text] = total
        prior_totals.append(total)

    normalized_windows = [
        {
            "name": str(item["name"]),
            "start": parse_day(item["start"], "近期窗口開始日期"),
            "end": parse_day(item["end"], "近期窗口結束日期"),
        }
        for item in event_filter["recent_windows"]
    ]
    recent_counts = {item["name"]: 0 for item in normalized_windows}
    long_events = 0
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        total = totals.get(str(observation["date"]))
        threshold = thresholds.get(str(observation["date"]))
        signal_field_ready += int(total is not None)
        threshold_ready += int(threshold is not None)
        if total is None or threshold is None or total < threshold or index + 1 >= len(series):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            tag.get("direction") != "Bull"
            or not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or float(observation["close"]) <= float(observation["open"])
        ):
            continue
        long_events += 1
        applicable_by_regime[f"Bull|{tag['volatility']}"] += 1
        for recent_window in normalized_windows:
            if recent_window["start"] <= observation_date <= recent_window["end"]:
                recent_counts[recent_window["name"]] += 1

    return {
        "eligible_regime_observations": long_events,
        "eligible_long_events": long_events,
        "eligible_short_events": 0,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": 0,
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_counts,
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def failed_breakout_sideway_reversal_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact prior-day failed-breakout events without using execution P&L."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in event_filter["recent_windows"]
    }
    recent_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    same_contract_triplets = 0
    valid_ohlc_triplets = 0
    expiry_safe_triplets = 0
    both_failed_breakouts = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for signal_index in range(1, len(series) - 1):
        reference = series[signal_index - 1]
        signal = series[signal_index]
        execution = series[signal_index + 1]
        tag = tags[signal_index]
        signal_date = parse_day(signal.get("date"), "訊號日期")
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        reference_date = parse_day(reference.get("date"), "參考日期")
        execution_date = parse_day(execution.get("date"), "執行日期")
        if not (
            reference_date < signal_date < execution_date
            and (signal_date - reference_date).days <= maximum_gap_days
            and (execution_date - signal_date).days <= maximum_gap_days
            and execution_date <= evaluation_end
        ):
            continue
        contract = str(signal.get("contract") or "")
        if (
            not contract
            or str(reference.get("contract") or "") != contract
            or str(execution.get("contract") or "") != contract
        ):
            continue
        same_contract_triplets += 1
        required_fields = {
            id(reference): (reference, ("open", "high", "low", "close")),
            id(signal): (signal, ("open", "high", "low", "close")),
            id(execution): (execution, ("open", "close")),
        }
        if any(
            row.get(field) is None
            for row, fields in required_fields.values()
            for field in fields
        ):
            continue
        try:
            reference_open = float(reference["open"])
            reference_high = float(reference["high"])
            reference_low = float(reference["low"])
            reference_close = float(reference["close"])
            signal_open = float(signal["open"])
            signal_high = float(signal["high"])
            signal_low = float(signal["low"])
            signal_close = float(signal["close"])
            execution_open = float(execution["open"])
            execution_close = float(execution["close"])
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(
            math.isfinite(value) and value > 0
            for value in (
                reference_open,
                reference_high,
                reference_low,
                reference_close,
                signal_open,
                signal_high,
                signal_low,
                signal_close,
                execution_open,
                execution_close,
            )
        ):
            continue
        if not (
            reference_low <= min(reference_open, reference_close) <= max(reference_open, reference_close) <= reference_high
            and signal_low <= min(signal_open, signal_close) <= max(signal_open, signal_close) <= signal_high
        ):
            continue
        valid_ohlc_triplets += 1
        if any(
            row.get("verified_last_trading_day") is None
            or row.get("trading_days_to_last_trading_day") is None
            or int(row["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for row in (reference, signal, execution)
        ):
            continue
        expiry_safe_triplets += 1
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        upper_failed = signal_high > reference_high and signal_close <= reference_high
        lower_failed = signal_low < reference_low and signal_close >= reference_low
        if upper_failed and lower_failed:
            both_failed_breakouts += 1
            continue
        if upper_failed:
            short_events += 1
        elif lower_failed:
            long_events += 1
        else:
            continue
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                recent_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_counts,
        "same_contract_reference_signal_execution_observations": same_contract_triplets,
        "valid_ohlc_reference_signal_execution_observations": valid_ohlc_triplets,
        "expiry_safe_reference_signal_execution_observations": expiry_safe_triplets,
        "both_failed_breakout_cash_observations": both_failed_breakouts,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def down_turnover_dominance_sideway_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    down_turnover_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact Sideway short opportunities; never read execution-day P&L."""

    event_filter = profile["event_filter"]
    threshold = float(event_filter["short_threshold"])
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in down_turnover_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in event_filter["recent_windows"]
    }
    recent_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    dominance_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for index, (signal, tag) in enumerate(zip(series, tags)):
        signal_date = parse_day(signal.get("date"), "訊號日期")
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        turnover = rows_by_date.get(signal_date.isoformat())
        signal_field_ready += int(turnover is not None)
        if turnover is None:
            continue
        try:
            down_share = float(turnover["down_turnover_share"])
            up_money = int(turnover["up_turnover_money_twd"])
            down_money = int(turnover["down_turnover_money_twd"])
            directional_count = int(turnover["directional_security_count"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if (
            not math.isfinite(down_share)
            or down_share <= threshold
            or down_money <= up_money
            or directional_count < 100
        ):
            continue
        dominance_observations += 1
        if index + 1 >= len(series):
            continue
        execution = series[index + 1]
        execution_date = parse_day(execution.get("date"), "執行日期")
        if (
            execution_date <= signal_date
            or execution_date > evaluation_end
            or (execution_date - signal_date).days > maximum_gap_days
        ):
            continue
        contract = str(signal.get("contract") or "")
        if not contract or str(execution.get("contract") or "") != contract:
            continue
        if any(
            row.get(field) is None
            for row in (signal, execution)
            for field in ("open", "close")
        ):
            continue
        if any(
            row.get("verified_last_trading_day") is None
            or row.get("trading_days_to_last_trading_day") is None
            or int(row["trading_days_to_last_trading_day"]) < minimum_expiry_days
            for row in (signal, execution)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                recent_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_counts,
        "signal_field_ready_observations": signal_field_ready,
        "down_turnover_dominance_observations": dominance_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def bear_friday_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count executable Bear Fridays without reading Friday price direction or P&L."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_prior_regime_calendar_gap_days"])
    windows = {
        str(item["name"]): (
            parse_day(item["start"], "窗口開始日期"),
            parse_day(item["end"], "窗口結束日期"),
        )
        for item in event_filter["windows"]
    }
    window_counts = {name: 0 for name in windows}
    short_events = 0
    friday_market_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for index in range(1, len(series)):
        prior = series[index - 1]
        execution = series[index]
        tag = tags[index]
        execution_date = parse_day(execution.get("date"), "執行日期")
        if not evaluation_start <= execution_date <= evaluation_end:
            continue
        if execution_date.isoweekday() != int(event_filter["eligible_iso_weekday"]):
            continue
        friday_market_observations += 1
        prior_date = parse_day(prior.get("date"), "前一完成 Regime 日期")
        if (
            prior_date >= execution_date
            or (execution_date - prior_date).days > maximum_gap_days
        ):
            continue
        contract = str(execution.get("contract") or "")
        if not contract or execution.get("open") is None or execution.get("close") is None:
            continue
        try:
            open_price = float(execution["open"])
            close_price = float(execution["close"])
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) and value > 0 for value in (open_price, close_price)):
            continue
        if (
            execution.get("verified_last_trading_day") is None
            or execution.get("trading_days_to_last_trading_day") is None
            or int(execution["trading_days_to_last_trading_day"]) < minimum_expiry_days
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bear"
            or tag.get("volatility") not in ("Low", "Normal", "High")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= execution_date <= window_end:
                window_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_window_events": dict(event_filter["minimum_window_events"]),
        "window_event_counts": window_counts,
        "friday_market_observations": friday_market_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def range_contraction_sideway_reversal_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact two-day range contractions without observing execution P&L."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in event_filter["recent_windows"]
    }
    recent_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    same_contract_triplets = 0
    valid_ohlc_triplets = 0
    expiry_safe_triplets = 0
    equal_or_expanded_range_cash = 0
    doji_cash = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for signal_index in range(1, len(series) - 1):
        reference = series[signal_index - 1]
        signal = series[signal_index]
        execution = series[signal_index + 1]
        tag = tags[signal_index]
        signal_date = parse_day(signal.get("date"), "訊號日期")
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        reference_date = parse_day(reference.get("date"), "參考日期")
        execution_date = parse_day(execution.get("date"), "執行日期")
        if not (
            reference_date < signal_date < execution_date
            and (signal_date - reference_date).days <= maximum_gap_days
            and (execution_date - signal_date).days <= maximum_gap_days
            and execution_date <= evaluation_end
        ):
            continue
        contract = str(signal.get("contract") or "")
        if (
            not contract
            or str(reference.get("contract") or "") != contract
            or str(execution.get("contract") or "") != contract
        ):
            continue
        same_contract_triplets += 1
        required_fields = {
            id(reference): (reference, ("open", "high", "low", "close")),
            id(signal): (signal, ("open", "high", "low", "close")),
            id(execution): (execution, ("open", "close")),
        }
        if any(
            row.get(field) is None
            for row, fields in required_fields.values()
            for field in fields
        ):
            continue
        try:
            reference_open = float(reference["open"])
            reference_high = float(reference["high"])
            reference_low = float(reference["low"])
            reference_close = float(reference["close"])
            signal_open = float(signal["open"])
            signal_high = float(signal["high"])
            signal_low = float(signal["low"])
            signal_close = float(signal["close"])
            execution_open = float(execution["open"])
            execution_close = float(execution["close"])
        except (TypeError, ValueError, OverflowError):
            continue
        if not all(
            math.isfinite(value) and value > 0
            for value in (
                reference_open,
                reference_high,
                reference_low,
                reference_close,
                signal_open,
                signal_high,
                signal_low,
                signal_close,
                execution_open,
                execution_close,
            )
        ):
            continue
        if not (
            reference_low <= min(reference_open, reference_close) <= max(reference_open, reference_close) <= reference_high
            and signal_low <= min(signal_open, signal_close) <= max(signal_open, signal_close) <= signal_high
            and reference_high > reference_low
            and signal_high > signal_low
        ):
            continue
        valid_ohlc_triplets += 1
        if any(
            row.get("verified_last_trading_day") is None
            or row.get("trading_days_to_last_trading_day") is None
            or int(row["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for row in (reference, signal, execution)
        ):
            continue
        expiry_safe_triplets += 1
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        if signal_high - signal_low >= reference_high - reference_low:
            equal_or_expanded_range_cash += 1
            continue
        if signal_close == signal_open:
            doji_cash += 1
            continue
        if signal_close > signal_open:
            short_events += 1
        else:
            long_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                recent_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_counts,
        "same_contract_reference_signal_execution_observations": same_contract_triplets,
        "valid_ohlc_reference_signal_execution_observations": valid_ohlc_triplets,
        "expiry_safe_reference_signal_execution_observations": expiry_safe_triplets,
        "equal_or_expanded_range_cash_observations": equal_or_expanded_range_cash,
        "doji_cash_observations": doji_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def day_trading_breadth_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    breadth_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact symmetric reversal events without calculating returns or P&L."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    upper_fraction = float(event_filter["upper_percentile"])
    thresholds: dict[str, float] = {}
    values: dict[str, float] = {}
    prior_values: list[float] = []
    for row in sorted(breadth_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        value = float(row["day_trading_participation_breadth"])
        if len(prior_values) >= minimum_prior:
            thresholds[day_text] = percentile(prior_values[-window:], upper_fraction)
        values[day_text] = value
        prior_values.append(value)

    long_events = 0
    short_events = 0
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        value = values.get(str(observation["date"]))
        threshold = thresholds.get(str(observation["date"]))
        signal_field_ready += int(value is not None)
        threshold_ready += int(threshold is not None)
        if value is None or threshold is None or value < threshold or index + 1 >= len(series):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        direction = tag.get("direction")
        if not coverage_regime_applicable(tag, profile["regime_eligibility"]):
            continue
        signal_move = float(observation["close"]) - float(observation["open"])
        if direction == "Bull" and signal_move > 0:
            short_events += 1
        elif direction == "Bear" and signal_move < 0:
            long_events += 1
        else:
            continue
        applicable_by_regime[f"{direction}|{tag['volatility']}"] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def margin_deleveraging_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    margin_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]] | None,
) -> dict[str, Any]:
    """Count exact Bear short opportunities from sustained margin contraction without P&L."""

    event_filter = profile["event_filter"]
    lookback = int(event_filter["lookback_intervals"])
    minimum_negative = int(event_filter["minimum_negative_daily_changes"])
    ordered_rows = sorted(margin_rows, key=lambda item: str(item["date"]))
    balances_by_date: dict[str, float] = {}
    signal_dates: set[str] = set()
    balances: list[float] = []
    for index, row in enumerate(ordered_rows):
        day_text = str(row["date"])
        balance = float(row["today_balance_twd"])
        balances_by_date[day_text] = balance
        balances.append(balance)
        if index < lookback:
            continue
        changes = [
            balances[position] - balances[position - 1]
            for position in range(index - lookback + 1, index + 1)
        ]
        if (
            balance < balances[index - lookback]
            and sum(change < 0 for change in changes) >= minimum_negative
        ):
            signal_dates.add(day_text)

    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in (configured_recent_windows or [])
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        day_text = str(observation["date"])
        signal_field_ready += int(day_text in balances_by_date)
        if day_text not in signal_dates or index + 1 >= len(series):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bear"
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    result = {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "signal_field_ready_observations": signal_field_ready,
        "deleveraging_signal_observations": len(signal_dates),
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }
    if configured_recent_windows is not None:
        result.update(
            {
                "minimum_events_each_recent_window": int(
                    event_filter["minimum_events_each_recent_window"]
                ),
                "recent_window_event_counts": recent_window_event_counts,
            }
        )
    return result


def margin_short_covering_breadth_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    breadth_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count exact Bear-long events after broad margin-short covering, without P&L."""

    event_filter = profile["event_filter"]
    rows_by_date = {str(row["date"]): row for row in breadth_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    minimum_active = int(event_filter["minimum_active_security_count"])
    breadth_threshold = float(event_filter["covering_breadth_threshold"])
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    long_events = 0
    signal_field_ready = 0
    covering_majority_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(str(observation["date"]))
        signal_field_ready += int(row is not None)
        if row is None:
            continue
        active_count = int(row["active_security_count"])
        breadth = float(row["margin_short_covering_breadth"])
        covering_majority = active_count >= minimum_active and breadth > breadth_threshold
        covering_majority_observations += int(covering_majority)
        if (
            not covering_majority
            or float(observation["close"]) <= float(observation["open"])
            or index + 1 >= len(series)
        ):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bear"
        ):
            continue
        long_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events,
        "eligible_long_events": long_events,
        "eligible_short_events": 0,
        "minimum_long_events": int(event_filter["minimum_direction_events"]),
        "minimum_short_events": 0,
        "minimum_events_each_recent_window": int(
            event_filter["minimum_events_each_recent_window"]
        ),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "covering_majority_observations": covering_majority_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def nearest_rank(values: list[float], fraction: float) -> float:
    """Return the frozen nearest-rank quantile for a non-empty reference."""
    if not values or not 0 < fraction <= 1:
        raise ValueError("nearest-rank requires values and 0 < fraction <= 1")
    ordered = sorted(values)
    return ordered[max(0, math.ceil(fraction * len(ordered)) - 1)]


def leveraged_inverse_etf_attention_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    attention_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count exact Sideway ETF-attention reversals without returns or P&L."""

    event_filter = profile["event_filter"]
    reference_window = int(event_filter["reference_window_complete_pair_days"])
    lower_fraction = float(event_filter["lower_percentile"])
    upper_fraction = float(event_filter["upper_percentile"])
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in attention_rows}
    attention_history = [
        (parse_day(row["date"], "ETF attention date"), float(row["leveraged_attention_share"]))
        for row in attention_rows
    ]
    history_index = {day.isoformat(): index for index, (day, _) in enumerate(attention_history)}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    signal_field_ready = 0
    reference_ready = 0
    lower_extreme_observations = 0
    upper_extreme_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(str(observation["date"]))
        signal_field_ready += int(row is not None)
        if row is None:
            continue
        attention_index = history_index.get(observation_date.isoformat())
        if attention_index is None or attention_index < reference_window:
            continue
        reference = [
            share
            for _, share in attention_history[
                attention_index - reference_window : attention_index
            ]
        ]
        if len(reference) != reference_window:
            continue
        reference_ready += 1
        share = float(row["leveraged_attention_share"])
        lower_boundary = nearest_rank(reference, lower_fraction)
        upper_boundary = nearest_rank(reference, upper_fraction)
        lower_extreme = share < lower_boundary
        upper_extreme = share > upper_boundary
        lower_extreme_observations += int(lower_extreme)
        upper_extreme_observations += int(upper_extreme)
        signal_move = float(observation["close"]) - float(observation["open"])
        direction = 1 if lower_extreme and signal_move < 0 else -1 if upper_extreme and signal_move > 0 else 0
        if direction == 0 or series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        if direction > 0:
            long_events += 1
        else:
            short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_events_each_recent_window": int(
            event_filter["minimum_events_each_recent_window"]
        ),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "reference_ready_observations": reference_ready,
        "lower_attention_extreme_observations": lower_extreme_observations,
        "upper_attention_extreme_observations": upper_extreme_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def twse_limit_imbalance_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    breadth_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count exact official TWSE price-limit imbalance events without P&L."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    breadth_by_date: dict[str, tuple[int, int]] = {}
    for row in breadth_rows:
        row_date = parse_day(row.get("date"), "TWSE 漲跌停日期").isoformat()
        if row_date in breadth_by_date:
            raise CliError(4, "twse_limit_imbalance_duplicate", "TWSE 漲跌停資料包含重複日期")
        try:
            advance_limits = int(row[event_filter["advance_limit_field"]])
            decline_limits = int(row[event_filter["decline_limit_field"]])
        except (KeyError, TypeError, ValueError) as exc:
            raise CliError(4, "twse_limit_imbalance_invalid", "TWSE 漲跌停資料欄位無效") from exc
        if advance_limits < 0 or decline_limits < 0:
            raise CliError(4, "twse_limit_imbalance_invalid", "TWSE 漲跌停家數不得為負")
        breadth_by_date[row_date] = (advance_limits, decline_limits)

    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    signal_field_ready = 0
    unequal_limit_observations = 0
    equal_limit_count_cash = 0
    bear_advance_limit_cash = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        limit_counts = breadth_by_date.get(observation_date.isoformat())
        if limit_counts is None:
            continue
        signal_field_ready += 1
        advance_limits, decline_limits = limit_counts
        if advance_limits == decline_limits:
            equal_limit_count_cash += 1
            continue
        unequal_limit_observations += 1
        direction = 0
        if coverage_regime_applicable(tag, profile["regime_eligibility"]):
            if tag.get("direction") == "Sideway" and tag.get("volatility") in {"Low", "Normal"}:
                direction = 1 if advance_limits > decline_limits else -1
            elif tag.get("direction") == "Bear" and tag.get("volatility") in {"Low", "Normal", "High"}:
                if decline_limits > advance_limits:
                    direction = -1
                else:
                    bear_advance_limit_cash += 1
        if direction == 0 or series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if direction > 0:
            long_events += 1
        else:
            short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "unequal_limit_observations": unequal_limit_observations,
        "equal_limit_count_cash_observations": equal_limit_count_cash,
        "bear_advance_limit_cash_observations": bear_advance_limit_cash,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def twse_sector_relative_strength_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    sector_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count exact AI-era Sideway sector-relative reversals without P&L."""

    event_filter = profile["event_filter"]
    reference_window = int(event_filter["reference_observations"])
    lower_fraction = float(event_filter["lower_percentile"])
    upper_fraction = float(event_filter["upper_percentile"])
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    ordered_rows = sorted(sector_rows, key=lambda row: str(row["date"]))
    relative_history: list[tuple[date, float]] = []
    previous_row: dict[str, Any] | None = None
    for row in ordered_rows:
        if previous_row is not None:
            electronic_return = (
                float(row["electronic_total_return_index"])
                / float(previous_row["electronic_total_return_index"])
                - 1.0
            )
            financial_return = (
                float(row["financial_insurance_total_return_index"])
                / float(previous_row["financial_insurance_total_return_index"])
                - 1.0
            )
            relative_history.append(
                (
                    parse_day(row["date"], "TWSE 類股報酬日期"),
                    electronic_return - financial_return,
                )
            )
        previous_row = row
    history_index = {
        day.isoformat(): index for index, (day, _) in enumerate(relative_history)
    }
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "AI 時代窗口開始日期"),
            parse_day(item["end"], "AI 時代窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    signal_field_ready = 0
    reference_ready = 0
    lower_extreme_observations = 0
    upper_extreme_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        relative_index = history_index.get(observation_date.isoformat())
        signal_field_ready += int(relative_index is not None)
        if relative_index is None or relative_index < reference_window:
            continue
        reference = [
            relative_return
            for _, relative_return in relative_history[
                relative_index - reference_window : relative_index
            ]
        ]
        if len(reference) != reference_window:
            continue
        reference_ready += 1
        relative_return = relative_history[relative_index][1]
        lower_boundary = nearest_rank(reference, lower_fraction)
        upper_boundary = nearest_rank(reference, upper_fraction)
        lower_extreme = relative_return < lower_boundary
        upper_extreme = relative_return > upper_boundary
        lower_extreme_observations += int(lower_extreme)
        upper_extreme_observations += int(upper_extreme)
        direction = 1 if lower_extreme else -1 if upper_extreme else 0
        if direction == 0 or series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        if direction > 0:
            long_events += 1
        else:
            short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(
            event_filter["minimum_recent_window_events"]
        ),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "reference_ready_observations": reference_ready,
        "lower_relative_return_extreme_observations": lower_extreme_observations,
        "upper_relative_return_extreme_observations": upper_extreme_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def twse_sector_five_day_leadership_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    sector_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count exact Sideway five-observation sector-leadership continuations without P&L."""

    event_filter = profile["event_filter"]
    lookback = int(event_filter["lookback_complete_observations"])
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    ordered_rows = sorted(sector_rows, key=lambda row: str(row["date"]))
    sector_index = {str(row["date"]): index for index, row in enumerate(ordered_rows)}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    signal_field_ready = 0
    lookback_ready = 0
    positive_leadership_observations = 0
    negative_leadership_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        relative_index = sector_index.get(observation_date.isoformat())
        signal_field_ready += int(relative_index is not None)
        if relative_index is None or relative_index < lookback - 1:
            continue
        window_rows = ordered_rows[relative_index - lookback + 1 : relative_index + 1]
        if len(window_rows) != lookback:
            continue
        window_days = [parse_day(row["date"], "TWSE 類股報酬日期") for row in window_rows]
        if any((right - left).days > maximum_gap_days for left, right in zip(window_days, window_days[1:])):
            continue
        try:
            electronic_start = float(window_rows[0]["electronic_total_return_index"])
            electronic_end = float(window_rows[-1]["electronic_total_return_index"])
            financial_start = float(window_rows[0]["financial_insurance_total_return_index"])
            financial_end = float(window_rows[-1]["financial_insurance_total_return_index"])
        except (KeyError, TypeError, ValueError) as exc:
            raise CliError(4, "twse_sector_total_return_invalid", "TWSE 類股報酬指數缺少有效數值") from exc
        if min(electronic_start, electronic_end, financial_start, financial_end) <= 0:
            raise CliError(4, "twse_sector_total_return_invalid", "TWSE 類股報酬指數必須為正數")
        lookback_ready += 1
        relative_leadership = electronic_end / electronic_start - financial_end / financial_start
        direction = 1 if relative_leadership > 0.0 else -1 if relative_leadership < 0.0 else 0
        positive_leadership_observations += int(direction > 0)
        negative_leadership_observations += int(direction < 0)
        if direction == 0 or series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(item.get(field) is None for item in (observation, next_observation) for field in ("open", "close")):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        if direction > 0:
            long_events += 1
        else:
            short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "lookback_ready_observations": lookback_ready,
        "positive_leadership_observations": positive_leadership_observations,
        "negative_leadership_observations": negative_leadership_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def taiex_tpex_relative_risk_appetite_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    paired_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count executable Bear shorts after negative TPEx-vs-TAIEX relative return."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    ordered_rows = sorted(paired_rows, key=lambda row: str(row["date"]))
    relative_returns: dict[str, float] = {}
    previous_row: dict[str, Any] | None = None
    for row in ordered_rows:
        if previous_row is not None:
            taiex_return = (
                float(row["taiex_total_return_index"])
                / float(previous_row["taiex_total_return_index"])
                - 1.0
            )
            tpex_return = (
                float(row["tpex_total_return_index"])
                / float(previous_row["tpex_total_return_index"])
                - 1.0
            )
            relative_returns[str(row["date"])] = tpex_return - taiex_return
        previous_row = row

    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    negative_relative_observations = 0
    negative_tx_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        relative_return = relative_returns.get(observation_date.isoformat())
        signal_field_ready += int(relative_return is not None)
        if relative_return is None or relative_return >= 0:
            continue
        negative_relative_observations += 1
        if observation.get("open") is None or observation.get("close") is None:
            continue
        if float(observation["close"]) >= float(observation["open"]):
            continue
        negative_tx_observations += 1
        if series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bear"
            or tag.get("volatility") not in ("Low", "Normal", "High")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "negative_relative_return_observations": negative_relative_observations,
        "negative_tx_signal_day_observations": negative_tx_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def government_bank_support_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    support_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count executable Sideway longs after down-day government-bank support."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in support_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    long_events = 0
    signal_field_ready = 0
    positive_net_buy_observations = 0
    negative_tx_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(observation_date.isoformat())
        signal_field_ready += int(row is not None)
        if row is None or float(row["net_buy_amount_twd"]) <= 0:
            continue
        positive_net_buy_observations += 1
        if observation.get("open") is None or observation.get("close") is None:
            continue
        if float(observation["close"]) >= float(observation["open"]):
            continue
        negative_tx_observations += 1
        if series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        long_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events,
        "eligible_long_events": long_events,
        "eligible_short_events": 0,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": 0,
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "positive_government_bank_net_buy_observations": positive_net_buy_observations,
        "negative_tx_signal_day_observations": negative_tx_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def market_cap_narrow_leadership_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    leadership_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count executable Sideway shorts after narrow market-cap leadership."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in leadership_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    positive_weighted_observations = 0
    negative_median_observations = 0
    positive_tx_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(observation_date.isoformat())
        signal_field_ready += int(row is not None)
        if row is None or float(row["market_cap_weighted_intraday_return"]) <= 0:
            continue
        positive_weighted_observations += 1
        if float(row["cross_sectional_median_intraday_return"]) >= 0:
            continue
        negative_median_observations += 1
        if observation.get("open") is None or observation.get("close") is None:
            continue
        if float(observation["close"]) <= float(observation["open"]):
            continue
        positive_tx_observations += 1
        if series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "positive_market_cap_weighted_observations": positive_weighted_observations,
        "negative_cross_sectional_median_observations": negative_median_observations,
        "positive_tx_signal_day_observations": positive_tx_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def opening_countermove_failure_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    minute_days: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
) -> dict[str, Any]:
    """Count strict 09:00-to-09:15 counter-Regime failures without reading PnL."""

    event_filter = profile["event_filter"]
    specialist = str(event_filter["specialist"])
    expected_direction = "Bull" if specialist == "bull_long" else "Bear"
    expected_position = "long" if specialist == "bull_long" else "short"
    days_by_date = {str(item.get("date")): item for item in minute_days}
    windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in event_filter["recent_windows"]
    }
    recent_counts = {name: 0 for name in windows}
    eligible_events = 0
    complete_minute_days = 0
    strict_countermove_observations = 0
    strict_failure_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for observation, tag in zip(series, tags):
        observation_date = parse_day(observation.get("date"), "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        minute_day = days_by_date.get(observation_date.isoformat())
        if (
            not isinstance(minute_day, dict)
            or minute_day.get("contract") != "TXFR1"
            or not isinstance(minute_day.get("bars"), list)
            or len(minute_day["bars"]) != 300
        ):
            continue
        bars_by_time: dict[str, dict[str, Any]] = {}
        expected_start = datetime.combine(
            observation_date,
            datetime.min.time(),
            tzinfo=TAIPEI,
        ).replace(hour=8, minute=46)
        continuous = True
        for index, bar in enumerate(minute_day["bars"]):
            if not isinstance(bar, dict):
                continuous = False
                break
            expected_timestamp = expected_start + timedelta(minutes=index)
            try:
                timestamp = datetime.fromisoformat(str(bar.get("timestamp")))
            except ValueError:
                continuous = False
                break
            if timestamp != expected_timestamp:
                continuous = False
                break
            bars_by_time[timestamp.strftime("%H:%M")] = bar
        if not continuous:
            continue
        complete_minute_days += 1
        reference_bar = bars_by_time.get(event_filter["opening_reference_timestamp"])
        first_half_bar = bars_by_time.get(event_filter["first_half_close_timestamp"])
        full_observation_bar = bars_by_time.get(event_filter["full_observation_close_timestamp"])
        if not all(isinstance(item, dict) for item in (reference_bar, first_half_bar, full_observation_bar)):
            continue
        try:
            opening = float(reference_bar["open"])
            first_half_close = float(first_half_bar["close"])
            full_observation_close = float(full_observation_bar["close"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not all(math.isfinite(value) for value in (opening, first_half_close, full_observation_close)):
            continue
        countered = (
            first_half_close < opening
            if specialist == "bull_long"
            else first_half_close > opening
        )
        if not countered:
            continue
        strict_countermove_observations += 1
        failed = (
            full_observation_close > opening
            if specialist == "bull_long"
            else full_observation_close < opening
        )
        if not failed:
            continue
        strict_failure_observations += 1
        if (
            tag.get("direction") != expected_direction
            or tag.get("volatility") not in {"Low", "Normal", "High"}
            or not coverage_regime_applicable(tag, profile["regime_eligibility"])
        ):
            continue
        eligible_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in windows.items():
            if window_start <= observation_date <= window_end:
                recent_counts[name] += 1

    return {
        "eligible_regime_observations": eligible_events,
        "eligible_long_events": eligible_events if expected_position == "long" else 0,
        "eligible_short_events": eligible_events if expected_position == "short" else 0,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_counts,
        "complete_txfr1_minute_days": complete_minute_days,
        "strict_opening_countermove_observations": strict_countermove_observations,
        "strict_opening_countermove_failure_observations": strict_failure_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def market_cap_leadership_bull_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    leadership_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count Bull long events from positive market-cap leadership without TX direction."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in leadership_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_counts = {name: 0 for name in recent_windows}
    long_events = 0
    signal_field_ready = 0
    positive_weighted_observations = 0
    weighted_above_median_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for index, (signal, tag) in enumerate(zip(series, tags)):
        signal_date = parse_day(signal.get("date"), "訊號日期")
        if not evaluation_start <= signal_date <= evaluation_end:
            continue
        row = rows_by_date.get(signal_date.isoformat())
        signal_field_ready += int(row is not None)
        if row is None:
            continue
        try:
            weighted_return = float(row["market_cap_weighted_intraday_return"])
            median_return = float(row["cross_sectional_median_intraday_return"])
        except (KeyError, TypeError, ValueError, OverflowError):
            continue
        if not (math.isfinite(weighted_return) and math.isfinite(median_return)):
            continue
        if weighted_return <= 0:
            continue
        positive_weighted_observations += 1
        if weighted_return <= median_return:
            continue
        weighted_above_median_observations += 1
        if index + 1 >= len(series):
            continue
        execution = series[index + 1]
        execution_date = parse_day(execution.get("date"), "執行日期")
        if (
            execution_date <= signal_date
            or execution_date > evaluation_end
            or (execution_date - signal_date).days > maximum_gap_days
        ):
            continue
        contract = str(signal.get("contract") or "")
        if not contract or str(execution.get("contract") or "") != contract:
            continue
        if any(
            observation.get(field) is None
            for observation in (signal, execution)
            for field in ("open", "close")
        ):
            continue
        if any(
            observation.get("verified_last_trading_day") is None
            or observation.get("trading_days_to_last_trading_day") is None
            or int(observation["trading_days_to_last_trading_day"]) < minimum_expiry_days
            for observation in (signal, execution)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bull"
            or tag.get("volatility") not in ("Low", "Normal", "High")
        ):
            continue
        long_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= signal_date and execution_date <= window_end:
                recent_counts[name] += 1

    return {
        "eligible_regime_observations": long_events,
        "eligible_long_events": long_events,
        "eligible_short_events": 0,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": 0,
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_counts,
        "signal_field_ready_observations": signal_field_ready,
        "positive_market_cap_weighted_observations": positive_weighted_observations,
        "market_cap_weighted_above_median_observations": weighted_above_median_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def market_cap_relative_breadth_bear_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    leadership_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count Bear shorts when market-cap return exceeds median return on a down TX day."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in leadership_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    weighted_above_median_observations = 0
    negative_tx_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(observation_date.isoformat())
        signal_field_ready += int(row is not None)
        if row is None:
            continue
        if float(row["market_cap_weighted_intraday_return"]) <= float(
            row["cross_sectional_median_intraday_return"]
        ):
            continue
        weighted_above_median_observations += 1
        if observation.get("open") is None or observation.get("close") is None:
            continue
        if float(observation["close"]) >= float(observation["open"]):
            continue
        negative_tx_observations += 1
        if series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bear"
            or tag.get("volatility") not in ("Low", "Normal", "High")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "market_cap_weighted_above_median_observations": weighted_above_median_observations,
        "negative_tx_signal_day_observations": negative_tx_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def market_cap_relative_breadth_sideway_breakdown_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    leadership_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count Sideway shorts when market-cap return exceeds median return on a down TX day."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in leadership_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    weighted_above_median_observations = 0
    negative_tx_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(observation_date.isoformat())
        signal_field_ready += int(row is not None)
        if row is None:
            continue
        if float(row["market_cap_weighted_intraday_return"]) <= float(
            row["cross_sectional_median_intraday_return"]
        ):
            continue
        weighted_above_median_observations += 1
        if observation.get("open") is None or observation.get("close") is None:
            continue
        if float(observation["close"]) >= float(observation["open"]):
            continue
        negative_tx_observations += 1
        if series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "market_cap_weighted_above_median_observations": weighted_above_median_observations,
        "negative_tx_signal_day_observations": negative_tx_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def cross_sectional_median_two_day_sideway_breakdown_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    breadth_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count Sideway shorts after two negative median-breadth days and a down TX day."""

    event_filter = profile["event_filter"]
    maximum_gap_days = int(event_filter["maximum_calendar_gap_days"])
    rows_by_date = {str(row["date"]): row for row in breadth_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    signal_field_ready = 0
    first_day_negative_median_observations = 0
    consecutive_negative_median_observations = 0
    negative_tx_observations = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)

    for series_index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end or series_index == 0:
            continue
        previous_observation = series[series_index - 1]
        previous_date = parse_day(previous_observation["date"], "前一交易日期")
        previous_row = rows_by_date.get(previous_date.isoformat())
        current_row = rows_by_date.get(observation_date.isoformat())
        signal_field_ready += int(previous_row is not None and current_row is not None)
        if previous_row is None or current_row is None:
            continue
        if (observation_date - previous_date).days > maximum_gap_days:
            continue
        if float(previous_row["cross_sectional_median_intraday_return"]) >= 0:
            continue
        first_day_negative_median_observations += 1
        if float(current_row["cross_sectional_median_intraday_return"]) >= 0:
            continue
        consecutive_negative_median_observations += 1
        if observation.get("open") is None or observation.get("close") is None:
            continue
        if float(observation["close"]) >= float(observation["open"]):
            continue
        negative_tx_observations += 1
        if series_index + 1 >= len(series):
            continue
        next_observation = series[series_index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > maximum_gap_days:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
            or tag.get("volatility") not in ("Low", "Normal")
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "minimum_recent_window_events": dict(event_filter["minimum_recent_window_events"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "first_day_negative_median_observations": first_day_negative_median_observations,
        "consecutive_negative_median_observations": consecutive_negative_median_observations,
        "negative_tx_second_signal_day_observations": negative_tx_observations,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def institutional_disagreement_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    disagreement_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    configured_recent_windows: list[dict[str, Any]],
) -> dict[str, Any]:
    """Count exact Sideway next-day reversals after foreign/trust disagreement, without P&L."""

    event_filter = profile["event_filter"]
    rows_by_date = {str(row["date"]): row for row in disagreement_rows}
    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in configured_recent_windows
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    long_events = 0
    short_events = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        row = rows_by_date.get(str(observation["date"]))
        signal_field_ready += int(row is not None)
        if row is None or not row["disagreement_state"] or index + 1 >= len(series):
            continue
        signal_move = float(observation["close"]) - float(observation["open"])
        if signal_move == 0:
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Sideway"
        ):
            continue
        if signal_move > 0:
            short_events += 1
        else:
            long_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "signal_field_ready_observations": signal_field_ready,
        "disagreement_signal_observations": sum(
            bool(row["disagreement_state"]) for row in disagreement_rows
        ),
        "minimum_events_each_recent_window": int(
            event_filter["minimum_events_each_recent_window"]
        ),
        "recent_window_event_counts": recent_window_event_counts,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def cross_sectional_coherence_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    dispersion_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count exact low-dispersion aligned events without calculating returns or P&L."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    lower_fraction = float(event_filter["lower_percentile"])
    thresholds: dict[str, float] = {}
    values: dict[str, float] = {}
    prior_values: list[float] = []
    for row in sorted(dispersion_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        value = float(row["intraday_return_mad"])
        if len(prior_values) >= minimum_prior:
            thresholds[day_text] = percentile(prior_values[-window:], lower_fraction)
        values[day_text] = value
        prior_values.append(value)

    long_events = 0
    short_events = 0
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        value = values.get(str(observation["date"]))
        threshold = thresholds.get(str(observation["date"]))
        signal_field_ready += int(value is not None)
        threshold_ready += int(threshold is not None)
        if value is None or threshold is None or value > threshold or index + 1 >= len(series):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        direction = tag.get("direction")
        if not coverage_regime_applicable(tag, profile["regime_eligibility"]):
            continue
        signal_move = float(observation["close"]) - float(observation["open"])
        if direction == "Bull" and signal_move > 0:
            long_events += 1
        elif direction == "Bear" and signal_move < 0:
            short_events += 1
        else:
            continue
        applicable_by_regime[f"{direction}|{tag['volatility']}"] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def cross_sectional_dispersion_bear_reversal_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    dispersion_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
    recent_windows: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Count exact high-dispersion Bear reversal events without calculating P&L."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    upper_fraction = float(event_filter["upper_percentile"])
    thresholds: dict[str, float] = {}
    values: dict[str, float] = {}
    prior_values: list[float] = []
    for row in sorted(dispersion_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        value = float(row["intraday_return_mad"])
        if len(prior_values) >= minimum_prior:
            thresholds[day_text] = percentile(prior_values[-window:], upper_fraction)
        values[day_text] = value
        prior_values.append(value)

    long_events = 0
    parsed_recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in (recent_windows or [])
    }
    recent_window_event_counts = {name: 0 for name in parsed_recent_windows}
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        value = values.get(str(observation["date"]))
        threshold = thresholds.get(str(observation["date"]))
        signal_field_ready += int(value is not None)
        threshold_ready += int(threshold is not None)
        if value is None or threshold is None or value < threshold or index + 1 >= len(series):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if not coverage_regime_applicable(tag, profile["regime_eligibility"]):
            continue
        if tag.get("direction") != "Bear":
            continue
        signal_move = float(observation["close"]) - float(observation["open"])
        if signal_move >= 0:
            continue
        long_events += 1
        applicable_by_regime[f"Bear|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in parsed_recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    result = {
        "eligible_regime_observations": long_events,
        "eligible_long_events": long_events,
        "eligible_short_events": 0,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": 0,
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }
    if parsed_recent_windows:
        result.update(
            {
                "minimum_events_each_recent_window": int(
                    event_filter["minimum_events_each_recent_window"]
                ),
                "recent_window_event_counts": recent_window_event_counts,
            }
        )
    return result


def gap_rejection_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    gap_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count one predeclared Regime direction after broad gap rejection."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    upper_fraction = float(event_filter["upper_percentile"])
    minimum_gap_count = int(event_filter["minimum_gap_security_count"])
    value_field = str(event_filter["signal_field"])
    count_field = str(event_filter["gap_count_field"])
    thresholds: dict[str, float] = {}
    values: dict[str, float] = {}
    counts: dict[str, int] = {}
    prior_values: list[float] = []
    for row in sorted(gap_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        value = float(row[value_field])
        count = int(row[count_field])
        values[day_text] = value
        counts[day_text] = count
        if count < minimum_gap_count:
            continue
        if len(prior_values) >= minimum_prior:
            thresholds[day_text] = percentile(prior_values[-window:], upper_fraction)
        prior_values.append(value)

    long_events = 0
    short_events = 0
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        day_text = str(observation["date"])
        value = values.get(day_text)
        count = counts.get(day_text)
        threshold = thresholds.get(day_text)
        signal_field_ready += int(value is not None and count is not None)
        threshold_ready += int(threshold is not None)
        if (
            value is None
            or count is None
            or count < minimum_gap_count
            or threshold is None
            or value < threshold
            or index + 1 >= len(series)
        ):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != event_filter["regime_direction"]
        ):
            continue
        if event_filter["direction"] == "long":
            long_events += 1
        else:
            short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1

    return {
        "eligible_regime_observations": long_events + short_events,
        "eligible_long_events": long_events,
        "eligible_short_events": short_events,
        "minimum_long_events": int(event_filter["minimum_long_events"]),
        "minimum_short_events": int(event_filter["minimum_short_events"]),
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def weak_close_breadth_event_coverage(
    series: list[dict[str, Any]],
    tags: list[dict[str, Any]],
    weak_close_rows: list[dict[str, Any]],
    profile: dict[str, Any],
    evaluation_start: date,
    evaluation_end: date,
    minimum_expiry_days: int,
) -> dict[str, Any]:
    """Count frozen Bear-short events after broad weak closes and a negative TX day."""

    event_filter = profile["event_filter"]
    window = int(event_filter["reference_observations"])
    minimum_prior = int(event_filter["minimum_prior_observations"])
    upper_fraction = float(event_filter["upper_percentile"])
    minimum_eligible = int(event_filter["minimum_eligible_security_count"])
    thresholds: dict[str, float] = {}
    values: dict[str, float] = {}
    eligible_counts: dict[str, int] = {}
    prior_values: list[float] = []
    for row in sorted(weak_close_rows, key=lambda item: str(item["date"])):
        day_text = str(row["date"])
        value = float(row["weak_close_share"])
        eligible_count = int(row["eligible_security_count"])
        values[day_text] = value
        eligible_counts[day_text] = eligible_count
        if eligible_count < minimum_eligible:
            continue
        if len(prior_values) >= minimum_prior:
            thresholds[day_text] = percentile(prior_values[-window:], upper_fraction)
        prior_values.append(value)

    recent_windows = {
        str(item["name"]): (
            parse_day(item["start"], "近期窗口開始日期"),
            parse_day(item["end"], "近期窗口結束日期"),
        )
        for item in event_filter["recent_windows"]
    }
    recent_window_event_counts = {name: 0 for name in recent_windows}
    short_events = 0
    threshold_ready = 0
    signal_field_ready = 0
    applicable_by_regime: dict[str, int] = defaultdict(int)
    for index, (observation, tag) in enumerate(zip(series, tags)):
        observation_date = parse_day(observation["date"], "資料日期")
        day_text = str(observation["date"])
        value = values.get(day_text)
        eligible_count = eligible_counts.get(day_text)
        threshold = thresholds.get(day_text)
        if evaluation_start <= observation_date <= evaluation_end:
            signal_field_ready += int(value is not None and eligible_count is not None)
            threshold_ready += int(threshold is not None)
        if (
            not evaluation_start <= observation_date <= evaluation_end
            or value is None
            or eligible_count is None
            or eligible_count < minimum_eligible
            or threshold is None
            or value + 1e-12 < threshold
            or float(observation["close"]) >= float(observation["open"])
            or index + 1 >= len(series)
        ):
            continue
        next_observation = series[index + 1]
        next_date = parse_day(next_observation["date"], "下一交易日期")
        if next_date > evaluation_end or (next_date - observation_date).days > 4:
            continue
        if not observation.get("contract") or observation.get("contract") != next_observation.get("contract"):
            continue
        if any(
            item.get(field) is None
            for item in (observation, next_observation)
            for field in ("open", "close")
        ):
            continue
        if any(
            item.get("verified_last_trading_day") is None
            or item.get("trading_days_to_last_trading_day") is None
            or int(item["trading_days_to_last_trading_day"]) <= minimum_expiry_days
            for item in (observation, next_observation)
        ):
            continue
        if (
            not coverage_regime_applicable(tag, profile["regime_eligibility"])
            or tag.get("direction") != "Bear"
        ):
            continue
        short_events += 1
        applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
        for name, (window_start, window_end) in recent_windows.items():
            if window_start <= observation_date and next_date <= window_end:
                recent_window_event_counts[name] += 1

    return {
        "eligible_regime_observations": short_events,
        "eligible_long_events": 0,
        "eligible_short_events": short_events,
        "minimum_long_events": 0,
        "minimum_short_events": int(event_filter["minimum_direction_events"]),
        "minimum_events_each_recent_window": int(event_filter["minimum_events_each_recent_window"]),
        "recent_window_event_counts": recent_window_event_counts,
        "signal_field_ready_observations": signal_field_ready,
        "threshold_ready_observations": threshold_ready,
        "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
    }


def python_node_hashes(
    path: Path,
    requested: list[str],
    *,
    qualified: bool,
) -> dict[str, str]:
    if not path.is_file():
        raise CliError(3, "fingerprint_source_missing", "Fingerprint來源檔不存在")
    try:
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source)
    except (OSError, UnicodeDecodeError, SyntaxError) as exc:
        raise CliError(3, "fingerprint_source_invalid", "Fingerprint來源檔無法解析") from exc

    found: dict[str, str] = {}

    def collect(nodes: list[ast.stmt], prefix: tuple[str, ...] = ()) -> None:
        for node in nodes:
            if isinstance(node, ast.ClassDef):
                collect(node.body, (*prefix, node.name))
                continue
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            key = ".".join((*prefix, node.name)) if qualified else node.name
            if key not in requested:
                continue
            segment = ast.get_source_segment(source, node)
            if segment is None:
                raise CliError(
                    3,
                    "fingerprint_component_unavailable",
                    "無法擷取Fingerprint元件",
                    {"path": str(path), "component": key},
                )
            normalized = "\n".join(
                line.rstrip() for line in segment.replace("\r\n", "\n").split("\n")
            ).strip()
            found[key] = hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    collect(tree.body)
    missing = sorted(set(requested) - set(found))
    if missing:
        raise CliError(
            3,
            "fingerprint_component_missing",
            "Fingerprint登錄元件或Golden Test不存在",
            {"path": str(path), "missing": missing},
        )
    return {key: found[key] for key in requested}


def build_engine_fingerprint(engine_id: str) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spec = ENGINE_FINGERPRINT_SPECS.get(engine_id)
    if spec is None:
        raise CliError(
            3,
            "fingerprint_engine_unsupported",
            "Engine尚未登錄Fingerprint契約",
            {"engine_id": engine_id, "supported": sorted(ENGINE_FINGERPRINT_SPECS)},
        )
    implementation_path = Path(__file__).resolve()
    tests_path = implementation_path.parents[1] / "tests" / "test_backtest_cli.py"
    implementation_hashes = python_node_hashes(
        implementation_path,
        list(spec["implementation_components"]),
        qualified=False,
    )
    golden_test_hashes = python_node_hashes(
        tests_path,
        list(spec["golden_tests"]),
        qualified=True,
    )
    fingerprint_payload = {
        "fingerprint_schema_version": FINGERPRINT_SCHEMA_VERSION,
        "engine_id": engine_id,
        "behavior_version": spec["behavior_version"],
        "contract": spec["contract"],
        "implementation_components": implementation_hashes,
        "golden_tests": golden_test_hashes,
    }
    data = {
        **fingerprint_payload,
        "fingerprint": canonical_sha256(fingerprint_payload),
        "implementation_component_count": len(implementation_hashes),
        "golden_test_count": len(golden_test_hashes),
        "full_file_hashes_excluded_from_fingerprint": True,
        "authority_effect": "none",
        "lifecycle_effect": "none",
        "portfolio_decision": False,
        "risk_approved": False,
        "execution_authorized": False,
    }
    evidence = [
        {
            "type": "backtest_implementation_full_file",
            "path": str(implementation_path),
            "sha256": file_hash(implementation_path),
            "included_in_fingerprint": False,
        },
        {
            "type": "backtest_golden_tests_full_file",
            "path": str(tests_path),
            "sha256": file_hash(tests_path),
            "included_in_fingerprint": False,
        },
    ]
    return data, evidence


def load_yaml(path_value: str, label: str) -> tuple[dict[str, Any], Path, str]:
    if yaml is None:
        raise CliError(3, "yaml_unavailable", "YAML 能力不可用")
    path = Path(path_value).resolve()
    if not path.is_file():
        raise CliError(2, "artifact_not_found", f"{label}不存在")
    try:
        value = yaml.safe_load(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CliError(2, "artifact_invalid", f"{label}不是有效 YAML") from exc
    if not isinstance(value, dict):
        raise CliError(2, "artifact_invalid", f"{label}必須是物件")
    return value, path, file_hash(path)


def load_strategy(strategy_id: str, version: str):
    path = LIBRARY / strategy_id / f"{version}.yaml"
    value, path, digest = load_yaml(str(path), "Strategy")
    candidate = value.get("candidate")
    if not isinstance(candidate, dict) or candidate.get("stage") != "idea":
        raise CliError(4, "strategy_invalid", "Strategy 必須是已登錄的 idea")
    return candidate, path, digest


def load_research_hypothesis(path_value: str):
    value, path, digest = load_yaml(path_value, "Research Hypothesis")
    hypothesis_id = value.get("hypothesis_id")
    version = value.get("version")
    engine_id = value.get("engine_id")
    if (
        value.get("research_hypothesis_schema_version") != 1
        or not isinstance(hypothesis_id, str)
        or not hypothesis_id
        or not isinstance(version, str)
        or not version
        or value.get("status") != "frozen"
        or value.get("mode") != "research"
        or engine_id not in RESEARCH_HYPOTHESIS_ENGINES
        or any(
            value.get(field) != "none"
            for field in (
                "signal_effect",
                "paper_effect",
                "risk_effect",
                "broker_effect",
                "live_effect",
            )
        )
    ):
        raise CliError(
            4,
            "research_hypothesis_invalid",
            "Research Hypothesis 必須是已凍結且無交易副作用的研究輸入",
        )
    return value, path, digest, hypothesis_id, version


def load_run_subject(args: argparse.Namespace):
    hypothesis_file = getattr(args, "hypothesis_file", None)
    strategy_id = getattr(args, "strategy", None)
    version = getattr(args, "version", None)
    if bool(hypothesis_file) == bool(strategy_id):
        raise CliError(
            2,
            "run_subject_invalid",
            "Backtest Run 必須且只能指定正式 Strategy 或 Research Hypothesis",
        )
    if hypothesis_file:
        hypothesis, path, digest, hypothesis_id, hypothesis_version = (
            load_research_hypothesis(hypothesis_file)
        )
        if version:
            raise CliError(
                2,
                "run_subject_invalid",
                "Research Hypothesis 不得另外指定 Strategy Version",
            )
        return (
            hypothesis,
            path,
            digest,
            hypothesis_id,
            hypothesis_version,
            "research_hypothesis",
        )
    if not version:
        raise CliError(2, "strategy_version_required", "正式 Strategy 必須指定版本")
    strategy, path, digest = load_strategy(strategy_id, version)
    return strategy, path, digest, strategy_id, version, "formal_strategy"


def strategy_engine_id(candidate: dict[str, Any], strategy_id: str) -> str:
    return str(candidate.get("engine_id") or strategy_id)


def load_regime_spec(candidate: dict[str, Any]):
    reference = candidate.get("regime_spec")
    if reference is None:
        return None, None, None
    if not isinstance(reference, dict):
        raise CliError(4, "regime_spec_invalid", "Strategy 的 Regime Specification 無效")
    relative_path = reference.get("path")
    if not isinstance(relative_path, str) or not relative_path:
        raise CliError(4, "regime_spec_invalid", "Strategy 未指定 Regime Specification 路徑")
    path = (ROOT / relative_path).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError as exc:
        raise CliError(4, "regime_spec_invalid", "Regime Specification 必須位於 Repository 內") from exc
    value, path, digest = load_yaml(str(path), "Regime Specification")
    if (
        value.get("regime_spec_id") != reference.get("id")
        or str(value.get("version")) != str(reference.get("version"))
    ):
        raise CliError(4, "regime_spec_mismatch", "Regime Specification 的 ID 或版本不一致")
    return value, path, digest


def load_product_spec(candidate: dict[str, Any]):
    reference = candidate.get("product_spec")
    if reference is None:
        return None, None, None
    if not isinstance(reference, dict):
        raise CliError(4, "product_spec_invalid", "Strategy 的 Product Specification 無效")
    relative_path = reference.get("path")
    if not isinstance(relative_path, str) or not relative_path:
        raise CliError(4, "product_spec_invalid", "Strategy 未指定 Product Specification 路徑")
    path = (ROOT / relative_path).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError as exc:
        raise CliError(4, "product_spec_invalid", "Product Specification 必須位於 Repository 內") from exc
    if not path.is_file():
        raise CliError(4, "product_spec_unavailable", "找不到 Product Specification")
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise CliError(4, "product_spec_invalid", "Product Specification 不是有效 JSON") from exc
    if not isinstance(value, dict):
        raise CliError(4, "product_spec_invalid", "Product Specification 必須是物件")
    if (
        value.get("product_spec_id") != reference.get("id")
        or str(value.get("version")) != str(reference.get("version"))
    ):
        raise CliError(4, "product_spec_mismatch", "Product Specification 的 ID 或版本不一致")
    return value, path, file_hash(path)


def validate_product_alignment(
    candidate: dict[str, Any],
    product_spec: dict[str, Any] | None,
    data_product: str,
    config: dict[str, Any],
) -> None:
    """拒絕 Strategy、Product Spec、Market Artifact 與點值彼此不一致。"""
    requested_product = data_product.upper()
    market = candidate.get("market")
    if not isinstance(market, dict) or not isinstance(market.get("product"), str):
        raise CliError(4, "strategy_market_invalid", "Strategy 未指定有效市場商品")
    strategy_product = str(market["product"]).upper()
    if strategy_product != requested_product:
        raise CliError(
            4,
            "data_product_mismatch",
            "Market Artifact 商品與 Strategy 聲明不一致",
            {
                "strategy_product": strategy_product,
                "requested_product": requested_product,
            },
        )
    if product_spec is None:
        return
    spec_product = str(product_spec.get("product", "")).upper()
    if spec_product != strategy_product:
        raise CliError(
            4,
            "product_spec_product_mismatch",
            "Product Specification 商品與 Strategy 聲明不一致",
            {
                "strategy_product": strategy_product,
                "product_spec_product": spec_product,
            },
        )
    declared_point_value = product_spec.get("point_value_twd")
    configured_point_value = config.get("point_value_twd")
    if declared_point_value is not None and (
        configured_point_value is None
        or not math.isclose(
            float(configured_point_value),
            float(declared_point_value),
            abs_tol=1e-12,
        )
    ):
        raise CliError(
            4,
            "point_value_mismatch",
            "Config 點值與 Product Specification 不一致",
            {
                "product": strategy_product,
                "product_spec_point_value_twd": declared_point_value,
                "config_point_value_twd": configured_point_value,
            },
        )


def load_readiness_execution_profile(
    plan: dict[str, Any],
    enriched_run: dict[str, Any],
) -> tuple[
    dict[str, Any] | None,
    Path | None,
    str | None,
    dict[str, Any] | None,
    Path | None,
    str | None,
]:
    model = plan.get("execution_instrument_model")
    if model is None:
        return None, None, None, None, None, None
    if not isinstance(model, dict) or not isinstance(model.get("profile"), dict):
        raise CliError(2, "execution_profile_invalid", "Readiness Plan 的 Execution Profile 引用無效")
    reference = model["profile"]
    relative_path = reference.get("path")
    expected_hash = str(reference.get("sha256", "")).lower()
    if not isinstance(relative_path, str) or not SHA256_PATTERN.fullmatch(expected_hash):
        raise CliError(2, "execution_profile_invalid", "Execution Profile 缺少路徑或 SHA-256")
    path = (ROOT / relative_path).resolve()
    try:
        path.relative_to(ROOT)
    except ValueError as exc:
        raise CliError(2, "execution_profile_invalid", "Execution Profile 必須位於 Repository 內") from exc
    profile, path, profile_hash = load_yaml(str(path), "Execution Profile")
    if profile_hash != expected_hash:
        raise CliError(4, "execution_profile_hash_mismatch", "Execution Profile SHA-256 不一致")
    if (
        profile.get("execution_profile_id") != reference.get("id")
        or str(profile.get("version")) != str(reference.get("version"))
        or profile.get("status") != "validated_for_paper_planning"
        or str(profile.get("signal_product", "")).upper()
        != str(enriched_run.get("data_product", "")).upper()
    ):
        raise CliError(4, "execution_profile_mismatch", "Execution Profile 與 Readiness Run 不一致")
    eligible = profile.get("eligible_strategies")
    if not isinstance(eligible, list) or not any(
        isinstance(item, dict)
        and item.get("strategy_id") == enriched_run.get("strategy_id")
        and str(item.get("version")) == str(enriched_run.get("strategy_version"))
        for item in eligible
    ):
        raise CliError(4, "execution_profile_strategy_ineligible", "Execution Profile 未允許此策略版本")
    product_reference = profile.get("execution_product_spec")
    if not isinstance(product_reference, dict):
        raise CliError(4, "execution_product_spec_missing", "Execution Profile 缺少執行商品規格")
    product_spec, product_path, product_hash = load_product_spec(
        {"product_spec": product_reference}
    )
    if product_hash != str(product_reference.get("sha256", "")).lower():
        raise CliError(4, "execution_product_spec_hash_mismatch", "執行商品規格 SHA-256 不一致")
    execution_product = str(profile.get("execution_product", "")).upper()
    profile_point_value = profile.get("accounting", {}).get("point_value_twd")
    if (
        str(product_spec.get("product", "")).upper() != execution_product
        or not isinstance(profile_point_value, (int, float))
        or isinstance(profile_point_value, bool)
        or not math.isclose(
            float(profile_point_value),
            float(product_spec.get("point_value_twd", -1)),
            abs_tol=1e-12,
        )
    ):
        raise CliError(4, "execution_profile_accounting_mismatch", "Execution Profile 商品或點值與 Product Spec 不一致")
    return profile, path, profile_hash, product_spec, product_path, product_hash


def parse_day(value: Any, label: str) -> date:
    try:
        return date.fromisoformat(str(value))
    except ValueError as exc:
        raise CliError(2, "date_invalid", f"{label}必須是 YYYY-MM-DD") from exc


def load_market(product: str, start: date, end: date):
    root = MARKET_ROOT / product.upper()
    if not root.is_dir():
        raise CliError(4, "market_data_missing", "找不到 Market Tool 資料")
    snapshot_order: dict[str, int] = {}
    index_path = root / "latest-index.json"
    if index_path.is_file():
        try:
            index_value = json.loads(index_path.read_text(encoding="utf-8"))
            snapshots = index_value.get("snapshots")
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "market_snapshot_index_invalid", "Market Snapshot Index 無效") from exc
        if not isinstance(snapshots, list):
            raise CliError(4, "market_snapshot_index_invalid", "Market Snapshot Index 缺少順序")
        for index, item in enumerate(snapshots):
            if isinstance(item, dict) and item.get("manifest_path"):
                snapshot_order[
                    str(resolve_relocated_artifact_path(root, item["manifest_path"]))
                ] = index
    manifests: list[tuple[Path, dict[str, Any]]] = []
    for manifest_path in root.glob("*.manifest.json"):
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifests.append((manifest_path, manifest))
    manifests.sort(
        key=lambda item: (
            0 if str(item[0].resolve()) not in snapshot_order else 1,
            snapshot_order.get(str(item[0].resolve()), 0),
            str(item[1].get("fetched_at", "")),
            str(item[0]),
        )
    )
    rows_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    evidence = []
    for manifest_path, manifest in manifests:
        data_path = resolve_relocated_artifact_path(
            manifest_path.parent,
            manifest.get("data_path", ""),
        )
        expected = manifest.get("sha256")
        if not data_path.is_file() or file_hash(data_path) != expected:
            raise CliError(4, "market_data_integrity_failed", "Market Artifact 雜湊驗證失敗")
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": file_hash(manifest_path),
                "data_path": str(data_path),
                "sha256": expected,
            }
        )
        for line in data_path.read_text(encoding="utf-8").splitlines():
            row = json.loads(line)
            row_day = parse_day(row.get("date"), "資料日期")
            key = (
                str(row.get("date")),
                str(row.get("contract_date")),
                str(row.get("trading_session")),
            )
            if start <= row_day <= end:
                rows_by_key[key] = row
    return list(rows_by_key.values()), evidence


def load_bounded_market_snapshot(product: str, start: date, end: date):
    """Load one immutable futures snapshot whose request never crosses the research end."""

    product = product.upper()
    root = MARKET_ROOT / product
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "bounded_market_snapshot_missing", "Bounded Market snapshot is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_snapshot_index_invalid", "Market Snapshot Index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanFuturesDaily"
        or index.get("product") != product
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "market_snapshot_index_invalid", "Market Snapshot identity is invalid")
    bounded: list[dict[str, Any]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "market_snapshot_index_invalid", "Market Snapshot entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "market requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "market requested end")
        if requested_start <= start and requested_end <= end:
            bounded.append(snapshot)
    if not bounded:
        raise CliError(
            4,
            "bounded_market_snapshot_missing",
            "No futures snapshot stays within the requested research window",
        )
    snapshot = bounded[-1]
    manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
    data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
    if not manifest_path.is_file() or not data_path.is_file():
        raise CliError(4, "bounded_market_snapshot_missing", "Bounded Market snapshot files are missing")
    manifest_hash = file_hash(manifest_path)
    data_hash = file_hash(data_path)
    if (
        manifest_hash != snapshot.get("manifest_sha256")
        or data_hash != snapshot.get("data_sha256")
    ):
        raise CliError(4, "market_data_integrity_failed", "Bounded Market snapshot hash check failed")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_manifest_invalid", "Bounded Market manifest is invalid") from exc
    if (
        manifest.get("source") != "finmind"
        or manifest.get("dataset") != "TaiwanFuturesDaily"
        or manifest.get("product") != product
        or manifest.get("immutable") is not True
        or manifest.get("sha256") != data_hash
        or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
    ):
        raise CliError(4, "market_manifest_invalid", "Bounded Market manifest contract is invalid")
    rows_by_key: dict[tuple[str, str, str], dict[str, Any]] = {}
    for line in data_path.read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        row_day = parse_day(row.get("date"), "market data date")
        if start <= row_day <= end:
            rows_by_key[
                (
                    str(row.get("date")),
                    str(row.get("contract_date")),
                    str(row.get("trading_session")),
                )
            ] = row
    if not rows_by_key:
        raise CliError(4, "market_data_missing", "Bounded Market snapshot has no requested observations")
    return list(rows_by_key.values()), [
        {
            "type": "market_manifest",
            "path": str(manifest_path),
            "manifest_sha256": manifest_hash,
            "data_path": str(data_path),
            "sha256": data_hash,
            "bounded_research_snapshot": True,
        }
    ]


def load_official_us_risk_market(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load immutable official US close snapshots under their read-only contract."""

    index_path = OFFICIAL_US_RISK_ROOT / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "official_us_market_missing", "Official US close market data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "official_us_market_index_invalid", "Official US close snapshot index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "official-us-close"
        or index.get("dataset") != "GlobalDailyClose"
        or index.get("product") != "US-RISK"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "official_us_market_index_invalid", "Official US close snapshot identity is invalid")
    expected_manifest = {
        "source": "official-us-close",
        "dataset": "GlobalDailyClose",
        "product": "US-RISK",
        "series": ["SP500", "NASDAQCOM", "VIX"],
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
        "operational_availability_before_taiwan_open": "UNKNOWN",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "official_us_market_index_invalid", "Official US close snapshot entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "official US requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "official US requested end")
        if requested_end < start or requested_start > end:
            continue
        manifest_path = resolve_relocated_artifact_path(
            OFFICIAL_US_RISK_ROOT,
            snapshot.get("manifest_path", ""),
        )
        data_path = resolve_relocated_artifact_path(
            OFFICIAL_US_RISK_ROOT,
            snapshot.get("data_path", ""),
        )
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "official_us_market_missing", "Official US close snapshot files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if (
            manifest_hash != snapshot.get("manifest_sha256")
            or data_hash != snapshot.get("data_sha256")
        ):
            raise CliError(4, "official_us_market_integrity_failed", "Official US close snapshot hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "official_us_market_manifest_invalid", "Official US close manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(
                OFFICIAL_US_RISK_ROOT,
                manifest.get("data_path", ""),
            )
            != data_path
        ):
            raise CliError(4, "official_us_market_manifest_invalid", "Official US close manifest safety contract is invalid")
        evidence.append(
            {
                "type": "official_us_market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
            }
        )
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "official US data date")
                values = [float(row[field]) for field in ("sp500_close", "nasdaq_close", "vix_close")]
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "official_us_market_data_invalid", "Official US close row is invalid") from exc
            if row.get("observation_status") != "complete" or any(value <= 0 for value in values):
                raise CliError(4, "official_us_market_data_invalid", "Official US close row is incomplete")
            if start <= row_day <= end:
                selected[str(row["date"])] = row
    if not selected:
        raise CliError(4, "official_us_market_missing", "No official US close observations cover the requested period")
    return [selected[key] for key in sorted(selected)], evidence


def load_institutional_derivatives_market(
    start: date,
    end: date,
    *,
    product: str = "TX-INSTITUTIONAL",
    investor: str = "foreign",
    root: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load immutable TX/TXO participant positioning under a read-only contract."""

    source_root = root or INSTITUTIONAL_DERIVATIVES_ROOT
    index_path = source_root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "institutional_market_missing", "Institutional derivatives positioning is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "institutional_market_index_invalid", "Institutional snapshot index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "InstitutionalDerivatives"
        or index.get("product") != product
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "institutional_market_index_invalid", "Institutional snapshot identity is invalid")
    expected_manifest = {
        "source": "finmind",
        "dataset": "InstitutionalDerivatives",
        "product": product,
        "investor": investor,
        "markets": ["futures", "options"],
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[tuple[str, str, str], dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "institutional_market_index_invalid", "Institutional snapshot entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "institutional requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "institutional requested end")
        if requested_end < start or requested_start > end:
            continue
        manifest_path = resolve_relocated_artifact_path(
            source_root,
            snapshot.get("manifest_path", ""),
        )
        data_path = resolve_relocated_artifact_path(
            source_root,
            snapshot.get("data_path", ""),
        )
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "institutional_market_missing", "Institutional snapshot files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if (
            manifest_hash != snapshot.get("manifest_sha256")
            or data_hash != snapshot.get("data_sha256")
        ):
            raise CliError(4, "institutional_market_integrity_failed", "Institutional snapshot hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "institutional_market_manifest_invalid", "Institutional manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(
                source_root,
                manifest.get("data_path", ""),
            )
            != data_path
        ):
            raise CliError(4, "institutional_market_manifest_invalid", "Institutional manifest safety contract is invalid")
        evidence.append(
            {
                "type": "institutional_market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
            }
        )
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "institutional data date")
                values = [
                    int(row[field])
                    for field in (
                        "long_deal_volume",
                        "short_deal_volume",
                        "long_open_interest",
                        "short_open_interest",
                    )
                ]
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "institutional_market_data_invalid", "Institutional row is invalid") from exc
            market = str(row.get("market", ""))
            option_type = row.get("option_type")
            identity_valid = (
                (market == "futures" and row.get("product") == "TX" and option_type is None)
                or (
                    market == "options"
                    and row.get("product") == "TXO"
                    and option_type in {"call", "put"}
                )
            )
            if (
                row.get("investor") != investor
                or row.get("observation_status") != "complete"
                or not identity_valid
                or any(value < 0 for value in values)
            ):
                raise CliError(4, "institutional_market_data_invalid", "Institutional row violates the data contract")
            if start <= row_day <= end:
                selected[(str(row["date"]), market, str(option_type))] = row
    if not selected:
        raise CliError(4, "institutional_market_missing", "No institutional observations cover the requested period")
    identities_by_date: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for day_text, market, option_type in selected:
        identities_by_date[day_text].add((market, option_type))
    required_identities = {
        ("futures", "None"),
        ("options", "call"),
        ("options", "put"),
    }
    if any(identities != required_identities for identities in identities_by_date.values()):
        raise CliError(4, "institutional_market_incomplete", "Institutional date is missing a directional identity")
    return [selected[key] for key in sorted(selected)], evidence


def load_dealer_hedging_derivatives_market(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    return load_institutional_derivatives_market(
        start,
        end,
        product="TX-DEALER-HEDGING",
        investor="dealer",
        root=DEALER_HEDGING_DERIVATIVES_ROOT,
    )


def load_large_trader_open_interest_market(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load immutable TAIFEX TX/TXO large-trader observations."""

    index_path = LARGE_TRADER_OPEN_INTEREST_ROOT / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "large_trader_market_missing", "TAIFEX large-trader data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "large_trader_market_index_invalid", "Large-trader snapshot index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "taifex"
        or index.get("dataset") != "LargeTraderOpenInterest"
        or index.get("product") != "TX-LARGE-TRADER"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "large_trader_market_index_invalid", "Large-trader snapshot identity is invalid")
    expected_manifest = {
        "source": "taifex",
        "dataset": "LargeTraderOpenInterest",
        "product": "TX-LARGE-TRADER",
        "markets": ["futures", "options"],
        "contract_scope": "all_contracts",
        "trader_scopes": ["all_large_traders", "specific_legal_entities"],
        "decision_usable_from": "next_trading_day_only",
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    bounded_snapshots: list[dict[str, Any]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "large_trader_market_index_invalid", "Large-trader snapshot entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "large-trader requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "large-trader requested end")
        if requested_start <= start and requested_end <= end:
            bounded_snapshots.append(snapshot)
    if not bounded_snapshots:
        raise CliError(
            4,
            "large_trader_bounded_snapshot_missing",
            "No sealed large-trader snapshot stays within the requested research window",
        )
    selected: dict[tuple[str, str, str, str], dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for snapshot in [bounded_snapshots[-1]]:
        requested_start = parse_day(snapshot.get("requested_start"), "large-trader requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "large-trader requested end")
        manifest_path = resolve_relocated_artifact_path(
            LARGE_TRADER_OPEN_INTEREST_ROOT,
            snapshot.get("manifest_path", ""),
        )
        data_path = resolve_relocated_artifact_path(
            LARGE_TRADER_OPEN_INTEREST_ROOT,
            snapshot.get("data_path", ""),
        )
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "large_trader_market_missing", "Large-trader snapshot files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if (
            manifest_hash != snapshot.get("manifest_sha256")
            or data_hash != snapshot.get("data_sha256")
        ):
            raise CliError(4, "large_trader_market_integrity_failed", "Large-trader snapshot hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "large_trader_market_manifest_invalid", "Large-trader manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(
                LARGE_TRADER_OPEN_INTEREST_ROOT,
                manifest.get("data_path", ""),
            )
            != data_path
        ):
            raise CliError(4, "large_trader_market_manifest_invalid", "Large-trader manifest safety contract is invalid")
        evidence.append(
            {
                "type": "large_trader_market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
            }
        )
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "large-trader data date")
                values = [
                    int(row[field])
                    for field in (
                        "top5_long_open_interest",
                        "top5_short_open_interest",
                        "top10_long_open_interest",
                        "top10_short_open_interest",
                        "market_open_interest",
                    )
                ]
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "large_trader_market_data_invalid", "Large-trader row is invalid") from exc
            market = str(row.get("market", ""))
            option_type = row.get("option_type")
            trader_scope = str(row.get("trader_scope", ""))
            identity_valid = (
                (market == "futures" and row.get("product") == "TX" and option_type is None)
                or (
                    market == "options"
                    and row.get("product") == "TXO"
                    and option_type in {"call", "put"}
                )
            )
            if (
                trader_scope not in {"all_large_traders", "specific_legal_entities"}
                or row.get("contract_scope") != "all_contracts"
                or row.get("observation_status") != "complete"
                or not identity_valid
                or any(value < 0 for value in values)
                or values[-1] <= 0
            ):
                raise CliError(4, "large_trader_market_data_invalid", "Large-trader row violates the data contract")
            if start <= row_day <= end:
                selected[
                    (str(row["date"]), market, str(option_type), trader_scope)
                ] = row
    if not selected:
        raise CliError(4, "large_trader_market_missing", "No large-trader observations cover the requested period")
    identities_by_date: dict[str, set[tuple[str, str, str]]] = defaultdict(set)
    for day_text, market, option_type, trader_scope in selected:
        identities_by_date[day_text].add((market, option_type, trader_scope))
    required_identities = {
        (market, option_type, trader_scope)
        for market, option_type in (
            ("futures", "None"),
            ("options", "call"),
            ("options", "put"),
        )
        for trader_scope in ("all_large_traders", "specific_legal_entities")
    }
    if any(identities != required_identities for identities in identities_by_date.values()):
        raise CliError(4, "large_trader_market_incomplete", "Large-trader date is missing a required identity")
    return [selected[key] for key in sorted(selected)], evidence


def load_txo_put_call_market(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load one bounded immutable official TAIFEX TXO Put/Call snapshot."""

    index_path = TXO_PUT_CALL_ROOT / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "txo_put_call_market_missing", "TAIFEX TXO Put/Call data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "txo_put_call_market_index_invalid", "TXO Put/Call snapshot index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "taifex"
        or index.get("dataset") != "PutCallRatio"
        or index.get("product") != "TXO-PUT-CALL"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "txo_put_call_market_index_invalid", "TXO Put/Call snapshot identity is invalid")
    bounded = [
        snapshot
        for snapshot in snapshots
        if isinstance(snapshot, dict)
        and parse_day(snapshot.get("requested_start"), "TXO Put/Call requested start") <= start
        and parse_day(snapshot.get("requested_end"), "TXO Put/Call requested end") <= end
    ]
    if not bounded:
        raise CliError(
            4,
            "txo_put_call_bounded_snapshot_missing",
            "No sealed TXO Put/Call snapshot stays within the requested research window",
        )
    snapshot = bounded[-1]
    manifest_path = resolve_relocated_artifact_path(
        TXO_PUT_CALL_ROOT,
        snapshot.get("manifest_path", ""),
    )
    data_path = resolve_relocated_artifact_path(
        TXO_PUT_CALL_ROOT,
        snapshot.get("data_path", ""),
    )
    if not manifest_path.is_file() or not data_path.is_file():
        raise CliError(4, "txo_put_call_market_missing", "TXO Put/Call snapshot files are missing")
    manifest_hash = file_hash(manifest_path)
    data_hash = file_hash(data_path)
    if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
        raise CliError(4, "txo_put_call_market_integrity_failed", "TXO Put/Call snapshot hash check failed")
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "txo_put_call_market_manifest_invalid", "TXO Put/Call manifest is invalid") from exc
    expected_manifest = {
        "source": "taifex",
        "dataset": "PutCallRatio",
        "product": "TXO-PUT-CALL",
        "market": "options",
        "contract_scope": "monthly_and_weekly_combined",
        "ratio_definition": "put_total_divided_by_call_total",
        "publication_at": None,
        "publication_time_status": "UNKNOWN",
        "exploratory_next_trading_day_assumption": True,
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    if (
        any(manifest.get(field) != value for field, value in expected_manifest.items())
        or manifest.get("sha256") != data_hash
        or resolve_relocated_artifact_path(
            TXO_PUT_CALL_ROOT,
            manifest.get("data_path", ""),
        )
        != data_path
    ):
        raise CliError(4, "txo_put_call_market_manifest_invalid", "TXO Put/Call manifest safety contract is invalid")
    selected: dict[str, dict[str, Any]] = {}
    for line in data_path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
            row_day = parse_day(row.get("date"), "TXO Put/Call data date")
            put_volume = int(row["put_volume"])
            call_volume = int(row["call_volume"])
            put_oi = int(row["put_open_interest"])
            call_oi = int(row["call_open_interest"])
            volume_ratio = float(row["put_call_volume_ratio"])
            oi_ratio = float(row["put_call_open_interest_ratio"])
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
            raise CliError(4, "txo_put_call_market_data_invalid", "TXO Put/Call row is invalid") from exc
        if (
            row.get("product") != "TXO"
            or row.get("contract_scope") != "monthly_and_weekly_combined"
            or row.get("publication_at") is not None
            or row.get("publication_time_status") != "UNKNOWN"
            or row.get("qualification_eligible") is not False
            or row.get("observation_status") != "complete"
            or min(put_volume, call_volume, put_oi, call_oi) < 0
            or call_volume == 0
            or call_oi == 0
            or not math.isclose(volume_ratio, put_volume / call_volume, abs_tol=1e-12)
            or not math.isclose(oi_ratio, put_oi / call_oi, abs_tol=1e-12)
        ):
            raise CliError(4, "txo_put_call_market_data_invalid", "TXO Put/Call row violates the data contract")
        if start <= row_day <= end:
            day_text = row_day.isoformat()
            existing = selected.get(day_text)
            if existing is not None and existing != row:
                raise CliError(4, "txo_put_call_market_conflict", "TXO Put/Call rows conflict for one date")
            selected[day_text] = row
    if not selected:
        raise CliError(4, "txo_put_call_market_missing", "No TXO Put/Call observations cover the requested period")
    return [selected[key] for key in sorted(selected)], [
        {
            "type": "txo_put_call_market_manifest",
            "path": str(manifest_path),
            "manifest_sha256": manifest_hash,
            "data_path": str(data_path),
            "sha256": data_hash,
        }
    ]


def select_bounded_snapshot_ranges(
    normalized: list[tuple[date, date, dict[str, Any]]],
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> list[tuple[date, date, dict[str, Any]]]:
    """Choose complete required-date coverage while ignoring nested probe snapshots."""

    full = [item for item in normalized if item[0] <= start and item[1] >= end]
    if full:
        return [full[-1]]
    latest_by_range: dict[tuple[date, date], dict[str, Any]] = {}
    for range_start, range_end, snapshot in normalized:
        if range_start <= end and range_end >= start:
            latest_by_range[(range_start, range_end)] = snapshot
    available = [
        (range_start, range_end, snapshot)
        for (range_start, range_end), snapshot in latest_by_range.items()
    ]
    selected: list[tuple[date, date, dict[str, Any]]] = []
    required = sorted(
        value for value in (required_dates or set()) if start <= value <= end
    )
    cursor = required[0] if required else start
    while cursor <= end:
        candidates = [
            item
            for item in available
            if item[0] <= cursor <= item[1]
        ]
        if not candidates:
            return []
        chosen = max(candidates, key=lambda item: (item[1], item[0]))
        selected.append(chosen)
        if required:
            remaining = [value for value in required if value > chosen[1]]
            if not remaining:
                break
            cursor = remaining[0]
        else:
            cursor = chosen[1] + timedelta(days=1)
    return selected


def load_twse_market_breadth(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load one bounded immutable official TWSE stock-breadth snapshot."""

    root = TWSE_MARKET_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "twse_breadth_market_missing", "TWSE market-breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "twse_breadth_index_invalid", "TWSE breadth snapshot index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "twse"
        or index.get("dataset") != "MarketBreadth"
        or index.get("product") != "TWSE-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "twse_breadth_index_invalid", "TWSE breadth snapshot identity is invalid")
    normalized_snapshots: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "twse_breadth_index_invalid", "TWSE breadth snapshot entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "TWSE breadth requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "TWSE breadth requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized_snapshots.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized_snapshots,
        start,
        end,
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "twse_breadth_bounded_snapshot_missing",
            "Sealed TWSE breadth chunks do not cover the complete research window",
        )
    expected_manifest = {
        "source": "twse",
        "dataset": "MarketBreadth",
        "product": "TWSE-BREADTH",
        "breadth_scope": "stocks",
        "decision_usable_from": "next_trading_day_only",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "twse_breadth_market_missing", "TWSE breadth snapshot files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "twse_breadth_integrity_failed", "TWSE breadth snapshot hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "twse_breadth_manifest_invalid", "TWSE breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "twse_breadth_manifest_invalid", "TWSE breadth manifest safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "TWSE breadth date")
                advances = int(row["advances"])
                declines = int(row["declines"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "twse_breadth_data_invalid", "TWSE breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TWSE"
                or row.get("scope") != "stocks"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or advances < 0
                or declines < 0
                or advances + declines <= 0
            ):
                raise CliError(4, "twse_breadth_data_invalid", "TWSE breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "twse_breadth_data_duplicate", "TWSE breadth contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "twse_breadth_market_missing", "TWSE breadth has no requested observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_four_digit_breadth(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable FinMind mixed-market four-digit breadth."""

    root = TAIWAN_FOUR_DIGIT_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "four_digit_breadth_market_missing", "Four-digit breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "four_digit_breadth_index_invalid", "Four-digit breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceBreadth"
        or index.get("product") != "TAIWAN-FOUR-DIGIT-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "four_digit_breadth_index_invalid", "Four-digit breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "four_digit_breadth_index_invalid", "Four-digit breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "breadth requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "breadth requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(
            4,
            "four_digit_breadth_bounded_snapshot_missing",
            "Sealed four-digit breadth snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockPriceBreadth",
        "product": "TAIWAN-FOUR-DIGIT-BREADTH",
        "breadth_scope": "numeric_four_digit_equity_like",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "four_digit_breadth_market_missing", "Four-digit breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "four_digit_breadth_integrity_failed", "Four-digit breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "four_digit_breadth_manifest_invalid", "Four-digit breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "four_digit_breadth_manifest_invalid", "Four-digit breadth safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "four-digit breadth date")
                advances = int(row["advances"])
                declines = int(row["declines"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "four_digit_breadth_data_invalid", "Four-digit breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_equity_like"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or advances < 0
                or declines < 0
                or advances + declines <= 0
            ):
                raise CliError(4, "four_digit_breadth_data_invalid", "Four-digit breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "four_digit_breadth_data_duplicate", "Four-digit breadth contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "four_digit_breadth_market_missing", "Four-digit breadth has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_foreign_buy_breadth(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable FinMind foreign-investor breadth."""

    root = TAIWAN_FOREIGN_BUY_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "foreign_buy_breadth_market_missing", "Foreign breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "foreign_buy_breadth_index_invalid", "Foreign breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockInstitutionalInvestorsBuySellBreadth"
        or index.get("product") != "TAIWAN-FOREIGN-BUY-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "foreign_buy_breadth_index_invalid", "Foreign breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "foreign_buy_breadth_index_invalid", "Foreign breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "foreign breadth requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "foreign breadth requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(
            4,
            "foreign_buy_breadth_bounded_snapshot_missing",
            "Sealed foreign breadth snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockInstitutionalInvestorsBuySellBreadth",
        "product": "TAIWAN-FOREIGN-BUY-BREADTH",
        "provider_dataset": "TaiwanStockInstitutionalInvestorsBuySell",
        "breadth_scope": "numeric_four_digit_foreign_investor_flow",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "investor_name": "Foreign_Investor",
        "excluded_investor_names": [
            "Foreign_Dealer_Self",
            "Investment_Trust",
            "Dealer_self",
            "Dealer_Hedging",
        ],
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "provider_revision_risk": "historical_current_snapshot",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "foreign_buy_breadth_market_missing", "Foreign breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "foreign_buy_breadth_integrity_failed", "Foreign breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "foreign_buy_breadth_manifest_invalid", "Foreign breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "foreign_buy_breadth_manifest_invalid", "Foreign breadth safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "foreign breadth date")
                advances = int(row["advances"])
                declines = int(row["declines"])
                unchanged = int(row["unchanged"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "foreign_buy_breadth_data_invalid", "Foreign breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_foreign_investor_flow"
                or row.get("investor_name") != "Foreign_Investor"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or advances < 0
                or declines < 0
                or unchanged < 0
                or advances + declines <= 0
            ):
                raise CliError(4, "foreign_buy_breadth_data_invalid", "Foreign breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "foreign_buy_breadth_data_duplicate", "Foreign breadth contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "foreign_buy_breadth_market_missing", "Foreign breadth has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_foreign_trust_agreement_breadth(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable foreign-and-trust agreement breadth."""

    root = TAIWAN_FOREIGN_TRUST_AGREEMENT_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "agreement_breadth_market_missing", "Agreement breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "agreement_breadth_index_invalid", "Agreement breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockInstitutionalAgreementBreadth"
        or index.get("product") != "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "agreement_breadth_index_invalid", "Agreement breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "agreement_breadth_index_invalid", "Agreement breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "agreement requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "agreement requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(4, "agreement_breadth_bounded_snapshot_missing", "Sealed agreement snapshots do not cover the research window")
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockInstitutionalAgreementBreadth",
        "product": "TAIWAN-FOREIGN-TRUST-AGREEMENT-BREADTH",
        "provider_dataset": "TaiwanStockInstitutionalInvestorsBuySell",
        "breadth_scope": "numeric_four_digit_foreign_trust_agreement_flow",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "investor_names": ["Foreign_Investor", "Investment_Trust"],
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "provider_revision_risk": "historical_current_snapshot",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "agreement_breadth_market_missing", "Agreement breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "agreement_breadth_integrity_failed", "Agreement breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "agreement_breadth_manifest_invalid", "Agreement breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "agreement_breadth_manifest_invalid", "Agreement breadth safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "agreement breadth date")
                advances = int(row["advances"])
                declines = int(row["declines"])
                unchanged = int(row["unchanged"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "agreement_breadth_data_invalid", "Agreement breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_foreign_trust_agreement_flow"
                or row.get("investor_names") != ["Foreign_Investor", "Investment_Trust"]
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or advances < 0
                or declines < 0
                or unchanged < 0
                or advances + declines <= 0
            ):
                raise CliError(4, "agreement_breadth_data_invalid", "Agreement breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "agreement_breadth_data_duplicate", "Agreement breadth contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "agreement_breadth_market_missing", "Agreement breadth has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_foreign_trust_agreement_close_value(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable foreign-and-trust agreement close values."""

    root = TAIWAN_FOREIGN_TRUST_AGREEMENT_CLOSE_VALUE_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "agreement_close_value_market_missing", "Agreement close-value data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "agreement_close_value_index_invalid", "Agreement close-value index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockInstitutionalAgreementCloseValue"
        or index.get("product") != "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "agreement_close_value_index_invalid", "Agreement close-value identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "agreement_close_value_index_invalid", "Agreement close-value entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "agreement close-value requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "agreement close-value requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(4, "agreement_close_value_bounded_snapshot_missing", "Sealed agreement close-value snapshots do not cover the research window")
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockInstitutionalAgreementCloseValue",
        "product": "TAIWAN-FOREIGN-TRUST-AGREEMENT-CLOSE-VALUE",
        "provider_datasets": [
            "TaiwanStockInstitutionalInvestorsBuySell",
            "TaiwanStockPrice",
        ],
        "signal_scope": "numeric_four_digit_foreign_trust_agreement_close_value",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "investor_names": ["Foreign_Investor", "Investment_Trust"],
        "institutional_unit": "shares",
        "valuation_price": "same_day_close",
        "interpretation": "closing_price_equivalent_not_execution_money",
        "missing_close_for_agreed_stock": "reject_whole_day",
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "provider_revision_risk": "historical_current_snapshot",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "agreement_close_value_market_missing", "Agreement close-value files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "agreement_close_value_integrity_failed", "Agreement close-value hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "agreement_close_value_manifest_invalid", "Agreement close-value manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "agreement_close_value_manifest_invalid", "Agreement close-value safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "agreement close-value date")
                joint_buy = float(row["joint_buy_close_value_twd"])
                joint_sell = float(row["joint_sell_close_value_twd"])
                signed_value = float(row["signed_close_value_twd"])
                agreed_count = int(row["agreed_stock_count"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "agreement_close_value_data_invalid", "Agreement close-value row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_foreign_trust_agreement_close_value"
                or row.get("investor_names") != ["Foreign_Investor", "Investment_Trust"]
                or row.get("valuation_price") != "same_day_close"
                or row.get("interpretation") != "closing_price_equivalent_not_execution_money"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or not all(math.isfinite(value) for value in (joint_buy, joint_sell, signed_value))
                or joint_buy < 0
                or joint_sell < 0
                or agreed_count <= 0
                or not math.isclose(signed_value, joint_buy - joint_sell, rel_tol=1e-12, abs_tol=0.01)
            ):
                raise CliError(4, "agreement_close_value_data_invalid", "Agreement close-value row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "agreement_close_value_data_duplicate", "Agreement close-value contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "agreement_close_value_market_missing", "Agreement close-value has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_total_margin_purchase_money(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable total-market margin-purchase money observations."""

    root = TAIWAN_TOTAL_MARGIN_PURCHASE_MONEY_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "total_margin_market_missing", "Total-margin money data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "total_margin_index_invalid", "Total-margin index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockTotalMarginPurchaseShortSale"
        or index.get("product") != "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "total_margin_index_invalid", "Total-margin identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "total_margin_index_invalid", "Total-margin entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "total-margin requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "total-margin requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(
            4,
            "total_margin_bounded_snapshot_missing",
            "Sealed total-margin snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockTotalMarginPurchaseShortSale",
        "product": "TAIWAN-TOTAL-MARGIN-PURCHASE-MONEY",
        "provider_datasets": ["TaiwanStockTotalMarginPurchaseShortSale"],
        "signal_scope": "total_margin_purchase_money",
        "market_scope": "taiwan_total_market_provider_aggregate",
        "provider_name": "MarginPurchaseMoney",
        "amount_unit": "provider_reported_twd",
        "accounting_identity": "TodayBalance == YesBalance + buy - sell - Return",
        "accounting_identity_tolerance_twd": 2000,
        "invalid_yesterday_balance": "reject_whole_day",
        "decision_usable_from": "next_trading_day_only",
        "provider_revision_risk": "historical_current_snapshot",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "total_margin_market_missing", "Total-margin files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "total_margin_integrity_failed", "Total-margin hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "total_margin_manifest_invalid", "Total-margin manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "total_margin_manifest_invalid", "Total-margin safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "total-margin date")
                today = int(row["today_balance_twd"])
                yesterday = int(row["yesterday_balance_twd"])
                buy = int(row["buy_twd"])
                sell = int(row["sell_twd"])
                cash_repayment = int(row["cash_repayment_twd"])
                accounting_difference = int(row["accounting_difference_twd"])
                growth = float(row["daily_margin_growth"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "total_margin_data_invalid", "Total-margin row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            expected_growth = (today - yesterday) / yesterday if yesterday > 0 else math.nan
            expected_today = yesterday + buy - sell - cash_repayment
            if (
                row.get("market") != "TAIWAN_TOTAL"
                or row.get("scope") != "total_margin_purchase_money"
                or row.get("name") != "MarginPurchaseMoney"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or min(today, yesterday, buy, sell, cash_repayment) < 0
                or yesterday <= 0
                or accounting_difference != today - expected_today
                or abs(accounting_difference) > 2000
                or not math.isfinite(growth)
                or not math.isclose(growth, expected_growth, rel_tol=1e-12, abs_tol=1e-15)
            ):
                raise CliError(4, "total_margin_data_invalid", "Total-margin row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "total_margin_data_duplicate", "Total-margin data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "total_margin_market_missing", "Total-margin data has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_foreign_trust_disagreement_breadth(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable foreign-and-trust disagreement breadth."""

    root = TAIWAN_FOREIGN_TRUST_DISAGREEMENT_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "disagreement_breadth_market_missing", "Disagreement breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "disagreement_breadth_index_invalid", "Disagreement breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockInstitutionalDisagreementBreadth"
        or index.get("product") != "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "disagreement_breadth_index_invalid", "Disagreement breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "disagreement_breadth_index_invalid", "Disagreement breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "disagreement requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "disagreement requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(
            4,
            "disagreement_breadth_bounded_snapshot_missing",
            "Sealed disagreement snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockInstitutionalDisagreementBreadth",
        "product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
        "provider_dataset": "TaiwanStockInstitutionalInvestorsBuySell",
        "breadth_scope": "numeric_four_digit_foreign_trust_disagreement_flow",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "investor_names": ["Foreign_Investor", "Investment_Trust"],
        "eligible_stock": "both_investors_nonzero_daily_net",
        "disagreement_state": "disagreement_stocks_greater_than_agreement_stocks",
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "provider_revision_risk": "historical_current_snapshot",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "disagreement_breadth_market_missing", "Disagreement breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "disagreement_breadth_integrity_failed", "Disagreement breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "disagreement_breadth_manifest_invalid", "Disagreement breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(
                4,
                "disagreement_breadth_manifest_invalid",
                "Disagreement breadth safety contract is invalid",
            )
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "disagreement breadth date")
                agreement_stocks = int(row["agreement_stocks"])
                disagreement_stocks = int(row["disagreement_stocks"])
                eligible_stocks = int(row["eligible_stocks"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "disagreement_breadth_data_invalid", "Disagreement breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_foreign_trust_disagreement_flow"
                or row.get("investor_names") != ["Foreign_Investor", "Investment_Trust"]
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or agreement_stocks < 0
                or disagreement_stocks < 0
                or eligible_stocks <= 0
                or eligible_stocks != agreement_stocks + disagreement_stocks
                or row.get("disagreement_state") is not (disagreement_stocks > agreement_stocks)
            ):
                raise CliError(
                    4,
                    "disagreement_breadth_data_invalid",
                    "Disagreement breadth row violates its contract",
                )
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "disagreement_breadth_data_duplicate", "Disagreement breadth contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "disagreement_breadth_market_missing", "Disagreement breadth has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_large_holder_share(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable weekly large-holder-share observations."""

    root = TAIWAN_LARGE_HOLDER_SHARE_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(
            4,
            "large_holder_market_missing",
            "Large-holder-share market data is unavailable",
        )
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(
            4,
            "large_holder_index_invalid",
            "Large-holder-share snapshot index is invalid",
        ) from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockHoldingSharesPerLargeHolderShare"
        or index.get("product") != "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "large_holder_index_invalid", "Large-holder-share identity is invalid")
    selected_snapshots: list[tuple[date, dict[str, Any]]] = []
    selected_snapshot_dates: set[date] = set()
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "large_holder_index_invalid", "Large-holder-share entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "large-holder requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "large-holder requested end")
        if requested_start != requested_end:
            raise CliError(
                4,
                "large_holder_index_invalid",
                "Large-holder-share snapshots must contain one completed report date",
            )
        if not start <= requested_start <= end:
            continue
        if requested_start in selected_snapshot_dates:
            raise CliError(4, "large_holder_snapshot_duplicate", "Large-holder report date is duplicated")
        selected_snapshot_dates.add(requested_start)
        selected_snapshots.append((requested_start, snapshot))
    if not selected_snapshots:
        raise CliError(
            4,
            "large_holder_bounded_snapshot_missing",
            "Sealed large-holder-share chunks do not contain a report in the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockHoldingSharesPerLargeHolderShare",
        "product": "TAIWAN-FOUR-DIGIT-LARGE-HOLDER-SHARE",
        "signal_scope": "numeric_four_digit_large_holder_share",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "provider_dataset": "TaiwanStockHoldingSharesPer",
        "large_holder_threshold_shares": 400000,
        "included_category_rule": "normalized_lower_bound_greater_than_400000",
        "minimum_eligible_security_count": 100,
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "after_two_calendar_days_then_next_complete_tx_observation",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[tuple[str, str], dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for requested_day, snapshot in sorted(selected_snapshots, key=lambda item: item[0]):
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "large_holder_market_missing", "Large-holder-share files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "large_holder_integrity_failed", "Large-holder-share hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "large_holder_manifest_invalid", "Large-holder manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("requested_start") != requested_day.isoformat()
            or manifest.get("requested_end") != requested_day.isoformat()
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "large_holder_manifest_invalid", "Large-holder safety contract is invalid")
        raw_lines = data_path.read_text(encoding="utf-8").splitlines()
        if manifest.get("record_count") != len(raw_lines):
            raise CliError(4, "large_holder_manifest_invalid", "Large-holder row count is invalid")
        for line in raw_lines:
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "large-holder date")
                stock_id = str(row["stock_id"])
                large_holder_percent = float(row["large_holder_percent"])
                adjustment_percent = float(row["distribution_adjustment_percent"])
                category_count = int(row["holding_category_count"])
                threshold_shares = int(row["large_holder_threshold_shares"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "large_holder_data_invalid", "Large-holder row is invalid") from exc
            if (
                row_day != requested_day
                or re.fullmatch(r"[1-9][0-9]{3}", stock_id) is None
                or row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_large_holder_share"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from")
                != "after_two_calendar_days_then_next_complete_tx_observation"
                or threshold_shares != 400000
                or category_count < 1
                or not math.isfinite(large_holder_percent)
                or not 0.0 <= large_holder_percent <= 100.0
                or not math.isfinite(adjustment_percent)
            ):
                raise CliError(4, "large_holder_data_invalid", "Large-holder row violates its contract")
            key = (row_day.isoformat(), stock_id)
            if key in selected:
                raise CliError(4, "large_holder_data_duplicate", "Large-holder stock/date is duplicated")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "large_holder_market_missing", "Large-holder data has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_sbl_short_pressure(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable numeric-four-digit SBL short-pressure observations."""

    root = TAIWAN_SBL_SHORT_PRESSURE_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "sbl_short_pressure_market_missing", "SBL short-pressure data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "sbl_short_pressure_index_invalid", "SBL short-pressure index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanDailyShortSaleBalances"
        or index.get("product") != "TAIWAN-SBL-SHORT-PRESSURE"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "sbl_short_pressure_index_invalid", "SBL short-pressure identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "sbl_short_pressure_index_invalid", "SBL short-pressure entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "SBL requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "SBL requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(
            4,
            "sbl_short_pressure_bounded_snapshot_missing",
            "Sealed SBL short-pressure snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanDailyShortSaleBalances",
        "product": "TAIWAN-SBL-SHORT-PRESSURE",
        "provider_datasets": ["TaiwanDailyShortSaleBalances"],
        "signal_scope": "numeric_four_digit_sbl_short_pressure",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "included_field_prefix": "SBLShortSales",
        "margin_short_fields_used": False,
        "previous_balance_used": False,
        "minimum_eligible_security_count": 100,
        "signal_measure": "sum(net_sbl_flow_shares) / sum(sbl_current_balance_shares)",
        "zero_current_balance_day_policy": "preserve_diagnostic_no_signal",
        "snapshot_partitioning": "calendar_month_resumable",
        "decision_usable_from": "next_trading_day_only",
        "provider_update_time": "weekdays approximately 21:00 Asia/Taipei",
        "provider_revision_risk": "historical_current_snapshot",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "sbl_short_pressure_market_missing", "SBL short-pressure files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "sbl_short_pressure_integrity_failed", "SBL short-pressure hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "sbl_short_pressure_manifest_invalid", "SBL short-pressure manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "sbl_short_pressure_manifest_invalid", "SBL short-pressure safety contract is invalid")
        data_lines = data_path.read_text(encoding="utf-8").splitlines()
        if (
            manifest.get("empty_requested_window") != (len(data_lines) == 0)
            or manifest.get("record_count") != len(data_lines)
        ):
            raise CliError(4, "sbl_short_pressure_manifest_invalid", "SBL short-pressure row count contract is invalid")
        for line in data_lines:
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "SBL short-pressure date")
                eligible_count = int(row["eligible_security_count"])
                sales = int(row["sbl_short_sales_shares"])
                returns = int(row["sbl_returns_shares"])
                adjustments = int(row["sbl_adjustments_shares"])
                inventory_change = int(row["sbl_inventory_change_shares"])
                current_balance = int(row["sbl_current_balance_shares"])
                net_flow = int(row["net_sbl_flow_shares"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "sbl_short_pressure_data_invalid", "SBL short-pressure row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            expected_net_flow = sales - returns + adjustments + inventory_change
            if row.get("observation_status") == "unavailable_zero_balance":
                if (
                    row.get("market") != "TAIWAN_MIXED"
                    or row.get("scope") != "numeric_four_digit_sbl_short_pressure"
                    or row.get("decision_usable_from") != "not_usable"
                    or eligible_count < 100
                    or min(sales, returns, current_balance) < 0
                    or current_balance != 0
                    or net_flow != expected_net_flow
                    or row.get("sbl_short_pressure_ratio") is not None
                ):
                    raise CliError(4, "sbl_short_pressure_data_invalid", "Unavailable SBL row violates its contract")
                continue
            try:
                pressure = float(row["sbl_short_pressure_ratio"])
            except (KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "sbl_short_pressure_data_invalid", "SBL short-pressure ratio is invalid") from exc
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_sbl_short_pressure"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or eligible_count < 100
                or min(sales, returns, current_balance) < 0
                or current_balance <= 0
                or net_flow != expected_net_flow
                or not math.isfinite(pressure)
                or not math.isclose(pressure, net_flow / current_balance, rel_tol=1e-12, abs_tol=1e-15)
            ):
                raise CliError(4, "sbl_short_pressure_data_invalid", "SBL short-pressure row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "sbl_short_pressure_data_duplicate", "SBL short-pressure data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "sbl_short_pressure_market_missing", "SBL short-pressure data has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_down_turnover_share(
    start: date,
    end: date,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable four-digit cash-equity directional-turnover shares."""

    root = TAIWAN_DOWN_TURNOVER_SHARE_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "down_turnover_market_missing", "Down-turnover data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "down_turnover_index_invalid", "Down-turnover index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceDirectionalTurnover"
        or index.get("product") != "TAIWAN-DOWN-TURNOVER-SHARE"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "down_turnover_index_invalid", "Down-turnover identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "down_turnover_index_invalid", "Down-turnover entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "down-turnover requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "down-turnover requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(normalized, start, end)
    if not selected_snapshots:
        raise CliError(
            4,
            "down_turnover_bounded_snapshot_missing",
            "Sealed down-turnover snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockPriceDirectionalTurnover",
        "product": "TAIWAN-DOWN-TURNOVER-SHARE",
        "provider_dataset": "TaiwanStockPrice",
        "turnover_scope": "numeric_four_digit_directional_turnover",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "signal_field": "down_turnover_share",
        "directional_denominator": "up_turnover_money_twd + down_turnover_money_twd",
        "flat_turnover_treatment": "excluded",
        "minimum_directional_security_count": 100,
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "down_turnover_market_missing", "Down-turnover files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "down_turnover_integrity_failed", "Down-turnover hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "down_turnover_manifest_invalid", "Down-turnover manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "down_turnover_manifest_invalid", "Down-turnover safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "down-turnover date")
                up_money = int(row["up_turnover_money_twd"])
                down_money = int(row["down_turnover_money_twd"])
                flat_money = int(row["flat_turnover_money_twd"])
                up_count = int(row["up_security_count"])
                down_count = int(row["down_security_count"])
                flat_count = int(row["flat_security_count"])
                directional_count = int(row["directional_security_count"])
                down_share = float(row["down_turnover_share"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "down_turnover_data_invalid", "Down-turnover row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            directional_money = up_money + down_money
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_directional_turnover"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or min(up_money, down_money, flat_money, up_count, down_count, flat_count) < 0
                or directional_count != up_count + down_count
                or directional_count < 100
                or directional_money <= 0
                or not math.isfinite(down_share)
                or not math.isclose(down_share, down_money / directional_money, rel_tol=1e-12, abs_tol=1e-15)
            ):
                raise CliError(4, "down_turnover_data_invalid", "Down-turnover row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "down_turnover_data_duplicate", "Down-turnover data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "down_turnover_market_missing", "Down-turnover data has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_top10_turnover_concentration(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable four-digit top-ten turnover concentration observations."""

    root = TAIWAN_TOP10_TURNOVER_CONCENTRATION_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "turnover_concentration_market_missing", "Turnover-concentration data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "turnover_concentration_index_invalid", "Turnover-concentration index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceTurnoverConcentration"
        or index.get("product") != "TAIWAN-TOP10-TURNOVER-CONCENTRATION"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "turnover_concentration_index_invalid", "Turnover-concentration identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "turnover_concentration_index_invalid", "Turnover-concentration entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "turnover-concentration requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "turnover-concentration requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "turnover_concentration_bounded_snapshot_missing",
            "Sealed turnover-concentration snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockPriceTurnoverConcentration",
        "product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
        "provider_dataset": "TaiwanStockPrice",
        "turnover_scope": "numeric_four_digit_turnover_concentration",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "signal_field": "top_10_turnover_share",
        "diagnostic_field": "turnover_hhi",
        "top_security_count": 10,
        "minimum_positive_turnover_security_count": 100,
        "historical_market_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "exact_daily_finalization_time": "unknown",
        "qualification_eligible": False,
        "research_only": True,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "turnover_concentration_market_missing", "Turnover-concentration files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "turnover_concentration_integrity_failed", "Turnover-concentration hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "turnover_concentration_manifest_invalid", "Turnover-concentration manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "turnover_concentration_manifest_invalid", "Turnover-concentration safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "turnover-concentration date")
                total_money = int(row["total_turnover_money_twd"])
                top_money = int(row["top_10_turnover_money_twd"])
                top_count = int(row["top_security_count"])
                positive_count = int(row["positive_turnover_security_count"])
                valid_count = int(row["valid_four_digit_security_count"])
                top_share = float(row["top_10_turnover_share"])
                hhi = float(row["turnover_hhi"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "turnover_concentration_data_invalid", "Turnover-concentration row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_turnover_concentration"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or total_money <= 0
                or top_money <= 0
                or top_money > total_money
                or top_count != 10
                or positive_count < 100
                or valid_count < positive_count
                or not math.isfinite(top_share)
                or not math.isclose(top_share, top_money / total_money, rel_tol=1e-12, abs_tol=1e-15)
                or not math.isfinite(hhi)
                or not (1 / positive_count <= hhi <= 1)
                or hhi + 1e-15 < (top_share * top_share / top_count)
            ):
                raise CliError(4, "turnover_concentration_data_invalid", "Turnover-concentration row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "turnover_concentration_data_duplicate", "Turnover-concentration data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "turnover_concentration_market_missing", "Turnover-concentration data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "turnover_concentration_required_date_missing",
            "Turnover-concentration data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_day_trading_breadth(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable four-digit day-trading participation breadth."""

    root = TAIWAN_DAY_TRADING_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "day_trading_breadth_market_missing", "Day-trading breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "day_trading_breadth_index_invalid", "Day-trading breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockDayTradingBreadth"
        or index.get("product") != "TAIWAN-DAY-TRADING-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "day_trading_breadth_index_invalid", "Day-trading breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "day_trading_breadth_index_invalid", "Day-trading breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "day-trading breadth requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "day-trading breadth requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "day_trading_breadth_bounded_snapshot_missing",
            "Sealed day-trading breadth snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockDayTradingBreadth",
        "product": "TAIWAN-DAY-TRADING-BREADTH",
        "provider_dataset": "TaiwanStockDayTrading",
        "breadth_scope": "numeric_four_digit_day_trading_participation_breadth",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "signal_field": "day_trading_participation_breadth",
        "numerator": "positive_day_trading_four_digit_security_count",
        "denominator_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
        "denominator_field": "positive_turnover_security_count",
        "minimum_day_trading_security_count": 100,
        "minimum_positive_turnover_security_count": 500,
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
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "day_trading_breadth_market_missing", "Day-trading breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "day_trading_breadth_integrity_failed", "Day-trading breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "day_trading_breadth_manifest_invalid", "Day-trading breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "day_trading_breadth_manifest_invalid", "Day-trading breadth safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "day-trading breadth date")
                numerator = int(row["day_trading_security_count"])
                denominator = int(row["positive_turnover_security_count"])
                breadth = float(row["day_trading_participation_breadth"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "day_trading_breadth_data_invalid", "Day-trading breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_day_trading_participation_breadth"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or numerator < 100
                or denominator < 500
                or numerator > denominator
                or not math.isfinite(breadth)
                or not math.isclose(breadth, numerator / denominator, rel_tol=1e-12, abs_tol=1e-15)
            ):
                raise CliError(4, "day_trading_breadth_data_invalid", "Day-trading breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "day_trading_breadth_data_duplicate", "Day-trading breadth data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "day_trading_breadth_market_missing", "Day-trading breadth data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "day_trading_breadth_required_date_missing",
            "Day-trading breadth data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_intraday_return_dispersion(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable four-digit intraday-return dispersion."""

    root = TAIWAN_INTRADAY_RETURN_DISPERSION_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "intraday_return_dispersion_market_missing", "Intraday-return dispersion data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "intraday_return_dispersion_index_invalid", "Intraday-return dispersion index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceIntradayReturnDispersion"
        or index.get("product") != "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "intraday_return_dispersion_index_invalid", "Intraday-return dispersion identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "intraday_return_dispersion_index_invalid", "Intraday-return dispersion entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "dispersion requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "dispersion requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "intraday_return_dispersion_bounded_snapshot_missing",
            "Sealed intraday-return dispersion snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockPriceIntradayReturnDispersion",
        "product": "TAIWAN-FOUR-DIGIT-INTRADAY-RETURN-DISPERSION",
        "provider_dataset": "TaiwanStockPrice",
        "dispersion_scope": "numeric_four_digit_intraday_return_dispersion",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "security_return": "close / open - 1",
        "center_method": "cross_sectional_median",
        "dispersion_method": "median_absolute_deviation",
        "signal_field": "intraday_return_mad",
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
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "intraday_return_dispersion_market_missing", "Intraday-return dispersion files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "intraday_return_dispersion_integrity_failed", "Intraday-return dispersion hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "intraday_return_dispersion_manifest_invalid", "Intraday-return dispersion manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "intraday_return_dispersion_manifest_invalid", "Intraday-return dispersion safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "intraday-return dispersion date")
                eligible_count = int(row["eligible_security_count"])
                center = float(row["cross_sectional_median_return"])
                mad = float(row["intraday_return_mad"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "intraday_return_dispersion_data_invalid", "Intraday-return dispersion row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_intraday_return_dispersion"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or eligible_count < 500
                or not math.isfinite(center)
                or not math.isfinite(mad)
                or mad < 0
            ):
                raise CliError(4, "intraday_return_dispersion_data_invalid", "Intraday-return dispersion row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "intraday_return_dispersion_data_duplicate", "Intraday-return dispersion data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "intraday_return_dispersion_market_missing", "Intraday-return dispersion data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "intraday_return_dispersion_required_date_missing",
            "Intraday-return dispersion data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_gap_rejection_breadth(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable four-digit overnight-gap rejection breadth."""

    root = TAIWAN_GAP_REJECTION_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "gap_rejection_market_missing", "Gap-rejection breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "gap_rejection_index_invalid", "Gap-rejection breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceGapRejectionBreadth"
        or index.get("product") != "TAIWAN-FOUR-DIGIT-GAP-REJECTION-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "gap_rejection_index_invalid", "Gap-rejection breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "gap_rejection_index_invalid", "Gap-rejection breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "gap-rejection requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "gap-rejection requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "gap_rejection_bounded_snapshot_missing",
            "Sealed gap-rejection breadth snapshots do not cover the research window",
        )
    expected_manifest = {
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
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "gap_rejection_market_missing", "Gap-rejection breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "gap_rejection_integrity_failed", "Gap-rejection breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "gap_rejection_manifest_invalid", "Gap-rejection breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "gap_rejection_manifest_invalid", "Gap-rejection breadth safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "gap-rejection breadth date")
                eligible = int(row["eligible_security_count"])
                down_count = int(row["down_gap_security_count"])
                down_rejected = int(row["down_gap_rejected_security_count"])
                down_share = float(row["down_gap_rejection_share"])
                up_count = int(row["up_gap_security_count"])
                up_rejected = int(row["up_gap_rejected_security_count"])
                up_share = float(row["up_gap_rejection_share"])
                gap_fraction = float(row["significant_gap_fraction"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "gap_rejection_data_invalid", "Gap-rejection breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_gap_rejection_breadth"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or eligible < 500
                or not math.isclose(gap_fraction, 0.005, rel_tol=0, abs_tol=1e-15)
                or down_count < 0
                or down_count > eligible
                or down_rejected < 0
                or down_rejected > down_count
                or up_count < 0
                or up_count > eligible
                or up_rejected < 0
                or up_rejected > up_count
                or not math.isfinite(down_share)
                or not math.isfinite(up_share)
                or not math.isclose(
                    down_share,
                    down_rejected / down_count if down_count else 0.0,
                    rel_tol=1e-12,
                    abs_tol=1e-15,
                )
                or not math.isclose(
                    up_share,
                    up_rejected / up_count if up_count else 0.0,
                    rel_tol=1e-12,
                    abs_tol=1e-15,
                )
            ):
                raise CliError(4, "gap_rejection_data_invalid", "Gap-rejection breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "gap_rejection_data_duplicate", "Gap-rejection breadth data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "gap_rejection_market_missing", "Gap-rejection breadth data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "gap_rejection_required_date_missing",
            "Gap-rejection breadth data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_weak_close_breadth(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable four-digit weak-close breadth."""

    root = TAIWAN_WEAK_CLOSE_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "weak_close_market_missing", "Weak-close breadth data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "weak_close_index_invalid", "Weak-close breadth index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceWeakCloseBreadth"
        or index.get("product") != "TAIWAN-FOUR-DIGIT-WEAK-CLOSE-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "weak_close_index_invalid", "Weak-close breadth identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "weak_close_index_invalid", "Weak-close breadth entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "weak-close requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "weak-close requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "weak_close_bounded_snapshot_missing",
            "Sealed weak-close breadth snapshots do not cover the research window",
        )
    expected_manifest = {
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
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "weak_close_market_missing", "Weak-close breadth files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "weak_close_integrity_failed", "Weak-close breadth hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "weak_close_manifest_invalid", "Weak-close breadth manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "weak_close_manifest_invalid", "Weak-close breadth safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "weak-close breadth date")
                eligible = int(row["eligible_security_count"])
                weak_count = int(row["weak_close_security_count"])
                weak_share = float(row["weak_close_share"])
                location_threshold = float(row["close_location_threshold"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "weak_close_data_invalid", "Weak-close breadth row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_weak_close_breadth"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or eligible < 500
                or weak_count < 0
                or weak_count > eligible
                or not math.isfinite(weak_share)
                or not math.isclose(location_threshold, 0.20, rel_tol=0, abs_tol=1e-15)
                or not math.isclose(
                    weak_share,
                    weak_count / eligible,
                    rel_tol=1e-12,
                    abs_tol=1e-15,
                )
            ):
                raise CliError(4, "weak_close_data_invalid", "Weak-close breadth row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "weak_close_data_duplicate", "Weak-close breadth data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "weak_close_market_missing", "Weak-close breadth data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "weak_close_required_date_missing",
            "Weak-close breadth data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_margin_short_covering_breadth(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable numeric-four-digit margin-short covering breadth."""

    root = TAIWAN_MARGIN_SHORT_COVERING_BREADTH_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "margin_short_covering_market_missing", "Margin-short covering data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "margin_short_covering_index_invalid", "Margin-short covering index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanDailyShortSaleBalances"
        or index.get("product") != "TAIWAN-MARGIN-SHORT-COVERING-BREADTH"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "margin_short_covering_index_invalid", "Margin-short covering identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "margin_short_covering_index_invalid", "Margin-short covering entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "margin-short requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "margin-short requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "margin_short_covering_bounded_snapshot_missing",
            "Sealed margin-short covering snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanDailyShortSaleBalances",
        "product": "TAIWAN-MARGIN-SHORT-COVERING-BREADTH",
        "provider_dataset": "TaiwanDailyShortSaleBalances",
        "provider_datasets": ["TaiwanDailyShortSaleBalances"],
        "signal_scope": "numeric_four_digit_margin_short_covering_breadth",
        "market_scope": "twse_tpex_emerging_and_tdr_mixed",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "included_fields": [
            "MarginShortSalesShortSales",
            "MarginShortSalesShortCovering",
        ],
        "sbl_fields_used": False,
        "active_security_definition": "short_sales_not_equal_to_short_covering",
        "minimum_active_security_count": 100,
        "signal_measure": "covering_security_count / active_security_count",
        "snapshot_partitioning": "calendar_month_resumable",
        "decision_usable_from": "next_trading_day_only",
        "exact_daily_finalization_time": "unknown",
        "provider_revision_risk": "historical_current_snapshot",
        "research_only": True,
        "qualification_eligible": False,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "margin_short_covering_market_missing", "Margin-short covering files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "margin_short_covering_integrity_failed", "Margin-short covering hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "margin_short_covering_manifest_invalid", "Margin-short covering manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("empty_requested_window") != (int(manifest.get("record_count", -1)) == 0)
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "margin_short_covering_manifest_invalid", "Margin-short covering safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "margin-short covering date")
                eligible = int(row["eligible_security_count"])
                active = int(row["active_security_count"])
                covering = int(row["covering_security_count"])
                new_shorting = int(row["new_shorting_security_count"])
                equal = int(row["equal_security_count"])
                short_sales = int(row["margin_short_sales_shares"])
                short_covering = int(row["margin_short_covering_shares"])
                net_covering = int(row["net_margin_short_covering_shares"])
                breadth = float(row["margin_short_covering_breadth"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "margin_short_covering_data_invalid", "Margin-short covering row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_margin_short_covering_breadth"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or eligible < active
                or active < 100
                or covering < 0
                or new_shorting < 0
                or equal < 0
                or covering + new_shorting != active
                or active + equal != eligible
                or short_sales < 0
                or short_covering < 0
                or net_covering != short_covering - short_sales
                or not math.isfinite(breadth)
                or not math.isclose(
                    breadth,
                    covering / active,
                    rel_tol=1e-12,
                    abs_tol=1e-15,
                )
            ):
                raise CliError(4, "margin_short_covering_data_invalid", "Margin-short covering row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "margin_short_covering_data_duplicate", "Margin-short covering data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "margin_short_covering_market_missing", "Margin-short covering data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "margin_short_covering_required_date_missing",
            "Margin-short covering data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_taiwan_leveraged_inverse_etf_attention(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable exact-pair ETF trading-money attention."""

    root = TAIWAN_LEVERAGED_INVERSE_ETF_ATTENTION_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "etf_attention_market_missing", "ETF attention data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "etf_attention_index_invalid", "ETF attention index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockPriceLeveragedInverseEtfAttention"
        or index.get("product") != "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "etf_attention_index_invalid", "ETF attention identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "etf_attention_index_invalid", "ETF attention entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "ETF attention requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "ETF attention requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "etf_attention_bounded_snapshot_missing",
            "Sealed ETF attention snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockPriceLeveragedInverseEtfAttention",
        "product": "TAIWAN-LEVERAGED-INVERSE-ETF-ATTENTION",
        "provider_dataset": "TaiwanStockPrice",
        "provider_datasets": ["TaiwanStockPrice"],
        "signal_scope": "leveraged_inverse_etf_trading_attention",
        "market_scope": "exact_etf_pair",
        "leveraged_etf": "00631L",
        "inverse_etf": "00632R",
        "included_field": "Trading_money",
        "measurement": "trading_attention_not_fund_flow",
        "both_etfs_positive_required": True,
        "snapshot_partitioning": "calendar_month_resumable",
        "decision_usable_from": "next_trading_day_only",
        "exact_daily_finalization_time": "unknown",
        "provider_revision_risk": "historical_current_snapshot",
        "research_only": True,
        "qualification_eligible": False,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "etf_attention_market_missing", "ETF attention files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "etf_attention_integrity_failed", "ETF attention hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "etf_attention_manifest_invalid", "ETF attention manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("empty_requested_window") != (int(manifest.get("record_count", -1)) == 0)
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "etf_attention_manifest_invalid", "ETF attention safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "ETF attention date")
                leveraged_money = int(row["leveraged_trading_money"])
                inverse_money = int(row["inverse_trading_money"])
                pair_money = int(row["pair_trading_money"])
                leveraged_share = float(row["leveraged_attention_share"])
                inverse_share = float(row["inverse_attention_share"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "etf_attention_data_invalid", "ETF attention row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_ETF_PAIR"
                or row.get("scope") != "leveraged_inverse_etf_trading_attention"
                or row.get("leveraged_etf") != "00631L"
                or row.get("inverse_etf") != "00632R"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or leveraged_money <= 0
                or inverse_money <= 0
                or pair_money != leveraged_money + inverse_money
                or not math.isfinite(leveraged_share)
                or not math.isfinite(inverse_share)
                or not math.isclose(leveraged_share, leveraged_money / pair_money, rel_tol=1e-12, abs_tol=1e-15)
                or not math.isclose(inverse_share, inverse_money / pair_money, rel_tol=1e-12, abs_tol=1e-15)
                or not math.isclose(leveraged_share + inverse_share, 1.0, rel_tol=1e-12, abs_tol=1e-15)
            ):
                raise CliError(4, "etf_attention_data_invalid", "ETF attention row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "etf_attention_data_duplicate", "ETF attention data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "etf_attention_market_missing", "ETF attention data has no observations")
    return [selected[key] for key in sorted(selected)], evidence


def load_twse_sector_total_return(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable TWSE electronics and financial total-return indices."""

    root = TWSE_SECTOR_TOTAL_RETURN_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "twse_sector_total_return_missing", "TWSE sector total-return data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "twse_sector_total_return_index_invalid", "TWSE sector total-return index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "twse"
        or index.get("dataset") != "TwseSectorTotalReturn"
        or index.get("product") != "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "twse_sector_total_return_index_invalid", "TWSE sector total-return identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "twse_sector_total_return_index_invalid", "TWSE sector total-return entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "TWSE sector requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "TWSE sector requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "twse_sector_total_return_bounded_snapshot_missing",
            "Sealed TWSE sector total-return snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "twse",
        "dataset": "TwseSectorTotalReturn",
        "product": "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN",
        "source_report": "EFTRI",
        "scope": "sector_total_return_indices",
        "fields": [
            "electronic_total_return_index",
            "financial_insurance_total_return_index",
        ],
        "decision_usable_from": "next_trading_day_only",
        "research_only": True,
        "qualification_eligible": False,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "twse_sector_total_return_missing", "TWSE sector total-return files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "twse_sector_total_return_integrity_failed", "TWSE sector total-return hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "twse_sector_total_return_manifest_invalid", "TWSE sector total-return manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "twse_sector_total_return_manifest_invalid", "TWSE sector total-return safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "TWSE sector total-return date")
                electronic = float(row["electronic_total_return_index"])
                financial = float(row["financial_insurance_total_return_index"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "twse_sector_total_return_data_invalid", "TWSE sector total-return row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TWSE"
                or row.get("scope") != "sector_total_return_indices"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or not math.isfinite(electronic)
                or not math.isfinite(financial)
                or electronic <= 0
                or financial <= 0
            ):
                raise CliError(4, "twse_sector_total_return_data_invalid", "TWSE sector total-return row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "twse_sector_total_return_data_duplicate", "TWSE sector total-return data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "twse_sector_total_return_missing", "TWSE sector total-return data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "twse_sector_total_return_required_date_missing",
            "TWSE sector total-return data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_finmind_taiex_tpex_total_return(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable paired TAIEX and TPEx total-return observations."""

    root = FINMIND_TAIEX_TPEX_TOTAL_RETURN_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "taiex_tpex_total_return_missing", "TAIEX/TPEx total-return data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "taiex_tpex_total_return_index_invalid", "TAIEX/TPEx total-return index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockTotalReturnIndex"
        or index.get("product") != "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "taiex_tpex_total_return_index_invalid", "TAIEX/TPEx total-return identity is invalid")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "taiex_tpex_total_return_index_invalid", "TAIEX/TPEx total-return entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "TAIEX/TPEx requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "TAIEX/TPEx requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "taiex_tpex_total_return_bounded_snapshot_missing",
            "Sealed TAIEX/TPEx total-return snapshots do not cover the research window",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockTotalReturnIndex",
        "product": "TAIWAN-TAIEX-TPEX-TOTAL-RETURN-RELATIVE",
        "provider_dataset": "TaiwanStockTotalReturnIndex",
        "series": ["TAIEX", "TPEx"],
        "scope": "taiex_tpex_total_return_indices",
        "fields": ["taiex_total_return_index", "tpex_total_return_index"],
        "pairing": "exact_same_date_required",
        "decision_usable_from": "next_trading_day_only",
        "historical_revision_risk": "provider_history_may_include_later_corrections",
        "research_only": True,
        "qualification_eligible": False,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "taiex_tpex_total_return_missing", "TAIEX/TPEx total-return files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "taiex_tpex_total_return_integrity_failed", "TAIEX/TPEx total-return hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "taiex_tpex_total_return_manifest_invalid", "TAIEX/TPEx total-return manifest is invalid") from exc
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "taiex_tpex_total_return_manifest_invalid", "TAIEX/TPEx total-return safety contract is invalid")
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "TAIEX/TPEx total-return date")
                taiex = float(row["taiex_total_return_index"])
                tpex = float(row["tpex_total_return_index"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "taiex_tpex_total_return_data_invalid", "TAIEX/TPEx total-return row is invalid") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN"
                or row.get("scope") != "taiex_tpex_total_return_indices"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or not math.isfinite(taiex)
                or not math.isfinite(tpex)
                or taiex <= 0
                or tpex <= 0
            ):
                raise CliError(4, "taiex_tpex_total_return_data_invalid", "TAIEX/TPEx total-return row violates its contract")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "taiex_tpex_total_return_data_duplicate", "TAIEX/TPEx total-return data contains a duplicate date")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "taiex_tpex_total_return_missing", "TAIEX/TPEx total-return data has no observations")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(required_date_keys - set(selected))
    if missing_required_dates:
        raise CliError(
            4,
            "taiex_tpex_total_return_required_date_missing",
            "TAIEX/TPEx total-return data is missing required TX trading dates",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_finmind_government_bank_buy_sell_support(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable government-bank support observations."""

    root = FINMIND_GOVERNMENT_BANK_SUPPORT_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "government_bank_support_missing", "公股行庫承接資料不可用")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "government_bank_support_index_invalid", "公股行庫承接資料索引無效") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockGovernmentBankBuySellSupport"
        or index.get("product") != "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "government_bank_support_index_invalid", "公股行庫承接資料身分無效")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "government_bank_support_index_invalid", "公股行庫承接 Snapshot 無效")
        requested_start = parse_day(snapshot.get("requested_start"), "公股行庫 requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "公股行庫 requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "government_bank_support_bounded_snapshot_missing",
            "封存的公股行庫承接 Snapshot 未涵蓋研究期間",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockGovernmentBankBuySellSupport",
        "product": "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
        "provider_dataset": "TaiwanStockGovernmentBankBuySell",
        "scope": "government_bank_all_provider_rows",
        "aggregation": "sum_all_provider_rows",
        "current_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "provider_request_granularity": "one_calendar_day",
        "known_provider_missing_dates": FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES,
        "historical_revision_risk": "provider_history_may_include_later_corrections",
        "research_only": True,
        "qualification_eligible": False,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    observed_empty_dates: set[str] = set()
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "government_bank_support_missing", "公股行庫承接資料檔案缺漏")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "government_bank_support_integrity_failed", "公股行庫承接資料雜湊檢查失敗")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "government_bank_support_manifest_invalid", "公股行庫承接 Manifest 無效") from exc
        empty_dates = manifest.get("empty_requested_weekdays")
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or not isinstance(empty_dates, list)
            or any(not isinstance(value, str) for value in empty_dates)
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "government_bank_support_manifest_invalid", "公股行庫承接安全契約無效")
        observed_empty_dates.update(empty_dates)
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "公股行庫承接日期")
                numeric_values = [
                    float(row[field])
                    for field in (
                        "total_buy_amount_twd",
                        "total_sell_amount_twd",
                        "net_buy_amount_twd",
                        "total_buy_shares",
                        "total_sell_shares",
                        "net_buy_shares",
                    )
                ]
                integer_values = [
                    int(row[field])
                    for field in (
                        "provider_row_count",
                        "distinct_security_count",
                        "distinct_bank_count",
                    )
                ]
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "government_bank_support_data_invalid", "公股行庫承接資料列無效") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "government_bank_all_provider_rows"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or any(not math.isfinite(value) for value in numeric_values)
                or numeric_values[0] < 0
                or numeric_values[1] < 0
                or numeric_values[3] < 0
                or numeric_values[4] < 0
                or abs(numeric_values[2] - (numeric_values[0] - numeric_values[1])) > 1e-6
                or abs(numeric_values[5] - (numeric_values[3] - numeric_values[4])) > 1e-6
                or any(value < 1 for value in integer_values)
            ):
                raise CliError(4, "government_bank_support_data_invalid", "公股行庫承接資料列違反契約")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "government_bank_support_data_duplicate", "公股行庫承接資料含重複日期")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "government_bank_support_missing", "公股行庫承接資料沒有觀察")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    allowed_cash_dates = set(FINMIND_GOVERNMENT_BANK_KNOWN_MISSING_DATES)
    unexpected_empty_dates = observed_empty_dates - allowed_cash_dates
    if unexpected_empty_dates & required_date_keys:
        raise CliError(
            4,
            "government_bank_support_required_date_missing",
            "公股行庫承接資料缺少非官方已知缺漏的 TX 交易日",
            {"missing_dates": sorted(unexpected_empty_dates & required_date_keys)},
        )
    missing_required_dates = sorted(
        required_date_keys - set(selected) - allowed_cash_dates
    )
    if missing_required_dates:
        raise CliError(
            4,
            "government_bank_support_required_date_missing",
            "公股行庫承接資料缺少必要 TX 交易日",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_finmind_market_cap_narrow_leadership(
    start: date,
    end: date,
    *,
    required_dates: set[date] | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load bounded immutable market-cap leadership observations."""

    root = FINMIND_MARKET_CAP_LEADERSHIP_ROOT
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "market_cap_leadership_missing", "市值窄幅領漲資料不可用")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "market_cap_leadership_index_invalid", "市值窄幅領漲資料索引無效") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "finmind"
        or index.get("dataset") != "TaiwanStockMarketCapLeadership"
        or index.get("product") != "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP"
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "market_cap_leadership_index_invalid", "市值窄幅領漲資料身分無效")
    normalized: list[tuple[date, date, dict[str, Any]]] = []
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "market_cap_leadership_index_invalid", "市值窄幅領漲 Snapshot 無效")
        requested_start = parse_day(snapshot.get("requested_start"), "市值窄幅領漲 requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "市值窄幅領漲 requested end")
        if requested_end <= end and requested_start <= requested_end:
            normalized.append((requested_start, requested_end, snapshot))
    selected_snapshots = select_bounded_snapshot_ranges(
        normalized,
        start,
        end,
        required_dates={start, *(required_dates or set())},
    )
    if not selected_snapshots:
        raise CliError(
            4,
            "market_cap_leadership_bounded_snapshot_missing",
            "封存的市值窄幅領漲 Snapshot 未涵蓋研究期間",
        )
    expected_manifest = {
        "source": "finmind",
        "dataset": "TaiwanStockMarketCapLeadership",
        "product": "TAIWAN-MARKET-CAP-NARROW-LEADERSHIP",
        "provider_datasets": ["TaiwanStockPrice", "TaiwanStockMarketValue"],
        "scope": "numeric_four_digit_same_day_join",
        "stock_id_pattern": "^[1-9][0-9]{3}$",
        "minimum_joined_security_count": 500,
        "per_security_return": "close_divided_by_open_minus_one",
        "market_cap_weighted_return": "signal_day_market_value_weighted",
        "cross_sectional_return": "median",
        "current_membership_join": "forbidden",
        "decision_usable_from": "next_trading_day_only",
        "historical_revision_risk": "provider_history_may_include_later_corrections",
        "research_only": True,
        "qualification_eligible": False,
        "immutable": True,
        "read_only": True,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    selected: dict[str, dict[str, Any]] = {}
    evidence: list[dict[str, Any]] = []
    observed_empty_dates: set[str] = set()
    for _, _, snapshot in selected_snapshots:
        manifest_path = resolve_relocated_artifact_path(root, snapshot.get("manifest_path", ""))
        data_path = resolve_relocated_artifact_path(root, snapshot.get("data_path", ""))
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "market_cap_leadership_missing", "市值窄幅領漲資料檔案缺漏")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if manifest_hash != snapshot.get("manifest_sha256") or data_hash != snapshot.get("data_sha256"):
            raise CliError(4, "market_cap_leadership_integrity_failed", "市值窄幅領漲資料雜湊檢查失敗")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "market_cap_leadership_manifest_invalid", "市值窄幅領漲 Manifest 無效") from exc
        empty_dates = manifest.get("empty_requested_weekdays")
        if (
            any(manifest.get(field) != value for field, value in expected_manifest.items())
            or not isinstance(empty_dates, list)
            or any(not isinstance(value, str) for value in empty_dates)
            or manifest.get("sha256") != data_hash
            or resolve_relocated_artifact_path(root, manifest.get("data_path", "")) != data_path
        ):
            raise CliError(4, "market_cap_leadership_manifest_invalid", "市值窄幅領漲安全契約無效")
        observed_empty_dates.update(empty_dates)
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
                row_day = parse_day(row.get("date"), "市值窄幅領漲日期")
                weighted_return = float(row["market_cap_weighted_intraday_return"])
                median_return = float(row["cross_sectional_median_intraday_return"])
                joined_count = int(row["joined_security_count"])
                total_market_value = float(row["total_market_value_twd"])
                largest_weight = float(row["largest_security_weight"])
            except (json.JSONDecodeError, KeyError, TypeError, ValueError) as exc:
                raise CliError(4, "market_cap_leadership_data_invalid", "市值窄幅領漲資料列無效") from exc
            if not (start <= row_day <= end):
                continue
            if (
                row.get("market") != "TAIWAN_MIXED"
                or row.get("scope") != "numeric_four_digit_same_day_join"
                or row.get("observation_status") != "complete"
                or row.get("decision_usable_from") != "next_trading_day_only"
                or not all(math.isfinite(value) for value in (weighted_return, median_return, total_market_value, largest_weight))
                or joined_count < 500
                or total_market_value <= 0
                or not 0 < largest_weight <= 1
            ):
                raise CliError(4, "market_cap_leadership_data_invalid", "市值窄幅領漲資料列違反契約")
            key = row_day.isoformat()
            if key in selected:
                raise CliError(4, "market_cap_leadership_data_duplicate", "市值窄幅領漲資料含重複日期")
            selected[key] = row
        evidence.append(
            {
                "type": "market_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "bounded_research_snapshot": True,
            }
        )
    if not selected:
        raise CliError(4, "market_cap_leadership_missing", "市值窄幅領漲資料沒有觀察")
    required_date_keys = {
        value.isoformat()
        for value in (required_dates or set())
        if start <= value <= end
    }
    missing_required_dates = sorted(
        (required_date_keys & observed_empty_dates)
        | (required_date_keys - set(selected))
    )
    if missing_required_dates:
        raise CliError(
            4,
            "market_cap_leadership_required_date_missing",
            "市值窄幅領漲資料缺少必要 TX 交易日",
            {"missing_dates": missing_required_dates},
        )
    return [selected[key] for key in sorted(selected)], evidence


def load_shioaji_minute_market(
    product: str,
    start: date,
    end: date,
    *,
    sealed_end: date | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Load complete product R1 day sessions from immutable, read-only Market snapshots."""
    if sealed_end is not None and end > sealed_end:
        raise CliError(4, "minute_market_sealed_end_exceeded", "Minute Market request crosses the sealed research end")
    normalized_product = product.upper()
    signal_contract = "TXFR1" if normalized_product == "TX" else f"{normalized_product}R1"
    root = SHIOAJI_MINUTE_ROOT / product.upper()
    index_path = root / "latest-index.json"
    if not index_path.is_file():
        raise CliError(4, "minute_market_data_missing", "Shioaji minute Market data is unavailable")
    try:
        index = json.loads(index_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "minute_market_index_invalid", "Shioaji minute snapshot index is invalid") from exc
    snapshots = index.get("snapshots")
    if (
        index.get("source") != "shioaji"
        or index.get("dataset") != "FuturesKbars1m"
        or str(index.get("product", "")).upper() != product.upper()
        or not isinstance(snapshots, list)
    ):
        raise CliError(4, "minute_market_index_invalid", "Shioaji minute snapshot index identity is invalid")

    selected_days: dict[str, list[dict[str, Any]]] = {}
    evidence: list[dict[str, Any]] = []
    expected_fields = {
        "immutable": True,
        "read_only": True,
        "account_queries": False,
        "subscribe_trade": False,
        "order_effect": "none",
        "paper_effect": "none",
        "live_effect": "none",
    }
    for snapshot in snapshots:
        if not isinstance(snapshot, dict):
            raise CliError(4, "minute_market_index_invalid", "Shioaji minute snapshot entry is invalid")
        requested_start = parse_day(snapshot.get("requested_start"), "minute requested start")
        requested_end = parse_day(snapshot.get("requested_end"), "minute requested end")
        if requested_end < start or requested_start > end:
            continue
        if sealed_end is not None and requested_end > sealed_end:
            continue
        manifest_path = resolve_relocated_artifact_path(
            root,
            snapshot.get("manifest_path", ""),
        )
        data_path = resolve_relocated_artifact_path(
            root,
            snapshot.get("data_path", ""),
        )
        if not manifest_path.is_file() or not data_path.is_file():
            raise CliError(4, "minute_market_data_missing", "Shioaji minute snapshot files are missing")
        manifest_hash = file_hash(manifest_path)
        data_hash = file_hash(data_path)
        if (
            manifest_hash != snapshot.get("manifest_sha256")
            or data_hash != snapshot.get("data_sha256")
        ):
            raise CliError(4, "minute_market_integrity_failed", "Shioaji minute snapshot index hash check failed")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise CliError(4, "minute_market_manifest_invalid", "Shioaji minute manifest is invalid") from exc
        if (
            manifest.get("source") != "shioaji"
            or manifest.get("dataset") != "FuturesKbars1m"
            or str(manifest.get("product", "")).upper() != product.upper()
            or manifest.get("sha256") != data_hash
            or any(manifest.get(field) != value for field, value in expected_fields.items())
        ):
            raise CliError(4, "minute_market_manifest_invalid", "Shioaji minute manifest safety contract is invalid")
        coverage = manifest.get("contract_coverage", {}).get(signal_contract)
        coverage_dates = coverage.get("dates") if isinstance(coverage, dict) else None
        if (
            not isinstance(coverage_dates, dict)
            or coverage.get("role") != "signal_source"
            or coverage.get("signal_eligible") is not True
            or coverage.get("requires_complete_day") is not True
        ):
            raise CliError(
                4,
                "minute_market_manifest_invalid",
                f"{signal_contract} signal coverage contract is invalid",
            )

        relevant_dates = {
            day_text
            for day_text in coverage_dates
            if start <= parse_day(day_text, "minute coverage date") <= end
        }
        if not relevant_dates:
            continue
        rows_by_date: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for line in data_path.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                raise CliError(4, "minute_market_data_invalid", "Shioaji minute JSONL is invalid") from exc
            trading_day = str(row.get("trading_date", ""))
            if trading_day not in relevant_dates or row.get("contract") != signal_contract:
                continue
            if (
                row.get("source") != "shioaji"
                or row.get("dataset") != "FuturesKbars1m"
                or str(row.get("product", "")).upper() != product.upper()
                or row.get("session") != "day"
                or row.get("research_role") != "signal_source"
                or row.get("signal_eligible") is not True
            ):
                raise CliError(
                    4,
                    "minute_market_data_invalid",
                    f"{signal_contract} signal row identity is invalid",
                )
            rows_by_date[trading_day].append(row)

        for day_text in relevant_dates:
            status = coverage_dates[day_text]
            if not isinstance(status, dict) or status.get("status") != "complete":
                selected_days.pop(day_text, None)
                continue
            bars = sorted(rows_by_date.get(day_text, []), key=lambda item: str(item.get("timestamp", "")))
            if (
                status.get("expected_bar_count") != 300
                or status.get("observed_bar_count") != 300
                or status.get("missing_bar_count") != 0
                or len(bars) != 300
            ):
                raise CliError(
                    4,
                    "minute_market_day_incomplete",
                    f"{signal_contract} complete-day declaration does not match data",
                )
            trading_day = parse_day(day_text, "minute trading date")
            expected_start = datetime.combine(
                trading_day,
                datetime.min.time(),
                tzinfo=TAIPEI,
            ).replace(hour=8, minute=46)
            for index_value, bar in enumerate(bars):
                if bar.get("timestamp") != (expected_start + timedelta(minutes=index_value)).isoformat():
                    raise CliError(
                        4,
                        "minute_market_day_incomplete",
                        f"{signal_contract} day-session minutes are not continuous",
                    )
                if any(bar.get(field) is None for field in ("open", "high", "low", "close", "volume")):
                    raise CliError(
                        4,
                        "minute_market_data_invalid",
                        f"{signal_contract} OHLCV contains missing values",
                    )
            selected_days[day_text] = bars
        evidence.append(
            {
                "type": "shioaji_futures_kbars_1m_manifest",
                "path": str(manifest_path),
                "manifest_sha256": manifest_hash,
                "data_path": str(data_path),
                "sha256": data_hash,
                "sealed_research_snapshot": sealed_end is not None,
            }
        )
    if not selected_days:
        raise CliError(
            4,
            "minute_market_data_missing",
            f"No complete {signal_contract} minute days are available in range",
        )
    return [
        {
            "date": day_text,
            "contract": signal_contract,
            "bars": selected_days[day_text],
        }
        for day_text in sorted(selected_days)
    ], evidence


def load_operational_session_evidence(
    path_value: str,
    *,
    product: str,
    as_of: date,
) -> tuple[dict[str, Any], Path, str]:
    path = Path(path_value)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    try:
        path.relative_to(SESSION_EVIDENCE_ROOT.resolve())
    except ValueError as exc:
        raise CliError(
            4,
            "operational_session_evidence_path_invalid",
            "營運 Session Evidence 必須位於受治理目錄",
        ) from exc
    if not path.is_file():
        raise CliError(4, "operational_session_evidence_missing", "找不到營運 Session Evidence")
    try:
        envelope = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise CliError(4, "operational_session_evidence_invalid", "營運 Session Evidence 格式無效") from exc
    data = envelope.get("data") if isinstance(envelope, dict) else None
    contracts = data.get("contracts") if isinstance(data, dict) else None
    if (
        envelope.get("tool") != "market"
        or envelope.get("command") != "session-evidence"
        or envelope.get("status") != "ok"
        or not isinstance(data, dict)
        or data.get("source") != "sinopac_shioaji"
        or data.get("source_environment") != "production_market_data"
        or data.get("product") != product.upper()
        or data.get("date") != as_of.isoformat()
        or data.get("session") != "day"
        or data.get("session_complete") is not True
        or data.get("read_only") is not True
        or data.get("account_queries") is not False
        or data.get("subscribe_trade") is not False
        or data.get("order_effect") != "none"
        or not isinstance(contracts, list)
        or len(contracts) != 2
    ):
        raise CliError(4, "operational_session_evidence_invalid", "營運 Session Evidence 契約不完整")
    pair_material: list[dict[str, Any]] = []
    month_indices: list[int] = []
    expected_start = datetime.combine(as_of, datetime.min.time(), tzinfo=TAIPEI).replace(
        hour=8,
        minute=46,
    )
    for contract in contracts:
        if not isinstance(contract, dict):
            raise CliError(4, "operational_session_evidence_invalid", "營運契約證據無效")
        bars = contract.get("bars")
        if not isinstance(bars, list) or len(bars) != 300 or contract.get("bar_count") != 300:
            raise CliError(4, "operational_session_evidence_incomplete", "營運日盤 K 棒不完整")
        for index, bar in enumerate(bars):
            expected_timestamp = (expected_start + timedelta(minutes=index)).isoformat()
            if not isinstance(bar, dict) or bar.get("timestamp") != expected_timestamp:
                raise CliError(4, "operational_session_evidence_incomplete", "營運日盤 K 棒時間不連續")
        bars_hash = hashlib.sha256(
            json.dumps(bars, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
        ).hexdigest()
        if bars_hash != contract.get("bars_sha256"):
            raise CliError(4, "operational_session_evidence_hash_mismatch", "營運日盤 K 棒雜湊不一致")
        aggregates = {
            "open": bars[0].get("open"),
            "high": max(float(item["high"]) for item in bars),
            "low": min(float(item["low"]) for item in bars),
            "close": bars[-1].get("close"),
            "volume": sum(float(item["volume"]) for item in bars),
        }
        if any(
            not math.isclose(float(contract.get(field, -1)), float(value), abs_tol=1e-12)
            for field, value in aggregates.items()
        ):
            raise CliError(4, "operational_session_evidence_aggregate_mismatch", "營運日盤彙總與 K 棒不一致")
        month_index = contract_month_index(str(contract.get("delivery_month", "")))
        if month_index is None:
            raise CliError(4, "operational_session_contract_invalid", "營運契約月份無效")
        month_indices.append(month_index)
        pair_material.append(
            {
                key: contract[key]
                for key in (
                    "code",
                    "delivery_month",
                    "canonical_contract",
                    "bar_count",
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
        )
    if month_indices[1] - month_indices[0] != 1:
        raise CliError(4, "operational_session_contract_pair_invalid", "營運契約月份不相鄰")
    session_hash = hashlib.sha256(
        json.dumps(pair_material, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    ).hexdigest()
    if session_hash != data.get("session_sha256"):
        raise CliError(4, "operational_session_evidence_hash_mismatch", "營運 Session Evidence 整體雜湊不一致")
    return envelope, path, file_hash(path)


def append_operational_day_session(
    rows: list[dict[str, Any]],
    envelope: dict[str, Any],
) -> list[dict[str, Any]]:
    data = envelope["data"]
    trading_date = str(data["date"])
    filtered = [
        row
        for row in rows
        if not (
            str(row.get("date")) == trading_date
            and row.get("trading_session") == "position"
        )
    ]
    for contract in data["contracts"]:
        filtered.append(
            {
                "date": trading_date,
                "futures_id": data["product"],
                "contract_date": contract["delivery_month"],
                "open": contract["open"],
                "max": contract["high"],
                "min": contract["low"],
                "close": contract["close"],
                "volume": contract["volume"],
                "settlement_price": None,
                "open_interest": None,
                "trading_session": "position",
                "operational_session_evidence": True,
            }
        )
    return filtered


def front_series(rows: list[dict[str, Any]], session: str) -> list[dict[str, Any]]:
    session_name = "position" if session == "day" else "after_market"
    grouped = defaultdict(list)
    for row in rows:
        contract = str(row.get("contract_date", ""))
        if row.get("trading_session") != session_name or "/" in contract:
            continue
        if not all(row.get(field) not in (None, "") for field in ("close", "volume")):
            continue
        grouped[str(row["date"])].append(row)
    series = []
    for trading_day, values in sorted(grouped.items()):
        chosen = max(values, key=lambda row: float(row.get("volume") or 0))
        high_value = chosen.get("max", chosen.get("high"))
        low_value = chosen.get("min", chosen.get("low"))
        series.append(
            {
                "date": trading_day,
                "contract": str(chosen["contract_date"]),
                "open": (
                    float(chosen["open"])
                    if chosen.get("open") not in (None, "")
                    else None
                ),
                "high": (
                    float(high_value)
                    if high_value not in (None, "")
                    else None
                ),
                "low": (
                    float(low_value)
                    if low_value not in (None, "")
                    else None
                ),
                "close": float(chosen["close"]),
                "volume": float(chosen.get("volume") or 0),
            }
        )
    return series


def trend_front_series(rows: list[dict[str, Any]], session: str) -> list[dict[str, Any]]:
    """Build the front signal series while preserving every explicit close for held-contract P&L."""

    series = front_series(rows, session)
    session_name = "position" if session == "day" else "after_market"
    closes_by_day: dict[str, dict[str, float]] = defaultdict(dict)
    for row in rows:
        contract = str(row.get("contract_date", ""))
        if (
            row.get("trading_session") != session_name
            or "/" in contract
            or row.get("close") in (None, "")
        ):
            continue
        closes_by_day[str(row["date"])][contract] = float(row["close"])
    for observation in series:
        observation["close_by_contract"] = closes_by_day.get(
            str(observation["date"]),
            {},
        )
    return series


def contract_series(rows: list[dict[str, Any]], session: str) -> list[dict[str, Any]]:
    """Return every explicit outright contract without selecting on future session volume."""

    session_name = "position" if session == "day" else "after_market"
    series = []
    for row in rows:
        contract = str(row.get("contract_date", ""))
        if row.get("trading_session") != session_name or "/" in contract:
            continue
        if any(row.get(field) in (None, "") for field in ("date", "open", "close")):
            continue
        series.append(
            {
                "date": str(row["date"]),
                "contract": contract,
                "open": float(row["open"]),
                "high": float(row.get("max", row.get("high"))),
                "low": float(row.get("min", row.get("low"))),
                "close": float(row["close"]),
                "volume": float(row.get("volume") or 0),
                "open_interest": (
                    float(row["open_interest"])
                    if row.get("open_interest") not in (None, "")
                    else None
                ),
            }
        )
    return sorted(series, key=lambda item: (item["date"], item["contract"]))


def contract_month_index(value: str) -> int | None:
    if not OUTRIGHT_CONTRACT_PATTERN.fullmatch(value):
        return None
    year = int(value[:4])
    month = int(value[4:])
    if year < 1900 or month < 1 or month > 12:
        return None
    return year * 12 + month - 1


def third_wednesday(year: int, month: int) -> date:
    first = date(year, month, 1)
    offset = (2 - first.weekday()) % 7
    return first + timedelta(days=offset + 14)


def apply_contract_expiry_calendar(
    series: list[dict[str, Any]],
    product_spec: dict[str, Any],
) -> None:
    """以版本化規格與本次資料的日盤交易日標記 near 契約到期距離。"""
    supported_specs = {
        ("taifex-tx-monthly-contract", "1.0.0", "TX"),
        ("taifex-tmf-monthly-contract", "1.0.0", "TMF"),
    }
    identity = (
        product_spec.get("product_spec_id"),
        str(product_spec.get("version")),
        product_spec.get("product"),
    )
    if identity not in supported_specs:
        raise CliError(4, "product_spec_unsupported", "Backtest Engine 不支援此 Product Specification")
    if not series:
        return
    trading_dates = sorted(
        {parse_day(observation.get("date"), "資料日期") for observation in series}
    )
    if not trading_dates:
        raise CliError(4, "trading_calendar_unavailable", "找不到回測日盤交易日曆")
    trading_date_set = set(trading_dates)
    trading_date_index = {value: index for index, value in enumerate(trading_dates)}
    data_end = trading_dates[-1]
    expiry_by_contract: dict[str, tuple[date | None, str, date]] = {}

    for observation in series:
        contract = observation.get("near_contract")
        if not isinstance(contract, str) or contract_month_index(contract) is None:
            continue
        if contract in expiry_by_contract:
            continue
        nominal = third_wednesday(int(contract[:4]), int(contract[4:]))
        adjusted: date | None = None
        if nominal > data_end:
            status = "future_unverified"
        elif nominal in trading_date_set:
            adjusted = nominal
            status = "nominal_trading_day"
        else:
            candidates = [
                trading_day
                for trading_day in trading_dates
                if nominal < trading_day <= nominal + timedelta(days=14)
            ]
            if candidates:
                adjusted = candidates[0]
                status = "adjusted_to_next_local_trading_day"
            else:
                status = "calendar_incomplete"
        expiry_by_contract[contract] = (adjusted, status, nominal)

    for observation in series:
        contract = observation.get("near_contract")
        current = parse_day(observation.get("date"), "資料日期")
        adjusted, status, nominal = expiry_by_contract.get(
            str(contract),
            (None, "near_contract_unavailable", current),
        )
        trading_days_to_expiry: int | None = None
        if adjusted is not None and adjusted in trading_date_index:
            trading_days_to_expiry = (
                trading_date_index[adjusted] - trading_date_index[current]
            )
        observation["nominal_last_trading_day"] = (
            nominal.isoformat() if isinstance(nominal, date) else None
        )
        observation["verified_last_trading_day"] = (
            adjusted.isoformat() if adjusted is not None else None
        )
        observation["expiry_calendar_status"] = status
        observation["trading_days_to_last_trading_day"] = trading_days_to_expiry


def load_official_market_calendar(year: int) -> tuple[dict[str, Any], Path, str]:
    path = CALENDAR_ROOT / f"taifex-{year}.json"
    if not path.is_file():
        raise CliError(
            4,
            "official_calendar_unavailable",
            f"缺少 {year} 年 TAIFEX 官方開休市日曆，Signal Runtime 採 fail-closed",
        )
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        raise CliError(4, "official_calendar_invalid", "TAIFEX 官方日曆格式無效") from exc
    if (
        value.get("calendar_id") != "taifex-futures-market-calendar"
        or int(value.get("year", 0)) != year
        or value.get("market") != "TAIFEX"
    ):
        raise CliError(4, "official_calendar_invalid", "TAIFEX 官方日曆識別不一致")
    return value, path, file_hash(path)


def apply_official_future_expiry_calendar(
    series: list[dict[str, Any]],
    calendar: dict[str, Any],
) -> None:
    """以年度官方開休市表補足資料截止日後的排定交易日；臨時休市仍由每日公告監控。"""
    year = int(calendar["year"])
    holidays = {
        date.fromisoformat(value)
        for value in calendar.get("scheduled_non_trading_dates", [])
    }
    holidays.update(
        date.fromisoformat(item["date"])
        for item in calendar.get("extraordinary_non_trading_dates", [])
        if isinstance(item, dict) and item.get("date")
    )

    def is_trading_day(value: date) -> bool:
        return value.weekday() < 5 and value not in holidays

    def next_trading_day(value: date) -> date:
        candidate = value
        while not is_trading_day(candidate):
            candidate += timedelta(days=1)
        return candidate

    for observation in series:
        contract = str(observation.get("near_contract", ""))
        if (
            observation.get("expiry_calendar_status") != "future_unverified"
            or contract_month_index(contract) is None
            or int(contract[:4]) != year
        ):
            continue
        nominal = third_wednesday(int(contract[:4]), int(contract[4:]))
        adjusted = next_trading_day(nominal)
        current = parse_day(observation.get("date"), "資料日期")
        if current <= adjusted:
            trading_days = sum(
                is_trading_day(current + timedelta(days=offset))
                for offset in range(1, (adjusted - current).days + 1)
            )
        else:
            trading_days = -sum(
                is_trading_day(adjusted + timedelta(days=offset))
                for offset in range(1, (current - adjusted).days + 1)
            )
        observation["verified_last_trading_day"] = adjusted.isoformat()
        observation["expiry_calendar_status"] = (
            "official_schedule_nominal"
            if adjusted == nominal
            else "official_schedule_adjusted"
        )
        observation["trading_days_to_last_trading_day"] = trading_days


def official_calendar_is_trading_day(
    value: date,
    calendar: dict[str, Any],
) -> bool:
    """只依版本化官方日曆判斷指定日是否為排定交易日。"""
    if int(calendar.get("year", 0)) != value.year:
        raise CliError(
            4,
            "official_calendar_year_mismatch",
            "跨Session下一日曆日超出已驗證官方日曆年份",
        )
    holidays = {
        date.fromisoformat(item)
        for item in calendar.get("scheduled_non_trading_dates", [])
    }
    holidays.update(
        date.fromisoformat(item["date"])
        for item in calendar.get("extraordinary_non_trading_dates", [])
        if isinstance(item, dict) and item.get("date")
    )
    return value.weekday() < 5 and value not in holidays


def positive_float(value: Any) -> float | None:
    try:
        parsed = float(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def term_structure_series(
    rows: list[dict[str, Any]],
    session: str,
) -> list[dict[str, Any]]:
    """建立近次月曲線；選約與 Market CLI 相同，策略標記只接受日盤結算價。"""
    session_name = "position" if session == "day" else "after_market"
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row.get("trading_session") == session_name:
            grouped[str(row.get("date"))].append(row)

    series: list[dict[str, Any]] = []
    for trading_day, day_rows in sorted(grouped.items()):
        parsed_day = parse_day(trading_day, "資料日期")
        trade_month = parsed_day.year * 12 + parsed_day.month - 1
        eligible: list[dict[str, Any]] = []
        settlement_by_contract: dict[str, float] = {}
        open_by_contract: dict[str, float] = {}
        high_by_contract: dict[str, float] = {}
        low_by_contract: dict[str, float] = {}
        close_by_contract: dict[str, float] = {}
        for row in day_rows:
            contract = str(row.get("contract_date", ""))
            month_index = contract_month_index(contract)
            if month_index is None or month_index < trade_month:
                continue
            volume = positive_float(row.get("volume"))
            close = positive_float(row.get("close"))
            settlement = positive_float(row.get("settlement_price"))
            market_price = settlement if session == "day" and settlement else close
            if volume is None or market_price is None:
                continue
            if settlement is not None:
                settlement_by_contract[contract] = settlement
            open_price = positive_float(row.get("open"))
            if open_price is not None:
                open_by_contract[contract] = open_price
            high_price = positive_float(row.get("max", row.get("high")))
            if high_price is not None:
                high_by_contract[contract] = high_price
            low_price = positive_float(row.get("min", row.get("low")))
            if low_price is not None:
                low_by_contract[contract] = low_price
            if close is not None:
                close_by_contract[contract] = close
            eligible.append(
                {
                    "contract": contract,
                    "month_index": month_index,
                    "settlement": settlement,
                    "close": close,
                    "volume": volume,
                    "open_interest": positive_float(row.get("open_interest")),
                    "operational_contract_identity_verified": (
                        row.get("operational_session_evidence") is True
                    ),
                }
            )
        eligible.sort(key=lambda item: (item["month_index"], item["contract"]))
        observation: dict[str, Any] = {
            "date": trading_day,
            "complete": False,
            "incomplete_reason": None,
            "pair": None,
            "near_contract": None,
            "next_contract": None,
            "near_settlement": None,
            "next_settlement": None,
            "near_volume": None,
            "next_volume": None,
            "near_open_interest": None,
            "next_open_interest": None,
            "volume_ratio": None,
            "monthly_slope": None,
            "operational_contract_identity_verified": False,
            "settlement_by_contract": settlement_by_contract,
            "open_by_contract": open_by_contract,
            "high_by_contract": high_by_contract,
            "low_by_contract": low_by_contract,
            "close_by_contract": close_by_contract,
        }
        if len(eligible) < 2:
            observation["incomplete_reason"] = "insufficient_eligible_contracts"
            series.append(observation)
            continue
        near, next_contract = eligible[:2]
        observation.update(
            {
                "pair": (near["contract"], next_contract["contract"]),
                "near_contract": near["contract"],
                "next_contract": next_contract["contract"],
                "near_settlement": near["settlement"],
                "next_settlement": next_contract["settlement"],
                "near_volume": near["volume"],
                "next_volume": next_contract["volume"],
                "near_open_interest": near["open_interest"],
                "next_open_interest": next_contract["open_interest"],
                "volume_ratio": next_contract["volume"] / near["volume"],
                "operational_contract_identity_verified": bool(
                    near["operational_contract_identity_verified"]
                    and next_contract["operational_contract_identity_verified"]
                ),
            }
        )
        month_gap = int(next_contract["month_index"] - near["month_index"])
        if month_gap != 1:
            observation["incomplete_reason"] = "non_adjacent_contract_months"
        elif (
            near["settlement"] is None or next_contract["settlement"] is None
        ) and not observation["operational_contract_identity_verified"]:
            observation["incomplete_reason"] = "settlement_price_missing"
        else:
            observation["complete"] = True
            if near["settlement"] is not None and next_contract["settlement"] is not None:
                observation["monthly_slope"] = (
                    next_contract["settlement"] / near["settlement"] - 1
                )
        series.append(observation)
    return series


def moving_average(values: list[float], end: int, window: int) -> float | None:
    if end + 1 < window:
        return None
    return sum(values[end - window + 1 : end + 1]) / window


def rolling_standard_deviation(
    values: list[float],
    end: int,
    window: int,
) -> float | None:
    if end + 1 < window:
        return None
    sample = values[end - window + 1 : end + 1]
    if len(sample) < 2:
        return None
    return statistics.stdev(sample)


def trailing_channel(
    series: list[dict[str, Any]],
    end: int,
    window: int,
) -> tuple[float | None, float | None]:
    """回傳不含訊號日的前期最高／最低價通道。"""
    if window <= 0 or end < window:
        return None, None
    sample = series[end - window : end]
    if len(sample) != window or any(
        row.get("high") is None or row.get("low") is None for row in sample
    ):
        return None, None
    return (
        max(float(row["high"]) for row in sample),
        min(float(row["low"]) for row in sample),
    )


def true_range(series: list[dict[str, Any]], index: int) -> float | None:
    """只使用 index 當日已完成 OHLC 與前一日收盤。"""
    if index <= 0:
        return None
    row = series[index]
    high = row.get("high")
    low = row.get("low")
    previous_close = series[index - 1].get("close")
    if high is None or low is None or previous_close is None:
        return None
    return max(
        float(high) - float(low),
        abs(float(high) - float(previous_close)),
        abs(float(low) - float(previous_close)),
    )


def average_true_range(
    series: list[dict[str, Any]],
    end: int,
    window: int,
) -> float | None:
    """ATR 可包含訊號日，但不會讀取訊號日之後的資料。"""
    if window <= 0 or end < window:
        return None
    values = [
        true_range(series, index)
        for index in range(end - window + 1, end + 1)
    ]
    if len(values) != window or any(value is None for value in values):
        return None
    return statistics.mean(float(value) for value in values)


def percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    lower = math.floor(position)
    upper = math.ceil(position)
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1 - weight) + ordered[upper] * weight


def tag_regimes(
    series: list[dict[str, Any]],
    spec: dict[str, Any],
) -> list[dict[str, Any]]:
    dimensions = spec.get("dimensions", {})
    direction_spec = dimensions.get("direction", {})
    volatility_spec = dimensions.get("volatility", {})
    sma_window = int(direction_spec.get("close_sma_window", 0))
    return_lookback = int(direction_spec.get("return_lookback", 0))
    bull_minimum = float(direction_spec.get("bull", {}).get("minimum_return", 0))
    bear_maximum = float(direction_spec.get("bear", {}).get("maximum_return", 0))
    realized_window = int(volatility_spec.get("realized_window", 0))
    annualization = int(volatility_spec.get("annualization_periods", 0))
    reference_window = int(volatility_spec.get("trailing_reference_window", 0))
    low_fraction = float(volatility_spec.get("low_percentile", -1))
    high_fraction = float(volatility_spec.get("high_percentile", -1))
    if (
        sma_window <= 1
        or return_lookback <= 0
        or realized_window <= 1
        or annualization <= 0
        or reference_window <= 1
        or not 0 <= low_fraction < high_fraction <= 1
        or volatility_spec.get("reference_includes_current") is not False
    ):
        raise CliError(4, "regime_spec_invalid", "Regime Specification 的歷史分類參數無效")

    closes = [row["close"] for row in series]
    daily_returns: list[float | None] = [None]
    for index in range(1, len(closes)):
        previous = closes[index - 1]
        daily_returns.append(closes[index] / previous - 1 if previous else None)

    realized_volatility: list[float | None] = []
    for index in range(len(series)):
        window = daily_returns[index - realized_window + 1 : index + 1]
        if (
            index < realized_window
            or len(window) != realized_window
            or any(value is None for value in window)
        ):
            realized_volatility.append(None)
        else:
            realized_volatility.append(
                statistics.stdev(value for value in window if value is not None)
                * math.sqrt(annualization)
            )

    tags = []
    for index, row in enumerate(series):
        direction = "uncertain"
        sma = moving_average(closes, index, sma_window)
        trailing_return = (
            closes[index] / closes[index - return_lookback] - 1
            if index >= return_lookback and closes[index - return_lookback]
            else None
        )
        if sma is not None and trailing_return is not None:
            if closes[index] > sma and trailing_return >= bull_minimum:
                direction = "Bull"
            elif closes[index] < sma and trailing_return <= bear_maximum:
                direction = "Bear"
            else:
                direction = "Sideway"

        volatility = "uncertain"
        current_volatility = realized_volatility[index]
        prior_values = [
            value
            for value in realized_volatility[max(0, index - reference_window) : index]
            if value is not None
        ]
        low_boundary = None
        high_boundary = None
        if current_volatility is not None and len(prior_values) == reference_window:
            low_boundary = percentile(prior_values, low_fraction)
            high_boundary = percentile(prior_values, high_fraction)
            if current_volatility <= low_boundary:
                volatility = "Low"
            elif current_volatility >= high_boundary:
                volatility = "High"
            else:
                volatility = "Normal"

        tags.append(
            {
                "date": row["date"],
                "direction": direction,
                "volatility": volatility,
                "evidence": {
                    "close": closes[index],
                    "direction_sma": sma,
                    "trailing_return": trailing_return,
                    "realized_volatility": current_volatility,
                    "low_volatility_boundary": low_boundary,
                    "high_volatility_boundary": high_boundary,
                },
            }
        )
    return tags


def regime_position(
    raw_position: int,
    tag: dict[str, Any],
    eligibility: dict[str, Any],
) -> tuple[int, bool, str]:
    for rule in eligibility.get("applicable", []):
        volatility_values = rule.get("volatility", [])
        if (
            tag["direction"] == rule.get("direction")
            and tag["volatility"] in volatility_values
        ):
            canonical = rule.get("allowed_positions")
            legacy = rule.get("allowed_position")
            if canonical is not None:
                if (
                    not isinstance(canonical, list)
                    or len(canonical) != 1
                    or canonical[0] not in {"long", "short"}
                ):
                    raise CliError(
                        4,
                        "regime_eligibility_invalid",
                        "Directional Regime Gate 必須只允許單一方向",
                    )
                allowed_position = canonical[0]
            else:
                allowed_position = legacy
            if legacy is not None and legacy != allowed_position:
                raise CliError(
                    4,
                    "regime_eligibility_invalid",
                    "Regime 方向欄位互相衝突",
                )
            if allowed_position not in {"long", "short"}:
                raise CliError(
                    4,
                    "regime_eligibility_invalid",
                    "Directional Regime Gate 缺少允許方向",
                )
            expected = 1 if allowed_position == "long" else -1
            if raw_position == expected:
                return expected, True, "regime_and_signal_match"
            return 0, True, "signal_conflicts_with_regime"
    return 0, False, "regime_not_applicable"


def mean_reversion_regime_applicable(
    tag: dict[str, Any],
    eligibility: dict[str, Any],
) -> bool:
    for rule in eligibility.get("applicable", []):
        if (
            tag["direction"] == rule.get("direction")
            and tag["volatility"] in rule.get("volatility", [])
            and {"long", "short"}.issubset(set(rule.get("allowed_positions", [])))
        ):
            return True
    return False


def mean_reversion_decision(
    previous_position: int,
    holding_periods: int,
    z_score: float | None,
    regime_applicable: bool,
    *,
    entry_z: float,
    exit_z: float,
    stop_z: float,
    max_holding_days: int,
) -> tuple[int, str]:
    """依已凍結的優先序產生下一期間部位；退出當期不允許反手。"""
    if previous_position:
        if not regime_applicable:
            return 0, "regime_exit"
        if z_score is None:
            return 0, "data_unavailable_exit"
        if abs(z_score) >= stop_z:
            return 0, "stop_exit"
        if abs(z_score) <= exit_z:
            return 0, "mean_exit"
        if holding_periods >= max_holding_days:
            return 0, "max_holding_exit"
        return previous_position, "hold"
    if not regime_applicable or z_score is None:
        return 0, "cash"
    if abs(z_score) >= stop_z:
        return 0, "stop_boundary_cash"
    if z_score <= -entry_z:
        return 1, "long_entry"
    if z_score >= entry_z:
        return -1, "short_entry"
    return 0, "cash"


def confirmed_reversion_transition(
    previous_position: int,
    holding_periods: int,
    armed_direction: int,
    armed_age: int,
    z_score: float | None,
    regime_applicable: bool,
    regime_streak: int,
    *,
    minimum_regime_days: int,
    arm_z: float,
    confirmation_z: float,
    exit_z: float,
    stop_z: float,
    arm_expiry_days: int,
    max_holding_days: int,
) -> tuple[int, int, int, str]:
    """產生下一期部位與 armed state；同一期只允許一個狀態事件。"""
    if previous_position:
        if armed_direction:
            raise CliError(7, "trade_state_invalid", "持倉與 armed state 不得同時存在")
        if not regime_applicable:
            return 0, 0, 0, "regime_exit"
        if z_score is None:
            return 0, 0, 0, "data_unavailable_exit"
        if abs(z_score) >= stop_z:
            return 0, 0, 0, "stop_exit"
        if abs(z_score) <= exit_z:
            return 0, 0, 0, "mean_exit"
        if holding_periods >= max_holding_days:
            return 0, 0, 0, "max_holding_exit"
        return previous_position, 0, 0, "hold"

    if armed_direction:
        if not regime_applicable:
            return 0, 0, 0, "regime_arm_cancel"
        if z_score is None:
            return 0, 0, 0, "data_unavailable_arm_cancel"
        if abs(z_score) >= stop_z:
            return 0, 0, 0, "stop_boundary_arm_cancel"
        if armed_age >= arm_expiry_days:
            return 0, 0, 0, "arm_expired"
        if armed_direction == 1:
            if z_score >= -exit_z:
                return 0, 0, 0, "mean_cross_arm_cancel"
            if z_score >= -confirmation_z:
                return 1, 0, 0, "long_confirmed_entry"
        else:
            if z_score <= exit_z:
                return 0, 0, 0, "mean_cross_arm_cancel"
            if z_score <= confirmation_z:
                return -1, 0, 0, "short_confirmed_entry"
        return 0, armed_direction, armed_age + 1, "armed_wait"

    if (
        not regime_applicable
        or z_score is None
        or regime_streak < minimum_regime_days
    ):
        return 0, 0, 0, "cash"
    if abs(z_score) >= stop_z:
        return 0, 0, 0, "stop_boundary_cash"
    if z_score <= -arm_z:
        return 0, 1, 0, "long_armed"
    if z_score >= arm_z:
        return 0, -1, 0, "short_armed"
    return 0, 0, 0, "cash"


def validate_parameter_space(
    strategy: dict[str, Any],
    parameters: dict[str, int | float],
) -> None:
    parameter_space = strategy.get("parameter_space")
    if not isinstance(parameter_space, dict):
        raise CliError(4, "parameter_space_invalid", "Strategy 缺少參數空間")
    for name, value in parameters.items():
        allowed = parameter_space.get(name)
        if not isinstance(allowed, list) or not any(
            math.isclose(float(value), float(item), rel_tol=0, abs_tol=1e-12)
            for item in allowed
        ):
            raise CliError(2, "parameter_outside_frozen_space", f"{name} 不在凍結參數空間")


def validate_confirmed_reversion_constraints(
    *,
    exit_z: float,
    confirmation_z: float,
    arm_z: float,
    stop_z: float,
) -> None:
    if not 0 <= exit_z < confirmation_z < arm_z < stop_z:
        raise CliError(
            2,
            "parameter_constraint_failed",
            "Confirmed Reversion 必須符合 exit_z < confirmation_z < arm_z < stop_z",
        )


def validate_confirmed_reversion_declaration(strategy: dict[str, Any]) -> None:
    constraints = strategy.get("parameter_constraints")
    required = "exit_z < confirmation_z < arm_z < stop_z"
    if not isinstance(constraints, list) or required not in constraints:
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Strategy 缺少 Confirmed Reversion 凍結參數限制",
        )


def breakout_regime_direction(
    tag: dict[str, Any],
    eligibility: dict[str, Any],
) -> int:
    """依 Candidate 的兩維 Regime 權限回傳允許方向。"""
    for rule in eligibility.get("applicable", []):
        if (
            tag["direction"] == rule.get("direction")
            and tag["volatility"] in rule.get("volatility", [])
        ):
            allowed = set(rule.get("allowed_positions", []))
            if allowed == {"long"}:
                return 1
            if allowed == {"short"}:
                return -1
            raise CliError(
                4,
                "regime_eligibility_invalid",
                "Breakout 適用 Regime 必須只允許單一方向",
            )
    return 0


def validate_breakout_declaration(strategy: dict[str, Any]) -> None:
    constraints = strategy.get("parameter_constraints")
    required = "exit_lookback < entry_lookback"
    if not isinstance(constraints, list) or required not in constraints:
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Strategy 缺少 High-Volatility Breakout 凍結參數限制",
        )
    eligibility = strategy.get("regime_eligibility")
    if not isinstance(eligibility, dict):
        raise CliError(4, "regime_eligibility_invalid", "Strategy 缺少 Regime Eligibility")
    declared = {
        (
            rule.get("direction"),
            tuple(rule.get("volatility", [])),
            tuple(rule.get("allowed_positions", [])),
        )
        for rule in eligibility.get("applicable", [])
    }
    required_rules = {
        ("Bull", ("High",), ("long",)),
        ("Bear", ("High",), ("short",)),
    }
    if not required_rules.issubset(declared):
        raise CliError(
            4,
            "regime_eligibility_invalid",
            "Breakout 必須固定 Bull×High 僅多與 Bear×High 僅空",
        )


def breakout_transition(
    previous_position: int,
    holding_periods: int,
    close: float,
    entry_upper: float | None,
    entry_lower: float | None,
    exit_upper: float | None,
    exit_lower: float | None,
    atr: float | None,
    regime_direction: int,
    trailing_close: float | None,
    *,
    atr_stop_multiple: float,
    max_holding_days: int,
) -> tuple[int, float | None, str]:
    """產生下一期部位；持倉退出當期不允許反手。"""
    if previous_position not in (-1, 0, 1) or regime_direction not in (-1, 0, 1):
        raise CliError(7, "trade_state_invalid", "Breakout 部位或 Regime 方向無效")
    if previous_position:
        if trailing_close is None:
            raise CliError(7, "trade_state_invalid", "Breakout 持倉缺少追蹤價格")
        next_trailing = (
            max(trailing_close, close)
            if previous_position == 1
            else min(trailing_close, close)
        )
        if exit_upper is None or exit_lower is None or atr is None:
            return 0, None, "data_unavailable_exit"
        if previous_position == 1 and close < exit_lower:
            return 0, None, "exit_channel"
        if previous_position == -1 and close > exit_upper:
            return 0, None, "exit_channel"
        stop_price = (
            next_trailing - atr_stop_multiple * atr
            if previous_position == 1
            else next_trailing + atr_stop_multiple * atr
        )
        if previous_position == 1 and close <= stop_price:
            return 0, None, "atr_stop"
        if previous_position == -1 and close >= stop_price:
            return 0, None, "atr_stop"
        if holding_periods >= max_holding_days:
            return 0, None, "max_holding_exit"
        if regime_direction != previous_position:
            return 0, None, "regime_exit"
        return previous_position, next_trailing, "hold"

    if (
        regime_direction == 0
        or entry_upper is None
        or entry_lower is None
        or atr is None
    ):
        return 0, None, "cash"
    if regime_direction == 1 and close > entry_upper:
        return 1, close, "long_breakout_entry"
    if regime_direction == -1 and close < entry_lower:
        return -1, close, "short_breakout_entry"
    return 0, None, "cash"


def validate_term_structure_declaration(strategy: dict[str, Any]) -> None:
    directional = (
        strategy.get("engine_id") or strategy.get("strategy_id")
    ) == "tx-directional-carry"
    role = strategy.get("strategy_role")
    allowed_roles = {"return_seeking", "regime_specialist"}
    if role not in allowed_roles:
        raise CliError(
            4,
            "strategy_role_invalid",
            "Directional Carry 與 Calendar Spread Carry 只允許 return_seeking／regime_specialist",
        )
    constraints = strategy.get("parameter_constraints")
    required_constraints = {
        "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
        "lower_entry_percentile + upper_entry_percentile = 1",
        "lower_exit_percentile + upper_exit_percentile = 1",
        "所有滾動分位只使用訊號日前合格觀察",
        (
            "每日只能持有單一明確 near 契約，不以主力契約替換持有契約"
            if directional
            else "每個 Calendar Spread 固定一比一兩腿，不建立單邊裸露部位"
        ),
    }
    if not isinstance(constraints, list) or not required_constraints.issubset(
        set(constraints)
    ):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Strategy 缺少 Term-Structure Carry 凍結限制",
        )
    if strategy.get("product_spec") is not None and (
        "minimum_trading_days_to_expiry >= 1" not in constraints
    ):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "到期安全版 Strategy 缺少 minimum_trading_days_to_expiry 凍結限制",
        )
    eligibility = strategy.get("regime_eligibility")
    if not isinstance(eligibility, dict):
        raise CliError(4, "regime_eligibility_invalid", "Strategy 缺少 Regime Eligibility")
    declared = {
        (
            rule.get("direction"),
            tuple(rule.get("volatility", [])),
            frozenset(rule.get("allowed_positions", [])),
        )
        for rule in eligibility.get("applicable", [])
    }
    required_positions = (
        frozenset(("long", "short"))
        if directional
        else frozenset(("long_calendar_spread", "short_calendar_spread"))
    )
    if role == "return_seeking":
        for direction in ("Bull", "Bear", "Sideway"):
            if (direction, ("Low", "Normal", "High"), required_positions) not in declared:
                raise CliError(
                    4,
                    "regime_eligibility_invalid",
                    "Return-seeking Term-Structure Carry 必須固定涵蓋所有確定的兩維 Regime",
                )
    else:
        applicable = eligibility.get("applicable")
        prohibited = eligibility.get("prohibited")
        valid_directions = {"Bull", "Bear", "Sideway"}
        valid_volatilities = {"Low", "Normal", "High"}
        specialist_valid = (
            isinstance(applicable, list)
            and bool(applicable)
            and all(
                isinstance(rule, dict)
                and rule.get("direction") in valid_directions
                and isinstance(rule.get("volatility"), list)
                and bool(rule["volatility"])
                and set(rule["volatility"]).issubset(valid_volatilities)
                and required_positions.issubset(
                    set(rule.get("allowed_positions", []))
                )
                for rule in applicable
            )
            and isinstance(prohibited, dict)
            and "uncertain" in set(prohibited.get("direction", []))
            and "uncertain" in set(prohibited.get("volatility", []))
            and eligibility.get("signal_conflict_result") == "cash"
            and eligibility.get("no_matching_regime_result") == "cash"
        )
        if not specialist_valid:
            raise CliError(
                4,
                "regime_eligibility_invalid",
                "Regime Specialist 必須事前聲明非空適用狀態、uncertain禁令與現金退路",
            )


def validate_prior_day_intraday_declaration(strategy: dict[str, Any]) -> None:
    if strategy.get("strategy_role") != "regime_specialist":
        raise CliError(
            4,
            "strategy_role_invalid",
            "Prior-Day Carry Intraday 必須是 regime_specialist",
        )
    constraints = strategy.get("parameter_constraints")
    required = {
        "lower_entry_percentile < upper_entry_percentile",
        "lower_entry_percentile + upper_entry_percentile = 1",
        "minimum_reference_observations <= reference_observations",
        "minimum_trading_days_to_expiry >= 1",
        "所有滾動分位只使用訊號日前合格觀察",
        "每筆部位只存在於下一個完整日盤，日盤收盤後部位必須為零",
        "日內損益只使用訊號日明確 near 契約在執行日的 open 與 close",
    }
    if not isinstance(constraints, list) or not required.issubset(set(constraints)):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Prior-Day Carry Intraday 缺少凍結限制",
        )
    eligibility = strategy.get("regime_eligibility")
    prohibited = eligibility.get("prohibited") if isinstance(eligibility, dict) else None
    if (
        not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not all(
            isinstance(rule, dict)
            and rule.get("direction") in {"Bull", "Bear", "Sideway"}
            and isinstance(rule.get("volatility"), list)
            and bool(rule["volatility"])
            and set(rule["volatility"]).issubset({"Low", "Normal", "High"})
            and {"long", "short"}.issubset(set(rule.get("allowed_positions", [])))
            for rule in eligibility["applicable"]
        )
        or not isinstance(prohibited, dict)
        or "uncertain" not in set(prohibited.get("direction", []))
        or "uncertain" not in set(prohibited.get("volatility", []))
        or eligibility.get("signal_conflict_result") != "cash"
        or eligibility.get("no_matching_regime_result") != "cash"
    ):
        raise CliError(
            4,
            "regime_eligibility_invalid",
            "Prior-Day Carry Intraday 必須聲明確定Regime、雙向能力、uncertain禁令與現金退路",
        )


def validate_prior_day_intraday_constraints(
    *,
    lower_entry: float,
    upper_entry: float,
) -> None:
    if not (
        0 <= lower_entry < upper_entry <= 1
        and math.isclose(lower_entry + upper_entry, 1.0, abs_tol=1e-12)
    ):
        raise CliError(
            2,
            "parameter_constraint_failed",
            "Prior-Day Carry Intraday 進場分位必須對稱且由低到高",
        )


def validate_price_shock_intraday_declaration(strategy: dict[str, Any]) -> None:
    if strategy.get("strategy_role") != "regime_specialist":
        raise CliError(
            4,
            "strategy_role_invalid",
            "Price-Shock Intraday Reversal 必須是 regime_specialist",
        )
    constraints = strategy.get("parameter_constraints")
    required = {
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
    }
    if not isinstance(constraints, list) or not required.issubset(set(constraints)):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Price-Shock Intraday Reversal 缺少凍結限制",
        )
    eligibility = strategy.get("regime_eligibility")
    prohibited = eligibility.get("prohibited") if isinstance(eligibility, dict) else None
    if (
        not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not all(
            isinstance(rule, dict)
            and rule.get("direction") in {"Bull", "Bear", "Sideway"}
            and isinstance(rule.get("volatility"), list)
            and bool(rule["volatility"])
            and set(rule["volatility"]).issubset({"Low", "Normal", "High"})
            and {"long", "short"}.issubset(set(rule.get("allowed_positions", [])))
            for rule in eligibility["applicable"]
        )
        or not isinstance(prohibited, dict)
        or "uncertain" not in set(prohibited.get("direction", []))
        or "uncertain" not in set(prohibited.get("volatility", []))
        or eligibility.get("signal_conflict_result") != "cash"
        or eligibility.get("no_matching_regime_result") != "cash"
    ):
        raise CliError(
            4,
            "regime_eligibility_invalid",
            "Price-Shock Intraday Reversal 必須聲明確定Regime、雙向能力、uncertain禁令與現金退路",
        )


def validate_price_shock_night_declaration(strategy: dict[str, Any]) -> None:
    """驗證日盤衝擊到同交易日夜盤反轉的事前邊界。"""
    if strategy.get("strategy_role") != "regime_specialist":
        raise CliError(
            4,
            "strategy_role_invalid",
            "Price-Shock Night Reversal 必須是 regime_specialist",
        )
    constraints = strategy.get("parameter_constraints")
    required = {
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
    }
    if not isinstance(constraints, list) or not required.issubset(set(constraints)):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Price-Shock Night Reversal 缺少凍結限制",
        )
    eligibility = strategy.get("regime_eligibility")
    prohibited = eligibility.get("prohibited") if isinstance(eligibility, dict) else None
    if (
        not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not all(
            isinstance(rule, dict)
            and rule.get("direction") in {"Bull", "Bear", "Sideway"}
            and isinstance(rule.get("volatility"), list)
            and bool(rule["volatility"])
            and set(rule["volatility"]).issubset({"Low", "Normal", "High"})
            and {"long", "short"}.issubset(set(rule.get("allowed_positions", [])))
            for rule in eligibility["applicable"]
        )
        or not isinstance(prohibited, dict)
        or "uncertain" not in set(prohibited.get("direction", []))
        or "uncertain" not in set(prohibited.get("volatility", []))
        or eligibility.get("signal_conflict_result") != "cash"
        or eligibility.get("no_matching_regime_result") != "cash"
    ):
        raise CliError(
            4,
            "regime_eligibility_invalid",
            "Price-Shock Night Reversal 必須聲明確定Regime、雙向能力、uncertain禁令與現金退路",
        )


def validate_price_shock_cross_session_declaration(
    strategy: dict[str, Any],
) -> None:
    """驗證日盤衝擊反轉跨夜盤、閉市區間與下一日盤的事前邊界。"""
    if strategy.get("strategy_role") != "regime_specialist":
        raise CliError(
            4,
            "strategy_role_invalid",
            "Price-Shock Cross-Session Reversal 必須是 regime_specialist",
        )
    constraints = strategy.get("parameter_constraints")
    required = {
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
    }
    if not isinstance(constraints, list) or not required.issubset(set(constraints)):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Price-Shock Cross-Session Reversal 缺少凍結限制",
        )
    eligibility = strategy.get("regime_eligibility")
    prohibited = eligibility.get("prohibited") if isinstance(eligibility, dict) else None
    if (
        not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not all(
            isinstance(rule, dict)
            and rule.get("direction") in {"Bull", "Bear", "Sideway"}
            and isinstance(rule.get("volatility"), list)
            and bool(rule["volatility"])
            and set(rule["volatility"]).issubset({"Low", "Normal", "High"})
            and {"long", "short"}.issubset(set(rule.get("allowed_positions", [])))
            for rule in eligibility["applicable"]
        )
        or not isinstance(prohibited, dict)
        or "uncertain" not in set(prohibited.get("direction", []))
        or "uncertain" not in set(prohibited.get("volatility", []))
        or eligibility.get("signal_conflict_result") != "cash"
        or eligibility.get("no_matching_regime_result") != "cash"
    ):
        raise CliError(
            4,
            "regime_eligibility_invalid",
            "Price-Shock Cross-Session Reversal 必須聲明確定Regime、雙向能力、uncertain禁令與現金退路",
        )


def validate_price_shock_intraday_constraints(
    *,
    shock_percentile: float,
    atr_lookback: int,
    minimum_true_range_atr_ratio: float,
) -> None:
    if not (
        0 < shock_percentile < 1
        and atr_lookback >= 2
        and minimum_true_range_atr_ratio > 0
    ):
        raise CliError(
            2,
            "parameter_constraint_failed",
            "Price-Shock Intraday Reversal 分位、ATR與波幅比參數無效",
        )


def validate_day_flat_feature_declaration(strategy: dict[str, Any]) -> None:
    if strategy.get("strategy_role") != "regime_specialist":
        raise CliError(
            4,
            "strategy_role_invalid",
            "Day-Flat Feature research must be a regime_specialist",
        )
    constraints = strategy.get("parameter_constraints")
    if not isinstance(constraints, list) or not DAY_FLAT_FEATURE_CONSTRAINTS.issubset(
        {str(item) for item in constraints}
    ):
        raise CliError(
            4,
            "parameter_constraints_invalid",
            "Day-Flat Feature research is missing frozen safety constraints",
        )
    eligibility = strategy.get("regime_eligibility")
    prohibited = eligibility.get("prohibited") if isinstance(eligibility, dict) else None
    if (
        not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
        or not all(
            isinstance(rule, dict)
            and rule.get("direction") in {"Bull", "Bear", "Sideway"}
            and isinstance(rule.get("volatility"), list)
            and bool(rule["volatility"])
            and set(rule["volatility"]).issubset({"Low", "Normal", "High"})
            and isinstance(rule.get("allowed_positions"), list)
            and bool(rule["allowed_positions"])
            and set(rule["allowed_positions"]).issubset({"long", "short"})
            for rule in eligibility["applicable"]
        )
        or not isinstance(prohibited, dict)
        or "uncertain" not in set(prohibited.get("direction", []))
        or "uncertain" not in set(prohibited.get("volatility", []))
        or eligibility.get("signal_conflict_result") != "cash"
        or eligibility.get("no_matching_regime_result") != "cash"
    ):
        raise CliError(
            4,
            "regime_eligibility_invalid",
            "Day-Flat Feature research requires explicit regimes, one or both declared directions, and cash fallback",
        )


def day_flat_allowed_positions(
    tag: dict[str, Any],
    eligibility: dict[str, Any],
) -> frozenset[str] | None:
    """Return the predeclared exposure directions for one applicable regime."""
    if tag.get("direction") == "uncertain" or tag.get("volatility") == "uncertain":
        return None
    for rule in eligibility.get("applicable", []):
        if (
            tag.get("direction") == rule.get("direction")
            and tag.get("volatility") in rule.get("volatility", [])
        ):
            return frozenset(str(item) for item in rule.get("allowed_positions", []))
    return None


def validate_day_flat_feature_constraints(
    *,
    signal_family: str,
    signal_direction: str,
    entry_percentile: float,
    volume_lookback: int,
    minimum_volume_ratio: float,
) -> None:
    if (
        signal_family not in SIGNAL_FAMILIES
        or signal_direction not in SIGNAL_DIRECTIONS
        or not 0 < entry_percentile < 1
        or volume_lookback < 2
        or minimum_volume_ratio < 1
    ):
        raise CliError(
            2,
            "parameter_constraint_failed",
            "Day-Flat Feature family, direction, percentile, or volume settings are invalid",
        )


def validate_term_structure_constraints(
    *,
    lower_entry: float,
    upper_entry: float,
    lower_exit: float,
    upper_exit: float,
) -> None:
    if not (
        0 <= lower_entry < lower_exit < upper_exit < upper_entry <= 1
        and math.isclose(lower_entry + upper_entry, 1.0, abs_tol=1e-12)
        and math.isclose(lower_exit + upper_exit, 1.0, abs_tol=1e-12)
    ):
        raise CliError(
            2,
            "parameter_constraint_failed",
            "Term-Structure Carry 分位必須對稱且依序排列",
        )


def term_structure_regime_applicable(
    tag: dict[str, Any],
    eligibility: dict[str, Any],
    *,
    directional: bool = False,
) -> bool:
    if tag["direction"] == "uncertain" or tag["volatility"] == "uncertain":
        return False
    required = (
        {"long", "short"}
        if directional
        else {"long_calendar_spread", "short_calendar_spread"}
    )
    for rule in eligibility.get("applicable", []):
        if (
            tag["direction"] == rule.get("direction")
            and tag["volatility"] in rule.get("volatility", [])
            and required.issubset(set(rule.get("allowed_positions", [])))
        ):
            return True
    return False


def term_structure_transition(
    previous_position: int,
    holding_periods: int,
    *,
    slope: float | None,
    lower_entry_boundary: float | None,
    upper_entry_boundary: float | None,
    lower_exit_boundary: float | None,
    upper_exit_boundary: float | None,
    curve_eligible: bool,
    regime_applicable: bool,
    pair_changed: bool,
    max_holding_days: int,
    expiry_safe: bool = True,
) -> tuple[int, str]:
    """產生下一期 Calendar Spread 部位；退出與 pair change 當期不反手。"""
    if previous_position not in (-1, 0, 1):
        raise CliError(7, "trade_state_invalid", "Calendar Spread 部位無效")
    boundaries_ready = all(
        value is not None
        for value in (
            lower_entry_boundary,
            upper_entry_boundary,
            lower_exit_boundary,
            upper_exit_boundary,
        )
    )
    if previous_position:
        if not expiry_safe:
            return 0, "expiry_safety_exit"
        if pair_changed:
            return 0, "contract_pair_change_exit"
        if not curve_eligible or slope is None:
            return 0, "liquidity_or_curve_exit"
        if not regime_applicable:
            return 0, "regime_exit"
        if not boundaries_ready:
            return 0, "reference_unavailable_exit"
        if holding_periods >= max_holding_days:
            return 0, "max_holding_exit"
        if previous_position == 1 and slope >= float(lower_exit_boundary):
            return 0, "curve_convergence_exit"
        if previous_position == -1 and slope <= float(upper_exit_boundary):
            return 0, "curve_convergence_exit"
        return previous_position, "hold"

    if not expiry_safe:
        return 0, "expiry_safety_cash"
    if pair_changed:
        return 0, "contract_pair_change_cash"
    if not curve_eligible or slope is None:
        return 0, "liquidity_or_curve_cash"
    if not regime_applicable:
        return 0, "regime_cash"
    if not boundaries_ready:
        return 0, "reference_warmup_cash"
    if slope <= float(lower_entry_boundary):
        return 1, "long_calendar_spread_entry"
    if slope >= float(upper_entry_boundary):
        return -1, "short_calendar_spread_entry"
    return 0, "cash"


def max_drawdown(returns: list[float]) -> float:
    equity = 1.0
    peak = 1.0
    drawdown = 0.0
    for value in returns:
        equity *= 1 + value
        peak = max(peak, equity)
        drawdown = min(drawdown, equity / peak - 1)
    return drawdown


def run_trend(
    series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    fast = int(config.get("fast_window", 0))
    slow = int(config.get("slow_window", 0))
    comparison_warmup = int(config.get("comparison_warmup", slow))
    max_holding_days = int(config.get("max_holding_days", 0))
    expiry_safety_enabled = strategy.get("product_spec") is not None
    minimum_expiry_days = (
        int(config.get("minimum_trading_days_to_expiry", 0))
        if expiry_safety_enabled
        else None
    )
    cost = float(config.get("cost_points_per_side", 0))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 200))
    if (
        fast <= 1
        or slow <= fast
        or comparison_warmup < slow
        or max_holding_days <= 0
        or (
            expiry_safety_enabled
            and (minimum_expiry_days is None or minimum_expiry_days < 1)
        )
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "回測參數無效")
    if len(series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "回測資料不足")
    parameters = {
        "fast_window": fast,
        "slow_window": slow,
        "max_holding_days": max_holding_days,
    }
    if expiry_safety_enabled:
        parameters["minimum_trading_days_to_expiry"] = int(minimum_expiry_days)
    validate_parameter_space(strategy, parameters)
    evaluation_start = parse_day(
        config.get("evaluation_start_date", series[comparison_warmup - 1]["date"]),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", series[-1]["date"]),
        "評估結束日期",
    )
    closes = [row["close"] for row in series]
    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    turnover = 0
    previous_position = 0
    held_contract: str | None = None
    holding_periods = 0
    open_trade: dict[str, Any] | None = None
    round_trip_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    regime_tags = tag_regimes(series, regime_spec) if regime_spec is not None else None
    eligibility = strategy.get("regime_eligibility")
    if regime_tags is not None and not isinstance(eligibility, dict):
        raise CliError(4, "regime_eligibility_invalid", "Strategy 缺少 Regime Eligibility")
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
            "round_trips": 0,
            "long_round_trips": 0,
            "short_round_trips": 0,
            "trade_pnl_points": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_exposure_observations = 0
    uncertain_observations = 0
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(series) - 1)
        if evaluation_start <= parse_day(series[index]["date"], "資料日期")
        and parse_day(series[index + 1]["date"], "資料日期") <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定評估期間沒有資料")

    def prices_for(index: int) -> dict[str, float]:
        observation = series[index]
        values = observation.get("close_by_contract")
        if isinstance(values, dict):
            return {
                str(contract): float(value)
                for contract, value in values.items()
                if value not in (None, "")
            }
        return {str(observation["contract"]): float(observation["close"])}

    def complete_trade(
        *,
        exit_date: str,
        exit_price: float,
        exit_reason: str,
    ) -> None:
        nonlocal open_trade
        if open_trade is None:
            raise CliError(7, "trade_state_invalid", "Trend 持倉缺少進場紀錄")
        open_trade.update(
            {
                "exit_date": exit_date,
                "exit_price": exit_price,
                "holding_periods": holding_periods,
                "exit_reason": exit_reason,
                "exit_cost_points": cost,
                "total_cost_points": float(open_trade["entry_cost_points"]) + cost,
            }
        )
        open_trade["net_pnl_points"] = (
            float(open_trade["gross_pnl_points"])
            - float(open_trade["total_cost_points"])
        )
        open_trade["winning"] = open_trade["net_pnl_points"] > 0
        round_trip_log.append(open_trade)
        regime_key = open_trade.get("entry_regime_key")
        if regime_key is not None:
            bucket = regime_buckets[regime_key]
            bucket["round_trips"] += 1
            bucket[f"{open_trade['direction']}_round_trips"] += 1
            bucket["trade_pnl_points"].append(open_trade["net_pnl_points"])
        open_trade = None

    for index in eligible_indices:
        fast_ma = moving_average(closes, index, fast)
        slow_ma = moving_average(closes, index, slow)
        raw_position = 1 if fast_ma > slow_ma else (-1 if fast_ma < slow_ma else 0)
        tag = regime_tags[index] if regime_tags is not None else None
        if tag is not None:
            position, is_applicable, position_reason = regime_position(
                raw_position,
                tag,
                eligibility,
            )
        else:
            desired_position = raw_position
            is_applicable = True
            position_reason = "legacy_always_on"
        if tag is not None:
            desired_position = position

        selected_contract = str(series[index]["contract"])
        current_prices = prices_for(index)
        next_prices = prices_for(index + 1)
        expiry_safe = bool(
            not expiry_safety_enabled
            or (
                series[index].get("verified_last_trading_day") is not None
                and series[index].get("trading_days_to_last_trading_day") is not None
                and int(series[index]["trading_days_to_last_trading_day"])
                > int(minimum_expiry_days)
            )
        )
        from_position = previous_position
        from_contract = held_contract
        decision_reason = "cash"
        event_cost = 0.0
        exited_this_period = False

        if previous_position != 0:
            if held_contract is None or open_trade is None:
                raise CliError(7, "trade_state_invalid", "Trend 持倉狀態不完整")
            current_held_price = current_prices.get(held_contract)
            if current_held_price is None:
                raise CliError(
                    4,
                    "held_contract_price_missing",
                    "Trend 持有的明確契約缺少當日收盤價",
                    {
                        "valuation_date": series[index]["date"],
                        "held_contract": held_contract,
                        "available_close_contracts": sorted(current_prices),
                    },
                )
            exit_reason = None
            if selected_contract != held_contract:
                exit_reason = "contract_change_exit"
            elif not expiry_safe:
                exit_reason = "expiry_safety_exit"
            elif not is_applicable:
                exit_reason = "regime_exit"
            elif desired_position != previous_position:
                exit_reason = (
                    "trend_reversal_exit"
                    if raw_position != previous_position
                    else "regime_exit"
                )
            elif holding_periods >= max_holding_days:
                exit_reason = "max_holding_exit"
            if exit_reason is not None:
                complete_trade(
                    exit_date=str(series[index]["date"]),
                    exit_price=current_held_price,
                    exit_reason=exit_reason,
                )
                previous_position = 0
                held_contract = None
                holding_periods = 0
                event_cost = cost
                turnover += 1
                exited_this_period = True
                decision_reason = exit_reason
            else:
                decision_reason = "hold_long" if previous_position == 1 else "hold_short"

        if (
            previous_position == 0
            and not exited_this_period
            and desired_position != 0
            and expiry_safe
        ):
            entry_price = current_prices.get(selected_contract)
            if entry_price is None:
                raise CliError(4, "entry_contract_price_missing", "Trend 進場契約缺少收盤價")
            previous_position = desired_position
            held_contract = selected_contract
            holding_periods = 0
            event_cost = cost
            turnover += 1
            entry_regime_key = (
                f"{tag['direction']}|{tag['volatility']}" if tag is not None else None
            )
            open_trade = {
                "entry_date": str(series[index]["date"]),
                "direction": "long" if desired_position == 1 else "short",
                "position": desired_position,
                "contract": selected_contract,
                "entry_price": entry_price,
                "entry_cost_points": cost,
                "gross_pnl_points": 0.0,
                "entry_regime_key": entry_regime_key,
                "entry_regime_direction": tag["direction"] if tag is not None else None,
                "entry_regime_volatility": tag["volatility"] if tag is not None else None,
            }
            decision_reason = "long_entry" if desired_position == 1 else "short_entry"
        elif (
            previous_position == 0
            and not exited_this_period
            and desired_position != 0
            and not expiry_safe
        ):
            decision_reason = "expiry_safety_cash"

        position = previous_position
        gross_points = 0.0
        current_held_price = None
        next_held_price = None
        if position != 0:
            assert held_contract is not None and open_trade is not None
            current_held_price = current_prices.get(held_contract)
            next_held_price = next_prices.get(held_contract)
            if current_held_price is None or next_held_price is None:
                raise CliError(
                    4,
                    "held_contract_price_missing",
                    "Trend 持有的明確契約缺少下一期收盤價",
                    {
                        "valuation_date": series[index + 1]["date"],
                        "held_contract": held_contract,
                        "available_close_contracts": sorted(next_prices),
                    },
                )
            gross_points = position * (next_held_price - current_held_price)
            holding_periods += 1
            open_trade["gross_pnl_points"] += gross_points
        net_points = gross_points - event_cost
        normalization_price = current_held_price or float(series[index]["close"])
        normalized = net_points / normalization_price if normalization_price else 0
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        period_record = {
            "signal_date": series[index]["date"],
            "effective_to": series[index + 1]["date"],
            "from_position": from_position,
            "position": position,
            "selected_contract": selected_contract,
            "held_contract_before_signal": from_contract,
            "held_contract_after_signal": held_contract,
            "held_contract_close": current_held_price,
            "next_held_contract_close": next_held_price,
            "gross_pnl_points": gross_points,
            "cost_points": event_cost,
            "net_pnl_points": net_points,
            "raw_signal_position": raw_position,
            "decision_reason": decision_reason,
            "same_period_reversal": from_position * position == -1,
            "expiry_safe": expiry_safe,
            "verified_last_trading_day": series[index].get(
                "verified_last_trading_day"
            ),
            "trading_days_to_last_trading_day": series[index].get(
                "trading_days_to_last_trading_day"
            ),
        }
        if tag is not None:
            regime_key = f"{tag['direction']}|{tag['volatility']}"
            bucket = regime_buckets[regime_key]
            bucket["observations"] += 1
            bucket["applicable_observations"] += int(is_applicable)
            bucket["active_observations"] += int(position != 0)
            bucket["pnl_points"] += net_points
            bucket["returns"].append(normalized)
            applicable_observations += int(is_applicable)
            forbidden_exposure_observations += int(not is_applicable and position != 0)
            is_uncertain = (
                tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
            )
            uncertain_observations += int(is_uncertain)
            uncertain_exposure_observations += int(is_uncertain and position != 0)
            period_record.update(
                {
                    "regime_direction": tag["direction"],
                    "regime_volatility": tag["volatility"],
                    "regime_applicable": is_applicable,
                    "position_reason": position_reason,
                }
            )
        period_log.append(period_record)
    if previous_position:
        assert held_contract is not None
        final_index = eligible_indices[-1] + 1
        final_prices = prices_for(final_index)
        final_price = final_prices.get(held_contract)
        if final_price is None:
            raise CliError(
                4,
                "held_contract_price_missing",
                "Trend 樣本結束時持有契約缺少收盤價",
                {
                    "valuation_date": series[final_index]["date"],
                    "held_contract": held_contract,
                    "available_close_contracts": sorted(final_prices),
                },
            )
        complete_trade(
            exit_date=str(series[final_index]["date"]),
            exit_price=final_price,
            exit_reason="end_of_sample_exit",
        )
        turnover += 1
        pnl_points[-1] -= cost
        returns[-1] -= cost / final_price
        period_log[-1]["cost_points"] += cost
        period_log[-1]["net_pnl_points"] -= cost
        period_log[-1]["end_of_sample_exit"] = True
        previous_position = 0
        held_contract = None
        holding_periods = 0
    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    volatility = statistics.stdev(returns) * math.sqrt(annualization) if len(returns) > 1 else 0
    sharpe = (
        mean_return / statistics.stdev(returns) * math.sqrt(annualization)
        if len(returns) > 1 and statistics.stdev(returns) > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (1 + total_return) ** (1 / years) - 1 if years > 0 and total_return > -1 else None
    first_index = eligible_indices[0]
    last_index = eligible_indices[-1] + 1
    benchmark = closes[last_index] / closes[first_index] - 1
    regime_evidence = None
    if regime_tags is not None:
        regime_evidence = {
            "regime_spec_id": regime_spec.get("regime_spec_id"),
            "regime_spec_version": str(regime_spec.get("version")),
            "historical_decision_role": "回測證據，不取代 Market Agent 的每日最終判斷",
            "applicable_regime_observations": applicable_observations,
            "uncertain_regime_observations": uncertain_observations,
            "by_regime": {
                key: {
                    "observations": value["observations"],
                    "applicable_observations": value["applicable_observations"],
                    "active_observations": value["active_observations"],
                    "market_exposure_ratio": (
                        value["active_observations"] / value["observations"]
                    ),
                    "total_pnl_points": value["pnl_points"],
                    "total_return_price_normalized": (
                        math.prod(1 + item for item in value["returns"]) - 1
                    ),
                    "round_trips": value["round_trips"],
                    "long_round_trips": value["long_round_trips"],
                    "short_round_trips": value["short_round_trips"],
                    "win_rate": (
                        sum(item > 0 for item in value["trade_pnl_points"])
                        / value["round_trips"]
                        if value["round_trips"]
                        else None
                    ),
                    "best_trade_pnl_points": (
                        max(value["trade_pnl_points"])
                        if value["trade_pnl_points"]
                        else None
                    ),
                    "pnl_without_best_trade_points": (
                        sum(value["trade_pnl_points"])
                        - max(value["trade_pnl_points"])
                        if value["trade_pnl_points"]
                        else None
                    ),
                }
                for key, value in sorted(regime_buckets.items())
            },
        }
    long_trades = [item for item in round_trip_log if item["direction"] == "long"]
    short_trades = [item for item in round_trip_log if item["direction"] == "short"]
    exit_reason_counts = {
        reason: sum(item["exit_reason"] == reason for item in round_trip_log)
        for reason in (
            "trend_reversal_exit",
            "regime_exit",
            "max_holding_exit",
            "contract_change_exit",
            "end_of_sample_exit",
            "expiry_safety_exit",
        )
    }
    return {
        "sample": {
            "start": series[first_index]["date"],
            "end": series[last_index]["date"],
            "observations": len(returns),
        },
        "parameters": {
            "fast_window": fast,
            "slow_window": slow,
            "comparison_warmup": comparison_warmup,
            "max_holding_days": max_holding_days,
            "minimum_trading_days_to_expiry": minimum_expiry_days,
            "cost_points_per_side": cost,
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover,
            "signal_changes": sum(
                item["from_position"] != item["position"] for item in period_log
            ),
            "round_trips": len(round_trip_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "win_rate": (
                sum(item["winning"] for item in round_trip_log) / len(round_trip_log)
                if round_trip_log
                else None
            ),
            "average_holding_days": (
                statistics.mean(item["holding_periods"] for item in round_trip_log)
                if round_trip_log
                else None
            ),
            "positive_period_ratio": sum(value > 0 for value in pnl_points) / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions) / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": benchmark,
            "applicable_regime_observations": applicable_observations if regime_tags is not None else None,
            "applicable_regime_ratio": (
                applicable_observations / len(positions) if regime_tags is not None else None
            ),
            "forbidden_regime_exposure_ratio": (
                forbidden_exposure_observations / len(positions)
                if regime_tags is not None
                else None
            ),
            "uncertain_regime_ratio": (
                uncertain_observations / len(positions) if regime_tags is not None else None
            ),
            "uncertain_regime_exposure_ratio": (
                uncertain_exposure_observations / len(positions)
                if regime_tags is not None
                else None
            ),
        },
        "regime_evidence": regime_evidence,
        "exit_reason_counts": exit_reason_counts,
        "contract_integrity_evidence": {
            "explicit_contract_holding": True,
            "held_contract_substitutions": 0,
            "selected_contract_change_cash_periods": sum(
                item["decision_reason"] == "contract_change_exit" for item in period_log
            ),
            "same_period_reversals": sum(
                item["same_period_reversal"] for item in period_log
            ),
            "missing_held_contract_price_observations": 0,
            "end_of_sample_open_positions": 0,
            "expiry_safety_enabled": expiry_safety_enabled,
            "expiry_safety_cash_observations": sum(
                item["decision_reason"] == "expiry_safety_cash"
                for item in period_log
            ),
            "expiry_unsafe_exposure_observations": sum(
                not item["expiry_safe"] and item["position"] != 0
                for item in period_log
            ),
        },
        "period_log": period_log,
        "trade_log": round_trip_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "價格正規化報酬不是以保證金或完整帳戶權益計算的資金報酬",
            "換月時先退出原明確契約並保持一個計算區間現金，不把不同月份價格直接相減",
            "尚未執行樣本外、Walk Forward、參數穩定性或成本敏感度驗證",
            *(
                ["歷史 Regime 標記是規則化證據，不是 Market Agent 的每日最終判斷"]
                if regime_tags is not None
                else []
            ),
        ],
    }


def run_mean_reversion(
    series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "Mean Reversion 必須使用版本化 Regime")
    eligibility = strategy.get("regime_eligibility")
    if not isinstance(eligibility, dict):
        raise CliError(4, "regime_eligibility_invalid", "Strategy 缺少 Regime Eligibility")

    lookback = int(config.get("lookback", 0))
    entry_z = float(config.get("entry_z", 0))
    exit_z = float(config.get("exit_z", -1))
    stop_z = float(config.get("stop_z", 0))
    max_holding_days = int(config.get("max_holding_days", 0))
    comparison_warmup = int(config.get("comparison_warmup", lookback))
    cost = float(config.get("cost_points_per_side", 0))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 200))
    if (
        lookback <= 1
        or entry_z <= 0
        or exit_z < 0
        or exit_z >= entry_z
        or stop_z <= entry_z
        or max_holding_days <= 0
        or comparison_warmup < lookback
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "Mean Reversion 回測參數無效")
    validate_parameter_space(
        strategy,
        {
            "lookback": lookback,
            "entry_z": entry_z,
            "exit_z": exit_z,
            "stop_z": stop_z,
            "max_holding_days": max_holding_days,
        },
    )
    if len(series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "回測資料不足")

    evaluation_start = parse_day(
        config.get("evaluation_start_date", series[comparison_warmup - 1]["date"]),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", series[-1]["date"]),
        "評估結束日期",
    )
    closes = [row["close"] for row in series]
    regime_tags = tag_regimes(series, regime_spec)
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(series) - 1)
        if evaluation_start <= parse_day(series[index]["date"], "資料日期")
        and parse_day(series[index + 1]["date"], "資料日期") <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定評估期間沒有資料")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    trade_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    previous_position = 0
    holding_periods = 0
    turnover = 0
    open_trade: dict[str, Any] | None = None
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_exposure_observations = 0
    uncertain_observations = 0

    for index in eligible_indices:
        reference_mean = moving_average(closes, index, lookback)
        reference_deviation = rolling_standard_deviation(closes, index, lookback)
        z_score = (
            (closes[index] - reference_mean) / reference_deviation
            if reference_mean is not None
            and reference_deviation is not None
            and reference_deviation > 0
            else None
        )
        tag = regime_tags[index]
        is_applicable = mean_reversion_regime_applicable(tag, eligibility)
        position, decision_reason = mean_reversion_decision(
            previous_position,
            holding_periods,
            z_score,
            is_applicable,
            entry_z=entry_z,
            exit_z=exit_z,
            stop_z=stop_z,
            max_holding_days=max_holding_days,
        )
        change = abs(position - previous_position)
        if change > 1:
            raise CliError(7, "same_period_reversal", "Mean Reversion 不允許同期間反手")
        turnover += change
        gross_points = position * (closes[index + 1] - closes[index])
        net_points = gross_points - cost * change
        normalized = net_points / closes[index] if closes[index] else 0
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)

        regime_key = f"{tag['direction']}|{tag['volatility']}"
        bucket = regime_buckets[regime_key]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)
        applicable_observations += int(is_applicable)
        forbidden_exposure_observations += int(not is_applicable and position != 0)
        is_uncertain = tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)

        if change:
            trade_log.append(
                {
                    "signal_date": series[index]["date"],
                    "effective_to": series[index + 1]["date"],
                    "from_position": previous_position,
                    "to_position": position,
                    "turnover_sides": change,
                    "contract": series[index]["contract"],
                    "cost_points": cost * change,
                    "z_score": z_score,
                    "regime_direction": tag["direction"],
                    "regime_volatility": tag["volatility"],
                    "decision_reason": decision_reason,
                }
            )
        if previous_position == 0 and position != 0:
            open_trade = {
                "direction": "long" if position == 1 else "short",
                "entry_date": series[index]["date"],
                "entry_z_score": z_score,
                "holding_periods": 0,
                "net_pnl_points": 0.0,
            }
        if open_trade is not None:
            open_trade["net_pnl_points"] += net_points
            if position != 0:
                open_trade["holding_periods"] += 1
        if previous_position != 0 and position == 0:
            if open_trade is None:
                raise CliError(7, "trade_state_invalid", "平倉時找不到開倉狀態")
            open_trade.update(
                {
                    "exit_date": series[index]["date"],
                    "exit_z_score": z_score,
                    "exit_reason": decision_reason,
                    "winning": open_trade["net_pnl_points"] > 0,
                }
            )
            round_trip_log.append(open_trade)
            open_trade = None

        if position == 0:
            holding_periods = 0
        elif previous_position == position:
            holding_periods += 1
        else:
            holding_periods = 1
        previous_position = position

    if previous_position:
        closing_cost = cost * abs(previous_position)
        turnover += abs(previous_position)
        pnl_points[-1] -= closing_cost
        returns[-1] -= closing_cost / closes[eligible_indices[-1]]
        last_tag = regime_tags[eligible_indices[-1]]
        last_bucket = regime_buckets[f"{last_tag['direction']}|{last_tag['volatility']}"]
        last_bucket["pnl_points"] -= closing_cost
        last_bucket["returns"][-1] -= closing_cost / closes[eligible_indices[-1]]
        if open_trade is None:
            raise CliError(7, "trade_state_invalid", "樣本結束時找不到開倉狀態")
        open_trade["net_pnl_points"] -= closing_cost
        open_trade.update(
            {
                "exit_date": series[eligible_indices[-1] + 1]["date"],
                "exit_z_score": None,
                "exit_reason": "end_of_sample_exit",
                "winning": open_trade["net_pnl_points"] > 0,
            }
        )
        round_trip_log.append(open_trade)
        trade_log.append(
            {
                "signal_date": series[eligible_indices[-1] + 1]["date"],
                "effective_to": None,
                "from_position": previous_position,
                "to_position": 0,
                "turnover_sides": abs(previous_position),
                "contract": series[eligible_indices[-1] + 1]["contract"],
                "cost_points": closing_cost,
                "z_score": None,
                "regime_direction": last_tag["direction"],
                "regime_volatility": last_tag["volatility"],
                "decision_reason": "end_of_sample_exit",
            }
        )

    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    return_deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = return_deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / return_deviation * math.sqrt(annualization)
        if return_deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    first_index = eligible_indices[0]
    last_index = eligible_indices[-1] + 1
    long_round_trips = sum(item["direction"] == "long" for item in round_trip_log)
    short_round_trips = sum(item["direction"] == "short" for item in round_trip_log)
    stop_exits = sum(item["exit_reason"] == "stop_exit" for item in round_trip_log)
    regime_exits = sum(item["exit_reason"] == "regime_exit" for item in round_trip_log)
    round_trips = len(round_trip_log)
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代 Market Agent 的每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"] / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": (
                    math.prod(1 + item for item in value["returns"]) - 1
                ),
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    return {
        "sample": {
            "start": series[first_index]["date"],
            "end": series[last_index]["date"],
            "observations": len(returns),
        },
        "parameters": {
            "lookback": lookback,
            "entry_z": entry_z,
            "exit_z": exit_z,
            "stop_z": stop_z,
            "max_holding_days": max_holding_days,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover,
            "signal_changes": len(trade_log),
            "positive_period_ratio": sum(value > 0 for value in pnl_points) / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions) / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": closes[last_index] / closes[first_index] - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": (
                forbidden_exposure_observations / len(positions)
            ),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": (
                uncertain_exposure_observations / len(positions)
            ),
            "round_trips": round_trips,
            "long_round_trips": long_round_trips,
            "short_round_trips": short_round_trips,
            "win_rate": (
                sum(item["winning"] for item in round_trip_log) / round_trips
                if round_trips
                else None
            ),
            "average_holding_days": (
                statistics.mean(item["holding_periods"] for item in round_trip_log)
                if round_trips
                else None
            ),
            "stop_exit_ratio": stop_exits / round_trips if round_trips else None,
            "regime_exit_ratio": regime_exits / round_trips if round_trips else None,
        },
        "regime_evidence": regime_evidence,
        "trade_log": trade_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "價格正規化報酬不是以保證金或完整帳戶權益計算的資金報酬",
            "每日最大成交量契約換月可能造成非可交易跳動",
            "樣本結束仍持倉時，以最後評估日期收盤價計入單邊平倉成本",
            "尚未執行樣本外、Walk Forward、參數穩定性或成本敏感度驗證",
            "歷史 Regime 標記是規則化證據，不是 Market Agent 的每日最終判斷",
        ],
    }


def run_confirmed_reversion(
    series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "Confirmed Reversion 必須使用版本化 Regime")
    eligibility = strategy.get("regime_eligibility")
    if not isinstance(eligibility, dict):
        raise CliError(4, "regime_eligibility_invalid", "Strategy 缺少 Regime Eligibility")

    lookback = int(config.get("lookback", 0))
    minimum_regime_days = int(config.get("minimum_regime_days", 0))
    arm_z = float(config.get("arm_z", 0))
    confirmation_z = float(config.get("confirmation_z", 0))
    exit_z = float(config.get("exit_z", -1))
    stop_z = float(config.get("stop_z", 0))
    arm_expiry_days = int(config.get("arm_expiry_days", 0))
    max_holding_days = int(config.get("max_holding_days", 0))
    comparison_warmup = int(config.get("comparison_warmup", lookback))
    cost = float(config.get("cost_points_per_side", 0))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 200))
    if (
        lookback <= 1
        or minimum_regime_days <= 0
        or arm_expiry_days <= 0
        or max_holding_days <= 0
        or comparison_warmup < lookback
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "Confirmed Reversion 回測參數無效")
    validate_confirmed_reversion_declaration(strategy)
    validate_confirmed_reversion_constraints(
        exit_z=exit_z,
        confirmation_z=confirmation_z,
        arm_z=arm_z,
        stop_z=stop_z,
    )
    parameters = {
        "lookback": lookback,
        "minimum_regime_days": minimum_regime_days,
        "arm_z": arm_z,
        "confirmation_z": confirmation_z,
        "exit_z": exit_z,
        "stop_z": stop_z,
        "arm_expiry_days": arm_expiry_days,
        "max_holding_days": max_holding_days,
    }
    validate_parameter_space(strategy, parameters)
    if len(series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "回測資料不足")

    evaluation_start = parse_day(
        config.get("evaluation_start_date", series[comparison_warmup - 1]["date"]),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", series[-1]["date"]),
        "評估結束日期",
    )
    closes = [row["close"] for row in series]
    regime_tags = tag_regimes(series, regime_spec)
    regime_applicable_flags = [
        mean_reversion_regime_applicable(tag, eligibility) for tag in regime_tags
    ]
    regime_streaks = []
    streak = 0
    for is_applicable in regime_applicable_flags:
        streak = streak + 1 if is_applicable else 0
        regime_streaks.append(streak)
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(series) - 1)
        if evaluation_start <= parse_day(series[index]["date"], "資料日期")
        and parse_day(series[index + 1]["date"], "資料日期") <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定評估期間沒有資料")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    trade_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    state_log: list[dict[str, Any]] = []
    previous_position = 0
    holding_periods = 0
    armed_direction = 0
    armed_age = 0
    turnover = 0
    open_trade: dict[str, Any] | None = None
    arm_events = 0
    long_arms = 0
    short_arms = 0
    confirmation_delays: list[int] = []
    cancellation_counts: dict[str, int] = defaultdict(int)
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_exposure_observations = 0
    uncertain_observations = 0

    state_event_reasons = {
        "long_armed",
        "short_armed",
        "long_confirmed_entry",
        "short_confirmed_entry",
        "regime_arm_cancel",
        "data_unavailable_arm_cancel",
        "stop_boundary_arm_cancel",
        "arm_expired",
        "mean_cross_arm_cancel",
        "regime_exit",
        "data_unavailable_exit",
        "stop_exit",
        "mean_exit",
        "max_holding_exit",
    }
    arm_cancel_reasons = {
        "regime_arm_cancel",
        "data_unavailable_arm_cancel",
        "stop_boundary_arm_cancel",
        "arm_expired",
        "mean_cross_arm_cancel",
    }

    for index in eligible_indices:
        reference_mean = moving_average(closes, index, lookback)
        reference_deviation = rolling_standard_deviation(closes, index, lookback)
        z_score = (
            (closes[index] - reference_mean) / reference_deviation
            if reference_mean is not None
            and reference_deviation is not None
            and reference_deviation > 0
            else None
        )
        tag = regime_tags[index]
        is_applicable = regime_applicable_flags[index]
        old_armed_direction = armed_direction
        old_armed_age = armed_age
        position, armed_direction, armed_age, decision_reason = (
            confirmed_reversion_transition(
                previous_position,
                holding_periods,
                old_armed_direction,
                old_armed_age,
                z_score,
                is_applicable,
                regime_streaks[index],
                minimum_regime_days=minimum_regime_days,
                arm_z=arm_z,
                confirmation_z=confirmation_z,
                exit_z=exit_z,
                stop_z=stop_z,
                arm_expiry_days=arm_expiry_days,
                max_holding_days=max_holding_days,
            )
        )
        change = abs(position - previous_position)
        if change > 1:
            raise CliError(7, "same_period_reversal", "Confirmed Reversion 不允許同期間反手")
        if position and armed_direction:
            raise CliError(7, "trade_state_invalid", "持倉與 armed state 不得同時存在")
        turnover += change
        gross_points = position * (closes[index + 1] - closes[index])
        net_points = gross_points - cost * change
        normalized = net_points / closes[index] if closes[index] else 0
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)

        regime_key = f"{tag['direction']}|{tag['volatility']}"
        bucket = regime_buckets[regime_key]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)
        applicable_observations += int(is_applicable)
        forbidden_exposure_observations += int(not is_applicable and position != 0)
        is_uncertain = tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)

        if decision_reason in ("long_armed", "short_armed"):
            arm_events += 1
            long_arms += int(decision_reason == "long_armed")
            short_arms += int(decision_reason == "short_armed")
        if decision_reason in arm_cancel_reasons:
            cancellation_counts[decision_reason] += 1
        if decision_reason in ("long_confirmed_entry", "short_confirmed_entry"):
            confirmation_delays.append(old_armed_age + 1)

        if decision_reason in state_event_reasons:
            state_log.append(
                {
                    "signal_date": series[index]["date"],
                    "effective_to": series[index + 1]["date"],
                    "event": decision_reason,
                    "z_score": z_score,
                    "regime_direction": tag["direction"],
                    "regime_volatility": tag["volatility"],
                    "regime_streak": regime_streaks[index],
                    "from_position": previous_position,
                    "to_position": position,
                    "from_armed_direction": old_armed_direction,
                    "to_armed_direction": armed_direction,
                    "armed_age_before": old_armed_age,
                    "armed_age_after": armed_age,
                }
            )
        if change:
            trade_log.append(
                {
                    "signal_date": series[index]["date"],
                    "effective_to": series[index + 1]["date"],
                    "from_position": previous_position,
                    "to_position": position,
                    "turnover_sides": change,
                    "contract": series[index]["contract"],
                    "cost_points": cost * change,
                    "z_score": z_score,
                    "regime_direction": tag["direction"],
                    "regime_volatility": tag["volatility"],
                    "regime_streak": regime_streaks[index],
                    "decision_reason": decision_reason,
                    "confirmation_delay_days": (
                        old_armed_age + 1
                        if decision_reason
                        in ("long_confirmed_entry", "short_confirmed_entry")
                        else None
                    ),
                }
            )
        if previous_position == 0 and position != 0:
            open_trade = {
                "direction": "long" if position == 1 else "short",
                "entry_date": series[index]["date"],
                "entry_z_score": z_score,
                "confirmation_delay_days": old_armed_age + 1,
                "holding_periods": 0,
                "net_pnl_points": 0.0,
            }
        if open_trade is not None:
            open_trade["net_pnl_points"] += net_points
            if position != 0:
                open_trade["holding_periods"] += 1
        if previous_position != 0 and position == 0:
            if open_trade is None:
                raise CliError(7, "trade_state_invalid", "平倉時找不到開倉狀態")
            open_trade.update(
                {
                    "exit_date": series[index]["date"],
                    "exit_z_score": z_score,
                    "exit_reason": decision_reason,
                    "winning": open_trade["net_pnl_points"] > 0,
                }
            )
            round_trip_log.append(open_trade)
            open_trade = None

        if position == 0:
            holding_periods = 0
        elif previous_position == position:
            holding_periods += 1
        else:
            holding_periods = 1
        previous_position = position

    endpoint_index = eligible_indices[-1] + 1
    if previous_position:
        closing_cost = cost * abs(previous_position)
        turnover += abs(previous_position)
        pnl_points[-1] -= closing_cost
        returns[-1] -= closing_cost / closes[eligible_indices[-1]]
        last_tag = regime_tags[eligible_indices[-1]]
        last_bucket = regime_buckets[f"{last_tag['direction']}|{last_tag['volatility']}"]
        last_bucket["pnl_points"] -= closing_cost
        last_bucket["returns"][-1] -= closing_cost / closes[eligible_indices[-1]]
        if open_trade is None:
            raise CliError(7, "trade_state_invalid", "樣本結束時找不到開倉狀態")
        open_trade["net_pnl_points"] -= closing_cost
        open_trade.update(
            {
                "exit_date": series[endpoint_index]["date"],
                "exit_z_score": None,
                "exit_reason": "end_of_sample_exit",
                "winning": open_trade["net_pnl_points"] > 0,
            }
        )
        round_trip_log.append(open_trade)
        trade_log.append(
            {
                "signal_date": series[endpoint_index]["date"],
                "effective_to": None,
                "from_position": previous_position,
                "to_position": 0,
                "turnover_sides": abs(previous_position),
                "contract": series[endpoint_index]["contract"],
                "cost_points": closing_cost,
                "z_score": None,
                "regime_direction": last_tag["direction"],
                "regime_volatility": last_tag["volatility"],
                "regime_streak": regime_streaks[eligible_indices[-1]],
                "decision_reason": "end_of_sample_exit",
                "confirmation_delay_days": None,
            }
        )
    elif armed_direction:
        cancellation_counts["end_of_sample_arm_cancel"] += 1
        state_log.append(
            {
                "signal_date": series[endpoint_index]["date"],
                "effective_to": None,
                "event": "end_of_sample_arm_cancel",
                "z_score": None,
                "regime_direction": regime_tags[eligible_indices[-1]]["direction"],
                "regime_volatility": regime_tags[eligible_indices[-1]]["volatility"],
                "regime_streak": regime_streaks[eligible_indices[-1]],
                "from_position": 0,
                "to_position": 0,
                "from_armed_direction": armed_direction,
                "to_armed_direction": 0,
                "armed_age_before": armed_age,
                "armed_age_after": 0,
            }
        )

    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    return_deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = return_deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / return_deviation * math.sqrt(annualization)
        if return_deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    first_index = eligible_indices[0]
    last_index = endpoint_index
    long_round_trips = sum(item["direction"] == "long" for item in round_trip_log)
    short_round_trips = sum(item["direction"] == "short" for item in round_trip_log)
    stop_exits = sum(item["exit_reason"] == "stop_exit" for item in round_trip_log)
    regime_exits = sum(item["exit_reason"] == "regime_exit" for item in round_trip_log)
    round_trips = len(round_trip_log)
    confirmed_entries = len(confirmation_delays)
    arm_cancellations = sum(cancellation_counts.values())
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代 Market Agent 的每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"] / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": (
                    math.prod(1 + item for item in value["returns"]) - 1
                ),
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    data_reuse_policy = strategy.get("data_reuse_policy")
    return {
        "sample": {
            "start": series[first_index]["date"],
            "end": series[last_index]["date"],
            "observations": len(returns),
        },
        "parameters": {
            **parameters,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover,
            "signal_changes": len(trade_log),
            "positive_period_ratio": sum(value > 0 for value in pnl_points) / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions) / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": closes[last_index] / closes[first_index] - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": (
                forbidden_exposure_observations / len(positions)
            ),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": (
                uncertain_exposure_observations / len(positions)
            ),
            "arm_events": arm_events,
            "long_arms": long_arms,
            "short_arms": short_arms,
            "confirmed_entries": confirmed_entries,
            "confirmation_rate": (
                confirmed_entries / arm_events if arm_events else None
            ),
            "average_confirmation_delay_days": (
                statistics.mean(confirmation_delays) if confirmation_delays else None
            ),
            "arm_cancellations": arm_cancellations,
            "arm_expiry_ratio": (
                cancellation_counts.get("arm_expired", 0) / arm_events
                if arm_events
                else None
            ),
            "regime_arm_cancel_ratio": (
                cancellation_counts.get("regime_arm_cancel", 0) / arm_events
                if arm_events
                else None
            ),
            "round_trips": round_trips,
            "long_round_trips": long_round_trips,
            "short_round_trips": short_round_trips,
            "win_rate": (
                sum(item["winning"] for item in round_trip_log) / round_trips
                if round_trips
                else None
            ),
            "average_holding_days": (
                statistics.mean(item["holding_periods"] for item in round_trip_log)
                if round_trips
                else None
            ),
            "stop_exit_ratio": stop_exits / round_trips if round_trips else None,
            "regime_exit_ratio": regime_exits / round_trips if round_trips else None,
        },
        "regime_evidence": regime_evidence,
        "data_reuse_evidence": json_safe(data_reuse_policy),
        "arm_cancellation_counts": dict(sorted(cancellation_counts.items())),
        "state_log": state_log,
        "trade_log": trade_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "價格正規化報酬不是以保證金或完整帳戶權益計算的資金報酬",
            "每日最大成交量契約換月可能造成非可交易跳動",
            "樣本結束仍持倉時，以最後評估日期收盤價計入單邊平倉成本",
            "尚未執行樣本外、Walk Forward、參數穩定性或成本敏感度驗證",
            "歷史 Regime 標記是規則化證據，不是 Market Agent 的每日最終判斷",
            *(
                ["此 Candidate 由既有歷史 Validation 啟發，同期間不是完全未見資料"]
                if data_reuse_policy
                else []
            ),
        ],
    }


def run_high_volatility_breakout(
    series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "High-Volatility Breakout 必須使用版本化 Regime")
    validate_breakout_declaration(strategy)
    eligibility = strategy["regime_eligibility"]

    entry_lookback = int(config.get("entry_lookback", 0))
    exit_lookback = int(config.get("exit_lookback", 0))
    atr_lookback = int(config.get("atr_lookback", 0))
    atr_stop_multiple = float(config.get("atr_stop_multiple", 0))
    max_holding_days = int(config.get("max_holding_days", 0))
    minimum_warmup = max(
        entry_lookback + 1,
        exit_lookback + 1,
        atr_lookback + 1,
    )
    comparison_warmup = int(config.get("comparison_warmup", minimum_warmup))
    cost = float(config.get("cost_points_per_side", 0))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 200))
    parameters = {
        "entry_lookback": entry_lookback,
        "exit_lookback": exit_lookback,
        "atr_lookback": atr_lookback,
        "atr_stop_multiple": atr_stop_multiple,
        "max_holding_days": max_holding_days,
    }
    if (
        entry_lookback <= 1
        or exit_lookback <= 0
        or exit_lookback >= entry_lookback
        or atr_lookback <= 1
        or atr_stop_multiple <= 0
        or max_holding_days <= 0
        or comparison_warmup < minimum_warmup
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "High-Volatility Breakout 回測參數無效")
    validate_parameter_space(strategy, parameters)
    if len(series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "回測資料不足")
    if any(
        row.get(field) is None
        for row in series
        for field in ("open", "high", "low", "close")
    ):
        raise CliError(4, "ohlc_data_missing", "High-Volatility Breakout 需要完整 OHLC")

    evaluation_start = parse_day(
        config.get("evaluation_start_date", series[comparison_warmup - 1]["date"]),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", series[-1]["date"]),
        "評估結束日期",
    )
    closes = [float(row["close"]) for row in series]
    regime_tags = tag_regimes(series, regime_spec)
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(series) - 1)
        if evaluation_start <= parse_day(series[index]["date"], "資料日期")
        and parse_day(series[index + 1]["date"], "資料日期") <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定評估期間沒有資料")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    state_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    previous_position = 0
    holding_periods = 0
    trailing_close: float | None = None
    turnover = 0
    open_trade: dict[str, Any] | None = None
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_exposure_observations = 0
    uncertain_observations = 0

    for index in eligible_indices:
        entry_upper, entry_lower = trailing_channel(series, index, entry_lookback)
        exit_upper, exit_lower = trailing_channel(series, index, exit_lookback)
        atr = average_true_range(series, index, atr_lookback)
        tag = regime_tags[index]
        regime_direction = breakout_regime_direction(tag, eligibility)
        old_trailing = trailing_close
        position, trailing_close, decision_reason = breakout_transition(
            previous_position,
            holding_periods,
            closes[index],
            entry_upper,
            entry_lower,
            exit_upper,
            exit_lower,
            atr,
            regime_direction,
            trailing_close,
            atr_stop_multiple=atr_stop_multiple,
            max_holding_days=max_holding_days,
        )
        change = abs(position - previous_position)
        if change > 1:
            raise CliError(7, "same_period_reversal", "Breakout 不允許同期間反手")
        turnover += change
        gross_points = position * (closes[index + 1] - closes[index])
        net_points = gross_points - cost * change
        normalized = net_points / closes[index] if closes[index] else 0
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        is_applicable = regime_direction != 0
        regime_key = f"{tag['direction']}|{tag['volatility']}"
        bucket = regime_buckets[regime_key]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)
        applicable_observations += int(is_applicable)
        forbidden_exposure_observations += int(not is_applicable and position != 0)
        is_uncertain = tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)

        next_stop = None
        if position and trailing_close is not None and atr is not None:
            next_stop = (
                trailing_close - atr_stop_multiple * atr
                if position == 1
                else trailing_close + atr_stop_multiple * atr
            )
        state_log.append(
            {
                "signal_date": series[index]["date"],
                "effective_to": series[index + 1]["date"],
                "contract": series[index]["contract"],
                "close": closes[index],
                "entry_channel_upper": entry_upper,
                "entry_channel_lower": entry_lower,
                "exit_channel_upper": exit_upper,
                "exit_channel_lower": exit_lower,
                "atr": atr,
                "trailing_close_before": old_trailing,
                "trailing_close_after": trailing_close,
                "trailing_stop_after": next_stop,
                "regime_direction": tag["direction"],
                "regime_volatility": tag["volatility"],
                "allowed_position": regime_direction,
                "from_position": previous_position,
                "to_position": position,
                "event": decision_reason,
            }
        )
        if change:
            trade_log.append(
                {
                    "signal_date": series[index]["date"],
                    "effective_to": series[index + 1]["date"],
                    "from_position": previous_position,
                    "to_position": position,
                    "turnover_sides": change,
                    "contract": series[index]["contract"],
                    "cost_points": cost * change,
                    "close": closes[index],
                    "atr": atr,
                    "regime_direction": tag["direction"],
                    "regime_volatility": tag["volatility"],
                    "decision_reason": decision_reason,
                }
            )
        if previous_position == 0 and position != 0:
            open_trade = {
                "direction": "long" if position == 1 else "short",
                "entry_date": series[index]["date"],
                "entry_price": closes[index],
                "entry_atr": atr,
                "entry_channel": entry_upper if position == 1 else entry_lower,
                "entry_regime": f"{tag['direction']}|{tag['volatility']}",
                "holding_periods": 0,
                "net_pnl_points": 0.0,
            }
        if open_trade is not None:
            open_trade["net_pnl_points"] += net_points
            if position != 0:
                open_trade["holding_periods"] += 1
        if previous_position != 0 and position == 0:
            if open_trade is None:
                raise CliError(7, "trade_state_invalid", "平倉時找不到開倉狀態")
            open_trade.update(
                {
                    "exit_date": series[index]["date"],
                    "exit_price": closes[index],
                    "exit_atr": atr,
                    "exit_reason": decision_reason,
                    "winning": open_trade["net_pnl_points"] > 0,
                }
            )
            round_trip_log.append(open_trade)
            open_trade = None

        if position == 0:
            holding_periods = 0
            trailing_close = None
        elif previous_position == position:
            holding_periods += 1
        else:
            holding_periods = 1
        previous_position = position

    endpoint_index = eligible_indices[-1] + 1
    if previous_position:
        closing_cost = cost * abs(previous_position)
        turnover += abs(previous_position)
        pnl_points[-1] -= closing_cost
        returns[-1] -= closing_cost / closes[eligible_indices[-1]]
        last_tag = regime_tags[eligible_indices[-1]]
        last_bucket = regime_buckets[f"{last_tag['direction']}|{last_tag['volatility']}"]
        last_bucket["pnl_points"] -= closing_cost
        last_bucket["returns"][-1] -= closing_cost / closes[eligible_indices[-1]]
        if open_trade is None:
            raise CliError(7, "trade_state_invalid", "樣本結束時找不到開倉狀態")
        open_trade["net_pnl_points"] -= closing_cost
        open_trade.update(
            {
                "exit_date": series[endpoint_index]["date"],
                "exit_price": closes[endpoint_index],
                "exit_atr": None,
                "exit_reason": "end_of_sample_exit",
                "winning": open_trade["net_pnl_points"] > 0,
            }
        )
        round_trip_log.append(open_trade)
        trade_log.append(
            {
                "signal_date": series[endpoint_index]["date"],
                "effective_to": None,
                "from_position": previous_position,
                "to_position": 0,
                "turnover_sides": abs(previous_position),
                "contract": series[endpoint_index]["contract"],
                "cost_points": closing_cost,
                "close": closes[endpoint_index],
                "atr": None,
                "regime_direction": last_tag["direction"],
                "regime_volatility": last_tag["volatility"],
                "decision_reason": "end_of_sample_exit",
            }
        )

    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    return_deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = return_deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / return_deviation * math.sqrt(annualization)
        if return_deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    first_index = eligible_indices[0]
    last_index = endpoint_index
    round_trips = len(round_trip_log)
    long_trades = [item for item in round_trip_log if item["direction"] == "long"]
    short_trades = [item for item in round_trip_log if item["direction"] == "short"]
    exit_counts = {
        reason: sum(item["exit_reason"] == reason for item in round_trip_log)
        for reason in (
            "exit_channel",
            "atr_stop",
            "max_holding_exit",
            "regime_exit",
            "data_unavailable_exit",
            "end_of_sample_exit",
        )
    }
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代 Market Agent 的每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"] / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": math.prod(
                    1 + item for item in value["returns"]
                )
                - 1,
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    data_reuse_policy = strategy.get("data_reuse_policy")
    return {
        "sample": {
            "start": series[first_index]["date"],
            "end": series[last_index]["date"],
            "observations": len(returns),
        },
        "parameters": {
            **parameters,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover,
            "signal_changes": len(trade_log),
            "positive_period_ratio": sum(value > 0 for value in pnl_points) / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions) / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": closes[last_index] / closes[first_index] - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": forbidden_exposure_observations / len(positions),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": uncertain_exposure_observations / len(positions),
            "round_trips": round_trips,
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": (
                sum(item["winning"] for item in round_trip_log) / round_trips
                if round_trips
                else None
            ),
            "failed_breakout_ratio": (
                sum(not item["winning"] for item in round_trip_log) / round_trips
                if round_trips
                else None
            ),
            "average_holding_days": (
                statistics.mean(item["holding_periods"] for item in round_trip_log)
                if round_trips
                else None
            ),
            "exit_channel_ratio": (
                exit_counts["exit_channel"] / round_trips if round_trips else None
            ),
            "atr_stop_exit_ratio": (
                exit_counts["atr_stop"] / round_trips if round_trips else None
            ),
            "regime_exit_ratio": (
                exit_counts["regime_exit"] / round_trips if round_trips else None
            ),
        },
        "ohlc_evidence": {
            "method": "daily_max_volume_outright_contract",
            "fields": ["open", "high", "low", "close"],
            "selected_observations": len(series),
            "missing_ohlc_observations": 0,
            "entry_channel_includes_signal_day": False,
            "exit_channel_includes_signal_day": False,
            "atr_uses_future_observations": False,
        },
        "regime_evidence": regime_evidence,
        "data_reuse_evidence": json_safe(data_reuse_policy),
        "exit_reason_counts": exit_counts,
        "state_log": state_log,
        "trade_log": trade_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "價格正規化報酬不是以保證金或完整帳戶權益計算的資金報酬",
            "每日最大成交量契約換月可能造成非可交易跳動",
            "Donchian 通道排除訊號日；ATR 只使用訊號日及以前的完整 OHLC",
            "樣本結束仍持倉時，以最後評估日期收盤價計入單邊平倉成本",
            "尚未執行樣本外、Walk Forward、參數穩定性或成本敏感度驗證",
            "歷史 Regime 標記是規則化證據，不是 Market Agent 的每日最終判斷",
            *(
                ["既有歷史期間已有專案層級研究暴露，不是完全未見資料"]
                if data_reuse_policy
                else []
            ),
        ],
    }


def run_term_structure_carry(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    product_spec: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "Term-Structure Carry 必須使用版本化 Regime")
    validate_term_structure_declaration(strategy)
    directional = (
        strategy.get("engine_id") or strategy.get("strategy_id")
    ) == "tx-directional-carry"
    eligibility = strategy["regime_eligibility"]
    frozen = strategy.get("parameters", {})

    reference_observations = int(config.get("reference_observations", 0))
    lower_entry = float(config.get("lower_entry_percentile", -1))
    upper_entry = float(config.get("upper_entry_percentile", -1))
    lower_exit = float(config.get("lower_exit_percentile", -1))
    upper_exit = float(config.get("upper_exit_percentile", -1))
    minimum_volume_ratio = float(
        config.get("minimum_next_to_near_volume_ratio", -1)
    )
    max_holding_days = int(config.get("max_holding_days", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    maximum_volume_ratio = float(
        frozen.get("maximum_next_to_near_volume_ratio", 0)
    )
    expiry_safety_enabled = strategy.get("product_spec") is not None
    minimum_trading_days_to_expiry = (
        int(config.get("minimum_trading_days_to_expiry", 0))
        if expiry_safety_enabled
        else None
    )
    comparison_warmup = int(
        config.get("comparison_warmup", minimum_reference + 1)
    )
    cost = float(config.get("cost_points_per_side", 0))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 200))
    parameters = {
        "reference_observations": reference_observations,
        "lower_entry_percentile": lower_entry,
        "upper_entry_percentile": upper_entry,
        "lower_exit_percentile": lower_exit,
        "upper_exit_percentile": upper_exit,
        "minimum_next_to_near_volume_ratio": minimum_volume_ratio,
        "max_holding_days": max_holding_days,
    }
    if expiry_safety_enabled:
        parameters["minimum_trading_days_to_expiry"] = int(
            minimum_trading_days_to_expiry
        )
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_volume_ratio <= 0
        or maximum_volume_ratio <= minimum_volume_ratio
        or max_holding_days <= 0
        or comparison_warmup <= 0
        or cost < 0
        or annualization <= 0
        or point_value <= 0
        or (
            expiry_safety_enabled
            and (
                product_spec is None
                or minimum_trading_days_to_expiry is None
                or minimum_trading_days_to_expiry < 1
            )
        )
    ):
        raise CliError(2, "config_invalid", "Term-Structure Carry 回測參數無效")
    validate_term_structure_constraints(
        lower_entry=lower_entry,
        upper_entry=upper_entry,
        lower_exit=lower_exit,
        upper_exit=upper_exit,
    )
    validate_parameter_space(strategy, parameters)
    if len(curve_series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "回測資料不足")

    regime_tags = tag_regimes(regime_price_series, regime_spec)
    regime_by_date = {item["date"]: item for item in regime_tags}
    close_by_date = {
        item["date"]: float(item["close"]) for item in regime_price_series
    }
    for observation in curve_series:
        if observation["date"] not in regime_by_date:
            raise CliError(4, "regime_alignment_failed", "曲線與 Regime 價格日期無法對齊")

    def curve_is_eligible(observation: dict[str, Any]) -> bool:
        ratio = observation.get("volume_ratio")
        expiry_safe = (
            not expiry_safety_enabled
            or (
                observation.get("verified_last_trading_day") is not None
                and observation.get("trading_days_to_last_trading_day") is not None
                and int(observation["trading_days_to_last_trading_day"])
                > int(minimum_trading_days_to_expiry)
            )
        )
        return bool(
            observation.get("complete")
            and observation.get("near_open_interest") is not None
            and observation.get("next_open_interest") is not None
            and ratio is not None
            and minimum_volume_ratio <= float(ratio) < maximum_volume_ratio
            and expiry_safe
        )

    rolling_boundaries: list[dict[str, float | int | None]] = []
    qualified_slopes: list[float] = []
    for observation in curve_series:
        reference = qualified_slopes[-reference_observations:]
        if len(reference) >= minimum_reference:
            boundaries: dict[str, float | int | None] = {
                "reference_count": len(reference),
                "lower_entry": percentile(reference, lower_entry),
                "upper_entry": percentile(reference, upper_entry),
                "lower_exit": percentile(reference, lower_exit),
                "upper_exit": percentile(reference, upper_exit),
            }
        else:
            boundaries = {
                "reference_count": len(reference),
                "lower_entry": None,
                "upper_entry": None,
                "lower_exit": None,
                "upper_exit": None,
            }
        rolling_boundaries.append(boundaries)
        if curve_is_eligible(observation):
            qualified_slopes.append(float(observation["monthly_slope"]))

    evaluation_start = parse_day(
        config.get(
            "evaluation_start_date",
            curve_series[comparison_warmup - 1]["date"],
        ),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", curve_series[-1]["date"]),
        "評估結束日期",
    )
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(curve_series) - 1)
        if evaluation_start
        <= parse_day(curve_series[index]["date"], "資料日期")
        and parse_day(curve_series[index + 1]["date"], "資料日期")
        <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定評估期間沒有資料")

    def pair_settlement(
        observation: dict[str, Any],
        pair: tuple[str, str],
    ) -> tuple[float, float]:
        prices = observation["settlement_by_contract"]
        near_price = prices.get(pair[0])
        next_price = prices.get(pair[1])
        if near_price is None or next_price is None:
            missing_legs = []
            if near_price is None:
                missing_legs.append("near")
            if next_price is None:
                missing_legs.append("next")
            raise CliError(
                4,
                "held_leg_price_missing",
                "持有的 Calendar Spread 任一腿缺少有效結算價",
                {
                    "valuation_date": observation["date"],
                    "near_contract": pair[0],
                    "next_contract": pair[1],
                    "missing_legs": missing_legs,
                    "available_settlement_contracts": sorted(prices),
                },
            )
        return float(near_price), float(next_price)

    def contract_settlement(
        observation: dict[str, Any],
        contract: str,
    ) -> float:
        price = observation["settlement_by_contract"].get(contract)
        if price is None:
            raise CliError(
                4,
                "held_contract_price_missing",
                "持有的明確 near 契約缺少有效結算價",
                {
                    "valuation_date": observation["date"],
                    "held_contract": contract,
                    "available_settlement_contracts": sorted(
                        observation["settlement_by_contract"]
                    ),
                },
            )
        return float(price)

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    state_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    previous_position = 0
    holding_periods = 0
    held_pair: tuple[str, str] | None = None
    last_selected_pair: tuple[str, str] | None = None
    open_trade: dict[str, Any] | None = None
    turnover_leg_sides = 0
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_observations = 0
    uncertain_exposure_observations = 0
    curve_eligible_observations = 0
    reference_ready_observations = 0
    pair_change_cash_observations = 0
    expiry_safety_cash_observations = 0
    expiry_unsafe_exposure_observations = 0

    for index in eligible_indices:
        observation = curve_series[index]
        next_observation = curve_series[index + 1]
        boundaries = rolling_boundaries[index]
        tag = regime_by_date[observation["date"]]
        current_pair = (
            tuple(observation["pair"])
            if observation.get("pair") is not None
            else None
        )
        pair_changed = (
            last_selected_pair is not None and current_pair != last_selected_pair
        )
        curve_eligible = curve_is_eligible(observation)
        expiry_safe = (
            not expiry_safety_enabled
            or (
                observation.get("verified_last_trading_day") is not None
                and observation.get("trading_days_to_last_trading_day") is not None
                and int(observation["trading_days_to_last_trading_day"])
                > int(minimum_trading_days_to_expiry)
            )
        )
        is_regime_applicable = term_structure_regime_applicable(
            tag,
            eligibility,
            directional=directional,
        )
        position, decision_reason = term_structure_transition(
            previous_position,
            holding_periods,
            slope=observation.get("monthly_slope"),
            lower_entry_boundary=boundaries["lower_entry"],
            upper_entry_boundary=boundaries["upper_entry"],
            lower_exit_boundary=boundaries["lower_exit"],
            upper_exit_boundary=boundaries["upper_exit"],
            curve_eligible=curve_eligible,
            regime_applicable=is_regime_applicable,
            pair_changed=pair_changed,
            max_holding_days=max_holding_days,
            expiry_safe=expiry_safe,
        )
        change = abs(position - previous_position)
        if change > 1:
            raise CliError(7, "same_period_reversal", "Calendar Spread 不允許同期間反手")
        if previous_position and held_pair is None:
            raise CliError(7, "trade_state_invalid", "持倉缺少 Calendar Spread 契約組合")
        if position and previous_position and current_pair != held_pair:
            raise CliError(7, "single_leg_exposure", "持倉月份改變後仍有曝險")

        active_pair = held_pair if previous_position else current_pair
        if position and active_pair is None:
            raise CliError(7, "trade_state_invalid", "建立部位時缺少相鄰月份")
        gross_points = 0.0
        normalization_price = (
            float(observation.get("near_settlement") or 1.0)
        )
        if position:
            assert active_pair is not None
            if directional:
                near_now = contract_settlement(observation, active_pair[0])
                near_later = contract_settlement(next_observation, active_pair[0])
                gross_points = position * (near_later - near_now)
            else:
                near_now, next_now = pair_settlement(observation, active_pair)
                near_later, next_later = pair_settlement(next_observation, active_pair)
                gross_points = position * (
                    (next_later - next_now) - (near_later - near_now)
                )
            normalization_price = near_now
        elif previous_position and held_pair is not None:
            near_now = (
                contract_settlement(observation, held_pair[0])
                if directional
                else pair_settlement(observation, held_pair)[0]
            )
            normalization_price = near_now

        sides_per_change = 1 if directional else 2
        cost_points = cost * sides_per_change * change
        turnover_leg_sides += sides_per_change * change
        net_points = gross_points - cost_points
        normalized = net_points / normalization_price
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        period_log.append(
            {
                "signal_date": observation["date"],
                "effective_to": next_observation["date"],
                "position": position,
                "held_contract": (
                    active_pair[0]
                    if directional and position and active_pair is not None
                    else None
                ),
                "gross_pnl_points": gross_points,
                "cost_points": cost_points,
                "net_pnl_points": net_points,
                "normalization_price": normalization_price,
                "price_normalized_return": normalized,
                "turnover_sides": sides_per_change * change,
            }
        )

        curve_eligible_observations += int(curve_eligible)
        reference_ready_observations += int(boundaries["lower_entry"] is not None)
        pair_change_cash_observations += int(pair_changed and position == 0)
        expiry_safety_cash_observations += int(
            expiry_safety_enabled and not expiry_safe and position == 0
        )
        expiry_unsafe_exposure_observations += int(
            expiry_safety_enabled and not expiry_safe and position != 0
        )
        applicable_observations += int(is_regime_applicable)
        forbidden_exposure_observations += int(
            not is_regime_applicable and position != 0
        )
        is_uncertain = (
            tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        )
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)

        regime_key = f"{tag['direction']}|{tag['volatility']}"
        bucket = regime_buckets[regime_key]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_regime_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)

        state_log.append(
            {
                "signal_date": observation["date"],
                "effective_to": next_observation["date"],
                "near_contract": observation.get("near_contract"),
                "next_contract": observation.get("next_contract"),
                "monthly_slope": observation.get("monthly_slope"),
                "volume_ratio": observation.get("volume_ratio"),
                "curve_eligible": curve_eligible,
                "nominal_last_trading_day": observation.get(
                    "nominal_last_trading_day"
                ),
                "verified_last_trading_day": observation.get(
                    "verified_last_trading_day"
                ),
                "expiry_calendar_status": observation.get(
                    "expiry_calendar_status"
                ),
                "trading_days_to_last_trading_day": observation.get(
                    "trading_days_to_last_trading_day"
                ),
                "expiry_safe": expiry_safe,
                "reference_count": boundaries["reference_count"],
                "lower_entry_boundary": boundaries["lower_entry"],
                "upper_entry_boundary": boundaries["upper_entry"],
                "lower_exit_boundary": boundaries["lower_exit"],
                "upper_exit_boundary": boundaries["upper_exit"],
                "regime_direction": tag["direction"],
                "regime_volatility": tag["volatility"],
                "regime_applicable": is_regime_applicable,
                "pair_changed": pair_changed,
                "from_position": previous_position,
                "to_position": position,
                "event": decision_reason,
            }
        )
        if change:
            trade_log.append(
                {
                    "signal_date": observation["date"],
                    "effective_to": next_observation["date"],
                    "from_position": previous_position,
                    "to_position": position,
                    "near_contract": (
                        active_pair[0] if active_pair is not None else None
                    ),
                    "next_contract": (
                        active_pair[1] if active_pair is not None else None
                    ),
                    "turnover_leg_sides": sides_per_change * change,
                    "turnover_sides": sides_per_change * change,
                    "cost_points": cost_points,
                    "decision_reason": decision_reason,
                }
            )
        if previous_position == 0 and position != 0:
            assert active_pair is not None
            if directional:
                entry_near = contract_settlement(observation, active_pair[0])
                entry_next = None
            else:
                entry_near, entry_next = pair_settlement(observation, active_pair)
            open_trade = {
                "direction": (
                    ("long" if position == 1 else "short")
                    if directional
                    else (
                        "long_calendar_spread"
                        if position == 1
                        else "short_calendar_spread"
                    )
                ),
                "entry_date": observation["date"],
                "near_contract": active_pair[0],
                "next_contract": None if directional else active_pair[1],
                "entry_price": entry_near if directional else None,
                "entry_spread": (
                    None if directional else float(entry_next) - entry_near
                ),
                "entry_regime": regime_key,
                "holding_periods": 0,
                "net_pnl_points": 0.0,
            }
            held_pair = active_pair
        if open_trade is not None:
            open_trade["net_pnl_points"] += net_points
            if position != 0:
                open_trade["holding_periods"] += 1
        if previous_position != 0 and position == 0:
            if open_trade is None or held_pair is None:
                raise CliError(7, "trade_state_invalid", "平倉時找不到兩腿開倉狀態")
            if directional:
                exit_near = contract_settlement(observation, held_pair[0])
                exit_next = None
            else:
                exit_near, exit_next = pair_settlement(observation, held_pair)
            open_trade.update(
                {
                    "exit_date": observation["date"],
                    "exit_price": exit_near if directional else None,
                    "exit_spread": (
                        None if directional else float(exit_next) - exit_near
                    ),
                    "exit_reason": decision_reason,
                    "winning": open_trade["net_pnl_points"] > 0,
                }
            )
            round_trip_log.append(open_trade)
            open_trade = None
            held_pair = None

        if position == 0:
            holding_periods = 0
        elif previous_position == position:
            holding_periods += 1
        else:
            holding_periods = 1
        if position and held_pair is None:
            held_pair = active_pair
        previous_position = position
        last_selected_pair = current_pair

    endpoint_index = eligible_indices[-1] + 1
    endpoint = curve_series[endpoint_index]
    if previous_position:
        if held_pair is None or open_trade is None:
            raise CliError(7, "trade_state_invalid", "樣本結束時缺少兩腿持倉狀態")
        if directional:
            exit_near = contract_settlement(endpoint, held_pair[0])
            exit_next = None
        else:
            exit_near, exit_next = pair_settlement(endpoint, held_pair)
        closing_cost = cost * (1 if directional else 2)
        turnover_leg_sides += 1 if directional else 2
        pnl_points[-1] -= closing_cost
        returns[-1] -= closing_cost / exit_near
        period_log[-1]["cost_points"] += closing_cost
        period_log[-1]["net_pnl_points"] -= closing_cost
        period_log[-1]["price_normalized_return"] -= closing_cost / exit_near
        period_log[-1]["turnover_sides"] += 1 if directional else 2
        last_tag = regime_by_date[curve_series[eligible_indices[-1]]["date"]]
        last_bucket = regime_buckets[
            f"{last_tag['direction']}|{last_tag['volatility']}"
        ]
        last_bucket["pnl_points"] -= closing_cost
        last_bucket["returns"][-1] -= closing_cost / exit_near
        open_trade["net_pnl_points"] -= closing_cost
        open_trade.update(
            {
                "exit_date": endpoint["date"],
                "exit_price": exit_near if directional else None,
                "exit_spread": (
                    None if directional else float(exit_next) - exit_near
                ),
                "exit_reason": "end_of_sample_exit",
                "winning": open_trade["net_pnl_points"] > 0,
            }
        )
        round_trip_log.append(open_trade)
        trade_log.append(
            {
                "signal_date": endpoint["date"],
                "effective_to": None,
                "from_position": previous_position,
                "to_position": 0,
                "near_contract": held_pair[0],
                "next_contract": held_pair[1],
                "turnover_leg_sides": 1 if directional else 2,
                "turnover_sides": 1 if directional else 2,
                "cost_points": closing_cost,
                "decision_reason": "end_of_sample_exit",
            }
        )

    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    return_deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = return_deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / return_deviation * math.sqrt(annualization)
        if return_deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    first_index = eligible_indices[0]
    first_date = curve_series[first_index]["date"]
    last_date = endpoint["date"]
    round_trips = len(round_trip_log)
    long_trades = [
        item
        for item in round_trip_log
        if item["direction"] == ("long" if directional else "long_calendar_spread")
    ]
    short_trades = [
        item
        for item in round_trip_log
        if item["direction"] == ("short" if directional else "short_calendar_spread")
    ]
    exit_reasons = (
        "curve_convergence_exit",
        "max_holding_exit",
        "liquidity_or_curve_exit",
        "contract_pair_change_exit",
        "regime_exit",
        "reference_unavailable_exit",
        "expiry_safety_exit",
        "end_of_sample_exit",
    )
    exit_counts = {
        reason: sum(item["exit_reason"] == reason for item in round_trip_log)
        for reason in exit_reasons
    }
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代 Market Agent 的每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"]
                / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": math.prod(
                    1 + item for item in value["returns"]
                )
                - 1,
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    data_reuse_policy = strategy.get("data_reuse_policy")
    return {
        "sample": {
            "start": first_date,
            "end": last_date,
            "observations": len(returns),
        },
        "parameters": {
            **parameters,
            "minimum_reference_observations": minimum_reference,
            "maximum_next_to_near_volume_ratio": maximum_volume_ratio,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "cost_interpretation": (
                "per_outright_side" if directional else "per_leg_side"
            ),
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_spread": sum(pnl_points) * point_value,
            "turnover_sides": turnover_leg_sides,
            "turnover_leg_sides": turnover_leg_sides,
            "signal_changes": len(trade_log),
            "positive_period_ratio": sum(value > 0 for value in pnl_points)
            / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions)
            / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": close_by_date[last_date]
            / close_by_date[first_date]
            - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": forbidden_exposure_observations
            / len(positions),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": uncertain_exposure_observations
            / len(positions),
            "curve_eligible_observations": curve_eligible_observations,
            "reference_ready_observations": reference_ready_observations,
            "pair_change_cash_observations": pair_change_cash_observations,
            "expiry_safety_cash_observations": expiry_safety_cash_observations,
            "expiry_unsafe_exposure_observations": expiry_unsafe_exposure_observations,
            "single_leg_exposure_observations": 0,
            "missing_held_leg_price_observations": 0,
            "missing_held_contract_price_observations": 0,
            "round_trips": round_trips,
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(
                item["net_pnl_points"] for item in long_trades
            ),
            "short_total_pnl_points": sum(
                item["net_pnl_points"] for item in short_trades
            ),
            "win_rate": (
                sum(item["winning"] for item in round_trip_log) / round_trips
                if round_trips
                else None
            ),
            "average_holding_days": (
                statistics.mean(
                    item["holding_periods"] for item in round_trip_log
                )
                if round_trips
                else None
            ),
            "contract_pair_change_exit_ratio": (
                exit_counts["contract_pair_change_exit"] / round_trips
                if round_trips
                else None
            ),
            "liquidity_or_curve_exit_ratio": (
                exit_counts["liquidity_or_curve_exit"] / round_trips
                if round_trips
                else None
            ),
            "expiry_safety_exit_ratio": (
                exit_counts["expiry_safety_exit"] / round_trips
                if round_trips
                else None
            ),
        },
        "curve_integrity_evidence": {
            "selection_method": "nearest_two_adjacent_non_expired_outright_contracts",
            "signal_price": "positive_day_settlement_price",
            "pnl_method": (
                "explicit_near_contract_settlement_to_settlement"
                if directional
                else "explicit_near_next_calendar_spread_settlement_to_settlement"
            ),
            "reference_includes_current": False,
            "reference_uses_future_observations": False,
            "fixed_leg_ratio": (
                None if directional else "one_near_to_one_next"
            ),
            "held_contract_substitution_allowed": False,
            "single_leg_exposure_observations": 0,
            "missing_held_leg_price_observations": 0,
            "missing_held_contract_price_observations": 0,
            "pair_change_requires_cash_period": True,
            "cost_interpretation": (
                "points_per_outright_side"
                if directional
                else "points_per_leg_side"
            ),
            "expiry_safety_enabled": expiry_safety_enabled,
            "expiry_unsafe_exposure_observations": expiry_unsafe_exposure_observations,
            "expiry_reference_observations_excluded": expiry_safety_enabled,
            "calendar_uses_contract_last_appearance": False,
            "product_spec_id": (
                product_spec.get("product_spec_id")
                if product_spec is not None
                else None
            ),
            "product_spec_version": (
                str(product_spec.get("version"))
                if product_spec is not None
                else None
            ),
        },
        "regime_evidence": regime_evidence,
        "data_reuse_evidence": json_safe(data_reuse_policy),
        "exit_reason_counts": exit_counts,
        "state_log": state_log,
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            (
                "明確 near 契約點數以 near settlement 正規化，不代表保證金或完整帳戶權益報酬"
                if directional
                else "兩腿點數以 near settlement 正規化，不代表保證金或完整帳戶權益報酬"
            ),
            (
                "日盤結算價不是保證可成交的單一期貨價格"
                if directional
                else "日盤結算價不是保證可成交的 Calendar Spread 價格"
            ),
            (
                "每次進場與退出各按一個 outright side 扣除成本"
                if directional
                else "每次進場與退出各按兩個 leg-side 扣除成本"
            ),
            "滾動曲線分位只使用訊號日前合格觀察",
            (
                "持有的明確 near 契約缺少下一期結算價時會以完整性錯誤停止，不做替換或補值"
                if directional
                else "持有腿缺少下一期結算價時會以完整性錯誤停止，不做補值"
            ),
            *(
                ["到期距離依版本化契約規格與本次日盤交易日曆計算，不以契約最後出現日推測"]
                if expiry_safety_enabled
                else []
            ),
            "尚未執行樣本外、Walk Forward、參數穩定性或成本敏感度驗證",
            "歷史 Regime 標記是規則化證據，不是 Market Agent 的每日最終判斷",
            *(
                ["既有歷史期間已有專案層級研究暴露，不是完全未見資料"]
                if data_reuse_policy
                else []
            ),
        ],
    }


def price_shock_expiry_safe(
    observation: dict[str, Any],
    minimum_expiry_days: int,
) -> bool:
    return bool(
        observation.get("verified_last_trading_day") is not None
        and observation.get("trading_days_to_last_trading_day") is not None
        and int(observation["trading_days_to_last_trading_day"])
        > minimum_expiry_days
    )


def build_price_shock_observations(
    curve_series: list[dict[str, Any]],
    *,
    reference_observations: int,
    minimum_reference_observations: int,
    shock_percentile: float,
    atr_lookback: int,
    minimum_expiry_days: int,
) -> list[dict[str, Any]]:
    """建立只使用當日及以前資料的價格衝擊證據；參考分布嚴格排除當日。"""
    shock_references: list[float] = []
    true_range_references: list[float] = []
    last_close_by_contract: dict[str, float] = {}
    records: list[dict[str, Any]] = []
    for observation in curve_series:
        contract = str(observation.get("near_contract") or "")
        open_price = observation.get("open_by_contract", {}).get(contract)
        high_price = observation.get("high_by_contract", {}).get(contract)
        low_price = observation.get("low_by_contract", {}).get(contract)
        close_price = observation.get("close_by_contract", {}).get(contract)
        previous_close = last_close_by_contract.get(contract)
        ohlc_complete = all(
            value is not None
            for value in (
                open_price,
                high_price,
                low_price,
                close_price,
                previous_close,
            )
        )
        intraday_return = None
        true_range = None
        if ohlc_complete:
            intraday_return = float(close_price) / float(open_price) - 1
            true_range = max(
                float(high_price) - float(low_price),
                abs(float(high_price) - float(previous_close)),
                abs(float(low_price) - float(previous_close)),
            )
        signal_contract_eligible = bool(
            contract
            and observation.get("complete")
            and (
                observation.get("near_open_interest") is not None
                or observation.get("operational_contract_identity_verified") is True
            )
            and price_shock_expiry_safe(observation, minimum_expiry_days)
        )
        shock_reference = shock_references[-reference_observations:]
        atr_reference = true_range_references[-atr_lookback:]
        shock_boundary = (
            percentile(shock_reference, shock_percentile)
            if len(shock_reference) >= minimum_reference_observations
            else None
        )
        prior_atr = (
            statistics.mean(atr_reference)
            if len(atr_reference) >= atr_lookback
            else None
        )
        true_range_atr_ratio = (
            float(true_range) / float(prior_atr)
            if true_range is not None and prior_atr is not None and prior_atr > 0
            else None
        )
        current_reference_eligible = bool(
            signal_contract_eligible
            and ohlc_complete
            and intraday_return is not None
            and true_range is not None
        )
        records.append(
            {
                "date": observation["date"],
                "near_contract": contract or None,
                "open": open_price,
                "high": high_price,
                "low": low_price,
                "close": close_price,
                "previous_contract_close": previous_close,
                "intraday_return": intraday_return,
                "absolute_intraday_return": (
                    abs(float(intraday_return))
                    if intraday_return is not None
                    else None
                ),
                "true_range": true_range,
                "shock_reference_count": len(shock_reference),
                "shock_boundary": shock_boundary,
                "atr_reference_count": len(atr_reference),
                "prior_atr": prior_atr,
                "true_range_atr_ratio": true_range_atr_ratio,
                "ohlc_complete": ohlc_complete,
                "signal_contract_eligible": signal_contract_eligible,
                "reference_ready": (
                    shock_boundary is not None
                    and prior_atr is not None
                    and true_range_atr_ratio is not None
                ),
                "current_reference_eligible": current_reference_eligible,
            }
        )
        if current_reference_eligible:
            shock_references.append(abs(float(intraday_return)))
            true_range_references.append(float(true_range))
        for available_contract, available_close in observation.get(
            "close_by_contract", {}
        ).items():
            last_close_by_contract[str(available_contract)] = float(available_close)
    return records


def run_minute_structure_intraday(
    minute_days: list[dict[str, Any]],
    trading_calendar: list[str],
    config: dict[str, Any],
    strategy: dict[str, Any],
) -> dict[str, Any]:
    """Evaluate a frozen prior-day TXFR1 minute feature, always flat by day close."""
    frozen = strategy.get("parameters")
    if not isinstance(frozen, dict):
        raise CliError(2, "minute_strategy_invalid", "Minute strategy parameters are missing")
    signal_family = str(frozen.get("signal_family", ""))
    if signal_family not in {
        "late_session_volume_momentum",
        "failed_opening_drive_continuation",
    }:
        raise CliError(3, "minute_signal_family_unsupported", "Minute signal family is unsupported")
    signal_direction = str(frozen.get("signal_direction", "continuation"))
    minimum_prior = int(frozen.get("minimum_prior_observations", 0))
    return_percentile = float(
        frozen.get(
            "return_percentile",
            frozen.get("opening_drive_percentile", -1),
        )
    )
    volume_percentile = (
        float(frozen.get("volume_share_percentile", -1))
        if signal_family == "late_session_volume_momentum"
        else None
    )
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 0))
    if (
        minimum_prior < 2
        or signal_direction not in {"continuation", "reversal"}
        or not 0 < return_percentile < 1
        or (
            signal_family == "late_session_volume_momentum"
            and not 0 < float(volume_percentile) < 1
        )
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "minute_config_invalid", "Minute research parameters are invalid")
    evaluation_start = parse_day(
        config.get("evaluation_start_date", trading_calendar[0] if trading_calendar else None),
        "minute evaluation start date",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", trading_calendar[-1] if trading_calendar else None),
        "minute evaluation end date",
    )
    if evaluation_end < evaluation_start:
        raise CliError(2, "minute_config_invalid", "Minute evaluation window is invalid")

    days_by_date = {str(item["date"]): item["bars"] for item in minute_days}
    feature_by_date: dict[str, dict[str, Any]] = {}
    prior_returns: list[float] = []
    prior_volume_shares: list[float] = []
    for day_text in trading_calendar:
        bars = days_by_date.get(day_text)
        if bars is None:
            continue
        session_open = float(bars[0]["open"])
        opening_close = float(bars[29]["close"])
        late_base = float(bars[269]["close"])
        late_close = float(bars[299]["close"])
        total_volume = sum(float(item["volume"]) for item in bars)
        if min(session_open, opening_close, late_base) <= 0 or total_volume <= 0:
            raise CliError(4, "minute_market_data_invalid", "Minute feature denominator is not positive")
        late_return = late_close / late_base - 1
        late_volume_share = sum(float(item["volume"]) for item in bars[270:]) / total_volume
        opening_return = opening_close / session_open - 1
        rejection_return = late_close / opening_close - 1
        return_boundary = (
            percentile(prior_returns, return_percentile)
            if len(prior_returns) >= minimum_prior
            else None
        )
        volume_boundary = (
            percentile(prior_volume_shares, float(volume_percentile))
            if len(prior_volume_shares) >= minimum_prior
            and signal_family == "late_session_volume_momentum"
            else None
        )
        feature_by_date[day_text] = {
            "late_return": late_return,
            "late_volume_share": late_volume_share,
            "opening_return": opening_return,
            "rejection_return": rejection_return,
            "reference_count": len(prior_returns),
            "absolute_return_boundary": return_boundary,
            "volume_share_boundary": volume_boundary,
        }
        prior_returns.append(
            abs(late_return)
            if signal_family == "late_session_volume_momentum"
            else abs(opening_return)
        )
        prior_volume_shares.append(late_volume_share)

    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    returns: list[float] = []
    pnl_points: list[float] = []
    skipped_incomplete_pairs = 0
    for index_value in range(len(trading_calendar) - 1):
        signal_date = trading_calendar[index_value]
        execution_date = trading_calendar[index_value + 1]
        execution_day = parse_day(execution_date, "minute execution date")
        if not evaluation_start <= execution_day <= evaluation_end:
            continue
        signal_bars = days_by_date.get(signal_date)
        execution_bars = days_by_date.get(execution_date)
        feature = feature_by_date.get(signal_date)
        if signal_bars is None or execution_bars is None or feature is None:
            skipped_incomplete_pairs += 1
            continue
        return_boundary = feature["absolute_return_boundary"]
        volume_boundary = feature["volume_share_boundary"]
        if signal_family == "late_session_volume_momentum":
            triggered = bool(
                return_boundary is not None
                and volume_boundary is not None
                and abs(float(feature["late_return"])) >= float(return_boundary)
                and float(feature["late_volume_share"]) >= float(volume_boundary)
            )
            signed_signal = float(feature["late_return"])
        else:
            opening_return = float(feature["opening_return"])
            rejection_return = float(feature["rejection_return"])
            triggered = bool(
                return_boundary is not None
                and abs(opening_return) >= float(return_boundary)
                and opening_return * rejection_return < 0
                and abs(rejection_return) >= abs(opening_return)
            )
            signed_signal = rejection_return
        position = 0
        if triggered:
            position = 1 if signed_signal > 0 else -1
            if signal_direction == "reversal":
                position *= -1
        entry_price = float(execution_bars[0]["open"]) if position else None
        exit_price = float(execution_bars[-1]["close"]) if position else None
        gross_points = (
            position * (float(exit_price) - float(entry_price))
            if position
            else 0.0
        )
        cost_points = cost * 2 if position else 0.0
        net_points = gross_points - cost_points
        normalization_price = float(entry_price or execution_bars[0]["open"])
        normalized_return = net_points / normalization_price
        period = {
            "signal_date": signal_date,
            "execution_date": execution_date,
            "position": position,
            "end_of_day_position": 0,
            "entry_price_open": entry_price,
            "exit_price_close": exit_price,
            "gross_pnl_points": gross_points,
            "cost_points": cost_points,
            "net_pnl_points": net_points,
            "price_normalized_return": normalized_return,
            "turnover_sides": 2 if position else 0,
        }
        period_log.append(period)
        returns.append(normalized_return)
        pnl_points.append(net_points)
        if position:
            trade_log.append(
                {
                    "direction": "long" if position > 0 else "short",
                    "signal_date": signal_date,
                    "entry_date": execution_date,
                    "exit_date": execution_date,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "holding_periods": 1,
                    "gross_pnl_points": gross_points,
                    "cost_points": cost_points,
                    "net_pnl_points": net_points,
                    "exit_reason": "day_session_close",
                    "winning": net_points > 0,
                }
            )
    if not period_log:
        raise CliError(4, "minute_evaluation_period_empty", "No complete signal/execution minute pairs are available")
    if any(item["end_of_day_position"] != 0 for item in period_log):
        raise CliError(7, "overnight_exposure", "Minute research engine produced overnight exposure")
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    long_trades = [item for item in trade_log if item["direction"] == "long"]
    short_trades = [item for item in trade_log if item["direction"] == "short"]
    warnings = [
        "Research-only engine; it is unavailable to Agent Signal and Go Runtime trading paths",
        "TXFR1 is the only signal source; TXFR2 is ignored",
        "Every threshold uses prior complete days only; missing minute days are not imputed",
    ]
    if skipped_incomplete_pairs:
        warnings.append("Signal/execution pairs touching an incomplete TXFR1 trading day were skipped")
    return {
        "sample": {
            "start": period_log[0]["execution_date"],
            "end": period_log[-1]["execution_date"],
            "observations": len(period_log),
        },
        "parameters": {
            "signal_family": signal_family,
            "signal_direction": signal_direction,
            "minimum_prior_observations": minimum_prior,
            (
                "return_percentile"
                if signal_family == "late_session_volume_momentum"
                else "opening_drive_percentile"
            ): return_percentile,
            **(
                {"volume_share_percentile": volume_percentile}
                if volume_percentile is not None
                else {}
            ),
            "cost_points_per_side": cost,
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (annualization / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(annualization),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation > 0 else None,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "turnover_sides": len(trade_log) * 2,
            "skipped_incomplete_signal_execution_pairs": skipped_incomplete_pairs,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "minute_integrity_evidence": {
            "signal_contract": "TXFR1",
            "signal_information_cutoff": "prior_complete_day_session_minutes",
            "reference_includes_current": False,
            "reference_uses_future_observations": False,
            "txfr2_signal_use": False,
            "missing_bar_imputation": False,
            "entry": "next_complete_day_session_08:46_bar_open",
            "exit": "same_day_session_13:45_bar_close",
            "position_after_day_close": 0,
        },
        "feature_log": [
            {"date": day_text, **feature_by_date[day_text]}
            for day_text in trading_calendar
            if day_text in feature_by_date
        ],
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": warnings,
    }


def run_same_day_opening_intraday(
    minute_days: list[dict[str, Any]],
    trading_calendar: list[str],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    hypothesis: dict[str, Any],
    regime_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    """Evaluate one frozen same-day opening hypothesis without reading future bars."""
    frozen = hypothesis.get("parameters")
    if not isinstance(frozen, dict):
        raise CliError(2, "opening_hypothesis_invalid", "Opening hypothesis parameters are missing")
    signal_family = str(frozen.get("signal_family", ""))
    signal_direction = str(frozen.get("signal_direction", ""))
    observation_minutes = int(frozen.get("observation_minutes", 0))
    minimum_prior = int(frozen.get("minimum_prior_observations", 0))
    feature_percentile = float(frozen.get("feature_percentile", -1))
    exit_spec = frozen.get("exit")
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 0))
    if (
        signal_family
        not in {
            "opening_impulse",
            "opening_range_close_location",
            "opening_volume_expansion",
            "failed_opening_drive",
        }
        or signal_direction not in {"continuation", "reversal"}
        or not 5 <= observation_minutes < 300
        or minimum_prior < 2
        or not 0 < feature_percentile < 1
        or not isinstance(exit_spec, dict)
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "opening_hypothesis_invalid", "Opening hypothesis parameters are invalid")
    exit_type = str(exit_spec.get("type", ""))
    holding_minutes = int(exit_spec.get("holding_minutes", 0))
    if exit_type not in {"fixed_holding", "day_close"} or (
        exit_type == "fixed_holding"
        and (holding_minutes <= 0 or observation_minutes + holding_minutes > 300)
    ):
        raise CliError(2, "opening_hypothesis_invalid", "Opening exit definition is invalid")
    stop_multiple = frozen.get("stop_loss_opening_range_multiple")
    target_multiple = frozen.get("take_profit_opening_range_multiple")
    if stop_multiple is not None:
        stop_multiple = float(stop_multiple)
    if target_multiple is not None:
        target_multiple = float(target_multiple)
    if (stop_multiple is not None and stop_multiple <= 0) or (
        target_multiple is not None and target_multiple <= 0
    ):
        raise CliError(2, "opening_hypothesis_invalid", "Protective exit multiples must be positive")

    eligibility = hypothesis.get("regime_eligibility")
    if (regime_spec is None) != (eligibility is None):
        raise CliError(
            2,
            "opening_regime_gate_invalid",
            "Opening Regime gate requires both a versioned specification and eligibility",
        )
    if eligibility is not None and (
        not isinstance(eligibility, dict)
        or not isinstance(eligibility.get("applicable"), list)
        or not eligibility["applicable"]
    ):
        raise CliError(2, "opening_regime_gate_invalid", "Opening Regime eligibility is invalid")
    if eligibility is not None:
        rules = eligibility["applicable"]
        rule = rules[0] if len(rules) == 1 and isinstance(rules[0], dict) else {}
        direction = rule.get("direction")
        expected_position = "long" if direction == "Bull" else "short" if direction == "Bear" else None
        if (
            len(rules) != 1
            or set(rule.get("volatility", [])) != {"Low", "Normal", "High"}
            or rule.get("allowed_position") != expected_position
        ):
            raise CliError(
                2,
                "opening_regime_gate_invalid",
                "Opening Regime gate must declare exactly one Bull-long or Bear-short specialist",
            )

    evaluation_start = parse_day(
        config.get("evaluation_start_date", trading_calendar[0] if trading_calendar else None),
        "opening evaluation start date",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", trading_calendar[-1] if trading_calendar else None),
        "opening evaluation end date",
    )
    if evaluation_end < evaluation_start:
        raise CliError(2, "opening_hypothesis_invalid", "Opening evaluation window is invalid")

    days_by_date = {str(item["date"]): item["bars"] for item in minute_days}
    signal_contract = str(minute_days[0].get("contract", "unknown")) if minute_days else "unknown"
    regime_by_date = (
        {item["date"]: item for item in tag_regimes(regime_price_series, regime_spec)}
        if regime_spec is not None
        else {}
    )
    prior_regime_date_by_execution: dict[str, str | None] = {}
    prior_trading_day: str | None = None
    for calendar_day in trading_calendar:
        prior_regime_date_by_execution[calendar_day] = prior_trading_day
        prior_trading_day = calendar_day
    prior_strengths: list[float] = []
    feature_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    trade_log: list[dict[str, Any]] = []
    returns: list[float] = []
    pnl_points: list[float] = []
    for day_text in trading_calendar:
        bars = days_by_date.get(day_text)
        if bars is None:
            continue
        observation = bars[:observation_minutes]
        session_open = float(observation[0]["open"])
        observation_close = float(observation[-1]["close"])
        opening_high = max(float(item["high"]) for item in observation)
        opening_low = min(float(item["low"]) for item in observation)
        opening_range = opening_high - opening_low
        if session_open <= 0 or opening_range < 0:
            raise CliError(4, "minute_market_data_invalid", "Opening feature denominator is invalid")
        opening_return = observation_close / session_open - 1
        close_location = (
            ((observation_close - opening_low) / opening_range) * 2 - 1
            if opening_range > 0
            else 0.0
        )
        opening_volume = sum(float(item["volume"]) for item in observation)
        half_index = max(1, observation_minutes // 2) - 1
        half_close = float(observation[half_index]["close"])
        first_half_return = half_close / session_open - 1
        second_half_return = observation_close / half_close - 1 if half_close > 0 else 0.0
        family_condition = True
        if signal_family == "opening_impulse":
            strength = abs(opening_return)
            signed_signal = opening_return
        elif signal_family == "opening_range_close_location":
            strength = abs(close_location)
            signed_signal = close_location
        elif signal_family == "opening_volume_expansion":
            strength = opening_volume
            signed_signal = opening_return
            family_condition = opening_return != 0
        else:
            strength = abs(first_half_return)
            signed_signal = second_half_return
            minimum_retracement = float(frozen.get("minimum_retracement_fraction", 0.5))
            if not 0 < minimum_retracement <= 2:
                raise CliError(2, "opening_hypothesis_invalid", "Retracement fraction is invalid")
            family_condition = bool(
                first_half_return * second_half_return < 0
                and abs(second_half_return) >= abs(first_half_return) * minimum_retracement
            )
        boundary = (
            percentile(prior_strengths, feature_percentile)
            if len(prior_strengths) >= minimum_prior
            else None
        )
        triggered = bool(
            boundary is not None
            and family_condition
            and strength >= float(boundary)
            and signed_signal != 0
        )
        position = 0
        if triggered:
            position = 1 if signed_signal > 0 else -1
            if signal_direction == "reversal":
                position *= -1
        raw_position = position
        regime_information_date = prior_regime_date_by_execution.get(day_text)
        regime_tag = (
            regime_by_date.get(regime_information_date)
            if regime_information_date is not None
            else None
        )
        regime_applicable = None
        regime_decision_reason = "regime_gate_not_configured"
        if eligibility is not None:
            if regime_tag is None:
                position = 0
                regime_applicable = False
                regime_decision_reason = "prior_complete_regime_unavailable"
            else:
                position, regime_applicable, regime_decision_reason = regime_position(
                    raw_position,
                    regime_tag,
                    eligibility,
                )
        feature = {
            "date": day_text,
            "information_cutoff": observation[-1]["timestamp"],
            "observation_minutes": observation_minutes,
            "opening_return": opening_return,
            "opening_range": opening_range,
            "opening_close_location": close_location,
            "opening_volume": opening_volume,
            "first_half_return": first_half_return,
            "second_half_return": second_half_return,
            "feature_strength": strength,
            "reference_count": len(prior_strengths),
            "feature_boundary": boundary,
            "family_condition": family_condition,
            "triggered": triggered,
            "raw_position": raw_position,
            "position_after_regime_gate": position,
            "regime_information_date": regime_information_date,
            "regime_direction": regime_tag.get("direction") if regime_tag else None,
            "regime_volatility": regime_tag.get("volatility") if regime_tag else None,
            "regime_applicable": regime_applicable,
            "regime_decision_reason": regime_decision_reason,
        }
        feature_log.append(feature)
        prior_strengths.append(strength)

        trading_day = parse_day(day_text, "opening execution date")
        if not evaluation_start <= trading_day <= evaluation_end:
            continue
        entry_index = observation_minutes
        scheduled_exit_index = (
            observation_minutes + holding_minutes - 1
            if exit_type == "fixed_holding"
            else len(bars) - 1
        )
        entry_price = float(bars[entry_index]["open"]) if position else None
        exit_price = None
        exit_timestamp = None
        exit_reason = None
        if position:
            stop_price = (
                float(entry_price) - position * opening_range * float(stop_multiple)
                if stop_multiple is not None
                else None
            )
            target_price = (
                float(entry_price) + position * opening_range * float(target_multiple)
                if target_multiple is not None
                else None
            )
            for bar_index in range(entry_index, scheduled_exit_index + 1):
                bar = bars[bar_index]
                bar_open = float(bar["open"])
                bar_high = float(bar["high"])
                bar_low = float(bar["low"])
                stop_gap = bool(
                    stop_price is not None
                    and ((position > 0 and bar_open <= stop_price) or (position < 0 and bar_open >= stop_price))
                )
                target_gap = bool(
                    target_price is not None
                    and ((position > 0 and bar_open >= target_price) or (position < 0 and bar_open <= target_price))
                )
                stop_touched = bool(
                    stop_price is not None
                    and ((position > 0 and bar_low <= stop_price) or (position < 0 and bar_high >= stop_price))
                )
                target_touched = bool(
                    target_price is not None
                    and ((position > 0 and bar_high >= target_price) or (position < 0 and bar_low <= target_price))
                )
                if stop_gap:
                    exit_price, exit_reason = bar_open, "stop_loss_gap"
                elif target_gap:
                    exit_price, exit_reason = bar_open, "take_profit_gap"
                elif stop_touched:
                    exit_price, exit_reason = float(stop_price), "stop_loss"
                elif target_touched:
                    exit_price, exit_reason = float(target_price), "take_profit"
                elif bar_index == scheduled_exit_index:
                    exit_price = float(bar["close"])
                    exit_reason = exit_type
                if exit_reason is not None:
                    exit_timestamp = bar["timestamp"]
                    break
        gross_points = (
            position * (float(exit_price) - float(entry_price)) if position else 0.0
        )
        cost_points = cost * 2 if position else 0.0
        net_points = gross_points - cost_points
        normalization_price = float(entry_price or bars[entry_index]["open"])
        normalized_return = net_points / normalization_price
        period_log.append(
            {
                "signal_date": day_text,
                "position": position,
                "raw_position": raw_position,
                "regime_information_date": regime_information_date,
                "regime_direction": regime_tag.get("direction") if regime_tag else None,
                "regime_volatility": regime_tag.get("volatility") if regime_tag else None,
                "regime_decision_reason": regime_decision_reason,
                "end_of_day_position": 0,
                "gross_pnl_points": gross_points,
                "cost_points": cost_points,
                "net_pnl_points": net_points,
                "price_normalized_return": normalized_return,
                "turnover_sides": 2 if position else 0,
            }
        )
        returns.append(normalized_return)
        pnl_points.append(net_points)
        if position:
            trade_log.append(
                {
                    "direction": "long" if position > 0 else "short",
                    "signal_date": day_text,
                    "regime_information_date": regime_information_date,
                    "regime_direction": regime_tag.get("direction") if regime_tag else None,
                    "regime_volatility": regime_tag.get("volatility") if regime_tag else None,
                    "regime_decision_reason": regime_decision_reason,
                    "information_cutoff": observation[-1]["timestamp"],
                    "entry_date": day_text,
                    "entry_timestamp": bars[entry_index]["timestamp"],
                    "entry_price": entry_price,
                    "exit_date": day_text,
                    "exit_timestamp": exit_timestamp,
                    "exit_price": exit_price,
                    "exit_reason": exit_reason,
                    "end_of_day_position": 0,
                    "gross_pnl_points": gross_points,
                    "cost_points": cost_points,
                    "net_pnl_points": net_points,
                    "winning": net_points > 0,
                }
            )
    if not period_log:
        raise CliError(4, "minute_evaluation_period_empty", "No complete opening observations are available")
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0.0
    total_return = math.prod(1 + value for value in returns) - 1
    long_trades = [item for item in trade_log if item["direction"] == "long"]
    short_trades = [item for item in trade_log if item["direction"] == "short"]
    return {
        "sample": {
            "start": period_log[0]["signal_date"],
            "end": period_log[-1]["signal_date"],
            "observations": len(period_log),
        },
        "parameters": {**json_safe(frozen), "cost_points_per_side": cost, "point_value_twd": point_value},
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (annualization / len(returns)) - 1 if total_return > -1 else None
            ),
            "annualized_volatility": deviation * math.sqrt(annualization),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation > 0 else None,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "market_exposure_ratio": len(trade_log) / len(period_log),
            "cash_ratio": 1 - len(trade_log) / len(period_log),
            "round_trips": len(trade_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": sum(item["winning"] for item in trade_log) / len(trade_log) if trade_log else None,
            "turnover_sides": len(trade_log) * 2,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
        },
        "minute_integrity_evidence": {
            "signal_contract": signal_contract,
            "signal_information_cutoff": "same_day_frozen_completed_opening_window",
            "entry_uses_next_bar_open": True,
            "reference_includes_current": False,
            "reference_uses_future_observations": False,
            "same_bar_stop_and_target_resolution": "stop_first",
            "gap_beyond_protective_exit_resolution": "bar_open",
            "position_after_day_close": 0,
        },
        "regime_integrity_evidence": {
            "gate_uses_prior_complete_day": eligibility is not None,
            "same_day_regime_use": False,
            "future_regime_use": False,
            "forbidden_or_uncertain_exposure_observations": (
                sum(
                    1
                    for item in period_log
                    if item["position"] != 0
                    and item["regime_decision_reason"] != "regime_and_signal_match"
                )
                if eligibility is not None
                else 0
            ),
        },
        "feature_log": feature_log,
        "period_log": period_log,
        "trade_log": trade_log,
        "round_trip_log": trade_log,
        "warnings": [
            "Research-only engine; it is unavailable to Agent Signal and Go Runtime trading paths",
            "Signals use completed same-day opening bars and execute only at the next bar open",
            "Every threshold uses prior complete opening windows only; same-day future bars are excluded",
        ],
    }


def run_day_flat_feature_intraday(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    product_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    """Evaluate one predeclared prior-day feature on next-day open-to-close P&L."""
    if regime_spec is None or product_spec is None:
        raise CliError(
            4,
            "versioned_spec_required",
            "Day-Flat Feature research requires versioned Regime and Product Specs",
        )
    validate_day_flat_feature_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    signal_family = str(config.get("signal_family", ""))
    signal_direction = str(config.get("signal_direction", ""))
    frozen_signal_family = str(frozen.get("signal_family", ""))
    frozen_signal_direction = str(frozen.get("signal_direction", ""))
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    entry_percentile = float(config.get("entry_percentile", -1))
    volume_lookback = int(config.get("volume_lookback", 0))
    minimum_volume_ratio = float(config.get("minimum_volume_ratio", 0))
    minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
    comparison_warmup = int(
        config.get(
            "comparison_warmup",
            max(minimum_reference, volume_lookback) + 1,
        )
    )
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 0))
    parameters: dict[str, int | float] = {
        "reference_observations": reference_observations,
        "entry_percentile": entry_percentile,
        "volume_lookback": volume_lookback,
        "minimum_volume_ratio": minimum_volume_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_expiry_days < 1
        or comparison_warmup <= 0
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "Day-Flat Feature backtest parameters are invalid")
    validate_day_flat_feature_constraints(
        signal_family=signal_family,
        signal_direction=signal_direction,
        entry_percentile=entry_percentile,
        volume_lookback=volume_lookback,
        minimum_volume_ratio=minimum_volume_ratio,
    )
    if (
        signal_family != frozen_signal_family
        or signal_direction != frozen_signal_direction
    ):
        raise CliError(
            2,
            "frozen_signal_definition_mismatch",
            "Config signal family and direction must match the predeclared Candidate",
        )
    validate_parameter_space(strategy, parameters)
    if len(curve_series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "Day-Flat Feature history is insufficient")

    regime_tags = tag_regimes(regime_price_series, regime_spec)
    regime_by_date = {item["date"]: item for item in regime_tags}
    close_by_date = {item["date"]: float(item["close"]) for item in regime_price_series}
    if any(item["date"] not in regime_by_date for item in curve_series):
        raise CliError(4, "regime_alignment_failed", "Day-Flat Feature and Regime dates do not align")
    feature_records = build_feature_observations(
        curve_series,
        signal_family=signal_family,
        reference_observations=reference_observations,
        minimum_reference_observations=minimum_reference,
        entry_percentile=entry_percentile,
        volume_lookback=volume_lookback,
        minimum_volume_ratio=minimum_volume_ratio,
        minimum_expiry_days=minimum_expiry_days,
    )
    evaluation_start = parse_day(
        config.get("evaluation_start_date", curve_series[comparison_warmup - 1]["date"]),
        "evaluation start date",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", curve_series[-1]["date"]),
        "evaluation end date",
    )
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(curve_series) - 1)
        if evaluation_start <= parse_day(curve_series[index]["date"], "market date")
        and parse_day(curve_series[index + 1]["date"], "market date") <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "No Day-Flat Feature observations are in range")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    state_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_observations = 0
    uncertain_exposure_observations = 0
    reference_ready_observations = 0
    feature_threshold_observations = 0
    volume_filter_observations = 0
    direction_filter_cash_observations = 0
    execution_contract_change_cash_observations = 0
    expiry_safety_cash_observations = 0

    for index in eligible_indices:
        signal_observation = curve_series[index]
        execution_observation = curve_series[index + 1]
        feature = feature_records[index]
        tag = regime_by_date[signal_observation["date"]]
        allowed_positions = day_flat_allowed_positions(
            tag,
            eligibility,
        )
        regime_applicable = allowed_positions is not None
        contract = feature.get("near_contract")
        contract_unchanged = bool(
            contract and execution_observation.get("near_contract") == contract
        )
        expiry_safe = price_shock_expiry_safe(
            execution_observation,
            minimum_expiry_days,
        )
        strength = feature.get("feature_strength")
        boundary = feature.get("entry_boundary")
        threshold_passed = bool(
            strength is not None
            and boundary is not None
            and float(strength) >= float(boundary)
        )
        position = 0
        reason = "cash"
        if not feature["signal_contract_eligible"]:
            reason = "signal_contract_ineligible_cash"
        elif not feature["ohlcv_complete"]:
            reason = "signal_ohlcv_incomplete_cash"
        elif not regime_applicable:
            reason = "regime_cash"
        elif not feature["reference_ready"]:
            reason = "reference_warmup_cash"
        elif not contract_unchanged:
            reason = "execution_contract_changed_cash"
        elif not expiry_safe:
            reason = "expiry_safety_cash"
        elif not threshold_passed:
            reason = "feature_below_threshold_cash"
        elif not feature["volume_filter_passed"]:
            reason = "volume_filter_cash"
        else:
            raw_position = position_for_signal(
                float(feature["signed_feature"]),
                signal_direction,
            )
            raw_position_name = "long" if raw_position > 0 else "short"
            if raw_position_name not in allowed_positions:
                direction_filter_cash_observations += 1
                reason = "signal_direction_not_allowed_cash"
            else:
                position = raw_position
                reason = f"{signal_family}_{signal_direction}_{raw_position_name}"

        open_price = None
        close_price = None
        gross_points = 0.0
        if position:
            open_price = execution_observation["open_by_contract"].get(str(contract))
            close_price = execution_observation["close_by_contract"].get(str(contract))
            if open_price is None or close_price is None:
                raise CliError(
                    4,
                    "intraday_contract_price_missing",
                    "Day-Flat Feature held contract is missing execution-day open or close",
                    {
                        "signal_date": signal_observation["date"],
                        "execution_date": execution_observation["date"],
                        "held_contract": contract,
                    },
                )
            gross_points = position * (float(close_price) - float(open_price))
        normalization_price = float(
            open_price
            or execution_observation.get("near_settlement")
            or signal_observation.get("near_settlement")
            or 1.0
        )
        cost_points = cost * 2 if position else 0.0
        net_points = gross_points - cost_points
        normalized = net_points / normalization_price
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        period_log.append(
            {
                "signal_date": signal_observation["date"],
                "execution_date": execution_observation["date"],
                "effective_to": execution_observation["date"],
                "position": position,
                "end_of_day_position": 0,
                "held_contract": contract if position else None,
                "entry_price_open": open_price,
                "exit_price_close": close_price,
                "gross_pnl_points": gross_points,
                "cost_points": cost_points,
                "net_pnl_points": net_points,
                "normalization_price": normalization_price,
                "price_normalized_return": normalized,
                "turnover_sides": 2 if position else 0,
            }
        )
        if position:
            round_trip_log.append(
                {
                    "direction": "long" if position > 0 else "short",
                    "signal_date": signal_observation["date"],
                    "entry_date": execution_observation["date"],
                    "exit_date": execution_observation["date"],
                    "held_contract": contract,
                    "entry_price": float(open_price),
                    "exit_price": float(close_price),
                    "holding_periods": 1,
                    "net_pnl_points": net_points,
                    "exit_reason": "day_session_close",
                    "winning": net_points > 0,
                }
            )

        applicable_observations += int(regime_applicable)
        forbidden_exposure_observations += int(not regime_applicable and position != 0)
        is_uncertain = tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)
        reference_ready_observations += int(feature["reference_ready"])
        feature_threshold_observations += int(threshold_passed)
        volume_filter_observations += int(feature["volume_filter_passed"])
        execution_contract_change_cash_observations += int(not contract_unchanged and position == 0)
        expiry_safety_cash_observations += int(not expiry_safe and position == 0)
        state_log.append(
            {
                "signal_date": signal_observation["date"],
                "execution_date": execution_observation["date"],
                "signal_near_contract": contract,
                "execution_near_contract": execution_observation.get("near_contract"),
                "signal_family": signal_family,
                "signal_direction": signal_direction,
                "signed_feature": feature.get("signed_feature"),
                "feature_strength": strength,
                "reference_count": feature.get("reference_count"),
                "entry_boundary": boundary,
                "volume_ratio": feature.get("volume_ratio"),
                "volume_filter_passed": feature["volume_filter_passed"],
                "reference_ready": feature["reference_ready"],
                "feature_threshold_passed": threshold_passed,
                "execution_contract_unchanged": contract_unchanged,
                "execution_expiry_safe": expiry_safe,
                "regime_direction": tag["direction"],
                "regime_volatility": tag["volatility"],
                "regime_applicable": regime_applicable,
                "allowed_positions": sorted(allowed_positions or []),
                "intraday_position": position,
                "end_of_day_position": 0,
                "event": reason,
            }
        )

    if any(item["end_of_day_position"] != 0 for item in period_log):
        raise CliError(7, "overnight_exposure", "Day-Flat Feature produced overnight exposure")
    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    first_execution_date = curve_series[eligible_indices[0] + 1]["date"]
    last_execution_date = curve_series[eligible_indices[-1] + 1]["date"]
    long_trades = [item for item in round_trip_log if item["direction"] == "long"]
    short_trades = [item for item in round_trip_log if item["direction"] == "short"]
    return {
        "sample": {
            "start": first_execution_date,
            "end": last_execution_date,
            "observations": len(returns),
        },
        "parameters": {
            "signal_family": signal_family,
            "signal_direction": signal_direction,
            **parameters,
            "minimum_reference_observations": minimum_reference,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "cost_interpretation": "entry_and_exit_outright_side",
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": (
                (1 + total_return) ** (annualization / len(returns)) - 1
                if total_return > -1
                else None
            ),
            "annualized_volatility": deviation * math.sqrt(annualization),
            "sharpe_zero_rate": mean_return / deviation * math.sqrt(annualization) if deviation > 0 else None,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": len(round_trip_log) * 2,
            "positive_period_ratio": sum(value > 0 for value in pnl_points) / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions) / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": close_by_date[last_execution_date] / close_by_date[first_execution_date] - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": forbidden_exposure_observations / len(positions),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": uncertain_exposure_observations / len(positions),
            "reference_ready_observations": reference_ready_observations,
            "feature_threshold_observations": feature_threshold_observations,
            "volume_filter_observations": volume_filter_observations,
            "direction_filter_cash_observations": direction_filter_cash_observations,
            "execution_contract_change_cash_observations": execution_contract_change_cash_observations,
            "expiry_safety_cash_observations": expiry_safety_cash_observations,
            "expiry_unsafe_exposure_observations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
            "missing_held_contract_price_observations": 0,
            "round_trips": len(round_trip_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": sum(item["winning"] for item in round_trip_log) / len(round_trip_log) if round_trip_log else None,
            "average_holding_days": 1 if round_trip_log else None,
        },
        "intraday_integrity_evidence": {
            "signal_information_cutoff": "prior_complete_day_session_ohlcv",
            "reference_includes_current": False,
            "reference_uses_future_observations": False,
            "execution_price_method": "same_explicit_near_contract_next_day_open_to_close",
            "position_after_day_close": 0,
            "overnight_exposure_observations": 0,
            "held_contract_substitution_allowed": False,
            "missing_held_contract_price_observations": 0,
            "cost_interpretation": "two_outright_sides_per_active_day",
            "product_spec_id": product_spec.get("product_spec_id"),
            "product_spec_version": str(product_spec.get("version")),
        },
        "regime_evidence": {
            "regime_spec_id": regime_spec.get("regime_spec_id"),
            "regime_spec_version": str(regime_spec.get("version")),
            "historical_decision_role": "backtest evidence only",
            "applicable_regime_observations": applicable_observations,
        },
        "data_reuse_evidence": json_safe(strategy.get("data_reuse_policy")),
        "state_log": state_log,
        "period_log": period_log,
        "trade_log": round_trip_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "Research-only engine; it is not available to Strategy Signal Runtime or trading paths",
            "Daily open and close are not guaranteed execution prices; Paper requires slippage and cost calibration",
            "Every rolling boundary excludes the signal day and all future observations",
            "Previously inspected history makes this exploratory evidence, not independent validation",
        ],
    }


def run_prior_day_carry_intraday(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    product_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    """以前一完整日盤訊號決定次日日內 open-to-close 部位，收盤後固定歸零。"""
    if regime_spec is None or product_spec is None:
        raise CliError(
            4,
            "versioned_spec_required",
            "Prior-Day Carry Intraday 必須使用版本化 Regime 與 Product Spec",
        )
    validate_prior_day_intraday_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    lower_entry = float(config.get("lower_entry_percentile", -1))
    upper_entry = float(config.get("upper_entry_percentile", -1))
    minimum_volume_ratio = float(
        config.get("minimum_next_to_near_volume_ratio", -1)
    )
    maximum_volume_ratio = float(
        frozen.get("maximum_next_to_near_volume_ratio", 0)
    )
    minimum_expiry_days = int(
        config.get("minimum_trading_days_to_expiry", 0)
    )
    comparison_warmup = int(
        config.get("comparison_warmup", minimum_reference + 1)
    )
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 0))
    parameters = {
        "reference_observations": reference_observations,
        "lower_entry_percentile": lower_entry,
        "upper_entry_percentile": upper_entry,
        "minimum_next_to_near_volume_ratio": minimum_volume_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_volume_ratio <= 0
        or maximum_volume_ratio <= minimum_volume_ratio
        or minimum_expiry_days < 1
        or comparison_warmup <= 0
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "Prior-Day Carry Intraday 回測參數無效")
    validate_prior_day_intraday_constraints(
        lower_entry=lower_entry,
        upper_entry=upper_entry,
    )
    validate_parameter_space(strategy, parameters)
    if len(curve_series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "日內策略回測資料不足")

    regime_tags = tag_regimes(regime_price_series, regime_spec)
    regime_by_date = {item["date"]: item for item in regime_tags}
    close_by_date = {
        item["date"]: float(item["close"]) for item in regime_price_series
    }
    for observation in curve_series:
        if observation["date"] not in regime_by_date:
            raise CliError(4, "regime_alignment_failed", "曲線與Regime價格日期無法對齊")

    def expiry_safe(observation: dict[str, Any]) -> bool:
        return bool(
            observation.get("verified_last_trading_day") is not None
            and observation.get("trading_days_to_last_trading_day") is not None
            and int(observation["trading_days_to_last_trading_day"])
            > minimum_expiry_days
        )

    def curve_is_eligible(observation: dict[str, Any]) -> bool:
        ratio = observation.get("volume_ratio")
        return bool(
            observation.get("complete")
            and observation.get("near_open_interest") is not None
            and observation.get("next_open_interest") is not None
            and ratio is not None
            and minimum_volume_ratio <= float(ratio) < maximum_volume_ratio
            and expiry_safe(observation)
        )

    rolling_boundaries: list[dict[str, float | int | None]] = []
    qualified_slopes: list[float] = []
    for observation in curve_series:
        reference = qualified_slopes[-reference_observations:]
        rolling_boundaries.append(
            {
                "reference_count": len(reference),
                "lower_entry": (
                    percentile(reference, lower_entry)
                    if len(reference) >= minimum_reference
                    else None
                ),
                "upper_entry": (
                    percentile(reference, upper_entry)
                    if len(reference) >= minimum_reference
                    else None
                ),
            }
        )
        if curve_is_eligible(observation):
            qualified_slopes.append(float(observation["monthly_slope"]))

    evaluation_start = parse_day(
        config.get(
            "evaluation_start_date",
            curve_series[comparison_warmup - 1]["date"],
        ),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", curve_series[-1]["date"]),
        "評估結束日期",
    )
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(curve_series) - 1)
        if evaluation_start
        <= parse_day(curve_series[index]["date"], "資料日期")
        and parse_day(curve_series[index + 1]["date"], "資料日期")
        <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定期間沒有日內策略資料")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    state_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_observations = 0
    uncertain_exposure_observations = 0
    curve_eligible_observations = 0
    reference_ready_observations = 0
    execution_contract_change_cash_observations = 0
    expiry_safety_cash_observations = 0
    turnover_sides = 0

    for index in eligible_indices:
        signal_observation = curve_series[index]
        execution_observation = curve_series[index + 1]
        boundaries = rolling_boundaries[index]
        tag = regime_by_date[signal_observation["date"]]
        is_regime_applicable = term_structure_regime_applicable(
            tag,
            eligibility,
            directional=True,
        )
        signal_curve_eligible = curve_is_eligible(signal_observation)
        contract = signal_observation.get("near_contract")
        execution_pair_unchanged = bool(
            contract
            and execution_observation.get("near_contract") == contract
        )
        execution_expiry_safe = expiry_safe(execution_observation)
        boundaries_ready = (
            boundaries["lower_entry"] is not None
            and boundaries["upper_entry"] is not None
        )
        position = 0
        reason = "cash"
        slope = signal_observation.get("monthly_slope")
        if not signal_curve_eligible:
            reason = "signal_curve_ineligible_cash"
        elif not is_regime_applicable:
            reason = "regime_cash"
        elif not boundaries_ready:
            reason = "reference_warmup_cash"
        elif not execution_pair_unchanged:
            reason = "execution_contract_changed_cash"
        elif not execution_expiry_safe:
            reason = "expiry_safety_cash"
        elif slope is not None and float(slope) <= float(boundaries["lower_entry"]):
            position = 1
            reason = "intraday_long"
        elif slope is not None and float(slope) >= float(boundaries["upper_entry"]):
            position = -1
            reason = "intraday_short"

        gross_points = 0.0
        open_price = None
        close_price = None
        if position:
            open_price = execution_observation["open_by_contract"].get(str(contract))
            close_price = execution_observation["close_by_contract"].get(str(contract))
            if open_price is None or close_price is None:
                raise CliError(
                    4,
                    "intraday_contract_price_missing",
                    "日內持有契約缺少執行日open或close",
                    {
                        "signal_date": signal_observation["date"],
                        "execution_date": execution_observation["date"],
                        "held_contract": contract,
                        "open_available": open_price is not None,
                        "close_available": close_price is not None,
                    },
                )
            gross_points = position * (float(close_price) - float(open_price))
        normalization_price = float(
            open_price
            or execution_observation.get("near_settlement")
            or signal_observation.get("near_settlement")
            or 1.0
        )
        cost_points = cost * 2 if position else 0.0
        net_points = gross_points - cost_points
        normalized = net_points / normalization_price
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        turnover_sides += 2 if position else 0
        period_log.append(
            {
                "signal_date": signal_observation["date"],
                "execution_date": execution_observation["date"],
                "effective_to": execution_observation["date"],
                "position": position,
                "end_of_day_position": 0,
                "held_contract": contract if position else None,
                "entry_price_open": open_price,
                "exit_price_close": close_price,
                "gross_pnl_points": gross_points,
                "cost_points": cost_points,
                "net_pnl_points": net_points,
                "normalization_price": normalization_price,
                "price_normalized_return": normalized,
                "turnover_sides": 2 if position else 0,
            }
        )
        if position:
            round_trip_log.append(
                {
                    "direction": "long" if position == 1 else "short",
                    "signal_date": signal_observation["date"],
                    "entry_date": execution_observation["date"],
                    "exit_date": execution_observation["date"],
                    "held_contract": contract,
                    "entry_price": float(open_price),
                    "exit_price": float(close_price),
                    "holding_periods": 1,
                    "net_pnl_points": net_points,
                    "exit_reason": "day_session_close",
                    "winning": net_points > 0,
                }
            )
        curve_eligible_observations += int(signal_curve_eligible)
        reference_ready_observations += int(boundaries_ready)
        execution_contract_change_cash_observations += int(
            not execution_pair_unchanged and position == 0
        )
        expiry_safety_cash_observations += int(
            not execution_expiry_safe and position == 0
        )
        applicable_observations += int(is_regime_applicable)
        forbidden_exposure_observations += int(
            not is_regime_applicable and position != 0
        )
        is_uncertain = (
            tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        )
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)
        bucket = regime_buckets[f"{tag['direction']}|{tag['volatility']}"]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_regime_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)
        state_log.append(
            {
                "signal_date": signal_observation["date"],
                "execution_date": execution_observation["date"],
                "signal_near_contract": signal_observation.get("near_contract"),
                "execution_near_contract": execution_observation.get("near_contract"),
                "monthly_slope": slope,
                "volume_ratio": signal_observation.get("volume_ratio"),
                "reference_count": boundaries["reference_count"],
                "lower_entry_boundary": boundaries["lower_entry"],
                "upper_entry_boundary": boundaries["upper_entry"],
                "signal_curve_eligible": signal_curve_eligible,
                "execution_pair_unchanged": execution_pair_unchanged,
                "execution_expiry_safe": execution_expiry_safe,
                "regime_direction": tag["direction"],
                "regime_volatility": tag["volatility"],
                "regime_applicable": is_regime_applicable,
                "intraday_position": position,
                "end_of_day_position": 0,
                "event": reason,
            }
        )

    if any(item["end_of_day_position"] != 0 for item in period_log):
        raise CliError(7, "overnight_exposure", "日內策略樣本出現隔夜部位")
    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / deviation * math.sqrt(annualization)
        if deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    long_trades = [item for item in round_trip_log if item["direction"] == "long"]
    short_trades = [item for item in round_trip_log if item["direction"] == "short"]
    first_execution_date = curve_series[eligible_indices[0] + 1]["date"]
    last_execution_date = curve_series[eligible_indices[-1] + 1]["date"]
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代Market Agent每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"]
                / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": math.prod(
                    1 + item for item in value["returns"]
                )
                - 1,
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    return {
        "sample": {
            "start": first_execution_date,
            "end": last_execution_date,
            "observations": len(returns),
        },
        "parameters": {
            **parameters,
            "minimum_reference_observations": minimum_reference,
            "maximum_next_to_near_volume_ratio": maximum_volume_ratio,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "cost_interpretation": "entry_and_exit_outright_side",
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover_sides,
            "positive_period_ratio": sum(value > 0 for value in pnl_points)
            / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions)
            / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": close_by_date[last_execution_date]
            / close_by_date[first_execution_date]
            - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": forbidden_exposure_observations
            / len(positions),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": uncertain_exposure_observations
            / len(positions),
            "curve_eligible_observations": curve_eligible_observations,
            "reference_ready_observations": reference_ready_observations,
            "execution_contract_change_cash_observations": execution_contract_change_cash_observations,
            "expiry_safety_cash_observations": expiry_safety_cash_observations,
            "expiry_unsafe_exposure_observations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
            "missing_held_contract_price_observations": 0,
            "round_trips": len(round_trip_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": (
                sum(item["winning"] for item in round_trip_log)
                / len(round_trip_log)
                if round_trip_log
                else None
            ),
            "average_holding_days": 1 if round_trip_log else None,
        },
        "intraday_integrity_evidence": {
            "signal_information_cutoff": "prior_complete_day_session_settlement",
            "execution_price_method": "same_explicit_near_contract_next_day_open_to_close",
            "position_after_day_close": 0,
            "overnight_exposure_observations": 0,
            "reference_includes_current": False,
            "reference_uses_future_observations": False,
            "held_contract_substitution_allowed": False,
            "missing_held_contract_price_observations": 0,
            "cost_interpretation": "two_outright_sides_per_active_day",
            "calendar_uses_contract_last_appearance": False,
            "product_spec_id": product_spec.get("product_spec_id"),
            "product_spec_version": str(product_spec.get("version")),
        },
        "regime_evidence": regime_evidence,
        "data_reuse_evidence": json_safe(strategy.get("data_reuse_policy")),
        "state_log": state_log,
        "period_log": period_log,
        "trade_log": round_trip_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "本策略只持有下一個完整日盤open-to-close，日盤收盤後固定為現金",
            "日線open與close不是保證可成交價格，Paper前仍須校正滑價與費用",
            "滾動曲線分位只使用訊號日前合格觀察",
            "既有歷史已被研究團隊看過，本結果只能作探索證據",
        ],
    }


def run_price_shock_intraday_reversal(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    product_spec: dict[str, Any] | None,
    *,
    execution_curve_series: list[dict[str, Any]] | None = None,
    execution_session: str = "day",
) -> dict[str, Any]:
    """以前一日明確 near 契約價格衝擊，建立次日日內反向部位。"""
    if regime_spec is None or product_spec is None:
        raise CliError(
            4,
            "versioned_spec_required",
            "Price-Shock Intraday Reversal 必須使用版本化 Regime 與 Product Spec",
        )
    same_date_night = execution_session == "night"
    if same_date_night:
        validate_price_shock_night_declaration(strategy)
    else:
        validate_price_shock_intraday_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    shock_percentile = float(config.get("shock_percentile", -1))
    atr_lookback = int(config.get("atr_lookback", 0))
    minimum_true_range_atr_ratio = float(
        config.get("minimum_true_range_atr_ratio", 0)
    )
    minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
    comparison_warmup = int(
        config.get(
            "comparison_warmup",
            max(minimum_reference, atr_lookback) + 1,
        )
    )
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 0))
    parameters = {
        "reference_observations": reference_observations,
        "shock_percentile": shock_percentile,
        "atr_lookback": atr_lookback,
        "minimum_true_range_atr_ratio": minimum_true_range_atr_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_expiry_days < 1
        or comparison_warmup <= 0
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(2, "config_invalid", "Price-Shock Intraday Reversal 回測參數無效")
    validate_price_shock_intraday_constraints(
        shock_percentile=shock_percentile,
        atr_lookback=atr_lookback,
        minimum_true_range_atr_ratio=minimum_true_range_atr_ratio,
    )
    validate_parameter_space(strategy, parameters)
    if len(curve_series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "Price-Shock 日內策略回測資料不足")

    regime_tags = tag_regimes(regime_price_series, regime_spec)
    regime_by_date = {item["date"]: item for item in regime_tags}
    close_by_date = {
        item["date"]: float(item["close"]) for item in regime_price_series
    }
    for observation in curve_series:
        if observation["date"] not in regime_by_date:
            raise CliError(4, "regime_alignment_failed", "價格衝擊與Regime日期無法對齊")
    shock_records = build_price_shock_observations(
        curve_series,
        reference_observations=reference_observations,
        minimum_reference_observations=minimum_reference,
        shock_percentile=shock_percentile,
        atr_lookback=atr_lookback,
        minimum_expiry_days=minimum_expiry_days,
    )
    execution_series = execution_curve_series or curve_series
    execution_by_date = {
        str(observation["date"]): observation for observation in execution_series
    }
    evaluation_start = parse_day(
        config.get(
            "evaluation_start_date",
            curve_series[comparison_warmup - 1]["date"],
        ),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", curve_series[-1]["date"]),
        "評估結束日期",
    )
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(curve_series) - 1)
        if evaluation_start
        <= parse_day(curve_series[index]["date"], "資料日期")
        and parse_day(curve_series[index + 1]["date"], "資料日期")
        <= evaluation_end
    ]
    if same_date_night:
        eligible_indices = [
            index
            for index in range(comparison_warmup - 1, len(curve_series))
            if evaluation_start
            <= parse_day(curve_series[index]["date"], "資料日期")
            <= evaluation_end
            and str(curve_series[index]["date"]) in execution_by_date
        ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定期間沒有價格衝擊Session資料")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    state_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_observations = 0
    uncertain_exposure_observations = 0
    signal_contract_eligible_observations = 0
    reference_ready_observations = 0
    shock_threshold_observations = 0
    true_range_filter_observations = 0
    execution_contract_change_cash_observations = 0
    expiry_safety_cash_observations = 0
    turnover_sides = 0

    for index in eligible_indices:
        signal_observation = curve_series[index]
        execution_observation = (
            execution_by_date[str(signal_observation["date"])]
            if same_date_night
            else curve_series[index + 1]
        )
        shock = shock_records[index]
        tag = regime_by_date[signal_observation["date"]]
        is_regime_applicable = term_structure_regime_applicable(
            tag,
            eligibility,
            directional=True,
        )
        contract = shock.get("near_contract")
        execution_contract_unchanged = bool(
            contract
            and execution_observation.get("near_contract") == contract
        )
        execution_expiry_safe = price_shock_expiry_safe(
            execution_observation,
            minimum_expiry_days,
        )
        absolute_return = shock.get("absolute_intraday_return")
        shock_boundary = shock.get("shock_boundary")
        true_range_atr_ratio = shock.get("true_range_atr_ratio")
        shock_triggered = bool(
            absolute_return is not None
            and shock_boundary is not None
            and float(absolute_return) >= float(shock_boundary)
        )
        range_filter_passed = bool(
            true_range_atr_ratio is not None
            and float(true_range_atr_ratio) >= minimum_true_range_atr_ratio
        )
        position = 0
        reason = "cash"
        if not shock["signal_contract_eligible"]:
            reason = "signal_contract_ineligible_cash"
        elif not shock["ohlc_complete"]:
            reason = "signal_ohlc_incomplete_cash"
        elif not is_regime_applicable:
            reason = "regime_cash"
        elif not shock["reference_ready"]:
            reason = "reference_warmup_cash"
        elif not execution_contract_unchanged:
            reason = "execution_contract_changed_cash"
        elif not execution_expiry_safe:
            reason = "expiry_safety_cash"
        elif not shock_triggered:
            reason = "shock_below_threshold_cash"
        elif not range_filter_passed:
            reason = "true_range_filter_cash"
        elif float(shock["intraday_return"]) > 0:
            position = -1
            reason = "positive_shock_intraday_short"
        elif float(shock["intraday_return"]) < 0:
            position = 1
            reason = "negative_shock_intraday_long"
        else:
            reason = "zero_return_cash"

        gross_points = 0.0
        open_price = None
        close_price = None
        if position:
            open_price = execution_observation["open_by_contract"].get(str(contract))
            close_price = execution_observation["close_by_contract"].get(str(contract))
            if open_price is None or close_price is None:
                raise CliError(
                    4,
                    "intraday_contract_price_missing",
                    "價格衝擊日內持有契約缺少執行日open或close",
                    {
                        "signal_date": signal_observation["date"],
                        "execution_date": execution_observation["date"],
                        "held_contract": contract,
                        "open_available": open_price is not None,
                        "close_available": close_price is not None,
                    },
                )
            gross_points = position * (float(close_price) - float(open_price))
        normalization_price = float(
            open_price
            or execution_observation.get("near_settlement")
            or signal_observation.get("near_settlement")
            or 1.0
        )
        cost_points = cost * 2 if position else 0.0
        net_points = gross_points - cost_points
        normalized = net_points / normalization_price
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        turnover_sides += 2 if position else 0
        period_log.append(
            {
                "signal_date": signal_observation["date"],
                "execution_date": execution_observation["date"],
                "effective_to": execution_observation["date"],
                "position": position,
                "end_of_day_position": 0,
                "held_contract": contract if position else None,
                "entry_price_open": open_price,
                "exit_price_close": close_price,
                "gross_pnl_points": gross_points,
                "cost_points": cost_points,
                "net_pnl_points": net_points,
                "normalization_price": normalization_price,
                "price_normalized_return": normalized,
                "turnover_sides": 2 if position else 0,
            }
        )
        if position:
            round_trip_log.append(
                {
                    "direction": "long" if position == 1 else "short",
                    "signal_date": signal_observation["date"],
                    "entry_date": execution_observation["date"],
                    "exit_date": execution_observation["date"],
                    "held_contract": contract,
                    "entry_price": float(open_price),
                    "exit_price": float(close_price),
                    "holding_periods": 1,
                    "net_pnl_points": net_points,
                    "exit_reason": "day_session_close",
                    "winning": net_points > 0,
                }
            )

        signal_contract_eligible_observations += int(
            shock["signal_contract_eligible"]
        )
        if position and same_date_night:
            round_trip_log[-1]["exit_reason"] = "night_session_close_0500"
        reference_ready_observations += int(shock["reference_ready"])
        shock_threshold_observations += int(shock_triggered)
        true_range_filter_observations += int(range_filter_passed)
        execution_contract_change_cash_observations += int(
            not execution_contract_unchanged and position == 0
        )
        expiry_safety_cash_observations += int(
            not execution_expiry_safe and position == 0
        )
        applicable_observations += int(is_regime_applicable)
        forbidden_exposure_observations += int(
            not is_regime_applicable and position != 0
        )
        is_uncertain = (
            tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        )
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)
        bucket = regime_buckets[f"{tag['direction']}|{tag['volatility']}"]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_regime_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)
        state_log.append(
            {
                "signal_date": signal_observation["date"],
                "execution_date": execution_observation["date"],
                "signal_near_contract": contract,
                "execution_near_contract": execution_observation.get("near_contract"),
                "intraday_return": shock.get("intraday_return"),
                "absolute_intraday_return": absolute_return,
                "true_range": shock.get("true_range"),
                "previous_contract_close": shock.get("previous_contract_close"),
                "shock_reference_count": shock.get("shock_reference_count"),
                "shock_boundary": shock_boundary,
                "atr_reference_count": shock.get("atr_reference_count"),
                "prior_atr": shock.get("prior_atr"),
                "true_range_atr_ratio": true_range_atr_ratio,
                "signal_contract_eligible": shock["signal_contract_eligible"],
                "reference_ready": shock["reference_ready"],
                "shock_triggered": shock_triggered,
                "true_range_filter_passed": range_filter_passed,
                "execution_contract_unchanged": execution_contract_unchanged,
                "execution_expiry_safe": execution_expiry_safe,
                "regime_direction": tag["direction"],
                "regime_volatility": tag["volatility"],
                "regime_applicable": is_regime_applicable,
                "intraday_position": position,
                "end_of_day_position": 0,
                "event": reason,
            }
        )

    if any(item["end_of_day_position"] != 0 for item in period_log):
        raise CliError(7, "overnight_exposure", "價格衝擊日內策略樣本出現隔夜部位")
    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / deviation * math.sqrt(annualization)
        if deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    long_trades = [item for item in round_trip_log if item["direction"] == "long"]
    short_trades = [item for item in round_trip_log if item["direction"] == "short"]
    first_execution_date = curve_series[
        eligible_indices[0] if same_date_night else eligible_indices[0] + 1
    ]["date"]
    last_execution_date = curve_series[
        eligible_indices[-1] if same_date_night else eligible_indices[-1] + 1
    ]["date"]
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代Market Agent每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"]
                / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": math.prod(
                    1 + item for item in value["returns"]
                )
                - 1,
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    return {
        "sample": {
            "start": first_execution_date,
            "end": last_execution_date,
            "observations": len(returns),
        },
        "parameters": {
            **parameters,
            "minimum_reference_observations": minimum_reference,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "cost_interpretation": "entry_and_exit_outright_side",
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover_sides,
            "positive_period_ratio": sum(value > 0 for value in pnl_points)
            / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions)
            / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": close_by_date[last_execution_date]
            / close_by_date[first_execution_date]
            - 1,
            "applicable_regime_observations": applicable_observations,
            "applicable_regime_ratio": applicable_observations / len(positions),
            "forbidden_regime_exposure_ratio": forbidden_exposure_observations
            / len(positions),
            "uncertain_regime_ratio": uncertain_observations / len(positions),
            "uncertain_regime_exposure_ratio": uncertain_exposure_observations
            / len(positions),
            "signal_contract_eligible_observations": signal_contract_eligible_observations,
            "reference_ready_observations": reference_ready_observations,
            "shock_threshold_observations": shock_threshold_observations,
            "true_range_filter_observations": true_range_filter_observations,
            "execution_contract_change_cash_observations": execution_contract_change_cash_observations,
            "expiry_safety_cash_observations": expiry_safety_cash_observations,
            "expiry_unsafe_exposure_observations": 0,
            "overnight_exposure_observations": 0,
            "end_of_day_open_position_observations": 0,
            "post_session_exposure_observations": 0,
            "calendar_midnight_exposure_observations": (
                len(round_trip_log) if same_date_night else 0
            ),
            "missing_held_contract_price_observations": 0,
            "round_trips": len(round_trip_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": (
                sum(item["winning"] for item in round_trip_log)
                / len(round_trip_log)
                if round_trip_log
                else None
            ),
            "average_holding_days": 1 if round_trip_log else None,
        },
        "intraday_integrity_evidence": {
            "signal_information_cutoff": "prior_complete_day_session_ohlc",
            "shock_return_method": "explicit_near_contract_close_divided_by_open_minus_one",
            "true_range_method": "explicit_near_high_low_and_previous_same_contract_close",
            "shock_reference_includes_current": False,
            "atr_reference_includes_current": False,
            "reference_uses_future_observations": False,
            "execution_price_method": (
                "same_explicit_near_contract_same_trading_date_night_open_to_close"
                if same_date_night
                else "same_explicit_near_contract_next_day_open_to_close"
            ),
            "execution_session": execution_session,
            "position_after_session_close": 0,
            "position_after_day_close": 0 if not same_date_night else "not_applicable",
            "overnight_exposure_observations": 0,
            "calendar_midnight_exposure_observations": (
                len(round_trip_log) if same_date_night else 0
            ),
            "held_contract_substitution_allowed": False,
            "missing_held_contract_price_observations": 0,
            "cost_interpretation": "two_outright_sides_per_active_day",
            "calendar_uses_contract_last_appearance": False,
            "product_spec_id": product_spec.get("product_spec_id"),
            "product_spec_version": str(product_spec.get("version")),
        },
        "regime_evidence": regime_evidence,
        "data_reuse_evidence": json_safe(strategy.get("data_reuse_policy")),
        "state_log": state_log,
        "period_log": period_log,
        "trade_log": round_trip_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            (
                "夜盤部位可能跨越曆日午夜，但只存在於單一連續夜盤並於次日05:00歸零"
                if same_date_night
                else "策略在日盤收盤後歸零"
            ),
            (
                "本策略只持有同交易日夜盤15:00至次日05:00，05:00後固定為現金"
                if same_date_night
                else "本策略只持有下一個完整日盤open-to-close，日盤收盤後固定為現金"
            ),
            "日線open與close不是保證可成交價格，Paper前仍須校正滑價與費用",
            "價格衝擊與ATR參考分布都排除訊號當日與未來資料",
            "既有歷史已被研究團隊看過，本結果只能作探索或前瞻所需證據",
        ],
    }


def run_price_shock_cross_session_reversal(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    night_curve_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    product_spec: dict[str, Any] | None,
) -> dict[str, Any]:
    """日盤衝擊後自夜盤持有至下一日盤，閉市跳空採下一open保守成交。"""
    if regime_spec is None or product_spec is None:
        raise CliError(
            4,
            "versioned_spec_required",
            "Price-Shock Cross-Session Reversal 必須使用版本化 Regime 與 Product Spec",
        )
    validate_price_shock_cross_session_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    shock_percentile = float(config.get("shock_percentile", -1))
    atr_lookback = int(config.get("atr_lookback", 0))
    minimum_true_range_atr_ratio = float(
        config.get("minimum_true_range_atr_ratio", 0)
    )
    minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
    protective_stop_points = float(config.get("protective_stop_points", 0))
    comparison_warmup = int(
        config.get(
            "comparison_warmup",
            max(minimum_reference, atr_lookback) + 1,
        )
    )
    cost = float(config.get("cost_points_per_side", -1))
    annualization = int(config.get("annualization_periods", 252))
    point_value = float(config.get("point_value_twd", 0))
    parameters = {
        "reference_observations": reference_observations,
        "shock_percentile": shock_percentile,
        "atr_lookback": atr_lookback,
        "minimum_true_range_atr_ratio": minimum_true_range_atr_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
        "protective_stop_points": protective_stop_points,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_expiry_days < 1
        or protective_stop_points <= 0
        or comparison_warmup <= 0
        or cost < 0
        or annualization <= 0
        or point_value <= 0
    ):
        raise CliError(
            2,
            "config_invalid",
            "Price-Shock Cross-Session Reversal 回測參數無效",
        )
    validate_price_shock_intraday_constraints(
        shock_percentile=shock_percentile,
        atr_lookback=atr_lookback,
        minimum_true_range_atr_ratio=minimum_true_range_atr_ratio,
    )
    validate_parameter_space(strategy, parameters)
    if len(curve_series) <= comparison_warmup:
        raise CliError(4, "insufficient_history", "Price-Shock跨Session回測資料不足")

    regime_tags = tag_regimes(regime_price_series, regime_spec)
    regime_by_date = {item["date"]: item for item in regime_tags}
    close_by_date = {
        item["date"]: float(item["close"]) for item in regime_price_series
    }
    for observation in curve_series:
        if observation["date"] not in regime_by_date:
            raise CliError(4, "regime_alignment_failed", "價格衝擊與Regime日期無法對齊")
    shock_records = build_price_shock_observations(
        curve_series,
        reference_observations=reference_observations,
        minimum_reference_observations=minimum_reference,
        shock_percentile=shock_percentile,
        atr_lookback=atr_lookback,
        minimum_expiry_days=minimum_expiry_days,
    )
    night_by_date = {
        str(observation["date"]): observation
        for observation in night_curve_series
    }
    evaluation_start = parse_day(
        config.get(
            "evaluation_start_date",
            curve_series[comparison_warmup - 1]["date"],
        ),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", curve_series[-1]["date"]),
        "評估結束日期",
    )
    eligible_indices = [
        index
        for index in range(comparison_warmup - 1, len(curve_series) - 1)
        if evaluation_start
        <= parse_day(curve_series[index]["date"], "資料日期")
        and parse_day(curve_series[index + 1]["date"], "資料日期")
        <= evaluation_end
    ]
    if not eligible_indices:
        raise CliError(4, "evaluation_period_empty", "指定期間沒有跨Session評估資料")

    returns: list[float] = []
    pnl_points: list[float] = []
    positions: list[int] = []
    state_log: list[dict[str, Any]] = []
    period_log: list[dict[str, Any]] = []
    round_trip_log: list[dict[str, Any]] = []
    regime_buckets = defaultdict(
        lambda: {
            "observations": 0,
            "applicable_observations": 0,
            "active_observations": 0,
            "pnl_points": 0.0,
            "returns": [],
        }
    )
    applicable_observations = 0
    forbidden_exposure_observations = 0
    uncertain_observations = 0
    uncertain_exposure_observations = 0
    reference_ready_observations = 0
    shock_threshold_observations = 0
    true_range_filter_observations = 0
    weekend_holiday_cash_observations = 0
    execution_contract_change_cash_observations = 0
    expiry_safety_cash_observations = 0
    cross_session_exposure_observations = 0
    closed_interval_exposure_observations = 0
    night_stop_exits = 0
    closed_gap_stop_exits = 0
    day_stop_exits = 0
    turnover_sides = 0
    segment_night_points: list[float] = []
    segment_gap_points: list[float] = []
    segment_day_points: list[float] = []
    benchmark_night_only_points: list[float] = []
    incremental_points: list[float] = []
    gap_stop_slippage_points: list[float] = []

    for index in eligible_indices:
        signal_observation = curve_series[index]
        exit_observation = curve_series[index + 1]
        signal_date = parse_day(signal_observation["date"], "訊號日期")
        exit_date = parse_day(exit_observation["date"], "退出日期")
        night_observation = night_by_date.get(signal_observation["date"])
        shock = shock_records[index]
        tag = regime_by_date[signal_observation["date"]]
        is_regime_applicable = term_structure_regime_applicable(
            tag,
            eligibility,
            directional=True,
        )
        absolute_return = shock.get("absolute_intraday_return")
        shock_boundary = shock.get("shock_boundary")
        true_range_atr_ratio = shock.get("true_range_atr_ratio")
        shock_triggered = bool(
            absolute_return is not None
            and shock_boundary is not None
            and float(absolute_return) >= float(shock_boundary)
        )
        range_filter_passed = bool(
            true_range_atr_ratio is not None
            and float(true_range_atr_ratio) >= minimum_true_range_atr_ratio
        )
        calendar_adjacent = exit_date == signal_date + timedelta(days=1)
        contract = shock.get("near_contract")
        night_contract_unchanged = bool(
            night_observation
            and contract
            and night_observation.get("near_contract") == contract
        )
        exit_contract_unchanged = bool(
            contract and exit_observation.get("near_contract") == contract
        )
        night_expiry_safe = bool(
            night_observation
            and price_shock_expiry_safe(
                night_observation,
                minimum_expiry_days,
            )
        )
        exit_expiry_safe = price_shock_expiry_safe(
            exit_observation,
            minimum_expiry_days,
        )

        position = 0
        reason = "cash"
        if not shock["signal_contract_eligible"]:
            reason = "signal_contract_ineligible_cash"
        elif not shock["ohlc_complete"]:
            reason = "signal_ohlc_incomplete_cash"
        elif not is_regime_applicable:
            reason = "regime_cash"
        elif not shock["reference_ready"]:
            reason = "reference_warmup_cash"
        elif not shock_triggered:
            reason = "shock_below_threshold_cash"
        elif not range_filter_passed:
            reason = "true_range_filter_cash"
        elif not calendar_adjacent:
            reason = "weekend_or_holiday_cash"
        elif night_observation is None:
            raise CliError(
                4,
                "cross_session_contract_price_missing",
                "跨Session策略缺少訊號日夜盤資料",
                {
                    "signal_date": signal_observation["date"],
                    "exit_date": exit_observation["date"],
                    "held_contract": contract,
                    "missing_session": "night",
                },
            )
        elif not night_contract_unchanged or not exit_contract_unchanged:
            reason = "cross_session_contract_changed_cash"
        elif not night_expiry_safe or not exit_expiry_safe:
            reason = "expiry_safety_cash"
        elif float(shock["intraday_return"]) > 0:
            position = -1
            reason = "positive_shock_cross_session_short"
        elif float(shock["intraday_return"]) < 0:
            position = 1
            reason = "negative_shock_cross_session_long"
        else:
            reason = "zero_return_cash"

        entry_price = None
        exit_price = None
        night_close = None
        day_open = None
        stop_price = None
        exit_reason = "cash"
        night_points = 0.0
        gap_points = 0.0
        day_points = 0.0
        gross_points = 0.0
        benchmark_gross_points = 0.0
        position_after_night_close = 0
        gap_stop_slippage = 0.0
        if position:
            price_fields = {
                "night_open": night_observation["open_by_contract"].get(str(contract)),
                "night_high": night_observation["high_by_contract"].get(str(contract)),
                "night_low": night_observation["low_by_contract"].get(str(contract)),
                "night_close": night_observation["close_by_contract"].get(str(contract)),
                "day_open": exit_observation["open_by_contract"].get(str(contract)),
                "day_high": exit_observation["high_by_contract"].get(str(contract)),
                "day_low": exit_observation["low_by_contract"].get(str(contract)),
                "day_close": exit_observation["close_by_contract"].get(str(contract)),
            }
            missing = [key for key, value in price_fields.items() if value is None]
            if missing:
                raise CliError(
                    4,
                    "cross_session_contract_price_missing",
                    "跨Session持有契約缺少夜盤或下一日盤OHLC",
                    {
                        "signal_date": signal_observation["date"],
                        "exit_date": exit_observation["date"],
                        "held_contract": contract,
                        "missing_fields": missing,
                    },
                )
            entry_price = float(price_fields["night_open"])
            night_high = float(price_fields["night_high"])
            night_low = float(price_fields["night_low"])
            night_close = float(price_fields["night_close"])
            day_open = float(price_fields["day_open"])
            day_high = float(price_fields["day_high"])
            day_low = float(price_fields["day_low"])
            day_close = float(price_fields["day_close"])
            stop_price = entry_price - position * protective_stop_points
            night_stop_hit = (
                night_low <= stop_price if position == 1 else night_high >= stop_price
            )
            if night_stop_hit:
                exit_price = stop_price
                exit_reason = "protective_stop_night_session"
                night_points = position * (exit_price - entry_price)
                benchmark_gross_points = night_points
                night_stop_exits += 1
            else:
                night_points = position * (night_close - entry_price)
                benchmark_gross_points = night_points
                position_after_night_close = position
                cross_session_exposure_observations += 1
                closed_interval_exposure_observations += 1
                gap_stop_hit = (
                    day_open <= stop_price if position == 1 else day_open >= stop_price
                )
                if gap_stop_hit:
                    exit_price = day_open
                    exit_reason = "protective_stop_closed_gap_next_open"
                    gap_points = position * (day_open - night_close)
                    gap_stop_slippage = abs(day_open - stop_price)
                    closed_gap_stop_exits += 1
                else:
                    gap_points = position * (day_open - night_close)
                    day_stop_hit = (
                        day_low <= stop_price if position == 1 else day_high >= stop_price
                    )
                    if day_stop_hit:
                        exit_price = stop_price
                        exit_reason = "protective_stop_next_day_session"
                        day_stop_exits += 1
                    else:
                        exit_price = day_close
                        exit_reason = "next_complete_day_session_close_1345"
                    day_points = position * (exit_price - day_open)
            gross_points = night_points + gap_points + day_points

        normalization_price = float(
            entry_price
            or signal_observation.get("near_settlement")
            or exit_observation.get("near_settlement")
            or 1.0
        )
        cost_points = cost * 2 if position else 0.0
        net_points = gross_points - cost_points
        benchmark_net_points = benchmark_gross_points - cost_points
        incremental = net_points - benchmark_net_points
        normalized = net_points / normalization_price
        returns.append(normalized)
        pnl_points.append(net_points)
        positions.append(position)
        turnover_sides += 2 if position else 0
        segment_night_points.append(night_points)
        segment_gap_points.append(gap_points)
        segment_day_points.append(day_points)
        benchmark_night_only_points.append(benchmark_net_points)
        incremental_points.append(incremental)
        gap_stop_slippage_points.append(gap_stop_slippage)
        period_log.append(
            {
                "signal_date": signal_observation["date"],
                "entry_date": signal_observation["date"],
                "exit_date": exit_observation["date"],
                "effective_to": exit_observation["date"],
                "position": position,
                "position_after_night_close": position_after_night_close,
                "position_after_next_day_close": 0,
                "end_of_day_position": 0,
                "held_contract": contract if position else None,
                "entry_price_night_open": entry_price,
                "night_close": night_close,
                "next_day_open": day_open,
                "exit_price": exit_price,
                "stop_price": stop_price,
                "night_pnl_points": night_points,
                "closed_gap_pnl_points": gap_points,
                "next_day_pnl_points": day_points,
                "gross_pnl_points": gross_points,
                "cost_points": cost_points,
                "net_pnl_points": net_points,
                "benchmark_0500_net_pnl_points": benchmark_net_points,
                "incremental_vs_0500_points": incremental,
                "gap_stop_slippage_points": gap_stop_slippage,
                "normalization_price": normalization_price,
                "price_normalized_return": normalized,
                "turnover_sides": 2 if position else 0,
                "exit_reason": exit_reason,
            }
        )
        if position:
            round_trip_log.append(
                {
                    "direction": "long" if position == 1 else "short",
                    "signal_date": signal_observation["date"],
                    "entry_date": signal_observation["date"],
                    "exit_date": exit_observation["date"],
                    "held_contract": contract,
                    "entry_price": entry_price,
                    "exit_price": exit_price,
                    "holding_periods": 2,
                    "net_pnl_points": net_points,
                    "night_pnl_points": night_points,
                    "closed_gap_pnl_points": gap_points,
                    "next_day_pnl_points": day_points,
                    "benchmark_0500_net_pnl_points": benchmark_net_points,
                    "incremental_vs_0500_points": incremental,
                    "gap_stop_slippage_points": gap_stop_slippage,
                    "exit_reason": exit_reason,
                    "winning": net_points > 0,
                }
            )

        reference_ready_observations += int(shock["reference_ready"])
        shock_threshold_observations += int(shock_triggered)
        true_range_filter_observations += int(range_filter_passed)
        weekend_holiday_cash_observations += int(
            reason == "weekend_or_holiday_cash"
        )
        execution_contract_change_cash_observations += int(
            reason == "cross_session_contract_changed_cash"
        )
        expiry_safety_cash_observations += int(reason == "expiry_safety_cash")
        applicable_observations += int(is_regime_applicable)
        forbidden_exposure_observations += int(
            not is_regime_applicable and position != 0
        )
        is_uncertain = (
            tag["direction"] == "uncertain" or tag["volatility"] == "uncertain"
        )
        uncertain_observations += int(is_uncertain)
        uncertain_exposure_observations += int(is_uncertain and position != 0)
        bucket = regime_buckets[f"{tag['direction']}|{tag['volatility']}"]
        bucket["observations"] += 1
        bucket["applicable_observations"] += int(is_regime_applicable)
        bucket["active_observations"] += int(position != 0)
        bucket["pnl_points"] += net_points
        bucket["returns"].append(normalized)
        state_log.append(
            {
                "signal_date": signal_observation["date"],
                "night_entry_date": signal_observation["date"],
                "next_day_exit_date": exit_observation["date"],
                "signal_near_contract": contract,
                "night_near_contract": (
                    night_observation.get("near_contract")
                    if night_observation is not None
                    else None
                ),
                "exit_day_near_contract": exit_observation.get("near_contract"),
                "intraday_return": shock.get("intraday_return"),
                "shock_boundary": shock_boundary,
                "true_range_atr_ratio": true_range_atr_ratio,
                "reference_ready": shock["reference_ready"],
                "shock_triggered": shock_triggered,
                "true_range_filter_passed": range_filter_passed,
                "calendar_adjacent": calendar_adjacent,
                "night_contract_unchanged": night_contract_unchanged,
                "exit_contract_unchanged": exit_contract_unchanged,
                "night_expiry_safe": night_expiry_safe,
                "exit_expiry_safe": exit_expiry_safe,
                "regime_direction": tag["direction"],
                "regime_volatility": tag["volatility"],
                "regime_applicable": is_regime_applicable,
                "cross_session_position": position,
                "position_after_night_close": position_after_night_close,
                "position_after_next_day_close": 0,
                "entry_event": reason,
                "exit_event": exit_reason,
            }
        )

    if any(item["position_after_next_day_close"] != 0 for item in period_log):
        raise CliError(7, "overnight_exposure", "跨Session策略在下一日盤收盤後仍有部位")
    total_return = math.prod(1 + value for value in returns) - 1
    mean_return = statistics.mean(returns)
    deviation = statistics.stdev(returns) if len(returns) > 1 else 0
    volatility = deviation * math.sqrt(annualization)
    sharpe = (
        mean_return / deviation * math.sqrt(annualization)
        if deviation > 0
        else None
    )
    years = len(returns) / annualization
    annualized_return = (
        (1 + total_return) ** (1 / years) - 1
        if years > 0 and total_return > -1
        else None
    )
    long_trades = [item for item in round_trip_log if item["direction"] == "long"]
    short_trades = [item for item in round_trip_log if item["direction"] == "short"]
    first_entry_date = period_log[0]["entry_date"]
    last_exit_date = period_log[-1]["exit_date"]
    regime_evidence = {
        "regime_spec_id": regime_spec.get("regime_spec_id"),
        "regime_spec_version": str(regime_spec.get("version")),
        "historical_decision_role": "回測證據，不取代Market Agent每日最終判斷",
        "applicable_regime_observations": applicable_observations,
        "uncertain_regime_observations": uncertain_observations,
        "by_regime": {
            key: {
                "observations": value["observations"],
                "applicable_observations": value["applicable_observations"],
                "active_observations": value["active_observations"],
                "market_exposure_ratio": value["active_observations"]
                / value["observations"],
                "total_pnl_points": value["pnl_points"],
                "total_return_price_normalized": math.prod(
                    1 + item for item in value["returns"]
                )
                - 1,
            }
            for key, value in sorted(regime_buckets.items())
        },
    }
    return {
        "sample": {
            "start": first_entry_date,
            "end": last_exit_date,
            "observations": len(returns),
        },
        "parameters": {
            **parameters,
            "minimum_reference_observations": minimum_reference,
            "comparison_warmup": comparison_warmup,
            "cost_points_per_side": cost,
            "cost_interpretation": "entry_and_exit_outright_side",
            "point_value_twd": point_value,
        },
        "metrics": {
            "total_return_price_normalized": total_return,
            "annualized_return_price_normalized": annualized_return,
            "annualized_volatility": volatility,
            "sharpe_zero_rate": sharpe,
            "max_drawdown": max_drawdown(returns),
            "total_pnl_points": sum(pnl_points),
            "total_pnl_twd_per_contract": sum(pnl_points) * point_value,
            "turnover_sides": turnover_sides,
            "positive_period_ratio": sum(value > 0 for value in pnl_points)
            / len(pnl_points),
            "market_exposure_ratio": sum(value != 0 for value in positions)
            / len(positions),
            "cash_ratio": sum(value == 0 for value in positions) / len(positions),
            "benchmark_buy_hold_return": close_by_date[last_exit_date]
            / close_by_date[first_entry_date]
            - 1,
            "applicable_regime_observations": applicable_observations,
            "forbidden_regime_exposure_ratio": forbidden_exposure_observations
            / len(positions),
            "uncertain_regime_exposure_ratio": uncertain_exposure_observations
            / len(positions),
            "reference_ready_observations": reference_ready_observations,
            "shock_threshold_observations": shock_threshold_observations,
            "true_range_filter_observations": true_range_filter_observations,
            "weekend_holiday_cash_observations": weekend_holiday_cash_observations,
            "weekend_exposure_observations": 0,
            "execution_contract_change_cash_observations": execution_contract_change_cash_observations,
            "expiry_safety_cash_observations": expiry_safety_cash_observations,
            "expiry_unsafe_exposure_observations": 0,
            "cross_session_exposure_observations": cross_session_exposure_observations,
            "closed_interval_exposure_observations": closed_interval_exposure_observations,
            "position_after_next_day_close_observations": 0,
            "missing_held_contract_price_observations": 0,
            "night_stop_exits": night_stop_exits,
            "closed_gap_stop_exits": closed_gap_stop_exits,
            "day_stop_exits": day_stop_exits,
            "night_total_pnl_points": sum(segment_night_points),
            "closed_gap_total_pnl_points": sum(segment_gap_points),
            "next_day_total_pnl_points": sum(segment_day_points),
            "benchmark_0500_total_pnl_points": sum(benchmark_night_only_points),
            "incremental_vs_0500_total_pnl_points": sum(incremental_points),
            "maximum_closed_gap_adverse_points": max(
                [-value for value in segment_gap_points if value < 0] or [0.0]
            ),
            "maximum_gap_stop_slippage_points": max(
                gap_stop_slippage_points or [0.0]
            ),
            "worst_trade_net_pnl_points": min(pnl_points),
            "round_trips": len(round_trip_log),
            "long_round_trips": len(long_trades),
            "short_round_trips": len(short_trades),
            "long_total_pnl_points": sum(item["net_pnl_points"] for item in long_trades),
            "short_total_pnl_points": sum(item["net_pnl_points"] for item in short_trades),
            "win_rate": (
                sum(item["winning"] for item in round_trip_log)
                / len(round_trip_log)
                if round_trip_log
                else None
            ),
            "average_holding_days": 1 if round_trip_log else None,
        },
        "cross_session_integrity_evidence": {
            "signal_information_cutoff": "complete_day_session_ohlc",
            "shock_reference_includes_current": False,
            "atr_reference_includes_current": False,
            "reference_uses_future_observations": False,
            "entry_price_method": "same_explicit_near_contract_same_day_night_open",
            "exit_price_method": "protective_stop_or_same_explicit_near_contract_next_day_close",
            "closed_interval_stop_fill": "next_complete_day_open_when_gap_crosses_stop",
            "segment_attribution": [
                "night_open_to_night_close_or_stop",
                "night_close_to_next_day_open",
                "next_day_open_to_close_or_stop",
            ],
            "calendar_rule": "next_calendar_day_must_be_observed_trading_day",
            "weekend_and_holiday_entry_allowed": False,
            "held_contract_substitution_allowed": False,
            "position_after_next_day_close": 0,
            "missing_held_contract_price_observations": 0,
            "cost_interpretation": "two_outright_sides_per_active_cross_session_trade",
            "product_spec_id": product_spec.get("product_spec_id"),
            "product_spec_version": str(product_spec.get("version")),
        },
        "regime_evidence": regime_evidence,
        "data_reuse_evidence": json_safe(strategy.get("data_reuse_policy")),
        "state_log": state_log,
        "period_log": period_log,
        "trade_log": round_trip_log,
        "round_trip_log": round_trip_log,
        "warnings": [
            "05:00至08:45不可交易；跳空穿越停損時以下一日盤open保守成交",
            "週末、長假、換月、到期不安全或明確契約不一致時維持現金",
            "日線OHLC不是保證可成交價格，Paper前仍須校正滑價、費用與監控",
            "既有歷史已被研究團隊看過，本結果只能作探索或前瞻所需證據",
        ],
    }


def evaluate_directional_carry_signal(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    as_of: date,
) -> dict[str, Any]:
    """以截至 as_of 的資料重建狀態，只產生下一期目標部位，不計算未來報酬。"""
    if strategy.get("strategy_id") != "tx-directional-carry":
        raise CliError(3, "signal_strategy_unsupported", "Signal Runtime 目前只支援 tx-directional-carry")
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "Directional Carry Signal 必須使用版本化 Regime")
    validate_term_structure_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    lower_entry = float(config.get("lower_entry_percentile", -1))
    upper_entry = float(config.get("upper_entry_percentile", -1))
    lower_exit = float(config.get("lower_exit_percentile", -1))
    upper_exit = float(config.get("upper_exit_percentile", -1))
    minimum_volume_ratio = float(config.get("minimum_next_to_near_volume_ratio", -1))
    maximum_volume_ratio = float(frozen.get("maximum_next_to_near_volume_ratio", 0))
    minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
    max_holding_days = int(config.get("max_holding_days", 0))
    comparison_warmup = int(config.get("comparison_warmup", minimum_reference + 1))
    parameters = {
        "reference_observations": reference_observations,
        "lower_entry_percentile": lower_entry,
        "upper_entry_percentile": upper_entry,
        "lower_exit_percentile": lower_exit,
        "upper_exit_percentile": upper_exit,
        "minimum_next_to_near_volume_ratio": minimum_volume_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
        "max_holding_days": max_holding_days,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_volume_ratio <= 0
        or maximum_volume_ratio <= minimum_volume_ratio
        or minimum_expiry_days < 1
        or max_holding_days <= 0
        or comparison_warmup <= 0
    ):
        raise CliError(2, "config_invalid", "Directional Carry Signal 參數無效")
    validate_term_structure_constraints(
        lower_entry=lower_entry,
        upper_entry=upper_entry,
        lower_exit=lower_exit,
        upper_exit=upper_exit,
    )
    validate_parameter_space(strategy, parameters)
    if len(curve_series) < comparison_warmup:
        raise CliError(4, "insufficient_history", "Signal Runtime 歷史資料不足")

    regime_tags = tag_regimes(regime_price_series, regime_spec)
    regime_by_date = {item["date"]: item for item in regime_tags}
    for observation in curve_series:
        if observation["date"] not in regime_by_date:
            raise CliError(4, "regime_alignment_failed", "曲線與 Regime 價格日期無法對齊")

    def curve_is_eligible(observation: dict[str, Any]) -> bool:
        ratio = observation.get("volume_ratio")
        expiry_safe = bool(
            observation.get("verified_last_trading_day") is not None
            and observation.get("trading_days_to_last_trading_day") is not None
            and int(observation["trading_days_to_last_trading_day"])
            > minimum_expiry_days
        )
        return bool(
            observation.get("complete")
            and observation.get("near_open_interest") is not None
            and observation.get("next_open_interest") is not None
            and ratio is not None
            and minimum_volume_ratio <= float(ratio) < maximum_volume_ratio
            and expiry_safe
        )

    rolling_boundaries: list[dict[str, float | int | None]] = []
    qualified_slopes: list[float] = []
    for observation in curve_series:
        reference = qualified_slopes[-reference_observations:]
        if len(reference) >= minimum_reference:
            boundaries: dict[str, float | int | None] = {
                "reference_count": len(reference),
                "lower_entry": percentile(reference, lower_entry),
                "upper_entry": percentile(reference, upper_entry),
                "lower_exit": percentile(reference, lower_exit),
                "upper_exit": percentile(reference, upper_exit),
            }
        else:
            boundaries = {
                "reference_count": len(reference),
                "lower_entry": None,
                "upper_entry": None,
                "lower_exit": None,
                "upper_exit": None,
            }
        rolling_boundaries.append(boundaries)
        if curve_is_eligible(observation):
            qualified_slopes.append(float(observation["monthly_slope"]))

    matching = [
        index
        for index, observation in enumerate(curve_series)
        if parse_day(observation["date"], "資料日期") == as_of
    ]
    if not matching:
        raise CliError(4, "signal_date_unavailable", "指定 as-of 沒有完整 TX 日盤資料")
    as_of_index = matching[0]
    if as_of_index < comparison_warmup - 1:
        raise CliError(4, "insufficient_history", "指定 as-of 的暖機資料不足")
    evaluation_start = parse_day(
        config.get("evaluation_start_date", curve_series[comparison_warmup - 1]["date"]),
        "評估開始日期",
    )
    start_index = next(
        (
            index
            for index in range(comparison_warmup - 1, as_of_index + 1)
            if parse_day(curve_series[index]["date"], "資料日期") >= evaluation_start
        ),
        None,
    )
    if start_index is None:
        raise CliError(4, "signal_period_empty", "as-of 尚未到固定策略評估起始日")

    previous_position = 0
    holding_periods = 0
    held_pair: tuple[str, str] | None = None
    last_selected_pair: tuple[str, str] | None = None
    final_record: dict[str, Any] | None = None
    for index in range(start_index, as_of_index + 1):
        observation = curve_series[index]
        boundaries = rolling_boundaries[index]
        tag = regime_by_date[observation["date"]]
        current_pair = tuple(observation["pair"]) if observation.get("pair") else None
        pair_changed = last_selected_pair is not None and current_pair != last_selected_pair
        expiry_safe = bool(
            observation.get("verified_last_trading_day") is not None
            and observation.get("trading_days_to_last_trading_day") is not None
            and int(observation["trading_days_to_last_trading_day"]) > minimum_expiry_days
        )
        curve_eligible = curve_is_eligible(observation)
        regime_applicable = term_structure_regime_applicable(
            tag,
            eligibility,
            directional=True,
        )
        if previous_position and held_pair is not None:
            if observation["settlement_by_contract"].get(held_pair[0]) is None:
                raise CliError(
                    4,
                    "held_contract_price_missing",
                    "Signal Runtime 持有的明確 near 契約缺少有效結算價",
                    {
                        "valuation_date": observation["date"],
                        "held_contract": held_pair[0],
                        "available_settlement_contracts": sorted(
                            observation["settlement_by_contract"]
                        ),
                    },
                )
        position, reason = term_structure_transition(
            previous_position,
            holding_periods,
            slope=observation.get("monthly_slope"),
            lower_entry_boundary=boundaries["lower_entry"],
            upper_entry_boundary=boundaries["upper_entry"],
            lower_exit_boundary=boundaries["lower_exit"],
            upper_exit_boundary=boundaries["upper_exit"],
            curve_eligible=curve_eligible,
            regime_applicable=regime_applicable,
            pair_changed=pair_changed,
            max_holding_days=max_holding_days,
            expiry_safe=expiry_safe,
        )
        if abs(position - previous_position) > 1:
            raise CliError(7, "same_period_reversal", "Signal Runtime 不允許同期間反手")
        active_pair = held_pair if previous_position else current_pair
        if position and active_pair is None:
            raise CliError(7, "trade_state_invalid", "Signal Runtime 建立部位時缺少相鄰月份")
        if previous_position == 0 and position != 0:
            held_pair = active_pair
        elif previous_position != 0 and position == 0:
            held_pair = None
        if position == 0:
            holding_periods = 0
        elif previous_position == position:
            holding_periods += 1
        else:
            holding_periods = 1
        action = (
            "cash"
            if previous_position == 0 and position == 0
            else "open_long"
            if previous_position == 0 and position == 1
            else "open_short"
            if previous_position == 0 and position == -1
            else "hold_long"
            if previous_position == position == 1
            else "hold_short"
            if previous_position == position == -1
            else "exit"
        )
        final_record = {
            "as_of": observation["date"],
            "effective_session": "next_complete_day_session",
            "raw_signal": "long" if position == 1 else "short" if position == -1 else "flat",
            "action": action,
            "from_position": previous_position,
            "target_position": position,
            "target_contract": held_pair[0] if position and held_pair else None,
            "near_contract": observation.get("near_contract"),
            "next_contract": observation.get("next_contract"),
            "monthly_slope": observation.get("monthly_slope"),
            "volume_ratio": observation.get("volume_ratio"),
            "reference_count": boundaries["reference_count"],
            "lower_entry_boundary": boundaries["lower_entry"],
            "upper_entry_boundary": boundaries["upper_entry"],
            "lower_exit_boundary": boundaries["lower_exit"],
            "upper_exit_boundary": boundaries["upper_exit"],
            "curve_eligible": curve_eligible,
            "expiry_safe": expiry_safe,
            "expiry_calendar_status": observation.get("expiry_calendar_status"),
            "verified_last_trading_day": observation.get("verified_last_trading_day"),
            "trading_days_to_last_trading_day": observation.get(
                "trading_days_to_last_trading_day"
            ),
            "regime_direction_evidence": tag["direction"],
            "regime_volatility_evidence": tag["volatility"],
            "regime_applicable_evidence": regime_applicable,
            "decision_reason": reason,
            "holding_periods_after_signal": holding_periods,
        }
        previous_position = position
        last_selected_pair = current_pair
    assert final_record is not None
    return final_record


def evaluate_prior_day_intraday_signal(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    as_of: date,
) -> dict[str, Any]:
    """只用 as_of 已完成日盤，產生下一完整日盤 open-to-close 原始方向。"""
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "日內Signal必須使用版本化Regime")
    validate_prior_day_intraday_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    lower_entry = float(config.get("lower_entry_percentile", -1))
    upper_entry = float(config.get("upper_entry_percentile", -1))
    minimum_volume_ratio = float(
        config.get("minimum_next_to_near_volume_ratio", -1)
    )
    maximum_volume_ratio = float(
        frozen.get("maximum_next_to_near_volume_ratio", 0)
    )
    minimum_expiry_days = int(
        config.get("minimum_trading_days_to_expiry", 0)
    )
    parameters = {
        "reference_observations": reference_observations,
        "lower_entry_percentile": lower_entry,
        "upper_entry_percentile": upper_entry,
        "minimum_next_to_near_volume_ratio": minimum_volume_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_volume_ratio <= 0
        or maximum_volume_ratio <= minimum_volume_ratio
        or minimum_expiry_days < 1
    ):
        raise CliError(2, "config_invalid", "Prior-Day Carry Intraday Signal參數無效")
    validate_prior_day_intraday_constraints(
        lower_entry=lower_entry,
        upper_entry=upper_entry,
    )
    validate_parameter_space(strategy, parameters)
    regime_by_date = {
        item["date"]: item for item in tag_regimes(regime_price_series, regime_spec)
    }
    matching = [
        index
        for index, observation in enumerate(curve_series)
        if parse_day(observation["date"], "資料日期") == as_of
    ]
    if not matching:
        raise CliError(4, "signal_date_unavailable", "指定as-of沒有完整日盤資料")
    as_of_index = matching[0]
    observation = curve_series[as_of_index]
    tag = regime_by_date.get(observation["date"])
    if tag is None:
        raise CliError(4, "regime_alignment_failed", "曲線與Regime價格日期無法對齊")

    def eligible(item: dict[str, Any]) -> bool:
        ratio = item.get("volume_ratio")
        return bool(
            item.get("complete")
            and item.get("near_open_interest") is not None
            and item.get("next_open_interest") is not None
            and ratio is not None
            and minimum_volume_ratio <= float(ratio) < maximum_volume_ratio
            and item.get("verified_last_trading_day") is not None
            and item.get("trading_days_to_last_trading_day") is not None
            and int(item["trading_days_to_last_trading_day"]) > minimum_expiry_days
        )

    prior_slopes = [
        float(item["monthly_slope"])
        for item in curve_series[:as_of_index]
        if eligible(item)
    ][-reference_observations:]
    boundaries_ready = len(prior_slopes) >= minimum_reference
    lower_boundary = (
        percentile(prior_slopes, lower_entry) if boundaries_ready else None
    )
    upper_boundary = (
        percentile(prior_slopes, upper_entry) if boundaries_ready else None
    )
    curve_eligible = eligible(observation)
    regime_applicable = term_structure_regime_applicable(
        tag,
        eligibility,
        directional=True,
    )
    slope = observation.get("monthly_slope")
    position = 0
    reason = "cash"
    if not curve_eligible:
        reason = "signal_curve_ineligible_cash"
    elif not regime_applicable:
        reason = "regime_cash"
    elif not boundaries_ready:
        reason = "reference_warmup_cash"
    elif slope is not None and float(slope) <= float(lower_boundary):
        position = 1
        reason = "intraday_long_next_session"
    elif slope is not None and float(slope) >= float(upper_boundary):
        position = -1
        reason = "intraday_short_next_session"
    return {
        "as_of": observation["date"],
        "effective_session": "next_complete_day_session_open_to_close",
        "raw_signal": "long" if position == 1 else "short" if position == -1 else "flat",
        "action": (
            "open_at_next_day_session_then_force_close"
            if position
            else "cash"
        ),
        "target_position_during_session": position,
        "target_position_after_session_close": 0,
        "signal_near_contract": observation.get("near_contract"),
        "execution_contract_rule": "same_explicit_near_contract_if_still_near_and_expiry_safe",
        "monthly_slope": slope,
        "volume_ratio": observation.get("volume_ratio"),
        "reference_count": len(prior_slopes),
        "lower_entry_boundary": lower_boundary,
        "upper_entry_boundary": upper_boundary,
        "curve_eligible": curve_eligible,
        "regime_direction_evidence": tag["direction"],
        "regime_volatility_evidence": tag["volatility"],
        "regime_applicable_evidence": regime_applicable,
        "overnight_position_allowed": False,
        "decision_reason": reason,
    }


def evaluate_price_shock_intraday_signal(
    curve_series: list[dict[str, Any]],
    regime_price_series: list[dict[str, Any]],
    config: dict[str, Any],
    strategy: dict[str, Any],
    regime_spec: dict[str, Any] | None,
    as_of: date,
    *,
    execution_session: str = "day",
    official_calendar: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """只使用截至 as_of 的價格衝擊與前期參考分布，預覽次日日內方向。"""
    if regime_spec is None:
        raise CliError(4, "regime_spec_required", "Price-Shock Signal必須使用版本化Regime")
    same_date_night = execution_session == "night"
    cross_session = execution_session == "cross_session"
    if cross_session:
        validate_price_shock_cross_session_declaration(strategy)
    elif same_date_night:
        validate_price_shock_night_declaration(strategy)
    else:
        validate_price_shock_intraday_declaration(strategy)
    frozen = strategy.get("parameters", {})
    eligibility = strategy["regime_eligibility"]
    reference_observations = int(config.get("reference_observations", 0))
    minimum_reference = int(frozen.get("minimum_reference_observations", 0))
    shock_percentile = float(config.get("shock_percentile", -1))
    atr_lookback = int(config.get("atr_lookback", 0))
    minimum_true_range_atr_ratio = float(
        config.get("minimum_true_range_atr_ratio", 0)
    )
    minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
    parameters = {
        "reference_observations": reference_observations,
        "shock_percentile": shock_percentile,
        "atr_lookback": atr_lookback,
        "minimum_true_range_atr_ratio": minimum_true_range_atr_ratio,
        "minimum_trading_days_to_expiry": minimum_expiry_days,
    }
    if (
        reference_observations <= 1
        or minimum_reference <= 1
        or minimum_reference > reference_observations
        or minimum_expiry_days < 1
    ):
        raise CliError(2, "config_invalid", "Price-Shock Intraday Signal參數無效")
    validate_price_shock_intraday_constraints(
        shock_percentile=shock_percentile,
        atr_lookback=atr_lookback,
        minimum_true_range_atr_ratio=minimum_true_range_atr_ratio,
    )
    validate_parameter_space(strategy, parameters)
    regime_by_date = {
        item["date"]: item for item in tag_regimes(regime_price_series, regime_spec)
    }
    matching = [
        index
        for index, observation in enumerate(curve_series)
        if parse_day(observation["date"], "資料日期") == as_of
    ]
    if not matching:
        raise CliError(4, "signal_date_unavailable", "指定as-of沒有完整日盤資料")
    as_of_index = matching[0]
    observation = curve_series[as_of_index]
    tag = regime_by_date.get(observation["date"])
    if tag is None:
        raise CliError(4, "regime_alignment_failed", "價格衝擊與Regime日期無法對齊")
    shock = build_price_shock_observations(
        curve_series[: as_of_index + 1],
        reference_observations=reference_observations,
        minimum_reference_observations=minimum_reference,
        shock_percentile=shock_percentile,
        atr_lookback=atr_lookback,
        minimum_expiry_days=minimum_expiry_days,
    )[-1]
    regime_applicable = term_structure_regime_applicable(
        tag,
        eligibility,
        directional=True,
    )
    shock_triggered = bool(
        shock.get("absolute_intraday_return") is not None
        and shock.get("shock_boundary") is not None
        and float(shock["absolute_intraday_return"])
        >= float(shock["shock_boundary"])
    )
    range_filter_passed = bool(
        shock.get("true_range_atr_ratio") is not None
        and float(shock["true_range_atr_ratio"])
        >= minimum_true_range_atr_ratio
    )
    position = 0
    reason = "cash"
    if not shock["signal_contract_eligible"]:
        reason = "signal_contract_ineligible_cash"
    elif not shock["ohlc_complete"]:
        reason = "signal_ohlc_incomplete_cash"
    elif not regime_applicable:
        reason = "regime_cash"
    elif not shock["reference_ready"]:
        reason = "reference_warmup_cash"
    elif not shock_triggered:
        reason = "shock_below_threshold_cash"
    elif not range_filter_passed:
        reason = "true_range_filter_cash"
    elif cross_session and official_calendar is None:
        raise CliError(
            4,
            "official_calendar_required",
            "跨Session Signal必須使用版本化官方開休市日曆",
        )
    elif cross_session and not official_calendar_is_trading_day(
        as_of + timedelta(days=1),
        official_calendar,
    ):
        reason = "next_calendar_day_non_trading_cash"
    elif float(shock["intraday_return"]) > 0:
        position = -1
        reason = (
            "positive_shock_cross_session_short"
            if cross_session
            else "positive_shock_intraday_short_next_session"
        )
    elif float(shock["intraday_return"]) < 0:
        position = 1
        reason = (
            "negative_shock_cross_session_long"
            if cross_session
            else "negative_shock_intraday_long_next_session"
        )
    else:
        reason = "zero_return_cash"
    return {
        "as_of": observation["date"],
        "effective_session": (
            "same_trading_date_night_1500_through_next_complete_day_1345"
            if cross_session
            else (
                "same_trading_date_night_session_1500_to_0500"
                if same_date_night
                else "next_complete_day_session_open_to_close"
            )
        ),
        "raw_signal": "long" if position == 1 else "short" if position == -1 else "flat",
        "action": (
            (
                "open_at_same_trading_date_night_then_hold_to_next_day_close"
                if cross_session
                else (
                    "open_at_same_trading_date_night_session_then_force_close_0500"
                    if same_date_night
                    else "open_at_next_day_session_then_force_close"
                )
            )
            if position
            else "cash"
        ),
        "target_position_during_session": position,
        "target_position_after_session_close": position if cross_session else 0,
        "target_position_after_night_close": position if cross_session else 0,
        "target_position_during_closed_interval": position if cross_session else 0,
        "target_position_during_next_day_session": position if cross_session else 0,
        "target_position_after_next_day_close": 0,
        "signal_near_contract": shock.get("near_contract"),
        "execution_contract_rule": "same_explicit_near_contract_if_still_near_and_expiry_safe",
        "intraday_return": shock.get("intraday_return"),
        "absolute_intraday_return": shock.get("absolute_intraday_return"),
        "true_range": shock.get("true_range"),
        "previous_contract_close": shock.get("previous_contract_close"),
        "shock_reference_count": shock.get("shock_reference_count"),
        "shock_boundary": shock.get("shock_boundary"),
        "atr_reference_count": shock.get("atr_reference_count"),
        "prior_atr": shock.get("prior_atr"),
        "true_range_atr_ratio": shock.get("true_range_atr_ratio"),
        "signal_contract_eligible": shock["signal_contract_eligible"],
        "reference_ready": shock["reference_ready"],
        "shock_triggered": shock_triggered,
        "true_range_filter_passed": range_filter_passed,
        "regime_direction_evidence": tag["direction"],
        "regime_volatility_evidence": tag["volatility"],
        "regime_applicable_evidence": regime_applicable,
        "overnight_position_allowed": cross_session,
        "calendar_midnight_within_session": same_date_night or cross_session,
        "post_session_position_allowed": cross_session,
        "weekend_or_holiday_position_allowed": False,
        "future_execution_prices_read": False,
        "decision_reason": reason,
    }


def command_health(_: argparse.Namespace):
    return output(
        "health",
        data={
            "ready": yaml is not None,
            "engine_version": ENGINE_VERSION,
            "supported_strategies": SUPPORTED_STRATEGIES,
            "coverage_only_engines": sorted(COVERAGE_ONLY_ENGINES),
            "validation": True,
            "validation_policy_versions": ["legacy-v1", "2.0.0"],
            "regime_aware": True,
            "armed_state_aware": True,
            "ohlc_breakout_state_aware": True,
            "calendar_spread_state_aware": True,
            "product_expiry_calendar_aware": True,
            "directional_carry_state_aware": True,
            "prior_day_intraday_zero_overnight_aware": True,
            "prior_day_price_shock_intraday_reversal_aware": True,
            "multi_strategy_portfolio_compare": True,
            "latest_signal_preview": True,
            "prospective_signal_as_of_explicit": True,
            "prospective_signal_preserves_config": True,
            "engine_fingerprint": True,
            "fingerprint_schema_version": FINGERPRINT_SCHEMA_VERSION,
            "fingerprint_supported_engines": sorted(ENGINE_FINGERPRINT_SPECS),
            "research_regime_coverage_precheck": {
                "implemented": True,
                "candidate_schema_version": 5,
                "minimum_eligible_regime_observations": 12,
                "same_contract_day_to_night_intersection": True,
                "total_turnover_exact_event_count": True,
                "gap_rejection_exact_event_count": True,
                "weak_close_breadth_exact_event_count": True,
                "margin_deleveraging_exact_event_count": True,
                "margin_short_covering_breadth_exact_event_count": True,
                "leveraged_inverse_etf_attention_exact_event_count": True,
                "institutional_disagreement_exact_event_count": True,
                "down_turnover_dominance_sideway_exact_event_count": True,
                "bear_friday_exact_event_count": True,
                "market_cap_leadership_bull_exact_event_count": True,
                "regime_opening_countermove_failure_exact_event_count": True,
                "sideway_failed_breakout_exact_event_count": True,
                "sideway_range_contraction_exact_event_count": True,
                "cross_session_intersection": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "lifecycle_effect": "none",
            },
        },
    ), 0


def command_fingerprint(args: argparse.Namespace):
    data, evidence = build_engine_fingerprint(args.engine)
    return output(
        "fingerprint",
        data=data,
        evidence=evidence,
        warnings=[
            "Fingerprint 僅證明已登錄的 Engine 行為表面，不能取代歷史重現、Validation 或前瞻觀察",
            "整個實作檔與測試檔雜湊只作證據揭露，不納入 Engine Fingerprint",
        ],
    ), 0


def command_coverage(args: argparse.Namespace):
    """在正式登錄前檢查 Regime 專長策略的歷史樣本覆蓋；不計算績效。"""
    candidate, candidate_path, candidate_hash = load_yaml(
        args.candidate,
        "Research Candidate",
    )
    profile = research_coverage_profile(candidate)
    if profile.get("engine_id") == "tx-day-price-shock-cross-session-reversal":
        raise CliError(
            2,
            "research_coverage_session_intersection_unsupported",
            "現行 Regime 覆蓋率預檢尚未支援跨 Session 持倉的訊號與執行資料交集",
        )
    config, config_path, config_hash = load_yaml(args.config, "Backtest Config")
    regime_spec, regime_path, regime_hash = load_regime_spec(candidate)
    product_spec, product_spec_path, product_spec_hash = load_product_spec(candidate)
    if regime_spec is None:
        raise CliError(4, "research_coverage_regime_required", "預檢 Candidate 必須使用版本化 Regime")
    validate_product_alignment(candidate, product_spec, args.data, config)
    expected_session = (
        "cross_session_multi_day"
        if profile.get("engine_id") == "tx-taiwan-large-holder-exit-diffusion-multiday"
        else "day"
    )
    if str(config.get("session", "day")) != expected_session:
        raise CliError(2, "research_coverage_session_invalid", "Regime 覆蓋率預檢只接受日盤訊號 Config")
    start = parse_day(config.get("start_date"), "開始日期")
    end = parse_day(config.get("end_date"), "結束日期")
    evaluation_start = parse_day(
        config.get("evaluation_start_date", config.get("start_date")),
        "評估開始日期",
    )
    evaluation_end = parse_day(
        config.get("evaluation_end_date", config.get("end_date")),
        "評估結束日期",
    )
    if not (start <= evaluation_start <= evaluation_end <= end):
        raise CliError(2, "research_coverage_window_invalid", "覆蓋率評估區間必須位於 Config 資料期間內")
    opening_countermove_engine = (
        profile.get("engine_id") == "tx-regime-opening-countermove-failure-intraday"
    )
    if opening_countermove_engine:
        sealed_end = date(2025, 8, 19)
        expected_final_unseen = {
            "start": "2025-08-20",
            "end": "2026-08-19",
            "access": "sealed",
        }
        if end > sealed_end or evaluation_end > sealed_end:
            raise CliError(
                2,
                "research_coverage_holdout_forbidden",
                "開盤逆勢失敗 Coverage 不得讀取 2025-08-20 之後的封存資料",
            )
        if (
            start != date(2020, 3, 23)
            or evaluation_start != date(2020, 3, 23)
            or end != sealed_end
            or evaluation_end != sealed_end
            or config.get("specialist") != profile["event_filter"]["specialist"]
            or config.get("recent_oos_windows") != profile["event_filter"]["recent_windows"]
            or config.get("final_unseen_history") != expected_final_unseen
            or config.get("performance_metrics") != "forbidden_in_coverage_scope"
        ):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "開盤逆勢失敗 Coverage Config 必須維持凍結日期、專家與封存邊界",
            )
    market_start = start
    if profile.get("engine_id") in {
        "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday",
        "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday",
        "tx-taiwan-government-bank-support-sideway-rebound-intraday",
        "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday",
        "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
        "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday",
        "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday",
        "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday",
        "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
    }:
        market_start = parse_day(config.get("data_start_date"), "資料暖身開始日期")
        if market_start > start:
            raise CliError(2, "research_coverage_window_invalid", "ETF attention 暖身資料必須早於評估期間")
    rows, market_evidence = (
        load_bounded_market_snapshot(args.data, market_start, end)
        if opening_countermove_engine
        else load_market(args.data, market_start, end)
    )
    series = front_series(rows, "day")
    minute_coverage_days: list[dict[str, Any]] = []
    minute_coverage_evidence: list[dict[str, Any]] = []
    if opening_countermove_engine:
        minute_coverage_days, minute_coverage_evidence = load_shioaji_minute_market(
            args.data,
            start,
            end,
            sealed_end=date(2025, 8, 19),
        )
    large_holder_rows: list[dict[str, Any]] = []
    large_holder_evidence: list[dict[str, Any]] = []
    large_holder_daily_curve: list[dict[str, Any]] = []
    if profile.get("engine_id") == "tx-taiwan-large-holder-exit-diffusion-multiday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "大戶撤退 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        config_parameter_map = {
            "per_stock_exit_threshold_percentage_points": "large_holder_drop_percentage_points",
            "minimum_cross_sectional_security_count": "minimum_cross_sectional_security_count",
            "minimum_report_gap_calendar_days": "minimum_report_gap_calendar_days",
            "maximum_report_gap_calendar_days": "maximum_report_gap_calendar_days",
            "reference_observations": "reference_observations",
            "minimum_prior_observations": "minimum_prior_observations",
            "upper_percentile": "upper_percentile",
            "availability_embargo_calendar_days": "availability_embargo_calendar_days",
            "maximum_holding_trading_days": "maximum_holding_trading_days",
            "minimum_trading_days_to_expiry": "minimum_trading_days_to_expiry",
        }
        if any(
            config.get(config_field) != event_filter[parameter_field]
            for parameter_field, config_field in config_parameter_map.items()
        ):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "大戶撤退 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        large_holder_rows, large_holder_evidence = load_taiwan_large_holder_share(start, end)
        large_holder_daily_curve = term_structure_series(rows, "day")
        for observation in large_holder_daily_curve:
            observation["near_contract"] = observation.get("near_contract") or observation.get("contract")
        apply_contract_expiry_calendar(large_holder_daily_curve, product_spec)
    turnover_rows: list[dict[str, Any]] = []
    turnover_evidence: list[dict[str, Any]] = []
    down_turnover_rows: list[dict[str, Any]] = []
    down_turnover_evidence: list[dict[str, Any]] = []
    breadth_rows: list[dict[str, Any]] = []
    breadth_evidence: list[dict[str, Any]] = []
    dispersion_rows: list[dict[str, Any]] = []
    dispersion_evidence: list[dict[str, Any]] = []
    dispersion_reversal_recent_windows: list[dict[str, Any]] | None = None
    gap_rejection_rows: list[dict[str, Any]] = []
    gap_rejection_evidence: list[dict[str, Any]] = []
    weak_close_rows: list[dict[str, Any]] = []
    weak_close_evidence: list[dict[str, Any]] = []
    margin_deleveraging_rows: list[dict[str, Any]] = []
    margin_deleveraging_evidence: list[dict[str, Any]] = []
    margin_deleveraging_recent_windows: list[dict[str, Any]] | None = None
    margin_short_covering_rows: list[dict[str, Any]] = []
    margin_short_covering_evidence: list[dict[str, Any]] = []
    margin_short_covering_recent_windows: list[dict[str, Any]] | None = None
    institutional_disagreement_rows: list[dict[str, Any]] = []
    institutional_disagreement_evidence: list[dict[str, Any]] = []
    institutional_disagreement_recent_windows: list[dict[str, Any]] | None = None
    etf_attention_rows: list[dict[str, Any]] = []
    etf_attention_evidence: list[dict[str, Any]] = []
    etf_attention_recent_windows: list[dict[str, Any]] | None = None
    sector_total_return_rows: list[dict[str, Any]] = []
    sector_total_return_evidence: list[dict[str, Any]] = []
    sector_total_return_recent_windows: list[dict[str, Any]] | None = None
    taiex_tpex_total_return_rows: list[dict[str, Any]] = []
    taiex_tpex_total_return_evidence: list[dict[str, Any]] = []
    taiex_tpex_recent_windows: list[dict[str, Any]] | None = None
    government_bank_support_rows: list[dict[str, Any]] = []
    government_bank_support_evidence: list[dict[str, Any]] = []
    government_bank_support_recent_windows: list[dict[str, Any]] | None = None
    market_cap_leadership_rows: list[dict[str, Any]] = []
    market_cap_leadership_evidence: list[dict[str, Any]] = []
    market_cap_leadership_recent_windows: list[dict[str, Any]] | None = None
    if profile.get("engine_id") == "tx-prior-day-failed-breakout-sideway-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "TX 假突破 Coverage 必須驗證到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "previous_reference_sessions": event_filter["previous_reference_sessions"],
            "upper_break_comparison": event_filter["upper_break_comparison"],
            "upper_recovery_comparison": event_filter["upper_recovery_comparison"],
            "lower_break_comparison": event_filter["lower_break_comparison"],
            "lower_recovery_comparison": event_filter["lower_recovery_comparison"],
            "exactly_one_failed_side_required": event_filter["exactly_one_failed_side_required"],
            "require_previous_signal_same_contract": event_filter["require_previous_signal_same_contract"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "TX 假突破 Coverage Config 必須與 Candidate 凍結邊界規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "TX 假突破 Coverage 必須凍結到期安全距離")
        if config.get("recent_oos_windows") != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "TX 假突破 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
    if profile.get("engine_id") == "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "下跌成交主導 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "signal_field": event_filter["signal_field"],
            "denominator": event_filter["denominator"],
            "short_threshold": event_filter["short_threshold"],
            "threshold_comparison": event_filter["threshold_comparison"],
            "require_tx_signal_day_direction": event_filter["require_tx_signal_day_direction"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "下跌成交主導 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        if config.get("minimum_directional_security_count") != 100:
            raise CliError(2, "research_coverage_event_config_mismatch", "下跌成交主導 Coverage 必須保留至少 100 檔方向證券")
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days != 3:
            raise CliError(2, "config_invalid", "下跌成交主導 Coverage 到期安全距離必須固定為 3")
        if config.get("recent_oos_windows") != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "下跌成交主導 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        down_turnover_rows, down_turnover_evidence = load_taiwan_down_turnover_share(start, end)
    if profile.get("engine_id") == "tx-bear-friday-de-risking-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "Bear 星期五 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "timezone": event_filter["timezone"],
            "eligible_iso_weekday": event_filter["eligible_iso_weekday"],
            "holiday_substitution": event_filter["holiday_substitution"],
            "preholiday_filter": event_filter["preholiday_filter"],
            "maximum_prior_regime_calendar_gap_days": event_filter[
                "maximum_prior_regime_calendar_gap_days"
            ],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "Bear 星期五 Coverage Config 必須與 Candidate 凍結日曆規則一致",
            )
        if config.get("minimum_trading_days_to_expiry") != 3:
            raise CliError(2, "config_invalid", "Bear 星期五 Coverage 到期安全距離必須固定為 3")
        if config.get("evaluation_windows") != event_filter["windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "Bear 星期五 Coverage Config 必須與 Candidate 凍結三段窗口一致",
            )
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
    if profile.get("engine_id") == "tx-twse-limit-imbalance-regime-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "TWSE 漲跌停失衡 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "advance_limit_field": event_filter["advance_limit_field"],
            "decline_limit_field": event_filter["decline_limit_field"],
            "comparison": event_filter["comparison"],
            "sideway_direction_mapping": event_filter["sideway_direction_mapping"],
            "bear_direction_mapping": event_filter["bear_direction_mapping"],
            "equal_counts_result": event_filter["equal_counts_result"],
            "minimum_limit_count": event_filter["minimum_limit_count"],
            "percentile_or_rolling_threshold": event_filter["percentile_or_rolling_threshold"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "TWSE 漲跌停失衡 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "TWSE 漲跌停失衡 Coverage 必須凍結到期安全距離")
        if config.get("recent_oos_windows") != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "TWSE 漲跌停失衡 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        breadth_rows, breadth_evidence = load_twse_market_breadth(start, end)
    if profile.get("engine_id") == "tx-prior-day-range-contraction-sideway-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "TX 區間收縮 Coverage 必須驗證到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "previous_reference_sessions": event_filter["previous_reference_sessions"],
            "contraction_comparison": event_filter["contraction_comparison"],
            "positive_body_direction": event_filter["positive_body_direction"],
            "negative_body_direction": event_filter["negative_body_direction"],
            "doji_result": event_filter["doji_result"],
            "require_reference_signal_execution_same_contract": event_filter[
                "require_reference_signal_execution_same_contract"
            ],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "TX 區間收縮 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "TX 區間收縮 Coverage 必須凍結到期安全距離")
        if config.get("recent_oos_windows") != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "TX 區間收縮 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
    if profile.get("engine_id") in {
        "tx-taiwan-total-turnover-participation-intraday",
        "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
    }:
        if product_spec is None:
            raise CliError(4, "product_spec_required", "總成交金額 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "reference_observations",
            "minimum_prior_observations",
            "upper_percentile",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "總成交金額 Coverage Config 必須與 Candidate 凍結事件門檻一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "總成交金額 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        turnover_rows, turnover_evidence = load_taiwan_top10_turnover_concentration(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if evaluation_start
                <= parse_day(observation.get("date"), "資料日期")
                <= evaluation_end
            },
        )
    if profile.get("engine_id") == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "當沖廣度 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "reference_observations",
            "minimum_prior_observations",
            "upper_percentile",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "當沖廣度 Coverage Config 必須與 Candidate 凍結事件門檻一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "當沖廣度 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        breadth_rows, breadth_evidence = load_taiwan_day_trading_breadth(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if evaluation_start
                <= parse_day(observation.get("date"), "資料日期")
                <= evaluation_end
            },
        )
    if profile.get("engine_id") == "tx-taiwan-cross-sectional-coherence-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "橫截面同步 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "reference_observations",
            "minimum_prior_observations",
            "lower_percentile",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "橫截面同步 Coverage Config 必須與 Candidate 凍結事件門檻一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "橫截面同步 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        dispersion_rows, dispersion_evidence = load_taiwan_intraday_return_dispersion(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if evaluation_start
                <= parse_day(observation.get("date"), "資料日期")
                <= evaluation_end
            },
        )
    if profile.get("engine_id") == "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "高分散 Bear 反轉 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "reference_observations",
            "minimum_prior_observations",
            "upper_percentile",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "高分散 Bear 反轉 Coverage Config 必須與 Candidate 凍結事件門檻一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "高分散 Bear 反轉 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows is not None:
            if configured_recent_windows != event_filter["recent_windows"]:
                raise CliError(
                    2,
                    "research_coverage_recent_window_invalid",
                    "高分散 Bear 反轉 Coverage Config 必須與 Candidate 凍結近期窗口一致",
                )
            dispersion_reversal_recent_windows = configured_recent_windows
        apply_contract_expiry_calendar(series, product_spec)
        dispersion_rows, dispersion_evidence = load_taiwan_intraday_return_dispersion(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if evaluation_start
                <= parse_day(observation.get("date"), "資料日期")
                <= evaluation_end
                and parse_day(observation.get("date"), "資料日期").weekday() < 5
            },
        )
    if profile.get("engine_id") == "tx-taiwan-gap-rejection-breadth-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "跳空收回 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "significant_gap_fraction",
            "minimum_gap_security_count",
            "reference_observations",
            "minimum_prior_observations",
            "upper_percentile",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "跳空收回 Coverage Config 必須與 Candidate 凍結事件門檻一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "跳空收回 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        gap_rejection_rows, gap_rejection_evidence = load_taiwan_gap_rejection_breadth(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if start
                <= parse_day(observation.get("date"), "資料日期")
                <= evaluation_end
            },
        )
    if profile.get("engine_id") == "tx-taiwan-weak-close-breadth-bear-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "弱勢收盤廣度 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "close_location_threshold",
            "minimum_eligible_security_count",
            "reference_observations",
            "minimum_prior_observations",
            "upper_percentile",
            "require_signal_day_tx_open_to_close_negative",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "弱勢收盤廣度 Coverage Config 必須與 Candidate 凍結事件門檻一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "弱勢收盤廣度 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        weak_close_rows, weak_close_evidence = load_taiwan_weak_close_breadth(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if start
                <= parse_day(observation.get("date"), "資料日期")
                <= evaluation_end
            },
        )
    if profile.get("engine_id") == "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "融資去槓桿 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "lookback_intervals",
            "minimum_negative_daily_changes",
            "require_negative_cumulative_change",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "融資去槓桿 Coverage Config 必須與 Candidate 凍結規則一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "融資去槓桿 Coverage 必須凍結到期安全距離")
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows is not None:
            if configured_recent_windows != event_filter["recent_windows"]:
                raise CliError(
                    2,
                    "research_coverage_recent_window_invalid",
                    "融資去槓桿 Coverage Config 必須與 Candidate 凍結近期窗口一致",
                )
            margin_deleveraging_recent_windows = configured_recent_windows
        apply_contract_expiry_calendar(series, product_spec)
        margin_deleveraging_rows, margin_deleveraging_evidence = (
            load_taiwan_total_margin_purchase_money(start, end)
        )
    if profile.get("engine_id") == "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "融券回補廣度 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        for field in (
            "minimum_active_security_count",
            "covering_breadth_threshold",
            "threshold_comparison",
            "require_positive_tx_signal_day_open_to_close",
            "maximum_calendar_gap_days",
        ):
            if config.get(field) != event_filter[field]:
                raise CliError(
                    2,
                    "research_coverage_event_config_mismatch",
                    "融券回補廣度 Coverage Config 必須與 Candidate 凍結規則一致",
                )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "融券回補廣度 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "融券回補廣度 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        margin_short_covering_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        margin_short_covering_rows, margin_short_covering_evidence = (
            load_taiwan_margin_short_covering_breadth(
                start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "法人分歧 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "institutional_product": event_filter["institutional_product"],
            "disagreement_rule": event_filter["disagreement_condition"],
            "signal_day_tx_return": event_filter["signal_day_tx_return"],
            "direction_rule": "reverse_signal_day_tx_return",
            "required_regime": "Sideway",
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "法人分歧 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "法人分歧 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "法人分歧 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        institutional_disagreement_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        institutional_disagreement_rows, institutional_disagreement_evidence = (
            load_taiwan_foreign_trust_disagreement_breadth(start, end)
        )
    if profile.get("engine_id") == "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "槓反 ETF 注意力 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "leveraged_etf": "00631L",
            "inverse_etf": "00632R",
            "value_field": "Trading_money",
            "reference_window_complete_pair_days": event_filter["reference_window_complete_pair_days"],
            "lower_percentile": event_filter["lower_percentile"],
            "upper_percentile": event_filter["upper_percentile"],
            "quantile_method": event_filter["quantile_method"],
            "threshold_comparison": event_filter["threshold_comparison"],
            "reference_excludes_current": event_filter["reference_excludes_current"],
            "require_same_direction_tx_signal_day": event_filter["require_same_direction_tx_signal_day"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "槓反 ETF 注意力 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "槓反 ETF 注意力 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "槓反 ETF 注意力 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        etf_attention_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        etf_attention_rows, etf_attention_evidence = (
            load_taiwan_leveraged_inverse_etf_attention(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-twse-sector-relative-strength-sideway-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "TWSE 類股相對強弱 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "electronic_field": event_filter["electronic_field"],
            "financial_field": event_filter["financial_field"],
            "signal_field": event_filter["signal_field"],
            "reference_observations": event_filter["reference_observations"],
            "lower_percentile": event_filter["lower_percentile"],
            "upper_percentile": event_filter["upper_percentile"],
            "quantile_method": event_filter["quantile_method"],
            "threshold_comparison": event_filter["threshold_comparison"],
            "reference_excludes_current": event_filter["reference_excludes_current"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "TWSE 類股相對強弱 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "TWSE 類股相對強弱 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "TWSE 類股相對強弱 Coverage Config 必須與 Candidate 凍結 AI 時代窗口一致",
            )
        sector_total_return_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        sector_total_return_rows, sector_total_return_evidence = (
            load_twse_sector_total_return(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "TWSE 五日類股領先 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "electronic_field": event_filter["electronic_field"],
            "financial_field": event_filter["financial_field"],
            "signal_field": event_filter["signal_field"],
            "lookback_complete_observations": event_filter["lookback_complete_observations"],
            "threshold": event_filter["threshold"],
            "threshold_comparison": event_filter["threshold_comparison"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(2, "research_coverage_event_config_mismatch", "TWSE 五日類股領先 Coverage Config 必須與 Candidate 凍結規則一致")
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "TWSE 五日類股領先 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(2, "research_coverage_recent_window_invalid", "TWSE 五日類股領先 Coverage Config 必須與 Candidate 凍結近期窗口一致")
        sector_total_return_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        sector_total_return_rows, sector_total_return_evidence = load_twse_sector_total_return(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if start <= parse_day(observation.get("date"), "資料日期") <= evaluation_end
            },
        )
    if profile.get("engine_id") == "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "TAIEX/TPEx 相對風險偏好 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "taiex_field": event_filter["taiex_field"],
            "tpex_field": event_filter["tpex_field"],
            "signal_field": event_filter["signal_field"],
            "require_negative_relative_return": event_filter["require_negative_relative_return"],
            "require_negative_tx_signal_day_open_to_close": event_filter["require_negative_tx_signal_day_open_to_close"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "TAIEX/TPEx 相對風險偏好 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "TAIEX/TPEx 相對風險偏好 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "TAIEX/TPEx 相對風險偏好 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        taiex_tpex_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        taiex_tpex_total_return_rows, taiex_tpex_total_return_evidence = (
            load_finmind_taiex_tpex_total_return(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-taiwan-government-bank-support-sideway-rebound-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "公股行庫承接 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "signal_field": event_filter["signal_field"],
            "require_positive_government_bank_net_buy": event_filter["require_positive_government_bank_net_buy"],
            "require_negative_tx_signal_day_open_to_close": event_filter["require_negative_tx_signal_day_open_to_close"],
            "known_provider_missing_dates": event_filter["known_provider_missing_dates"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "公股行庫承接 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "公股行庫承接 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "公股行庫承接 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        government_bank_support_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        government_bank_support_rows, government_bank_support_evidence = (
            load_finmind_government_bank_buy_sell_support(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-taiwan-market-cap-leadership-bull-continuation-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "Bull 市值領導 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "market_cap_weighted_field": event_filter["market_cap_weighted_field"],
            "cross_sectional_median_field": event_filter["cross_sectional_median_field"],
            "require_positive_market_cap_weighted_return": event_filter[
                "require_positive_market_cap_weighted_return"
            ],
            "require_market_cap_weighted_above_median": event_filter[
                "require_market_cap_weighted_above_median"
            ],
            "require_tx_signal_day_direction": event_filter["require_tx_signal_day_direction"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "Bull 市值領導 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        if config.get("minimum_trading_days_to_expiry") != 3:
            raise CliError(2, "config_invalid", "Bull 市值領導 Coverage 到期安全距離必須固定為 3")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "Bull 市值領導 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        market_cap_leadership_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        market_cap_leadership_rows, market_cap_leadership_evidence = (
            load_finmind_market_cap_narrow_leadership(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "市值窄幅領漲 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "market_cap_weighted_field": event_filter["market_cap_weighted_field"],
            "cross_sectional_median_field": event_filter["cross_sectional_median_field"],
            "require_positive_market_cap_weighted_return": event_filter["require_positive_market_cap_weighted_return"],
            "require_negative_cross_sectional_median_return": event_filter["require_negative_cross_sectional_median_return"],
            "require_positive_tx_signal_day_open_to_close": event_filter["require_positive_tx_signal_day_open_to_close"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "市值窄幅領漲 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "市值窄幅領漲 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "市值窄幅領漲 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        market_cap_leadership_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        market_cap_leadership_rows, market_cap_leadership_evidence = (
            load_finmind_market_cap_narrow_leadership(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") == "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday":
        if product_spec is None:
            raise CliError(4, "product_spec_required", "多數股票連續兩日轉弱 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "cross_sectional_median_field": event_filter["cross_sectional_median_field"],
            "consecutive_negative_median_days": event_filter["consecutive_negative_median_days"],
            "median_threshold": event_filter["median_threshold"],
            "threshold_comparison": event_filter["threshold_comparison"],
            "require_negative_tx_on_second_signal_day": event_filter["require_negative_tx_on_second_signal_day"],
            "require_negative_tx_on_first_signal_day": event_filter["require_negative_tx_on_first_signal_day"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "多數股票連續兩日轉弱 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "多數股票連續兩日轉弱 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "多數股票連續兩日轉弱 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        market_cap_leadership_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        market_cap_leadership_rows, market_cap_leadership_evidence = (
            load_finmind_market_cap_narrow_leadership(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    if profile.get("engine_id") in {
        "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday",
        "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday",
    }:
        if product_spec is None:
            raise CliError(4, "product_spec_required", "市值相對廣度 Coverage 必須驗證 TX 到期安全")
        event_filter = profile["event_filter"]
        expected_config = {
            "source_product": event_filter["source_product"],
            "market_cap_weighted_field": event_filter["market_cap_weighted_field"],
            "cross_sectional_median_field": event_filter["cross_sectional_median_field"],
            "require_market_cap_weighted_above_median": event_filter["require_market_cap_weighted_above_median"],
            "require_negative_tx_signal_day_open_to_close": event_filter["require_negative_tx_signal_day_open_to_close"],
            "absolute_sign_requirement": event_filter["absolute_sign_requirement"],
            "maximum_calendar_gap_days": event_filter["maximum_calendar_gap_days"],
        }
        if any(config.get(field) != value for field, value in expected_config.items()):
            raise CliError(
                2,
                "research_coverage_event_config_mismatch",
                "市值相對廣度 Coverage Config 必須與 Candidate 凍結規則一致",
            )
        minimum_expiry_days = int(config.get("minimum_trading_days_to_expiry", 0))
        if minimum_expiry_days < 1:
            raise CliError(2, "config_invalid", "市值相對廣度 Coverage 必須凍結到期安全距離")
        configured_recent_windows = config.get("recent_oos_windows")
        if configured_recent_windows != event_filter["recent_windows"]:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "市值相對廣度 Coverage Config 必須與 Candidate 凍結近期窗口一致",
            )
        market_cap_leadership_recent_windows = configured_recent_windows
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
        market_cap_leadership_rows, market_cap_leadership_evidence = (
            load_finmind_market_cap_narrow_leadership(
                market_start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if market_start
                    <= parse_day(observation.get("date"), "資料日期")
                    <= evaluation_end
                },
            )
        )
    night_session_intersection_dates: set[str] | None = None
    if profile.get("engine_id") == "tx-day-price-shock-night-reversal":
        if product_spec is None:
            raise CliError(
                4,
                "product_spec_required",
                "夜盤 Coverage 必須使用版本化 Product Spec 驗證到期安全",
            )
        minimum_expiry_days = int(
            config.get("minimum_trading_days_to_expiry", 0)
        )
        if minimum_expiry_days < 1:
            raise CliError(
                2,
                "config_invalid",
                "夜盤 Coverage 必須凍結至少一個交易日的到期安全距離",
            )
        day_curve = term_structure_series(rows, "day")
        apply_contract_expiry_calendar(day_curve, product_spec)
        day_curve_by_date = {str(item["date"]): item for item in day_curve}
        night_curve_by_date = {
            str(item["date"]): item for item in term_structure_series(rows, "night")
        }
        night_session_intersection_dates = set()
        for trading_date, day_observation in day_curve_by_date.items():
            night_observation = night_curve_by_date.get(trading_date)
            contract = str(day_observation.get("near_contract") or "")
            if not contract or not isinstance(night_observation, dict):
                continue
            if str(night_observation.get("near_contract") or "") != contract:
                continue
            if not price_shock_expiry_safe(
                day_observation,
                minimum_expiry_days,
            ):
                continue
            day_prices = (
                day_observation.get("open_by_contract"),
                day_observation.get("high_by_contract"),
                day_observation.get("low_by_contract"),
                day_observation.get("close_by_contract"),
            )
            night_prices = (
                night_observation.get("open_by_contract"),
                night_observation.get("close_by_contract"),
            )
            if not all(
                isinstance(prices, dict) and prices.get(contract) is not None
                for prices in (*day_prices, *night_prices)
            ):
                continue
            night_session_intersection_dates.add(trading_date)
    tags = tag_regimes(series, regime_spec)
    applicable_by_regime: dict[str, int] = defaultdict(int)
    evaluation_observations = 0
    classification_ready_observations = 0
    eligible_regime_observations = 0
    session_intersection_observations = 0
    coverage_tags = tags
    if profile.get("regime_attribution_lag") in {"prior_complete_day", "prior_completed_day"}:
        coverage_tags = [
            {"direction": "uncertain", "volatility": "uncertain"},
            *tags[:-1],
        ]
    for observation, tag in zip(series, coverage_tags):
        observation_date = parse_day(observation["date"], "資料日期")
        if not evaluation_start <= observation_date <= evaluation_end:
            continue
        evaluation_observations += 1
        session_intersection_ready = (
            night_session_intersection_dates is None
            or observation["date"] in night_session_intersection_dates
        )
        session_intersection_observations += int(session_intersection_ready)
        if tag["direction"] != "uncertain" and tag["volatility"] != "uncertain":
            classification_ready_observations += 1
        if (
            session_intersection_ready
            and coverage_regime_applicable(tag, profile["regime_eligibility"])
        ):
            eligible_regime_observations += 1
            applicable_by_regime[f"{tag['direction']}|{tag['volatility']}"] += 1
    exact_event_coverage: dict[str, Any] = {}
    if profile.get("engine_id") == "tx-regime-opening-countermove-failure-intraday":
        exact_event_coverage = opening_countermove_failure_event_coverage(
            series,
            coverage_tags,
            minute_coverage_days,
            profile,
            evaluation_start,
            evaluation_end,
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-total-turnover-participation-intraday":
        exact_event_coverage = total_turnover_participation_event_coverage(
            series,
            coverage_tags,
            turnover_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-bear-friday-de-risking-intraday":
        exact_event_coverage = bear_friday_event_coverage(
            series,
            coverage_tags,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-prior-day-range-contraction-sideway-reversal-intraday":
        exact_event_coverage = range_contraction_sideway_reversal_event_coverage(
            series,
            coverage_tags,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
        exact_event_coverage = bull_total_turnover_participation_event_coverage(
            series,
            coverage_tags,
            turnover_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-prior-day-failed-breakout-sideway-reversal-intraday":
        exact_event_coverage = failed_breakout_sideway_reversal_event_coverage(
            series,
            coverage_tags,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday":
        exact_event_coverage = down_turnover_dominance_sideway_event_coverage(
            series,
            coverage_tags,
            down_turnover_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday":
        exact_event_coverage = market_cap_relative_breadth_bear_event_coverage(
            series,
            coverage_tags,
            market_cap_leadership_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            market_cap_leadership_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday":
        exact_event_coverage = market_cap_relative_breadth_sideway_breakdown_event_coverage(
            series,
            coverage_tags,
            market_cap_leadership_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            market_cap_leadership_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday":
        exact_event_coverage = cross_sectional_median_two_day_sideway_breakdown_event_coverage(
            series,
            coverage_tags,
            market_cap_leadership_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            market_cap_leadership_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday":
        exact_event_coverage = leveraged_inverse_etf_attention_event_coverage(
            series,
            coverage_tags,
            etf_attention_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            etf_attention_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-twse-limit-imbalance-regime-continuation-intraday":
        exact_event_coverage = twse_limit_imbalance_event_coverage(
            series,
            coverage_tags,
            breadth_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            config.get("recent_oos_windows") or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(int, exact_event_coverage["applicable_regime_observations"])
    if profile.get("engine_id") == "tx-twse-sector-relative-strength-sideway-reversal-intraday":
        exact_event_coverage = twse_sector_relative_strength_event_coverage(
            series,
            coverage_tags,
            sector_total_return_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            sector_total_return_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        exact_event_coverage = twse_sector_five_day_leadership_event_coverage(
            series,
            coverage_tags,
            sector_total_return_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            sector_total_return_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(int, exact_event_coverage["applicable_regime_observations"])
    if profile.get("engine_id") == "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday":
        exact_event_coverage = taiex_tpex_relative_risk_appetite_event_coverage(
            series,
            coverage_tags,
            taiex_tpex_total_return_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            taiex_tpex_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-government-bank-support-sideway-rebound-intraday":
        exact_event_coverage = government_bank_support_event_coverage(
            series,
            coverage_tags,
            government_bank_support_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            government_bank_support_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-market-cap-leadership-bull-continuation-intraday":
        exact_event_coverage = market_cap_leadership_bull_event_coverage(
            series,
            coverage_tags,
            market_cap_leadership_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            market_cap_leadership_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday":
        exact_event_coverage = market_cap_narrow_leadership_event_coverage(
            series,
            coverage_tags,
            market_cap_leadership_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            market_cap_leadership_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday":
        exact_event_coverage = day_trading_breadth_event_coverage(
            series,
            coverage_tags,
            breadth_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-cross-sectional-coherence-continuation-intraday":
        exact_event_coverage = cross_sectional_coherence_event_coverage(
            series,
            coverage_tags,
            dispersion_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday":
        exact_event_coverage = cross_sectional_dispersion_bear_reversal_event_coverage(
            series,
            coverage_tags,
            dispersion_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            dispersion_reversal_recent_windows,
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-gap-rejection-breadth-intraday":
        exact_event_coverage = gap_rejection_event_coverage(
            series,
            coverage_tags,
            gap_rejection_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-weak-close-breadth-bear-continuation-intraday":
        exact_event_coverage = weak_close_breadth_event_coverage(
            series,
            coverage_tags,
            weak_close_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday":
        exact_event_coverage = margin_deleveraging_event_coverage(
            series,
            coverage_tags,
            margin_deleveraging_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            margin_deleveraging_recent_windows,
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday":
        exact_event_coverage = margin_short_covering_breadth_event_coverage(
            series,
            coverage_tags,
            margin_short_covering_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            margin_short_covering_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
        exact_event_coverage = institutional_disagreement_event_coverage(
            series,
            coverage_tags,
            institutional_disagreement_rows,
            profile,
            evaluation_start,
            evaluation_end,
            int(config["minimum_trading_days_to_expiry"]),
            institutional_disagreement_recent_windows or [],
        )
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    if profile.get("engine_id") == "tx-taiwan-large-holder-exit-diffusion-multiday":
        recent_windows = config.get("recent_oos_windows")
        recent_oos_2 = [
            item
            for item in recent_windows
            if isinstance(item, dict) and item.get("name") == "recent_oos_2"
        ] if isinstance(recent_windows, list) else []
        if len(recent_oos_2) != 1:
            raise CliError(
                2,
                "research_coverage_recent_window_invalid",
                "大戶撤退 Coverage 必須固定唯一 recent_oos_2 區間",
            )
        regime_tags_by_date = {
            str(observation["date"]): tag
            for observation, tag in zip(series, tags)
        }
        try:
            exact_event_coverage = evaluate_large_holder_exit_diffusion_coverage(
                weekly_rows=large_holder_rows,
                daily_rows=large_holder_daily_curve,
                regime_tags_by_date=regime_tags_by_date,
                parameters=profile["event_filter"],
                evaluation_start=evaluation_start,
                evaluation_end=evaluation_end,
                recent_oos_2_start=parse_day(recent_oos_2[0].get("start"), "recent_oos_2 開始日期"),
                recent_oos_2_end=parse_day(recent_oos_2[0].get("end"), "recent_oos_2 結束日期"),
            )
        except LargeHolderExitDiffusionError as exc:
            raise CliError(4, exc.code, exc.message, exc.details) from exc
        eligible_regime_observations = exact_event_coverage["eligible_regime_observations"]
        applicable_by_regime = defaultdict(
            int,
            exact_event_coverage["applicable_regime_observations"],
        )
    minimum = profile["minimum_eligible_regime_observations"]
    coverage_passed = eligible_regime_observations >= minimum
    if exact_event_coverage:
        exact_event_coverage["failed_gates"] = [
            gate
            for gate, failed in (
                ("minimum_total_events", eligible_regime_observations < minimum),
                (
                    "minimum_long_events",
                    exact_event_coverage["eligible_long_events"]
                    < profile["event_filter"]["minimum_long_events"],
                ),
                (
                    "minimum_short_events",
                    exact_event_coverage["eligible_short_events"]
                    < profile["event_filter"]["minimum_short_events"],
                ),
            )
            if failed
        ]
        if profile.get("engine_id") == "tx-bear-friday-de-risking-intraday":
            exact_event_coverage["failed_gates"].extend(
                f"minimum_{name}_events"
                for name, count in exact_event_coverage["window_event_counts"].items()
                if count < exact_event_coverage["minimum_window_events"][name]
            )
        if (
            profile.get("engine_id") == "tx-taiwan-large-holder-exit-diffusion-multiday"
            and exact_event_coverage["recent_oos_2_round_trips"]
            < profile["event_filter"]["minimum_recent_oos_2_round_trips"]
        ):
            exact_event_coverage["failed_gates"].append("minimum_recent_oos_2_round_trips")
        if profile.get("engine_id") == "tx-taiwan-weak-close-breadth-bear-continuation-intraday":
            minimum_each_window = exact_event_coverage["minimum_events_each_recent_window"]
            exact_event_coverage["failed_gates"].extend(
                f"minimum_{name}_events"
                for name, count in exact_event_coverage["recent_window_event_counts"].items()
                if count < minimum_each_window
            )
        if (
            profile.get("engine_id") == "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday"
            and "recent_window_event_counts" in exact_event_coverage
        ):
            minimum_each_window = exact_event_coverage["minimum_events_each_recent_window"]
            exact_event_coverage["failed_gates"].extend(
                f"minimum_{name}_events"
                for name, count in exact_event_coverage["recent_window_event_counts"].items()
                if count < minimum_each_window
            )
        if (
            profile.get("engine_id") in {
                "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday",
                "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday",
                "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday",
            }
            and "recent_window_event_counts" in exact_event_coverage
        ):
            minimum_each_window = exact_event_coverage["minimum_events_each_recent_window"]
            exact_event_coverage["failed_gates"].extend(
                f"minimum_{name}_events"
                for name, count in exact_event_coverage["recent_window_event_counts"].items()
                if count < minimum_each_window
            )
        if profile.get("engine_id") in {
            "tx-regime-opening-countermove-failure-intraday",
            "tx-twse-limit-imbalance-regime-continuation-intraday",
            "tx-twse-sector-relative-strength-sideway-reversal-intraday",
            "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
            "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday",
            "tx-taiwan-government-bank-support-sideway-rebound-intraday",
            "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday",
            "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday",
            "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday",
            "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday",
            "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
            "tx-prior-day-failed-breakout-sideway-reversal-intraday",
            "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday",
            "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
            "tx-prior-day-range-contraction-sideway-reversal-intraday",
        }:
            exact_event_coverage["failed_gates"].extend(
                f"minimum_{name}_events"
                for name, count in exact_event_coverage["recent_window_event_counts"].items()
                if count < exact_event_coverage["minimum_recent_window_events"][name]
            )
        if (
            profile.get("engine_id") == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday"
            and "recent_window_event_counts" in exact_event_coverage
        ):
            minimum_each_window = exact_event_coverage["minimum_events_each_recent_window"]
            exact_event_coverage["failed_gates"].extend(
                f"minimum_{name}_events"
                for name, count in exact_event_coverage["recent_window_event_counts"].items()
                if count < minimum_each_window
            )
        coverage_passed = coverage_passed and (
            exact_event_coverage["eligible_long_events"]
            >= profile["event_filter"]["minimum_long_events"]
            and exact_event_coverage["eligible_short_events"]
            >= profile["event_filter"]["minimum_short_events"]
        )
        if profile.get("engine_id") == "tx-bear-friday-de-risking-intraday":
            coverage_passed = coverage_passed and all(
                count >= exact_event_coverage["minimum_window_events"][name]
                for name, count in exact_event_coverage["window_event_counts"].items()
            )
        if profile.get("engine_id") == "tx-taiwan-large-holder-exit-diffusion-multiday":
            coverage_passed = coverage_passed and (
                exact_event_coverage["recent_oos_2_round_trips"]
                >= profile["event_filter"]["minimum_recent_oos_2_round_trips"]
            )
        if profile.get("engine_id") == "tx-taiwan-weak-close-breadth-bear-continuation-intraday":
            coverage_passed = coverage_passed and all(
                count >= exact_event_coverage["minimum_events_each_recent_window"]
                for count in exact_event_coverage["recent_window_event_counts"].values()
            )
        if (
            profile.get("engine_id") == "tx-taiwan-cross-sectional-dispersion-bear-reversal-intraday"
            and "recent_window_event_counts" in exact_event_coverage
        ):
            coverage_passed = coverage_passed and all(
                count >= exact_event_coverage["minimum_events_each_recent_window"]
                for count in exact_event_coverage["recent_window_event_counts"].values()
            )
        if (
            profile.get("engine_id") in {
                "tx-taiwan-total-margin-deleveraging-bear-continuation-intraday",
                "tx-taiwan-margin-short-covering-breadth-bear-rebound-intraday",
                "tx-taiwan-leveraged-inverse-etf-attention-sideway-reversal-intraday",
            }
            and "recent_window_event_counts" in exact_event_coverage
        ):
            coverage_passed = coverage_passed and all(
                count >= exact_event_coverage["minimum_events_each_recent_window"]
                for count in exact_event_coverage["recent_window_event_counts"].values()
            )
        if profile.get("engine_id") in {
            "tx-regime-opening-countermove-failure-intraday",
            "tx-twse-limit-imbalance-regime-continuation-intraday",
            "tx-twse-sector-relative-strength-sideway-reversal-intraday",
            "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
            "tx-taiex-tpex-relative-risk-appetite-bear-continuation-intraday",
            "tx-taiwan-government-bank-support-sideway-rebound-intraday",
            "tx-taiwan-market-cap-narrow-leadership-sideway-reversal-intraday",
            "tx-taiwan-market-cap-relative-breadth-bear-continuation-intraday",
            "tx-taiwan-market-cap-relative-breadth-sideway-breakdown-intraday",
            "tx-taiwan-cross-sectional-median-two-day-sideway-breakdown-intraday",
            "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
            "tx-prior-day-failed-breakout-sideway-reversal-intraday",
            "tx-taiwan-down-turnover-dominance-sideway-continuation-intraday",
            "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
            "tx-prior-day-range-contraction-sideway-reversal-intraday",
        }:
            coverage_passed = coverage_passed and all(
                count >= exact_event_coverage["minimum_recent_window_events"][name]
                for name, count in exact_event_coverage["recent_window_event_counts"].items()
            )
        if (
            profile.get("engine_id") == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday"
            and "recent_window_event_counts" in exact_event_coverage
        ):
            coverage_passed = coverage_passed and all(
                count >= exact_event_coverage["minimum_events_each_recent_window"]
                for count in exact_event_coverage["recent_window_event_counts"].values()
            )
    decision = "coverage_sufficient" if coverage_passed else "coverage_insufficient"
    data_hash = hashlib.sha256(
        "|".join(
            item["sha256"]
            for item in [
                *market_evidence,
                *minute_coverage_evidence,
                *turnover_evidence,
                *down_turnover_evidence,
                *breadth_evidence,
                *dispersion_evidence,
                *gap_rejection_evidence,
                *weak_close_evidence,
                *margin_deleveraging_evidence,
                *margin_short_covering_evidence,
                *institutional_disagreement_evidence,
                *etf_attention_evidence,
                *sector_total_return_evidence,
                *taiex_tpex_total_return_evidence,
                *government_bank_support_evidence,
                *market_cap_leadership_evidence,
                *large_holder_evidence,
            ]
        ).encode("utf-8")
    ).hexdigest()
    profile_hash = canonical_sha256(profile)
    precheck_id = "coverage-" + hashlib.sha256(
        "|".join((profile_hash, config_hash, data_hash)).encode("utf-8")
    ).hexdigest()[:20]
    artifact = {
        "research_coverage_precheck_schema_version": 1,
        "precheck_id": precheck_id,
        "created_at": now(),
        "decision": decision,
        "candidate_coverage_profile": profile,
        "candidate_coverage_profile_sha256": profile_hash,
        "candidate_source": {"path": str(candidate_path), "sha256": candidate_hash},
        "config": {
            "path": str(config_path),
            "sha256": config_hash,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
            "evaluation_start_date": evaluation_start.isoformat(),
            "evaluation_end_date": evaluation_end.isoformat(),
        },
        "coverage": {
            "market_day_observations": len(series),
            "evaluation_observations": evaluation_observations,
            "classification_ready_observations": classification_ready_observations,
            "eligible_regime_observations": eligible_regime_observations,
            "session_intersection_observations": session_intersection_observations,
            "minimum_eligible_regime_observations": minimum,
            "eligible_regime_ratio": (
                eligible_regime_observations / evaluation_observations
                if evaluation_observations
                else 0.0
            ),
            "applicable_regime_observations": dict(sorted(applicable_by_regime.items())),
            **{
                key: value
                for key, value in exact_event_coverage.items()
                if key != "applicable_regime_observations"
            },
        },
        "evidence": [
            {"type": "research_candidate", "path": str(candidate_path), "sha256": candidate_hash},
            {"type": "config", "path": str(config_path), "sha256": config_hash},
            {"type": "regime_spec", "path": str(regime_path), "sha256": regime_hash},
            {
                "type": "product_spec",
                "path": str(product_spec_path),
                "sha256": product_spec_hash,
            },
            *market_evidence,
            *minute_coverage_evidence,
            *turnover_evidence,
            *down_turnover_evidence,
            *breadth_evidence,
            *dispersion_evidence,
            *gap_rejection_evidence,
            *weak_close_evidence,
            *margin_deleveraging_evidence,
            *margin_short_covering_evidence,
            *institutional_disagreement_evidence,
            *etf_attention_evidence,
            *sector_total_return_evidence,
            *taiex_tpex_total_return_evidence,
            *government_bank_support_evidence,
            *market_cap_leadership_evidence,
            *large_holder_evidence,
        ],
        "backtest_executed": False,
        "performance_metrics_calculated": False,
        "signal_generated": False,
        "strategy_registered": False,
        "portfolio_decision": False,
        "risk_approved": False,
        "execution_authorized": False,
        "lifecycle_effect": "none",
    }
    target = coverage_artifact_path(args.output)
    immutable_write_json(
        target,
        artifact,
        "research_coverage_artifact_conflict",
        "既有 Regime 覆蓋率預檢 Artifact 不可覆寫",
    )
    return (
        output(
            "coverage",
            data={
                "precheck_id": precheck_id,
                "decision": decision,
                "coverage": artifact["coverage"],
                "artifact": str(target),
                "sha256": file_hash(target),
                "backtest_executed": False,
                "strategy_registered": False,
                "lifecycle_effect": "none",
            },
            evidence=artifact["evidence"],
            warnings=(
                ["精確可執行事件未通過事前總量或多空分向門檻；不得登錄 Candidate 或啟動 Backtest Run。"]
                if decision == "coverage_insufficient" and exact_event_coverage
                else (
                    ["適用 Regime 歷史樣本不足；不得登錄 Candidate 或啟動 Backtest Run。"]
                    if decision == "coverage_insufficient"
                    else ["覆蓋率達標只允許進入正式 Candidate 登錄；不代表策略有績效或可交易。"]
                )
            ),
        ),
        0,
    )


def command_signal(args: argparse.Namespace):
    strategy, strategy_path, strategy_hash = load_strategy(args.strategy, args.version)
    engine_id = strategy_engine_id(strategy, args.strategy)
    if engine_id not in (
        "tx-directional-carry",
        "tx-prior-day-carry-intraday",
        "tx-prior-day-price-shock-intraday-reversal",
        "tx-foreign-positioning-global-intraday",
        "tx-day-price-shock-night-reversal",
        "tx-day-price-shock-cross-session-reversal",
    ):
        raise CliError(3, "signal_strategy_unsupported", "Signal Runtime 尚未支援此Engine")
    config, config_path, config_hash = load_yaml(args.config, "Signal Config")
    regime_spec, regime_path, regime_hash = load_regime_spec(strategy)
    product_spec, product_spec_path, product_spec_hash = load_product_spec(strategy)
    validate_product_alignment(strategy, product_spec, args.data, config)
    as_of = parse_day(args.as_of, "Signal as-of")
    start = parse_day(config.get("start_date"), "開始日期")
    configured_end = parse_day(config.get("end_date"), "結束日期")
    allow_prospective = bool(getattr(args, "allow_prospective_as_of", False))
    prospective_extension_used = as_of > configured_end
    if as_of < start or (prospective_extension_used and not allow_prospective):
        raise CliError(2, "signal_date_outside_config", "Signal as-of 不在固定 Config 期間內")
    rows, data_evidence = load_market(args.data, start, as_of)
    institutional_rows: list[dict[str, Any]] = []
    official_us_rows: list[dict[str, Any]] = []
    if engine_id == "tx-foreign-positioning-global-intraday":
        institutional_rows, institutional_evidence = load_institutional_derivatives_market(
            start,
            as_of,
        )
        data_evidence = [*data_evidence, *institutional_evidence]
        mechanism = str(strategy.get("parameters", {}).get("mechanism", ""))
        if mechanism != "foreign_options_agreement_only":
            official_us_rows, official_us_evidence = load_official_us_risk_market(
                start,
                as_of,
            )
            data_evidence = [*data_evidence, *official_us_evidence]
    operational_session_evidence = getattr(args, "session_evidence", None)
    operational_evidence_item: dict[str, Any] | None = None
    if operational_session_evidence:
        if engine_id != "tx-day-price-shock-night-reversal":
            raise CliError(
                5,
                "operational_session_evidence_engine_forbidden",
                "營運 Session Evidence 僅批准用於同日夜盤價格衝擊策略",
            )
        if not allow_prospective:
            raise CliError(
                5,
                "operational_session_evidence_research_forbidden",
                "營運 Session Evidence 不得用於歷史研究或回測",
            )
        session_envelope, session_path, session_hash = load_operational_session_evidence(
            operational_session_evidence,
            product=args.data,
            as_of=as_of,
        )
        rows = append_operational_day_session(rows, session_envelope)
        operational_evidence_item = {
            "type": "operational_session_evidence",
            "path": str(session_path),
            "sha256": session_hash,
        }
    price_series = front_series(rows, config.get("session", "day"))
    curve_series = term_structure_series(rows, config.get("session", "day"))
    if product_spec is None:
        raise CliError(4, "product_spec_required", "Carry／日內 Signal 必須使用版本化 Product Spec")
    apply_contract_expiry_calendar(curve_series, product_spec)
    official_calendar, calendar_path, calendar_hash = load_official_market_calendar(
        as_of.year
    )
    apply_official_future_expiry_calendar(curve_series, official_calendar)
    if engine_id == "tx-foreign-positioning-global-intraday":
        try:
            signal = evaluate_institutional_signal(
                contract_series(rows, "day"),
                front_series(rows, "night"),
                institutional_rows,
                official_us_rows,
                config,
                strategy,
                as_of,
            )
        except InstitutionalGlobalIntradayError as exc:
            raise CliError(2, exc.code, exc.message) from exc
    elif engine_id == "tx-prior-day-carry-intraday":
        signal = evaluate_prior_day_intraday_signal(
            curve_series,
            price_series,
            config,
            strategy,
            regime_spec,
            as_of,
        )
    elif engine_id in (
        "tx-prior-day-price-shock-intraday-reversal",
        "tx-day-price-shock-night-reversal",
        "tx-day-price-shock-cross-session-reversal",
    ):
        signal = evaluate_price_shock_intraday_signal(
            curve_series,
            price_series,
            config,
            strategy,
            regime_spec,
            as_of,
            execution_session=(
                "cross_session"
                if engine_id == "tx-day-price-shock-cross-session-reversal"
                else (
                    "night"
                    if engine_id == "tx-day-price-shock-night-reversal"
                    else "day"
                )
            ),
            official_calendar=official_calendar,
        )
    else:
        signal = evaluate_directional_carry_signal(
            curve_series,
            price_series,
            config,
            strategy,
            regime_spec,
            as_of,
        )
    evidence = [
        {"type": "strategy", "path": str(strategy_path), "sha256": strategy_hash},
        {"type": "config", "path": str(config_path), "sha256": config_hash},
        {
            "type": "regime_spec",
            "path": str(regime_path),
            "sha256": regime_hash,
        },
        {
            "type": "product_spec",
            "path": str(product_spec_path),
            "sha256": product_spec_hash,
        },
        {
            "type": "official_market_calendar",
            "path": str(calendar_path),
            "sha256": calendar_hash,
        },
        *data_evidence,
        *(
            [operational_evidence_item]
            if operational_evidence_item is not None
            else []
        ),
    ]
    return output(
        "signal",
        data={
            "engine_version": ENGINE_VERSION,
            "engine_id": engine_id,
            "strategy_id": args.strategy,
            "strategy_version": args.version,
            "data_product": args.data.upper(),
            "signal": signal,
            "signal_window": {
                "config_start_date": start.isoformat(),
                "config_end_date": configured_end.isoformat(),
                "as_of": as_of.isoformat(),
                "prospective_extension_requested": allow_prospective,
                "prospective_extension_used": prospective_extension_used,
                "historical_config_unchanged": True,
                "market_data_cutoff": as_of.isoformat(),
                "operational_session_evidence_used": (
                    operational_evidence_item is not None
                ),
            },
            "portfolio_decision": False,
            "risk_approved": False,
            "execution_authorized": False,
            "lifecycle_effect": "none",
        },
        evidence=evidence,
        warnings=[
            "Regime 欄位是歷史 trailing-only 證據，不取代 Market Agent 的當日最終 Regime",
            "本命令只產生凍結規則的原始訊號，不選策略、不配置資金、不下單",
            "未來到期日使用 TAIFEX 年度官方開休市表；臨時停市仍須由每日公告監控",
        ]
        + (
            [
                "本Signal使用凍結Config期間之後的新完整市場資料；Config內容與歷史評估證據未修改",
            ]
            if prospective_extension_used
            else []
        ),
    ), 0


def command_run(args: argparse.Namespace):
    (
        strategy,
        strategy_path,
        strategy_hash,
        subject_id,
        subject_version,
        subject_type,
    ) = load_run_subject(args)
    engine_id = strategy_engine_id(strategy, subject_id)
    if subject_type != "research_hypothesis" and engine_id in RESEARCH_ONLY_ENGINES:
        raise CliError(4, "research_engine_subject_invalid", "Research-only engine requires a frozen Research Hypothesis")
    if engine_id not in SUPPORTED_STRATEGIES:
        raise CliError(3, "strategy_unsupported", "Backtest Engine 尚未支援此策略")
    config, config_path, config_hash = load_yaml(args.config, "Backtest Config")
    regime_spec, regime_path, regime_hash = load_regime_spec(strategy)
    product_spec, product_spec_path, product_spec_hash = load_product_spec(strategy)
    validate_product_alignment(strategy, product_spec, args.data, config)
    start = parse_day(config.get("start_date"), "開始日期")
    end = parse_day(config.get("end_date"), "結束日期")
    rows, data_evidence = (
        load_bounded_market_snapshot(args.data, start, end)
        if engine_id in {
            "tx-large-trader-open-interest-intraday",
            "tx-market-open-interest-intraday",
            "tx-market-wide-options-sentiment-intraday",
            "tx-twse-market-breadth-intraday",
            "tx-taiwan-four-digit-breadth-intraday",
            "tx-taiwan-foreign-buy-breadth-intraday",
            "tx-taiwan-foreign-trust-agreement-breadth-intraday",
            "tx-taiwan-foreign-trust-agreement-close-value-intraday",
            "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
            "tx-taiwan-total-margin-countertrend-crowding-intraday",
            "tx-taiwan-down-turnover-capitulation-intraday",
            "tx-taiwan-top10-turnover-concentration-intraday",
            "tx-taiwan-sbl-short-pressure-intraday",
            "tx-dealer-hedging-pressure-intraday",
        }
        else load_market(args.data, start, end)
    )
    series = (
        trend_front_series(rows, config.get("session", "day"))
        if engine_id in {"tx-trend-following", "tx-bull-pullback-recovery"}
        else front_series(rows, config.get("session", "day"))
    )
    if engine_id in {
        "tx-trend-following",
        "tx-bull-pullback-recovery",
        "tx-twse-market-breadth-intraday",
        "tx-taiwan-four-digit-breadth-intraday",
        "tx-taiwan-foreign-buy-breadth-intraday",
        "tx-taiwan-foreign-trust-agreement-breadth-intraday",
        "tx-taiwan-foreign-trust-agreement-close-value-intraday",
        "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
        "tx-taiwan-total-margin-countertrend-crowding-intraday",
        "tx-taiwan-down-turnover-capitulation-intraday",
        "tx-taiwan-top10-turnover-concentration-intraday",
        "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
        "tx-taiwan-market-cap-leadership-bull-continuation-intraday",
        "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
        "tx-taiwan-gap-rejection-breadth-intraday",
        "tx-taiwan-sbl-short-pressure-intraday",
        "tx-dealer-hedging-pressure-intraday",
        "tx-prior-day-range-contraction-sideway-reversal-intraday",
        "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
    }:
        if product_spec is None:
            raise CliError(
                4,
                "product_spec_required",
                "Trend 回測必須使用版本化 Product Spec 計算到期安全",
            )
        for observation in series:
            observation["near_contract"] = observation.get("contract")
        apply_contract_expiry_calendar(series, product_spec)
    minute_days: list[dict[str, Any]] | None = None
    official_us_rows: list[dict[str, Any]] | None = None
    institutional_rows: list[dict[str, Any]] | None = None
    large_trader_rows: list[dict[str, Any]] | None = None
    txo_put_call_rows: list[dict[str, Any]] | None = None
    twse_breadth_rows: list[dict[str, Any]] | None = None
    four_digit_breadth_rows: list[dict[str, Any]] | None = None
    foreign_buy_breadth_rows: list[dict[str, Any]] | None = None
    agreement_breadth_rows: list[dict[str, Any]] | None = None
    agreement_close_value_rows: list[dict[str, Any]] | None = None
    disagreement_breadth_rows: list[dict[str, Any]] | None = None
    total_margin_rows: list[dict[str, Any]] | None = None
    down_turnover_rows: list[dict[str, Any]] | None = None
    turnover_concentration_rows: list[dict[str, Any]] | None = None
    total_turnover_rows: list[dict[str, Any]] | None = None
    market_cap_leadership_run_rows: list[dict[str, Any]] | None = None
    day_trading_breadth_rows: list[dict[str, Any]] | None = None
    gap_rejection_rows: list[dict[str, Any]] | None = None
    sbl_short_pressure_rows: list[dict[str, Any]] | None = None
    dealer_hedging_rows: list[dict[str, Any]] | None = None
    sector_leadership_rows: list[dict[str, Any]] | None = None
    regime_shock_flip = bool(
        engine_id == "tx-global-risk-night-response-intraday"
        and strategy.get("parameters", {}).get("mechanism")
        == "regime_shock_flip_opening_confirmation"
    )
    if engine_id in {
        "tx-prior-day-minute-structure-intraday",
        "tx-same-day-opening-intraday",
        "tx-intraday-mechanism-research",
        "tx-foreign-positioning-global-intraday",
    } or regime_shock_flip:
        minute_days, minute_evidence = load_shioaji_minute_market(
            args.data,
            start,
            end,
        )
        data_evidence = [*data_evidence, *minute_evidence]
    if engine_id == "tx-global-risk-night-response-intraday":
        official_us_rows, official_us_evidence = load_official_us_risk_market(
            start,
            end,
        )
        data_evidence = [*data_evidence, *official_us_evidence]
    if engine_id == "tx-foreign-positioning-global-intraday":
        official_us_rows, official_us_evidence = load_official_us_risk_market(
            start,
            end,
        )
        institutional_rows, institutional_evidence = load_institutional_derivatives_market(
            start,
            end,
        )
        data_evidence = [
            *data_evidence,
            *official_us_evidence,
            *institutional_evidence,
        ]
    if engine_id == "tx-large-trader-open-interest-intraday":
        large_trader_rows, large_trader_evidence = load_large_trader_open_interest_market(
            start,
            end,
        )
        data_evidence = [*data_evidence, *large_trader_evidence]
    if engine_id == "tx-market-wide-options-sentiment-intraday":
        txo_put_call_rows, txo_put_call_evidence = load_txo_put_call_market(
            start,
            end,
        )
        data_evidence = [*data_evidence, *txo_put_call_evidence]
    if engine_id == "tx-twse-market-breadth-intraday":
        twse_breadth_rows, twse_breadth_evidence = load_twse_market_breadth(start, end)
        data_evidence = [*data_evidence, *twse_breadth_evidence]
    if engine_id == "tx-taiwan-four-digit-breadth-intraday":
        four_digit_breadth_rows, four_digit_breadth_evidence = load_taiwan_four_digit_breadth(
            start,
            end,
        )
        data_evidence = [*data_evidence, *four_digit_breadth_evidence]
    if engine_id == "tx-taiwan-foreign-buy-breadth-intraday":
        foreign_buy_breadth_rows, foreign_buy_breadth_evidence = load_taiwan_foreign_buy_breadth(
            start,
            end,
        )
        data_evidence = [*data_evidence, *foreign_buy_breadth_evidence]
    if engine_id == "tx-taiwan-foreign-trust-agreement-breadth-intraday":
        agreement_breadth_rows, agreement_breadth_evidence = load_taiwan_foreign_trust_agreement_breadth(
            start,
            end,
        )
        data_evidence = [*data_evidence, *agreement_breadth_evidence]
    if engine_id == "tx-taiwan-foreign-trust-agreement-close-value-intraday":
        agreement_close_value_rows, agreement_close_value_evidence = load_taiwan_foreign_trust_agreement_close_value(
            start,
            end,
        )
        data_evidence = [*data_evidence, *agreement_close_value_evidence]
    if engine_id == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
        disagreement_breadth_rows, disagreement_breadth_evidence = (
            load_taiwan_foreign_trust_disagreement_breadth(start, end)
        )
        data_evidence = [*data_evidence, *disagreement_breadth_evidence]
    if engine_id == "tx-taiwan-total-margin-countertrend-crowding-intraday":
        total_margin_rows, total_margin_evidence = load_taiwan_total_margin_purchase_money(
            start,
            end,
        )
        data_evidence = [*data_evidence, *total_margin_evidence]
    if engine_id == "tx-taiwan-down-turnover-capitulation-intraday":
        down_turnover_rows, down_turnover_evidence = load_taiwan_down_turnover_share(
            start,
            end,
        )
        data_evidence = [*data_evidence, *down_turnover_evidence]
    if engine_id == "tx-taiwan-top10-turnover-concentration-intraday":
        turnover_concentration_rows, turnover_concentration_evidence = load_taiwan_top10_turnover_concentration(
            start,
            end,
        )
        data_evidence = [*data_evidence, *turnover_concentration_evidence]
    if engine_id == "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
        total_turnover_rows, total_turnover_evidence = load_taiwan_top10_turnover_concentration(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if parse_day(
                    config.get("evaluation_start_date", config.get("start_date")),
                    "評估開始日期",
                )
                <= parse_day(observation.get("date"), "資料日期")
                <= parse_day(
                    config.get("evaluation_end_date", config.get("end_date")),
                    "評估結束日期",
                )
            },
        )
        data_evidence = [*data_evidence, *total_turnover_evidence]
    if engine_id == "tx-taiwan-market-cap-leadership-bull-continuation-intraday":
        market_cap_leadership_run_rows, market_cap_leadership_run_evidence = (
            load_finmind_market_cap_narrow_leadership(
                start,
                end,
                required_dates={
                    parse_day(observation.get("date"), "資料日期")
                    for observation in series
                    if parse_day(
                        config.get("evaluation_start_date", config.get("start_date")),
                        "評估開始日期",
                    )
                    <= parse_day(observation.get("date"), "資料日期")
                    <= parse_day(
                        config.get("evaluation_end_date", config.get("end_date")),
                        "評估結束日期",
                    )
                },
            )
        )
        data_evidence = [*data_evidence, *market_cap_leadership_run_evidence]
    if engine_id == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday":
        day_trading_breadth_rows, day_trading_breadth_evidence = load_taiwan_day_trading_breadth(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if parse_day(
                    config.get("evaluation_start_date", config.get("start_date")),
                    "評估開始日期",
                )
                <= parse_day(observation.get("date"), "資料日期")
                <= parse_day(
                    config.get("evaluation_end_date", config.get("end_date")),
                    "評估結束日期",
                )
            },
        )
        data_evidence = [*data_evidence, *day_trading_breadth_evidence]
    if engine_id == "tx-taiwan-gap-rejection-breadth-intraday":
        gap_rejection_rows, gap_rejection_evidence = load_taiwan_gap_rejection_breadth(
            start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if start
                <= parse_day(observation.get("date"), "資料日期")
                <= parse_day(
                    config.get("evaluation_end_date", config.get("end_date")),
                    "評估結束日期",
                )
            },
        )
        data_evidence = [*data_evidence, *gap_rejection_evidence]
    if engine_id == "tx-taiwan-sbl-short-pressure-intraday":
        sbl_short_pressure_rows, sbl_short_pressure_evidence = load_taiwan_sbl_short_pressure(
            start,
            end,
        )
        data_evidence = [*data_evidence, *sbl_short_pressure_evidence]
    if engine_id == "tx-dealer-hedging-pressure-intraday":
        dealer_hedging_rows, dealer_hedging_evidence = load_dealer_hedging_derivatives_market(
            start,
            end,
        )
        data_evidence = [*data_evidence, *dealer_hedging_evidence]
    if engine_id == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        sector_start = parse_day(config.get("sector_data_start_date"), "TWSE 類股資料開始日期")
        if not start <= sector_start <= parse_day(
            config.get("evaluation_start_date", config.get("start_date")),
            "評估開始日期",
        ):
            raise CliError(2, "sector_leadership_config_invalid", "TWSE 類股資料開始日必須位於 TX 暖身開始與評估開始之間")
        sector_leadership_rows, sector_leadership_evidence = load_twse_sector_total_return(
            sector_start,
            end,
            required_dates={
                parse_day(observation.get("date"), "資料日期")
                for observation in series
                if sector_start
                <= parse_day(observation.get("date"), "資料日期")
                <= parse_day(
                    config.get("evaluation_end_date", config.get("end_date")),
                    "評估結束日期",
                )
            },
        )
        data_evidence = [*data_evidence, *sector_leadership_evidence]
    data_hash = hashlib.sha256(
        "|".join(item["sha256"] for item in data_evidence).encode("utf-8")
    ).hexdigest()
    engine_source_paths = [Path(__file__).resolve()]
    if engine_id == "tx-intraday-mechanism-research":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "intraday_mechanisms.py").resolve()
        )
    elif engine_id == "tx-global-risk-night-response-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "global_risk_intraday.py").resolve()
        )
    elif engine_id == "tx-regime-transition-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "regime_transition_intraday.py").resolve()
        )
    elif engine_id == "tx-foreign-positioning-global-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "institutional_global_intraday.py").resolve()
        )
    elif engine_id == "tx-large-trader-open-interest-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "large_trader_intraday.py").resolve()
        )
    elif engine_id == "tx-market-open-interest-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "market_open_interest_intraday.py").resolve()
        )
    elif engine_id == "tx-market-wide-options-sentiment-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "txo_put_call_intraday.py").resolve()
        )
    elif engine_id == "tx-bull-pullback-recovery":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "bull_pullback_recovery.py").resolve()
        )
    elif engine_id == "tx-dealer-hedging-pressure-intraday":
        engine_source_paths.append(
            (
                ROOT
                / "tools"
                / "backtest"
                / "lib"
                / "dealer_hedging_pressure_intraday.py"
            ).resolve()
        )
    elif engine_id == "tx-taiwan-gap-rejection-breadth-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "gap_rejection_intraday.py").resolve()
        )
    elif engine_id == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
        engine_source_paths.append(
            (
                ROOT
                / "tools"
                / "backtest"
                / "lib"
                / "institutional_disagreement_intraday.py"
            ).resolve()
        )
    elif engine_id in {
        "tx-twse-market-breadth-intraday",
        "tx-taiwan-four-digit-breadth-intraday",
        "tx-taiwan-foreign-buy-breadth-intraday",
        "tx-taiwan-foreign-trust-agreement-breadth-intraday",
        "tx-taiwan-foreign-trust-agreement-close-value-intraday",
        "tx-taiwan-total-margin-countertrend-crowding-intraday",
        "tx-taiwan-down-turnover-capitulation-intraday",
        "tx-taiwan-top10-turnover-concentration-intraday",
        "tx-taiwan-day-trading-breadth-overheat-reversal-intraday",
        "tx-taiwan-sbl-short-pressure-intraday",
    }:
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "twse_breadth_intraday.py").resolve()
        )
    elif engine_id == "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "total_turnover_intraday.py").resolve()
        )
    elif engine_id == "tx-taiwan-market-cap-leadership-bull-continuation-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "market_cap_leadership_intraday.py").resolve()
        )
    elif engine_id == "tx-prior-day-range-contraction-sideway-reversal-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "range_contraction_intraday.py").resolve()
        )
    elif engine_id == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
        engine_source_paths.append(
            (ROOT / "tools" / "backtest" / "lib" / "sector_leadership_intraday.py").resolve()
        )
    engine_source_evidence = [
        {"type": "engine_source", "path": str(path), "sha256": file_hash(path)}
        for path in engine_source_paths
    ]
    engine_source_hash = (
        engine_source_evidence[0]["sha256"]
        if len(engine_source_evidence) == 1
        else hashlib.sha256(
            "|".join(item["sha256"] for item in engine_source_evidence).encode("utf-8")
        ).hexdigest()
    )
    input_fingerprint = {
        "engine_version": ENGINE_VERSION,
        "engine_source_sha256": engine_source_hash,
        "subject_sha256": strategy_hash,
        "config_sha256": config_hash,
        "data_sha256": data_hash,
        "regime_sha256": regime_hash,
        "product_spec_sha256": product_spec_hash,
    }
    run_id = "bt-" + hashlib.sha256(
        "|".join(
            [
                ENGINE_VERSION,
                engine_source_hash,
                strategy_hash,
                config_hash,
                data_hash,
                regime_hash or "no-regime",
                product_spec_hash or "no-product-spec",
            ]
        ).encode("utf-8")
        ).hexdigest()[:20]
    artifact_evidence = [
        {"type": subject_type, "path": str(strategy_path), "sha256": strategy_hash},
        {"type": "config", "path": str(config_path), "sha256": config_hash},
        *engine_source_evidence,
        *(
            [{"type": "regime_spec", "path": str(regime_path), "sha256": regime_hash}]
            if regime_path is not None
            else []
        ),
        *(
            [
                {
                    "type": "product_spec",
                    "path": str(product_spec_path),
                    "sha256": product_spec_hash,
                }
            ]
            if product_spec_path is not None
            else []
        ),
        *data_evidence,
    ]
    try:
        if engine_id == "tx-trend-following":
            result = run_trend(series, config, strategy, regime_spec)
        elif engine_id == "tx-bull-pullback-recovery":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Bull pullback recovery requires a versioned Regime")
            try:
                result = evaluate_bull_pullback_recovery(
                    series,
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except BullPullbackRecoveryError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-twse-market-breadth-intraday":
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    twse_breadth_rows or [],
                    config,
                    strategy,
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-four-digit-breadth-intraday":
            if regime_spec is None:
                raise CliError(
                    4,
                    "regime_spec_required",
                    "Mixed-market breadth requires a versioned Regime specification",
                )
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    four_digit_breadth_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-foreign-buy-breadth-intraday":
            if regime_spec is None:
                raise CliError(
                    4,
                    "regime_spec_required",
                    "Foreign breadth requires a versioned Regime specification",
                )
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    foreign_buy_breadth_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-foreign-trust-agreement-breadth-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Agreement breadth requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    agreement_breadth_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-foreign-trust-agreement-close-value-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Agreement close value requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    agreement_close_value_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-total-margin-countertrend-crowding-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Total-margin crowding requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    total_margin_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-down-turnover-capitulation-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Down-turnover capitulation requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    down_turnover_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-top10-turnover-concentration-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Turnover concentration requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    turnover_concentration_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-sbl-short-pressure-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "SBL short pressure requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    sbl_short_pressure_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-total-turnover-participation-bull-continuation-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Bull total-turnover requires a versioned Regime specification")
            try:
                result = evaluate_total_turnover_bull_intraday(
                    series,
                    total_turnover_rows or [],
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except TotalTurnoverIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-market-cap-leadership-bull-continuation-intraday":
            if regime_spec is None:
                raise CliError(
                    4,
                    "regime_spec_required",
                    "Bull market-cap leadership requires a versioned Regime specification",
                )
            try:
                result = evaluate_market_cap_leadership_bull_intraday(
                    series,
                    market_cap_leadership_run_rows or [],
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except MarketCapLeadershipIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-prior-day-range-contraction-sideway-reversal-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Sideway range contraction requires a versioned Regime specification")
            try:
                result = evaluate_range_contraction_sideway_reversal(
                    series,
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except RangeContractionIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-twse-sector-five-day-leadership-sideway-continuation-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "TWSE sector leadership requires a versioned Regime specification")
            try:
                result = evaluate_sector_five_day_leadership_intraday(
                    series,
                    sector_leadership_rows or [],
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except SectorLeadershipIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday":
            if regime_spec is None:
                raise CliError(
                    4,
                    "regime_spec_required",
                    "Institutional disagreement requires a versioned Regime specification",
                )
            try:
                result = evaluate_institutional_disagreement_intraday(
                    series,
                    disagreement_breadth_rows or [],
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except InstitutionalDisagreementIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Day-trading breadth requires a versioned Regime specification")
            try:
                result = evaluate_twse_breadth_intraday(
                    series,
                    day_trading_breadth_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except TwseBreadthIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-taiwan-gap-rejection-breadth-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Gap-rejection breadth requires a versioned Regime specification")
            try:
                result = evaluate_gap_rejection_intraday(
                    series,
                    gap_rejection_rows or [],
                    config,
                    strategy,
                    regime_tags=tag_regimes(series, regime_spec),
                )
            except GapRejectionIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-dealer-hedging-pressure-intraday":
            if regime_spec is None:
                raise CliError(4, "regime_spec_required", "Dealer hedging pressure requires a versioned Regime specification")
            try:
                result = evaluate_dealer_hedging_pressure_intraday(
                    series,
                    dealer_hedging_rows or [],
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except DealerHedgingPressureError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-sideway-mean-reversion":
            result = run_mean_reversion(series, config, strategy, regime_spec)
        elif engine_id == "tx-sideway-confirmed-reversion":
            result = run_confirmed_reversion(series, config, strategy, regime_spec)
        elif engine_id == "tx-high-volatility-breakout":
            result = run_high_volatility_breakout(series, config, strategy, regime_spec)
        elif engine_id == "tx-prior-day-minute-structure-intraday":
            result = run_minute_structure_intraday(
                minute_days or [],
                [str(item["date"]) for item in series],
                config,
                strategy,
            )
        elif engine_id == "tx-same-day-opening-intraday":
            result = run_same_day_opening_intraday(
                minute_days or [],
                [str(item["date"]) for item in series],
                series,
                config,
                strategy,
                regime_spec,
            )
        elif engine_id == "tx-intraday-mechanism-research":
            try:
                result = evaluate_intraday_hypothesis(
                    minute_days or [],
                    [str(item["date"]) for item in series],
                    series,
                    front_series(rows, "night"),
                    config,
                    strategy,
                )
            except IntradayMechanismError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-global-risk-night-response-intraday":
            try:
                result = evaluate_global_risk_intraday(
                    contract_series(rows, "day"),
                    front_series(rows, "night"),
                    official_us_rows or [],
                    config,
                    strategy,
                    minute_days=minute_days if regime_shock_flip else None,
                    regime_tags=(
                        tag_regimes(series, regime_spec)
                        if regime_shock_flip and regime_spec is not None
                        else None
                    ),
                )
            except GlobalRiskIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-regime-transition-intraday":
            try:
                result = evaluate_regime_transition_intraday(
                    series,
                    contract_series(rows, "day"),
                    tag_regimes(series, regime_spec),
                    config,
                    strategy,
                )
            except RegimeTransitionIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-foreign-positioning-global-intraday":
            try:
                result = evaluate_institutional_global_intraday(
                    contract_series(rows, "day"),
                    front_series(rows, "night"),
                    institutional_rows or [],
                    official_us_rows or [],
                    config,
                    strategy,
                    minute_days=minute_days or [],
                    regime_tags=(
                        tag_regimes(series, regime_spec)
                        if regime_spec is not None
                        else None
                    ),
                )
            except InstitutionalGlobalIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-large-trader-open-interest-intraday":
            try:
                result = evaluate_large_trader_intraday(
                    contract_series(rows, "day"),
                    front_series(rows, "night"),
                    large_trader_rows or [],
                    config,
                    strategy,
                )
            except LargeTraderIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-market-open-interest-intraday":
            try:
                result = evaluate_market_open_interest_intraday(
                    contract_series(rows, "day"),
                    front_series(rows, "night"),
                    config,
                    strategy,
                )
            except MarketOpenInterestIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        elif engine_id == "tx-market-wide-options-sentiment-intraday":
            try:
                result = evaluate_txo_put_call_intraday(
                    contract_series(rows, "day"),
                    txo_put_call_rows or [],
                    config,
                    strategy,
                )
            except TxoPutCallIntradayError as exc:
                raise CliError(2, exc.code, exc.message) from exc
        else:
            curve_series = term_structure_series(rows, config.get("session", "day"))
            if product_spec is not None:
                apply_contract_expiry_calendar(curve_series, product_spec)
            if engine_id == "tx-prior-day-carry-intraday":
                result = run_prior_day_carry_intraday(
                    curve_series,
                    series,
                    config,
                    strategy,
                    regime_spec,
                    product_spec,
                )
            elif engine_id == "tx-prior-day-session-feature-intraday":
                result = run_day_flat_feature_intraday(
                    curve_series,
                    series,
                    config,
                    strategy,
                    regime_spec,
                    product_spec,
                )
            elif engine_id == "tx-day-price-shock-cross-session-reversal":
                night_curve_series = term_structure_series(rows, "night")
                if product_spec is not None:
                    apply_contract_expiry_calendar(
                        night_curve_series,
                        product_spec,
                    )
                result = run_price_shock_cross_session_reversal(
                    curve_series,
                    series,
                    night_curve_series,
                    config,
                    strategy,
                    regime_spec,
                    product_spec,
                )
            elif engine_id in (
                "tx-prior-day-price-shock-intraday-reversal",
                "tx-day-price-shock-night-reversal",
            ):
                execution_session = (
                    "night"
                    if engine_id == "tx-day-price-shock-night-reversal"
                    else "day"
                )
                execution_curve_series = (
                    term_structure_series(rows, "night")
                    if execution_session == "night"
                    else None
                )
                if execution_curve_series is not None and product_spec is not None:
                    apply_contract_expiry_calendar(
                        execution_curve_series,
                        product_spec,
                    )
                result = run_price_shock_intraday_reversal(
                    curve_series,
                    series,
                    config,
                    strategy,
                    regime_spec,
                    product_spec,
                    execution_curve_series=execution_curve_series,
                    execution_session=execution_session,
                )
            else:
                result = run_term_structure_carry(
                    curve_series,
                    series,
                    config,
                    strategy,
                    regime_spec,
                    product_spec,
                )
    except CliError as exc:
        if exc.error_code not in STRATEGY_INTEGRITY_FAILURE_CODES:
            raise
        failed_artifact = {
            "schema_version": "1",
            "run_id": run_id,
            "created_at": now(),
            "engine_version": ENGINE_VERSION,
            "execution_status": "failed",
            "strategy_id": subject_id,
            "strategy_version": subject_version,
            "subject_type": subject_type,
            "engine_id": engine_id,
            "strategy_stage": strategy.get("stage"),
            "data_product": args.data.upper(),
            "data_method": (
                "prior_complete_day_curve_signal_next_day_open_to_close_explicit_near_contract"
                if engine_id == "tx-prior-day-carry-intraday"
                else "prior_complete_day_feature_next_day_open_to_close_explicit_near_contract"
                if engine_id == "tx-prior-day-session-feature-intraday"
                else "prior_complete_txfr1_minutes_next_day_open_to_close_continuous_contract"
                if engine_id == "tx-prior-day-minute-structure-intraday"
                else "same_day_completed_opening_window_next_bar_entry_txfr1_continuous_contract"
                if engine_id == "tx-same-day-opening-intraday"
                else "completed_intraday_signal_next_bar_entry_with_prior_day_and_night_context"
                if engine_id == "tx-intraday-mechanism-research"
                else "completed_us_close_and_matching_tx_night_context_next_tx_day_open_to_close"
                if engine_id == "tx-global-risk-night-response-intraday"
                else "three_prior_completed_daily_regimes_next_tx_day_open_to_close_explicit_near_contract"
                if engine_id == "tx-regime-transition-intraday"
                else "prior_foreign_tx_txo_positioning_completed_0846_open_guard_close_entry_bounded_intraday"
                if engine_id == "tx-foreign-positioning-global-intraday"
                else "prior_taifex_tx_txo_large_trader_open_interest_with_optional_completed_night_context_next_tx_day_bounded_intraday"
                if engine_id == "tx-large-trader-open-interest-intraday"
                else "prior_completed_tx_day_price_and_same_contract_market_open_interest_with_optional_completed_night_context_next_tx_day_bounded_intraday"
                if engine_id == "tx-market-open-interest-intraday"
                else "prior_official_market_wide_txo_put_call_totals_next_tx_day_open_to_close_exploratory_unknown_publication"
                if engine_id == "tx-market-wide-options-sentiment-intraday"
                else "prior_official_twse_stock_breadth_next_tx_day_open_to_close"
                if engine_id == "tx-twse-market-breadth-intraday"
                else "prior_finmind_mixed_four_digit_breadth_and_completed_regime_next_tx_day_open_to_close"
                if engine_id == "tx-taiwan-four-digit-breadth-intraday"
                else "prior_finmind_foreign_buy_breadth_and_completed_regime_next_tx_day_open_to_close"
                if engine_id == "tx-taiwan-foreign-buy-breadth-intraday"
                else "prior_finmind_foreign_trust_agreement_breadth_and_completed_regime_next_tx_day_open_to_close"
                if engine_id == "tx-taiwan-foreign-trust-agreement-breadth-intraday"
                else "prior_finmind_foreign_trust_agreement_close_value_and_completed_regime_next_tx_day_open_to_close"
                if engine_id == "tx-taiwan-foreign-trust-agreement-close-value-intraday"
                else "prior_finmind_cash_equity_down_turnover_and_completed_bear_regime_next_tx_day_open_to_close_long"
                if engine_id == "tx-taiwan-down-turnover-capitulation-intraday"
                else "prior_finmind_top10_turnover_concentration_and_completed_bull_or_bear_regime_next_tx_day_open_to_close_continuation"
                if engine_id == "tx-taiwan-top10-turnover-concentration-intraday"
                else "prior_finmind_total_turnover_and_prior_completed_bull_regime_next_tx_day_open_to_close_long"
                if engine_id == "tx-taiwan-total-turnover-participation-bull-continuation-intraday"
                else "prior_finmind_market_cap_leadership_and_prior_completed_bull_regime_next_tx_day_open_to_close_long"
                if engine_id == "tx-taiwan-market-cap-leadership-bull-continuation-intraday"
                else "prior_finmind_day_trading_participation_breadth_and_completed_bull_or_bear_regime_next_tx_day_open_to_close_reversal"
                if engine_id == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday"
                else "prior_finmind_sbl_short_pressure_and_completed_bear_high_regime_next_tx_day_open_to_close_short"
                if engine_id == "tx-taiwan-sbl-short-pressure-intraday"
                else "prior_finmind_dealer_tx_txo_opposite_hedging_flows_and_completed_bull_or_bear_regime_next_tx_day_open_to_close"
                if engine_id == "tx-dealer-hedging-pressure-intraday"
                else "prior_finmind_total_margin_growth_and_completed_bear_regime_next_tx_day_open_to_close_short"
                if engine_id == "tx-taiwan-total-margin-countertrend-crowding-intraday"
                else "prior_complete_day_price_shock_next_day_open_to_close_explicit_near_contract"
                if engine_id == "tx-prior-day-price-shock-intraday-reversal"
                else "complete_day_price_shock_same_trading_date_night_open_to_close_explicit_near_contract"
                if engine_id == "tx-day-price-shock-night-reversal"
                else "complete_day_price_shock_same_night_through_next_day_explicit_near_contract"
                if engine_id == "tx-day-price-shock-cross-session-reversal"
                else
                (
                    "day_session_adjacent_month_curve_signal_explicit_near_contract_settlement"
                    if engine_id == "tx-directional-carry"
                    else "day_session_adjacent_month_calendar_spread_settlement"
                )
                if engine_id
                in ("tx-term-structure-carry", "tx-directional-carry")
                else "day_session_daily_max_volume_outright_contract"
            ),
            "regime_method": (
                "versioned_historical_trailing_only"
                if regime_spec is not None
                else "legacy_always_on"
            ),
            "regime_spec_id": (
                regime_spec.get("regime_spec_id") if regime_spec is not None else None
            ),
            "regime_spec_version": (
                str(regime_spec.get("version")) if regime_spec is not None else None
            ),
            "product_spec_id": (
                product_spec.get("product_spec_id")
                if product_spec is not None
                else None
            ),
            "product_spec_version": (
                str(product_spec.get("version"))
                if product_spec is not None
                else None
            ),
            "product_spec_sha256": product_spec_hash,
            "config": json_safe(config),
            "input_fingerprint": input_fingerprint,
            "result": None,
            "integrity_failure": {
                "code": exc.error_code,
                "message": exc.message,
                "details": json_safe(exc.details),
            },
            "evidence": artifact_evidence,
            "lifecycle_effect": "none",
            "signal_effect": "none",
            "paper_effect": "none",
            "risk_effect": "none",
            "broker_effect": "none",
            "live_effect": "none",
        }
        RUN_ROOT.mkdir(parents=True, exist_ok=True)
        failed_path = RUN_ROOT / f"{run_id}.json"
        if failed_path.exists():
            existing = json.loads(failed_path.read_text(encoding="utf-8"))
            failed_artifact["created_at"] = existing.get("created_at")
            if {
                key: value
                for key, value in existing.items()
                if key != "created_at"
            } != {
                key: value
                for key, value in failed_artifact.items()
                if key != "created_at"
            }:
                raise CliError(7, "run_conflict", "既有 Backtest Run 不可覆寫")
        else:
            failed_path.write_text(
                json.dumps(
                    failed_artifact,
                    ensure_ascii=False,
                    indent=2,
                    sort_keys=True,
                )
                + "\n",
                encoding="utf-8",
            )
        return (
            output(
                "run",
                status="failed",
                data={
                    "run_id": run_id,
                    "artifact": str(failed_path),
                    "sha256": file_hash(failed_path),
                    "execution_status": "failed",
                    "integrity_failure": failed_artifact["integrity_failure"],
                    "metrics": None,
                    "strategy_stage_unchanged": True,
                    "formal_strategy_state_unchanged": True,
                },
                evidence=artifact_evidence,
                error=failed_artifact["integrity_failure"],
            ),
            exc.exit_code,
        )
    artifact = {
        "schema_version": "1",
        "run_id": run_id,
        "created_at": now(),
        "engine_version": ENGINE_VERSION,
        "execution_status": "completed",
        "strategy_id": subject_id,
        "strategy_version": subject_version,
        "subject_type": subject_type,
        "engine_id": engine_id,
        "strategy_stage": strategy.get("stage"),
        "data_product": args.data.upper(),
        "data_method": (
            "prior_complete_day_curve_signal_next_day_open_to_close_explicit_near_contract"
            if engine_id == "tx-prior-day-carry-intraday"
            else "prior_complete_day_feature_next_day_open_to_close_explicit_near_contract"
            if engine_id == "tx-prior-day-session-feature-intraday"
            else "prior_complete_txfr1_minutes_next_day_open_to_close_continuous_contract"
            if engine_id == "tx-prior-day-minute-structure-intraday"
            else "same_day_completed_opening_window_next_bar_entry_txfr1_continuous_contract"
            if engine_id == "tx-same-day-opening-intraday"
            else "completed_intraday_signal_next_bar_entry_with_prior_day_and_night_context"
            if engine_id == "tx-intraday-mechanism-research"
            else "completed_us_close_and_matching_tx_night_context_next_tx_day_open_to_close"
            if engine_id == "tx-global-risk-night-response-intraday"
            else "three_prior_completed_daily_regimes_next_tx_day_open_to_close_explicit_near_contract"
            if engine_id == "tx-regime-transition-intraday"
            else "prior_foreign_tx_txo_positioning_completed_0846_open_guard_close_entry_bounded_intraday"
            if engine_id == "tx-foreign-positioning-global-intraday"
            else "prior_taifex_tx_txo_large_trader_open_interest_with_optional_completed_night_context_next_tx_day_bounded_intraday"
            if engine_id == "tx-large-trader-open-interest-intraday"
            else "prior_completed_tx_day_price_and_same_contract_market_open_interest_with_optional_completed_night_context_next_tx_day_bounded_intraday"
            if engine_id == "tx-market-open-interest-intraday"
            else "prior_official_market_wide_txo_put_call_totals_next_tx_day_open_to_close_exploratory_unknown_publication"
            if engine_id == "tx-market-wide-options-sentiment-intraday"
            else "prior_official_twse_stock_breadth_next_tx_day_open_to_close"
            if engine_id == "tx-twse-market-breadth-intraday"
            else "prior_finmind_mixed_four_digit_breadth_and_completed_regime_next_tx_day_open_to_close"
            if engine_id == "tx-taiwan-four-digit-breadth-intraday"
            else "prior_finmind_foreign_buy_breadth_and_completed_regime_next_tx_day_open_to_close"
            if engine_id == "tx-taiwan-foreign-buy-breadth-intraday"
            else "prior_finmind_foreign_trust_agreement_breadth_and_completed_regime_next_tx_day_open_to_close"
            if engine_id == "tx-taiwan-foreign-trust-agreement-breadth-intraday"
            else "prior_finmind_foreign_trust_agreement_close_value_and_completed_regime_next_tx_day_open_to_close"
            if engine_id == "tx-taiwan-foreign-trust-agreement-close-value-intraday"
            else "prior_finmind_foreign_trust_disagreement_and_prior_completed_sideway_regime_next_tx_day_open_to_close_reversal"
            if engine_id == "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday"
            else "prior_finmind_cash_equity_down_turnover_and_completed_bear_regime_next_tx_day_open_to_close_long"
            if engine_id == "tx-taiwan-down-turnover-capitulation-intraday"
            else "prior_finmind_top10_turnover_concentration_and_completed_bull_or_bear_regime_next_tx_day_open_to_close_continuation"
            if engine_id == "tx-taiwan-top10-turnover-concentration-intraday"
            else "prior_finmind_total_turnover_and_prior_completed_bull_regime_next_tx_day_open_to_close_long"
            if engine_id == "tx-taiwan-total-turnover-participation-bull-continuation-intraday"
            else "prior_finmind_market_cap_leadership_and_prior_completed_bull_regime_next_tx_day_open_to_close_long"
            if engine_id == "tx-taiwan-market-cap-leadership-bull-continuation-intraday"
            else "prior_finmind_day_trading_participation_breadth_and_completed_bull_or_bear_regime_next_tx_day_open_to_close_reversal"
            if engine_id == "tx-taiwan-day-trading-breadth-overheat-reversal-intraday"
            else "prior_finmind_sbl_short_pressure_and_completed_bear_high_regime_next_tx_day_open_to_close_short"
            if engine_id == "tx-taiwan-sbl-short-pressure-intraday"
            else "prior_finmind_dealer_tx_txo_opposite_hedging_flows_and_completed_bull_or_bear_regime_next_tx_day_open_to_close"
            if engine_id == "tx-dealer-hedging-pressure-intraday"
            else "prior_finmind_total_margin_growth_and_completed_bear_regime_next_tx_day_open_to_close_short"
            if engine_id == "tx-taiwan-total-margin-countertrend-crowding-intraday"
            else "prior_complete_day_price_shock_next_day_open_to_close_explicit_near_contract"
            if engine_id == "tx-prior-day-price-shock-intraday-reversal"
            else "complete_day_price_shock_same_trading_date_night_open_to_close_explicit_near_contract"
            if engine_id == "tx-day-price-shock-night-reversal"
            else "complete_day_price_shock_same_night_through_next_day_explicit_near_contract"
            if engine_id == "tx-day-price-shock-cross-session-reversal"
            else
            (
                "day_session_adjacent_month_curve_signal_explicit_near_contract_settlement"
                if engine_id == "tx-directional-carry"
                else "day_session_adjacent_month_calendar_spread_settlement"
            )
            if engine_id in ("tx-term-structure-carry", "tx-directional-carry")
            else "day_session_daily_max_volume_outright_contract"
        ),
        "regime_method": (
            "versioned_historical_trailing_only"
            if regime_spec is not None
            else "legacy_always_on"
        ),
        "product_spec_id": (
            product_spec.get("product_spec_id")
            if product_spec is not None
            else None
        ),
        "product_spec_version": (
            str(product_spec.get("version"))
            if product_spec is not None
            else None
        ),
        "product_spec_sha256": product_spec_hash,
        "config": json_safe(config),
        "input_fingerprint": input_fingerprint,
        "result": result,
        "evidence": artifact_evidence,
        "lifecycle_effect": "none",
        "signal_effect": "none",
        "paper_effect": "none",
        "risk_effect": "none",
        "broker_effect": "none",
        "live_effect": "none",
    }
    RUN_ROOT.mkdir(parents=True, exist_ok=True)
    path = RUN_ROOT / f"{run_id}.json"
    if path.exists():
        existing = json.loads(path.read_text(encoding="utf-8"))
        artifact["created_at"] = existing.get("created_at")
        if {k: v for k, v in existing.items() if k != "created_at"} != {
            k: v for k, v in artifact.items() if k != "created_at"
        }:
            raise CliError(7, "run_conflict", "既有 Backtest Run 不可覆寫")
    else:
        path.write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
    return output(
        "run",
        data={
            "run_id": run_id,
            "artifact": str(path),
            "sha256": file_hash(path),
            "metrics": result["metrics"],
            "warnings": result["warnings"],
            "strategy_stage_unchanged": True,
            "formal_strategy_state_unchanged": True,
        },
        evidence=artifact["evidence"],
        warnings=result["warnings"],
    ), 0


def load_run(run_id: str):
    path = RUN_ROOT / f"{run_id}.json"
    if not path.is_file():
        raise CliError(2, "run_not_found", "找不到 Backtest Run")
    return json.loads(path.read_text(encoding="utf-8")), path


def command_result(args: argparse.Namespace):
    value, path = load_run(args.run)
    return output(
        "result",
        data=value,
        evidence=[{"type": "backtest_run", "path": str(path), "sha256": file_hash(path)}],
    ), 0


def command_export(args: argparse.Namespace):
    if not re.fullmatch(r"bt-[a-f0-9]{20}", args.run):
        raise CliError(2, "artifact_id_invalid", "Backtest Run ID 格式無效")
    source = RUN_ROOT / f"{args.run}.json"
    if not source.is_file():
        raise CliError(2, "run_not_found", "找不到 Backtest Run")
    try:
        data, document = export_json_chunk(
            source=source,
            allowed_root=RUN_ROOT,
            artifact_id=args.run,
            identity_field="run_id",
            chunk_index=args.chunk,
        )
    except QualificationExportError as exc:
        raise CliError(2, exc.code, exc.message) from exc
    if document.get("execution_status") != "completed":
        raise CliError(4, "run_not_qualifiable", "只能匯出已完成的 Qualification Backtest Run")
    return output(
        "export",
        data=data,
        evidence=[
            {
                "type": "backtest_run",
                "artifact_id": args.run,
                "sha256": data["sha256"],
            }
        ],
        warnings=["匯出內容只供 Qualification 驗證，不改變策略、Paper 或 Live 狀態"],
    ), 0


def command_compare(args: argparse.Namespace):
    ids = [value.strip() for value in args.runs.split(",") if value.strip()]
    if len(ids) < 2:
        raise CliError(2, "runs_invalid", "compare 至少需要兩個 Run")
    rows = []
    evidence = []
    for run_id in ids:
        value, path = load_run(run_id)
        rows.append({"run_id": run_id, **value["result"]["metrics"]})
        evidence.append({"type": "backtest_run", "path": str(path), "sha256": file_hash(path)})
    return output("compare", data={"runs": rows}, evidence=evidence), 0


def find_run_for_config(
    config_value: str,
    strategy_id: str,
    strategy_version: str,
) -> tuple[dict[str, Any], Path]:
    config_path = (ROOT / config_value).resolve()
    digest = file_hash(config_path)
    for path in RUN_ROOT.glob("bt-*.json"):
        value = json.loads(path.read_text(encoding="utf-8"))
        if (
            value.get("strategy_id") == strategy_id
            and value.get("strategy_version") == strategy_version
            and any(
            item.get("type") == "config" and item.get("sha256") == digest
            for item in value.get("evidence", [])
            )
        ):
            return value, path
    raise CliError(4, "validation_evidence_missing", f"缺少驗證 Run：{config_value}")


def evaluate_validation_v1(
    evidence_runs: dict[str, list[dict[str, Any]]],
    plan: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    core = plan["core_thresholds"]
    proof = plan["evidence_thresholds"]
    checks = []
    for run in evidence_runs["walk_forward"]:
        metrics = run["result"]["metrics"]
        checks.extend(
            [
                {"rule": "positive_return", "run_id": run["run_id"], "passed": metrics["total_return_price_normalized"] > core["minimum_total_return"]},
                {"rule": "minimum_sharpe", "run_id": run["run_id"], "passed": metrics["sharpe_zero_rate"] is not None and metrics["sharpe_zero_rate"] >= core["minimum_sharpe"]},
                {"rule": "maximum_drawdown", "run_id": run["run_id"], "passed": metrics["max_drawdown"] >= core["maximum_drawdown"]},
                {"rule": "minimum_signal_changes", "run_id": run["run_id"], "passed": metrics["signal_changes"] >= proof["minimum_signal_changes_per_window"]},
            ]
        )
        regime_thresholds = plan.get("regime_thresholds")
        if regime_thresholds:
            checks.extend(
                [
                    {
                        "rule": "forbidden_regime_zero_exposure",
                        "run_id": run["run_id"],
                        "actual": metrics.get("forbidden_regime_exposure_ratio"),
                        "limit": regime_thresholds["maximum_forbidden_regime_exposure_ratio"],
                        "passed": metrics.get("forbidden_regime_exposure_ratio") is not None
                        and metrics["forbidden_regime_exposure_ratio"]
                        <= regime_thresholds["maximum_forbidden_regime_exposure_ratio"],
                    },
                    {
                        "rule": "uncertain_regime_zero_exposure",
                        "run_id": run["run_id"],
                        "actual": metrics.get("uncertain_regime_exposure_ratio"),
                        "limit": regime_thresholds["maximum_uncertain_regime_exposure_ratio"],
                        "passed": metrics.get("uncertain_regime_exposure_ratio") is not None
                        and metrics["uncertain_regime_exposure_ratio"]
                        <= regime_thresholds["maximum_uncertain_regime_exposure_ratio"],
                    },
                    {
                        "rule": "minimum_applicable_regime_observations",
                        "run_id": run["run_id"],
                        "actual": metrics.get("applicable_regime_observations"),
                        "limit": regime_thresholds["minimum_applicable_regime_observations"],
                        "passed": metrics.get("applicable_regime_observations") is not None
                        and metrics["applicable_regime_observations"]
                        >= regime_thresholds["minimum_applicable_regime_observations"],
                    },
                ]
            )
    positive_variants = sum(
        run["result"]["metrics"]["total_return_price_normalized"] > 0
        for run in evidence_runs["parameter_stability"]
    )
    checks.append(
        {
            "rule": "parameter_stability",
            "actual": positive_variants,
            "limit": proof["minimum_positive_parameter_variants"],
            "passed": positive_variants >= proof["minimum_positive_parameter_variants"],
        }
    )
    highest_cost = max(
        evidence_runs["cost_stress"],
        key=lambda run: float(run["config"]["cost_points_per_side"]),
    )
    checks.append(
        {
            "rule": "highest_cost_positive",
            "run_id": highest_cost["run_id"],
            "passed": highest_cost["result"]["metrics"]["total_return_price_normalized"] > 0,
        }
    )
    core_failed = any(
        not item["passed"]
        for item in checks
        if item["rule"] in ("positive_return", "minimum_sharpe", "maximum_drawdown")
    )
    evidence_failed = any(not item["passed"] for item in checks)
    decision = "rejected" if core_failed else ("needs_revision" if evidence_failed else "validated_candidate")
    return checks, decision


def maximum_consecutive_negative_window(runs: list[dict[str, Any]]) -> int:
    maximum = 0
    current = 0
    for run in runs:
        value = run["result"]["metrics"]["total_return_price_normalized"]
        current = current + 1 if value <= 0 else 0
        maximum = max(maximum, current)
    return maximum


def find_cost_run(
    runs: list[dict[str, Any]],
    target_cost: float,
) -> dict[str, Any]:
    for run in runs:
        if math.isclose(
            float(run["config"]["cost_points_per_side"]),
            target_cost,
            rel_tol=0,
            abs_tol=1e-9,
        ):
            return run
    raise CliError(4, "validation_evidence_missing", f"缺少成本 {target_cost:g} 點的驗證 Run")


def evaluate_validation_v2(
    baseline: dict[str, Any],
    evidence_runs: dict[str, list[dict[str, Any]]],
    plan: dict[str, Any],
) -> tuple[list[dict[str, Any]], str]:
    required_groups = ("walk_forward", "parameter_stability", "cost_stress")
    if any(not evidence_runs.get(group) for group in required_groups):
        raise CliError(4, "validation_evidence_missing", "Validation Policy 2.0 證據群組不完整")
    policy = plan.get("validation_policy", {})
    role = policy.get("strategy_role")
    if role == "hedge":
        raise CliError(3, "portfolio_validation_unavailable", "Hedge 策略需要 Portfolio 邊際風險驗證")
    if role not in ("return_seeking", "regime_specialist"):
        raise CliError(2, "strategy_role_invalid", "Validation Policy 2.0 的策略角色無效")

    aggregate = plan["aggregate_thresholds"]
    walk_thresholds = plan["walk_forward_thresholds"]
    parameter_thresholds = plan["parameter_stability_thresholds"]
    cost_thresholds = plan["cost_resilience_thresholds"]
    regime_thresholds = plan["regime_thresholds"]
    baseline_metrics = baseline["result"]["metrics"]
    walk_runs = evidence_runs["walk_forward"]
    checks: list[dict[str, Any]] = [
        {
            "rule": "aggregate_positive_return",
            "gate": "aggregate_edge",
            "failure_effect": "rejected",
            "actual": baseline_metrics.get("total_return_price_normalized"),
            "limit": aggregate["minimum_total_return"],
            "passed": baseline_metrics.get("total_return_price_normalized") is not None
            and baseline_metrics["total_return_price_normalized"]
            > aggregate["minimum_total_return"],
        },
        {
            "rule": "aggregate_minimum_sharpe",
            "gate": "aggregate_edge",
            "failure_effect": "rejected",
            "actual": baseline_metrics.get("sharpe_zero_rate"),
            "limit": aggregate["minimum_sharpe"],
            "passed": baseline_metrics.get("sharpe_zero_rate") is not None
            and baseline_metrics["sharpe_zero_rate"] >= aggregate["minimum_sharpe"],
        },
        {
            "rule": "aggregate_maximum_drawdown",
            "gate": "aggregate_edge",
            "failure_effect": "rejected",
            "actual": baseline_metrics.get("max_drawdown"),
            "limit": aggregate["maximum_drawdown"],
            "passed": baseline_metrics.get("max_drawdown") is not None
            and baseline_metrics["max_drawdown"] >= aggregate["maximum_drawdown"],
        },
    ]
    for metric_name in plan.get("required_metrics", []):
        checks.append(
            {
                "rule": f"required_metric_{metric_name}",
                "gate": "evidence_completeness",
                "failure_effect": "rejected",
                "actual": baseline_metrics.get(metric_name),
                "limit": "not_null",
                "passed": baseline_metrics.get(metric_name) is not None,
            }
        )
    expiry_thresholds = plan.get("expiry_safety_thresholds")
    if expiry_thresholds is not None:
        expiry_runs = [baseline, *walk_runs]
        for run in expiry_runs:
            metrics = run["result"]["metrics"]
            checks.append(
                {
                    "rule": "expiry_unsafe_zero_exposure",
                    "gate": "integrity",
                    "failure_effect": "rejected",
                    "run_id": run["run_id"],
                    "actual": metrics.get("expiry_unsafe_exposure_observations"),
                    "limit": expiry_thresholds[
                        "maximum_expiry_unsafe_exposure_observations"
                    ],
                    "passed": metrics.get(
                        "expiry_unsafe_exposure_observations"
                    )
                    is not None
                    and metrics["expiry_unsafe_exposure_observations"]
                    <= expiry_thresholds[
                        "maximum_expiry_unsafe_exposure_observations"
                    ],
                }
            )

    activity_metric = walk_thresholds["activity_metric"]
    for run in walk_runs:
        metrics = run["result"]["metrics"]
        checks.extend(
            [
                {
                    "rule": "forbidden_regime_zero_exposure",
                    "gate": "integrity",
                    "failure_effect": "rejected",
                    "run_id": run["run_id"],
                    "actual": metrics.get("forbidden_regime_exposure_ratio"),
                    "limit": regime_thresholds["maximum_forbidden_regime_exposure_ratio"],
                    "passed": metrics.get("forbidden_regime_exposure_ratio") is not None
                    and metrics["forbidden_regime_exposure_ratio"]
                    <= regime_thresholds["maximum_forbidden_regime_exposure_ratio"],
                },
                {
                    "rule": "uncertain_regime_zero_exposure",
                    "gate": "integrity",
                    "failure_effect": "rejected",
                    "run_id": run["run_id"],
                    "actual": metrics.get("uncertain_regime_exposure_ratio"),
                    "limit": regime_thresholds["maximum_uncertain_regime_exposure_ratio"],
                    "passed": metrics.get("uncertain_regime_exposure_ratio") is not None
                    and metrics["uncertain_regime_exposure_ratio"]
                    <= regime_thresholds["maximum_uncertain_regime_exposure_ratio"],
                },
                {
                    "rule": "minimum_applicable_regime_observations",
                    "gate": "walk_forward",
                    "failure_effect": "needs_revision",
                    "run_id": run["run_id"],
                    "actual": metrics.get("applicable_regime_observations"),
                    "limit": regime_thresholds["minimum_applicable_regime_observations"],
                    "passed": metrics.get("applicable_regime_observations") is not None
                    and metrics["applicable_regime_observations"]
                    >= regime_thresholds["minimum_applicable_regime_observations"],
                },
                {
                    "rule": "minimum_window_activity",
                    "gate": "walk_forward",
                    "failure_effect": "needs_revision",
                    "run_id": run["run_id"],
                    "metric": activity_metric,
                    "actual": metrics.get(activity_metric),
                    "limit": walk_thresholds["minimum_activity_per_window"],
                    "passed": metrics.get(activity_metric) is not None
                    and metrics[activity_metric] >= walk_thresholds["minimum_activity_per_window"],
                },
            ]
        )

    positive_windows = sum(
        run["result"]["metrics"]["total_return_price_normalized"] > 0
        for run in walk_runs
    )
    total_walk_activity = sum(
        run["result"]["metrics"].get(activity_metric, 0) for run in walk_runs
    )
    positive_window_ratio = positive_windows / len(walk_runs)
    consecutive_negative = maximum_consecutive_negative_window(walk_runs)
    worst_window_drawdown = min(
        run["result"]["metrics"]["max_drawdown"] for run in walk_runs
    )
    checks.extend(
        [
            *(
                [
                    {
                        "rule": "minimum_total_walk_forward_activity",
                        "gate": "walk_forward",
                        "failure_effect": "needs_revision",
                        "metric": activity_metric,
                        "actual": total_walk_activity,
                        "limit": walk_thresholds[
                            "minimum_total_activity_across_windows"
                        ],
                        "passed": total_walk_activity
                        >= walk_thresholds[
                            "minimum_total_activity_across_windows"
                        ],
                    }
                ]
                if "minimum_total_activity_across_windows" in walk_thresholds
                else []
            ),
            {
                "rule": "minimum_positive_window_ratio",
                "gate": "walk_forward",
                "failure_effect": "needs_revision",
                "actual": positive_window_ratio,
                "limit": walk_thresholds["minimum_positive_window_ratio"],
                "passed": positive_window_ratio
                >= walk_thresholds["minimum_positive_window_ratio"],
            },
            {
                "rule": "maximum_consecutive_negative_windows",
                "gate": "walk_forward",
                "failure_effect": "needs_revision",
                "actual": consecutive_negative,
                "limit": walk_thresholds["maximum_consecutive_negative_windows"],
                "passed": consecutive_negative
                <= walk_thresholds["maximum_consecutive_negative_windows"],
            },
            {
                "rule": "maximum_window_drawdown",
                "gate": "walk_forward",
                "failure_effect": "needs_revision",
                "actual": worst_window_drawdown,
                "limit": walk_thresholds["maximum_window_drawdown"],
                "passed": worst_window_drawdown
                >= walk_thresholds["maximum_window_drawdown"],
            },
        ]
    )

    parameter_runs = evidence_runs["parameter_stability"]
    positive_variants = sum(
        run["result"]["metrics"]["total_return_price_normalized"] > 0
        for run in parameter_runs
    )
    positive_variant_ratio = positive_variants / len(parameter_runs)
    checks.append(
        {
            "rule": "minimum_positive_parameter_variant_ratio",
            "gate": "parameter_stability",
            "failure_effect": "needs_revision",
            "actual": positive_variant_ratio,
            "limit": parameter_thresholds["minimum_positive_variant_ratio"],
            "passed": positive_variant_ratio
            >= parameter_thresholds["minimum_positive_variant_ratio"],
        }
    )

    cost_runs = evidence_runs["cost_stress"]
    realistic_cost = float(cost_thresholds["realistic_cost_points_per_side"])
    realistic_run = find_cost_run(cost_runs, realistic_cost)
    realistic_positive = (
        realistic_run["result"]["metrics"]["total_return_price_normalized"] > 0
    )
    checks.append(
        {
            "rule": "realistic_cost_positive",
            "gate": "cost_resilience",
            "failure_effect": "needs_revision",
            "run_id": realistic_run["run_id"],
            "actual": realistic_run["result"]["metrics"]["total_return_price_normalized"],
            "limit": 0,
            "passed": (
                realistic_positive
                if cost_thresholds["realistic_cost_must_remain_positive"]
                else True
            ),
        }
    )
    extreme_cost = float(cost_thresholds["extreme_stress_cost_points_per_side"])
    extreme_run = find_cost_run(cost_runs, extreme_cost)
    extreme_positive = extreme_run["result"]["metrics"]["total_return_price_normalized"] > 0
    checks.append(
        {
            "rule": "extreme_stress_cost_positive",
            "gate": "cost_resilience",
            "failure_effect": (
                "needs_revision"
                if cost_thresholds["extreme_stress_is_hard_gate"]
                else "informational"
            ),
            "run_id": extreme_run["run_id"],
            "actual": extreme_run["result"]["metrics"]["total_return_price_normalized"],
            "limit": 0,
            "passed": extreme_positive,
        }
    )

    direction = plan.get("direction_evidence", {})
    if direction.get("both_long_and_short_must_have_trades"):
        for metric_name in ("long_round_trips", "short_round_trips"):
            if f"minimum_{metric_name}" in direction:
                continue
            checks.append(
                {
                    "rule": f"minimum_{metric_name}",
                    "gate": "walk_forward",
                    "failure_effect": "needs_revision",
                    "actual": baseline_metrics.get(metric_name),
                    "limit": 1,
                    "passed": baseline_metrics.get(metric_name) is not None
                    and baseline_metrics[metric_name] >= 1,
                }
            )
    for metric_name in ("long_round_trips", "short_round_trips"):
        threshold_name = f"minimum_{metric_name}"
        if threshold_name in direction:
            checks.append(
                {
                    "rule": threshold_name,
                    "gate": "walk_forward",
                    "failure_effect": "needs_revision",
                    "actual": baseline_metrics.get(metric_name),
                    "limit": direction[threshold_name],
                    "passed": baseline_metrics.get(metric_name) is not None
                    and baseline_metrics[metric_name] >= direction[threshold_name],
                }
            )

    rejected = any(
        not item["passed"] and item["failure_effect"] == "rejected"
        for item in checks
    )
    revision = any(
        not item["passed"] and item["failure_effect"] == "needs_revision"
        for item in checks
    )
    decision = "rejected" if rejected else ("needs_revision" if revision else "validated_candidate")
    return checks, decision


def command_validate(args: argparse.Namespace):
    baseline, baseline_path = load_run(args.run)
    plan, plan_path, plan_hash = load_yaml(args.plan, "Validation Plan")
    if (
        plan.get("strategy_id") != baseline.get("strategy_id")
        or str(plan.get("strategy_version")) != str(baseline.get("strategy_version"))
    ):
        raise CliError(4, "validation_plan_mismatch", "Validation Plan 與基準 Run 的策略版本不一致")
    if plan.get("product_spec_id") is not None and (
        plan.get("product_spec_id") != baseline.get("product_spec_id")
        or str(plan.get("product_spec_version"))
        != str(baseline.get("product_spec_version"))
        or not baseline.get("product_spec_sha256")
    ):
        raise CliError(
            4,
            "validation_plan_mismatch",
            "Validation Plan 與基準 Run 的 Product Specification 不一致",
        )
    policy = plan.get("validation_policy")
    if policy is None:
        policy_record = {
            "id": "legacy-validation-policy",
            "version": "1",
            "strategy_role": "legacy",
        }
    elif (
        policy.get("id") == "strategy-validation-policy"
        and str(policy.get("version")) == "2.0.0"
    ):
        policy_record = policy
    else:
        raise CliError(2, "validation_policy_unsupported", "不支援此 Validation Policy")

    if baseline.get("execution_status") == "failed":
        failure = baseline.get("integrity_failure")
        if not isinstance(failure, dict) or failure.get("code") not in (
            STRATEGY_INTEGRITY_FAILURE_CODES
        ):
            raise CliError(4, "failed_run_invalid", "Failed Run 缺少可驗證的完整性失敗")
        if plan.get("regime_spec_id") is not None and (
            plan.get("regime_spec_id") != baseline.get("regime_spec_id")
            or str(plan.get("regime_spec_version"))
            != str(baseline.get("regime_spec_version"))
        ):
            raise CliError(
                4,
                "validation_plan_mismatch",
                "Validation Plan 與 Failed Run 的 Regime 版本不一致",
            )
        evidence = [
            {"type": "validation_plan", "path": str(plan_path), "sha256": plan_hash},
            {
                "type": "failed_baseline_run",
                "path": str(baseline_path),
                "sha256": file_hash(baseline_path),
            },
        ]
        checks = [
            {
                "rule": "backtest_integrity_failure",
                "gate": "integrity",
                "failure_effect": "rejected",
                "actual": failure,
                "limit": "no_integrity_failure",
                "passed": False,
            }
        ]
        result_id = "val-" + hashlib.sha256(
            (
                plan_hash
                + "|"
                + "|".join(sorted(item["sha256"] for item in evidence))
            ).encode("utf-8")
        ).hexdigest()[:20]
        result = {
            "validation_id": result_id,
            "created_at": now(),
            "strategy_id": baseline["strategy_id"],
            "strategy_version": baseline["strategy_version"],
            "validation_policy": policy_record,
            "decision": "rejected",
            "checks": checks,
            "evidence": evidence,
            "short_circuit_reason": "integrity_failure",
            "unexecuted_evidence_groups": [
                "walk_forward",
                "parameter_stability",
                "cost_stress",
            ],
            "lifecycle_effect": "none",
        }
        VALIDATION_ROOT.mkdir(parents=True, exist_ok=True)
        path = VALIDATION_ROOT / f"{result_id}.json"
        if not path.exists():
            path.write_text(
                json.dumps(result, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
        return (
            output(
                "validate",
                status="rejected",
                data={
                    "validation_id": result_id,
                    "decision": "rejected",
                    "artifact": str(path),
                    "checks": checks,
                    "short_circuit_reason": "integrity_failure",
                    "unexecuted_evidence_groups": result[
                        "unexecuted_evidence_groups"
                    ],
                },
                evidence=evidence,
            ),
            0,
        )
    if plan.get("regime_spec_id") is not None:
        regime_evidence = baseline.get("result", {}).get("regime_evidence") or {}
        if (
            plan.get("regime_spec_id") != regime_evidence.get("regime_spec_id")
            or str(plan.get("regime_spec_version"))
            != str(regime_evidence.get("regime_spec_version"))
        ):
            raise CliError(4, "validation_plan_mismatch", "Validation Plan 與基準 Run 的 Regime 版本不一致")
    groups = plan.get("evidence_configs", {})
    evidence_runs = {}
    evidence = [
        {"type": "validation_plan", "path": str(plan_path), "sha256": plan_hash},
        {"type": "baseline_run", "path": str(baseline_path), "sha256": file_hash(baseline_path)},
    ]
    for group, configs in groups.items():
        evidence_runs[group] = []
        for config in configs:
            run, path = find_run_for_config(
                config,
                baseline["strategy_id"],
                baseline["strategy_version"],
            )
            evidence_runs[group].append(run)
            evidence.append({"type": group, "path": str(path), "sha256": file_hash(path)})
    if policy is None:
        checks, decision = evaluate_validation_v1(evidence_runs, plan)
    elif (
        policy.get("id") == "strategy-validation-policy"
        and str(policy.get("version")) == "2.0.0"
    ):
        checks, decision = evaluate_validation_v2(baseline, evidence_runs, plan)
    result_id = "val-" + hashlib.sha256(
        (plan_hash + "|" + "|".join(sorted(path["sha256"] for path in evidence))).encode("utf-8")
    ).hexdigest()[:20]
    result = {
        "validation_id": result_id,
        "created_at": now(),
        "strategy_id": baseline["strategy_id"],
        "strategy_version": baseline["strategy_version"],
        "validation_policy": policy_record,
        "decision": decision,
        "checks": checks,
        "evidence": evidence,
        "lifecycle_effect": "none" if decision != "validated_candidate" else "eligible_for_transition",
    }
    VALIDATION_ROOT.mkdir(parents=True, exist_ok=True)
    path = VALIDATION_ROOT / f"{result_id}.json"
    if not path.exists():
        path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return output(
        "validate",
        status=decision,
        data={"validation_id": result_id, "decision": decision, "artifact": str(path), "checks": checks},
        evidence=evidence,
    ), 0


def sample_skewness(values: list[float]) -> float:
    if len(values) < 3:
        raise CliError(4, "readiness_history_insufficient", "偏態至少需要三個觀察")
    mean_value = statistics.mean(values)
    second = statistics.mean((value - mean_value) ** 2 for value in values)
    if second <= 0:
        return 0.0
    third = statistics.mean((value - mean_value) ** 3 for value in values)
    return third / (second ** 1.5)


def sample_pearson_kurtosis(values: list[float]) -> float:
    if len(values) < 4:
        raise CliError(4, "readiness_history_insufficient", "峰態至少需要四個觀察")
    mean_value = statistics.mean(values)
    second = statistics.mean((value - mean_value) ** 2 for value in values)
    if second <= 0:
        return 3.0
    fourth = statistics.mean((value - mean_value) ** 4 for value in values)
    return fourth / (second * second)


def sharpe_ratio(values: list[float], annualization: int) -> float | None:
    if len(values) < 2:
        return None
    deviation = statistics.stdev(values)
    if deviation <= 0:
        return None
    return statistics.mean(values) / deviation * math.sqrt(annualization)


def load_validation_result(validation_id: str) -> tuple[dict[str, Any], Path, str]:
    path = VALIDATION_ROOT / f"{validation_id}.json"
    if not path.is_file():
        raise CliError(2, "validation_not_found", "找不到 Validation Result")
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("validation_id") != validation_id:
        raise CliError(4, "validation_id_mismatch", "Validation ID 不一致")
    return value, path, file_hash(path)


def evidence_fingerprint(run: dict[str, Any]) -> set[tuple[str, str]]:
    included = {
        "strategy",
        "config",
        "regime_spec",
        "product_spec",
        "market_manifest",
    }
    return {
        (str(item.get("type")), str(item.get("sha256")))
        for item in run.get("evidence", [])
        if item.get("type") in included
    }


def command_readiness(args: argparse.Namespace):
    enriched_run, enriched_path = load_run(args.run)
    validation, validation_path, validation_hash = load_validation_result(
        args.validation
    )
    plan, plan_path, plan_hash = load_yaml(args.plan, "Paper Readiness Plan")
    (
        execution_profile,
        execution_profile_path,
        execution_profile_hash,
        execution_product_spec,
        execution_product_spec_path,
        execution_product_spec_hash,
    ) = load_readiness_execution_profile(plan, enriched_run)
    if validation.get("decision") != "validated_candidate":
        raise CliError(4, "strategy_not_validated_candidate", "策略尚未成為 validated_candidate")
    if (
        plan.get("strategy_id") != enriched_run.get("strategy_id")
        or str(plan.get("strategy_version"))
        != str(enriched_run.get("strategy_version"))
        or plan.get("validation_id") != validation.get("validation_id")
        or validation.get("strategy_id") != enriched_run.get("strategy_id")
        or str(validation.get("strategy_version"))
        != str(enriched_run.get("strategy_version"))
    ):
        raise CliError(4, "readiness_plan_mismatch", "Readiness Plan、Run 與 Validation 不一致")
    if enriched_run.get("execution_status") != "completed":
        raise CliError(4, "readiness_run_invalid", "Readiness 需要成功完成的 Backtest Run")
    period_log = enriched_run.get("result", {}).get("period_log")
    if (
        not isinstance(period_log, list)
        or len(period_log) != enriched_run["result"]["sample"]["observations"]
    ):
        raise CliError(4, "period_evidence_missing", "Backtest Run 缺少完整每日損益證據")

    baseline_item = next(
        (
            item
            for item in validation.get("evidence", [])
            if item.get("type") == "baseline_run"
        ),
        None,
    )
    if not isinstance(baseline_item, dict):
        raise CliError(4, "baseline_missing", "Validation 缺少基準 Run")
    baseline_path = Path(str(baseline_item.get("path"))).resolve()
    if (
        not baseline_path.is_file()
        or file_hash(baseline_path) != baseline_item.get("sha256")
    ):
        raise CliError(4, "evidence_integrity_failed", "Validation 基準 Run 雜湊失敗")
    validated_baseline = json.loads(baseline_path.read_text(encoding="utf-8"))
    if evidence_fingerprint(validated_baseline) != evidence_fingerprint(enriched_run):
        raise CliError(4, "readiness_reproduction_mismatch", "增補 Run 與已驗證基準證據不一致")
    reproduced_metrics = (
        "total_return_price_normalized",
        "sharpe_zero_rate",
        "max_drawdown",
        "total_pnl_points",
        "round_trips",
        "long_round_trips",
        "short_round_trips",
    )
    reproduction_checks = []
    for name in reproduced_metrics:
        prior = validated_baseline["result"]["metrics"].get(name)
        current = enriched_run["result"]["metrics"].get(name)
        matched = (
            prior == current
            if isinstance(prior, int) and isinstance(current, int)
            else prior is not None
            and current is not None
            and math.isclose(float(prior), float(current), rel_tol=0, abs_tol=1e-12)
        )
        reproduction_checks.append(
            {
                "rule": f"reproduced_{name}",
                "gate": "reproduction",
                "failure_effect": "not_ready",
                "prior": prior,
                "current": current,
                "passed": matched,
            }
        )

    account = plan.get("account_equity_model", {})
    initial_equity = float(account.get("initial_equity_twd", 0))
    estimated_margin = float(account.get("estimated_margin_per_contract_twd", 0))
    max_margin_limit = float(account.get("maximum_margin_utilization", -1))
    max_drawdown_limit = float(account.get("maximum_account_drawdown", 1))
    point_value = float(
        execution_profile["accounting"]["point_value_twd"]
        if execution_profile is not None
        else enriched_run["result"]["parameters"]["point_value_twd"]
    )
    if (
        initial_equity <= 0
        or estimated_margin <= 0
        or not 0 < max_margin_limit <= 1
        or not -1 < max_drawdown_limit <= 0
    ):
        raise CliError(2, "readiness_plan_invalid", "帳戶權益或保證金情境無效")
    equity = initial_equity
    peak_equity = initial_equity
    account_drawdown = 0.0
    maximum_margin_utilization = 0.0
    account_returns: list[float] = []
    equity_log: list[dict[str, Any]] = []
    minimum_equity = initial_equity
    worst_daily_pnl = 0.0
    for period in period_log:
        pnl_twd = float(period["net_pnl_points"]) * point_value
        prior_equity = equity
        if prior_equity <= 0:
            raise CliError(4, "account_insolvent", "帳戶權益情境在樣本內歸零")
        account_return = pnl_twd / prior_equity
        equity = prior_equity + pnl_twd
        account_returns.append(account_return)
        peak_equity = max(peak_equity, equity)
        minimum_equity = min(minimum_equity, equity)
        drawdown = equity / peak_equity - 1
        account_drawdown = min(account_drawdown, drawdown)
        worst_daily_pnl = min(worst_daily_pnl, pnl_twd)
        margin_utilization = (
            estimated_margin / min(prior_equity, equity)
            if int(period.get("position", 0)) != 0 and min(prior_equity, equity) > 0
            else 0.0
        )
        maximum_margin_utilization = max(
            maximum_margin_utilization,
            margin_utilization,
        )
        equity_log.append(
            {
                "effective_to": period["effective_to"],
                "position": period["position"],
                "pnl_twd": pnl_twd,
                "account_return": account_return,
                "equity_twd": equity,
                "drawdown": drawdown,
                "margin_utilization": margin_utilization,
            }
        )

    annualization = int(enriched_run["result"]["parameters"].get("annualization_periods", 252))
    normalized_returns = [
        float(period["price_normalized_return"]) for period in period_log
    ]
    observed_sharpe = sharpe_ratio(normalized_returns, annualization)
    if observed_sharpe is None:
        raise CliError(4, "readiness_statistics_unavailable", "無法計算 Sharpe 校正")
    validation_created = datetime.fromisoformat(str(validation["created_at"]))
    family_trials: list[tuple[dict[str, Any], Path, str]] = []
    project_trial_count = 0
    for path in sorted(RUN_ROOT.glob("bt-*.json")):
        run = json.loads(path.read_text(encoding="utf-8"))
        created_value = run.get("created_at")
        if not created_value:
            continue
        try:
            created = datetime.fromisoformat(str(created_value))
        except ValueError:
            continue
        if created > validation_created:
            continue
        project_trial_count += 1
        metrics = run.get("result", {}).get("metrics") if run.get("result") else None
        sample = run.get("result", {}).get("sample") if run.get("result") else None
        if (
            isinstance(metrics, dict)
            and metrics.get("sharpe_zero_rate") is not None
            and run.get("strategy_id") == enriched_run.get("strategy_id")
            and str(run.get("strategy_version"))
            == str(enriched_run.get("strategy_version"))
            and sample == enriched_run["result"]["sample"]
        ):
            family_trials.append((run, path, file_hash(path)))
    if len(family_trials) < 2:
        raise CliError(4, "trial_inventory_insufficient", "同策略家族試驗不足以計算 DSR")
    family_sharpes = [
        float(run["result"]["metrics"]["sharpe_zero_rate"])
        for run, _, _ in family_trials
    ]
    trial_sharpe_deviation = statistics.stdev(family_sharpes)
    trial_count = len(family_sharpes)
    euler_gamma = 0.5772156649015329
    normal = NormalDist()
    expected_max_sharpe = trial_sharpe_deviation * (
        (1 - euler_gamma) * normal.inv_cdf(1 - 1 / trial_count)
        + euler_gamma * normal.inv_cdf(1 - 1 / (trial_count * math.e))
    )
    periodic_sharpe = observed_sharpe / math.sqrt(annualization)
    periodic_threshold = expected_max_sharpe / math.sqrt(annualization)
    skewness = sample_skewness(normalized_returns)
    pearson_kurtosis = sample_pearson_kurtosis(normalized_returns)
    denominator = math.sqrt(
        max(
            1e-12,
            1
            - skewness * periodic_sharpe
            + ((pearson_kurtosis - 1) / 4) * periodic_sharpe * periodic_sharpe,
        )
    )
    sample_length = len(normalized_returns)
    psr = normal.cdf(
        periodic_sharpe * math.sqrt(sample_length - 1) / denominator
    )
    dsr = normal.cdf(
        (periodic_sharpe - periodic_threshold)
        * math.sqrt(sample_length - 1)
        / denominator
    )
    statistics_plan = plan.get("selection_bias_model", {})
    minimum_psr = float(statistics_plan.get("minimum_psr", 0.95))
    minimum_dsr = float(statistics_plan.get("minimum_dsr", 0.95))

    state_path = (
        ROOT
        / "strategies"
        / "state"
        / str(enriched_run["strategy_id"])
        / f"{enriched_run['strategy_version']}.json"
    )
    state = json.loads(state_path.read_text(encoding="utf-8"))
    active_portfolio_states = []
    state_root = ROOT / "strategies" / "state"
    for path in state_root.glob("*/*.json"):
        value = json.loads(path.read_text(encoding="utf-8"))
        if value.get("stage") in ("paper", "live_eligible", "live"):
            active_portfolio_states.append(
                {
                    "strategy_id": value.get("strategy_id"),
                    "version": value.get("version"),
                    "stage": value.get("stage"),
                }
            )
    if active_portfolio_states:
        raise CliError(
            3,
            "portfolio_alignment_unavailable",
            "已有其他活動策略，但缺少可對齊每日報酬 Artifact",
        )

    checks = [
        *reproduction_checks,
        {
            "rule": "strategy_remains_validated_candidate",
            "gate": "governance",
            "failure_effect": "not_ready",
            "actual": state.get("stage"),
            "limit": "validated_candidate",
            "passed": state.get("stage") == "validated_candidate",
        },
        {
            "rule": "account_equity_remains_positive",
            "gate": "account_equity",
            "failure_effect": "not_ready",
            "actual": minimum_equity,
            "limit": 0,
            "passed": minimum_equity > 0,
        },
        {
            "rule": "maximum_account_drawdown",
            "gate": "account_equity",
            "failure_effect": "not_ready",
            "actual": account_drawdown,
            "limit": max_drawdown_limit,
            "passed": account_drawdown >= max_drawdown_limit,
        },
        {
            "rule": "maximum_margin_utilization",
            "gate": "account_equity",
            "failure_effect": "not_ready",
            "actual": maximum_margin_utilization,
            "limit": max_margin_limit,
            "passed": maximum_margin_utilization <= max_margin_limit,
        },
        *(
            [
                {
                    "rule": "maximum_daily_loss_twd",
                    "gate": "account_equity",
                    "failure_effect": "not_ready",
                    "actual": worst_daily_pnl,
                    "limit": -float(account.get("maximum_daily_loss_twd")),
                    "passed": worst_daily_pnl
                    >= -float(account.get("maximum_daily_loss_twd")),
                }
            ]
            if isinstance(account.get("maximum_daily_loss_twd"), (int, float))
            and not isinstance(account.get("maximum_daily_loss_twd"), bool)
            and float(account.get("maximum_daily_loss_twd")) > 0
            else []
        ),
        *(
            [
                {
                    "rule": "pretrade_planned_loss_bound_enforced",
                    "gate": "risk_control",
                    "failure_effect": "not_ready",
                    "actual": {
                        "implemented": plan.get("protective_loss_control", {}).get(
                            "implemented"
                        ),
                        "maximum_planned_loss_twd": plan.get(
                            "protective_loss_control", {}
                        ).get("maximum_planned_loss_twd"),
                    },
                    "limit": {
                        "implemented": True,
                        "maximum_planned_loss_twd": account.get(
                            "maximum_planned_loss_per_trade_twd"
                        ),
                    },
                    "passed": plan.get("protective_loss_control", {}).get(
                        "implemented"
                    )
                    is True
                    and isinstance(
                        plan.get("protective_loss_control", {}).get(
                            "maximum_planned_loss_twd"
                        ),
                        (int, float),
                    )
                    and float(
                        plan.get("protective_loss_control", {}).get(
                            "maximum_planned_loss_twd"
                        )
                    )
                    <= float(account.get("maximum_planned_loss_per_trade_twd")),
                }
            ]
            if isinstance(
                account.get("maximum_planned_loss_per_trade_twd"), (int, float)
            )
            and not isinstance(
                account.get("maximum_planned_loss_per_trade_twd"), bool
            )
            and float(account.get("maximum_planned_loss_per_trade_twd")) > 0
            else []
        ),
        {
            "rule": "minimum_probabilistic_sharpe_ratio",
            "gate": "selection_bias",
            "failure_effect": "not_ready",
            "actual": psr,
            "limit": minimum_psr,
            "passed": psr >= minimum_psr,
        },
        {
            "rule": "minimum_deflated_sharpe_ratio",
            "gate": "selection_bias",
            "failure_effect": "needs_prospective_evidence",
            "actual": dsr,
            "limit": minimum_dsr,
            "passed": dsr >= minimum_dsr,
        },
        {
            "rule": "cash_only_portfolio_baseline_evaluated",
            "gate": "portfolio_marginal",
            "failure_effect": "not_ready",
            "actual": len(active_portfolio_states),
            "limit": 0,
            "passed": len(active_portfolio_states) == 0,
        },
    ]
    hard_failure = any(
        not item["passed"] and item["failure_effect"] == "not_ready"
        for item in checks
    )
    prospective_required = any(
        not item["passed"]
        and item["failure_effect"] == "needs_prospective_evidence"
        for item in checks
    )
    decision = (
        "not_ready"
        if hard_failure
        else (
            "needs_prospective_evidence"
            if prospective_required
            else "ready_for_paper_decision"
        )
    )
    evidence = [
        {"type": "readiness_plan", "path": str(plan_path), "sha256": plan_hash},
        {
            "type": "enriched_backtest_run",
            "path": str(enriched_path),
            "sha256": file_hash(enriched_path),
        },
        {
            "type": "validation_result",
            "path": str(validation_path),
            "sha256": validation_hash,
        },
        {
            "type": "validated_baseline_run",
            "path": str(baseline_path),
            "sha256": file_hash(baseline_path),
        },
        *(
            [
                {
                    "type": "execution_profile",
                    "path": str(execution_profile_path),
                    "sha256": execution_profile_hash,
                },
                {
                    "type": "execution_product_spec",
                    "path": str(execution_product_spec_path),
                    "sha256": execution_product_spec_hash,
                },
            ]
            if execution_profile is not None
            else []
        ),
        *[
            {"type": "family_trial", "path": str(path), "sha256": digest}
            for _, path, digest in family_trials
        ],
    ]
    readiness_id = "ready-" + hashlib.sha256(
        "|".join(sorted(item["sha256"] for item in evidence)).encode("utf-8")
    ).hexdigest()[:20]
    result = {
        "schema_version": "1",
        "readiness_id": readiness_id,
        "created_at": now(),
        "strategy_id": enriched_run["strategy_id"],
        "strategy_version": enriched_run["strategy_version"],
        "validation_id": validation["validation_id"],
        "decision": decision,
        "checks": checks,
        "account_equity_model": {
            "scenario_only_not_capital_approval": True,
            "initial_equity_twd": initial_equity,
            "estimated_margin_per_contract_twd": estimated_margin,
            "point_value_twd": point_value,
            "signal_product": enriched_run.get("data_product"),
            "execution_product": (
                execution_profile.get("execution_product")
                if execution_profile is not None
                else enriched_run.get("data_product")
            ),
            "execution_profile_id": (
                execution_profile.get("execution_profile_id")
                if execution_profile is not None
                else None
            ),
            "ending_equity_twd": equity,
            "total_return_on_initial_equity": equity / initial_equity - 1,
            "annualized_sharpe_zero_rate": sharpe_ratio(
                account_returns,
                annualization,
            ),
            "maximum_drawdown": account_drawdown,
            "minimum_equity_twd": minimum_equity,
            "maximum_margin_utilization": maximum_margin_utilization,
            "worst_daily_pnl_twd": worst_daily_pnl,
            "equity_log": equity_log,
        },
        "selection_bias_model": {
            "method": "Bailey_Lopez_de_Prado_DSR_family_trial_correction",
            "family_trial_count": trial_count,
            "project_backtest_artifact_count_before_validation": project_trial_count,
            "family_trial_sharpe_standard_deviation": trial_sharpe_deviation,
            "expected_maximum_sharpe": expected_max_sharpe,
            "observed_sharpe": observed_sharpe,
            "sample_length": sample_length,
            "skewness_population_moment": skewness,
            "pearson_kurtosis_population_moment": pearson_kurtosis,
            "probabilistic_sharpe_ratio_vs_zero": psr,
            "deflated_sharpe_ratio": dsr,
            "project_wide_dsr_not_computed_reason": (
                "異質策略、不同樣本窗與成本情境不符合相同獨立試驗分布假設；"
                "保留專案 Artifact 數量作為選擇偏誤揭露"
            ),
        },
        "portfolio_marginal_model": {
            "existing_active_strategy_count": len(active_portfolio_states),
            "existing_portfolio": "cash_only",
            "cash_return_variance": 0,
            "correlation_with_cash": None,
            "correlation_reason": "現金基準變異數為零，相關係數未定義",
            "candidate_marginal_total_return": equity / initial_equity - 1,
            "candidate_marginal_sharpe": sharpe_ratio(
                account_returns,
                annualization,
            ),
            "candidate_marginal_max_drawdown": account_drawdown,
            "allocation_decision": None,
        },
        "evidence": evidence,
        "lifecycle_effect": "none",
    }
    READINESS_ROOT.mkdir(parents=True, exist_ok=True)
    result_path = READINESS_ROOT / f"{readiness_id}.json"
    if result_path.exists():
        existing = json.loads(result_path.read_text(encoding="utf-8"))
        result["created_at"] = existing.get("created_at")
    serialized = (
        json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
    )
    if result_path.exists() and result_path.read_text(encoding="utf-8") != serialized:
        raise CliError(7, "readiness_conflict", "既有 Readiness Artifact 不可覆寫")
    if not result_path.exists():
        result_path.write_text(serialized, encoding="utf-8")
    return output(
        "readiness",
        status=decision,
        data={
            "readiness_id": readiness_id,
            "decision": decision,
            "artifact": str(result_path),
            "sha256": file_hash(result_path),
            "checks": checks,
            "account_summary": {
                key: value
                for key, value in result["account_equity_model"].items()
                if key != "equity_log"
            },
            "selection_bias_summary": result["selection_bias_model"],
            "portfolio_marginal_summary": result["portfolio_marginal_model"],
        },
        evidence=evidence,
    ), 0


def portfolio_run_key(run: dict[str, Any]) -> str:
    return f"{run.get('strategy_id')}:{run.get('strategy_version')}"


def portfolio_evidence_reference(
    run: dict[str, Any],
    evidence_type: str,
) -> tuple[str, Path]:
    matches = [
        item
        for item in run.get("evidence", [])
        if isinstance(item, dict) and item.get("type") == evidence_type
    ]
    if len(matches) != 1:
        raise CliError(
            4,
            "portfolio_evidence_missing",
            f"Run必須恰有一個{evidence_type} Evidence",
        )
    item = matches[0]
    expected_hash = str(item.get("sha256", "")).lower()
    source = item.get("data_path") or item.get("path")
    if not isinstance(source, str) or not SHA256_PATTERN.fullmatch(expected_hash):
        raise CliError(
            4,
            "portfolio_evidence_invalid",
            f"{evidence_type} Evidence缺少路徑或SHA-256",
        )
    path = Path(source)
    if not path.is_absolute():
        path = ROOT / path
    path = path.resolve()
    try:
        path.relative_to(ROOT.resolve())
    except ValueError as exc:
        raise CliError(
            4,
            "portfolio_evidence_invalid",
            f"{evidence_type} Evidence必須位於Repository",
        ) from exc
    if not path.is_file() or file_hash(path) != expected_hash:
        raise CliError(
            4,
            "portfolio_evidence_hash_mismatch",
            f"{evidence_type} Evidence無法驗證",
        )
    return expected_hash, path


def portfolio_pearson(left: list[float], right: list[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    left_mean = statistics.fmean(left)
    right_mean = statistics.fmean(right)
    left_variance = sum((value - left_mean) ** 2 for value in left)
    right_variance = sum((value - right_mean) ** 2 for value in right)
    if left_variance <= 0 or right_variance <= 0:
        return None
    covariance = sum(
        (left_value - left_mean) * (right_value - right_mean)
        for left_value, right_value in zip(left, right)
    )
    return covariance / math.sqrt(left_variance * right_variance)


def portfolio_account_metrics(
    daily_rows: list[dict[str, Any]],
    account: dict[str, Any],
) -> dict[str, Any]:
    initial_equity = float(account["initial_equity_twd"])
    point_value = float(account["point_value_twd"])
    margin = float(account["estimated_margin_per_contract_twd"])
    equity = initial_equity
    high_water = initial_equity
    maximum_drawdown = 0.0
    minimum_equity = initial_equity
    maximum_margin_utilization = 0.0
    worst_daily_pnl = 0.0
    account_returns: list[float] = []
    equity_log: list[dict[str, Any]] = []
    total_pnl_points = 0.0
    maximum_contracts = 0
    active_days = 0
    for row in daily_rows:
        contracts = abs(int(row.get("position", 0)))
        maximum_contracts = max(maximum_contracts, contracts)
        if contracts:
            active_days += 1
            maximum_margin_utilization = max(
                maximum_margin_utilization,
                margin * contracts / equity,
            )
        pnl_points = float(row.get("net_pnl_points", 0))
        pnl_twd = pnl_points * point_value
        total_pnl_points += pnl_points
        account_returns.append(pnl_twd / equity)
        equity += pnl_twd
        high_water = max(high_water, equity)
        minimum_equity = min(minimum_equity, equity)
        drawdown = high_water - equity
        maximum_drawdown = max(maximum_drawdown, drawdown)
        worst_daily_pnl = min(worst_daily_pnl, pnl_twd)
        equity_log.append(
            {
                "date": row["date"],
                "position": int(row.get("position", 0)),
                "selected_strategy": row.get("selected_strategy"),
                "net_pnl_points": pnl_points,
                "pnl_twd": pnl_twd,
                "equity_twd": equity,
                "high_water_mark_twd": high_water,
                "drawdown_twd": drawdown,
            }
        )
    annualized_sharpe = sharpe_ratio(account_returns, 252)
    return {
        "initial_equity_twd": initial_equity,
        "ending_equity_twd": equity,
        "minimum_equity_twd": minimum_equity,
        "total_pnl_points": total_pnl_points,
        "total_pnl_twd": equity - initial_equity,
        "total_return": equity / initial_equity - 1,
        "annualized_sharpe_zero_rate": annualized_sharpe,
        "maximum_drawdown_twd": maximum_drawdown,
        "maximum_drawdown_ratio_of_initial_equity": (
            maximum_drawdown / initial_equity
        ),
        "worst_daily_pnl_twd": worst_daily_pnl,
        "maximum_margin_utilization": maximum_margin_utilization,
        "maximum_daily_total_contracts": maximum_contracts,
        "active_days": active_days,
        "equity_log": equity_log,
    }


def command_portfolio_compare(args: argparse.Namespace):
    requested_ids = [item.strip() for item in args.runs.split(",") if item.strip()]
    if len(requested_ids) < 2 or len(set(requested_ids)) != len(requested_ids):
        raise CliError(
            2,
            "portfolio_runs_invalid",
            "portfolio-compare至少需要兩個不重複Run ID",
        )
    plan, plan_path, plan_hash = load_yaml(args.plan, "Portfolio Comparison Plan")
    if (
        int(plan.get("portfolio_comparison_schema_version", 0)) != 1
        or plan.get("status") != "frozen_before_comparison"
        or not plan.get("plan_id")
    ):
        raise CliError(
            2,
            "portfolio_plan_invalid",
            "Portfolio Comparison Plan未事前凍結",
        )
    comparison = plan.get("comparison")
    account = plan.get("account")
    plan_runs = plan.get("runs")
    scenarios = plan.get("scenario_policies")
    gates = plan.get("qualification_gates")
    if not all(
        isinstance(value, dict) for value in (comparison, account, gates)
    ) or not isinstance(plan_runs, list) or not isinstance(scenarios, list):
        raise CliError(2, "portfolio_plan_invalid", "Portfolio Comparison Plan欄位不完整")
    if (
        comparison.get("alignment") != "exact_common_execution_dates"
        or len(plan_runs) != len(requested_ids)
        or int(account.get("maximum_total_contracts", 0)) != 1
    ):
        raise CliError(2, "portfolio_plan_invalid", "日期對齊或一口上限契約無效")
    start = parse_day(comparison.get("start_date"), "Comparison Start")
    end = parse_day(comparison.get("end_date"), "Comparison End")
    minimum_observations = int(comparison.get("minimum_common_observations", 0))
    if start > end or minimum_observations < 2:
        raise CliError(2, "portfolio_plan_invalid", "比較期間或最低觀察數無效")
    numeric_account_fields = (
        "initial_equity_twd",
        "point_value_twd",
        "estimated_margin_per_contract_twd",
        "maximum_margin_utilization",
        "maximum_daily_loss_twd",
        "maximum_drawdown_twd",
    )
    if any(
        not isinstance(account.get(name), (int, float))
        or isinstance(account.get(name), bool)
        or float(account.get(name)) <= 0
        for name in numeric_account_fields
    ):
        raise CliError(2, "portfolio_account_invalid", "帳戶模型數值無效")

    plan_by_id = {
        item.get("run_id"): item
        for item in plan_runs
        if isinstance(item, dict) and isinstance(item.get("run_id"), str)
    }
    if set(plan_by_id) != set(requested_ids):
        raise CliError(4, "portfolio_run_plan_mismatch", "CLI Run與Plan不一致")

    loaded_runs: list[dict[str, Any]] = []
    evidence: list[dict[str, Any]] = [
        {
            "type": "portfolio_comparison_plan",
            "path": str(plan_path),
            "sha256": plan_hash,
        }
    ]
    common_evidence_hashes: dict[str, set[str]] = {
        "market_manifest": set(),
        "regime_spec": set(),
        "product_spec": set(),
    }
    period_maps: dict[str, dict[str, dict[str, Any]]] = {}
    state_stages: dict[str, str] = {}
    for run_id in requested_ids:
        reference = plan_by_id[run_id]
        run_path = (RUN_ROOT / f"{run_id}.json").resolve()
        artifact_value = reference.get("artifact")
        expected_hash = str(reference.get("sha256", "")).lower()
        if not isinstance(artifact_value, str) or not SHA256_PATTERN.fullmatch(
            expected_hash
        ):
            raise CliError(4, "portfolio_run_reference_invalid", "Run引用無效")
        referenced_path = Path(artifact_value)
        if not referenced_path.is_absolute():
            referenced_path = ROOT / referenced_path
        if referenced_path.resolve() != run_path:
            raise CliError(4, "portfolio_run_path_mismatch", "Run路徑與ID不一致")
        if not run_path.is_file() or file_hash(run_path) != expected_hash:
            raise CliError(4, "portfolio_run_hash_mismatch", "Run SHA-256不一致")
        try:
            run = json.loads(run_path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise CliError(4, "portfolio_run_invalid", "Run不是有效JSON") from exc
        metrics = run.get("result", {}).get("metrics", {})
        if (
            run.get("run_id") != run_id
            or run.get("execution_status") != "completed"
            or run.get("integrity_failure") is not None
            or run.get("strategy_id") != reference.get("strategy_id")
            or str(run.get("strategy_version"))
            != str(reference.get("strategy_version"))
            or str(run.get("data_product", "")).upper()
            != str(comparison.get("product", "")).upper()
            or metrics.get("overnight_exposure_observations") != 0
            or metrics.get("end_of_day_open_position_observations") != 0
        ):
            raise CliError(
                4,
                "portfolio_run_not_eligible",
                "Run身分、完整性、商品或日內歸零證據不合格",
            )
        state_reference = reference.get("lifecycle_state")
        if not isinstance(state_reference, dict):
            raise CliError(4, "portfolio_state_reference_invalid", "缺少生命週期State")
        state_path_value = state_reference.get("artifact")
        state_expected_hash = str(state_reference.get("sha256", "")).lower()
        if not isinstance(state_path_value, str) or not SHA256_PATTERN.fullmatch(
            state_expected_hash
        ):
            raise CliError(4, "portfolio_state_reference_invalid", "State引用無效")
        state_path = Path(state_path_value)
        if not state_path.is_absolute():
            state_path = ROOT / state_path
        state_path = state_path.resolve()
        try:
            state_path.relative_to(ROOT.resolve())
        except ValueError as exc:
            raise CliError(4, "portfolio_state_reference_invalid", "State必須位於Repository") from exc
        if not state_path.is_file() or file_hash(state_path) != state_expected_hash:
            raise CliError(4, "portfolio_state_hash_mismatch", "State SHA-256不一致")
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if (
            state.get("strategy_id") != run.get("strategy_id")
            or str(state.get("version")) != str(run.get("strategy_version"))
            or state.get("stage") != "experimental_paper"
            or state.get("portfolio_eligible") is not True
        ):
            raise CliError(5, "portfolio_strategy_not_eligible", "策略未取得Experimental Paper資格")
        key = portfolio_run_key(run)
        state_stages[key] = str(state.get("stage"))
        for evidence_type in common_evidence_hashes:
            digest, _ = portfolio_evidence_reference(run, evidence_type)
            common_evidence_hashes[evidence_type].add(digest)
        rows = run.get("result", {}).get("period_log")
        if not isinstance(rows, list):
            raise CliError(4, "portfolio_period_log_missing", "Run缺少period_log")
        by_date: dict[str, dict[str, Any]] = {}
        for row in rows:
            if not isinstance(row, dict):
                raise CliError(4, "portfolio_period_log_invalid", "period_log格式無效")
            execution_date = parse_day(row.get("execution_date"), "Execution Date")
            if not start <= execution_date <= end:
                continue
            date_key = execution_date.isoformat()
            if date_key in by_date:
                raise CliError(4, "portfolio_duplicate_date", "period_log日期重複")
            position = row.get("position")
            pnl = row.get("net_pnl_points")
            if (
                position not in (-1, 0, 1)
                or not isinstance(pnl, (int, float))
                or isinstance(pnl, bool)
                or row.get("end_of_day_position") != 0
            ):
                raise CliError(4, "portfolio_period_log_invalid", "部位、損益或收盤歸零欄位無效")
            contract = row.get("held_contract")
            if position != 0 and (
                not isinstance(contract, str)
                or not OUTRIGHT_CONTRACT_PATTERN.fullmatch(contract)
            ):
                raise CliError(4, "portfolio_contract_missing", "有效部位缺少明確契約")
            by_date[date_key] = {
                "date": date_key,
                "position": int(position),
                "held_contract": contract,
                "net_pnl_points": float(pnl),
            }
        period_maps[key] = by_date
        loaded_runs.append(run)
        evidence.extend(
            [
                {"type": "backtest_run", "path": str(run_path), "sha256": expected_hash},
                {
                    "type": "strategy_state",
                    "path": str(state_path),
                    "sha256": state_expected_hash,
                },
            ]
        )
    if any(len(values) != 1 for values in common_evidence_hashes.values()):
        raise CliError(
            4,
            "portfolio_common_evidence_mismatch",
            "Run的Market、Regime或Product Spec證據不一致",
        )
    date_sets = [set(value) for value in period_maps.values()]
    if (
        any(value != date_sets[0] for value in date_sets[1:])
        or len(date_sets[0]) < minimum_observations
    ):
        raise CliError(
            4,
            "portfolio_date_alignment_failed",
            "共同期間有缺日或觀察數不足",
            {"observation_counts": [len(value) for value in date_sets]},
        )
    ordered_dates = sorted(date_sets[0])
    if not ordered_dates or ordered_dates[0] != start.isoformat() or ordered_dates[-1] != end.isoformat():
        raise CliError(4, "portfolio_date_boundary_mismatch", "共同期間起訖日不一致")

    profile_reference = plan.get("execution_profile")
    if not isinstance(profile_reference, dict):
        raise CliError(4, "portfolio_execution_profile_missing", "缺少Execution Profile")
    profile_path_value = profile_reference.get("artifact")
    profile_expected_hash = str(profile_reference.get("sha256", "")).lower()
    if not isinstance(profile_path_value, str) or not SHA256_PATTERN.fullmatch(
        profile_expected_hash
    ):
        raise CliError(4, "portfolio_execution_profile_invalid", "Execution Profile引用無效")
    profile_path = Path(profile_path_value)
    if not profile_path.is_absolute():
        profile_path = ROOT / profile_path
    profile, profile_path, profile_hash = load_yaml(
        str(profile_path.resolve()),
        "Execution Profile",
    )
    eligible = profile.get("eligible_strategies")
    run_keys = {portfolio_run_key(run) for run in loaded_runs}
    eligible_keys = {
        f"{item.get('strategy_id')}:{item.get('version')}"
        for item in eligible or []
        if isinstance(item, dict)
    }
    profile_point_value = profile.get("accounting", {}).get("point_value_twd")
    if (
        profile_hash != profile_expected_hash
        or profile.get("execution_profile_id") != profile_reference.get("id")
        or str(profile.get("version")) != str(profile_reference.get("version"))
        or profile.get("status") != "validated_for_paper_planning"
        or not run_keys.issubset(eligible_keys)
        or not isinstance(profile_point_value, (int, float))
        or not math.isclose(
            float(profile_point_value),
            float(account["point_value_twd"]),
            abs_tol=1e-12,
        )
    ):
        raise CliError(4, "portfolio_execution_profile_mismatch", "Execution Profile不相容")
    evidence.append(
        {"type": "execution_profile", "path": str(profile_path), "sha256": profile_hash}
    )

    roles = {
        reference.get("role"): portfolio_run_key(
            next(run for run in loaded_runs if run.get("run_id") == run_id)
        )
        for run_id, reference in plan_by_id.items()
    }
    incumbent_key = roles.get("incumbent_carry")
    candidate_keys = [
        key for role, key in roles.items() if str(role).startswith("candidate_")
    ]
    if incumbent_key not in run_keys or len(candidate_keys) != 1:
        raise CliError(2, "portfolio_roles_invalid", "Plan必須有一個Incumbent與一個Candidate")
    candidate_key = candidate_keys[0]

    overlap = {
        "common_observations": len(ordered_dates),
        "active_union_days": 0,
        "both_active_days": 0,
        "same_direction_overlap_days": 0,
        "opposite_direction_overlap_days": 0,
        "neither_active_days": 0,
        "contract_mismatch_days": 0,
        "only_active_days_by_strategy": {key: 0 for key in run_keys},
    }
    daily_by_strategy: dict[str, list[dict[str, Any]]] = {
        key: [] for key in run_keys
    }
    union_pnl_by_strategy: dict[str, list[float]] = {key: [] for key in run_keys}
    classifications: dict[str, dict[str, Any]] = {}
    for date_key in ordered_dates:
        active = [
            key for key in run_keys if period_maps[key][date_key]["position"] != 0
        ]
        positions = {period_maps[key][date_key]["position"] for key in active}
        contracts = {period_maps[key][date_key]["held_contract"] for key in active}
        if active:
            overlap["active_union_days"] += 1
            for key in run_keys:
                union_pnl_by_strategy[key].append(
                    period_maps[key][date_key]["net_pnl_points"]
                )
        else:
            overlap["neither_active_days"] += 1
        if len(active) == 1:
            overlap["only_active_days_by_strategy"][active[0]] += 1
            classification = "single_active"
        elif len(active) > 1:
            overlap["both_active_days"] += 1
            if len(contracts) != 1:
                overlap["contract_mismatch_days"] += 1
            if len(positions) == 1:
                overlap["same_direction_overlap_days"] += 1
                classification = "same_direction_overlap"
            else:
                overlap["opposite_direction_overlap_days"] += 1
                classification = "opposite_direction_overlap"
        else:
            classification = "cash"
        classifications[date_key] = {
            "active": active,
            "classification": classification,
        }
        for key in run_keys:
            source = period_maps[key][date_key]
            daily_by_strategy[key].append(
                {
                    "date": date_key,
                    "position": source["position"],
                    "selected_strategy": key if source["position"] else None,
                    "net_pnl_points": source["net_pnl_points"],
                }
            )
    if overlap["contract_mismatch_days"] > 0:
        raise CliError(
            4,
            "portfolio_contract_alignment_failed",
            "同日重疊部位的明確契約不一致",
            {"contract_mismatch_days": overlap["contract_mismatch_days"]},
        )
    overlap["overlap_ratio_of_active_union"] = (
        overlap["both_active_days"] / overlap["active_union_days"]
        if overlap["active_union_days"]
        else 0.0
    )
    pnl_correlation = portfolio_pearson(
        union_pnl_by_strategy[incumbent_key],
        union_pnl_by_strategy[candidate_key],
    )
    overlap["active_union_pnl_correlation"] = pnl_correlation

    baseline_metrics = {
        key: portfolio_account_metrics(rows, account)
        for key, rows in daily_by_strategy.items()
    }
    scenario_results: dict[str, dict[str, Any]] = {}
    primary_scenarios = [
        item for item in scenarios if item.get("primary_for_qualification") is True
    ]
    if len(primary_scenarios) != 1:
        raise CliError(2, "portfolio_scenarios_invalid", "必須恰有一個主要情境")
    for scenario in scenarios:
        if not isinstance(scenario, dict):
            raise CliError(2, "portfolio_scenarios_invalid", "情境格式無效")
        scenario_id = scenario.get("scenario_id")
        policy = scenario.get("policy")
        priority = scenario.get("priority_order")
        if (
            not isinstance(scenario_id, str)
            or policy not in {"cash_on_overlap", "agreement_then_cash", "priority"}
            or not isinstance(priority, list)
            or set(priority) != run_keys
            or len(priority) != len(run_keys)
        ):
            raise CliError(2, "portfolio_scenarios_invalid", "情境規則或優先序無效")
        daily_rows: list[dict[str, Any]] = []
        selected_days = {key: 0 for key in run_keys}
        for date_key in ordered_dates:
            active = classifications[date_key]["active"]
            selected: str | None = None
            if len(active) == 1:
                selected = active[0]
            elif len(active) > 1:
                if policy == "priority":
                    selected = next(key for key in priority if key in active)
                elif (
                    policy == "agreement_then_cash"
                    and classifications[date_key]["classification"]
                    == "same_direction_overlap"
                ):
                    selected = next(key for key in priority if key in active)
            if selected is None:
                daily_rows.append(
                    {
                        "date": date_key,
                        "position": 0,
                        "selected_strategy": None,
                        "net_pnl_points": 0.0,
                        "classification": classifications[date_key]["classification"],
                    }
                )
            else:
                source = period_maps[selected][date_key]
                selected_days[selected] += 1
                daily_rows.append(
                    {
                        "date": date_key,
                        "position": source["position"],
                        "selected_strategy": selected,
                        "held_contract": source["held_contract"],
                        "net_pnl_points": source["net_pnl_points"],
                        "classification": classifications[date_key]["classification"],
                    }
                )
        metrics = portfolio_account_metrics(daily_rows, account)
        scenario_results[scenario_id] = {
            "policy": policy,
            "priority_order": priority,
            "primary_for_qualification": scenario.get("primary_for_qualification")
            is True,
            "selected_days_by_strategy": selected_days,
            "metrics": metrics,
            "daily_log": daily_rows,
        }
    primary_id = str(primary_scenarios[0]["scenario_id"])
    primary_metrics = scenario_results[primary_id]["metrics"]
    incumbent_metrics = baseline_metrics[incumbent_key]
    correlation_limit = float(gates.get("maximum_active_union_pnl_correlation"))
    overlap_limit = float(gates.get("maximum_overlap_ratio_of_active_union"))
    minimum_candidate_only = int(gates.get("minimum_candidate_only_active_days", 0))
    max_contract_mismatch = int(gates.get("maximum_contract_mismatch_days", -1))
    max_contracts = int(gates.get("maximum_daily_total_contracts", 0))
    checks = [
        {
            "rule": "minimum_common_observations",
            "actual": len(ordered_dates),
            "limit": minimum_observations,
            "passed": len(ordered_dates) >= minimum_observations,
        },
        {
            "rule": "maximum_active_union_pnl_correlation",
            "actual": pnl_correlation,
            "limit": correlation_limit,
            "passed": pnl_correlation is not None
            and abs(pnl_correlation) <= correlation_limit,
        },
        {
            "rule": "maximum_overlap_ratio_of_active_union",
            "actual": overlap["overlap_ratio_of_active_union"],
            "limit": overlap_limit,
            "passed": overlap["overlap_ratio_of_active_union"] <= overlap_limit,
        },
        {
            "rule": "minimum_candidate_only_active_days",
            "actual": overlap["only_active_days_by_strategy"][candidate_key],
            "limit": minimum_candidate_only,
            "passed": overlap["only_active_days_by_strategy"][candidate_key]
            >= minimum_candidate_only,
        },
        {
            "rule": "primary_scenario_total_pnl_exceeds_incumbent",
            "actual": primary_metrics["total_pnl_twd"],
            "limit": incumbent_metrics["total_pnl_twd"],
            "passed": (
                primary_metrics["total_pnl_twd"]
                > incumbent_metrics["total_pnl_twd"]
                if gates.get("primary_scenario_total_pnl_must_exceed_incumbent")
                is True
                else True
            ),
        },
        {
            "rule": "primary_scenario_sharpe_not_below_incumbent",
            "actual": primary_metrics["annualized_sharpe_zero_rate"],
            "limit": incumbent_metrics["annualized_sharpe_zero_rate"],
            "passed": (
                primary_metrics["annualized_sharpe_zero_rate"] is not None
                and incumbent_metrics["annualized_sharpe_zero_rate"] is not None
                and primary_metrics["annualized_sharpe_zero_rate"]
                >= incumbent_metrics["annualized_sharpe_zero_rate"]
                if gates.get("primary_scenario_sharpe_must_not_be_below_incumbent")
                is True
                else True
            ),
        },
        {
            "rule": "primary_scenario_maximum_drawdown_twd",
            "actual": primary_metrics["maximum_drawdown_twd"],
            "limit": float(gates.get("primary_scenario_maximum_drawdown_twd")),
            "passed": primary_metrics["maximum_drawdown_twd"]
            <= float(gates.get("primary_scenario_maximum_drawdown_twd")),
        },
        {
            "rule": "primary_scenario_worst_daily_pnl_twd",
            "actual": primary_metrics["worst_daily_pnl_twd"],
            "limit": float(gates.get("primary_scenario_worst_daily_pnl_twd")),
            "passed": primary_metrics["worst_daily_pnl_twd"]
            >= float(gates.get("primary_scenario_worst_daily_pnl_twd")),
        },
        {
            "rule": "maximum_contract_mismatch_days",
            "actual": overlap["contract_mismatch_days"],
            "limit": max_contract_mismatch,
            "passed": overlap["contract_mismatch_days"] <= max_contract_mismatch,
        },
        {
            "rule": "maximum_daily_total_contracts",
            "actual": primary_metrics["maximum_daily_total_contracts"],
            "limit": max_contracts,
            "passed": primary_metrics["maximum_daily_total_contracts"] <= max_contracts,
        },
        {
            "rule": "maximum_margin_utilization",
            "actual": primary_metrics["maximum_margin_utilization"],
            "limit": float(account["maximum_margin_utilization"]),
            "passed": primary_metrics["maximum_margin_utilization"]
            <= float(account["maximum_margin_utilization"]),
        },
        {
            "rule": "strategy_states_remain_experimental_paper",
            "actual": state_stages,
            "limit": "experimental_paper",
            "passed": all(
                stage == "experimental_paper" for stage in state_stages.values()
            ),
        },
    ]
    decision = (
        "qualified_for_portfolio_agent_review"
        if all(item["passed"] for item in checks)
        else "not_qualified"
    )
    result = {
        "portfolio_comparison_schema_version": 1,
        "comparison_id": "portfolio-comparison-"
        + hashlib.sha256(
            "|".join(sorted(item["sha256"] for item in evidence)).encode("utf-8")
        ).hexdigest()[:20],
        "created_at": now(),
        "plan_id": plan.get("plan_id"),
        "decision": decision,
        "product": str(comparison.get("product")).upper(),
        "comparison_period": {
            "start": ordered_dates[0],
            "end": ordered_dates[-1],
            "observations": len(ordered_dates),
        },
        "strategy_keys": sorted(run_keys),
        "incumbent_strategy": incumbent_key,
        "candidate_strategy": candidate_key,
        "common_evidence_hashes": {
            key: next(iter(values))
            for key, values in common_evidence_hashes.items()
        },
        "overlap": overlap,
        "baseline_account_metrics": baseline_metrics,
        "scenario_results": scenario_results,
        "primary_scenario_id": primary_id,
        "checks": checks,
        "evidence": evidence,
        "historical_data_role": plan.get("historical_data_role"),
        "lifecycle_effect": "none",
        "portfolio_decision": False,
        "risk_approval": False,
        "execution_authorization": False,
        "broker_effect": "none",
        "live_effect": "none",
    }
    output_path = PORTFOLIO_COMPARISON_ROOT / f"{result['comparison_id']}.json"
    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        existing = json.loads(output_path.read_text(encoding="utf-8"))
        result["created_at"] = existing.get("created_at")
    serialized = json.dumps(
        result,
        ensure_ascii=False,
        indent=2,
        sort_keys=True,
    ) + "\n"
    if output_path.exists() and output_path.read_text(encoding="utf-8") != serialized:
        raise CliError(7, "portfolio_comparison_conflict", "既有Portfolio Comparison不可覆寫")
    if not output_path.exists():
        output_path.write_text(serialized, encoding="utf-8")
    compact_baselines = {
        key: {name: value for name, value in metrics.items() if name != "equity_log"}
        for key, metrics in baseline_metrics.items()
    }
    compact_scenarios = {
        key: {
            "policy": value["policy"],
            "priority_order": value["priority_order"],
            "primary_for_qualification": value["primary_for_qualification"],
            "selected_days_by_strategy": value["selected_days_by_strategy"],
            "metrics": {
                name: metric
                for name, metric in value["metrics"].items()
                if name != "equity_log"
            },
        }
        for key, value in scenario_results.items()
    }
    return output(
        "portfolio-compare",
        status=decision,
        data={
            "comparison_id": result["comparison_id"],
            "decision": decision,
            "artifact": str(output_path),
            "sha256": file_hash(output_path),
            "overlap": overlap,
            "baseline_account_metrics": compact_baselines,
            "scenario_results": compact_scenarios,
            "checks": checks,
            "lifecycle_effect": "none",
            "portfolio_decision": False,
            "broker_effect": "none",
        },
        evidence=evidence,
        warnings=[
            "歷史結果只用於探索組合適配，不是獨立OOS或Live證據",
            "Tool不替Portfolio Agent選擇情境，也不建立任何委託",
        ],
    ), 0


def parser():
    root = Parser(prog="backtest")
    commands = root.add_subparsers(dest="command", required=True)
    health = commands.add_parser("health")
    health.set_defaults(handler=command_health, label="health")
    fingerprint = commands.add_parser("fingerprint")
    fingerprint.add_argument("--engine", required=True)
    fingerprint.set_defaults(handler=command_fingerprint, label="fingerprint")
    coverage = commands.add_parser("coverage")
    coverage.add_argument("--candidate", required=True)
    coverage.add_argument("--data", required=True)
    coverage.add_argument("--config", required=True)
    coverage.add_argument("--output", required=True)
    coverage.set_defaults(handler=command_coverage, label="coverage")
    run = commands.add_parser("run")
    run_subject = run.add_mutually_exclusive_group(required=True)
    run_subject.add_argument("--strategy")
    run_subject.add_argument("--hypothesis-file")
    run.add_argument("--version")
    run.add_argument("--data", required=True)
    run.add_argument("--config", required=True)
    run.set_defaults(handler=command_run, label="run")
    signal = commands.add_parser("signal")
    signal.add_argument("--strategy", required=True)
    signal.add_argument("--version", required=True)
    signal.add_argument("--data", required=True)
    signal.add_argument("--config", required=True)
    signal.add_argument("--as-of", required=True)
    signal.add_argument("--allow-prospective-as-of", action="store_true")
    signal.add_argument("--session-evidence")
    signal.set_defaults(handler=command_signal, label="signal")
    result = commands.add_parser("result")
    result.add_argument("--run", required=True)
    result.set_defaults(handler=command_result, label="result")
    export = commands.add_parser("export")
    export.add_argument("--run", required=True)
    export.add_argument("--chunk", required=True, type=int)
    export.set_defaults(handler=command_export, label="export")
    compare = commands.add_parser("compare")
    compare.add_argument("--runs", required=True)
    compare.set_defaults(handler=command_compare, label="compare")
    portfolio_compare = commands.add_parser("portfolio-compare")
    portfolio_compare.add_argument("--runs", required=True)
    portfolio_compare.add_argument("--plan", required=True)
    portfolio_compare.set_defaults(
        handler=command_portfolio_compare,
        label="portfolio-compare",
    )
    validate = commands.add_parser("validate")
    validate.add_argument("--run", required=True)
    validate.add_argument("--plan", required=True)
    validate.set_defaults(handler=command_validate, label="validate")
    readiness = commands.add_parser("readiness")
    readiness.add_argument("--run", required=True)
    readiness.add_argument("--validation", required=True)
    readiness.add_argument("--plan", required=True)
    readiness.set_defaults(handler=command_readiness, label="readiness")
    return root


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    try:
        args = parser().parse_args()
        payload, code = args.handler(args)
    except CliError as exc:
        payload = output(
            getattr(locals().get("args"), "label", "parse"),
            status="error",
            error={
                "code": exc.error_code,
                "message": exc.message,
                "details": exc.details,
            },
        )
        code = exc.exit_code
    except Exception:
        payload = output(
            getattr(locals().get("args"), "label", "unknown"),
            status="error",
            error={"code": "internal_error", "message": "Backtest Tool 發生未預期錯誤", "details": {}},
        )
        code = 6
    print(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
