"""Portfolio CLI 的證據、權限與不可變性測試。"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "portfolio.py"
SPEC = importlib.util.spec_from_file_location("portfolio_cli", MODULE_PATH)
assert SPEC and SPEC.loader
PORTFOLIO = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(PORTFOLIO)


def write(path: Path, value: dict) -> tuple[Path, str]:
    if path.suffix == ".json":
        path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    else:
        path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path, hashlib.sha256(path.read_bytes()).hexdigest()


def fixtures(root: Path, *, mode: str = "simulation", eligible: bool = False, signal_value: str = "flat"):
    context_path, _ = write(
        root / "context.yaml",
        {
            "task_id": "portfolio-test",
            "mode": mode,
            "status": "active",
            "test_only": True,
            "live_trading_approved": False,
            "products": ["TX"],
            "permissions": {"prohibited_actions": []},
        },
    )
    regime_path, regime_hash = write(
        root / "regime.json",
        {
            "as_of": "2026-07-24",
            "product": "TX",
            "direction": "Bull",
            "volatility": "High",
            "confidence": 0.84,
            "final_decider": "Market Agent",
        },
    )
    signal_path, signal_hash = write(
        root / "signal.json",
        {
            "signal_id": "sig-test",
            "as_of": "2026-07-24",
            "data_product": "TX",
            "purpose": "paper",
            "strategy_id": "tx-test",
            "strategy_version": "1.0.0",
            "strategy_stage": "paper",
            "effective_signal": signal_value,
            "portfolio_eligible": eligible,
            "portfolio_decision": False,
            "risk_approved": False,
            "execution_authorized": False,
        },
    )
    return context_path, (regime_path, regime_hash), (signal_path, signal_hash)


class PortfolioCliTest(unittest.TestCase):
    def setUp(self):
        self.original_decision_root = PORTFOLIO.DECISION_ROOT
        self.original_alignment_root = PORTFOLIO.ALIGNMENT_ROOT
        self.original_risk_root = PORTFOLIO.RISK_PROPOSAL_ROOT

    def tearDown(self):
        PORTFOLIO.DECISION_ROOT = self.original_decision_root
        PORTFOLIO.ALIGNMENT_ROOT = self.original_alignment_root
        PORTFOLIO.RISK_PROPOSAL_ROOT = self.original_risk_root

    def test_cash_decision_is_recorded_without_risk_proposal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            PORTFOLIO.DECISION_ROOT = root / "decisions"
            PORTFOLIO.RISK_PROPOSAL_ROOT = root / "proposals"
            context, regime, signal = fixtures(root)
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "simulation",
                    "product": "TX",
                    "decision": "cash",
                    "market_regime": {"artifact": str(regime[0]), "sha256": regime[1]},
                    "signals": [{"artifact": str(signal[0]), "sha256": signal[1]}],
                    "reason_codes": ["signal_flat"],
                    "rationale": "凍結訊號為現金。",
                    "reassessment_conditions": ["下一個完整交易日"],
                    "orders": [],
                },
            )
            payload, code = PORTFOLIO.command_record(
                Namespace(decision=str(decision_path), context=str(context), dry_run=False)
            )
            self.assertEqual(code, 0)
            self.assertEqual(payload["data"]["decision"], "cash")
            self.assertEqual(payload["data"]["risk_ready_proposal_count"], 0)
            self.assertTrue(Path(payload["data"]["artifact"]).is_file())

    def test_order_rejects_ineligible_signal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            context, regime, signal = fixtures(root, eligible=False, signal_value="long")
            snapshot, _ = write(root / "snapshot.json", {"verified": True})
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "simulation",
                    "product": "TX",
                    "decision": "orders",
                    "market_regime": {"artifact": str(regime[0]), "sha256": regime[1]},
                    "signals": [{"artifact": str(signal[0]), "sha256": signal[1]}],
                    "reason_codes": ["eligible_signal"],
                    "rationale": "測試",
                    "reassessment_conditions": ["訊號失效"],
                    "account_snapshot": str(snapshot),
                    "orders": [
                        {
                            "signal_id": "sig-test",
                            "contract": "TXFR1",
                            "action": "Buy",
                            "position_effect": "Open",
                            "quantity": 1,
                            "price_type": "LMT",
                            "price": 45000,
                            "time_in_force": "ROD",
                            "estimated_margin": 300000,
                            "invalidation_conditions": ["訊號轉平"],
                        }
                    ],
                },
            )
            with self.assertRaises(PORTFOLIO.CliError) as error:
                PORTFOLIO.command_record(
                    Namespace(decision=str(decision_path), context=str(context), dry_run=True)
                )
            self.assertEqual(error.exception.error_code, "signal_not_portfolio_eligible")

    def test_eligible_order_creates_risk_ready_but_unapproved_proposal(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            PORTFOLIO.DECISION_ROOT = root / "decisions"
            PORTFOLIO.RISK_PROPOSAL_ROOT = root / "proposals"
            context, regime, signal = fixtures(root, eligible=True, signal_value="long")
            snapshot, _ = write(root / "snapshot.json", {"verified": True})
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "simulation",
                    "product": "TX",
                    "decision": "orders",
                    "market_regime": {"artifact": str(regime[0]), "sha256": regime[1]},
                    "signals": [{"artifact": str(signal[0]), "sha256": signal[1]}],
                    "reason_codes": ["eligible_signal"],
                    "rationale": "測試",
                    "reassessment_conditions": ["訊號失效"],
                    "account_snapshot": str(snapshot),
                    "orders": [
                        {
                            "signal_id": "sig-test",
                            "contract": "TXFR1",
                            "action": "Buy",
                            "position_effect": "Open",
                            "quantity": 1,
                            "price_type": "LMT",
                            "price": 45000,
                            "time_in_force": "ROD",
                            "estimated_margin": 300000,
                            "invalidation_conditions": ["訊號轉平"],
                        }
                    ],
                },
            )
            payload, code = PORTFOLIO.command_record(
                Namespace(decision=str(decision_path), context=str(context), dry_run=False)
            )
            self.assertEqual(code, 0)
            proposal_path = Path(payload["data"]["risk_proposals"][0]["path"])
            proposal = json.loads(proposal_path.read_text(encoding="utf-8"))
            self.assertFalse(proposal["risk_approved"])
            self.assertFalse(proposal["execution_authorized"])

    def test_hash_mismatch_fails_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            context, regime, _ = fixtures(root)
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "simulation",
                    "product": "TX",
                    "decision": "cash",
                    "market_regime": {"artifact": str(regime[0]), "sha256": "0" * 64},
                    "signals": [],
                    "reason_codes": ["no_signal"],
                    "rationale": "測試",
                    "reassessment_conditions": ["新資料"],
                    "orders": [],
                },
            )
            with self.assertRaises(PORTFOLIO.CliError) as error:
                PORTFOLIO.command_record(
                    Namespace(decision=str(decision_path), context=str(context), dry_run=True)
                )
            self.assertEqual(error.exception.error_code, "evidence_hash_mismatch")

    def test_schema_v2_maps_tx_signal_to_human_approved_tmf_execution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            PORTFOLIO.DECISION_ROOT = root / "decisions"
            PORTFOLIO.RISK_PROPOSAL_ROOT = root / "proposals"
            context, regime, signal = fixtures(
                root,
                mode="paper",
                eligible=True,
                signal_value="long",
            )
            context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
            context_value["products"] = ["TMF"]
            context_value["approved_execution_profiles"] = ["tx-to-tmf:1.0.0"]
            context_value["execution"] = {"same_day_close_required": True}
            context_value["strategies"] = [
                {
                    "id": "tx-test",
                    "version": "1.0.0",
                    "end_of_day_flat_required": True,
                }
            ]
            write(context, context_value)
            profile_path, profile_hash = write(
                root / "profile.yaml",
                {
                    "execution_profile_id": "tx-to-tmf",
                    "version": "1.0.0",
                    "status": "validated_for_paper_planning",
                    "signal_product": "TX",
                    "execution_product": "TMF",
                    "eligible_strategies": [
                        {"strategy_id": "tx-test", "version": "1.0.0"}
                    ],
                    "governance": {
                        "execution_validation_required": True,
                        "paper_use_requires_human_approval": True,
                    },
                },
            )
            snapshot, _ = write(root / "snapshot.json", {"verified": True})
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 2,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "paper",
                    "signal_product": "TX",
                    "product": "TMF",
                    "execution_profile": {
                        "id": "tx-to-tmf",
                        "version": "1.0.0",
                        "artifact": str(profile_path),
                        "sha256": profile_hash,
                    },
                    "decision": "orders",
                    "market_regime": {"artifact": str(regime[0]), "sha256": regime[1]},
                    "signals": [{"artifact": str(signal[0]), "sha256": signal[1]}],
                    "reason_codes": ["mapped_execution"],
                    "rationale": "以 TMF 執行已驗證 TX 訊號。",
                    "reassessment_conditions": ["訊號失效"],
                    "account_snapshot": str(snapshot),
                    "orders": [
                        {
                            "signal_id": "sig-test",
                            "contract": "TMFR1",
                            "action": "Buy",
                            "position_effect": "Open",
                            "quantity": 1,
                            "price_type": "LMT",
                            "price": 45000,
                            "time_in_force": "ROD",
                            "estimated_margin": 31800,
                            "planned_loss_twd": 4000,
                            "protective_stop_price": 44600,
                            "invalidation_conditions": ["訊號轉平", "觸及保護性停損"],
                        }
                    ],
                },
            )

            payload, code = PORTFOLIO.command_record(
                Namespace(decision=str(decision_path), context=str(context), dry_run=False)
            )
            proposal = json.loads(
                Path(payload["data"]["risk_proposals"][0]["path"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(code, 0)
        self.assertEqual(proposal["order"]["product"], "TMF")
        self.assertEqual(proposal["signal_product"], "TX")
        self.assertEqual(proposal["order"]["planned_loss_twd"], 4000)
        self.assertEqual(proposal["execution_profile"]["id"], "tx-to-tmf")
        self.assertEqual(
            proposal["risk_qualification"],
            {
                "overnight_position": False,
                "weekend_position": False,
                "basis": {
                    "context_same_day_close_required": True,
                    "strategy_end_of_day_flat_required": True,
                },
            },
        )

    def test_unproven_holding_period_is_omitted_for_risk_to_fail_closed(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            PORTFOLIO.DECISION_ROOT = root / "decisions"
            PORTFOLIO.RISK_PROPOSAL_ROOT = root / "proposals"
            context, regime, signal = fixtures(
                root,
                mode="paper",
                eligible=True,
                signal_value="long",
            )
            context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
            context_value["execution"] = {"same_day_close_required": True}
            context_value["strategies"] = [
                {
                    "id": "tx-test",
                    "version": "1.0.0",
                    "end_of_day_flat_required": False,
                }
            ]
            write(context, context_value)
            snapshot, _ = write(root / "snapshot.json", {"verified": True})
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "paper",
                    "product": "TX",
                    "decision": "orders",
                    "market_regime": {"artifact": str(regime[0]), "sha256": regime[1]},
                    "signals": [{"artifact": str(signal[0]), "sha256": signal[1]}],
                    "reason_codes": ["eligible_signal"],
                    "rationale": "持倉期間未能由策略資格證明。",
                    "reassessment_conditions": ["補足策略資格"],
                    "account_snapshot": str(snapshot),
                    "orders": [
                        {
                            "signal_id": "sig-test",
                            "contract": "TXFR1",
                            "action": "Buy",
                            "position_effect": "Open",
                            "quantity": 1,
                            "price_type": "LMT",
                            "price": 45000,
                            "time_in_force": "ROD",
                            "estimated_margin": 300000,
                            "invalidation_conditions": ["訊號轉平"],
                        }
                    ],
                },
            )
            payload, code = PORTFOLIO.command_record(
                Namespace(decision=str(decision_path), context=str(context), dry_run=False)
            )
            proposal = json.loads(
                Path(payload["data"]["risk_proposals"][0]["path"]).read_text(encoding="utf-8")
            )

        self.assertEqual(code, 0)
        self.assertNotIn("risk_qualification", proposal)

    def test_schema_v2_flat_signal_can_close_verified_position(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            PORTFOLIO.DECISION_ROOT = root / "decisions"
            PORTFOLIO.RISK_PROPOSAL_ROOT = root / "proposals"
            context, regime, signal = fixtures(
                root,
                mode="paper",
                eligible=True,
                signal_value="flat",
            )
            snapshot, _ = write(
                root / "snapshot.json",
                {
                    "source_tool": "broker",
                    "verified": True,
                    "positions": [
                        {
                            "contract": "TXFR1",
                            "direction": "Buy",
                            "quantity": 1,
                        }
                    ],
                },
            )
            decision_path, _ = write(
                root / "decision.yaml",
                {
                    "decision_schema_version": 2,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "paper",
                    "signal_product": "TX",
                    "product": "TX",
                    "decision": "orders",
                    "market_regime": {"artifact": str(regime[0]), "sha256": regime[1]},
                    "signals": [{"artifact": str(signal[0]), "sha256": signal[1]}],
                    "reason_codes": ["signal_flat_exit"],
                    "rationale": "訊號轉平，依實際部位平倉。",
                    "reassessment_conditions": ["下一個完整訊號"],
                    "account_snapshot": str(snapshot),
                    "orders": [
                        {
                            "signal_id": "sig-test",
                            "contract": "TXFR1",
                            "action": "Sell",
                            "position_effect": "Close",
                            "quantity": 1,
                            "price_type": "LMT",
                            "price": 45000,
                            "time_in_force": "ROD",
                            "estimated_margin": 0,
                            "invalidation_conditions": ["已無持倉"],
                        }
                    ],
                },
            )

            payload, code = PORTFOLIO.command_record(
                Namespace(decision=str(decision_path), context=str(context), dry_run=False)
            )
            proposal = json.loads(
                Path(payload["data"]["risk_proposals"][0]["path"]).read_text(
                    encoding="utf-8"
                )
            )

        self.assertEqual(code, 0)
        self.assertEqual(proposal["order"]["position_effect"], "Close")
        self.assertNotIn("protective_stop_price", proposal["order"])

    def test_multi_strategy_alignment_records_agent_cash_conflict_resolution(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            PORTFOLIO.ALIGNMENT_ROOT = root / "alignments"
            context, regime, long_signal = fixtures(
                root,
                eligible=True,
                signal_value="long",
            )
            context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
            context_value["portfolio_constraints"] = {
                "maximum_total_planned_risk_twd": 10000,
                "maximum_total_contracts": 1,
            }
            write(context, context_value)
            short_path, short_hash = write(
                root / "signal-short.json",
                {
                    "signal_id": "sig-short",
                    "as_of": "2026-07-24",
                    "data_product": "TX",
                    "purpose": "paper",
                    "strategy_id": "tx-short-test",
                    "strategy_version": "1.0.0",
                    "strategy_stage": "paper",
                    "effective_signal": "short",
                    "portfolio_eligible": True,
                    "portfolio_decision": False,
                    "risk_approved": False,
                    "execution_authorized": False,
                },
            )
            decision_path, _ = write(
                root / "alignment.yaml",
                {
                    "alignment_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "simulation",
                    "purpose": "research_rehearsal",
                    "execution_product": "TX",
                    "market_regimes": [
                        {
                            "product": "TX",
                            "artifact": str(regime[0]),
                            "sha256": regime[1],
                        }
                    ],
                    "signals": [
                        {
                            "signal_product": "TX",
                            "artifact": str(long_signal[0]),
                            "sha256": long_signal[1],
                        },
                        {
                            "signal_product": "TX",
                            "artifact": str(short_path),
                            "sha256": short_hash,
                        },
                    ],
                    "allocations": [
                        {
                            "signal_id": "sig-test",
                            "disposition": "cash",
                            "planned_risk_budget_twd": 0,
                            "capital_weight": 0,
                            "target_contracts": 0,
                            "reason_codes": ["opposing_signal_conflict"],
                        },
                        {
                            "signal_id": "sig-short",
                            "disposition": "cash",
                            "planned_risk_budget_twd": 0,
                            "capital_weight": 0,
                            "target_contracts": 0,
                            "reason_codes": ["opposing_signal_conflict"],
                        },
                    ],
                    "conflict_resolution": {
                        "detected": True,
                        "result": "cash",
                        "selected_signal_id": None,
                        "rationale": "方向衝突時由Portfolio Agent保留現金。",
                    },
                },
            )
            payload, code = PORTFOLIO.command_align(
                Namespace(
                    decision=str(decision_path),
                    context=str(context),
                    dry_run=False,
                )
            )
            artifact = json.loads(
                Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
            )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["conflict_detected"])
        self.assertEqual(artifact["totals"]["selected_strategies"], 0)
        self.assertEqual(artifact["risk_proposals_created"], 0)

    def test_multi_strategy_alignment_rejects_undeclared_opposing_signals(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            context, regime, long_signal = fixtures(
                root,
                eligible=True,
                signal_value="long",
            )
            context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
            context_value["portfolio_constraints"] = {
                "maximum_total_planned_risk_twd": 10000,
                "maximum_total_contracts": 1,
            }
            write(context, context_value)
            short_path, short_hash = write(
                root / "signal-short.json",
                {
                    "signal_id": "sig-short",
                    "as_of": "2026-07-24",
                    "data_product": "TX",
                    "purpose": "paper",
                    "strategy_id": "tx-short-test",
                    "strategy_version": "1.0.0",
                    "strategy_stage": "paper",
                    "effective_signal": "short",
                    "portfolio_eligible": True,
                    "portfolio_decision": False,
                    "risk_approved": False,
                    "execution_authorized": False,
                },
            )
            decision_path, _ = write(
                root / "alignment.yaml",
                {
                    "alignment_schema_version": 1,
                    "task_id": "portfolio-test",
                    "as_of": "2026-07-24",
                    "mode": "simulation",
                    "purpose": "research_rehearsal",
                    "execution_product": "TX",
                    "market_regimes": [
                        {
                            "product": "TX",
                            "artifact": str(regime[0]),
                            "sha256": regime[1],
                        }
                    ],
                    "signals": [
                        {
                            "signal_product": "TX",
                            "artifact": str(long_signal[0]),
                            "sha256": long_signal[1],
                        },
                        {
                            "signal_product": "TX",
                            "artifact": str(short_path),
                            "sha256": short_hash,
                        },
                    ],
                    "allocations": [
                        {
                            "signal_id": signal_id,
                            "disposition": "cash",
                            "planned_risk_budget_twd": 0,
                            "capital_weight": 0,
                            "target_contracts": 0,
                            "reason_codes": ["conflict"],
                        }
                        for signal_id in ("sig-test", "sig-short")
                    ],
                    "conflict_resolution": {
                        "detected": False,
                        "result": "no_conflict",
                    },
                },
            )
            with self.assertRaises(PORTFOLIO.CliError) as context_error:
                PORTFOLIO.command_align(
                    Namespace(
                        decision=str(decision_path),
                        context=str(context),
                        dry_run=True,
                    )
                )
        self.assertEqual(
            context_error.exception.error_code,
            "signal_conflict_declaration_invalid",
        )


if __name__ == "__main__":
    unittest.main()
