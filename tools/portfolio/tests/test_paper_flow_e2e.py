"""TMF Experimental Paper 的跨 Tool 離線 E2E。

這不是用手寫 Proposal 假裝 Portfolio 已驗證，而是把 Portfolio CLI 產生的
不可變 Proposal 直接交給 Risk 與 Paper Broker。全程只使用臨時Workspace，
不登入券商、不建立 Simulation 或 Live 委託。
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import tempfile
import unittest
from argparse import Namespace
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import yaml


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
TAIPEI = ZoneInfo("Asia/Taipei")


def load_module(name: str, relative_path: str):
    spec = importlib.util.spec_from_file_location(name, REPOSITORY_ROOT / relative_path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PORTFOLIO = load_module("paper_flow_portfolio", "tools/portfolio/bin/portfolio.py")
RISK = load_module("paper_flow_risk", "tools/risk/bin/risk.py")
BROKER = load_module("paper_flow_broker", "tools/broker/bin/broker.py")


def write_yaml(path: Path, value: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(yaml.safe_dump(value, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def write_json(path: Path, value: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    return path


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class ExperimentalPaperFlowE2ETests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.originals = {
            "portfolio_decisions": PORTFOLIO.DECISION_ROOT,
            "portfolio_proposals": PORTFOLIO.RISK_PROPOSAL_ROOT,
            "risk_root": RISK.REPOSITORY_ROOT,
            "risk_policy": RISK.POLICY_PATH,
            "risk_decisions": RISK.DECISION_ROOT,
            "risk_authorizations": RISK.AUTHORIZATION_ROOT,
            "risk_simulation_capital": RISK.SIMULATION_CAPITAL_ROOT,
            "risk_stress": RISK.STRESS_ROOT,
        }
        PORTFOLIO.DECISION_ROOT = self.root / "workspace" / "portfolio" / "decisions"
        PORTFOLIO.RISK_PROPOSAL_ROOT = self.root / "workspace" / "risk" / "proposals"
        copied_policy = self.root / "rules" / "risk-policy-1.3.0.yaml"
        copied_policy.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPOSITORY_ROOT / "rules" / "risk-policy-1.3.0.yaml", copied_policy)
        RISK.REPOSITORY_ROOT = self.root
        RISK.POLICY_PATH = copied_policy
        RISK.DECISION_ROOT = self.root / "workspace" / "risk" / "decisions"
        RISK.AUTHORIZATION_ROOT = self.root / "workspace" / "execution" / "authorizations"
        RISK.SIMULATION_CAPITAL_ROOT = self.root / "workspace" / "risk" / "simulation-capital"
        RISK.STRESS_ROOT = self.root / "workspace" / "risk" / "stress"

    def tearDown(self):
        PORTFOLIO.DECISION_ROOT = self.originals["portfolio_decisions"]
        PORTFOLIO.RISK_PROPOSAL_ROOT = self.originals["portfolio_proposals"]
        RISK.REPOSITORY_ROOT = self.originals["risk_root"]
        RISK.POLICY_PATH = self.originals["risk_policy"]
        RISK.DECISION_ROOT = self.originals["risk_decisions"]
        RISK.AUTHORIZATION_ROOT = self.originals["risk_authorizations"]
        RISK.SIMULATION_CAPITAL_ROOT = self.originals["risk_simulation_capital"]
        RISK.STRESS_ROOT = self.originals["risk_stress"]
        self.temporary.cleanup()

    def make_flow_inputs(self, *, strategy_flat_proven: bool = True):
        policy_path = self.root / "rules" / "risk-policy-1.3.0.yaml"
        context = write_yaml(
            self.root / "workspace" / "context" / "tmf-paper-e2e.yaml",
            {
                "context_id": "experimental-paper-tmf-intraday",
                "version": "e2e",
                "task_id": "experimental-paper-tmf-intraday",
                "mode": "paper",
                "status": "active",
                "test_only": True,
                "paper_trading_approved": True,
                "live_trading_approved": False,
                "products": ["TMF"],
                "approved_execution_profiles": ["tx-to-tmf:1.0.0"],
                "execution_authorization_ttl_minutes": 5,
                "paper_account": {"initial_equity": 200000},
                "risk_policy": {
                    "id": "taiwan-futures-mandate-risk",
                    "version": "1.3.0",
                    "path": "rules/risk-policy-1.3.0.yaml",
                    "sha256": sha256(policy_path),
                },
                "risk": {
                    "max_contracts_per_order": 1,
                    "max_total_contracts": 1,
                    "max_planned_loss_per_trade": 4000,
                    "daily_new_risk_stop": 10000,
                    "max_daily_loss": 15000,
                    "daily_major_anomaly_loss": 20000,
                    "drawdown_warning": 20000,
                    "drawdown_de_risk": 30000,
                    "max_peak_to_trough_drawdown": 40000,
                    "point_value_twd": 10,
                    "round_trip_cost_buffer_twd": 80,
                    "max_margin_utilization": 0.40,
                    "max_snapshot_age_minutes": 15,
                },
                "execution": {"opening_price_type": "LMT", "same_day_close_required": True},
                "strategy": {"end_of_day_flat_required": strategy_flat_proven},
                "strategies": [
                    {
                        "id": "tmf-prior-day-carry-intraday",
                        "version": "0.1.0",
                        "end_of_day_flat_required": strategy_flat_proven,
                    }
                ],
                "permissions": {"prohibited_actions": []},
            },
        )
        snapshot = write_json(
            self.root / "workspace" / "risk" / "snapshots" / "opening.json",
            {
                "snapshot_id": "broker-paper-opening",
                "source_tool": "broker",
                "verified": True,
                "environment": "paper",
                "paper": True,
                "production_accessed": False,
                "task_id": "experimental-paper-tmf-intraday",
                "as_of": datetime.now(TAIPEI).isoformat(),
                "available_margin": 200000,
                "equity": 200000,
                "reserved_margin": 0,
                "account_high_water_mark": 200000,
                "current_total_contracts": 0,
                "daily_realized_pnl": 0,
                "daily_unrealized_pnl": 0,
                "active_stop_conditions": [],
            },
        )
        regime = write_json(
            self.root / "workspace" / "market" / "regime.json",
            {
                "as_of": "2026-07-29",
                "product": "TX",
                "direction": "Bull",
                "volatility": "High",
                "confidence": 0.90,
                "final_decider": "Market Agent",
            },
        )
        signal = write_json(
            self.root / "workspace" / "signals" / "signal.json",
            {
                "signal_id": "sig-tmf-paper-e2e",
                "as_of": "2026-07-29",
                "data_product": "TX",
                "purpose": "paper",
                "strategy_id": "tmf-prior-day-carry-intraday",
                "strategy_version": "0.1.0",
                "strategy_stage": "experimental_paper",
                "effective_signal": "long",
                "portfolio_eligible": True,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
            },
        )
        agent_decision = write_yaml(
            self.root / "workspace" / "portfolio" / "agent-decision.yaml",
            {
                "decision_schema_version": 2,
                "task_id": "experimental-paper-tmf-intraday",
                "as_of": "2026-07-29",
                "mode": "paper",
                "signal_product": "TX",
                "product": "TMF",
                "execution_profile": {
                    "id": "tx-to-tmf",
                    "version": "1.0.0",
                    "artifact": str(
                        write_yaml(
                            self.root / "workspace" / "execution" / "tx-to-tmf.yaml",
                            {
                                "execution_profile_id": "tx-to-tmf",
                                "version": "1.0.0",
                                "status": "validated_for_paper_planning",
                                "signal_product": "TX",
                                "execution_product": "TMF",
                                "eligible_strategies": [
                                    {
                                        "strategy_id": "tmf-prior-day-carry-intraday",
                                        "version": "0.1.0",
                                    }
                                ],
                                "governance": {
                                    "execution_validation_required": True,
                                    "paper_use_requires_human_approval": True,
                                },
                            },
                        )
                    ),
                    "sha256": sha256(self.root / "workspace" / "execution" / "tx-to-tmf.yaml"),
                },
                "decision": "orders",
                "market_regime": {"artifact": str(regime), "sha256": sha256(regime)},
                "signals": [{"artifact": str(signal), "sha256": sha256(signal)}],
                "reason_codes": ["e2e_eligible_signal"],
                "rationale": "僅供離線跨Tool驗證，不是投資建議。",
                "reassessment_conditions": ["訊號、行情、風險或對帳任一無法驗證"],
                "account_snapshot": str(snapshot),
                "orders": [
                    {
                        "signal_id": "sig-tmf-paper-e2e",
                        "contract": "TMFR1",
                        "action": "Buy",
                        "position_effect": "Open",
                        "quantity": 1,
                        "price_type": "LMT",
                        "price": 45000,
                        "time_in_force": "ROD",
                        "estimated_margin": 31800,
                        "planned_loss_twd": 4000,
                        "protective_stop_price": 44608,
                        "invalidation_conditions": ["觸及保護性停損", "訊號失效"],
                    }
                ],
            },
        )
        return context, snapshot, agent_decision

    def market_evidence(self):
        return write_json(
            self.root / "workspace" / "runs" / "market-summary.json",
            {
                "schema_version": "1",
                "tool": "market",
                "command": "summary",
                "run_id": "market-paper-e2e",
                "timestamp": datetime.now(TAIPEI).isoformat(),
                "status": "ok",
                "data": {
                    "product": "TMF",
                    "date": datetime.now(TAIPEI).date().isoformat(),
                    "requested_session": "day",
                    "session_complete": True,
                    "front_contract": "202608",
                    "sessions": {
                        "position": {
                            "open": 45010,
                            "high": 45100,
                            "low": 44900,
                            "close": 45020,
                            "settlement_price": 45000,
                        }
                    },
                },
                "evidence": [],
                "warnings": [],
                "error": None,
            },
        )

    def test_tmf_day_paper_flow_portfolio_to_risk_to_broker_to_flatten(self):
        context, _, agent_decision = self.make_flow_inputs(strategy_flat_proven=True)
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        proposal = Path(portfolio["data"]["risk_proposals"][0]["path"])
        proposal_value = json.loads(proposal.read_text(encoding="utf-8"))
        self.assertEqual(
            proposal_value["risk_qualification"]["overnight_position"], False
        )
        risk, risk_code = RISK.command_evaluate(
            Namespace(context=str(context), proposal=str(proposal), dry_run=False)
        )
        self.assertEqual(risk_code, 0)
        authorization_path = self.root / "workspace" / "execution" / "authorizations" / "e2e.json"
        authorization, authorization_code = RISK.command_authorize_execution(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                decision=risk["data"]["artifact"],
                output=str(authorization_path),
                dry_run=False,
            )
        )
        self.assertEqual(authorization_code, 0)
        self.assertTrue(authorization["data"]["authorized"])
        submit, submit_code = BROKER.command_execution_submit(
            Namespace(
                context=str(context),
                authorization=str(authorization_path),
                client_order_id="paper-e2e-001",
                dry_run=False,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
        )
        market = self.market_evidence()
        settled, settle_code = BROKER.command_paper_settle(
            Namespace(context=str(context), client_order_id="paper-e2e-001", market_evidence=str(market), dry_run=False)
        )
        monitored, monitor_code = BROKER.command_paper_monitor_stops(
            Namespace(context=str(context), market_evidence=str(market), dry_run=False)
        )
        closed, close_code = BROKER.command_paper_close_eod(
            Namespace(context=str(context), market_evidence=str(market), dry_run=False)
        )
        final_snapshot = self.root / "workspace" / "risk" / "snapshots" / "final.json"
        snapshot, snapshot_code = BROKER.command_paper_snapshot(
            Namespace(context=str(context), market_evidence=str(market), output=str(final_snapshot), dry_run=False)
        )
        monitored_risk, risk_monitor_code = RISK.command_monitor(
            Namespace(context=str(context), positions=str(final_snapshot), dry_run=False)
        )
        self.assertEqual(
            (submit_code, settle_code, monitor_code, close_code, snapshot_code, risk_monitor_code),
            (0, 0, 0, 0, 0, 0),
        )
        self.assertEqual(submit["data"]["state"], "submitted")
        self.assertEqual(settled["data"]["state"], "filled")
        self.assertEqual(monitored["data"]["triggered_count"], 0)
        self.assertEqual(closed["data"]["flattened_count"], 1)
        self.assertEqual(snapshot["data"]["current_total_contracts"], 0)
        self.assertEqual(monitored_risk["data"]["decision"], "approved")
        for payload in (submit, settled, monitored, closed, snapshot):
            self.assertFalse(payload["data"]["production_accessed"])

    def test_unproven_same_day_flat_contract_is_rejected_before_authorization(self):
        context, _, agent_decision = self.make_flow_inputs(strategy_flat_proven=False)
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        proposal = Path(portfolio["data"]["risk_proposals"][0]["path"])
        proposal_value = json.loads(proposal.read_text(encoding="utf-8"))
        self.assertNotIn("risk_qualification", proposal_value)
        risk, risk_code = RISK.command_evaluate(
            Namespace(context=str(context), proposal=str(proposal), dry_run=False)
        )
        self.assertEqual(risk_code, 5)
        self.assertEqual(risk["data"]["decision"], "rejected")
        authorization_path = self.root / "workspace" / "execution" / "authorizations" / "must-not-exist.json"
        authorization, authorization_code = RISK.command_authorize_execution(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                decision=risk["data"]["artifact"],
                output=str(authorization_path),
                dry_run=False,
            )
        )
        self.assertEqual(authorization_code, 5)
        self.assertFalse(authorization["data"]["authorized"])
        self.assertFalse(authorization_path.exists())
        self.assertFalse((self.root / "workspace" / "broker" / "executions").exists())


if __name__ == "__main__":
    unittest.main()
