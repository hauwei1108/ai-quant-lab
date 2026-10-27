"""Risk CLI 的預設拒絕與不可覆寫測試。"""

from __future__ import annotations

import importlib.util
import base64
import gzip
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "risk.py"
SPEC = importlib.util.spec_from_file_location("risk_cli", MODULE_PATH)
assert SPEC and SPEC.loader
risk_cli = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(risk_cli)
TAIPEI = ZoneInfo("Asia/Taipei")


class QualificationArtifactExportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.original_stress_root = risk_cli.STRESS_ROOT
        risk_cli.STRESS_ROOT = Path(self.temporary.name) / "stress"
        risk_cli.STRESS_ROOT.mkdir(parents=True)

    def tearDown(self):
        risk_cli.STRESS_ROOT = self.original_stress_root
        self.temporary.cleanup()

    def test_export_reconstructs_only_the_exact_stress_bytes(self):
        stress_id = "stress-0123456789abcdefabcd"
        source = risk_cli.STRESS_ROOT / "qualification.json"
        raw = json.dumps(
            {
                "stress_id": stress_id,
                "decision": "account_limits_passed",
                "padding": "x" * 30000,
            },
            ensure_ascii=False,
            sort_keys=True,
        ).encode("utf-8")
        source.write_bytes(raw)

        first, code = risk_cli.command_export_stress(
            SimpleNamespace(stress=stress_id, chunk=0)
        )

        self.assertEqual(code, 0)
        metadata = first["data"]
        chunks = [metadata["chunk"]]
        for index in range(1, metadata["chunk_count"]):
            payload, chunk_code = risk_cli.command_export_stress(
                SimpleNamespace(stress=stress_id, chunk=index)
            )
            self.assertEqual(chunk_code, 0)
            chunks.append(payload["data"]["chunk"])
        reconstructed = gzip.decompress(base64.b64decode("".join(chunks)))
        self.assertEqual(reconstructed, raw)
        self.assertEqual(metadata["artifact_id"], stress_id)
        self.assertEqual(metadata["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(metadata["encoding"], "gzip+base64")
        self.assertTrue(metadata["read_only"])
        self.assertEqual(metadata["live_effect"], "none")

    def test_export_rejects_noncanonical_or_missing_stress_ids(self):
        for stress_id, code in (
            ("../../secret", "artifact_id_invalid"),
            ("stress-aaaaaaaaaaaaaaaaaaaa", "stress_not_found"),
        ):
            with self.subTest(stress_id=stress_id):
                with self.assertRaises(risk_cli.CliError) as error:
                    risk_cli.command_export_stress(
                        SimpleNamespace(stress=stress_id, chunk=0)
                    )
                self.assertEqual(error.exception.error_code, code)

    def test_export_stress_is_a_registered_public_cli_command(self):
        args = risk_cli.build_parser().parse_args(
            [
                "export-stress",
                "--stress",
                "stress-0123456789abcdefabcd",
                "--chunk",
                "0",
            ]
        )
        self.assertIs(args.handler, risk_cli.command_export_stress)

    def test_export_stress_rejects_duplicate_identities(self):
        stress_id = "stress-0123456789abcdefabcd"
        raw = json.dumps({"stress_id": stress_id, "decision": "account_limits_passed"})
        (risk_cli.STRESS_ROOT / "one.json").write_text(raw, encoding="utf-8")
        (risk_cli.STRESS_ROOT / "two.json").write_text(raw, encoding="utf-8")
        with self.assertRaises(risk_cli.CliError) as error:
            risk_cli.command_export_stress(
                SimpleNamespace(stress=stress_id, chunk=0)
            )
        self.assertEqual(error.exception.error_code, "stress_ambiguous")


def write_yaml(path: Path, value: dict) -> Path:
    path.write_text(
        yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
        encoding="utf-8",
    )
    return path


def fixtures(root: Path, *, mode: str = "paper", quantity: int = 1) -> tuple[Path, Path, Path]:
    context = {
        "task_id": "risk-test",
        "mode": mode,
        "status": "active",
        "execution_authorization_ttl_minutes": 5,
        "products": ["TX"],
        "risk": {
            "max_contracts_per_order": 2,
            "max_total_contracts": 3,
            "max_daily_loss": 50000,
            "max_margin_utilization": 0.5,
            "max_snapshot_age_minutes": 15,
        },
    }
    snapshot = {
        "snapshot_id": "snapshot-1",
        "source_tool": "broker",
        "verified": True,
        "as_of": datetime.now(TAIPEI).isoformat(),
        "available_margin": 1000000,
        "equity": 1200000,
        "current_total_contracts": 0,
        "daily_realized_pnl": 0,
        "daily_unrealized_pnl": 0,
        "active_stop_conditions": [],
    }
    snapshot_path = write_yaml(root / "snapshot.yaml", snapshot)
    proposal = {
        "proposal_id": "proposal-1",
        "task_id": "risk-test",
        "mode": mode,
        "strategy": {
            "strategy_id": "trend-1",
            "version": "1.0.0",
            "lifecycle_status": "validated_candidate",
        },
        "order": {
            "product": "TX",
            "contract": "TXF202608",
            "action": "Buy",
            "position_effect": "Open",
            "quantity": quantity,
            "price_type": "LMT",
            "price": 45000,
            "time_in_force": "ROD",
            "estimated_margin": 300000,
        },
        "account_snapshot": str(snapshot_path),
    }
    return (
        write_yaml(root / "context.yaml", context),
        write_yaml(root / "proposal.yaml", proposal),
        snapshot_path,
    )


def mandate_12_fixtures(root: Path) -> tuple[Path, Path, Path]:
    context_path, proposal_path, snapshot_path = fixtures(root, mode="paper")
    policy_path = Path(__file__).resolve().parent / "fixtures" / "risk-policy-1.2.0.yaml"
    context = yaml.safe_load(context_path.read_text(encoding="utf-8"))
    context["products"] = ["TMF"]
    context["risk_policy"] = {
        "id": "taiwan-futures-mandate-risk",
        "version": "1.2.0",
        "path": "tools/risk/tests/fixtures/risk-policy-1.2.0.yaml",
        "sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
    }
    context["risk"] = {
        "max_contracts_per_order": 1,
        "max_total_contracts": 1,
        "daily_new_risk_stop": 10000,
        "max_daily_loss": 15000,
        "daily_major_anomaly_loss": 20000,
        "drawdown_warning": 20000,
        "drawdown_de_risk": 30000,
        "max_peak_to_trough_drawdown": 40000,
        "max_planned_loss_per_trade": 4000,
        "point_value_twd": 10,
        "round_trip_cost_buffer_twd": 80,
        "max_margin_utilization": 0.40,
        "max_snapshot_age_minutes": 15,
    }
    context["execution"] = {
        "opening_price_type": "LMT",
    }
    write_yaml(context_path, context)
    proposal = yaml.safe_load(proposal_path.read_text(encoding="utf-8"))
    proposal["strategy"] = {
        "strategy_id": "intraday-test",
        "version": "1.0.0",
        "lifecycle_status": "paper",
    }
    proposal["order"].update(
        {
            "product": "TMF",
            "contract": "TMFR1",
            "estimated_margin": 31800,
            "planned_loss_twd": 4000,
            "protective_stop_price": 44608,
        }
    )
    proposal["risk_qualification"] = {
        "overnight_position": False,
        "weekend_position": False,
    }
    write_yaml(proposal_path, proposal)
    snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
    snapshot.update(
        {
            "equity": 200000,
            "available_margin": 200000,
            "reserved_margin": 0,
            "account_high_water_mark": 200000,
        }
    )
    write_yaml(snapshot_path, snapshot)
    return context_path, proposal_path, snapshot_path


class RiskCliTest(unittest.TestCase):
    def test_automation_gate_binding_policy_cannot_escape_repository(self) -> None:
        original_root = risk_cli.REPOSITORY_ROOT
        original_selector = risk_cli.AUTOMATION_RISK_BINDING_SELECTOR
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir) / "repository"
            root.mkdir()
            outside = Path(temp_dir) / "outside-binding.yaml"
            write_yaml(
                outside,
                {
                    "automation_risk_gate_binding_schema_version": 1,
                    "policy_id": "automation-risk-gate-bindings",
                    "version": "test",
                    "status": "active",
                    "bindings": [],
                },
            )
            selector = root / "rules" / "active-automation-risk-gate-bindings.yaml"
            selector.parent.mkdir()
            write_yaml(
                selector,
                {
                    "policy_id": "automation-risk-gate-bindings",
                    "version": "test",
                    "path": "../outside-binding.yaml",
                    "sha256": hashlib.sha256(outside.read_bytes()).hexdigest(),
                    "status": "active",
                },
            )
            risk_cli.REPOSITORY_ROOT = root
            risk_cli.AUTOMATION_RISK_BINDING_SELECTOR = selector
            try:
                valid, actual, gate_path, gate_hash = (
                    risk_cli.automation_gate_requirement(
                        {
                            "context_id": "governed-paper",
                            "version": "1.0.0",
                            "task_id": "governed-paper",
                            "mode": "paper",
                            "experimental_paper": True,
                            "test_only": False,
                        },
                        {"as_of": "2026-07-29"},
                        None,
                    )
                )
            finally:
                risk_cli.REPOSITORY_ROOT = original_root
                risk_cli.AUTOMATION_RISK_BINDING_SELECTOR = original_selector
        self.assertFalse(valid)
        self.assertIsNone(gate_path)
        self.assertIsNone(gate_hash)
        self.assertIn(
            "automation_risk_binding_path_invalid",
            actual["error"],
        )

    def test_new_risk_requires_hash_bound_paper_control_plane_confirmation(
        self,
    ) -> None:
        original_root = risk_cli.REPOSITORY_ROOT
        original_selector = risk_cli.AUTOMATION_RISK_BINDING_SELECTOR
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            contract = root / "workspace" / "automation" / "contracts" / "paper.yaml"
            contract.parent.mkdir(parents=True)
            contract.write_text("contract_id: paper-test\n", encoding="utf-8")
            contract_hash = hashlib.sha256(contract.read_bytes()).hexdigest()
            policy = root / "rules" / "automation-risk-gate-bindings.yaml"
            policy.parent.mkdir(parents=True)
            write_yaml(
                policy,
                {
                    "automation_risk_gate_binding_schema_version": 1,
                    "policy_id": "automation-risk-gate-bindings",
                    "version": "1.1.0-test",
                    "status": "active",
                    "bindings": [
                        {
                            "context_id": "governed-paper",
                            "context_version": "1.0.0",
                            "task_id": "governed-paper",
                            "mode": "paper",
                            "risk_schedule_id": "day-pre-market",
                            "contract": {
                                "path": "workspace/automation/contracts/paper.yaml",
                                "sha256": contract_hash,
                            },
                        }
                    ],
                    "safety": {
                        "gate_control_plane_status_allowed": ["verified_active"],
                        "gate_control_plane_confirmation_required": True,
                        "activation_pending_for_new_risk": "forbidden",
                    },
                },
            )
            selector = root / "rules" / "active-automation-risk-gate-bindings.yaml"
            write_yaml(
                selector,
                {
                    "selection_schema_version": 1,
                    "policy_id": "automation-risk-gate-bindings",
                    "version": "1.1.0-test",
                    "path": "rules/automation-risk-gate-bindings.yaml",
                    "sha256": hashlib.sha256(policy.read_bytes()).hexdigest(),
                    "status": "active",
                },
            )
            confirmation = (
                root
                / "workspace"
                / "automation"
                / "control-plane"
                / "confirmation.json"
            )
            confirmation.parent.mkdir(parents=True)
            confirmation.write_text(
                json.dumps(
                    {
                        "automation_control_plane_confirmation_schema_version": 1,
                        "expected_status": "ACTIVE",
                        "paper_transition_verified": True,
                        "scheduler_execution_verified": False,
                        "live_acceptable": False,
                        "new_risk_permitted": False,
                        "authority_effect": "none",
                    }
                ),
                encoding="utf-8",
            )
            confirmation_reference = {
                "path": str(confirmation.relative_to(root)),
                "sha256": hashlib.sha256(confirmation.read_bytes()).hexdigest(),
            }
            gate = (
                root
                / "workspace"
                / "automation"
                / "run-ledger"
                / "2026-07-29"
                / "day-pre-market"
                / "gate.json"
            )
            gate.parent.mkdir(parents=True)
            gate_value = {
                "automation_run_ledger_schema_version": 1,
                "phase": "gate",
                "schedule_id": "day-pre-market",
                "cycle": "2026-07-29",
                "new_risk_requested": True,
                "new_risk_permitted": True,
                "control_plane_status": "verified_active",
                "control_plane_record": confirmation_reference,
                "checks": [{"rule": "all", "passed": True}],
                "contract": {
                    "path": "workspace/automation/contracts/paper.yaml",
                    "sha256": contract_hash,
                },
            }
            gate.write_text(json.dumps(gate_value), encoding="utf-8")
            context = {
                "context_id": "governed-paper",
                "version": "1.0.0",
                "task_id": "governed-paper",
                "mode": "paper",
                "experimental_paper": True,
                "test_only": False,
            }
            proposal = {"as_of": "2026-07-29"}
            risk_cli.REPOSITORY_ROOT = root
            risk_cli.AUTOMATION_RISK_BINDING_SELECTOR = selector
            try:
                valid, actual, _, _ = risk_cli.automation_gate_requirement(
                    context,
                    proposal,
                    str(gate),
                )
                gate_value["control_plane_record"] = None
                gate.write_text(json.dumps(gate_value), encoding="utf-8")
                missing, missing_actual, _, _ = (
                    risk_cli.automation_gate_requirement(
                        context,
                        proposal,
                        str(gate),
                    )
                )
            finally:
                risk_cli.REPOSITORY_ROOT = original_root
                risk_cli.AUTOMATION_RISK_BINDING_SELECTOR = original_selector
        self.assertTrue(valid, actual)
        self.assertFalse(missing)
        self.assertEqual(
            missing_actual["error"],
            "automation_gate_contract_or_state_invalid",
        )

    def test_price_shock_intraday_stress_uses_same_day_ohlc_and_current_mandate(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            market_path = root / "market.jsonl"
            market_path.write_text(
                json.dumps(
                    {
                        "date": "2026-07-24",
                        "trading_session": "position",
                        "contract_date": "202608",
                        "open": 10000,
                        "max": 10450,
                        "min": 9950,
                        "close": 10300,
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            run_path = root / "run.json"
            run_path.write_text(
                json.dumps(
                    {
                        "execution_status": "completed",
                        "engine_id": "tx-prior-day-price-shock-intraday-reversal",
                        "strategy_id": "price-shock-test",
                        "strategy_version": "0.1.0",
                        "data_product": "TMF",
                        "result": {
                            "metrics": {"overnight_exposure_observations": 0},
                            "sample": {
                                "start": "2026-07-24",
                                "end": "2026-07-24",
                            },
                            "round_trip_log": [
                                {
                                    "direction": "long",
                                    "near_contract": "202608",
                                    "entry_date": "2026-07-24",
                                    "exit_date": "2026-07-24",
                                    "entry_price": 10000,
                                    "exit_price": 10300,
                                }
                            ],
                        },
                        "evidence": [
                            {
                                "type": "market_manifest",
                                "data_path": str(market_path),
                                "sha256": hashlib.sha256(
                                    market_path.read_bytes()
                                ).hexdigest(),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            profile_path = write_yaml(
                root / "profile.yaml",
                {
                    "status": "validated_for_paper_planning",
                    "signal_product": "TMF",
                    "execution_product": "TMF",
                    "eligible_strategies": [
                        {
                            "strategy_id": "price-shock-test",
                            "version": "0.1.0",
                        }
                    ],
                    "accounting": {
                        "point_value_twd": 10,
                        "paper_fee_twd_per_contract_side": 40,
                        "exchange_initial_margin_reference_twd": 31800,
                    },
                    "risk_overlay": {
                        "protective_stop_required_for_open": True,
                        "paper_stop_enforced_by_broker_tool": True,
                    },
                },
            )
            mandate_path = write_yaml(
                root / "mandate.yaml",
                {
                    "version": "2.0.1",
                    "status": "approved",
                    "capital": {"amount": 200000},
                    "risk_limits": {
                        "maximum_planned_loss_per_trade": {
                            "reference_amount_twd": 4000
                        },
                        "maximum_daily_loss": {
                            "reference_amount_twd": 15000,
                            "new_risk_stop_amount_twd": 10000,
                            "major_anomaly_amount_twd": 20000,
                        },
                        "maximum_peak_to_trough_drawdown": {
                            "reference_amount_twd": 40000,
                            "de_risk_amount_twd": 30000,
                        },
                        "maximum_margin_utilization": {
                            "reference_amount_twd": 80000
                        },
                    },
                    "stress_qualification": {
                        "historical_worst_loss_buffer_multiplier": 1.25,
                        "buffered_loss_must_not_exceed_daily_forced_pause": True,
                    },
                },
            )
            original_stress_root = risk_cli.STRESS_ROOT
            risk_cli.STRESS_ROOT = root / "stress"
            try:
                payload, exit_code = risk_cli.command_stress_backtest(
                    SimpleNamespace(
                        run=str(run_path),
                        execution_profile=str(profile_path),
                        mandate=str(mandate_path),
                        output=str(root / "stress" / "result.json"),
                        dry_run=True,
                    )
                )
            finally:
                risk_cli.STRESS_ROOT = original_stress_root
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "account_limits_passed")
        self.assertEqual(payload["data"]["account_summary"]["ending_equity_twd"], 202920)
        self.assertEqual(
            payload["data"]["protective_stop_summary"]["stop_triggered_trades"],
            0,
        )
        checks = {item["rule"]: item for item in payload["data"]["checks"]}
        self.assertTrue(
            checks["buffered_overnight_worst_loss"][
                "not_applicable_zero_overnight"
            ]
        )

    def test_foreign_positioning_intraday_stress_uses_completed_0846_close_and_ignores_pre_entry_excursion(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            market_path = root / "minute-market.jsonl"
            bars = []
            start = datetime(2026, 7, 24, 8, 46, tzinfo=TAIPEI)
            for index in range(300):
                timestamp = (start + timedelta(minutes=index)).isoformat()
                if index == 0:
                    open_price, high_price, low_price, close_price = (
                        9000,
                        11000,
                        5000,
                        10000,
                    )
                elif index == 299:
                    open_price = high_price = low_price = close_price = 10500
                else:
                    open_price = high_price = low_price = close_price = 10000
                bars.append(
                    {
                        "source": "shioaji",
                        "dataset": "FuturesKbars1m",
                        "product": "TMF",
                        "session": "day",
                        "research_role": "signal_source",
                        "signal_eligible": True,
                        "trading_date": "2026-07-24",
                        "contract": "TMFR1",
                        "timestamp": timestamp,
                        "open": open_price,
                        "high": high_price,
                        "low": low_price,
                        "close": close_price,
                        "volume": 1,
                    }
                )
            market_path.write_text(
                "\n".join(json.dumps(item) for item in bars) + "\n",
                encoding="utf-8",
            )
            run_path = root / "run.json"
            run_path.write_text(
                json.dumps(
                    {
                        "execution_status": "completed",
                        "engine_id": "tx-foreign-positioning-global-intraday",
                        "strategy_id": "foreign-positioning-test",
                        "strategy_version": "0.1.0",
                        "data_product": "TMF",
                        "result": {
                            "metrics": {
                                "overnight_exposure_observations": 0,
                                "end_of_day_open_position_observations": 0,
                            },
                            "sample": {
                                "start": "2026-07-24",
                                "end": "2026-07-24",
                            },
                            "round_trip_log": [
                                {
                                    "direction": "long",
                                    "near_contract": "202608",
                                    "entry_market_contract": "TMFR1",
                                    "entry_market_delivery_month": "202608",
                                    "signal_date": "2026-07-24",
                                    "entry_observation_at": "2026-07-24T08:46:00+08:00",
                                    "entry_price_source": "completed_08_46_close",
                                    "entry_price": 10000,
                                    "exit_price": 10500,
                                    "exit_reason": "day_close",
                                }
                            ],
                        },
                        "evidence": [
                            {
                                "type": "shioaji_futures_kbars_1m_manifest",
                                "data_path": str(market_path),
                                "sha256": hashlib.sha256(
                                    market_path.read_bytes()
                                ).hexdigest(),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            profile_path = write_yaml(
                root / "profile.yaml",
                {
                    "status": "validated_for_paper_planning",
                    "signal_product": "TMF",
                    "execution_product": "TMF",
                    "signal_session": "day",
                    "execution_session": "day",
                    "eligible_strategies": [
                        {
                            "strategy_id": "foreign-positioning-test",
                            "version": "0.1.0",
                        }
                    ],
                    "accounting": {
                        "point_value_twd": 10,
                        "paper_fee_twd_per_contract_side": 40,
                        "exchange_initial_margin_reference_twd": 31800,
                    },
                    "risk_overlay": {
                        "maximum_contracts": 1,
                        "maximum_planned_loss_twd": 4000,
                        "protective_stop_required_for_open": True,
                        "paper_stop_enforced_by_broker_tool": True,
                        "end_of_session_flat_required": True,
                        "mandatory_flat_time": "13:45",
                        "post_session_position_allowed": False,
                        "overnight_position_allowed": False,
                        "weekend_position_allowed": False,
                    },
                },
            )
            mandate_path = write_yaml(
                root / "mandate.yaml",
                {
                    "version": "2.0.1",
                    "status": "approved",
                    "capital": {"amount": 200000},
                    "risk_limits": {
                        "maximum_planned_loss_per_trade": {
                            "reference_amount_twd": 4000
                        },
                        "maximum_daily_loss": {
                            "reference_amount_twd": 15000,
                            "new_risk_stop_amount_twd": 10000,
                            "major_anomaly_amount_twd": 20000,
                        },
                        "maximum_peak_to_trough_drawdown": {
                            "reference_amount_twd": 40000,
                            "de_risk_amount_twd": 30000,
                        },
                        "maximum_margin_utilization": {
                            "reference_amount_twd": 80000
                        },
                    },
                    "stress_qualification": {
                        "historical_worst_loss_buffer_multiplier": 1.25,
                        "buffered_loss_must_not_exceed_daily_forced_pause": True,
                    },
                },
            )
            original_stress_root = risk_cli.STRESS_ROOT
            risk_cli.STRESS_ROOT = root / "stress"
            try:
                payload, exit_code = risk_cli.command_stress_backtest(
                    SimpleNamespace(
                        run=str(run_path),
                        execution_profile=str(profile_path),
                        mandate=str(mandate_path),
                        output=str(root / "stress" / "result.json"),
                        dry_run=True,
                    )
                )
                bars[1]["low"] = 9500
                market_path.write_text(
                    "\n".join(json.dumps(item) for item in bars) + "\n",
                    encoding="utf-8",
                )
                run_value = json.loads(run_path.read_text(encoding="utf-8"))
                run_value["evidence"][0]["sha256"] = hashlib.sha256(
                    market_path.read_bytes()
                ).hexdigest()
                run_path.write_text(json.dumps(run_value), encoding="utf-8")
                stopped_payload, stopped_exit_code = risk_cli.command_stress_backtest(
                    SimpleNamespace(
                        run=str(run_path),
                        execution_profile=str(profile_path),
                        mandate=str(mandate_path),
                        output=str(root / "stress" / "stopped-result.json"),
                        dry_run=True,
                    )
                )
                run_value["result"]["round_trip_log"][0].update(
                    {
                        "exit_reason": "volatility_stop",
                        "exit_price": 9700,
                        "stop_distance_points": 300,
                    }
                )
                run_path.write_text(json.dumps(run_value), encoding="utf-8")
                historical_stop_payload, historical_stop_exit_code = (
                    risk_cli.command_stress_backtest(
                        SimpleNamespace(
                            run=str(run_path),
                            execution_profile=str(profile_path),
                            mandate=str(mandate_path),
                            output=str(
                                root / "stress" / "historical-stop-result.json"
                            ),
                            dry_run=True,
                        )
                    )
                )
                run_value["result"]["round_trip_log"][0]["exit_price"] = 9701
                run_path.write_text(json.dumps(run_value), encoding="utf-8")
                with self.assertRaises(risk_cli.CliError) as mismatch:
                    risk_cli.command_stress_backtest(
                        SimpleNamespace(
                            run=str(run_path),
                            execution_profile=str(profile_path),
                            mandate=str(mandate_path),
                            output=str(root / "stress" / "mismatch-result.json"),
                            dry_run=True,
                        )
                    )
            finally:
                risk_cli.STRESS_ROOT = original_stress_root
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "account_limits_passed")
        self.assertEqual(payload["data"]["account_summary"]["ending_equity_twd"], 204920)
        self.assertEqual(
            payload["data"]["protective_stop_summary"]["stop_triggered_trades"],
            0,
        )
        self.assertEqual(
            payload["data"]["protective_stop_summary"]["market_session"],
            "day",
        )
        self.assertEqual(stopped_exit_code, 0)
        self.assertEqual(
            stopped_payload["data"]["account_summary"]["ending_equity_twd"],
            196000,
        )
        self.assertEqual(
            stopped_payload["data"]["protective_stop_summary"][
                "stop_triggered_trades"
            ],
            1,
        )
        self.assertEqual(historical_stop_exit_code, 0)
        self.assertEqual(
            historical_stop_payload["data"]["account_summary"][
                "ending_equity_twd"
            ],
            196000,
        )
        self.assertEqual(
            mismatch.exception.error_code,
            "stress_intraday_price_mismatch",
        )

    def test_foreign_positioning_intraday_stress_rejects_unsafe_day_profile(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run_path = root / "run.json"
            run_path.write_text(
                json.dumps(
                    {
                        "execution_status": "completed",
                        "engine_id": "tx-foreign-positioning-global-intraday",
                        "strategy_id": "foreign-positioning-test",
                        "strategy_version": "0.1.0",
                        "data_product": "TMF",
                        "result": {
                            "metrics": {
                                "overnight_exposure_observations": 0,
                                "end_of_day_open_position_observations": 0,
                            },
                            "round_trip_log": [],
                        },
                        "evidence": [],
                    }
                ),
                encoding="utf-8",
            )
            profile_path = write_yaml(
                root / "profile.yaml",
                {
                    "status": "validated_for_paper_planning",
                    "signal_product": "TMF",
                    "execution_product": "TMF",
                    "signal_session": "day",
                    "execution_session": "day",
                    "eligible_strategies": [
                        {
                            "strategy_id": "foreign-positioning-test",
                            "version": "0.1.0",
                        }
                    ],
                    "accounting": {
                        "point_value_twd": 10,
                        "paper_fee_twd_per_contract_side": 40,
                        "exchange_initial_margin_reference_twd": 31800,
                    },
                    "risk_overlay": {
                        "maximum_contracts": 1,
                        "maximum_planned_loss_twd": 4000,
                        "protective_stop_required_for_open": True,
                        "paper_stop_enforced_by_broker_tool": True,
                        "end_of_session_flat_required": True,
                        "mandatory_flat_time": "13:45",
                        "post_session_position_allowed": False,
                        "overnight_position_allowed": True,
                        "weekend_position_allowed": False,
                    },
                },
            )
            mandate_path = write_yaml(
                root / "mandate.yaml",
                {
                    "version": "2.0.1",
                    "status": "approved",
                    "capital": {"amount": 200000},
                    "risk_limits": {
                        "maximum_planned_loss_per_trade": {
                            "reference_amount_twd": 4000
                        },
                        "maximum_daily_loss": {
                            "reference_amount_twd": 15000,
                            "new_risk_stop_amount_twd": 10000,
                            "major_anomaly_amount_twd": 20000,
                        },
                        "maximum_peak_to_trough_drawdown": {
                            "reference_amount_twd": 40000,
                            "de_risk_amount_twd": 30000,
                        },
                        "maximum_margin_utilization": {
                            "reference_amount_twd": 80000
                        },
                    },
                    "stress_qualification": {
                        "historical_worst_loss_buffer_multiplier": 1.25,
                        "buffered_loss_must_not_exceed_daily_forced_pause": True,
                    },
                },
            )
            original_stress_root = risk_cli.STRESS_ROOT
            risk_cli.STRESS_ROOT = root / "stress"
            try:
                with self.assertRaises(risk_cli.CliError) as raised:
                    risk_cli.command_stress_backtest(
                        SimpleNamespace(
                            run=str(run_path),
                            execution_profile=str(profile_path),
                            mandate=str(mandate_path),
                            output=str(root / "stress" / "result.json"),
                            dry_run=True,
                        )
                    )
            finally:
                risk_cli.STRESS_ROOT = original_stress_root
        self.assertEqual(raised.exception.error_code, "stress_day_flat_profile_invalid")

    def test_foreign_positioning_intraday_stress_rejects_relaxed_contract_or_loss_limit(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            run_path = root / "run.json"
            run_path.write_text(
                json.dumps(
                    {
                        "execution_status": "completed",
                        "engine_id": "tx-foreign-positioning-global-intraday",
                        "strategy_id": "foreign-positioning-test",
                        "strategy_version": "0.1.0",
                        "data_product": "TMF",
                        "result": {
                            "metrics": {
                                "overnight_exposure_observations": 0,
                                "end_of_day_open_position_observations": 0,
                            },
                            "round_trip_log": [],
                        },
                        "evidence": [],
                    }
                ),
                encoding="utf-8",
            )
            mandate_path = write_yaml(
                root / "mandate.yaml",
                {
                    "version": "2.0.1",
                    "status": "approved",
                    "capital": {"amount": 200000},
                    "risk_limits": {
                        "maximum_planned_loss_per_trade": {
                            "reference_amount_twd": 4000
                        },
                        "maximum_daily_loss": {
                            "reference_amount_twd": 15000,
                            "new_risk_stop_amount_twd": 10000,
                            "major_anomaly_amount_twd": 20000,
                        },
                        "maximum_peak_to_trough_drawdown": {
                            "reference_amount_twd": 40000,
                            "de_risk_amount_twd": 30000,
                        },
                        "maximum_margin_utilization": {
                            "reference_amount_twd": 80000
                        },
                    },
                    "stress_qualification": {
                        "historical_worst_loss_buffer_multiplier": 1.25,
                        "buffered_loss_must_not_exceed_daily_forced_pause": True,
                    },
                },
            )
            base_profile = {
                "status": "validated_for_paper_planning",
                "signal_product": "TMF",
                "execution_product": "TMF",
                "signal_session": "day",
                "execution_session": "day",
                "eligible_strategies": [
                    {
                        "strategy_id": "foreign-positioning-test",
                        "version": "0.1.0",
                    }
                ],
                "accounting": {
                    "point_value_twd": 10,
                    "paper_fee_twd_per_contract_side": 40,
                    "exchange_initial_margin_reference_twd": 31800,
                },
                "risk_overlay": {
                    "maximum_contracts": 1,
                    "maximum_planned_loss_twd": 4000,
                    "protective_stop_required_for_open": True,
                    "paper_stop_enforced_by_broker_tool": True,
                    "end_of_session_flat_required": True,
                    "mandatory_flat_time": "13:45",
                    "post_session_position_allowed": False,
                    "overnight_position_allowed": False,
                    "weekend_position_allowed": False,
                },
            }
            original_stress_root = risk_cli.STRESS_ROOT
            risk_cli.STRESS_ROOT = root / "stress"
            try:
                for field, value in (
                    ("maximum_contracts", 2),
                    ("maximum_planned_loss_twd", 5000),
                ):
                    with self.subTest(field=field):
                        profile = json.loads(json.dumps(base_profile))
                        profile["risk_overlay"][field] = value
                        profile_path = write_yaml(root / "profile.yaml", profile)
                        with self.assertRaises(risk_cli.CliError) as raised:
                            risk_cli.command_stress_backtest(
                                SimpleNamespace(
                                    run=str(run_path),
                                    execution_profile=str(profile_path),
                                    mandate=str(mandate_path),
                                    output=str(root / "stress" / "result.json"),
                                    dry_run=True,
                                )
                            )
                        self.assertEqual(
                            raised.exception.error_code,
                            "stress_day_profile_limits_invalid",
                        )
            finally:
                risk_cli.STRESS_ROOT = original_stress_root

    def test_parse_timestamp_accepts_aware_yaml_datetime_and_iso_string(self) -> None:
        aware = datetime.now(TAIPEI)
        self.assertEqual(risk_cli.parse_timestamp(aware), aware)
        self.assertEqual(risk_cli.parse_timestamp(aware.isoformat()), aware)
        self.assertIsNone(risk_cli.parse_timestamp(datetime(2026, 7, 24, 9, 0)))

    def test_invalid_input_returns_json_and_exit_two(self) -> None:
        result = subprocess.run(
            [sys.executable, "-B", str(MODULE_PATH), "evaluate"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        payload = json.loads(result.stdout)
        self.assertEqual(result.returncode, 2)
        self.assertEqual(payload["error"]["code"], "invalid_input")

    def test_health_reports_default_reject_and_non_overridable(self) -> None:
        payload, exit_code = risk_cli.command_health(SimpleNamespace())
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["default_action"], "reject")
        self.assertFalse(payload["data"]["rejection_overridable"])

    def test_valid_paper_proposal_is_approved_in_dry_run(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context, proposal, _ = fixtures(Path(temp_dir))
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context),
                    proposal=str(proposal),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "approved")
        self.assertIsNone(payload["data"]["artifact"])

    def test_policy_13_accepts_experimental_paper_with_same_absolute_caps(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context_path, proposal_path, _ = mandate_12_fixtures(root)
            policy_path = (
                Path(__file__).resolve().parents[3]
                / "rules"
                / "risk-policy-1.3.0.yaml"
            )
            context = yaml.safe_load(context_path.read_text(encoding="utf-8"))
            context["risk_policy"] = {
                "id": "taiwan-futures-mandate-risk",
                "version": "1.3.0",
                "path": "rules/risk-policy-1.3.0.yaml",
                "sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
            }
            write_yaml(context_path, context)
            proposal = yaml.safe_load(proposal_path.read_text(encoding="utf-8"))
            proposal["strategy"]["lifecycle_status"] = "experimental_paper"
            write_yaml(proposal_path, proposal)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context_path),
                    proposal=str(proposal_path),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "approved")

    def test_policy_13_rejects_opening_price_type_that_conflicts_with_context(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context_path, proposal_path, _ = mandate_12_fixtures(root)
            policy_path = (
                Path(__file__).resolve().parents[3]
                / "rules"
                / "risk-policy-1.3.0.yaml"
            )
            context = yaml.safe_load(context_path.read_text(encoding="utf-8"))
            context["risk_policy"] = {
                "id": "taiwan-futures-mandate-risk",
                "version": "1.3.0",
                "path": "rules/risk-policy-1.3.0.yaml",
                "sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
            }
            write_yaml(context_path, context)
            proposal = yaml.safe_load(proposal_path.read_text(encoding="utf-8"))
            proposal["strategy"]["lifecycle_status"] = "experimental_paper"
            proposal["order"]["price_type"] = "MKT"
            write_yaml(proposal_path, proposal)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context_path),
                    proposal=str(proposal_path),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        failed_rules = {
            item["rule"]
            for item in payload["data"]["checks"]
            if item.get("status") == "failed"
        }
        self.assertIn("context_opening_price_type", failed_rules)

    def test_policy_13_allows_agent_weekend_position_with_overnight_stress(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context_path, proposal_path, _ = mandate_12_fixtures(root)
            policy_path = (
                Path(__file__).resolve().parents[3]
                / "rules"
                / "risk-policy-1.3.0.yaml"
            )
            context = yaml.safe_load(context_path.read_text(encoding="utf-8"))
            context["risk_policy"] = {
                "id": "taiwan-futures-mandate-risk",
                "version": "1.3.0",
                "path": "rules/risk-policy-1.3.0.yaml",
                "sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
            }
            write_yaml(context_path, context)
            stress_path = root / "stress.json"
            stress_path.write_text(
                json.dumps(
                    {
                        "stress_id": "stress-weekend-qualified",
                        "source_tool": "risk",
                        "decision": "account_limits_passed",
                        "strategy_id": "intraday-test",
                        "strategy_version": "1.0.0",
                        "execution_product": "TMF",
                        "checks": [
                            {
                                "rule": "buffered_overnight_worst_loss",
                                "actual": 12000,
                                "limit": 15000,
                                "passed": True,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            proposal = yaml.safe_load(proposal_path.read_text(encoding="utf-8"))
            proposal["strategy"]["lifecycle_status"] = "experimental_paper"
            proposal["risk_qualification"] = {
                "overnight_position": True,
                "weekend_position": True,
                "overnight_stress_artifact": str(stress_path),
            }
            write_yaml(proposal_path, proposal)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context_path),
                    proposal=str(proposal_path),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "approved")

    def test_mandate_policy_recomputes_planned_loss_and_high_water_drawdown(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, snapshot_path = fixtures(root, mode="paper")
            policy_path = (
                Path(__file__).resolve().parent / "fixtures" / "risk-policy-1.1.0.yaml"
            )
            context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
            context_value["products"] = ["TMF"]
            context_value["risk_policy"] = {
                "id": "taiwan-futures-mandate-risk",
                "version": "1.1.0",
                "path": "tools/risk/tests/fixtures/risk-policy-1.1.0.yaml",
                "sha256": hashlib.sha256(policy_path.read_bytes()).hexdigest(),
            }
            context_value["risk"] = {
                "max_contracts_per_order": 1,
                "max_total_contracts": 1,
                "max_daily_loss": 10000,
                "max_margin_utilization": 0.40,
                "max_snapshot_age_minutes": 15,
                "max_peak_to_trough_drawdown": 40000,
                "max_planned_loss_per_trade": 4000,
                "point_value_twd": 10,
                "round_trip_cost_buffer_twd": 80,
            }
            write_yaml(context, context_value)
            proposal_value = yaml.safe_load(proposal.read_text(encoding="utf-8"))
            proposal_value["order"].update(
                {
                    "product": "TMF",
                    "contract": "TMFR1",
                    "estimated_margin": 31800,
                    "planned_loss_twd": 4000,
                    "protective_stop_price": 44608,
                }
            )
            proposal_value["strategy"]["lifecycle_status"] = "paper"
            write_yaml(proposal, proposal_value)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot.update(
                {
                    "equity": 200000,
                    "available_margin": 200000,
                    "reserved_margin": 0,
                    "account_high_water_mark": 200000,
                }
            )
            write_yaml(snapshot_path, snapshot)

            approved, approved_exit = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )
            proposal_value["order"]["protective_stop_price"] = 44000
            write_yaml(proposal, proposal_value)
            rejected, rejected_exit = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )

        self.assertEqual(approved_exit, 0)
        self.assertEqual(approved["data"]["decision"], "approved")
        self.assertEqual(rejected_exit, 5)
        failed = {
            item["rule"]
            for item in rejected["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("max_planned_loss_per_trade", failed)

    def test_policy_12_blocks_new_risk_at_five_percent_but_allows_close(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, snapshot_path = mandate_12_fixtures(root)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot["daily_realized_pnl"] = -11000
            snapshot["current_total_contracts"] = 1
            write_yaml(snapshot_path, snapshot)
            blocked, blocked_exit = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )
            proposal_value = yaml.safe_load(proposal.read_text(encoding="utf-8"))
            proposal_value["order"].update(
                {"action": "Sell", "position_effect": "Close"}
            )
            write_yaml(proposal, proposal_value)
            closing, closing_exit = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )
        self.assertEqual(blocked_exit, 5)
        self.assertEqual(blocked["data"]["risk_state"], "new_risk_blocked")
        failed = {
            item["rule"]
            for item in blocked["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("daily_new_risk_stop", failed)
        self.assertEqual(closing_exit, 0)
        self.assertEqual(closing["data"]["decision"], "approved")
        self.assertEqual(closing["data"]["risk_state"], "new_risk_blocked")

    def test_policy_12_monitor_reports_forced_pause_and_drawdown_de_risk(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, _, snapshot_path = mandate_12_fixtures(root)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot["daily_realized_pnl"] = -16000
            snapshot["equity"] = 165000
            write_yaml(snapshot_path, snapshot)
            payload, exit_code = risk_cli.command_monitor(
                SimpleNamespace(
                    context=str(context),
                    positions=str(snapshot_path),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        self.assertEqual(payload["data"]["risk_state"], "forced_pause")
        failed = {
            item["rule"]
            for item in payload["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("daily_forced_pause", failed)
        self.assertIn("drawdown_de_risk", failed)

    def test_policy_12_rejects_invalid_threshold_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = mandate_12_fixtures(root)
            context_value = yaml.safe_load(context.read_text(encoding="utf-8"))
            context_value["risk"]["daily_new_risk_stop"] = 16000
            write_yaml(context, context_value)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )
        self.assertEqual(exit_code, 5)
        failed = {
            item["rule"]
            for item in payload["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("layered_risk_thresholds_valid", failed)

    def test_policy_12_overnight_open_requires_passed_buffered_stress(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = mandate_12_fixtures(root)
            proposal_value = yaml.safe_load(proposal.read_text(encoding="utf-8"))
            proposal_value["risk_qualification"]["overnight_position"] = True
            write_yaml(proposal, proposal_value)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )
        self.assertEqual(exit_code, 5)
        failed = {
            item["rule"]
            for item in payload["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("overnight_stress_qualified", failed)

    def test_policy_12_accepts_matching_passed_overnight_stress(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = mandate_12_fixtures(root)
            stress_path = root / "stress.json"
            stress_path.write_text(
                json.dumps(
                    {
                        "stress_id": "stress-qualified",
                        "source_tool": "risk",
                        "decision": "account_limits_passed",
                        "strategy_id": "intraday-test",
                        "strategy_version": "1.0.0",
                        "execution_product": "TMF",
                        "checks": [
                            {
                                "rule": "buffered_overnight_worst_loss",
                                "actual": 12000,
                                "limit": 15000,
                                "passed": True,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            proposal_value = yaml.safe_load(proposal.read_text(encoding="utf-8"))
            proposal_value["risk_qualification"].update(
                {
                    "overnight_position": True,
                    "overnight_stress_artifact": str(stress_path),
                }
            )
            write_yaml(proposal, proposal_value)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(context=str(context), proposal=str(proposal), dry_run=True)
            )
        self.assertEqual(exit_code, 0)
        self.assertEqual(payload["data"]["decision"], "approved")
        evidence_types = {item["type"] for item in payload["evidence"]}
        self.assertIn("overnight_risk_stress", evidence_types)

    def test_quantity_over_limit_is_rejected_with_exit_five(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context, proposal, _ = fixtures(Path(temp_dir), quantity=3)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context),
                    proposal=str(proposal),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        self.assertEqual(payload["data"]["decision"], "rejected")
        failed = {item["rule"] for item in payload["data"]["checks"] if item["status"] == "failed"}
        self.assertIn("max_contracts_per_order", failed)

    def test_non_trading_mode_is_always_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            context, proposal, _ = fixtures(Path(temp_dir), mode="platform_validation")
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context),
                    proposal=str(proposal),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        failed = {item["rule"] for item in payload["data"]["checks"] if item["status"] == "failed"}
        self.assertIn("trading_mode", failed)
        self.assertIn("strategy_validated", failed)

    def test_missing_snapshot_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, snapshot = fixtures(root)
            snapshot.unlink()
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context),
                    proposal=str(proposal),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        failed = {item["rule"] for item in payload["data"]["checks"] if item["status"] == "failed"}
        self.assertIn("broker_snapshot_present", failed)

    def test_fixture_snapshot_cannot_enter_normal_task(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, snapshot_path = fixtures(root)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot["test_fixture"] = True
            write_yaml(snapshot_path, snapshot)
            payload, exit_code = risk_cli.command_evaluate(
                SimpleNamespace(
                    context=str(context),
                    proposal=str(proposal),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        failed = {
            item["rule"]
            for item in payload["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("broker_snapshot_scope", failed)

    def test_same_evidence_reuses_immutable_decision(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = fixtures(root)
            original_root = risk_cli.DECISION_ROOT
            risk_cli.DECISION_ROOT = root / "decisions"
            try:
                first, first_exit = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        dry_run=False,
                    )
                )
                second, second_exit = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        dry_run=False,
                    )
                )
            finally:
                risk_cli.DECISION_ROOT = original_root
        self.assertEqual(first_exit, 0)
        self.assertEqual(second_exit, 0)
        self.assertEqual(first["data"]["decision_id"], second["data"]["decision_id"])
        self.assertEqual(first["data"]["artifact"], second["data"]["artifact"])

    def test_monitor_replay_is_state_idempotent_and_hashes_artifact_bytes(self) -> None:
        class FrozenDateTime(datetime):
            current = datetime(2026, 7, 28, 12, 0, tzinfo=TAIPEI)

            @classmethod
            def now(cls, tz=None):
                return cls.current.astimezone(tz) if tz else cls.current

        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, _, snapshot_path = fixtures(root)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot["as_of"] = "2026-07-28T11:55:00+08:00"
            write_yaml(snapshot_path, snapshot)
            original_root = risk_cli.DECISION_ROOT
            original_datetime = risk_cli.datetime
            risk_cli.DECISION_ROOT = root / "decisions"
            risk_cli.datetime = FrozenDateTime
            try:
                first, first_exit = risk_cli.command_monitor(
                    SimpleNamespace(
                        context=str(context),
                        positions=str(snapshot_path),
                        dry_run=False,
                    )
                )
                FrozenDateTime.current = datetime(
                    2026,
                    7,
                    28,
                    12,
                    5,
                    tzinfo=TAIPEI,
                )
                replay, replay_exit = risk_cli.command_monitor(
                    SimpleNamespace(
                        context=str(context),
                        positions=str(snapshot_path),
                        dry_run=False,
                    )
                )
                FrozenDateTime.current = datetime(
                    2026,
                    7,
                    28,
                    12,
                    20,
                    tzinfo=TAIPEI,
                )
                stale, stale_exit = risk_cli.command_monitor(
                    SimpleNamespace(
                        context=str(context),
                        positions=str(snapshot_path),
                        dry_run=False,
                    )
                )
            finally:
                risk_cli.DECISION_ROOT = original_root
                risk_cli.datetime = original_datetime
            artifact = Path(first["data"]["artifact"])
            artifact_hash = hashlib.sha256(artifact.read_bytes()).hexdigest()

        self.assertEqual((first_exit, replay_exit, stale_exit), (0, 0, 5))
        self.assertEqual(first["data"]["decision_id"], replay["data"]["decision_id"])
        self.assertEqual(first["data"]["artifact"], replay["data"]["artifact"])
        self.assertEqual(first["data"]["sha256"], artifact_hash)
        self.assertEqual(replay["data"]["sha256"], artifact_hash)
        self.assertNotEqual(first["data"]["decision_id"], stale["data"]["decision_id"])
        freshness = next(
            item
            for item in stale["data"]["checks"]
            if item["rule"] == "broker_snapshot_current"
        )
        self.assertEqual(freshness["actual"]["state"], "stale")

    def test_monitor_rejects_active_stop_condition(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, _, snapshot_path = fixtures(root)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot["active_stop_conditions"] = ["broker_snapshot_mismatch"]
            write_yaml(snapshot_path, snapshot)
            payload, exit_code = risk_cli.command_monitor(
                SimpleNamespace(
                    context=str(context),
                    positions=str(snapshot_path),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        self.assertEqual(payload["data"]["decision"], "rejected")
        failed = {item["rule"] for item in payload["data"]["checks"] if item["status"] == "failed"}
        self.assertIn("no_active_stop_condition", failed)

    def test_monitor_rejects_stale_loss_and_margin_breaches(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, _, snapshot_path = fixtures(root)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot["as_of"] = "2026-07-23T09:00:00+08:00"
            snapshot["daily_realized_pnl"] = -60000
            snapshot["daily_unrealized_pnl"] = 0
            snapshot["available_margin"] = 0
            write_yaml(snapshot_path, snapshot)
            payload, exit_code = risk_cli.command_monitor(
                SimpleNamespace(
                    context=str(context),
                    positions=str(snapshot_path),
                    dry_run=True,
                )
            )
        self.assertEqual(exit_code, 5)
        failed = {
            item["rule"]
            for item in payload["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("broker_snapshot_current", failed)
        self.assertIn("max_daily_loss", failed)
        self.assertIn("max_margin_utilization", failed)

    def test_explain_reads_persisted_decision(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = fixtures(root)
            original_root = risk_cli.DECISION_ROOT
            risk_cli.DECISION_ROOT = root / "decisions"
            try:
                evaluated, evaluate_exit = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        dry_run=False,
                    )
                )
                explained, explain_exit = risk_cli.command_explain(
                    SimpleNamespace(decision=evaluated["data"]["decision_id"])
                )
            finally:
                risk_cli.DECISION_ROOT = original_root
        self.assertEqual(evaluate_exit, 0)
        self.assertEqual(explain_exit, 0)
        self.assertEqual(
            explained["data"]["decision_id"],
            evaluated["data"]["decision_id"],
        )

    def test_authorize_execution_binds_exact_approved_evidence(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = fixtures(root, mode="simulation")
            original_decisions = risk_cli.DECISION_ROOT
            original_authorizations = risk_cli.AUTHORIZATION_ROOT
            risk_cli.DECISION_ROOT = root / "decisions"
            risk_cli.AUTHORIZATION_ROOT = root / "authorizations"
            output = risk_cli.AUTHORIZATION_ROOT / "authorization.json"
            try:
                evaluated, evaluate_exit = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        dry_run=False,
                    )
                )
                authorized, authorize_exit = (
                    risk_cli.command_authorize_execution(
                        SimpleNamespace(
                            context=str(context),
                            proposal=str(proposal),
                            decision=evaluated["data"]["artifact"],
                            output=str(output),
                            dry_run=False,
                        )
                    )
                )
                artifact = json.loads(output.read_text(encoding="utf-8"))
            finally:
                risk_cli.DECISION_ROOT = original_decisions
                risk_cli.AUTHORIZATION_ROOT = original_authorizations
        self.assertEqual(evaluate_exit, 0)
        self.assertEqual(authorize_exit, 0)
        self.assertTrue(authorized["data"]["authorized"])
        self.assertTrue(artifact["authorized"])
        self.assertEqual(artifact["mode"], "simulation")
        self.assertEqual(artifact["order"]["contract"], "TXF202608")
        self.assertEqual(artifact["order"]["quantity"], 1)
        self.assertEqual(
            artifact["risk_decision_id"],
            evaluated["data"]["decision_id"],
        )

    def test_simulation_capital_allows_zero_broker_margin_only_in_test_mode(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context_path, proposal_path, snapshot_path = fixtures(
                root,
                mode="simulation",
            )
            context = yaml.safe_load(context_path.read_text(encoding="utf-8"))
            context["test_only"] = True
            context["simulation_capital"] = {"initial_equity": 1000000}
            write_yaml(context_path, context)
            snapshot = yaml.safe_load(snapshot_path.read_text(encoding="utf-8"))
            snapshot.update(
                {
                    "environment": "simulation",
                    "simulation": True,
                    "production_accessed": False,
                    "available_margin": 0,
                    "equity": 0,
                }
            )
            snapshot_json = root / "snapshot.json"
            snapshot_json.write_text(json.dumps(snapshot), encoding="utf-8")
            proposal = yaml.safe_load(proposal_path.read_text(encoding="utf-8"))
            proposal["test_only"] = True
            proposal["account_snapshot"] = str(snapshot_json)
            ledger_root = root / "simulation-capital"
            ledger_path = ledger_root / "ledger.json"
            original_root = risk_cli.SIMULATION_CAPITAL_ROOT
            risk_cli.SIMULATION_CAPITAL_ROOT = ledger_root
            try:
                ledger, ledger_exit = risk_cli.command_simulation_capital(
                    SimpleNamespace(
                        context=str(context_path),
                        snapshot=str(snapshot_json),
                        output=str(ledger_path),
                        dry_run=False,
                    )
                )
                proposal["simulation_capital_ledger"] = str(ledger_path)
                write_yaml(proposal_path, proposal)
                evaluated, evaluate_exit = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context_path),
                        proposal=str(proposal_path),
                        dry_run=True,
                    )
                )
            finally:
                risk_cli.SIMULATION_CAPITAL_ROOT = original_root
        self.assertEqual((ledger_exit, evaluate_exit), (0, 0))
        self.assertEqual(ledger["data"]["initial_equity"], 1000000.0)
        self.assertEqual(evaluated["data"]["decision"], "approved")
        failed = [
            item for item in evaluated["data"]["checks"] if item["status"] == "failed"
        ]
        self.assertEqual(failed, [])

    def test_authorize_execution_rejects_modified_proposal(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = fixtures(root)
            original_decisions = risk_cli.DECISION_ROOT
            original_authorizations = risk_cli.AUTHORIZATION_ROOT
            risk_cli.DECISION_ROOT = root / "decisions"
            risk_cli.AUTHORIZATION_ROOT = root / "authorizations"
            output = risk_cli.AUTHORIZATION_ROOT / "authorization.json"
            try:
                evaluated, _ = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        dry_run=False,
                    )
                )
                changed = yaml.safe_load(proposal.read_text(encoding="utf-8"))
                changed["order"]["quantity"] = 2
                write_yaml(proposal, changed)
                authorized, exit_code = risk_cli.command_authorize_execution(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        decision=evaluated["data"]["artifact"],
                        output=str(output),
                        dry_run=False,
                    )
                )
            finally:
                risk_cli.DECISION_ROOT = original_decisions
                risk_cli.AUTHORIZATION_ROOT = original_authorizations
        self.assertEqual(exit_code, 5)
        self.assertFalse(authorized["data"]["authorized"])
        self.assertFalse(output.exists())
        failed = {
            item["rule"]
            for item in authorized["data"]["checks"]
            if item["status"] == "failed"
        }
        self.assertIn("proposal_evidence_hash", failed)

    def test_authorize_execution_rejects_risk_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            context, proposal, _ = fixtures(root, quantity=3)
            original_decisions = risk_cli.DECISION_ROOT
            original_authorizations = risk_cli.AUTHORIZATION_ROOT
            risk_cli.DECISION_ROOT = root / "decisions"
            risk_cli.AUTHORIZATION_ROOT = root / "authorizations"
            output = risk_cli.AUTHORIZATION_ROOT / "authorization.json"
            try:
                evaluated, evaluate_exit = risk_cli.command_evaluate(
                    SimpleNamespace(
                        context=str(context),
                        proposal=str(proposal),
                        dry_run=False,
                    )
                )
                authorized, authorize_exit = (
                    risk_cli.command_authorize_execution(
                        SimpleNamespace(
                            context=str(context),
                            proposal=str(proposal),
                            decision=evaluated["data"]["artifact"],
                            output=str(output),
                            dry_run=False,
                        )
                    )
                )
            finally:
                risk_cli.DECISION_ROOT = original_decisions
                risk_cli.AUTHORIZATION_ROOT = original_authorizations
        self.assertEqual(evaluate_exit, 5)
        self.assertEqual(authorize_exit, 5)
        self.assertFalse(authorized["data"]["authorized"])
        self.assertFalse(output.exists())


if __name__ == "__main__":
    unittest.main()
