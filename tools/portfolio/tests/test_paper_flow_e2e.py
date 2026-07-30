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
REPORT = load_module("paper_flow_report", "tools/report/bin/report.py")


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
            "risk_automation_binding_selector": RISK.AUTOMATION_RISK_BINDING_SELECTOR,
            "report_root": REPORT.ROOT,
            "report_run_ledger": REPORT.AUTOMATION_RUN_LEDGER_ROOT,
            "report_contract_root": REPORT.AUTOMATION_CONTRACT_ROOT,
            "report_now": REPORT.now,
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
        REPORT.ROOT = self.root
        REPORT.AUTOMATION_RUN_LEDGER_ROOT = (
            self.root / "workspace" / "automation" / "run-ledger"
        )
        REPORT.AUTOMATION_CONTRACT_ROOT = (
            self.root / "workspace" / "automation" / "contracts"
        )
        contract = write_yaml(
            self.root / "workspace" / "automation" / "contracts" / "e2e.yaml",
            {
                "automation_validation_contract_schema_version": 1,
                "contract_id": "paper-e2e",
                "version": "1.0.0",
                "status": "active",
                "timezone": "Asia/Taipei",
                "canary_acceptance": {"minimum_complete_market_cycles": 1},
                "schedules": [
                    {
                        "schedule_id": "day-pre-market",
                        "automation_id": "paper-day-pre",
                        "session": "day",
                        "scheduled_time": "08:15",
                        "cycle_day_offset": 0,
                        "start_deadline_seconds": 600,
                        "terminal_deadline_seconds": 1800,
                        "allowed_outcomes": ["completed"],
                        "new_risk_prerequisites": [],
                    },
                    {
                        "schedule_id": "night-pre-session",
                        "automation_id": "paper-night-pre",
                        "session": "night",
                        "scheduled_time": "14:15",
                        "cycle_day_offset": 0,
                        "start_deadline_seconds": 600,
                        "terminal_deadline_seconds": 2700,
                        "allowed_outcomes": ["completed"],
                        "new_risk_prerequisites": [],
                    },
                    {
                        "schedule_id": "night-entry-state-gate",
                        "automation_id": "paper-night-entry",
                        "session": "night",
                        "scheduled_time": "15:00",
                        "cycle_day_offset": 0,
                        "start_deadline_seconds": 300,
                        "terminal_deadline_seconds": 1800,
                        "allowed_outcomes": ["completed"],
                        "new_risk_prerequisites": ["night-pre-session"],
                    },
                ],
            },
        )
        binding = write_yaml(
            self.root / "rules" / "automation-risk-gate-bindings.yaml",
            {
                "automation_risk_gate_binding_schema_version": 1,
                "policy_id": "automation-risk-gate-bindings",
                "version": "e2e",
                "status": "active",
                "bindings": [
                    {
                        "context_id": "experimental-paper-tmf-intraday",
                        "context_version": "e2e",
                        "task_id": "experimental-paper-tmf-intraday",
                        "mode": "paper",
                        "risk_schedule_id": "day-pre-market",
                        "contract": {
                            "path": "workspace/automation/contracts/e2e.yaml",
                            "sha256": sha256(contract),
                        },
                    },
                    {
                        "context_id": "experimental-paper-tmf-night",
                        "context_version": "e2e-night",
                        "task_id": "experimental-paper-tmf-night",
                        "mode": "paper",
                        "risk_schedule_id": "night-entry-state-gate",
                        "contract": {
                            "path": "workspace/automation/contracts/e2e.yaml",
                            "sha256": sha256(contract),
                        },
                    },
                ],
                "safety": {
                    "gate_control_plane_status_allowed": ["verified_active"],
                    "gate_control_plane_confirmation_required": False,
                },
            },
        )
        selector = write_yaml(
            self.root / "rules" / "active-automation-risk-gate-bindings.yaml",
            {
                "selection_schema_version": 1,
                "policy_id": "automation-risk-gate-bindings",
                "version": "e2e",
                "path": "rules/automation-risk-gate-bindings.yaml",
                "sha256": sha256(binding),
                "status": "active",
            },
        )
        RISK.AUTOMATION_RISK_BINDING_SELECTOR = selector
        REPORT.now = lambda: "2026-07-29T08:15:10+08:00"
        day_start, day_start_code = REPORT.command_automation_run(
            Namespace(
                contract=str(contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                scheduled_at="2026-07-29T08:15:00+08:00",
                phase="start",
                start_record=None,
                outcome=None,
                run_artifact=None,
                gate_record=None,
                new_risk_attempted=False,
            )
        )
        assert day_start_code == 0
        self.day_start = Path(day_start["data"]["artifact"])
        REPORT.now = lambda: "2026-07-29T08:16:00+08:00"
        day_gate, day_gate_code = REPORT.command_automation_gate(
            Namespace(
                contract=str(contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                start_record=day_start["data"]["artifact"],
                control_plane_status="verified_active",
                dependency_record=[],
                new_risk=True,
            )
        )
        assert day_gate_code == 0
        self.automation_gate = Path(day_gate["data"]["artifact"])

        REPORT.now = lambda: "2026-07-29T14:15:10+08:00"
        night_pre_start, night_pre_start_code = REPORT.command_automation_run(
            Namespace(
                contract=str(contract),
                cycle="2026-07-29",
                schedule_id="night-pre-session",
                scheduled_at="2026-07-29T14:15:00+08:00",
                phase="start",
                start_record=None,
                outcome=None,
                run_artifact=None,
                gate_record=None,
                new_risk_attempted=False,
            )
        )
        assert night_pre_start_code == 0
        night_pre_run = write_yaml(
            self.root / "workspace" / "runs" / "night-pre-e2e.yaml",
            {"status": "completed"},
        )
        REPORT.now = lambda: "2026-07-29T14:20:00+08:00"
        night_pre_terminal, night_pre_terminal_code = REPORT.command_automation_run(
            Namespace(
                contract=str(contract),
                cycle="2026-07-29",
                schedule_id="night-pre-session",
                scheduled_at=None,
                phase="terminal",
                start_record=night_pre_start["data"]["artifact"],
                outcome="completed",
                run_artifact=str(night_pre_run),
                gate_record=None,
                new_risk_attempted=False,
                control_plane_status="not_applicable",
            )
        )
        assert night_pre_terminal_code == 0
        REPORT.now = lambda: "2026-07-29T15:00:10+08:00"
        night_entry_start, night_entry_start_code = REPORT.command_automation_run(
            Namespace(
                contract=str(contract),
                cycle="2026-07-29",
                schedule_id="night-entry-state-gate",
                scheduled_at="2026-07-29T15:00:00+08:00",
                phase="start",
                start_record=None,
                outcome=None,
                run_artifact=None,
                gate_record=None,
                new_risk_attempted=False,
            )
        )
        assert night_entry_start_code == 0
        self.night_entry_start = Path(night_entry_start["data"]["artifact"])
        REPORT.now = lambda: "2026-07-29T15:01:00+08:00"
        night_gate, night_gate_code = REPORT.command_automation_gate(
            Namespace(
                contract=str(contract),
                cycle="2026-07-29",
                schedule_id="night-entry-state-gate",
                start_record=night_entry_start["data"]["artifact"],
                control_plane_status="verified_active",
                dependency_record=[night_pre_terminal["data"]["artifact"]],
                new_risk=True,
            )
        )
        assert night_gate_code == 0
        self.night_automation_gate = Path(night_gate["data"]["artifact"])

    def tearDown(self):
        PORTFOLIO.DECISION_ROOT = self.originals["portfolio_decisions"]
        PORTFOLIO.RISK_PROPOSAL_ROOT = self.originals["portfolio_proposals"]
        RISK.REPOSITORY_ROOT = self.originals["risk_root"]
        RISK.POLICY_PATH = self.originals["risk_policy"]
        RISK.DECISION_ROOT = self.originals["risk_decisions"]
        RISK.AUTHORIZATION_ROOT = self.originals["risk_authorizations"]
        RISK.SIMULATION_CAPITAL_ROOT = self.originals["risk_simulation_capital"]
        RISK.STRESS_ROOT = self.originals["risk_stress"]
        RISK.AUTOMATION_RISK_BINDING_SELECTOR = self.originals[
            "risk_automation_binding_selector"
        ]
        REPORT.ROOT = self.originals["report_root"]
        REPORT.AUTOMATION_RUN_LEDGER_ROOT = self.originals["report_run_ledger"]
        REPORT.AUTOMATION_CONTRACT_ROOT = self.originals["report_contract_root"]
        REPORT.now = self.originals["report_now"]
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

    def make_night_flow_inputs(self):
        context, snapshot, agent_decision = self.make_flow_inputs(
            strategy_flat_proven=True
        )
        strategy_id = "tmf-day-price-shock-night-reversal"
        context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
        context_value.update(
            {
                "context_id": "experimental-paper-tmf-night",
                "version": "e2e-night",
                "task_id": "experimental-paper-tmf-night",
                "sessions": ["night"],
                "session_definition": {
                    "mandatory_flat_start": "04:55",
                    "session_close": "05:00",
                    "post_session_position_allowed": False,
                    "weekend_position_allowed": False,
                },
                "strategy": {
                    "id": strategy_id,
                    "version": "0.1.0",
                    "end_of_session_flat_required": True,
                    "mandatory_flat_time": "05:00",
                    "post_session_position_allowed": False,
                    "weekend_position_allowed": False,
                },
                "execution": {
                    "opening_price_type": "LMT",
                    "same_session_close_required": True,
                },
            }
        )
        context_value.pop("strategies", None)
        context_value["paper_account"].update(
            {
                "account_scope": "shared_day_and_night_paper",
                "aggregate_task_ids": [
                    "experimental-paper-tmf-intraday",
                    "experimental-paper-tmf-night",
                ],
            }
        )
        paper_policy = REPOSITORY_ROOT / "rules" / "paper-broker-policy-tmf-1.2.0.yaml"
        context_value["paper_broker_policy"] = {
            "id": "taiwan-futures-paper-broker-tmf",
            "version": "1.2.0",
            "path": "rules/paper-broker-policy-tmf-1.2.0.yaml",
            "sha256": sha256(paper_policy),
        }
        write_yaml(context, context_value)

        snapshot_value = json.loads(snapshot.read_text(encoding="utf-8"))
        snapshot_value["task_id"] = "experimental-paper-tmf-night"
        write_json(snapshot, snapshot_value)

        decision_value = yaml.safe_load(agent_decision.read_text(encoding="utf-8"))
        decision_value["task_id"] = "experimental-paper-tmf-night"
        signal_path = Path(decision_value["signals"][0]["artifact"])
        signal_value = json.loads(signal_path.read_text(encoding="utf-8"))
        signal_value["strategy_id"] = strategy_id
        write_json(signal_path, signal_value)
        decision_value["signals"][0]["sha256"] = sha256(signal_path)
        profile_path = Path(decision_value["execution_profile"]["artifact"])
        profile_value = yaml.safe_load(profile_path.read_text(encoding="utf-8"))
        profile_value["eligible_strategies"] = [
            {"strategy_id": strategy_id, "version": "0.1.0"}
        ]
        write_yaml(profile_path, profile_value)
        decision_value["execution_profile"]["sha256"] = sha256(profile_path)
        write_yaml(agent_decision, decision_value)
        return context, snapshot, agent_decision

    def market_evidence(self, *, session: str = "day"):
        return write_json(
            self.root / "workspace" / "runs" / f"market-summary-{session}.json",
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
                    "requested_session": session,
                    "session_complete": True,
                    "front_contract": "202608",
                    "sessions": {
                        ("position" if session == "day" else "after_market"): {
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
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=str(self.automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(risk_code, 0)
        authorization_path = self.root / "workspace" / "execution" / "authorizations" / "e2e.json"
        authorization, authorization_code = RISK.command_authorize_execution(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                decision=risk["data"]["artifact"],
                output=str(authorization_path),
                automation_gate=str(self.automation_gate),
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

    def test_day_cash_short_circuits_before_risk_and_broker(self):
        context, _, agent_decision = self.make_flow_inputs(strategy_flat_proven=True)
        decision_value = yaml.safe_load(agent_decision.read_text(encoding="utf-8"))
        decision_value["decision"] = "cash"
        decision_value["orders"] = []
        decision_value["reason_codes"] = ["offline_day_cash_scenario"]
        write_yaml(agent_decision, decision_value)
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        self.assertEqual(portfolio["data"]["decision"], "cash")
        self.assertEqual(portfolio["data"]["risk_proposals"], [])
        self.assertFalse((self.root / "workspace" / "broker" / "executions").exists())
        self.assertFalse(
            (self.root / "workspace" / "execution" / "authorizations").exists()
        )

    def test_night_cash_short_circuits_before_risk_and_broker(self):
        context, _, agent_decision = self.make_night_flow_inputs()
        decision_value = yaml.safe_load(agent_decision.read_text(encoding="utf-8"))
        decision_value["decision"] = "cash"
        decision_value["orders"] = []
        decision_value["reason_codes"] = ["offline_night_cash_scenario"]
        write_yaml(agent_decision, decision_value)
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        self.assertEqual(portfolio["data"]["decision"], "cash")
        self.assertEqual(portfolio["data"]["risk_proposals"], [])
        self.assertFalse((self.root / "workspace" / "broker" / "executions").exists())
        self.assertFalse(
            (self.root / "workspace" / "execution" / "authorizations").exists()
        )

    def test_paper_submit_response_loss_recovers_by_status_reconcile_and_idempotent_replay(self):
        context, _, agent_decision = self.make_flow_inputs(strategy_flat_proven=True)
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        proposal = Path(portfolio["data"]["risk_proposals"][0]["path"])
        risk, risk_code = RISK.command_evaluate(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=str(self.automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(risk_code, 0)
        authorization_path = (
            self.root
            / "workspace"
            / "execution"
            / "authorizations"
            / "response-loss-e2e.json"
        )
        authorization, authorization_code = RISK.command_authorize_execution(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                decision=risk["data"]["artifact"],
                output=str(authorization_path),
                automation_gate=str(self.automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(authorization_code, 0)
        self.assertTrue(authorization["data"]["authorized"])

        # 第一次送出已成功寫入 Broker Execution Chain，但呼叫端假設回應遺失。
        client_order_id = "paper-response-loss-e2e-001"
        first, first_code = BROKER.command_execution_submit(
            Namespace(
                context=str(context),
                authorization=str(authorization_path),
                client_order_id=client_order_id,
                dry_run=False,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
        )
        self.assertEqual(first_code, 0)
        request_path = Path(first["data"]["request"])
        execution_dir = request_path.parent
        initial_events = sorted((execution_dir / "events").glob("*.json"))
        self.assertEqual(len(initial_events), 1)

        # 復原程序不得盲目重送：先讀本機狀態，再對帳完整鏈。
        status, status_code = BROKER.command_execution_status(
            Namespace(
                context=str(context),
                client_order_id=client_order_id,
                refresh=False,
            )
        )
        reconciled, reconcile_code = BROKER.command_execution_reconcile(
            Namespace(
                context=str(context),
                client_order_id=client_order_id,
                refresh=False,
            )
        )
        replay, replay_code = BROKER.command_execution_submit(
            Namespace(
                context=str(context),
                authorization=str(authorization_path),
                client_order_id=client_order_id,
                dry_run=False,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
        )
        self.assertEqual((status_code, reconcile_code, replay_code), (0, 0, 0))
        self.assertEqual(status["data"]["state"], "submitted")
        self.assertTrue(reconciled["data"]["matched"])
        self.assertTrue(reconciled["data"]["external_state_verified"])
        self.assertTrue(replay["data"]["idempotent_replay"])
        self.assertFalse(replay["data"]["order_resent"])
        self.assertEqual(replay["data"]["request_sha256"], first["data"]["request_sha256"])
        self.assertEqual(
            replay["data"]["last_event_sha256"],
            first["data"]["event_sha256"],
        )
        self.assertEqual(
            sorted((execution_dir / "events").glob("*.json")),
            initial_events,
        )
        self.assertEqual(len(list(execution_dir.glob("request.json"))), 1)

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
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=str(self.automation_gate),
                dry_run=False,
            )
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
                automation_gate=str(self.automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(authorization_code, 5)
        self.assertFalse(authorization["data"]["authorized"])
        self.assertFalse(authorization_path.exists())
        self.assertFalse((self.root / "workspace" / "broker" / "executions").exists())

    def test_missing_or_wrong_cycle_automation_gate_is_fail_closed(self):
        context, _, agent_decision = self.make_flow_inputs(strategy_flat_proven=True)
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        proposal = Path(portfolio["data"]["risk_proposals"][0]["path"])

        missing, missing_code = RISK.command_evaluate(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=None,
                dry_run=False,
            )
        )
        self.assertEqual(missing_code, 5)
        missing_check = next(
            item
            for item in missing["data"]["checks"]
            if item["rule"] == "automation_gate_required_and_valid"
        )
        self.assertEqual(missing_check["status"], "failed")
        self.assertEqual(missing_check["actual"]["error"], "automation_gate_missing")

        wrong_cycle_gate = (
            self.root
            / "workspace"
            / "automation"
            / "run-ledger"
            / "2026-07-28"
            / "day-pre-market"
            / "wrong-cycle-gate.json"
        )
        wrong_cycle_value = json.loads(
            self.automation_gate.read_text(encoding="utf-8")
        )
        wrong_cycle_value["cycle"] = "2026-07-28"
        write_json(wrong_cycle_gate, wrong_cycle_value)
        wrong, wrong_code = RISK.command_evaluate(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=str(wrong_cycle_gate),
                dry_run=False,
            )
        )
        self.assertEqual(wrong_code, 5)
        wrong_check = next(
            item
            for item in wrong["data"]["checks"]
            if item["rule"] == "automation_gate_required_and_valid"
        )
        self.assertEqual(wrong_check["status"], "failed")
        self.assertEqual(
            wrong_check["actual"]["error"],
            "automation_gate_contract_or_state_invalid",
        )

        approved, approved_code = RISK.command_evaluate(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=str(self.automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(approved_code, 0)
        authorization_path = (
            self.root
            / "workspace"
            / "execution"
            / "authorizations"
            / "wrong-gate-must-not-exist.json"
        )
        authorization, authorization_code = RISK.command_authorize_execution(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                decision=approved["data"]["artifact"],
                output=str(authorization_path),
                automation_gate=str(wrong_cycle_gate),
                dry_run=False,
            )
        )
        self.assertEqual(authorization_code, 5)
        self.assertFalse(authorization["data"]["authorized"])
        self.assertFalse(authorization_path.exists())

    def test_tmf_night_paper_flow_uses_gate_and_flattens_before_session_close(self):
        context, _, agent_decision = self.make_night_flow_inputs()
        portfolio, portfolio_code = PORTFOLIO.command_record(
            Namespace(decision=str(agent_decision), context=str(context), dry_run=False)
        )
        self.assertEqual(portfolio_code, 0)
        proposal = Path(portfolio["data"]["risk_proposals"][0]["path"])
        proposal_value = json.loads(proposal.read_text(encoding="utf-8"))
        self.assertEqual(proposal_value["as_of"], "2026-07-29")
        self.assertEqual(
            proposal_value["risk_qualification"]["basis"],
            {
                "context_same_session_close_required": True,
                "context_mandatory_flat_time": "05:00",
                "strategy_end_of_session_flat_required": True,
                "strategy_mandatory_flat_time": "05:00",
            },
        )
        risk, risk_code = RISK.command_evaluate(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                automation_gate=str(self.night_automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(risk_code, 0)
        authorization_path = (
            self.root
            / "workspace"
            / "execution"
            / "authorizations"
            / "night-e2e.json"
        )
        authorization, authorization_code = RISK.command_authorize_execution(
            Namespace(
                context=str(context),
                proposal=str(proposal),
                decision=risk["data"]["artifact"],
                output=str(authorization_path),
                automation_gate=str(self.night_automation_gate),
                dry_run=False,
            )
        )
        self.assertEqual(authorization_code, 0)
        self.assertTrue(authorization["data"]["authorized"])
        submit, submit_code = BROKER.command_execution_submit(
            Namespace(
                context=str(context),
                authorization=str(authorization_path),
                client_order_id="paper-night-e2e-001",
                dry_run=False,
                confirm_simulation=False,
                confirm_taiwan_ip=False,
            )
        )
        market = self.market_evidence(session="night")
        settled, settle_code = BROKER.command_paper_settle(
            Namespace(
                context=str(context),
                client_order_id="paper-night-e2e-001",
                market_evidence=str(market),
                dry_run=False,
            )
        )
        monitored, monitor_code = BROKER.command_paper_monitor_stops(
            Namespace(context=str(context), market_evidence=str(market), dry_run=False)
        )
        closed, close_code = BROKER.command_paper_close_eod(
            Namespace(
                context=str(context),
                market_evidence=str(market),
                dry_run=False,
                command_label="paper-close-session",
            )
        )
        safety_closed, safety_close_code = BROKER.command_paper_close_eod(
            Namespace(
                context=str(context),
                market_evidence=str(market),
                dry_run=False,
                command_label="paper-close-session",
            )
        )
        zero_verified, zero_verify_code = BROKER.command_paper_close_eod(
            Namespace(
                context=str(context),
                market_evidence=str(market),
                dry_run=False,
                command_label="paper-close-session",
            )
        )
        night_snapshot = (
            self.root / "workspace" / "risk" / "snapshots" / "night-final.json"
        )
        snapshot, snapshot_code = BROKER.command_paper_snapshot(
            Namespace(
                context=str(context),
                market_evidence=str(market),
                output=str(night_snapshot),
                dry_run=False,
            )
        )
        day_context = (
            self.root / "workspace" / "context" / "tmf-day-aggregate-e2e.yaml"
        )
        day_context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
        day_context_value.update(
            {
                "context_id": "experimental-paper-tmf-intraday",
                "version": "e2e",
                "task_id": "experimental-paper-tmf-intraday",
                "sessions": ["day"],
            }
        )
        write_yaml(day_context, day_context_value)
        day_snapshot = (
            self.root / "workspace" / "risk" / "snapshots" / "day-flat.json"
        )
        day_market = self.market_evidence(session="day")
        day_snapshot_result, day_snapshot_code = BROKER.command_paper_snapshot(
            Namespace(
                context=str(day_context),
                market_evidence=str(day_market),
                output=str(day_snapshot),
                dry_run=False,
            )
        )
        aggregate_snapshot = (
            self.root / "workspace" / "risk" / "snapshots" / "aggregate-final.json"
        )
        aggregate, aggregate_code = BROKER.command_paper_aggregate_snapshots(
            Namespace(
                context=str(context),
                snapshot=[str(day_snapshot), str(night_snapshot)],
                output=str(aggregate_snapshot),
                dry_run=False,
            )
        )
        reconciled, reconcile_code = BROKER.command_execution_reconcile(
            Namespace(
                context=str(context),
                client_order_id="paper-night-e2e-001",
                refresh=False,
            )
        )
        self.assertEqual(
            (
                submit_code,
                settle_code,
                monitor_code,
                close_code,
                safety_close_code,
                zero_verify_code,
                snapshot_code,
                day_snapshot_code,
                aggregate_code,
                reconcile_code,
            ),
            (0, 0, 0, 0, 0, 0, 0, 0, 0, 0),
        )
        self.assertEqual(submit["data"]["state"], "submitted")
        self.assertEqual(settled["data"]["state"], "filled")
        self.assertEqual(monitored["data"]["triggered_count"], 0)
        self.assertEqual(closed["data"]["flattened_count"], 1)
        self.assertEqual(safety_closed["data"]["flattened_count"], 0)
        self.assertEqual(safety_closed["data"]["already_flat_count"], 1)
        self.assertEqual(zero_verified["data"]["flattened_count"], 0)
        self.assertEqual(zero_verified["data"]["already_flat_count"], 1)
        self.assertEqual(snapshot["data"]["current_total_contracts"], 0)
        self.assertEqual(day_snapshot_result["data"]["current_total_contracts"], 0)
        self.assertEqual(aggregate["data"]["current_total_contracts"], 0)
        self.assertEqual(
            aggregate["data"]["contributing_task_ids"],
            [
                "experimental-paper-tmf-intraday",
                "experimental-paper-tmf-night",
            ],
        )
        self.assertEqual(reconciled["status"], "ok")
        for payload in (
            submit,
            settled,
            monitored,
            closed,
            safety_closed,
            zero_verified,
            snapshot,
            day_snapshot_result,
            aggregate,
        ):
            self.assertFalse(payload["data"]["production_accessed"])


if __name__ == "__main__":
    unittest.main()
