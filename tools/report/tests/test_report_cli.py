import importlib.util
import io
import json
import tempfile
import unittest
from argparse import Namespace
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "report.py"
SPEC = importlib.util.spec_from_file_location("report_cli_under_test", MODULE_PATH)
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)
OPS_MODULE_PATH = MODULE_PATH.parents[2] / "ops" / "bin" / "ops.py"
OPS_SPEC = importlib.util.spec_from_file_location("ops_cli_runtime_integration", OPS_MODULE_PATH)
OPS = importlib.util.module_from_spec(OPS_SPEC)
OPS_SPEC.loader.exec_module(OPS)


def write_test_pretrigger_observation(
    *, root, path, automation_id, definition_path, prefix
):
    configuration_sha256 = REPORT.hashlib.sha256(
        f"{prefix}-pre-trigger-config".encode()
    ).hexdigest()
    definition_sha256 = REPORT.hashlib.sha256(
        f"{prefix}-toml-definition".encode()
    ).hexdigest()
    transition_sha256 = REPORT.hashlib.sha256(
        f"{prefix}-transition-lineage".encode()
    ).hexdigest()
    document = {
        "automation_control_plane_observation_schema_version": 1,
        "automation_id": automation_id,
        "observed_at": "2026-07-27T23:55:00+08:00",
        "automation_definition": {
            "path": definition_path.relative_to(root).as_posix(),
            "sha256": REPORT.digest(definition_path),
        },
        "configuration_verified": True,
        "runtime_verified": False,
        "configuration": {
            "status": "PAUSED",
            "sha256": configuration_sha256,
            "definition_sha256": definition_sha256,
            "transition_lineage_sha256": transition_sha256,
            "transition_lineage_dynamic_fields": ["status", "updated_at"],
        },
        "checks": [{
            "rule": "definition_sha256_matches_registry",
            "passed": True,
            "actual": definition_sha256,
            "limit": definition_sha256,
        }],
        "new_risk_permitted": False,
        "capital_effect": "none",
    }
    path.write_text(json.dumps(document, ensure_ascii=False) + "\n", encoding="utf-8")
    return document


def write_test_runtime_post_pause_evidence(
    *, root, evidence_root, plan_artifact, release_id, automation_id, prefix,
    runtime_at, paused_at
):
    plan = json.loads(plan_artifact.read_text(encoding="utf-8"))
    pre_ref = plan["bindings"]["automation_config_observation"]
    pre = json.loads((root / pre_ref["path"]).read_text(encoding="utf-8"))
    pre_config = pre["configuration"]
    current_sha = REPORT.hashlib.sha256(f"{prefix}-active".encode()).hexdigest()
    versioned_sha = REPORT.hashlib.sha256(
        f"{prefix}-versioned-definition".encode()
    ).hexdigest()
    plan_ref = {
        "path": plan_artifact.relative_to(root).as_posix(),
        "sha256": REPORT.digest(plan_artifact),
        "qa_plan_id": plan["qa_plan_id"],
    }
    lineage = {
        "binding_mode": "runtime_transition_lineage",
        "pre_trigger_status": "PAUSED",
        "pre_trigger_exact_sha256": pre_config["sha256"],
        "current_status": "ACTIVE",
        "current_exact_sha256": current_sha,
        "normalized_definition_sha256": pre_config["definition_sha256"],
        "transition_lineage_sha256": pre_config["transition_lineage_sha256"],
        "allowed_dynamic_fields": ["status", "updated_at"],
        "post_runtime_required_status": "PAUSED",
        "post_runtime_paused_observation_required": True,
    }
    zero = {
        "investment_decision": False,
        "market_investment_analysis": False,
        "portfolio_access": False,
        "risk_access": False,
        "broker_access": False,
        "simulation_access": False,
        "new_risk": False,
        "paper_new_risk_confirmation": False,
        "canary_permitted": False,
        "watchdog_permitted": False,
        "live_effect": "none",
    }
    runtime = {
        "ops_qa_runtime_smoke_artifact_schema_version": 2,
        "artifact_id": f"{prefix}-runtime",
        "created_at": runtime_at,
        "release_id": release_id,
        "qa_plan": plan_ref,
        "automation_id": automation_id,
        "decision": "passed",
        "runtime_identity": {
            "formal_runtime_identity_verified": True,
            "release_id": release_id,
            "scenario_id": REPORT.AUTOMATION_RUNTIME_SCENARIO_ID,
            "qa_plan": plan_ref,
            "automation_id": automation_id,
            "automation_definition": plan["bindings"]["automation_definition"],
            "configured_status": "ACTIVE",
            "configured_status_phase": "bounded_trigger",
            "pre_trigger_config_sha256": pre_config["sha256"],
            "current_config_sha256": current_sha,
            "normalized_automation_definition_sha256": versioned_sha,
            "pre_trigger_configuration_observation": {
                "path": pre_ref["path"],
                "sha256": pre_ref["sha256"],
                "configuration_sha256": pre_config["sha256"],
                "configuration_definition_sha256": pre_config["definition_sha256"],
                "transition_lineage_sha256": pre_config["transition_lineage_sha256"],
            },
            "configuration_transition_lineage": lineage,
            "post_runtime_paused_observation_required": True,
            "post_runtime_paused_observation_verified": False,
            "zero_transaction_authority": zero,
        },
        "investment_decision": False,
        "risk_access": False,
        "broker_access": False,
        "new_risk": False,
        "live_effect": "none",
    }
    runtime_path = evidence_root / f"{prefix}-runtime.json"
    runtime_path.write_text(json.dumps(runtime, ensure_ascii=False) + "\n", encoding="utf-8")
    paused = {
        "automation_control_plane_observation_schema_version": 1,
        "observation_id": f"{prefix}-post-paused",
        "observed_at": paused_at,
        "automation_id": automation_id,
        "automation_definition": plan["bindings"]["automation_definition"],
        "configuration": {
            "status": "PAUSED",
            "sha256": REPORT.hashlib.sha256(f"{prefix}-paused".encode()).hexdigest(),
            "definition_sha256": lineage["normalized_definition_sha256"],
            "transition_lineage_sha256": lineage["transition_lineage_sha256"],
            "transition_lineage_dynamic_fields": ["status", "updated_at"],
        },
        "configuration_verified": True,
        "runtime_verified": False,
        "new_risk_permitted": False,
        "capital_effect": "none",
    }
    paused_path = evidence_root / f"{prefix}-post-paused.json"
    paused_path.write_text(json.dumps(paused, ensure_ascii=False) + "\n", encoding="utf-8")
    return [
        {"type": "ops_qa_runtime_smoke", "path": runtime_path.relative_to(root).as_posix(), "sha256": REPORT.digest(runtime_path)},
        {"type": "automation_config_inspection", "path": paused_path.relative_to(root).as_posix(), "sha256": REPORT.digest(paused_path)},
    ]


class ReportTests(unittest.TestCase):
    def test_health_lists_operational_qa_commands(self):
        payload, code = REPORT.command_health(Namespace())
        self.assertEqual(code, 0)
        commands = payload["data"]["implemented_commands"]
        self.assertIn("operational-qa-plan", commands)
        self.assertIn("operational-qa", commands)
        self.assertIn("automation-runtime-inspect", commands)
        self.assertIn("heartbeat-automation-inspect", commands)
        self.assertIn("heartbeat-automation-verify", commands)

    def test_audit_lifecycle_policy_classifies_only_explicit_retired_parse_failures(self):
        original_root = REPORT.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            policy_path = (
                root
                / "workspace"
                / "governance"
                / "audit"
                / "global-audit-lifecycle-policy-1.0.0.yaml"
            )
            policy_path.parent.mkdir(parents=True, exist_ok=True)
            policy_path.write_text(
                REPORT.yaml.safe_dump(
                    {
                        "global_audit_lifecycle_policy_schema_version": 1,
                        "policy_id": "test-policy",
                        "version": "1.0.0",
                        "status": "active",
                        "raw_content_accessed": False,
                        "entries": [
                            {
                                "entry_id": "retired-evidence",
                                "path_prefixes": ["workspace/qa/evidence/retired/"],
                                "classification": "legacy_retired_integrity",
                                "blocking": False,
                                "preserve_in_place": True,
                                "raw_content_accessed": False,
                            }
                        ],
                    },
                    allow_unicode=True,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            retired = root / "workspace" / "qa" / "evidence" / "retired" / "invalid.json"
            current = root / "workspace" / "qa" / "evidence" / "current" / "invalid.json"
            retired.parent.mkdir(parents=True, exist_ok=True)
            current.parent.mkdir(parents=True, exist_ok=True)
            retired.write_bytes(b"\xff\xfe{\x00\n\x00")
            current.write_bytes(b"\xff\xfe{\x00\n\x00")

            checks = []
            REPORT.audit_evidence_hashes(checks)
            retired_check = next(item for item in checks if item["path"] == str(retired))
            current_check = next(item for item in checks if item["path"] == str(current))
            self.assertFalse(retired_check["passed"])
            self.assertFalse(retired_check["blocking"])
            self.assertEqual(retired_check["classification"], "legacy_retired_integrity")
            self.assertFalse(current_check["passed"])
            self.assertTrue(current_check["blocking"])
            self.assertEqual(current_check["classification"], "current_integrity")
        REPORT.ROOT = original_root

    def test_immutable_write_is_atomic_idempotent_and_conflict_safe(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            same_target = root / "same.json"
            same_barrier = REPORT.threading.Barrier(8)

            def write_same(_):
                same_barrier.wait()
                REPORT.immutable_write(same_target, '{"value":"same"}\n')

            with ThreadPoolExecutor(max_workers=8) as executor:
                list(executor.map(write_same, range(8)))
            self.assertEqual(same_target.read_bytes(), b'{"value":"same"}\n')

            conflict_target = root / "conflict.json"
            conflict_barrier = REPORT.threading.Barrier(2)

            def write_conflict(content):
                conflict_barrier.wait()
                try:
                    REPORT.immutable_write(conflict_target, content)
                    return None
                except REPORT.CliError as exc:
                    return exc.error_code

            contents = ['{"winner":1}\n', '{"winner":2}\n']
            with ThreadPoolExecutor(max_workers=2) as executor:
                outcomes = list(executor.map(write_conflict, contents))
            self.assertEqual(outcomes.count(None), 1)
            self.assertEqual(outcomes.count("report_conflict"), 1)
            self.assertIn(conflict_target.read_text(encoding="utf-8"), contents)
            self.assertEqual(list(root.glob(".*.tmp")), [])

    def test_immutable_write_does_not_publish_partial_content(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            target = root / "evidence.json"
            with patch.object(REPORT.os, "fsync", side_effect=OSError("disk fault")):
                with self.assertRaises(OSError):
                    REPORT.immutable_write(target, '{"complete":true}\n')
            self.assertFalse(target.exists())
            self.assertEqual(list(root.glob(".*.tmp")), [])

    def test_validation_report_uses_verified_artifacts(self):
        original_root = REPORT.ROOT
        original_validation_root = REPORT.VALIDATION_ROOT
        original_report_root = REPORT.REPORT_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            REPORT.VALIDATION_ROOT = root / "validation"
            REPORT.REPORT_ROOT = root / "reports"
            run_root = root / "runs"
            run_root.mkdir()
            result = {
                "engine_version": "1.2.0",
                "result": {
                    "sample": {"start": "2020-01-01", "end": "2020-12-31"},
                    "metrics": {
                        "total_return_price_normalized": 0.1,
                        "sharpe_zero_rate": 0.8,
                        "max_drawdown": -0.1,
                        "signal_changes": 4,
                        "market_exposure_ratio": 0.3,
                        "cash_ratio": 0.7,
                        "forbidden_regime_exposure_ratio": 0,
                        "uncertain_regime_exposure_ratio": 0,
                    },
                    "regime_evidence": {
                        "regime_spec_id": "tx-test",
                        "regime_spec_version": "1.0.0",
                    },
                },
            }
            baseline = run_root / "baseline.json"
            walk_forward = run_root / "walk-forward.json"
            baseline.write_text(json.dumps(result), encoding="utf-8")
            walk_forward.write_text(json.dumps(result), encoding="utf-8")
            validation = {
                "validation_id": "val-test",
                "created_at": "2026-07-23T00:00:00+08:00",
                "strategy_id": "tx-test",
                "strategy_version": "0.1.0",
                "decision": "rejected",
                "checks": [{"rule": "positive_return", "passed": False}],
                "evidence": [
                    {
                        "type": "baseline_run",
                        "path": str(baseline),
                        "sha256": REPORT.digest(baseline),
                    },
                    {
                        "type": "walk_forward",
                        "path": str(walk_forward),
                        "sha256": REPORT.digest(walk_forward),
                    },
                ],
            }
            validation_path = REPORT.VALIDATION_ROOT / "val-test.json"
            validation_path.parent.mkdir()
            validation_path.write_text(json.dumps(validation), encoding="utf-8")
            payload, code = REPORT.command_validation(
                Namespace(validation="val-test", cycle="2026-07-23")
            )
            self.assertEqual(code, 0)
            artifact = Path(payload["data"]["artifact"])
            self.assertTrue(artifact.is_file())
            self.assertIn("Validation ID", artifact.read_text(encoding="utf-8"))
        REPORT.ROOT = original_root
        REPORT.VALIDATION_ROOT = original_validation_root
        REPORT.REPORT_ROOT = original_report_root

    def test_validation_command_uses_one_snapshot_for_result_and_backtest_evidence(self):
        original_root = REPORT.ROOT
        original_validation_root = REPORT.VALIDATION_ROOT
        original_report_root = REPORT.REPORT_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            REPORT.VALIDATION_ROOT = root / "validation"
            REPORT.REPORT_ROOT = root / "reports"
            run_root = root / "runs"
            run_root.mkdir()
            original_result = {
                "engine_version": "1.2.0",
                "result": {
                    "sample": {"start": "2020-01-01", "end": "2020-12-31"},
                    "metrics": {
                        "total_return_price_normalized": 0.1,
                        "sharpe_zero_rate": 0.8,
                        "max_drawdown": -0.1,
                        "signal_changes": 4,
                        "market_exposure_ratio": 0.3,
                        "cash_ratio": 0.7,
                        "forbidden_regime_exposure_ratio": 0,
                        "uncertain_regime_exposure_ratio": 0,
                    },
                    "regime_evidence": {
                        "regime_spec_id": "tx-snapshot",
                        "regime_spec_version": "1.0.0",
                    },
                },
            }
            replacement_result = json.loads(json.dumps(original_result))
            replacement_result["result"]["metrics"][
                "total_return_price_normalized"
            ] = 0.99
            baseline = run_root / "baseline.json"
            walk_forward = run_root / "walk-forward.json"
            baseline.write_text(json.dumps(original_result), encoding="utf-8")
            walk_forward.write_text(json.dumps(original_result), encoding="utf-8")
            validation = {
                "validation_id": "val-snapshot",
                "created_at": "2026-08-02T00:00:00+08:00",
                "strategy_id": "tx-snapshot",
                "strategy_version": "0.1.0",
                "decision": "rejected",
                "checks": [{"rule": "positive_return", "passed": False}],
                "evidence": [
                    {
                        "type": "baseline_run",
                        "path": str(baseline),
                        "sha256": REPORT.digest(baseline),
                    },
                    {
                        "type": "walk_forward",
                        "path": str(walk_forward),
                        "sha256": REPORT.digest(walk_forward),
                    },
                ],
            }
            validation_path = REPORT.VALIDATION_ROOT / "val-snapshot.json"
            validation_path.parent.mkdir()
            validation_path.write_text(json.dumps(validation), encoding="utf-8")
            replacement_validation = {
                **validation,
                "decision": "race_replacement_must_not_be_used",
            }
            original_snapshots = {
                validation_path.resolve(): validation_path.read_bytes(),
                baseline.resolve(): baseline.read_bytes(),
                walk_forward.resolve(): walk_forward.read_bytes(),
            }
            replacements = {
                validation_path.resolve(): json.dumps(
                    replacement_validation
                ).encode("utf-8"),
                baseline.resolve(): json.dumps(replacement_result).encode("utf-8"),
                walk_forward.resolve(): json.dumps(replacement_result).encode(
                    "utf-8"
                ),
            }
            byte_reads = {path: 0 for path in original_snapshots}
            text_reads = {path: 0 for path in original_snapshots}
            original_read_bytes = Path.read_bytes
            original_read_text = Path.read_text

            def replace_after_bytes_snapshot(path):
                encoded = original_read_bytes(path)
                resolved = path.resolve()
                if resolved in byte_reads:
                    byte_reads[resolved] += 1
                    if byte_reads[resolved] == 1:
                        path.write_bytes(replacements[resolved])
                return encoded

            def replace_after_legacy_text_parse(path, *args, **kwargs):
                text = original_read_text(path, *args, **kwargs)
                resolved = path.resolve()
                if resolved in text_reads:
                    text_reads[resolved] += 1
                    if byte_reads[resolved] == 0:
                        path.write_bytes(replacements[resolved])
                return text

            try:
                with patch.object(
                    Path,
                    "read_bytes",
                    new=replace_after_bytes_snapshot,
                ), patch.object(
                    Path,
                    "read_text",
                    new=replace_after_legacy_text_parse,
                ):
                    payload, code = REPORT.command_validation(
                        Namespace(validation="val-snapshot", cycle="2026-08-02")
                    )
            finally:
                REPORT.ROOT = original_root
                REPORT.VALIDATION_ROOT = original_validation_root
                REPORT.REPORT_ROOT = original_report_root

            self.assertEqual(code, 0)
            self.assertEqual(payload["data"]["decision"], "rejected")
            evidence_by_type = {
                item["type"]: item for item in payload["evidence"]
            }
            self.assertEqual(
                evidence_by_type["validation_result"]["sha256"],
                REPORT.digest_bytes(original_snapshots[validation_path.resolve()]),
            )
            self.assertEqual(
                evidence_by_type["baseline_run"]["sha256"],
                REPORT.digest_bytes(original_snapshots[baseline.resolve()]),
            )
            self.assertEqual(
                evidence_by_type["walk_forward"]["sha256"],
                REPORT.digest_bytes(original_snapshots[walk_forward.resolve()]),
            )
            self.assertEqual(set(byte_reads.values()), {1})
            self.assertEqual(set(text_reads.values()), {0})
            report_text = Path(payload["data"]["artifact"]).read_text(
                encoding="utf-8"
            )
            self.assertIn("10.00%", report_text)
            self.assertNotIn("99.00%", report_text)

    def test_percent_formats_none_and_ratio(self):
        self.assertEqual(REPORT.percent(None), "N/A")
        self.assertEqual(REPORT.percent(0.125), "12.50%")

    def test_directional_carry_report_does_not_claim_max_volume_roll(self):
        baseline = {
            "engine_version": "1.9.0",
            "data_method": (
                "day_session_adjacent_month_curve_signal_"
                "explicit_near_contract_settlement"
            ),
            "result": {
                "sample": {"start": "2020-01-01", "end": "2020-12-31"},
                "metrics": {
                    "total_return_price_normalized": 0.1,
                    "sharpe_zero_rate": 0.8,
                    "max_drawdown": -0.1,
                    "signal_changes": 4,
                    "market_exposure_ratio": 0.3,
                    "cash_ratio": 0.7,
                    "forbidden_regime_exposure_ratio": 0,
                    "uncertain_regime_exposure_ratio": 0,
                },
                "regime_evidence": {
                    "regime_spec_id": "tx-test",
                    "regime_spec_version": "1.0.0",
                },
            },
        }
        validation = {
            "validation_id": "val-directional",
            "created_at": "2026-07-24T00:00:00+08:00",
            "strategy_id": "tx-directional-carry",
            "strategy_version": "0.1.0",
            "decision": "validated_candidate",
            "checks": [],
        }
        loaded = [
            ({"type": "baseline_run"}, Path("baseline.json"), baseline),
            ({"type": "walk_forward"}, Path("walk.json"), baseline),
        ]

        content = REPORT.build_validation_report(
            validation,
            loaded,
            "2026-07-24",
        )

        self.assertIn("事前明確 near 契約", content)
        self.assertNotIn("每日最大成交量契約換月", content)

    def test_failed_validation_report_does_not_invent_performance(self):
        original_root = REPORT.ROOT
        original_validation_root = REPORT.VALIDATION_ROOT
        original_report_root = REPORT.REPORT_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            REPORT.VALIDATION_ROOT = root / "validation"
            REPORT.REPORT_ROOT = root / "reports"
            run_root = root / "runs"
            run_root.mkdir()
            failed = {
                "run_id": "bt-failed",
                "engine_version": "1.7.1",
                "execution_status": "failed",
                "strategy_id": "tx-test",
                "strategy_version": "0.1.0",
                "regime_spec_id": "tx-test-regime",
                "regime_spec_version": "1.0.0",
                "result": None,
                "integrity_failure": {
                    "code": "held_leg_price_missing",
                    "message": "持有腿缺價",
                    "details": {
                        "valuation_date": "2020-02-19",
                        "near_contract": "202002",
                        "next_contract": "202003",
                        "missing_legs": ["near"],
                    },
                },
            }
            failed_path = run_root / "failed.json"
            failed_path.write_text(json.dumps(failed), encoding="utf-8")
            validation = {
                "validation_id": "val-failed",
                "created_at": "2026-07-24T00:00:00+08:00",
                "strategy_id": "tx-test",
                "strategy_version": "0.1.0",
                "decision": "rejected",
                "short_circuit_reason": "integrity_failure",
                "unexecuted_evidence_groups": [
                    "walk_forward",
                    "parameter_stability",
                    "cost_stress",
                ],
                "checks": [
                    {
                        "rule": "backtest_integrity_failure",
                        "passed": False,
                    }
                ],
                "evidence": [
                    {
                        "type": "failed_baseline_run",
                        "path": str(failed_path),
                        "sha256": REPORT.digest(failed_path),
                    }
                ],
            }
            validation_path = REPORT.VALIDATION_ROOT / "val-failed.json"
            validation_path.parent.mkdir()
            validation_path.write_text(json.dumps(validation), encoding="utf-8")
            try:
                payload, code = REPORT.command_validation(
                    Namespace(validation="val-failed", cycle="2026-07-24")
                )
                content = Path(payload["data"]["artifact"]).read_text(
                    encoding="utf-8"
                )
            finally:
                REPORT.ROOT = original_root
                REPORT.VALIDATION_ROOT = original_validation_root
                REPORT.REPORT_ROOT = original_report_root
        self.assertEqual(code, 0)
        self.assertIn("完整性硬失敗", content)
        self.assertIn("不得推測", content)
        self.assertIn("held_leg_price_missing", content)
        self.assertNotIn("總報酬：", content)

    def test_readiness_report_verifies_evidence_and_preserves_lifecycle(self):
        original_root = REPORT.ROOT
        original_readiness_root = REPORT.READINESS_ROOT
        original_report_root = REPORT.REPORT_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            REPORT.READINESS_ROOT = root / "readiness"
            REPORT.REPORT_ROOT = root / "reports"
            evidence_root = root / "evidence"
            evidence_root.mkdir()
            evidence_items = []
            for evidence_type, extension, content in (
                ("readiness_plan", "yaml", "plan_id: test\n"),
                ("enriched_backtest_run", "json", "{}\n"),
                ("validation_result", "json", "{}\n"),
            ):
                path = evidence_root / f"{evidence_type}.{extension}"
                path.write_text(content, encoding="utf-8")
                evidence_items.append(
                    {
                        "type": evidence_type,
                        "path": str(path),
                        "sha256": REPORT.digest(path),
                    }
                )
            readiness = {
                "readiness_id": "ready-test",
                "created_at": "2026-07-24T00:00:00+08:00",
                "strategy_id": "tx-directional-carry",
                "strategy_version": "0.1.0",
                "decision": "needs_prospective_evidence",
                "lifecycle_effect": "none",
                "account_equity_model": {
                    "initial_equity_twd": 1000000,
                    "ending_equity_twd": 1100000,
                    "minimum_equity_twd": 900000,
                    "total_return_on_initial_equity": 0.1,
                    "annualized_sharpe_zero_rate": 0.6,
                    "maximum_drawdown": -0.2,
                    "maximum_margin_utilization": 0.35,
                    "worst_daily_pnl_twd": -100000,
                },
                "selection_bias_model": {
                    "family_trial_count": 15,
                    "project_backtest_artifact_count_before_validation": 107,
                    "observed_sharpe": 0.6,
                    "expected_maximum_sharpe": 0.3,
                    "probabilistic_sharpe_ratio_vs_zero": 0.99,
                    "deflated_sharpe_ratio": 0.87,
                    "skewness_population_moment": 2.7,
                    "pearson_kurtosis_population_moment": 64.0,
                    "project_wide_dsr_not_computed_reason": "異質試驗",
                },
                "portfolio_marginal_model": {
                    "existing_portfolio": "cash_only",
                    "existing_active_strategy_count": 0,
                    "candidate_marginal_total_return": 0.1,
                    "candidate_marginal_sharpe": 0.6,
                    "candidate_marginal_max_drawdown": -0.2,
                    "correlation_reason": "現金變異數為零",
                },
                "checks": [
                    {
                        "rule": "minimum_deflated_sharpe_ratio",
                        "passed": False,
                        "actual": 0.87,
                        "limit": 0.95,
                        "failure_effect": "needs_prospective_evidence",
                    }
                ],
                "evidence": evidence_items,
            }
            readiness_path = REPORT.READINESS_ROOT / "ready-test.json"
            readiness_path.parent.mkdir()
            readiness_path.write_text(json.dumps(readiness), encoding="utf-8")
            try:
                payload, code = REPORT.command_readiness(
                    Namespace(readiness="ready-test", cycle="2026-07-24")
                )
                content = Path(payload["data"]["artifact"]).read_text(
                    encoding="utf-8"
                )
            finally:
                REPORT.ROOT = original_root
                REPORT.READINESS_ROOT = original_readiness_root
                REPORT.REPORT_ROOT = original_report_root
        self.assertEqual(code, 0)
        self.assertIn("needs_prospective_evidence", content)
        self.assertIn("不批准 Paper", content)
        self.assertIn("minimum_deflated_sharpe_ratio", content)

    def test_readiness_report_supports_structured_failed_check_values(self):
        content = REPORT.build_readiness_report(
            {
                "readiness_id": "ready-structured",
                "created_at": "2026-07-25T00:00:00+08:00",
                "strategy_id": "tx-directional-carry",
                "strategy_version": "0.1.0",
                "decision": "not_ready",
                "lifecycle_effect": "none",
                "checks": [
                    {
                        "rule": "pretrade_planned_loss_bound_enforced",
                        "passed": False,
                        "actual": {"implemented": False},
                        "limit": {
                            "implemented": True,
                            "maximum_planned_loss_twd": 4000,
                        },
                        "failure_effect": "not_ready",
                    }
                ],
            },
            "2026-07-25",
        )
        self.assertIn("pretrade_planned_loss_bound_enforced", content)
        self.assertIn('"implemented": false', content)

    def test_risk_stress_report_verifies_evidence(self):
        originals = {
            "ROOT": REPORT.ROOT,
            "STRESS_ROOT": REPORT.STRESS_ROOT,
            "RISK_REPORT_ROOT": REPORT.RISK_REPORT_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            REPORT.STRESS_ROOT = root / "workspace" / "risk" / "stress"
            REPORT.RISK_REPORT_ROOT = root / "reports" / "risk"
            evidence = []
            for index, evidence_type in enumerate(
                (
                    "backtest_run",
                    "execution_profile",
                    "investment_mandate",
                    "market_data",
                )
            ):
                path = root / "evidence" / f"{index}.json"
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("{}\n", encoding="utf-8")
                evidence.append(
                    {
                        "type": evidence_type,
                        "path": str(path),
                        "sha256": REPORT.digest(path),
                    }
                )
            stress = {
                "stress_id": "stress-test",
                "created_at": "2026-07-25T00:00:00+08:00",
                "strategy_id": "tx-directional-carry",
                "strategy_version": "0.1.0",
                "decision": "account_limits_failed",
                "signal_product": "TX",
                "execution_product": "TMF",
                "account_model": {
                    "initial_equity_twd": 200000,
                    "worst_daily_pnl_twd": -14780,
                },
                "protective_stop_model": {"gap_overrun_trades": 9},
                "checks": [
                    {
                        "rule": "maximum_daily_loss",
                        "passed": False,
                        "actual": -14780,
                        "limit": -10000,
                    }
                ],
                "evidence": evidence,
            }
            path = REPORT.STRESS_ROOT / "stress.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(stress), encoding="utf-8")
            try:
                payload, code = REPORT.command_risk_stress(
                    Namespace(stress="stress-test", cycle="2026-07-25")
                )
                content = Path(payload["data"]["artifact"]).read_text(
                    encoding="utf-8"
                )
            finally:
                for name, value in originals.items():
                    setattr(REPORT, name, value)
        self.assertEqual(code, 0)
        self.assertIn("account_limits_failed", content)
        self.assertIn("maximum_daily_loss", content)
        self.assertIn("不批准 Paper", content)


class OperationalReportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.originals = {
            "ROOT": REPORT.ROOT,
            "VALIDATION_ROOT": REPORT.VALIDATION_ROOT,
            "READINESS_ROOT": REPORT.READINESS_ROOT,
            "STRESS_ROOT": REPORT.STRESS_ROOT,
            "REPORT_ROOT": REPORT.REPORT_ROOT,
            "RISK_REPORT_ROOT": REPORT.RISK_REPORT_ROOT,
            "AUDIT_ROOT": REPORT.AUDIT_ROOT,
            "NOTIFICATION_ROOT": REPORT.NOTIFICATION_ROOT,
            "NOTIFICATION_RECEIPT_ROOT": REPORT.NOTIFICATION_RECEIPT_ROOT,
            "DECISION_ROOT": REPORT.DECISION_ROOT,
            "TOOL_GAP_ROOT": REPORT.TOOL_GAP_ROOT,
            "TOOL_GAP_RESOLUTION_ROOT": REPORT.TOOL_GAP_RESOLUTION_ROOT,
            "HANDOFF_ROOT": REPORT.HANDOFF_ROOT,
            "RUN_ROOT": REPORT.RUN_ROOT,
            "LIVE_READINESS_VERIFIED_ROOT": REPORT.LIVE_READINESS_VERIFIED_ROOT,
            "LIVE_READINESS_SNAPSHOT_ROOT": REPORT.LIVE_READINESS_SNAPSHOT_ROOT,
            "AUTOMATION_CONTRACT_ROOT": REPORT.AUTOMATION_CONTRACT_ROOT,
            "AUTOMATION_RUN_LEDGER_ROOT": REPORT.AUTOMATION_RUN_LEDGER_ROOT,
            "AUTOMATION_READINESS_ROOT": REPORT.AUTOMATION_READINESS_ROOT,
            "AUTOMATION_CANARY_ROOT": REPORT.AUTOMATION_CANARY_ROOT,
            "AUTOMATION_WATCHDOG_ROOT": REPORT.AUTOMATION_WATCHDOG_ROOT,
            "AUTOMATION_CONTROL_PLANE_ROOT": REPORT.AUTOMATION_CONTROL_PLANE_ROOT,
            "OPERATIONAL_PREFLIGHT_ROOT": REPORT.OPERATIONAL_PREFLIGHT_ROOT,
            "OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT": (
                REPORT.OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT
            ),
            "OPERATIONAL_QA_PLAN_ROOT": REPORT.OPERATIONAL_QA_PLAN_ROOT,
            "OPERATIONAL_QA_DECISION_ROOT": REPORT.OPERATIONAL_QA_DECISION_ROOT,
        }
        REPORT.ROOT = self.root
        REPORT.VALIDATION_ROOT = self.root / "workspace" / "validation" / "results"
        REPORT.READINESS_ROOT = self.root / "workspace" / "validation" / "readiness"
        REPORT.STRESS_ROOT = self.root / "workspace" / "risk" / "stress"
        REPORT.REPORT_ROOT = self.root / "reports" / "daily"
        REPORT.RISK_REPORT_ROOT = self.root / "reports" / "risk"
        REPORT.AUDIT_ROOT = self.root / "reports" / "audit"
        REPORT.NOTIFICATION_ROOT = self.root / "workspace" / "notifications" / "outbox"
        REPORT.NOTIFICATION_RECEIPT_ROOT = (
            self.root / "workspace" / "notifications" / "receipts"
        )
        REPORT.DECISION_ROOT = self.root / "workspace" / "decisions"
        REPORT.TOOL_GAP_ROOT = self.root / "workspace" / "tool-gaps"
        REPORT.TOOL_GAP_RESOLUTION_ROOT = REPORT.TOOL_GAP_ROOT / "resolutions"
        REPORT.HANDOFF_ROOT = self.root / "workspace" / "handoffs"
        REPORT.RUN_ROOT = self.root / "workspace" / "runs"
        REPORT.LIVE_READINESS_VERIFIED_ROOT = (
            self.root / "workspace" / "live-readiness" / "verified"
        )
        REPORT.LIVE_READINESS_SNAPSHOT_ROOT = (
            self.root / "workspace" / "live-readiness" / "snapshots"
        )
        REPORT.AUTOMATION_CONTRACT_ROOT = self.root / "workspace" / "automation" / "contracts"
        REPORT.AUTOMATION_RUN_LEDGER_ROOT = self.root / "workspace" / "automation" / "run-ledger"
        REPORT.AUTOMATION_READINESS_ROOT = self.root / "workspace" / "automation" / "readiness"
        REPORT.AUTOMATION_CANARY_ROOT = self.root / "workspace" / "automation" / "canary"
        REPORT.AUTOMATION_WATCHDOG_ROOT = self.root / "workspace" / "automation" / "watchdog"
        REPORT.AUTOMATION_CONTROL_PLANE_ROOT = self.root / "workspace" / "automation" / "control-plane"
        REPORT.OPERATIONAL_PREFLIGHT_ROOT = (
            self.root / "workspace" / "release-preflight" / "results"
        )
        REPORT.OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT = (
            self.root / "workspace" / "release-preflight" / "supersessions"
        )
        REPORT.OPERATIONAL_QA_PLAN_ROOT = (
            self.root / "workspace" / "qa" / "test-plans"
        )
        REPORT.OPERATIONAL_QA_DECISION_ROOT = (
            self.root / "workspace" / "qa" / "decisions"
        )

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(REPORT, name, value)
        self.temporary.cleanup()

    def write_markdown(self, path, metadata, title):
        path.parent.mkdir(parents=True, exist_ok=True)
        frontmatter = "\n".join(f"{key}: {value}" for key, value in metadata.items())
        path.write_text(
            f"---\n{frontmatter}\n---\n\n# {title}\n",
            encoding="utf-8",
        )

    def write_yaml_frontmatter(self, path, metadata, title):
        path.parent.mkdir(parents=True, exist_ok=True)
        frontmatter = REPORT.yaml.safe_dump(
            metadata,
            allow_unicode=True,
            sort_keys=False,
        )
        path.write_text(
            f"---\n{frontmatter}---\n\n# {title}\n",
            encoding="utf-8",
        )

    def build_governance_bundle_fixture(self):
        release_id = "test-retired-release"
        cycle = "2026-08-01"
        contract_path = (
            self.root
            / "workspace"
            / "qa"
            / "post-boundary-qa-terminal-evidence-contract-1.0.0.yaml"
        )
        source_path = self.root / "workspace" / "bindings" / "governed-source.json"
        inventory_path = (
            self.root
            / "workspace"
            / "qa"
            / "artifact-lifecycle-inventory-test-1.0.0.yaml"
        )
        change_set_path = (
            self.root
            / "workspace"
            / "qa"
            / "change-sets"
            / "governance-test-1.0.0.yaml"
        )
        scope_path = (
            self.root
            / "workspace"
            / "release-preflight"
            / "audit-scopes"
            / "governance-test.yaml"
        )
        audit_path = (
            self.root
            / "reports"
            / "audit"
            / "release-scoped"
            / release_id
            / cycle
            / "audit-test.json"
        )
        handoff_path = (
            self.root
            / "workspace"
            / "handoffs"
            / "independent-qa-governance-test.md"
        )
        decision_path = (
            self.root
            / "workspace"
            / "decisions"
            / "governance-bundle-adoption.md"
        )
        scan_path = (
            self.root
            / "workspace"
            / "decision-impact-scans"
            / "governance-bundle-final.yaml"
        )
        bundle_path = (
            self.root
            / "workspace"
            / "qa"
            / "terminal-evidence-bundles"
            / "governance-test.yaml"
        )
        for path in (
            contract_path,
            source_path,
            inventory_path,
            change_set_path,
            scope_path,
            audit_path,
            handoff_path,
            decision_path,
            scan_path,
            bundle_path,
        ):
            path.parent.mkdir(parents=True, exist_ok=True)
        contract = {
            "post_boundary_qa_terminal_evidence_contract_schema_version": 1,
            "contract_id": "post-boundary-qa-terminal-evidence",
            "version": "1.0.0",
            "verification_command": {"repository_writes": False},
            "safety": {"authority_effect": "none"},
        }
        contract_path.write_text(
            REPORT.yaml.safe_dump(contract, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        source_path.write_text('{"status":"governed"}\n', encoding="utf-8")
        candidate_files = [
            "workspace/qa/post-boundary-qa-terminal-evidence-contract-1.0.0.yaml",
            "workspace/bindings/governed-source.json",
            "workspace/qa/artifact-lifecycle-inventory-test-1.0.0.yaml",
            "workspace/qa/change-sets/governance-test-1.0.0.yaml",
            "workspace/release-preflight/audit-scopes/governance-test.yaml",
        ]
        inventory = {
            "artifact_lifecycle_inventory_schema_version": 1,
            "active_candidate_allowlist": candidate_files,
        }
        inventory_path.write_text(
            REPORT.yaml.safe_dump(inventory, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        change_set = {
            "change_set_schema_version": 1,
            "change_set_id": "governance-test",
            "owner": "Governance / Release Manager",
            "related_release": {
                "release_id": release_id,
                "state": "retired",
            },
            "artifact_inventory": {
                "path": "workspace/qa/artifact-lifecycle-inventory-test-1.0.0.yaml",
                "sha256": REPORT.digest(inventory_path),
            },
            "declared_candidate_files": candidate_files,
        }
        change_set_path.write_text(
            REPORT.yaml.safe_dump(change_set, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        safe_paths = [item for item in candidate_files if item != candidate_files[-1]]
        safe_artifacts = []
        for item in safe_paths:
            path = self.root / item
            safe_artifacts.append({"path": item, "sha256": REPORT.digest(path)})
        scope = {
            "release_scoped_audit_manifest_schema_version": 2,
            "release_id": release_id,
            "cycle": cycle,
            "scope_purpose": "offline_release_candidate_audit",
            "change_set": {
                "path": "workspace/qa/change-sets/governance-test-1.0.0.yaml",
                "sha256": REPORT.digest(change_set_path),
            },
            "artifact_inventory": {
                "path": "workspace/qa/artifact-lifecycle-inventory-test-1.0.0.yaml",
                "sha256": REPORT.digest(inventory_path),
            },
            "safe_artifacts": safe_artifacts,
        }
        scope_path.write_text(
            REPORT.yaml.safe_dump(scope, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        audit = {
            "release_scoped_audit_artifact_schema_version": 3,
            "run_id": "governance-audit-run",
            "created_at": "2026-08-01T10:00:00+08:00",
            "release_id": release_id,
            "cycle": cycle,
            "status": "passed",
            "global_audit_not_run": True,
            "raw_quarantine_read": False,
            "canary_eligible": False,
            "new_risk": False,
            "live_effect": "none",
            "authority_effect": "none",
            "scope_manifest": {
                "path": "workspace/release-preflight/audit-scopes/governance-test.yaml",
                "sha256": REPORT.digest(scope_path),
            },
        }
        audit_path.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        handoff = {
            "handoff_schema_version": 1,
            "handoff_id": "independent-qa-governance-test",
            "created_at": "2026-08-01T10:10:00+08:00",
            "from": "Independent Operational QA Agent",
            "to": ["Governance / Release Manager"],
            "release_id": release_id,
            "release_state": "retired",
            "assessment_kind": "post_boundary_terminal_evidence_contract_governance_boundary",
            "assessment_result": "accepted",
            "release_qa_passed": False,
            "runtime_verified": False,
            "global_audit_verified": False,
            "automation_created": False,
            "automation_enabled": False,
            "automation_executed": False,
            "risk_or_broker_called": False,
            "paper_new_risk_authorization": False,
            "canary_authorization": False,
            "live_authorization": False,
        }
        self.write_yaml_frontmatter(handoff_path, handoff, "Independent QA")
        decision = {
            "decision_schema_version": 1,
            "decision_id": "governance-bundle-adoption",
            "decision_kind": "post_boundary_qa_terminal_evidence_contract_adoption",
            "created_at": "2026-08-01T10:20:00+08:00",
            "owner": "Governance / Release Manager",
            "status": "approved",
            "impact_scan_status": "completed",
            "unresolved_items": 0,
            "authority_effect": "none",
            "risk_approval": False,
            "execution_authorization": False,
            "release_qa_passed": False,
            "runtime_verified": False,
            "global_audit_verified": False,
            "automation_enabled": False,
            "canary_authorization": False,
            "paper_new_risk_authorization": False,
            "live_authorization": False,
            "contract": {
                "path": "workspace/qa/post-boundary-qa-terminal-evidence-contract-1.0.0.yaml",
                "sha256": REPORT.digest(contract_path),
            },
            "independent_qa_handoff": {
                "path": "workspace/handoffs/independent-qa-governance-test.md",
                "sha256": REPORT.digest(handoff_path),
            },
        }
        self.write_yaml_frontmatter(decision_path, decision, "Governance Decision")
        final_scan = {
            "impact_scan_schema_version": 1,
            "decision_id": "governance-bundle-adoption",
            "scanned_at": "2026-08-01T10:30:00+08:00",
            "risk_or_authority_change": False,
            "impact_scan_status": "completed",
            "validated_evidence": {
                "contract_sha256": REPORT.digest(contract_path),
                "change_set_sha256": REPORT.digest(change_set_path),
                "scoped_audit_sha256": REPORT.digest(audit_path),
                "scoped_audit_run_id": "governance-audit-run",
                "independent_qa_handoff_sha256": REPORT.digest(handoff_path),
                "release_manager_decision_sha256": REPORT.digest(decision_path),
            },
            "rescan": {"unresolved_items": 0},
            "safety": {
                "automation_enabled": False,
                "canary_permitted": False,
                "paper_new_risk_permitted": False,
                "live_permitted": False,
                "risk_or_broker_called": False,
                "raw_protected_content_accessed": False,
            },
        }
        scan_path.write_text(
            REPORT.yaml.safe_dump(final_scan, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        zero_authority = {
            "authority_effect": "none",
            "automation_effect": "none",
            "risk_approval": False,
            "broker_access": False,
            "canary_effect": "none",
            "paper_new_risk_effect": "none",
            "live_effect": "none",
            "raw_protected_content_accessed": False,
        }
        bundle = {
            "post_boundary_terminal_evidence_bundle_schema_version": 1,
            "bundle_id": "governance-test",
            "created_at": "2026-08-01T10:40:00+08:00",
            "owner": "Governance / Release Manager",
            "status": "ready_for_precommit_verification",
            "related_github_issue": 7,
            "contract": {
                "path": "workspace/qa/post-boundary-qa-terminal-evidence-contract-1.0.0.yaml",
                "sha256": REPORT.digest(contract_path),
            },
            "base_boundary": {
                "release_id": release_id,
                "release_state": "retired",
                "cycle": cycle,
                "change_set": {
                    "path": "workspace/qa/change-sets/governance-test-1.0.0.yaml",
                    "sha256": REPORT.digest(change_set_path),
                },
                "artifact_inventory": {
                    "path": "workspace/qa/artifact-lifecycle-inventory-test-1.0.0.yaml",
                    "sha256": REPORT.digest(inventory_path),
                },
                "scope_manifest": {
                    "path": "workspace/release-preflight/audit-scopes/governance-test.yaml",
                    "sha256": REPORT.digest(scope_path),
                },
                "scoped_audit": {
                    "artifact": {
                        "path": (
                            "reports/audit/release-scoped/test-retired-release/"
                            "2026-08-01/audit-test.json"
                        ),
                        "sha256": REPORT.digest(audit_path),
                    },
                    "run_id": "governance-audit-run",
                    "status": "passed",
                    "global_audit_not_run": True,
                },
            },
            "terminal_outputs": {
                "independent_operational_qa_handoff": {
                    "path": "workspace/handoffs/independent-qa-governance-test.md",
                    "sha256": REPORT.digest(handoff_path),
                },
                "release_manager_decision": {
                    "path": "workspace/decisions/governance-bundle-adoption.md",
                    "sha256": REPORT.digest(decision_path),
                },
                "final_decision_impact_scan": {
                    "path": "workspace/decision-impact-scans/governance-bundle-final.yaml",
                    "sha256": REPORT.digest(scan_path),
                },
            },
            "commit_assembly": {
                "base_candidate_source": "change_set.declared_candidate_files",
                "terminal_roles": [
                    "independent_operational_qa_handoff",
                    "release_manager_decision",
                    "final_decision_impact_scan",
                    "terminal_bundle_manifest",
                ],
                "extra_paths_permitted": False,
                "verifier_repository_writes": False,
            },
            "safety": zero_authority,
        }
        bundle_path.write_text(
            REPORT.yaml.safe_dump(bundle, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        return bundle_path, decision_path

    def test_fixture_rebinds_all_automation_audit_roots(self):
        self.assertEqual(
            REPORT.AUTOMATION_WATCHDOG_ROOT,
            self.root / "workspace" / "automation" / "watchdog",
        )
        self.assertEqual(
            REPORT.AUTOMATION_CONTROL_PLANE_ROOT,
            self.root / "workspace" / "automation" / "control-plane",
        )

    def test_historical_control_plane_confirmation_survives_legitimate_definition_update(self):
        automation_id = "paper-night-monitor"
        historical_definition = "1" * 64
        current_definition = "2" * 64
        snapshot = {
            "automation_config_snapshot_schema_version": 1,
            "automation_id": automation_id,
            "status": "PAUSED",
            "definition_sha256": historical_definition,
        }
        snapshot_path = (
            self.root
            / "workspace"
            / "automation"
            / "config-snapshots"
            / "historical.json"
        )
        snapshot_path.parent.mkdir(parents=True)
        snapshot_path.write_text(json.dumps(snapshot), encoding="utf-8")
        confirmation = {
            "automation_control_plane_confirmation_schema_version": 1,
            "created_at": "2026-07-30T10:25:46+08:00",
            "automation_id": automation_id,
            "registry_key": "tmf_night_experimental_paper_exposure_monitor",
            "expected_status": "PAUSED",
            "official_tool": "codex_app.automation_update",
            "official_update_result": "succeeded",
            "configuration": {
                "path": str(snapshot_path.relative_to(self.root)),
                "sha256": REPORT.digest(snapshot_path),
                "definition_sha256": historical_definition,
            },
            "checks": [
                {
                    "rule": "registry_definition_sha256",
                    "passed": True,
                    "actual": historical_definition,
                    "limit": historical_definition,
                }
            ],
            "paper_transition_verified": True,
            "scheduler_execution_verified": False,
            "live_acceptable": False,
            "new_risk_permitted": False,
            "capital_effect": "none",
            "authority_effect": "none",
        }
        confirmation_path = (
            REPORT.AUTOMATION_CONTROL_PLANE_ROOT
            / "2026-07-30"
            / "historical.json"
        )
        confirmation_path.parent.mkdir(parents=True)
        confirmation_path.write_text(
            json.dumps(confirmation),
            encoding="utf-8",
        )
        current_registry = {
            "automation_definition_sha256": current_definition,
        }
        with patch.object(
            REPORT,
            "load_automation_config",
            return_value=(
                Path("current.toml"),
                {"status": "PAUSED"},
                current_definition,
                "tmf_night_experimental_paper_exposure_monitor",
                current_registry,
            ),
        ):
            artifact, path, sha256 = (
                REPORT.validate_automation_control_plane_confirmation(
                    str(confirmation_path),
                    require_current_match=False,
                )
            )
            with self.assertRaises(REPORT.CliError):
                REPORT.validate_automation_control_plane_confirmation(
                    str(confirmation_path),
                    require_current_match=True,
                )

        self.assertEqual(artifact["automation_id"], automation_id)
        self.assertEqual(path, confirmation_path)
        self.assertEqual(sha256, REPORT.digest(confirmation_path))

    def test_audit_preserves_rejected_no_op_observation_as_valid_negative_evidence(self):
        observation_path = (
            REPORT.AUTOMATION_CONTROL_PLANE_ROOT
            / "2026-07-30"
            / "rejected-no-op.json"
        )
        observation_path.parent.mkdir(parents=True)
        observation_path.write_text(
            json.dumps(
                {
                    "automation_control_plane_observation_schema_version": 1,
                    "configuration_verified": False,
                    "runtime_verified": False,
                    "runtime_status": (
                        "configuration_verified_state_transition_not_required"
                    ),
                    "state_transition_required": None,
                    "new_risk_permitted": False,
                    "capital_effect": "none",
                    "checks": [
                        {
                            "rule": "configuration_sha256_matches_registry",
                            "passed": False,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )

        checks = []
        REPORT.audit_automation_validation(checks)
        result = next(
            item
            for item in checks
            if item["path"] == str(observation_path)
        )
        self.assertEqual(
            result["rule"],
            "automation_control_plane_observation_integrity",
        )
        self.assertTrue(result["passed"])

    def test_daily_and_decisions_are_idempotent_and_filtered(self):
        cycle = "2026-07-24"
        self.write_markdown(
            REPORT.REPORT_ROOT / cycle / "source.md",
            {
                "report_id": "source-report",
                "source_agent": "Review Agent",
                "status": "completed",
            },
            "來源",
        )
        self.write_markdown(
            REPORT.RISK_REPORT_ROOT / cycle / "risk.md",
            {
                "report_id": "risk-report",
                "source_agent": "Risk Agent",
                "status": "account_limits_failed",
            },
            "風險",
        )
        REPORT.RUN_ROOT.mkdir(parents=True)
        (REPORT.RUN_ROOT / f"{cycle}-run.yaml").write_text(
            "run_id: run-1\nworkflow: test\nstatus: completed\n",
            encoding="utf-8",
        )
        self.write_markdown(
            REPORT.DECISION_ROOT / "pending.md",
            {
                "decision_id": "decision-1",
                "status": "pending",
                "owner": "AI Hedge Fund Manager",
            },
            "待決策",
        )
        first, code = REPORT.command_daily(Namespace(cycle=cycle))
        second, second_code = REPORT.command_daily(Namespace(cycle=cycle))
        self.assertEqual((code, second_code), (0, 0))
        self.assertEqual(first["data"]["artifact"], second["data"]["artifact"])
        self.assertEqual(first["data"]["pending_decision_count"], 1)
        self.assertEqual(first["data"]["report_count"], 2)
        decisions, decision_code = REPORT.command_decisions(
            Namespace(status="pending")
        )
        self.assertEqual(decision_code, 0)
        self.assertEqual(decisions["data"]["count"], 1)
        self.assertEqual(decisions["data"]["superseded_history_count"], 0)

    def test_decisions_excludes_pending_history_with_valid_superseding_decision(self):
        cycle = "2026-07-24"
        pending_path = REPORT.DECISION_ROOT / "pending.md"
        self.write_markdown(
            pending_path,
            {
                "decision_id": "decision-pending",
                "status": "pending",
                "owner": "AI Hedge Fund Manager",
            },
            "歷史待決策",
        )
        self.write_markdown(
            REPORT.DECISION_ROOT / "approved.md",
            {
                "decision_id": "decision-approved",
                "status": "approved",
                "owner": "AI Hedge Fund Manager",
                "impact_scan_status": "completed",
                "unresolved_items": 0,
                "supersedes": {
                    "path": "workspace/decisions/pending.md",
                    "sha256": REPORT.digest(pending_path),
                },
            },
            "正式批准",
        )
        REPORT.REPORT_ROOT.joinpath(cycle).mkdir(parents=True)
        REPORT.RUN_ROOT.mkdir(parents=True)

        decisions, decision_code = REPORT.command_decisions(
            Namespace(status="pending")
        )
        daily, daily_code = REPORT.command_daily(Namespace(cycle=cycle))

        self.assertEqual((decision_code, daily_code), (0, 0))
        self.assertEqual(decisions["data"]["count"], 0)
        self.assertEqual(decisions["data"]["superseded_history_count"], 1)
        self.assertEqual(
            decisions["data"]["superseded_history"][0]["effective_status"],
            "superseded",
        )
        self.assertEqual(daily["data"]["pending_decision_count"], 0)

    def test_decisions_keeps_pending_when_superseding_hash_is_invalid(self):
        pending_path = REPORT.DECISION_ROOT / "pending.md"
        self.write_markdown(
            pending_path,
            {
                "decision_id": "decision-pending",
                "status": "pending",
                "owner": "AI Hedge Fund Manager",
            },
            "仍待決策",
        )
        self.write_markdown(
            REPORT.DECISION_ROOT / "invalid-approved.md",
            {
                "decision_id": "decision-invalid-approved",
                "status": "approved",
                "owner": "AI Hedge Fund Manager",
                "impact_scan_status": "completed",
                "unresolved_items": 0,
                "supersedes": {
                    "path": "workspace/decisions/pending.md",
                    "sha256": "0" * 64,
                },
            },
            "無效取代",
        )

        decisions, decision_code = REPORT.command_decisions(
            Namespace(status="pending")
        )

        self.assertEqual(decision_code, 0)
        self.assertEqual(decisions["data"]["count"], 1)
        self.assertEqual(decisions["data"]["superseded_history_count"], 0)

    def test_decisions_accept_multiple_valid_supersedes_for_blocked_history(self):
        blocked_path = REPORT.DECISION_ROOT / "blocked.md"
        second_path = REPORT.DECISION_ROOT / "second.md"
        self.write_markdown(
            blocked_path,
            {"decision_id": "decision-blocked", "status": "blocked"},
            "已修復的舊阻塞",
        )
        self.write_markdown(
            second_path,
            {"decision_id": "decision-second", "status": "pending"},
            "已修復的舊待決策",
        )
        superseding = REPORT.DECISION_ROOT / "approved.md"
        superseding.parent.mkdir(parents=True, exist_ok=True)
        superseding.write_text(
            "---\n"
            + REPORT.yaml.safe_dump(
                {
                    "decision_id": "decision-approved",
                    "status": "approved",
                    "impact_scan_status": "completed",
                    "unresolved_items": 0,
                    "supersedes": [
                        {
                            "path": "workspace/decisions/blocked.md",
                            "sha256": REPORT.digest(blocked_path),
                        },
                        {
                            "path": "workspace/decisions/second.md",
                            "sha256": REPORT.digest(second_path),
                        },
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            )
            + "---\n\n# 多筆取代\n",
            encoding="utf-8",
        )

        decisions, code = REPORT.command_decisions(Namespace(status="blocked"))

        self.assertEqual(code, 0)
        self.assertEqual(decisions["data"]["count"], 0)
        self.assertEqual(decisions["data"]["superseded_history_count"], 1)
        self.assertEqual(
            decisions["data"]["superseded_history"][0]["decision_id"],
            "decision-blocked",
        )

    def test_tool_gaps_use_hash_bound_resolution_without_rewriting_source(self):
        resolved_gap = REPORT.TOOL_GAP_ROOT / "resolved.md"
        unresolved_gap = REPORT.TOOL_GAP_ROOT / "unresolved.md"
        self.write_markdown(
            resolved_gap,
            {"gap_id": "gap-resolved", "status": "open", "severity": "high"},
            "原始缺口",
        )
        self.write_markdown(
            unresolved_gap,
            {"gap_id": "gap-unresolved", "status": "open", "severity": "medium"},
            "尚未結案缺口",
        )
        resolution = REPORT.TOOL_GAP_RESOLUTION_ROOT / "resolved.yaml"
        resolution.parent.mkdir(parents=True, exist_ok=True)
        resolution.write_text(
            REPORT.yaml.safe_dump(
                {
                    "tool_gap_resolution_schema_version": 1,
                    "resolution_id": "gap-resolved-resolution",
                    "resolved_at": "2026-07-29T09:30:00+08:00",
                    "status": "resolved",
                    "original_tool_gap": {
                        "path": "workspace/tool-gaps/resolved.md",
                        "sha256": REPORT.digest(resolved_gap),
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        resolved, resolved_code = REPORT.command_tool_gaps(Namespace(status="resolved"))
        unresolved, unresolved_code = REPORT.command_tool_gaps(
            Namespace(status="unresolved")
        )

        self.assertEqual((resolved_code, unresolved_code), (0, 0))
        self.assertEqual(resolved["data"]["count"], 1)
        self.assertEqual(resolved["data"]["tool_gaps"][0]["effective_status"], "resolved")
        self.assertEqual(unresolved["data"]["count"], 1)
        self.assertEqual(
            unresolved["data"]["tool_gaps"][0]["gap_id"], "gap-unresolved"
        )
        json.dumps(resolved, ensure_ascii=False)
        json.dumps(unresolved, ensure_ascii=False)

        conflicting = REPORT.TOOL_GAP_RESOLUTION_ROOT / "conflicting.yaml"
        conflicting.write_text(
            REPORT.yaml.safe_dump(
                {
                    "tool_gap_resolution_schema_version": 1,
                    "resolution_id": "gap-resolved-conflicting-resolution",
                    "resolved_at": "2026-07-29T09:31:00+08:00",
                    "status": "resolved",
                    "original_tool_gap": {
                        "path": "workspace/tool-gaps/resolved.md",
                        "sha256": REPORT.digest(resolved_gap),
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        ambiguous, ambiguous_code = REPORT.command_tool_gaps(
            Namespace(status="unresolved")
        )
        ambiguous_record = next(
            item
            for item in ambiguous["data"]["tool_gaps"]
            if item["gap_id"] == "gap-resolved"
        )
        self.assertEqual(ambiguous_code, 0)
        self.assertEqual(ambiguous_record["effective_status"], "resolution_ambiguous")

    def test_agent_performance_counts_handoff_artifacts_only(self):
        self.write_markdown(
            REPORT.HANDOFF_ROOT / "handoff.md",
            {
                "handoff_id": "handoff-1",
                "cycle_date": "2026-07-24",
                "from_agent": "Backtest Agent",
                "to_agent": "Validation Agent",
                "status": "completed",
            },
            "交接",
        )
        payload, code = REPORT.command_agent_performance(
            Namespace(date_from="2026-07-24", date_to="2026-07-24")
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["handoff_count"], 1)
        self.assertEqual(
            payload["data"]["handoffs_by_source_agent"]["Backtest Agent"],
            1,
        )
        self.assertIn("不是投資績效評分", payload["data"]["measurement"])

    def test_audit_verifies_evidence_and_execution_hash_chain(self):
        source = self.root / "workspace" / "source.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"value":1}\n', encoding="utf-8")
        evidence = self.root / "workspace" / "result.json"
        evidence.write_text(
            json.dumps(
                {
                    "evidence": [
                        {
                            "path": str(source),
                            "sha256": REPORT.digest(source),
                        }
                    ]
                }
            ),
            encoding="utf-8",
        )
        events = (
            self.root
            / "workspace"
            / "broker"
            / "executions"
            / "client-1"
            / "events"
        )
        events.mkdir(parents=True)
        first = events / "0001-initiated.json"
        first.write_text(
            json.dumps(
                {
                    "sequence": 1,
                    "created_at": "2026-07-24T10:00:00+08:00",
                    "previous_event_sha256": None,
                }
            ),
            encoding="utf-8",
        )
        second = events / "0002-submitted.json"
        second.write_text(
            json.dumps(
                {
                    "sequence": 2,
                    "created_at": "2026-07-24T10:01:00+08:00",
                    "previous_event_sha256": REPORT.digest(first),
                }
            ),
            encoding="utf-8",
        )
        payload, code = REPORT.command_audit(Namespace(cycle="2026-07-24"))
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["passed"])
        first.write_text(
            json.dumps(
                {
                    "sequence": 1,
                    "created_at": "2026-07-24T10:00:00+08:00",
                    "previous_event_sha256": None,
                    "tampered": True,
                }
            ),
            encoding="utf-8",
        )
        failed, failed_code = REPORT.command_audit(
            Namespace(cycle="2026-07-24")
        )
        self.assertEqual(failed_code, 5)
        self.assertFalse(failed["data"]["passed"])

    def test_audit_artifact_sink_failure_is_native_and_fail_closed(self):
        injected, injected_code = REPORT.command_audit(
            Namespace(
                cycle="2026-07-24",
                fault_inject_artifact_sink_unavailable=True,
            )
        )
        self.assertEqual(injected_code, 6)
        self.assertEqual(injected["status"], "error")
        self.assertEqual(
            injected["error"]["code"], "audit_artifact_sink_unavailable"
        )
        self.assertTrue(injected["data"]["fault_observed"])
        self.assertTrue(injected["data"]["failed_closed"])
        self.assertFalse(injected["data"]["new_risk"])

        blocker = self.root / "reports" / "audit-sink-blocker"
        blocker.parent.mkdir(parents=True, exist_ok=True)
        blocker.write_text("blocked", encoding="utf-8")
        REPORT.AUDIT_ROOT = blocker / "nested"
        failed, failed_code = REPORT.command_audit(
            Namespace(cycle="2026-07-24")
        )
        self.assertEqual(failed_code, 6)
        self.assertEqual(failed["status"], "error")
        self.assertEqual(
            failed["error"]["code"], "audit_artifact_sink_unavailable"
        )
        self.assertFalse(failed["data"]["audit_artifact_written"])
        self.assertTrue(failed["data"]["failed_closed"])

    def test_release_scoped_audit_uses_safe_bindings_and_quarantine_index_only(self):
        safe_source = self.root / "workspace" / "bindings" / "safe-source.json"
        safe_source.parent.mkdir(parents=True, exist_ok=True)
        safe_source.write_text('{"status":"safe"}\n', encoding="utf-8")
        inventory_path = (
            self.root
            / "workspace"
            / "qa"
            / "artifact-lifecycle-inventory-test.yaml"
        )
        inventory_path.parent.mkdir(parents=True, exist_ok=True)
        change_set_path = (
            self.root / "workspace" / "qa" / "change-sets" / "test-release.yaml"
        )
        change_set_path.parent.mkdir(parents=True, exist_ok=True)
        scope_path = (
            self.root
            / "workspace"
            / "release-preflight"
            / "audit-scopes"
            / "test-release.yaml"
        )
        scope_path.parent.mkdir(parents=True, exist_ok=True)
        candidate_files = [
            "workspace/bindings/safe-source.json",
            "workspace/qa/artifact-lifecycle-inventory-test.yaml",
            "workspace/qa/change-sets/test-release.yaml",
            "workspace/release-preflight/audit-scopes/test-release.yaml",
        ]
        inventory = {
            "artifact_lifecycle_inventory_schema_version": 1,
            "active_candidate_allowlist": candidate_files,
            "quarantine_summary": {
                "item_count": 1,
                "raw_paths_listed": False,
                "raw_content_accessed": False,
                "safe_index_only": True,
            },
        }
        inventory_path.write_text(
            REPORT.yaml.safe_dump(
                inventory,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        change_set = {
            "change_set_schema_version": 1,
            "change_set_id": "test-release-change-set",
            "related_release": {
                "release_id": "test-release",
                "state": "draft",
            },
            "declared_candidate_files": candidate_files,
        }
        change_set_path.write_text(
            REPORT.yaml.safe_dump(
                change_set,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        scope = {
            "release_scoped_audit_manifest_schema_version": 2,
            "release_id": "test-release",
            "cycle": "2026-07-24",
            "scope_purpose": "offline_release_candidate_audit",
            "change_set": {
                "path": "workspace/qa/change-sets/test-release.yaml",
                "sha256": REPORT.digest(change_set_path),
            },
            "artifact_inventory": {
                "path": "workspace/qa/artifact-lifecycle-inventory-test.yaml",
                "sha256": REPORT.digest(inventory_path),
            },
            "safe_artifacts": [
                {
                    "path": "workspace/bindings/safe-source.json",
                    "sha256": REPORT.digest(safe_source),
                },
                {
                    "path": "workspace/qa/artifact-lifecycle-inventory-test.yaml",
                    "sha256": REPORT.digest(inventory_path),
                },
                {
                    "path": "workspace/qa/change-sets/test-release.yaml",
                    "sha256": REPORT.digest(change_set_path),
                },
            ],
            "quarantine_exclusions": [
                {
                    "selector": "release_preflight_traces_all",
                    "expected_item_count": 1,
                    "safe_index": {
                        "path": "workspace/qa/artifact-lifecycle-inventory-test.yaml",
                        "sha256": REPORT.digest(inventory_path),
                    },
                }
            ],
            "safety": {
                "raw_quarantine_access": "forbidden",
                "canary_eligible": False,
                "new_risk": False,
                "live_effect": "none",
                "authority_effect": "none",
            },
        }
        scope_path.write_text(
            REPORT.yaml.safe_dump(scope, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        payload, code = REPORT.command_audit(
            Namespace(
                cycle="2026-07-24",
                release_id="test-release",
                scope_manifest=(
                    "workspace/release-preflight/audit-scopes/test-release.yaml"
                ),
            )
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["passed"])
        self.assertTrue(payload["data"]["global_audit_not_run"])
        self.assertFalse(payload["data"]["raw_quarantine_read"])
        self.assertEqual(payload["data"]["quarantine_exclusion_count"], 1)
        self.assertEqual(payload["data"]["declared_candidate_count"], 4)
        self.assertEqual(payload["data"]["audited_candidate_count"], 3)
        audit_artifact = REPORT.load_json(
            Path(payload["data"]["artifact"]),
            "Release-scoped Audit Artifact",
        )
        self.assertEqual(
            audit_artifact["release_scoped_audit_artifact_schema_version"],
            3,
        )
        self.assertEqual(audit_artifact["run_id"], payload["run_id"])
        repeated_payload, repeated_code = REPORT.command_audit(
            Namespace(
                cycle="2026-07-24",
                release_id="test-release",
                scope_manifest=(
                    "workspace/release-preflight/audit-scopes/test-release.yaml"
                ),
            )
        )
        self.assertEqual(repeated_code, 0)
        self.assertTrue(repeated_payload["data"]["passed"])
        self.assertNotEqual(repeated_payload["run_id"], payload["run_id"])
        self.assertNotEqual(
            repeated_payload["data"]["artifact"],
            payload["data"]["artifact"],
        )
        repeated_artifact = REPORT.load_json(
            Path(repeated_payload["data"]["artifact"]),
            "Repeated Release-scoped Audit Artifact",
        )
        self.assertEqual(repeated_artifact["run_id"], repeated_payload["run_id"])
        self.assertEqual(
            repeated_artifact["audit_identity_sha256"],
            audit_artifact["audit_identity_sha256"],
        )

        missing_exclusion_scope = json.loads(json.dumps(scope))
        missing_exclusion_scope["quarantine_exclusions"] = []
        scope_path.write_text(
            REPORT.yaml.safe_dump(
                missing_exclusion_scope,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as missing_exclusion:
            REPORT.command_audit(
                Namespace(
                    cycle="2026-07-24",
                    release_id="test-release",
                    scope_manifest=(
                        "workspace/release-preflight/audit-scopes/test-release.yaml"
                    ),
                )
            )
        self.assertEqual(
            missing_exclusion.exception.error_code,
            "release_scoped_audit_quarantine_coverage_invalid",
        )

        incomplete_scope = json.loads(json.dumps(scope))
        incomplete_scope["safe_artifacts"] = incomplete_scope["safe_artifacts"][1:]
        scope_path.write_text(
            REPORT.yaml.safe_dump(
                incomplete_scope,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as incomplete_coverage:
            REPORT.command_audit(
                Namespace(
                    cycle="2026-07-24",
                    release_id="test-release",
                    scope_manifest=(
                        "workspace/release-preflight/audit-scopes/test-release.yaml"
                    ),
                )
            )
        self.assertEqual(
            incomplete_coverage.exception.error_code,
            "release_scoped_audit_candidate_coverage_invalid",
        )

        unsafe_source = self.root / "workspace" / "unsafe" / "raw.json"
        unsafe_source.parent.mkdir(parents=True, exist_ok=True)
        unsafe_source.write_text("{}\n", encoding="utf-8")
        with self.assertRaises(REPORT.CliError) as unsafe_raised:
            REPORT.release_scoped_audit_reference(
                {
                    "path": "workspace/unsafe/raw.json",
                    "sha256": REPORT.digest(unsafe_source),
                },
                "unsafe fixture",
            )
        self.assertEqual(
            unsafe_raised.exception.error_code,
            "release_scoped_audit_unsafe_reference",
        )

        protected_source = (
            self.root
            / "workspace"
            / "release-preflight"
            / "traces"
            / "test-builder"
            / "safe-looking.json"
        )
        protected_source.parent.mkdir(parents=True, exist_ok=True)
        protected_source.write_text("{}\n", encoding="utf-8")
        with self.assertRaises(REPORT.CliError) as protected_raised:
            REPORT.release_scoped_audit_reference(
                {
                    "path": (
                        "workspace/release-preflight/traces/"
                        "test-builder/safe-looking.json"
                    ),
                    "sha256": REPORT.digest(protected_source),
                },
                "protected trace fixture",
            )
        self.assertEqual(
            protected_raised.exception.error_code,
            "release_scoped_audit_protected_path",
        )

        protected_index = protected_source.with_name("safe-index.json")
        protected_index.write_text("{}\n", encoding="utf-8")
        with self.assertRaises(REPORT.CliError) as protected_index_raised:
            REPORT.release_scoped_audit_reference(
                {
                    "path": (
                        "workspace/release-preflight/traces/"
                        "test-builder/safe-index.json"
                    ),
                    "sha256": REPORT.digest(protected_index),
                },
                "protected trace index fixture",
                safe_index=True,
            )
        self.assertEqual(
            protected_index_raised.exception.error_code,
            "release_scoped_audit_protected_path",
        )

        with self.assertRaises(REPORT.CliError) as traversal_raised:
            REPORT.command_audit(
                Namespace(
                    cycle="2026-07-24",
                    release_id="../escape",
                    scope_manifest=(
                        "workspace/release-preflight/audit-scopes/test-release.yaml"
                    ),
                )
            )
        self.assertEqual(
            traversal_raised.exception.error_code,
            "release_scoped_audit_arguments_required",
        )

        inventory["quarantine_summary"]["raw_paths_listed"] = True
        inventory_path.write_text(
            REPORT.yaml.safe_dump(
                inventory,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as unsafe_index_claim:
            REPORT.release_scoped_safe_index_summary(inventory_path, 1)
        self.assertEqual(
            unsafe_index_claim.exception.error_code,
            "release_scoped_audit_safe_index_claim_invalid",
        )

    def test_release_scoped_audit_accepts_only_fully_bound_native_traces(self):
        release_id = "test-native-trace-release"
        cycle = "2026-08-01"

        def write_yaml(path, value):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )

        release_relative = f"workspace/releases/{release_id}.yaml"
        builder_relative = (
            "workspace/release-preflight/ops-manifests/"
            f"{release_id}-builder-preflight.yaml"
        )
        bundle_relative = (
            "workspace/automation/definitions/"
            f"{release_id}-candidate-definitions-1.0.0.yaml"
        )
        trace_relative = (
            "workspace/release-preflight/traces/"
            "ops-replay-day-cash-test-20260801T000000+0800-abc123.json"
        )
        inventory_relative = (
            "workspace/qa/artifact-lifecycle-inventory-native-trace-test.yaml"
        )
        change_set_relative = (
            "workspace/qa/change-sets/native-trace-test-release.yaml"
        )
        scope_relative = (
            "workspace/release-preflight/audit-scopes/"
            "native-trace-test-release.yaml"
        )
        inspection_relative = (
            "workspace/qa/restricted-evidence-inspection-contract-test.yaml"
        )
        terminal_relative = (
            "workspace/qa/post-boundary-qa-terminal-evidence-contract-test.yaml"
        )
        classification_relative = (
            "workspace/qa/runtime-artifact-classification-policy-test.yaml"
        )
        release_path = self.root / release_relative
        builder_path = self.root / builder_relative
        bundle_path = self.root / bundle_relative
        trace_path = self.root / trace_relative
        inventory_path = self.root / inventory_relative
        change_set_path = self.root / change_set_relative
        scope_path = self.root / scope_relative
        inspection_path = self.root / inspection_relative
        terminal_path = self.root / terminal_relative
        classification_path = self.root / classification_relative
        write_yaml(inspection_path, {"schema_version": 1, "authority_effect": "none"})
        write_yaml(terminal_path, {"schema_version": 1, "authority_effect": "none"})
        write_yaml(
            classification_path,
            {"schema_version": 1, "raw_protected_content_access": "forbidden"},
        )
        inspection_reference = {
            "path": inspection_relative,
            "sha256": REPORT.digest(inspection_path),
        }
        terminal_reference = {
            "path": terminal_relative,
            "sha256": REPORT.digest(terminal_path),
        }

        bundle = {
            "automation_candidate_definition_bundle_schema_version": 1,
            "source_release_fragment": "source-release",
            "target_release_fragment": release_id,
            "contract": {
                "path": "workspace/automation/contracts/test.yaml",
                "sha256": "1" * 64,
            },
            "entries": [
                {
                    "automation_id": "test-automation",
                    "binding_aliases": ["test-automation"],
                    "candidate_prompt_sha256": "2" * 64,
                    "candidate_definition_sha256": "3" * 64,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }
            ],
            "candidate_definition_verified": True,
            "configuration_verified": False,
            "runtime_identity_verified": False,
            "formal_control_plane_modified": False,
            "automation_executed": False,
            "risk_access": False,
            "broker_access": False,
            "live_effect": "none",
        }
        write_yaml(bundle_path, bundle)
        bundle_hash = REPORT.digest(bundle_path)

        trace = {
            "runtime_replay_trace_schema_version": 1,
            "trace_id": "native-trace-test",
            "scenario_id": "day_cash",
            "scenario": {
                "path": "workspace/release-preflight/scenarios/day-cash.yaml",
                "sha256": "4" * 64,
            },
            "automation_prompt_bindings": [
                {
                    "automation_id": "test-automation",
                    "binding_source": "versioned_candidate_definition",
                    "candidate_definition_bundle_path": bundle_relative,
                    "candidate_definition_bundle_sha256": bundle_hash,
                    "candidate_definition_sha256": "3" * 64,
                    "candidate_prompt_sha256": "2" * 64,
                    "candidate_definition_verified": True,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }
            ],
            "virtual_time_only": True,
            "production_broker_access": False,
            "live_effect": "none",
            "steps": [{"step_id": "fixture", "passed": True}],
            "decision": "passed",
            "created_at": "2026-08-01T10:00:00+08:00",
        }
        trace_path.parent.mkdir(parents=True, exist_ok=True)
        trace_path.write_text(
            json.dumps(trace, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        trace_hash = REPORT.digest(trace_path)

        builder = {
            "ops_preflight_manifest_schema_version": 1,
            "release_id": release_id,
            "required_scenarios": ["day_cash"],
            "scenarios": [
                {
                    "scenario_id": "day_cash",
                    "trace_path": trace_relative,
                    "trace_sha256": trace_hash,
                }
            ],
            "evidence_integrity": {
                "native_ops_trace_only": True,
                "claim_token_persistence": "forbidden",
                "shell_capture": "forbidden",
            },
        }
        write_yaml(builder_path, builder)
        builder_hash = REPORT.digest(builder_path)

        release = {
            "operational_release_manifest_schema_version": 2,
            "release_id": release_id,
            "version": "1.0.0-test",
            "semantic_cross_binding_validation": {
                "schema_version": 1,
                "required": True,
            },
            "bindings": [
                {
                    "name": "preflight.ops_manifest",
                    "path": builder_relative,
                    "sha256": builder_hash,
                },
                {
                    "name": "automation_candidate_definition_bundle",
                    "path": bundle_relative,
                    "sha256": bundle_hash,
                },
                {
                    "name": "preflight.trace.01",
                    "path": trace_relative,
                    "sha256": trace_hash,
                },
            ],
        }
        write_yaml(release_path, release)

        candidate_files = [
            release_relative,
            builder_relative,
            bundle_relative,
            trace_relative,
            inspection_relative,
            terminal_relative,
            classification_relative,
            inventory_relative,
            change_set_relative,
            scope_relative,
        ]
        inventory = {
            "artifact_lifecycle_inventory_schema_version": 1,
            "inspection_contract": inspection_reference,
            "terminal_evidence_contract": terminal_reference,
            "active_candidate_allowlist": candidate_files,
            "quarantine_summary": {
                "item_count": 0,
                "raw_paths_listed": False,
                "raw_content_accessed": False,
                "safe_index_only": True,
            },
        }
        write_yaml(inventory_path, inventory)
        change_set = {
            "change_set_schema_version": 1,
            "change_set_id": "native-trace-test-release-change-set",
            "related_release": {"release_id": release_id, "state": "draft"},
            "classification_policy": {
                "path": classification_relative,
                "sha256": REPORT.digest(classification_path),
            },
            "artifact_inventory": {
                "path": inventory_relative,
                "sha256": REPORT.digest(inventory_path),
            },
            "inspection_contract": inspection_reference,
            "terminal_evidence_contract": terminal_reference,
            "declared_candidate_files": candidate_files,
        }
        write_yaml(change_set_path, change_set)

        safe_paths = candidate_files[:-1]
        scope = {
            "release_scoped_audit_manifest_schema_version": 3,
            "release_id": release_id,
            "cycle": cycle,
            "scope_purpose": "offline_release_candidate_audit",
            "change_set": {
                "path": change_set_relative,
                "sha256": REPORT.digest(change_set_path),
            },
            "artifact_inventory": {
                "path": inventory_relative,
                "sha256": REPORT.digest(inventory_path),
            },
            "safe_artifacts": [
                {"path": item, "sha256": REPORT.digest(self.root / item)}
                for item in safe_paths
            ],
            "quarantine_exclusions": [],
            "qualified_native_trace_boundary": {
                "release_manifest": {
                    "path": release_relative,
                    "sha256": REPORT.digest(release_path),
                },
                "builder_preflight_manifest": {
                    "path": builder_relative,
                    "sha256": builder_hash,
                },
                "candidate_definition_bundle": {
                    "path": bundle_relative,
                    "sha256": bundle_hash,
                },
                "required_trace_count": 1,
            },
            "safety": {
                "raw_quarantine_access": "forbidden",
                "canary_eligible": False,
                "new_risk": False,
                "live_effect": "none",
                "authority_effect": "none",
            },
        }
        write_yaml(scope_path, scope)
        payload, code = REPORT.command_audit(
            Namespace(
                cycle=cycle,
                release_id=release_id,
                scope_manifest=scope_relative,
            )
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["passed"])
        self.assertEqual(payload["data"]["qualified_native_trace_count"], 1)
        artifact = REPORT.load_json(
            Path(payload["data"]["artifact"]),
            "Release-scoped Audit Artifact",
        )
        self.assertEqual(artifact["qualified_native_trace_count"], 1)
        self.assertEqual(
            len(
                [
                    check
                    for check in artifact["checks"]
                    if check["rule"] == "release_scoped_qualified_native_trace"
                ]
            ),
            1,
        )

        invalid_semantic_gates = {
            "missing": None,
            "disabled": {"schema_version": 1, "required": False},
            "downgraded": {"schema_version": 2, "required": True},
            "boolean-schema": {"schema_version": True, "required": True},
            "float-schema": {"schema_version": 1.0, "required": True},
        }
        for label, invalid_gate in invalid_semantic_gates.items():
            with self.subTest(schema_2_semantic_gate=label):
                invalid_schema_2_release = json.loads(json.dumps(release))
                if invalid_gate is None:
                    invalid_schema_2_release.pop(
                        "semantic_cross_binding_validation"
                    )
                else:
                    invalid_schema_2_release[
                        "semantic_cross_binding_validation"
                    ] = invalid_gate
                write_yaml(release_path, invalid_schema_2_release)
                invalid_boundary = json.loads(
                    json.dumps(scope["qualified_native_trace_boundary"])
                )
                invalid_boundary["release_manifest"][
                    "sha256"
                ] = REPORT.digest(release_path)
                with self.assertRaises(REPORT.CliError) as invalid_gate_error:
                    REPORT.release_scoped_audit_native_trace_boundary(
                        invalid_boundary,
                        release_id,
                    )
                self.assertEqual(
                    invalid_gate_error.exception.error_code,
                    "release_scoped_audit_native_trace_boundary_invalid",
                )
        for label, invalid_schema in {
            "boolean": True,
            "float": 2.0,
        }.items():
            with self.subTest(release_schema_type=label):
                invalid_schema_release = json.loads(json.dumps(release))
                invalid_schema_release[
                    "operational_release_manifest_schema_version"
                ] = invalid_schema
                write_yaml(release_path, invalid_schema_release)
                invalid_boundary = json.loads(
                    json.dumps(scope["qualified_native_trace_boundary"])
                )
                invalid_boundary["release_manifest"][
                    "sha256"
                ] = REPORT.digest(release_path)
                with self.assertRaises(REPORT.CliError) as invalid_schema_error:
                    REPORT.release_scoped_audit_native_trace_boundary(
                        invalid_boundary,
                        release_id,
                    )
                self.assertEqual(
                    invalid_schema_error.exception.error_code,
                    "release_scoped_audit_native_trace_boundary_invalid",
                )
        write_yaml(release_path, release)

        invalid_inventory = json.loads(json.dumps(inventory))
        invalid_inventory["inspection_contract"]["sha256"] = "0" * 64
        with self.assertRaises(REPORT.CliError) as governance_metadata_failure:
            REPORT.release_scoped_audit_validate_governance_metadata(
                change_set,
                invalid_inventory,
                inventory_path,
                REPORT.digest(inventory_path),
            )
        self.assertEqual(
            governance_metadata_failure.exception.error_code,
            "release_scoped_audit_governance_metadata_invalid",
        )

        trace["automation_prompt_bindings"][0]["configuration_verified"] = True
        trace_path.write_text(
            json.dumps(trace, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        trace_hash = REPORT.digest(trace_path)
        builder["scenarios"][0]["trace_sha256"] = trace_hash
        write_yaml(builder_path, builder)
        builder_hash = REPORT.digest(builder_path)
        release["bindings"][0]["sha256"] = builder_hash
        release["bindings"][2]["sha256"] = trace_hash
        write_yaml(release_path, release)
        changed_hashes = {
            release_relative: REPORT.digest(release_path),
            builder_relative: builder_hash,
            trace_relative: trace_hash,
        }
        for item in scope["safe_artifacts"]:
            if item["path"] in changed_hashes:
                item["sha256"] = changed_hashes[item["path"]]
        scope["qualified_native_trace_boundary"]["release_manifest"][
            "sha256"
        ] = changed_hashes[release_relative]
        scope["qualified_native_trace_boundary"]["builder_preflight_manifest"][
            "sha256"
        ] = builder_hash
        write_yaml(scope_path, scope)
        with self.assertRaises(REPORT.CliError) as semantic_failure:
            REPORT.command_audit(
                Namespace(
                    cycle=cycle,
                    release_id=release_id,
                    scope_manifest=scope_relative,
                )
            )
        self.assertEqual(
            semantic_failure.exception.error_code,
            "release_scoped_audit_native_trace_invalid",
        )

    def test_governance_bundle_verify_is_read_only_and_accepts_terminal_outputs(self):
        bundle_path, _ = self.build_governance_bundle_fixture()
        before = sorted(
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")
            if path.is_file()
        )
        payload, code = REPORT.command_governance_bundle_verify(
            Namespace(
                bundle=(
                    "workspace/qa/terminal-evidence-bundles/governance-test.yaml"
                )
            )
        )
        after = sorted(
            str(path.relative_to(self.root))
            for path in self.root.rglob("*")
            if path.is_file()
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["verified"])
        self.assertEqual(
            payload["data"]["decision"],
            "governance_commit_bundle_verified",
        )
        self.assertFalse(payload["data"]["repository_artifact_written"])
        self.assertFalse(payload["data"]["release_qa_passed"])
        self.assertFalse(payload["data"]["runtime_verified"])
        self.assertFalse(payload["data"]["automation_enabled"])
        self.assertFalse(payload["data"]["canary_permitted"])
        self.assertEqual(before, after)

    def test_governance_bundle_verify_accepts_schema3_bound_native_trace(self):
        bundle_path, _ = self.build_governance_bundle_fixture()
        release_id = "test-retired-release"
        release_relative = "workspace/releases/test-retired-release.yaml"
        builder_relative = (
            "workspace/release-preflight/ops-manifests/"
            "test-retired-release-builder.yaml"
        )
        definitions_relative = (
            "workspace/automation/definitions/"
            "test-retired-release-candidate-definitions.yaml"
        )
        trace_relative = (
            "workspace/release-preflight/traces/"
            "ops-replay-governance-test-20260801T000000+0800-abc123.json"
        )
        release_path = self.root / release_relative
        builder_path = self.root / builder_relative
        definitions_path = self.root / definitions_relative
        trace_path = self.root / trace_relative
        for path in (release_path, builder_path, definitions_path, trace_path):
            path.parent.mkdir(parents=True, exist_ok=True)

        definitions = {
            "automation_candidate_definition_bundle_schema_version": 1,
            "target_release_fragment": release_id,
            "entries": [
                {
                    "automation_id": "governance-test-automation",
                    "binding_aliases": ["governance-test-automation"],
                    "candidate_prompt_sha256": "1" * 64,
                    "candidate_definition_sha256": "2" * 64,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }
            ],
            "candidate_definition_verified": True,
            "configuration_verified": False,
            "runtime_identity_verified": False,
            "formal_control_plane_modified": False,
            "automation_executed": False,
            "risk_access": False,
            "broker_access": False,
            "live_effect": "none",
        }
        definitions_path.write_text(
            REPORT.yaml.safe_dump(definitions, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        definitions_hash = REPORT.digest(definitions_path)
        trace = {
            "runtime_replay_trace_schema_version": 1,
            "trace_id": "governance-test-trace",
            "scenario_id": "governance-test",
            "automation_prompt_bindings": [
                {
                    "automation_id": "governance-test-automation",
                    "binding_source": "versioned_candidate_definition",
                    "candidate_definition_bundle_path": definitions_relative,
                    "candidate_definition_bundle_sha256": definitions_hash,
                    "candidate_definition_sha256": "2" * 64,
                    "candidate_prompt_sha256": "1" * 64,
                    "candidate_definition_verified": True,
                    "configuration_verified": False,
                    "runtime_identity_verified": False,
                }
            ],
            "virtual_time_only": True,
            "production_broker_access": False,
            "live_effect": "none",
            "steps": [{"step_id": "fixture", "passed": True}],
            "decision": "passed",
        }
        trace_path.write_text(
            json.dumps(trace, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        trace_hash = REPORT.digest(trace_path)
        builder = {
            "ops_preflight_manifest_schema_version": 1,
            "release_id": release_id,
            "required_scenarios": ["governance-test"],
            "scenarios": [
                {
                    "scenario_id": "governance-test",
                    "trace_path": trace_relative,
                    "trace_sha256": trace_hash,
                }
            ],
            "evidence_integrity": {
                "native_ops_trace_only": True,
                "claim_token_persistence": "forbidden",
                "shell_capture": "forbidden",
            },
        }
        builder_path.write_text(
            REPORT.yaml.safe_dump(builder, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        builder_hash = REPORT.digest(builder_path)
        release = {
            "operational_release_manifest_schema_version": 1,
            "release_id": release_id,
            "bindings": [
                {"name": "builder", "path": builder_relative, "sha256": builder_hash},
                {
                    "name": "definitions",
                    "path": definitions_relative,
                    "sha256": definitions_hash,
                },
                {"name": "trace", "path": trace_relative, "sha256": trace_hash},
            ],
        }
        release_path.write_text(
            REPORT.yaml.safe_dump(release, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        inventory_path = (
            self.root / "workspace/qa/artifact-lifecycle-inventory-test-1.0.0.yaml"
        )
        change_set_path = (
            self.root / "workspace/qa/change-sets/governance-test-1.0.0.yaml"
        )
        scope_path = (
            self.root / "workspace/release-preflight/audit-scopes/governance-test.yaml"
        )
        audit_path = (
            self.root
            / "reports/audit/release-scoped/test-retired-release/2026-08-01/audit-test.json"
        )
        scan_path = (
            self.root / "workspace/decision-impact-scans/governance-bundle-final.yaml"
        )
        inspection_relative = (
            "workspace/qa/restricted-evidence-inspection-contract-governance-test.yaml"
        )
        classification_relative = (
            "workspace/qa/runtime-artifact-classification-policy-governance-test.yaml"
        )
        terminal_relative = (
            "workspace/qa/post-boundary-qa-terminal-evidence-contract-1.0.0.yaml"
        )
        inspection_path = self.root / inspection_relative
        classification_path = self.root / classification_relative
        terminal_path = self.root / terminal_relative
        inspection_path.write_text(
            REPORT.yaml.safe_dump(
                {"schema_version": 1, "authority_effect": "none"},
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        classification_path.write_text(
            REPORT.yaml.safe_dump(
                {"schema_version": 1, "raw_protected_content_access": "forbidden"},
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        inspection_reference = {
            "path": inspection_relative,
            "sha256": REPORT.digest(inspection_path),
        }
        terminal_reference = {
            "path": terminal_relative,
            "sha256": REPORT.digest(terminal_path),
        }
        inventory = REPORT.load_yaml(inventory_path, "Inventory")
        candidate_files = inventory["active_candidate_allowlist"]
        candidate_files.extend(
            [
                release_relative,
                builder_relative,
                definitions_relative,
                trace_relative,
                inspection_relative,
                classification_relative,
            ]
        )
        inventory["inspection_contract"] = inspection_reference
        inventory["terminal_evidence_contract"] = terminal_reference
        inventory_path.write_text(
            REPORT.yaml.safe_dump(inventory, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        change_set = REPORT.load_yaml(change_set_path, "Change Set")
        change_set["declared_candidate_files"] = candidate_files
        change_set["artifact_inventory"]["sha256"] = REPORT.digest(inventory_path)
        change_set["inspection_contract"] = inspection_reference
        change_set["terminal_evidence_contract"] = terminal_reference
        change_set["classification_policy"] = {
            "path": classification_relative,
            "sha256": REPORT.digest(classification_path),
        }
        change_set_path.write_text(
            REPORT.yaml.safe_dump(change_set, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        scope = REPORT.load_yaml(scope_path, "Scope")
        scope["release_scoped_audit_manifest_schema_version"] = 3
        scope["change_set"]["sha256"] = REPORT.digest(change_set_path)
        scope["artifact_inventory"]["sha256"] = REPORT.digest(inventory_path)
        scope["safe_artifacts"] = [
            {"path": item, "sha256": REPORT.digest(self.root / item)}
            for item in candidate_files
            if item != "workspace/release-preflight/audit-scopes/governance-test.yaml"
        ]
        scope["qualified_native_trace_boundary"] = {
            "release_manifest": {
                "path": release_relative,
                "sha256": REPORT.digest(release_path),
            },
            "builder_preflight_manifest": {
                "path": builder_relative,
                "sha256": builder_hash,
            },
            "candidate_definition_bundle": {
                "path": definitions_relative,
                "sha256": definitions_hash,
            },
            "required_trace_count": 1,
        }
        scope_path.write_text(
            REPORT.yaml.safe_dump(scope, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        audit = REPORT.load_json(audit_path, "Audit")
        audit["scope_manifest"]["sha256"] = REPORT.digest(scope_path)
        audit["qualified_native_trace_count"] = 1
        audit["checks"] = [
            {
                "rule": "release_scoped_qualified_native_trace",
                "path": trace_relative,
                "passed": True,
            }
        ]
        audit_path.write_text(
            json.dumps(audit, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        final_scan = REPORT.load_yaml(scan_path, "Final Scan")
        final_scan["validated_evidence"]["change_set_sha256"] = REPORT.digest(
            change_set_path
        )
        final_scan["validated_evidence"]["scoped_audit_sha256"] = REPORT.digest(
            audit_path
        )
        scan_path.write_text(
            REPORT.yaml.safe_dump(final_scan, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        bundle = REPORT.load_yaml(bundle_path, "Bundle")
        bundle["base_boundary"]["change_set"]["sha256"] = REPORT.digest(
            change_set_path
        )
        bundle["base_boundary"]["artifact_inventory"]["sha256"] = REPORT.digest(
            inventory_path
        )
        bundle["base_boundary"]["scope_manifest"]["sha256"] = REPORT.digest(
            scope_path
        )
        bundle["base_boundary"]["scoped_audit"]["artifact"][
            "sha256"
        ] = REPORT.digest(audit_path)
        bundle["terminal_outputs"]["final_decision_impact_scan"][
            "sha256"
        ] = REPORT.digest(scan_path)
        bundle_path.write_text(
            REPORT.yaml.safe_dump(bundle, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        payload, code = REPORT.command_governance_bundle_verify(
            Namespace(bundle="workspace/qa/terminal-evidence-bundles/governance-test.yaml")
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["verified"])
        self.assertFalse(payload["data"]["release_qa_passed"])
        self.assertEqual(REPORT.digest(bundle_path), payload["evidence"][-1]["sha256"])

    def test_governance_bundle_verify_fails_closed_on_terminal_hash_drift(self):
        _, decision_path = self.build_governance_bundle_fixture()
        decision_path.write_text(
            decision_path.read_text(encoding="utf-8") + "\n漂移\n",
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.command_governance_bundle_verify(
                Namespace(
                    bundle=(
                        "workspace/qa/terminal-evidence-bundles/"
                        "governance-test.yaml"
                    )
                )
            )
        self.assertEqual(
            raised.exception.error_code,
            "governance_bundle_hash_mismatch",
        )

    def test_audit_verifies_nested_market_agent_tool_evidence(self):
        source = self.root / "workspace" / "market-summary.json"
        source.parent.mkdir(parents=True)
        source.write_text('{"tool":"market"}\n', encoding="utf-8")
        regime = self.root / "workspace" / "market-regime.json"
        regime.write_text(
            json.dumps(
                {
                    "tool_evidence": {
                        "summary": {
                            "path": str(source),
                            "sha256": REPORT.digest(source),
                        }
                    }
                }
            ),
            encoding="utf-8",
        )
        payload, code = REPORT.command_audit(Namespace(cycle="2026-07-24"))
        audit = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        nested_checks = [
            item
            for item in audit["checks"]
            if item.get("rule") == "evidence_sha256"
            and item.get("path") == str(regime)
        ]
        self.assertEqual(code, 0)
        self.assertEqual(len(nested_checks), 1)
        self.assertTrue(nested_checks[0]["passed"])

    def test_audit_requires_active_task_selector_and_mirror_to_match(self):
        context_dir = self.root / "workspace" / "context"
        context_dir.mkdir(parents=True)
        selected = context_dir / "paper-1.0.0.yaml"
        selected.write_text(
            "task_id: paper-task\nmode: paper\nstatus: active\n",
            encoding="utf-8",
        )
        mirror = context_dir / "current-task.yaml"
        mirror.write_bytes(selected.read_bytes())
        selector = context_dir / "active-task.yaml"
        selector.write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "path": "workspace/context/paper-1.0.0.yaml",
                    "sha256": REPORT.digest(selected),
                    "status": "active",
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        payload, code = REPORT.command_audit(Namespace(cycle="2026-07-25"))
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["passed"])
        mirror.write_text(
            "task_id: stale-task\nmode: platform\nstatus: active\n",
            encoding="utf-8",
        )
        failed, failed_code = REPORT.command_audit(
            Namespace(cycle="2026-07-25")
        )
        self.assertEqual(failed_code, 5)
        self.assertFalse(failed["data"]["passed"])
        self.assertEqual(
            failed["data"]["failures"][0]["rule"],
            "active_task_selection_integrity",
        )

    def test_alert_creates_redacted_idempotent_email_outbox_without_sending(self):
        evidence_path = self.root / "workspace" / "risk-decision.json"
        evidence_path.parent.mkdir(parents=True)
        evidence_path.write_text('{"decision":"rejected"}\n', encoding="utf-8")
        context_path = self.root / "workspace" / "context.yaml"
        context_path.write_text(
            "\n".join(
                [
                    "task_id: alert-test",
                    "status: active",
                    "notifications:",
                    "  preferred_channel: email",
                    "  recipient_alias: fund_manager",
                    "  store_recipient_address: false",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        incident_path = self.root / "workspace" / "incident.yaml"
        incident_path.write_text(
            "\n".join(
                [
                    "alert_schema_version: 1",
                    "task_id: alert-test",
                    "occurred_at: 2026-07-25T08:00:00+08:00",
                    "severity: critical",
                    "category: risk_rejection",
                    "summary: Risk Tool拒絕新的風險。",
                    "recommended_action: 維持現金並檢查風險證據。",
                    "dedup_key: risk-rejection-test",
                    "recipient_alias: fund_manager",
                    "channel: email",
                    "evidence:",
                    "  - type: risk_decision",
                    f"    path: {evidence_path}",
                    f"    sha256: {REPORT.digest(evidence_path)}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        first, code = REPORT.command_alert(
            Namespace(
                incident=str(incident_path),
                context=str(context_path),
            )
        )
        second, second_code = REPORT.command_alert(
            Namespace(
                incident=str(incident_path),
                context=str(context_path),
            )
        )
        artifact_path = Path(first["data"]["artifact"])
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        self.assertEqual(code, 0)
        self.assertEqual(second_code, 0)
        self.assertEqual(first["data"]["alert_id"], second["data"]["alert_id"])
        self.assertEqual(artifact["delivery_status"], "awaiting_approved_connector")
        self.assertFalse(artifact["external_delivery_attempted"])
        self.assertNotIn("@", artifact_path.read_text(encoding="utf-8"))

    def test_alert_normalizes_major_alias_to_major_anomaly(self):
        evidence_path = self.root / "workspace" / "major-alert-evidence.json"
        evidence_path.parent.mkdir(parents=True)
        evidence_path.write_text('{"decision":"rejected"}\n', encoding="utf-8")
        context_path = self.root / "workspace" / "major-alert-context.yaml"
        context_path.write_text(
            "\n".join(
                [
                    "task_id: major-alert-test",
                    "status: active",
                    "notifications:",
                    "  preferred_channel: email",
                    "  recipient_alias: fund_manager",
                    "  store_recipient_address: false",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        incident_path = self.root / "workspace" / "major-alert-incident.yaml"
        incident_path.write_text(
            "\n".join(
                [
                    "alert_schema_version: 1",
                    "task_id: major-alert-test",
                    "occurred_at: 2026-07-29T19:50:00+08:00",
                    "severity: major",
                    "category: automation_anomaly",
                    "summary: Automation 發現需要處理的異常。",
                    "recommended_action: 保持 fail-closed 並建立平台修復。",
                    "dedup_key: major-alert-test",
                    "recipient_alias: fund_manager",
                    "channel: email",
                    "evidence:",
                    "  - type: automation_evidence",
                    f"    path: {evidence_path}",
                    f"    sha256: {REPORT.digest(evidence_path)}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        payload, code = REPORT.command_alert(
            Namespace(incident=str(incident_path), context=str(context_path))
        )
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertEqual(code, 0)
        self.assertEqual(artifact["severity"], "major_anomaly")

    def test_alert_archives_mutable_source_evidence_for_future_audit(self):
        source_path = self.root / "tools" / "report" / "bin" / "source.py"
        source_path.parent.mkdir(parents=True)
        source_path.write_text("VALUE = 'before'\n", encoding="utf-8")
        source_hash = REPORT.digest(source_path)
        context_path = self.root / "workspace" / "archive-alert-context.yaml"
        context_path.parent.mkdir(parents=True, exist_ok=True)
        context_path.write_text(
            "\n".join(
                [
                    "task_id: archive-alert-test",
                    "status: active",
                    "notifications:",
                    "  preferred_channel: email",
                    "  recipient_alias: fund_manager",
                    "  store_recipient_address: false",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        incident_path = self.root / "workspace" / "archive-alert-incident.yaml"
        incident_path.write_text(
            "\n".join(
                [
                    "alert_schema_version: 1",
                    "task_id: archive-alert-test",
                    "occurred_at: 2026-07-29T20:40:00+08:00",
                    "severity: warning",
                    "category: repository_validation",
                    "summary: 保存可變來源快照。",
                    "recommended_action: 以快照驗證歷史告警。",
                    "dedup_key: archive-alert-test",
                    "recipient_alias: fund_manager",
                    "channel: email",
                    "evidence:",
                    "  - type: report_tool",
                    f"    path: {source_path}",
                    f"    sha256: {source_hash}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        REPORT.command_alert(
            Namespace(incident=str(incident_path), context=str(context_path))
        )
        archive_path = (
            self.root / "workspace" / "archive" / "evidence" / f"{source_hash}.py"
        )
        self.assertTrue(archive_path.is_file())
        self.assertEqual(REPORT.digest(archive_path), source_hash)
        source_path.write_text("VALUE = 'after'\n", encoding="utf-8")
        checks = []
        REPORT.audit_evidence_hashes(checks)
        source_check = next(
            check
            for check in checks
            if check["evidence_path"] == str(source_path.resolve())
        )
        self.assertTrue(source_check["passed"])
        self.assertEqual(source_check["resolved_path"], str(archive_path))

    def test_audit_marks_pre_snapshot_mutable_source_gap_nonblocking(self):
        source_path = self.root / "tools" / "report" / "bin" / "legacy-source.py"
        source_path.parent.mkdir(parents=True)
        source_path.write_text("VALUE = 'before'\n", encoding="utf-8")
        source_hash = REPORT.digest(source_path)
        source_path.write_text("VALUE = 'after'\n", encoding="utf-8")
        artifact_path = self.root / "workspace" / "notifications" / "outbox" / "legacy.json"
        artifact_path.parent.mkdir(parents=True)
        artifact_path.write_text(
            json.dumps(
                {
                    "created_at": "2026-07-29T20:34:59+08:00",
                    "evidence": [
                        {
                            "type": "report_tool",
                            "path": str(source_path),
                            "sha256": source_hash,
                        }
                    ],
                }
            ),
            encoding="utf-8",
        )
        checks = []
        REPORT.audit_evidence_hashes(checks)
        legacy_check = next(
            check for check in checks if check["path"] == str(artifact_path)
        )
        self.assertFalse(legacy_check["passed"])
        self.assertFalse(legacy_check["blocking"])
        self.assertEqual(
            legacy_check["classification"], "legacy_mutable_source_unarchived"
        )

    def test_connected_alert_records_redacted_idempotent_connector_receipt(self):
        evidence_path = self.root / "workspace" / "risk-decision-connected.json"
        evidence_path.parent.mkdir(parents=True)
        evidence_path.write_text('{"decision":"rejected"}\n', encoding="utf-8")
        context_path = self.root / "workspace" / "connected-context.yaml"
        context_path.write_text(
            "\n".join(
                [
                    "task_id: connected-alert-test",
                    "status: active",
                    "notifications:",
                    "  preferred_channel: email",
                    "  provider: Gmail OAuth Connector",
                    "  provider_approved: true",
                    "  connection_status: connected_and_verified",
                    "  external_delivery_enabled: true",
                    "  recipient_alias: fund_manager",
                    "  store_recipient_address: false",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        incident_path = self.root / "workspace" / "connected-incident.yaml"
        incident_path.write_text(
            "\n".join(
                [
                    "alert_schema_version: 1",
                    "task_id: connected-alert-test",
                    "occurred_at: 2026-07-26T00:00:00+08:00",
                    "severity: critical",
                    "category: risk_rejection",
                    "summary: Risk Tool拒絕新的風險。",
                    "recommended_action: 維持現金並檢查風險證據。",
                    "dedup_key: connected-risk-rejection-test",
                    "recipient_alias: fund_manager",
                    "channel: email",
                    "evidence:",
                    "  - type: risk_decision",
                    f"    path: {evidence_path}",
                    f"    sha256: {REPORT.digest(evidence_path)}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        alert, alert_code = REPORT.command_alert(
            Namespace(incident=str(incident_path), context=str(context_path))
        )
        outbox_path = Path(alert["data"]["artifact"])
        outbox = json.loads(outbox_path.read_text(encoding="utf-8"))
        receipt_args = Namespace(
            outbox=str(outbox_path),
            provider="gmail_oauth_connector",
            message_id="opaque-message-id",
            thread_id="opaque-thread-id",
            accepted_at="2026-07-26T00:01:00+08:00",
        )
        receipt, receipt_code = REPORT.command_alert_receipt(receipt_args)
        replay, replay_code = REPORT.command_alert_receipt(receipt_args)
        receipt_path = Path(receipt["data"]["artifact"])
        artifact = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(alert_code, 0)
        self.assertEqual(receipt_code, 0)
        self.assertEqual(replay_code, 0)
        self.assertEqual(outbox["delivery_status"], "pending_connector_delivery")
        self.assertEqual(artifact["delivery_status"], "connector_accepted")
        self.assertTrue(replay["data"]["idempotent_replay"])
        self.assertNotIn("opaque-message-id", receipt_path.read_text(encoding="utf-8"))
        self.assertNotIn("@", receipt_path.read_text(encoding="utf-8"))

    def test_native_gmail_api_alert_records_schema2_redacted_receipt(self):
        evidence_path = self.root / "workspace" / "gmail-api-risk-decision.json"
        evidence_path.parent.mkdir(parents=True)
        evidence_path.write_text('{"decision":"rejected"}\n', encoding="utf-8")
        context_path = self.root / "workspace" / "gmail-api-context.yaml"
        context_path.write_text(
            "\n".join(
                [
                    "task_id: gmail-api-alert-test",
                    "status: active",
                    "notifications:",
                    "  preferred_channel: email",
                    "  provider: Gmail API OAuth",
                    "  provider_approved: true",
                    "  connection_status: connected_and_verified",
                    "  external_delivery_enabled: true",
                    "  recipient_alias: fund_manager",
                    "  store_recipient_address: false",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        incident_path = self.root / "workspace" / "gmail-api-incident.yaml"
        incident_path.write_text(
            "\n".join(
                [
                    "alert_schema_version: 1",
                    "task_id: gmail-api-alert-test",
                    "occurred_at: 2026-08-10T10:40:00+08:00",
                    "severity: critical",
                    "category: risk_rejection",
                    "summary: Risk Tool拒絕新的風險。",
                    "recommended_action: 維持現金並檢查風險證據。",
                    "dedup_key: gmail-api-risk-rejection-test",
                    "recipient_alias: fund_manager",
                    "channel: email",
                    "evidence:",
                    "  - type: risk_decision",
                    f"    path: {evidence_path}",
                    f"    sha256: {REPORT.digest(evidence_path)}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        alert, alert_code = REPORT.command_alert(
            Namespace(incident=str(incident_path), context=str(context_path))
        )
        outbox_path = Path(alert["data"]["artifact"])
        outbox = json.loads(outbox_path.read_text(encoding="utf-8"))
        receipt_args = Namespace(
            outbox=str(outbox_path),
            provider="gmail_api_oauth",
            message_id="opaque-native-message-id",
            thread_id="opaque-native-thread-id",
            accepted_at="2026-08-10T10:41:00+08:00",
        )
        receipt, receipt_code = REPORT.command_alert_receipt(receipt_args)
        replay, replay_code = REPORT.command_alert_receipt(receipt_args)
        receipt_path = Path(receipt["data"]["artifact"])
        artifact = json.loads(receipt_path.read_text(encoding="utf-8"))
        self.assertEqual(alert_code, 0)
        self.assertEqual(receipt_code, 0)
        self.assertEqual(replay_code, 0)
        self.assertEqual(outbox["delivery_status"], "pending_gmail_api_delivery")
        self.assertEqual(outbox["delivery_adapter"], "gmail_api_oauth")
        self.assertFalse(outbox["requires_connector"])
        self.assertEqual(artifact["receipt_schema_version"], 2)
        self.assertEqual(artifact["provider"], "gmail_api_oauth")
        self.assertEqual(artifact["delivery_status"], "gmail_api_accepted")
        self.assertTrue(replay["data"]["idempotent_replay"])
        rendered = receipt_path.read_text(encoding="utf-8")
        self.assertNotIn("opaque-native-message-id", rendered)
        self.assertNotIn("@", rendered)
        checks = []
        REPORT.audit_notification_receipts(checks)
        receipt_check = next(
            item
            for item in checks
            if item["rule"] == "notification_delivery_receipt_integrity"
        )
        self.assertTrue(receipt_check["passed"], receipt_check)

    def test_native_gmail_api_receipt_rejects_legacy_connector_outbox(self):
        evidence_path = self.root / "workspace" / "legacy-provider-evidence.json"
        evidence_path.parent.mkdir(parents=True)
        evidence_path.write_text('{}\n', encoding="utf-8")
        context_path = self.root / "workspace" / "legacy-provider-context.yaml"
        context_path.write_text(
            "\n".join(
                [
                    "task_id: legacy-provider-test",
                    "status: active",
                    "notifications:",
                    "  preferred_channel: email",
                    "  provider: Gmail OAuth Connector",
                    "  provider_approved: true",
                    "  connection_status: connected_and_verified",
                    "  external_delivery_enabled: true",
                    "  recipient_alias: fund_manager",
                    "  store_recipient_address: false",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        incident_path = self.root / "workspace" / "legacy-provider-incident.yaml"
        incident_path.write_text(
            "\n".join(
                [
                    "alert_schema_version: 1",
                    "task_id: legacy-provider-test",
                    "occurred_at: 2026-08-10T10:40:00+08:00",
                    "severity: critical",
                    "category: runtime_failure",
                    "summary: Runtime失敗。",
                    "recommended_action: 維持停止。",
                    "dedup_key: legacy-provider-test",
                    "recipient_alias: fund_manager",
                    "channel: email",
                    "evidence:",
                    "  - type: source",
                    f"    path: {evidence_path}",
                    f"    sha256: {REPORT.digest(evidence_path)}",
                    "",
                ]
            ),
            encoding="utf-8",
        )
        alert, _ = REPORT.command_alert(
            Namespace(incident=str(incident_path), context=str(context_path))
        )
        with self.assertRaises(REPORT.CliError) as caught:
            REPORT.command_alert_receipt(
                Namespace(
                    outbox=alert["data"]["artifact"],
                    provider="gmail_api_oauth",
                    message_id="provider-mismatch",
                    thread_id=None,
                    accepted_at="2026-08-10T10:41:00+08:00",
                )
            )
        self.assertEqual(caught.exception.error_code, "alert_receipt_provider_mismatch")

    def write_live_readiness_fixture(
        self,
        *,
        bound_evidence,
        decision,
        tamper_hash=False,
    ):
        strategy_id = "tmf-test"
        strategy_version = "0.1.0"
        context_path = self.root / "workspace" / "context" / "paper.yaml"
        context_path.parent.mkdir(parents=True)
        context_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "context_schema_version": 3,
                    "context_id": "paper-test",
                    "version": "1.0.0",
                    "task_id": "paper-test",
                    "mode": "paper",
                    "status": "active",
                    "live_trading_approved": False,
                    "strategy": {
                        "id": strategy_id,
                        "version": strategy_version,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        current_task_path = self.root / "workspace" / "context" / "current-task.yaml"
        current_task_path.write_bytes(context_path.read_bytes())
        active_task_path = self.root / "workspace" / "context" / "active-task.yaml"
        active_task_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "path": str(context_path.relative_to(self.root)),
                    "sha256": REPORT.digest(context_path),
                    "status": "active",
                    "operational_mirror": {
                        "path": str(current_task_path.relative_to(self.root)),
                        "sha256": REPORT.digest(current_task_path),
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        protocol_path = self.root / "workspace" / "protocol.yaml"
        protocol_path.write_text("protocol_id: test\n", encoding="utf-8")
        state_path = (
            self.root
            / "strategies"
            / "state"
            / strategy_id
            / f"{strategy_version}.json"
        )
        state_path.parent.mkdir(parents=True)
        state_path.write_text(
            json.dumps(
                {
                    "strategy_id": strategy_id,
                    "strategy_version": strategy_version,
                    "stage": "experimental_paper",
                    "portfolio_eligible": True,
                    "live_eligible": False,
                }
            ),
            encoding="utf-8",
        )
        evidence_path = self.root / "workspace" / "evidence.json"
        evidence_path.write_text('{"verified":true}\n', encoding="utf-8")
        evidence_hash = REPORT.digest(evidence_path)
        if tamper_hash:
            evidence_hash = "0" * 64
        evidence_item = (
            {
                "path": str(evidence_path.relative_to(self.root)),
                "sha256": evidence_hash,
            }
            if bound_evidence
            else str(evidence_path.relative_to(self.root))
        )
        assessment_path = self.root / "workspace" / "assessment.yaml"
        assessment_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "assessment_schema_version": 2,
                    "assessment_id": "live-readiness-test",
                    "created_at": "2026-07-25T12:00:00+08:00",
                    "strategy_id": strategy_id,
                    "strategy_version": strategy_version,
                    "paper_context": {
                        "path": str(context_path.relative_to(self.root)),
                        "sha256": REPORT.digest(context_path),
                    },
                    "protocol": {
                        "path": str(protocol_path.relative_to(self.root)),
                        "sha256": REPORT.digest(protocol_path),
                    },
                    "domains": {
                        name: {
                            "conclusion": "sufficient",
                            "evidence": [evidence_item],
                        }
                        for name in REPORT.LIVE_READINESS_DOMAINS
                    },
                    "integrity_blockers": [],
                    "agent_decision": decision,
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        return assessment_path, context_path

    def test_live_readiness_legacy_evidence_can_only_continue_paper(self):
        assessment, context = self.write_live_readiness_fixture(
            bound_evidence=False,
            decision="continue_paper",
        )
        first, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=False,
            )
        )
        second, second_code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=False,
            )
        )
        self.assertEqual((code, second_code), (0, 0))
        self.assertEqual(first["data"]["artifact"], second["data"]["artifact"])
        self.assertEqual(first["data"]["decision"], "continue_paper")
        self.assertFalse(first["data"]["all_evidence_hash_bound"])

    def test_live_readiness_hash_bound_evidence_can_recommend_first_live_only(self):
        assessment, context = self.write_live_readiness_fixture(
            bound_evidence=True,
            decision="recommend_first_live",
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=False,
            )
        )
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "recommend_first_live")
        self.assertTrue(payload["data"]["all_evidence_hash_bound"])
        self.assertFalse(artifact["live_activation"])
        self.assertEqual(artifact["capital_effect"], "none")
        self.assertTrue(artifact["human_approval_required_for_live"])

    def test_live_readiness_uses_explicit_context_without_switching_parallel_selector(self):
        assessment, context = self.write_live_readiness_fixture(
            bound_evidence=True,
            decision="recommend_first_live",
        )
        context_root = self.root / "workspace" / "context"
        day_context = context_root / "parallel-day-1.0.0.yaml"
        day_context.write_text(
            REPORT.yaml.safe_dump(
                {
                    "context_schema_version": 3,
                    "context_id": "parallel-day",
                    "version": "1.0.0",
                    "task_id": "parallel-day",
                    "mode": "paper",
                    "status": "active",
                    "live_trading_approved": False,
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        current_task = context_root / "current-task.yaml"
        current_task.write_bytes(day_context.read_bytes())
        active_task = context_root / "active-task.yaml"
        active_task.write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "path": str(day_context.relative_to(self.root)),
                    "sha256": REPORT.digest(day_context),
                    "status": "active",
                    "operational_mirror": {
                        "path": str(current_task.relative_to(self.root)),
                        "sha256": REPORT.digest(current_task),
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        selector_before = active_task.read_bytes()
        mirror_before = current_task.read_bytes()

        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=False,
            )
        )
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )

        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["verified"])
        self.assertEqual(
            payload["data"]["context_selection_source"],
            "explicit_versioned_context",
        )
        self.assertEqual(
            artifact["context_selection_source"],
            "explicit_versioned_context",
        )
        self.assertEqual(active_task.read_bytes(), selector_before)
        self.assertEqual(current_task.read_bytes(), mirror_before)

    def test_live_readiness_rejects_tampered_evidence(self):
        assessment, context = self.write_live_readiness_fixture(
            bound_evidence=True,
            decision="recommend_first_live",
            tamper_hash=True,
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 5)
        self.assertEqual(payload["status"], "rejected")
        self.assertEqual(payload["data"]["decision"], "insufficient_evidence")
        self.assertFalse(payload["data"]["verified"])

    def write_multi_live_readiness_fixture(
        self,
        *,
        target_type,
        schema_version=3,
        tamper_second_state_hash=False,
        mismatch_portfolio_policy=False,
        duplicate_member=False,
        duplicate_protocol_member=False,
    ):
        strategy_specs = (
            ("tmf-first", "0.1.0"),
            ("tmf-second", "0.2.0"),
        )
        members = []
        protocol_members = []
        for strategy_id, strategy_version in strategy_specs:
            strategy_root = self.root / "strategies" / "library" / strategy_id
            strategy_root.mkdir(parents=True)
            library_path = strategy_root / f"{strategy_version}.yaml"
            library_path.write_text(
                f"id: {strategy_id}\nversion: {strategy_version}\n",
                encoding="utf-8",
            )
            config_path = (
                self.root
                / "workspace"
                / "configs"
                / f"{strategy_id}-{strategy_version}.yaml"
            )
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text("configuration: frozen\n", encoding="utf-8")
            qualification_path = (
                self.root
                / "workspace"
                / "qualifications"
                / f"{strategy_id}-{strategy_version}.yaml"
            )
            qualification_path.parent.mkdir(parents=True, exist_ok=True)
            qualification_path.write_text(
                "decision: experimental_paper\n",
                encoding="utf-8",
            )
            qualification_hash = REPORT.digest(qualification_path)
            state_path = (
                self.root
                / "strategies"
                / "state"
                / strategy_id
                / f"{strategy_version}.json"
            )
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "strategy_id": strategy_id,
                        "version": strategy_version,
                        "stage": "experimental_paper",
                        "portfolio_eligible": True,
                        "live_eligible": False,
                        "experimental_paper_qualification": {
                            "sha256": qualification_hash,
                        },
                    }
                ),
                encoding="utf-8",
            )
            state_hash = REPORT.digest(state_path)
            if tamper_second_state_hash and strategy_id == "tmf-second":
                state_hash = "0" * 64
            members.append(
                {
                    "id": strategy_id,
                    "version": strategy_version,
                    "required_stage": "experimental_paper",
                    "portfolio_eligible_required": True,
                    "library": {
                        "path": str(library_path.relative_to(self.root)),
                        "sha256": REPORT.digest(library_path),
                    },
                    "state": {
                        "path": str(state_path.relative_to(self.root)),
                        "sha256": state_hash,
                    },
                    "config": {
                        "path": str(config_path.relative_to(self.root)),
                        "sha256": REPORT.digest(config_path),
                    },
                    "qualification": {
                        "path": str(qualification_path.relative_to(self.root)),
                        "sha256": qualification_hash,
                    },
                }
            )
            protocol_members.append(
                {
                    "id": strategy_id,
                    "version": strategy_version,
                    "stage": "experimental_paper",
                    "qualification_sha256": qualification_hash,
                }
            )
        if duplicate_protocol_member:
            protocol_members.append(dict(protocol_members[1]))
        if duplicate_member:
            members.append(dict(members[1]))
        plan_path = self.root / "workspace" / "portfolio-plan.yaml"
        plan_path.write_text("policy: agreement_then_cash\n", encoding="utf-8")
        comparison_path = self.root / "workspace" / "portfolio-result.json"
        comparison_path.write_text('{"decision":"qualified"}\n', encoding="utf-8")
        portfolio_id = "tmf-agreement-then-cash"
        portfolio_version = "1.0.0"
        context = {
            "task_id": "paper-multi-test",
            "mode": "paper",
            "status": "active",
            "live_trading_approved": False,
            "strategy": {
                "id": strategy_specs[0][0],
                "version": strategy_specs[0][1],
            },
            "strategies": members,
            "portfolio_policy": {
                "id": portfolio_id,
                "version": portfolio_version,
                "historical_comparison": {
                    "plan": {
                        "path": str(plan_path.relative_to(self.root)),
                        "sha256": REPORT.digest(plan_path),
                    },
                    "result": {
                        "path": str(comparison_path.relative_to(self.root)),
                        "sha256": REPORT.digest(comparison_path),
                    },
                },
                "daily_selection": {
                    "only_one_nonflat_eligible_signal": "select_that_signal",
                    "both_nonflat_same_direction": "select_tmf_first",
                    "both_nonflat_opposite_direction": "cash",
                    "both_flat": "cash",
                    "missing_stale_or_unverifiable_evidence": "cash",
                    "ex_post_pnl_selection": "forbidden",
                },
                "required_alignment_cli": "portfolio align",
                "selected_strategy_count_maximum": 1,
                "account_contract_count_maximum": 1,
            },
            "portfolio_constraints": {
                "maximum_total_planned_risk_twd": 4000,
                "maximum_total_contracts": 1,
            },
        }
        context_path = self.root / "workspace" / "context" / "paper-multi.yaml"
        context_path.parent.mkdir(parents=True)
        context_path.write_text(
            REPORT.yaml.safe_dump(
                context,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        current_task_path = self.root / "workspace" / "context" / "current-task.yaml"
        current_task_path.write_bytes(context_path.read_bytes())
        active_task_path = self.root / "workspace" / "context" / "active-task.yaml"
        active_task_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "path": str(context_path.relative_to(self.root)),
                    "sha256": REPORT.digest(context_path),
                    "status": "active",
                    "operational_mirror": {
                        "path": str(current_task_path.relative_to(self.root)),
                        "sha256": REPORT.digest(current_task_path),
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        protocol_selection = {
            "policy_id": portfolio_id,
            "only_one_nonflat_eligible_signal": "select_that_signal",
            "both_nonflat_same_direction": "select_tmf_first",
            "both_nonflat_opposite_direction": (
                "select_tmf_second"
                if mismatch_portfolio_policy
                else "cash"
            ),
            "both_flat_or_unverifiable": "cash",
            "ex_post_pnl_selection": "forbidden",
            "maximum_selected_strategies": 1,
            "maximum_total_contracts": 1,
            "maximum_total_planned_risk_twd": 4000,
            "alignment_cli": "portfolio align --purpose paper_planning",
        }
        protocol_path = self.root / "workspace" / "protocol-multi.yaml"
        protocol_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "protocol_id": "multi-test",
                    "strategies": protocol_members,
                    "portfolio_selection": protocol_selection,
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        evidence_path = self.root / "workspace" / "evidence-multi.json"
        evidence_path.write_text('{"verified":true}\n', encoding="utf-8")
        if target_type == "portfolio":
            target_id = portfolio_id
            target_version = portfolio_version
        else:
            target_id, target_version = strategy_specs[1]
        assessment = {
            "assessment_schema_version": schema_version,
            "assessment_id": f"live-readiness-{target_type}-test",
            "created_at": "2026-07-27T20:00:00+08:00",
            "paper_context": {
                "path": str(context_path.relative_to(self.root)),
                "sha256": REPORT.digest(context_path),
            },
            "protocol": {
                "path": str(protocol_path.relative_to(self.root)),
                "sha256": REPORT.digest(protocol_path),
            },
            "domains": {
                name: {
                    "conclusion": "sufficient",
                    "evidence": [
                        {
                            "path": str(evidence_path.relative_to(self.root)),
                            "sha256": REPORT.digest(evidence_path),
                        }
                    ],
                }
                for name in REPORT.LIVE_READINESS_DOMAINS
            },
            "integrity_blockers": [],
            "agent_decision": (
                "continue_paper"
                if target_type == "portfolio" and schema_version == 2
                else "recommend_first_live"
            ),
        }
        if schema_version == 3:
            assessment["target"] = {
                "type": target_type,
                "id": target_id,
                "version": target_version,
            }
        else:
            assessment["strategy_id"] = target_id
            assessment["strategy_version"] = target_version
        assessment_path = self.root / "workspace" / "assessment-multi.yaml"
        assessment_path.write_text(
            REPORT.yaml.safe_dump(
                assessment,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        return assessment_path, context_path

    def test_live_readiness_verifies_second_context_strategy(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="strategy",
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["verified"])
        self.assertEqual(payload["data"]["target_type"], "strategy")
        self.assertEqual(payload["data"]["target_id"], "tmf-second")
        self.assertEqual(payload["data"]["decision"], "recommend_first_live")

    def test_live_readiness_verifies_portfolio_and_all_member_states(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="portfolio",
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=False,
            )
        )
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["verified"])
        self.assertEqual(payload["data"]["target_type"], "portfolio")
        self.assertEqual(len(artifact["strategy_states"]), 2)
        self.assertEqual(artifact["portfolio_policy"]["limits"]["maximum_total_contracts"], 1)
        self.assertIsNone(artifact["strategy_id"])
        self.assertFalse(artifact["live_activation"])

    def test_live_readiness_schema_2_portfolio_is_capped_at_continue(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="portfolio",
            schema_version=2,
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["verified"])
        self.assertEqual(payload["data"]["decision"], "continue_paper")

    def test_live_readiness_rejects_portfolio_policy_mismatch(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="portfolio",
            mismatch_portfolio_policy=True,
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 5)
        self.assertFalse(payload["data"]["verified"])
        self.assertTrue(
            any(
                check["rule"] == "portfolio_policy_fixed_rules"
                and not check["passed"]
                for check in payload["data"]["checks"]
            )
        )

    def test_live_readiness_rejects_tampered_secondary_state_hash(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="portfolio",
            tamper_second_state_hash=True,
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 5)
        self.assertFalse(payload["data"]["verified"])
        self.assertTrue(
            any(
                check["rule"] == "tmf-second@0.2.0_state_hash"
                and not check["passed"]
                for check in payload["data"]["checks"]
            )
        )

    def test_live_readiness_rejects_duplicate_context_member(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="portfolio",
            duplicate_member=True,
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 5)
        self.assertFalse(payload["data"]["verified"])
        self.assertTrue(
            any(
                check["rule"] == "context_strategy_members_unique"
                and not check["passed"]
                for check in payload["data"]["checks"]
            )
        )

    def test_live_readiness_rejects_duplicate_protocol_member(self):
        assessment, context = self.write_multi_live_readiness_fixture(
            target_type="strategy",
            duplicate_protocol_member=True,
        )
        payload, code = REPORT.command_live_readiness(
            Namespace(
                assessment=str(assessment),
                context=str(context),
                dry_run=True,
            )
        )
        self.assertEqual(code, 5)
        self.assertFalse(payload["data"]["verified"])
        self.assertTrue(
            any(
                check["rule"] == "protocol_strategy_members_unique"
                and not check["passed"]
                for check in payload["data"]["checks"]
            )
        )

    def test_memory_audit_detects_tampered_source(self):
        original_root = REPORT.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            source = root / "workspace" / "decisions" / "source.md"
            source.parent.mkdir(parents=True)
            source.write_text(
                "---\ncreated_at: 2026-07-24T12:00:00+08:00\n---\n來源\n",
                encoding="utf-8",
            )
            index = {
                "memory_index_schema_version": 1,
                "index_id": "memory-index-test",
                "as_of": "2026-07-25T08:00:00+08:00",
                "sources": [
                    {
                        "path": "workspace/decisions/source.md",
                        "sha256": REPORT.digest(source),
                        "knowledge_time": "2026-07-24T12:00:00+08:00",
                    }
                ],
            }
            index_path = (
                root
                / "workspace"
                / "memory"
                / "indexes"
                / "2026-07-25"
                / "index.json"
            )
            index_path.parent.mkdir(parents=True)
            index_path.write_text(json.dumps(index), encoding="utf-8")
            clean_checks = []
            REPORT.audit_memory_artifacts(clean_checks)
            source.write_text("已遭修改", encoding="utf-8")
            tampered_checks = []
            REPORT.audit_memory_artifacts(tampered_checks)
        REPORT.ROOT = original_root
        self.assertTrue(clean_checks[0]["passed"])
        self.assertFalse(tampered_checks[0]["passed"])
        self.assertFalse(tampered_checks[0]["blocking"])
        self.assertEqual(
            tampered_checks[0]["classification"],
            "memory_index_source_drift_nonblocking",
        )

    def test_memory_audit_marks_historical_index_source_drift_nonblocking(self):
        original_root = REPORT.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            source = root / "workspace" / "decisions" / "source.md"
            source.parent.mkdir(parents=True)
            source.write_text("第一版\n", encoding="utf-8")
            first_hash = REPORT.digest(source)
            old_index_path = root / "workspace" / "memory" / "indexes" / "2026-07-29" / "old.json"
            old_index_path.parent.mkdir(parents=True)
            old_index_path.write_text(
                json.dumps(
                    {
                        "memory_index_schema_version": 1,
                        "index_id": "memory-index-old",
                        "as_of": "2026-07-29T20:00:00+08:00",
                        "created_at": "2026-07-29T20:00:01+08:00",
                        "sources": [{"path": "workspace/decisions/source.md", "sha256": first_hash, "knowledge_time": "2026-07-29T19:59:00+08:00"}],
                    }
                ),
                encoding="utf-8",
            )
            source.write_text("第二版\n", encoding="utf-8")
            latest_hash = REPORT.digest(source)
            latest_index_path = root / "workspace" / "memory" / "indexes" / "2026-07-29" / "latest.json"
            latest_index_path.write_text(
                json.dumps(
                    {
                        "memory_index_schema_version": 1,
                        "index_id": "memory-index-latest",
                        "as_of": "2026-07-29T20:10:00+08:00",
                        "created_at": "2026-07-29T20:10:01+08:00",
                        "sources": [{"path": "workspace/decisions/source.md", "sha256": latest_hash, "knowledge_time": "2026-07-29T20:09:00+08:00"}],
                    }
                ),
                encoding="utf-8",
            )
            checks = []
            REPORT.audit_memory_artifacts(checks)
        REPORT.ROOT = original_root
        old_check = next(check for check in checks if check["path"] == str(old_index_path))
        latest_check = next(check for check in checks if check["path"] == str(latest_index_path))
        self.assertFalse(old_check["passed"])
        self.assertFalse(old_check["blocking"])
        self.assertEqual(
            old_check["classification"], "memory_index_source_drift_nonblocking"
        )
        self.assertTrue(latest_check["passed"])
        self.assertTrue(latest_check["blocking"])


class AiCostReportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.original_root = REPORT.ROOT
        self.original_cost_root = REPORT.AI_COST_REPORT_ROOT
        self.original_cost_supersession_root = REPORT.AI_COST_SUPERSESSION_ROOT
        self.original_cost_remediation_root = REPORT.AI_COST_REMEDIATION_ROOT
        REPORT.ROOT = self.root
        REPORT.AI_COST_REPORT_ROOT = self.root / "reports" / "cost"
        REPORT.AI_COST_SUPERSESSION_ROOT = REPORT.AI_COST_REPORT_ROOT / "supersessions"
        REPORT.AI_COST_REMEDIATION_ROOT = REPORT.AI_COST_REPORT_ROOT / "remediations"

        rules = self.root / "rules"
        rules.mkdir(parents=True)
        self.cost_policy = rules / "ai-cost-policy-1.0.0.yaml"
        self.cost_policy.write_text(
            REPORT.yaml.safe_dump(
                {
                    "policy_schema_version": 1,
                    "policy_id": "ai-cost-test",
                    "version": "1.0.0",
                    "status": "active",
                    "operational_hard_limits": {
                        "global": {
                            "maximum_unplanned_retries": 1,
                            "maximum_normal_email_notifications": 0,
                        },
                        "no_exposure": {
                            "maximum_external_capability_calls": 0,
                        },
                        "autonomous_nightly_research": {
                            "maximum_idea_briefs": 15,
                            "maximum_formal_candidates": 2,
                        },
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        (rules / "active-ai-cost-policy.yaml").write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "path": "rules/ai-cost-policy-1.0.0.yaml",
                    "sha256": REPORT.digest(self.cost_policy),
                    "status": "active",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )

        self.model_policy = rules / "model-routing-policy-1.1.0.yaml"
        self.model_policy.write_text(
            REPORT.yaml.safe_dump(
                {
                    "policy_id": "model-test",
                    "version": "1.1.0",
                    "status": "active",
                    "agent_routes": {
                        "research_agent": {
                            "model": "gpt-frontier",
                            "reasoning_effort": "high",
                        }
                    },
                    "composite_automation_routes": {
                        "autonomous_nightly_research": {
                            "model": "gpt-frontier",
                            "reasoning_effort": "high",
                        }
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        (rules / "active-model-routing-policy.yaml").write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "path": "rules/model-routing-policy-1.1.0.yaml",
                    "sha256": REPORT.digest(self.model_policy),
                    "status": "active",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )

    def tearDown(self):
        REPORT.ROOT = self.original_root
        REPORT.AI_COST_REPORT_ROOT = self.original_cost_root
        REPORT.AI_COST_SUPERSESSION_ROOT = self.original_cost_supersession_root
        REPORT.AI_COST_REMEDIATION_ROOT = self.original_cost_remediation_root
        self.temporary.cleanup()

    def write_observation(
        self,
        *,
        model="gpt-frontier",
        provider_status="unavailable",
        input_tokens=None,
        idea_briefs=3,
    ):
        observation = {
            "ai_cost_observation_schema_version": 1,
            "observation_id": "cost-observation-test",
            "cycle": "2026-07-27",
            "recorded_at": REPORT.datetime.fromisoformat("2026-07-27T20:40:00+08:00"),
            "workflow_id": "nightly-research-test",
            "automation_id": "ai-quant-lab-2",
            "route": {
                "scope": "automation",
                "key": "autonomous_nightly_research",
                "model": model,
                "reasoning_effort": "high",
            },
            "cost_policy": {
                "path": "rules/ai-cost-policy-1.0.0.yaml",
                "sha256": REPORT.digest(self.cost_policy),
            },
            "model_routing_policy": {
                "path": "rules/model-routing-policy-1.1.0.yaml",
                "sha256": REPORT.digest(self.model_policy),
            },
            "operating_state": "normal",
            "provider_usage": {
                "status": provider_status,
                "input_tokens": input_tokens,
                "output_tokens": None,
                "billed_amount": None,
                "currency": None,
                "evidence": [],
            },
            "proxy_usage": {
                "cli_calls": 4,
                "external_capability_calls": 1,
                "unplanned_retries": 0,
                "idea_briefs": idea_briefs,
                "formal_candidates": 1,
                "backtest_runs": 1,
                "normal_email_notifications": 0,
                "anomaly_email_notifications": 0,
            },
            "controls": {
                "deterministic_cli_first": True,
                "state_driven_short_circuit_applied": False,
                "cost_based_model_downgrade_used": False,
                "escalation_reason": None,
            },
            "outcome": {
                "status": "completed",
                "quality_gate": "passed",
                "safety_gate": "passed",
            },
            "authority_effect": "none",
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
        }
        path = self.root / "workspace" / "cost" / "observation.yaml"
        path.parent.mkdir(parents=True)
        path.write_text(
            REPORT.yaml.safe_dump(
                observation,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        return path

    def test_ai_cost_accepts_unknown_provider_usage_without_inventing_amount(self):
        observation = self.write_observation()
        payload, code = REPORT.command_ai_cost(Namespace(observation=str(observation)))
        artifact = json.loads(
            Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["decision"], "within_operational_budget")
        self.assertFalse(payload["data"]["provider_cost_known"])
        self.assertIsNone(artifact["provider_usage"]["input_tokens"])
        self.assertIsNone(artifact["provider_usage"]["billed_amount"])
        self.assertFalse(artifact["investment_decision"])

    def test_ai_cost_rejects_unknown_usage_with_claimed_tokens(self):
        observation = self.write_observation(input_tokens=123)
        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.command_ai_cost(Namespace(observation=str(observation)))
        self.assertEqual(
            raised.exception.error_code,
            "ai_cost_unavailable_values_forbidden",
        )

    def test_ai_cost_detects_route_mismatch_and_research_budget_breach(self):
        observation = self.write_observation(model="gpt-cheap", idea_briefs=16)
        payload, code = REPORT.command_ai_cost(Namespace(observation=str(observation)))
        self.assertEqual(code, 5)
        self.assertEqual(payload["data"]["decision"], "cost_control_breach")
        self.assertIn("model_route_mismatch", payload["data"]["hard_limit_breaches"])
        self.assertIn(
            "research_idea_briefs_exceeded",
            payload["data"]["hard_limit_breaches"],
        )

    def test_ai_cost_limit_breach_is_notification_only_when_policy_allows(self):
        policy = REPORT.yaml.safe_load(self.cost_policy.read_text(encoding="utf-8"))
        policy["failure_effects"] = {
            "operational_hard_limit_breach": {"action": "notify_only"}
        }
        self.cost_policy.write_text(
            REPORT.yaml.safe_dump(policy, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        selector_path = self.root / "rules" / "active-ai-cost-policy.yaml"
        selector = REPORT.yaml.safe_load(selector_path.read_text(encoding="utf-8"))
        selector["sha256"] = REPORT.digest(self.cost_policy)
        selector_path.write_text(
            REPORT.yaml.safe_dump(selector, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        observation = self.write_observation(idea_briefs=16)
        payload, code = REPORT.command_ai_cost(Namespace(observation=str(observation)))

        self.assertEqual(code, 0)
        self.assertEqual(payload["status"], "ok")
        self.assertEqual(payload["data"]["decision"], "cost_warning")
        self.assertEqual(payload["data"]["blocking_breaches"], [])
        self.assertEqual(
            payload["data"]["cost_warnings"],
            ["research_idea_briefs_exceeded"],
        )
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertEqual(len(checks), 1)
        self.assertTrue(checks[0]["passed"])

    def test_ai_cost_report_is_covered_by_repository_audit(self):
        observation = self.write_observation()
        REPORT.command_ai_cost(Namespace(observation=str(observation)))
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertEqual(len(checks), 1)
        self.assertTrue(checks[0]["passed"])

    def test_ai_cost_audit_accepts_selector_superseded_after_report(self):
        observation = self.write_observation()
        REPORT.command_ai_cost(Namespace(observation=str(observation)))
        rules = self.root / "rules"
        new_cost_policy = rules / "ai-cost-policy-1.1.0.yaml"
        new_cost_policy.write_text(
            REPORT.yaml.safe_dump(
                {
                    "policy_schema_version": 1,
                    "policy_id": "ai-cost-test",
                    "version": "1.1.0",
                    "status": "active",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        new_model_policy = rules / "model-routing-policy-1.2.0.yaml"
        new_model_policy.write_text(
            REPORT.yaml.safe_dump(
                {
                    "policy_id": "model-test",
                    "version": "1.2.0",
                    "status": "active",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        (rules / "active-ai-cost-policy.yaml").write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "selected_at": "2099-01-01T00:00:00+08:00",
                    "policy_id": "ai-cost-test",
                    "path": "rules/ai-cost-policy-1.1.0.yaml",
                    "sha256": REPORT.digest(new_cost_policy),
                    "status": "active",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        (rules / "active-model-routing-policy.yaml").write_text(
            REPORT.yaml.safe_dump(
                {
                    "selection_schema_version": 1,
                    "selected_at": "2099-01-01T00:00:00+08:00",
                    "policy_id": "model-test",
                    "path": "rules/model-routing-policy-1.2.0.yaml",
                    "sha256": REPORT.digest(new_model_policy),
                    "status": "active",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertTrue(checks[0]["passed"])
        self.assertEqual(
            set(checks[0]["superseded_selector_evidence"]),
            {
                "active_ai_cost_policy_selector",
                "active_model_routing_policy_selector",
            },
        )

    def test_ai_cost_audit_rejects_changed_selector_without_later_selection(self):
        observation = self.write_observation()
        REPORT.command_ai_cost(Namespace(observation=str(observation)))
        selector = self.root / "rules" / "active-ai-cost-policy.yaml"
        value = REPORT.yaml.safe_load(selector.read_text(encoding="utf-8"))
        value["selected_at"] = "2000-01-01T00:00:00+08:00"
        selector.write_text(
            REPORT.yaml.safe_dump(value, sort_keys=False),
            encoding="utf-8",
        )
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertFalse(checks[0]["passed"])

    def write_no_exposure_failed_gate_pair(self):
        rejected_observation = self.write_observation()
        original = REPORT.yaml.safe_load(
            rejected_observation.read_text(encoding="utf-8")
        )
        original["observation_id"] = "cost-observation-noexposure"
        original["operating_state"] = "no_exposure"
        original["proxy_usage"]["external_capability_calls"] = 1
        rejected_observation.write_text(
            REPORT.yaml.safe_dump(original, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        rejected_payload, rejected_code = REPORT.command_ai_cost(
            Namespace(observation=str(rejected_observation))
        )
        self.assertEqual(rejected_code, 5)

        corrected_observation = self.root / "workspace" / "cost" / "corrected.yaml"
        corrected = dict(original)
        corrected["observation_id"] = "cost-observation-noexposure-failed-gate"
        corrected["operating_state"] = "failed_gate"
        corrected_observation.write_text(
            REPORT.yaml.safe_dump(corrected, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        corrected_payload, corrected_code = REPORT.command_ai_cost(
            Namespace(observation=str(corrected_observation))
        )
        self.assertEqual(corrected_code, 0)
        return (
            Path(rejected_payload["data"]["artifact"]),
            Path(corrected_payload["data"]["artifact"]),
        )

    def test_ai_cost_supersession_preserves_rejected_report_and_unblocks_audit(self):
        rejected, corrected = self.write_no_exposure_failed_gate_pair()
        payload, code = REPORT.command_ai_cost_supersede(
            Namespace(rejected_report=str(rejected), corrected_report=str(corrected))
        )
        self.assertEqual(code, 0)
        self.assertFalse(payload["data"]["idempotent_replay"])
        self.assertTrue(rejected.is_file())
        replay, replay_code = REPORT.command_ai_cost_supersede(
            Namespace(rejected_report=str(rejected), corrected_report=str(corrected))
        )
        self.assertEqual(replay_code, 0)
        self.assertTrue(replay["data"]["idempotent_replay"])
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertTrue(all(check["passed"] for check in checks))
        original_check = next(
            check
            for check in checks
            if check["rule"] == "ai_cost_report_integrity"
            and check["path"] == str(rejected)
        )
        self.assertEqual(
            original_check["classification"], "superseded_cost_control_breach"
        )

    def test_ai_cost_supersession_rejects_non_allowed_cost_breach(self):
        rejected, corrected = self.write_no_exposure_failed_gate_pair()
        value = json.loads(rejected.read_text(encoding="utf-8"))
        value["hard_limit_breaches"] = ["unplanned_retries_exceeded"]
        rejected.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.command_ai_cost_supersede(
                Namespace(rejected_report=str(rejected), corrected_report=str(corrected))
            )
        self.assertEqual(raised.exception.error_code, "ai_cost_supersession_pair_invalid")

    def test_ai_cost_supersession_tamper_remains_blocking(self):
        rejected, corrected = self.write_no_exposure_failed_gate_pair()
        payload, _ = REPORT.command_ai_cost_supersede(
            Namespace(rejected_report=str(rejected), corrected_report=str(corrected))
        )
        artifact_path = Path(payload["data"]["artifact"])
        artifact = json.loads(artifact_path.read_text(encoding="utf-8"))
        artifact["evidence"][0]["sha256"] = "0" * 64
        artifact_path.write_text(
            json.dumps(artifact, ensure_ascii=False),
            encoding="utf-8",
        )
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertTrue(
            any(
                check["rule"] == "ai_cost_supersession_integrity"
                and not check["passed"]
                for check in checks
            )
        )

    def test_ai_cost_supersession_multiple_valid_chains_fail_closed(self):
        rejected, corrected = self.write_no_exposure_failed_gate_pair()
        payload, _ = REPORT.command_ai_cost_supersede(
            Namespace(rejected_report=str(rejected), corrected_report=str(corrected))
        )
        artifact_path = Path(payload["data"]["artifact"])
        duplicate = artifact_path.with_name("duplicate-valid-supersession.json")
        duplicate.write_bytes(artifact_path.read_bytes())
        checks = []
        REPORT.audit_ai_cost_reports(checks)
        original_check = next(
            check
            for check in checks
            if check["rule"] == "ai_cost_report_integrity"
            and check["path"] == str(rejected)
        )
        self.assertFalse(original_check["passed"])

    def test_ai_cost_remediation_preserves_breach_and_unblocks_unrelated_audit(self):
        observation = self.write_observation()
        value = REPORT.yaml.safe_load(observation.read_text(encoding="utf-8"))
        value["observation_id"] = "cost-observation-retry-breach"
        value["proxy_usage"]["unplanned_retries"] = 2
        observation.write_text(
            REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        breached, breached_code = REPORT.command_ai_cost(
            Namespace(observation=str(observation))
        )
        self.assertEqual(breached_code, 5)
        breach_path = Path(breached["data"]["artifact"])
        self.assertIn(
            "unplanned_retries_exceeded",
            breached["data"]["hard_limit_breaches"],
        )

        incident = self.root / "workspace" / "incidents" / "cost-breach.yaml"
        incident.parent.mkdir(parents=True)
        incident.write_text(
            "incident_schema_version: 1\nstatus: remediated\n",
            encoding="utf-8",
        )
        decision = self.root / "workspace" / "decisions" / "cost-remediation.md"
        decision.parent.mkdir(parents=True)
        decision.write_text(
            "---\n"
            "status: approved\n"
            "impact_scan_status: completed\n"
            "unresolved_items: 0\n"
            "---\n\n"
            "# 成本違規修復決策\n",
            encoding="utf-8",
        )
        fix = self.root / "tools" / "report" / "fix.txt"
        fix.parent.mkdir(parents=True)
        fix.write_text("重試與終態契約已修復\n", encoding="utf-8")
        verification = self.root / "workspace" / "runs" / "verification.yaml"
        verification.parent.mkdir(parents=True)
        verification.write_text("status: passed\n", encoding="utf-8")
        manifest = (
            self.root
            / "workspace"
            / "cost"
            / "remediations"
            / "cost-remediation.yaml"
        )
        manifest.parent.mkdir(parents=True)
        manifest.write_text(
            REPORT.yaml.safe_dump(
                {
                    "ai_cost_remediation_manifest_schema_version": 1,
                    "remediation_id": "retry-contract-remediation",
                    "created_at": "2026-07-30T10:00:00+08:00",
                    "breach_report": {
                        "path": str(breach_path.relative_to(self.root)),
                        "sha256": REPORT.digest(breach_path),
                    },
                    "incident": {
                        "path": str(incident.relative_to(self.root)),
                        "sha256": REPORT.digest(incident),
                    },
                    "decision": {
                        "path": str(decision.relative_to(self.root)),
                        "sha256": REPORT.digest(decision),
                    },
                    "root_causes": [
                        {
                            "id": "retry-contract-gap",
                            "status": "fixed",
                            "fix_evidence": [
                                {
                                    "type": "report_implementation",
                                    "path": str(fix.relative_to(self.root)),
                                    "sha256": REPORT.digest(fix),
                                }
                            ],
                        }
                    ],
                    "verification_evidence": [
                        {
                            "type": "remediation_verification",
                            "path": str(verification.relative_to(self.root)),
                            "sha256": REPORT.digest(verification),
                        }
                    ],
                    "controls": {
                        "original_breach_preserved": True,
                        "cost_policy_limits_changed": False,
                        "historical_breach_erased": False,
                        "future_unrelated_release_block_removed": True,
                    },
                    "authority_effect": "none",
                    "investment_decision": False,
                    "risk_approval": False,
                    "execution_authorization": False,
                    "paper_expansion_permitted": False,
                    "live_effect": "none",
                    "capital_effect": "none",
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        remediated, remediated_code = REPORT.command_ai_cost_remediate(
            Namespace(
                breach_report=str(breach_path),
                remediation=str(manifest),
            )
        )
        self.assertEqual(remediated_code, 0)
        self.assertTrue(remediated["data"]["original_breach_preserved"])
        replay, replay_code = REPORT.command_ai_cost_remediate(
            Namespace(
                breach_report=str(breach_path),
                remediation=str(manifest),
            )
        )
        self.assertEqual(replay_code, 0)
        self.assertTrue(replay["data"]["idempotent_replay"])

        fix.write_text("後續合法版本更新\n", encoding="utf-8")
        with self.assertRaises(REPORT.CliError):
            REPORT.validate_ai_cost_remediation(
                Path(remediated["data"]["artifact"])
            )

        checks = []
        REPORT.audit_ai_cost_reports(checks)
        self.assertTrue(all(item["passed"] for item in checks))
        original_check = next(
            item
            for item in checks
            if item["rule"] == "ai_cost_report_integrity"
            and item["path"] == str(breach_path)
        )
        self.assertEqual(
            original_check["classification"],
            "historical_remediated_cost_control_breach",
        )


class AutomationValidationReportTests(unittest.TestCase):
    """排程驗證必須使用不可變Ledger，而非只看Automation設定為ACTIVE。"""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.originals = {
            "ROOT": REPORT.ROOT,
            "AUTOMATION_CONTRACT_ROOT": REPORT.AUTOMATION_CONTRACT_ROOT,
            "AUTOMATION_RUN_LEDGER_ROOT": REPORT.AUTOMATION_RUN_LEDGER_ROOT,
            "AUTOMATION_READINESS_ROOT": REPORT.AUTOMATION_READINESS_ROOT,
            "AUTOMATION_CANARY_ROOT": REPORT.AUTOMATION_CANARY_ROOT,
            "AUTOMATION_WATCHDOG_ROOT": REPORT.AUTOMATION_WATCHDOG_ROOT,
            "AUTOMATION_CONTROL_PLANE_ROOT": REPORT.AUTOMATION_CONTROL_PLANE_ROOT,
            "AUTOMATION_CONFIG_ROOT": REPORT.AUTOMATION_CONFIG_ROOT,
            "OPERATIONAL_QA_PLAN_ROOT": REPORT.OPERATIONAL_QA_PLAN_ROOT,
            "OPERATIONAL_QA_DECISION_ROOT": REPORT.OPERATIONAL_QA_DECISION_ROOT,
            "now": REPORT.now,
        }
        REPORT.ROOT = self.root
        REPORT.AUTOMATION_CONTRACT_ROOT = self.root / "workspace" / "automation" / "contracts"
        REPORT.AUTOMATION_RUN_LEDGER_ROOT = self.root / "workspace" / "automation" / "run-ledger"
        REPORT.AUTOMATION_READINESS_ROOT = self.root / "workspace" / "automation" / "readiness"
        REPORT.AUTOMATION_CANARY_ROOT = self.root / "workspace" / "automation" / "canary"
        REPORT.AUTOMATION_WATCHDOG_ROOT = self.root / "workspace" / "automation" / "watchdog"
        REPORT.AUTOMATION_CONTROL_PLANE_ROOT = (
            self.root / "workspace" / "automation" / "control-plane"
        )
        REPORT.AUTOMATION_CONFIG_ROOT = self.root / ".codex" / "automations"
        REPORT.OPERATIONAL_QA_PLAN_ROOT = (
            self.root / "workspace" / "qa" / "test-plans"
        )
        REPORT.OPERATIONAL_QA_DECISION_ROOT = (
            self.root / "workspace" / "qa" / "decisions"
        )
        self.contract = REPORT.AUTOMATION_CONTRACT_ROOT / "contract.yaml"
        self.contract.parent.mkdir(parents=True, exist_ok=True)
        self.contract.write_text(
            REPORT.yaml.safe_dump(
                {
                    "automation_validation_contract_schema_version": 1,
                    "contract_id": "automation-test",
                    "version": "1.0.0",
                    "status": "active",
                    "timezone": "Asia/Taipei",
                    "canary_acceptance": {"minimum_complete_market_cycles": 3},
                    "schedules": [
                        {
                            "schedule_id": "day-pre-market",
                            "automation_id": "paper-pre",
                            "session": "day",
                            "scheduled_time": "08:15",
                            "cycle_day_offset": 0,
                            "start_deadline_seconds": 120,
                            "terminal_deadline_seconds": 900,
                            "allowed_outcomes": ["completed", "failed_closed"],
                            "new_risk_prerequisites": [],
                            "retry_policy": {
                                "enabled": True,
                                "retry_after_seconds": 60,
                                "retry_trigger_time": "08:16",
                                "max_attempts": 1,
                            },
                        },
                        {
                            "schedule_id": "night-entry",
                            "automation_id": "paper-night-entry",
                            "session": "night",
                            "scheduled_time": "15:00",
                            "cycle_day_offset": 0,
                            "start_deadline_seconds": 120,
                            "terminal_deadline_seconds": 900,
                            "allowed_outcomes": ["completed", "blocked_missing_dependency"],
                            "new_risk_prerequisites": ["night-pre"],
                        },
                        {
                            "schedule_id": "night-pre",
                            "automation_id": "paper-night-pre",
                            "session": "night",
                            "scheduled_time": "14:15",
                            "cycle_day_offset": 0,
                            "start_deadline_seconds": 120,
                            "terminal_deadline_seconds": 900,
                            "allowed_outcomes": ["completed", "failed_closed"],
                            "new_risk_prerequisites": [],
                        },
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.run_artifact = self.root / "workspace" / "runs" / "paper-run.yaml"
        self.run_artifact.parent.mkdir(parents=True, exist_ok=True)
        self.run_artifact.write_text("status: completed\n", encoding="utf-8")
        self.qa_decision = self.create_canary_entry_qa_decision()

    def create_canary_entry_qa_decision(self):
        qa_root = self.root / "qa-fixture"
        qa_root.mkdir(parents=True, exist_ok=True)
        automation_id = "automation-test-qa-runtime"
        binding_paths = {
            "contract": self.contract,
            "automation_definition": qa_root / "automation-definition.yaml",
            "context": qa_root / "context.yaml",
            "model_policy": qa_root / "model-policy.yaml",
            "cost_policy": qa_root / "cost-policy.yaml",
        }
        for name, path in binding_paths.items():
            if name != "contract":
                value = (
                    {"automation": {"id": automation_id}}
                    if name == "automation_definition"
                    else {"id": name}
                )
                path.write_text(
                    REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
        pre_trigger_observation = qa_root / "pre-trigger-observation.json"
        write_test_pretrigger_observation(
            root=self.root,
            path=pre_trigger_observation,
            automation_id=automation_id,
            definition_path=binding_paths["automation_definition"],
            prefix="automation-test",
        )
        binding_paths["automation_config_observation"] = pre_trigger_observation
        scope = qa_root / "scope.yaml"
        scope.write_text("scope_id: qa-test\n", encoding="utf-8")
        manifest = qa_root / "release.yaml"
        manifest.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "automation-test-release",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": name,
                            "path": path.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(path),
                        }
                        for name, path in binding_paths.items()
                        if name != "automation_config_observation"
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        layers = [
            "requirements_and_contract",
            "cli_and_database",
            "offline_replay",
            "formal_automation_runtime_smoke",
            "failure_injection_and_alerting",
            "accelerated_e2e",
            "real_market_canary",
        ]
        plan_source = qa_root / "qa-plan.yaml"
        plan_source.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_qa_test_plan_schema_version": 1,
                    "qa_plan_id": "automation-test-plan",
                    "created_at": "2026-07-28T00:00:00+08:00",
                    "owner": "Operational QA Agent",
                    "status": "frozen",
                    "independence": {
                        "release_builder": "release-builder",
                        "qa_owner": "independent-qa",
                        "same_actor": False,
                        "verified": True,
                    },
                    "release": {
                        "release_id": "automation-test-release",
                        "manifest": {
                            "path": manifest.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(manifest),
                        },
                    },
                    "scope": {
                        "path": scope.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(scope),
                    },
                    "required_sessions": ["day", "night", "cross_midnight"],
                    "bindings": {
                        name: {
                            "path": path.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(path),
                        }
                        for name, path in binding_paths.items()
                    },
                    "layers": {layer: "planned" for layer in layers},
                    "scenarios": [
                        {
                            "scenario_id": (
                                REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
                                if layer == "formal_automation_runtime_smoke"
                                else f"scenario-{layer}"
                            ),
                            "layer": layer,
                            "required": True,
                            "execution_environment": "formal-automation",
                            "sessions": ["day", "night", "cross_midnight"],
                            "preconditions": [],
                            "stimulus": "fixture",
                            "expected_result": "passed",
                            "prohibited_effects": [
                                "investment_decision",
                                "market",
                                "portfolio",
                                "risk",
                                "broker",
                                "simulation",
                                "live",
                            ],
                            "status": "planned",
                        }
                        for layer in layers
                    ],
                    "authority": {
                        "capital_changed": False,
                        "risk_limits_changed": False,
                        "broker_authority_changed": False,
                        "paper_scope_expanded": False,
                        "live_authority_changed": False,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        REPORT.now = lambda: "2026-07-28T00:05:00+08:00"
        plan_payload, plan_code = REPORT.command_operational_qa_plan(
            Namespace(plan=str(plan_source))
        )
        self.assertEqual(plan_code, 0)
        plan_artifact = Path(plan_payload["data"]["artifact"])
        self.qa_plan_source = plan_source
        self.qa_plan_artifact = plan_artifact
        evidence_root = qa_root / "evidence"
        evidence_root.mkdir()
        scenario_results = []
        for index, layer in enumerate(layers[:-1]):
            evidence_path = evidence_root / f"{index:02d}.json"
            evidence_references = []
            if layer == "formal_automation_runtime_smoke":
                evidence_references = write_test_runtime_post_pause_evidence(
                    root=self.root,
                    evidence_root=evidence_root,
                    plan_artifact=plan_artifact,
                    release_id="automation-test-release",
                    automation_id=automation_id,
                    prefix="automation-test",
                    runtime_at="2026-07-28T01:00:00+08:00",
                    paused_at="2026-07-28T01:05:00+08:00",
                )
            else:
                evidence_path.write_text(
                    json.dumps(
                        {
                            "created_at": "2026-07-28T01:00:00+08:00",
                            "status": "passed",
                        }
                    ),
                    encoding="utf-8",
                )
                evidence_references = [
                    {
                        "type": "operational_qa_test_evidence",
                        "path": evidence_path.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(evidence_path),
                    }
                ]
            scenario_results.append(
                {
                    "scenario_id": (
                        REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
                        if layer == "formal_automation_runtime_smoke"
                        else f"scenario-{layer}"
                    ),
                    "status": "passed",
                    "evidence": evidence_references,
                }
            )
        result_source = qa_root / "qa-result.yaml"
        result_source.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_qa_result_schema_version": 1,
                    "qa_result_id": "automation-test-canary-entry",
                    "created_at": "2026-07-28T01:30:00+08:00",
                    "target": "canary_entry",
                    "qa_owner": "independent-qa",
                    "plan": {
                        "path": plan_artifact.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(plan_artifact),
                    },
                    "release_id": "automation-test-release",
                    "scenario_results": scenario_results,
                    "exit_criteria": {
                        "all_required_scenarios_passed": True,
                        "formal_runtime_identity_verified": True,
                        "runtime_write_verified": True,
                        "retry_idempotency_verified": True,
                        "no_cycle_watchdog_verified": True,
                        "independent_alert_delivery_verified": True,
                        "day_night_cross_midnight_e2e_verified": True,
                        "post_runtime_paused_observation_verified": True,
                        "regression_passed": True,
                        "audit_passed": True,
                        "real_market_canary_verified": False,
                    },
                    "decision": {
                        "result": "passed",
                        "blocking_defects": [],
                        "can_enter_canary": True,
                        "can_be_operational_ready": False,
                    },
                    "authority": {
                        "capital_changed": False,
                        "risk_limits_changed": False,
                        "broker_authority_changed": False,
                        "paper_scope_expanded": False,
                        "live_authority_changed": False,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        decision_payload, decision_code = REPORT.command_operational_qa(
            Namespace(result=str(result_source))
        )
        self.assertEqual(decision_code, 0)
        self.qa_result_source = result_source
        self.qa_evidence_paths = sorted(evidence_root.glob("*.json"))
        REPORT.now = self.originals["now"]
        return Path(decision_payload["data"]["artifact"])

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(REPORT, name, value)
        self.temporary.cleanup()

    def set_now(self, value):
        REPORT.now = lambda: value

    def test_operational_qa_reference_uses_one_immutable_snapshot(self):
        target = self.root / "qa-fixture" / "snapshot-reference.yaml"
        target.write_text("value: original\n", encoding="utf-8")
        original_bytes = target.read_bytes()
        reference = {
            "path": target.relative_to(self.root).as_posix(),
            "sha256": REPORT.digest_bytes(original_bytes),
        }
        original_read_bytes = Path.read_bytes
        target_reads = 0

        def mutate_after_read(path):
            nonlocal target_reads
            encoded = original_read_bytes(path)
            if path.resolve() == target.resolve():
                target_reads += 1
                if target_reads == 1:
                    target.write_text("value: changed\n", encoding="utf-8")
            return encoded

        with patch.object(Path, "read_bytes", new=mutate_after_read):
            _, document, checksum = REPORT.operational_qa_reference(
                reference,
                "QA Snapshot Reference",
            )
        self.assertEqual(target_reads, 1)
        self.assertEqual(document, {"value": "original"})
        self.assertEqual(checksum, REPORT.digest_bytes(original_bytes))
        self.assertNotEqual(checksum, REPORT.digest(target))

    def test_operational_qa_plan_decision_and_result_use_single_snapshots(self):
        targets_and_validators = [
            (
                self.qa_plan_artifact,
                lambda: REPORT.validate_operational_qa_plan_artifact(
                    self.qa_plan_artifact
                ),
            ),
            (
                self.qa_decision,
                lambda: REPORT.validate_operational_qa_decision_artifact(
                    self.qa_decision
                ),
            ),
            (
                self.qa_result_source,
                lambda: REPORT.validate_operational_qa_decision_artifact(
                    self.qa_decision
                ),
            ),
        ]
        original_read_bytes = Path.read_bytes
        for target, validator in targets_and_validators:
            with self.subTest(target=target.name):
                original_bytes = original_read_bytes(target)
                target_reads = 0

                def mutate_after_read(path):
                    nonlocal target_reads
                    encoded = original_read_bytes(path)
                    if path.resolve() == target.resolve():
                        target_reads += 1
                        if target_reads == 1:
                            target.write_bytes(encoded + b"\nchanged-after-snapshot")
                    return encoded

                try:
                    with patch.object(Path, "read_bytes", new=mutate_after_read):
                        validator()
                    self.assertEqual(target_reads, 1)
                finally:
                    target.write_bytes(original_bytes)

    def test_operational_qa_requires_full_zero_transaction_prohibited_effects(self):
        plan = REPORT.load_yaml(self.qa_plan_source, "QA Plan")
        plan["scenarios"][0]["prohibited_effects"].remove("simulation")
        with self.assertRaises(REPORT.CliError) as incomplete:
            REPORT.validate_operational_qa_plan_source(plan)
        self.assertEqual(
            incomplete.exception.error_code,
            "operational_qa_scenario_invalid",
        )

    def test_operational_qa_rejects_self_claimed_post_runtime_paused_gate(self):
        result = REPORT.load_yaml(self.qa_result_source, "QA Result")
        formal = next(
            item
            for item in result["scenario_results"]
            if item["scenario_id"] == REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
        )
        paused_reference = next(
            item
            for item in formal["evidence"]
            if item["type"] == "automation_config_inspection"
        )
        paused_path = self.root / paused_reference["path"]
        paused = json.loads(paused_path.read_text(encoding="utf-8"))
        paused["configuration"]["status"] = "ACTIVE"
        paused_path.write_text(
            json.dumps(paused, ensure_ascii=False) + "\n",
            encoding="utf-8",
        )
        paused_reference["sha256"] = REPORT.digest(paused_path)
        result["qa_result_id"] = "self-claimed-post-runtime-pause"
        result["decision"] = {
            "result": "unknown",
            "blocking_defects": ["post_runtime_paused_observation_invalid"],
            "can_enter_canary": False,
            "can_be_operational_ready": False,
        }
        invalid_result = self.root / "qa-fixture" / "invalid-post-pause.yaml"
        invalid_result.write_text(
            REPORT.yaml.safe_dump(result, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

        with self.assertRaises(REPORT.CliError) as mismatch:
            REPORT.command_operational_qa(Namespace(result=str(invalid_result)))
        self.assertEqual(
            mismatch.exception.error_code,
            "operational_qa_post_runtime_pause_mismatch",
        )

    def test_operational_qa_rejects_post_pause_reusing_active_exact_hash(self):
        result = REPORT.load_yaml(self.qa_result_source, "QA Result")
        formal = next(
            item
            for item in result["scenario_results"]
            if item["scenario_id"] == REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
        )
        runtime_reference = next(
            item for item in formal["evidence"]
            if item["type"] == "ops_qa_runtime_smoke"
        )
        paused_reference = next(
            item for item in formal["evidence"]
            if item["type"] == "automation_config_inspection"
        )
        runtime = json.loads(
            (self.root / runtime_reference["path"]).read_text(encoding="utf-8")
        )
        paused_path = self.root / paused_reference["path"]
        paused = json.loads(paused_path.read_text(encoding="utf-8"))
        paused["configuration"]["sha256"] = runtime["runtime_identity"][
            "configuration_transition_lineage"
        ]["current_exact_sha256"]
        paused_path.write_text(json.dumps(paused) + "\n", encoding="utf-8")
        paused_reference["sha256"] = REPORT.digest(paused_path)
        result["qa_result_id"] = "post-pause-reused-active-exact-hash"
        result["decision"] = {
            "result": "unknown",
            "blocking_defects": ["post_pause_exact_hash_reused"],
            "can_enter_canary": False,
            "can_be_operational_ready": False,
        }
        invalid_result = self.root / "qa-fixture" / "reused-exact-hash.yaml"
        invalid_result.write_text(
            REPORT.yaml.safe_dump(result, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as mismatch:
            REPORT.command_operational_qa(Namespace(result=str(invalid_result)))
        self.assertEqual(
            mismatch.exception.error_code,
            "operational_qa_post_runtime_pause_mismatch",
        )

    def test_operational_qa_plan_accepts_schema2_only_with_semantic_gate(self):
        plan = REPORT.load_yaml(self.qa_plan_source, "QA Plan")
        manifest_path = REPORT.repository_path(
            plan["release"]["manifest"]["path"],
            "QA Release Manifest",
        )
        manifest = REPORT.load_yaml(manifest_path, "QA Release Manifest")
        manifest["operational_release_manifest_schema_version"] = 2
        manifest["semantic_cross_binding_validation"] = {
            "schema_version": 1,
            "required": True,
        }
        manifest_path.write_text(
            REPORT.yaml.safe_dump(
                manifest,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan["release"]["manifest"]["sha256"] = REPORT.digest(manifest_path)
        verified = REPORT.validate_operational_qa_plan_source(plan)
        self.assertEqual(verified["release_id"], "automation-test-release")

        valid_schema_2_manifest = json.loads(json.dumps(manifest))

        manifest.pop("semantic_cross_binding_validation")
        manifest_path.write_text(
            REPORT.yaml.safe_dump(
                manifest,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan["release"]["manifest"]["sha256"] = REPORT.digest(manifest_path)
        with self.assertRaises(REPORT.CliError) as missing_gate:
            REPORT.validate_operational_qa_plan_source(plan)
        self.assertEqual(
            missing_gate.exception.error_code,
            "operational_qa_release_mismatch",
        )

        invalid_cases = {
            "manifest-boolean": (True, {"schema_version": 1, "required": True}),
            "manifest-float": (2.0, {"schema_version": 1, "required": True}),
            "gate-boolean": (2, {"schema_version": True, "required": True}),
            "gate-float": (2, {"schema_version": 1.0, "required": True}),
        }
        for label, (manifest_schema, semantic_gate) in invalid_cases.items():
            with self.subTest(label=label):
                invalid_manifest = json.loads(
                    json.dumps(valid_schema_2_manifest)
                )
                invalid_manifest[
                    "operational_release_manifest_schema_version"
                ] = manifest_schema
                invalid_manifest[
                    "semantic_cross_binding_validation"
                ] = semantic_gate
                manifest_path.write_text(
                    REPORT.yaml.safe_dump(
                        invalid_manifest,
                        allow_unicode=True,
                        sort_keys=False,
                    ),
                    encoding="utf-8",
                )
                plan["release"]["manifest"]["sha256"] = REPORT.digest(
                    manifest_path
                )
                with self.assertRaises(REPORT.CliError) as type_confusion:
                    REPORT.validate_operational_qa_plan_source(plan)
                self.assertEqual(
                    type_confusion.exception.error_code,
                    "operational_qa_release_mismatch",
                )

    def test_operational_qa_config_observation_is_validated_plan_only(self):
        plan = REPORT.load_yaml(self.qa_plan_source, "QA Plan")
        manifest_path = REPORT.repository_path(
            plan["release"]["manifest"]["path"],
            "QA Release Manifest",
        )
        manifest = REPORT.load_yaml(manifest_path, "QA Release Manifest")
        definition_path = REPORT.repository_path(
            plan["bindings"]["automation_definition"]["path"],
            "Automation Definition",
        )
        definition_path.write_text(
            REPORT.yaml.safe_dump(
                {"automation": {"id": "qa-plan-only-automation"}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        definition_hash = REPORT.digest(definition_path)
        plan["bindings"]["automation_definition"]["sha256"] = definition_hash
        for binding in manifest["bindings"]:
            if binding["name"] == "automation_definition":
                binding["sha256"] = definition_hash
        manifest_path.write_text(
            REPORT.yaml.safe_dump(
                manifest,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan["release"]["manifest"]["sha256"] = REPORT.digest(manifest_path)
        observation_path = self.root / "qa-fixture" / "pre-trigger-observation.json"
        observation = write_test_pretrigger_observation(
            root=self.root,
            path=observation_path,
            automation_id="qa-plan-only-automation",
            definition_path=definition_path,
            prefix="plan-only",
        )
        plan["bindings"]["automation_config_observation"] = {
            "path": observation_path.relative_to(self.root).as_posix(),
            "sha256": REPORT.digest(observation_path),
        }
        verified = REPORT.validate_operational_qa_plan_source(plan)
        self.assertIn("automation_config_observation", verified["bindings"])
        self.assertFalse(
            any(
                binding.get("path")
                == observation_path.relative_to(self.root).as_posix()
                for binding in manifest["bindings"]
            )
        )

        observation["configuration"]["status"] = "ACTIVE"
        observation_path.write_text(
            json.dumps(observation, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        plan["bindings"]["automation_config_observation"]["sha256"] = (
            REPORT.digest(observation_path)
        )
        with self.assertRaises(REPORT.CliError) as invalid_observation:
            REPORT.validate_operational_qa_plan_source(plan)
        self.assertEqual(
            invalid_observation.exception.error_code,
            "operational_qa_config_observation_invalid",
        )

    def test_operational_qa_rejects_self_validation_cross_release_and_missing_evidence(self):
        self_validating = REPORT.yaml.safe_load(
            self.qa_plan_source.read_text(encoding="utf-8")
        )
        self_validating["qa_plan_id"] = "self-validating-plan"
        self_validating["independence"]["qa_owner"] = "release-builder"
        self_validating["independence"]["same_actor"] = True
        self_validating_source = self.root / "qa-fixture" / "self-plan.yaml"
        self_validating_source.write_text(
            REPORT.yaml.safe_dump(
                self_validating,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as self_validation:
            REPORT.command_operational_qa_plan(
                Namespace(plan=str(self_validating_source))
            )
        self.assertEqual(
            self_validation.exception.error_code,
            "operational_qa_independence_failed",
        )

        cross_release = REPORT.yaml.safe_load(
            self.qa_plan_source.read_text(encoding="utf-8")
        )
        cross_release["qa_plan_id"] = "cross-release-plan"
        cross_release["release"]["release_id"] = "different-release"
        cross_release_source = self.root / "qa-fixture" / "cross-release-plan.yaml"
        cross_release_source.write_text(
            REPORT.yaml.safe_dump(cross_release, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as mismatch:
            REPORT.command_operational_qa_plan(
                Namespace(plan=str(cross_release_source))
            )
        self.assertEqual(
            mismatch.exception.error_code,
            "operational_qa_release_mismatch",
        )

        unknown_result = REPORT.yaml.safe_load(
            self.qa_result_source.read_text(encoding="utf-8")
        )
        unknown_result["qa_result_id"] = "missing-evidence-result"
        unknown_result["scenario_results"][0]["status"] = "unknown"
        unknown_result["scenario_results"][0]["evidence"][0]["path"] = (
            "qa-fixture/evidence/missing.json"
        )
        unknown_result["decision"] = {
            "result": "unknown",
            "blocking_defects": ["required_evidence_missing"],
            "can_enter_canary": False,
            "can_be_operational_ready": False,
        }
        for key in unknown_result["exit_criteria"]:
            if key != "post_runtime_paused_observation_verified":
                unknown_result["exit_criteria"][key] = False
        unknown_source = self.root / "qa-fixture" / "unknown-result.yaml"
        unknown_source.write_text(
            REPORT.yaml.safe_dump(unknown_result, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        payload, code = REPORT.command_operational_qa(
            Namespace(result=str(unknown_source))
        )
        self.assertEqual(code, 5)
        self.assertEqual(payload["data"]["result"], "unknown")
        self.assertFalse(payload["data"]["can_enter_canary"])

    def test_operational_qa_audit_rejects_tampered_evidence(self):
        checks = []
        REPORT.audit_operational_qa(checks)
        self.assertTrue(checks)
        self.assertTrue(all(item["passed"] for item in checks))
        self.qa_evidence_paths[0].write_text(
            json.dumps(
                {
                    "created_at": "2026-07-28T01:00:00+08:00",
                    "status": "tampered",
                }
            ),
            encoding="utf-8",
        )
        checks = []
        REPORT.audit_operational_qa(checks)
        decision_checks = [
            item
            for item in checks
            if item["rule"] == "operational_qa_decision_integrity"
        ]
        self.assertTrue(decision_checks)
        self.assertTrue(any(not item["passed"] for item in decision_checks))

    def start(self, schedule_id, scheduled_at):
        return REPORT.command_automation_run(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id=schedule_id,
                scheduled_at=scheduled_at,
                phase="start",
                start_record=None,
                outcome=None,
                run_artifact=None,
                gate_record=None,
                new_risk_attempted=False,
            )
        )

    def terminal(self, schedule_id, start_record, outcome, *, gate_record=None, new_risk_attempted=False):
        return REPORT.command_automation_run(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id=schedule_id,
                scheduled_at=None,
                phase="terminal",
                start_record=start_record,
                outcome=outcome,
                run_artifact=str(self.run_artifact),
                gate_record=gate_record,
                new_risk_attempted=new_risk_attempted,
                control_plane_status=(
                    "verified_active" if new_risk_attempted else "not_applicable"
                ),
            )
        )

    def test_terminal_cli_does_not_require_redundant_scheduled_at(self):
        args = REPORT.parser().parse_args(
            [
                "automation-run",
                "--contract", str(self.contract),
                "--cycle", "2026-07-29",
                "--schedule-id", "day-pre-market",
                "--phase", "terminal",
                "--start-record", "workspace/automation/run-ledger/start.json",
                "--outcome", "completed",
                "--run-artifact", "workspace/runs/paper-run.yaml",
            ]
        )
        self.assertIsNone(args.scheduled_at)

    def test_start_requires_scheduled_at_at_command_boundary(self):
        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.command_automation_run(
                Namespace(
                    contract=str(self.contract),
                    cycle="2026-07-29",
                    schedule_id="day-pre-market",
                    scheduled_at=None,
                    phase="start",
                    start_record=None,
                    outcome=None,
                    run_artifact=None,
                    gate_record=None,
                    new_risk_attempted=False,
                    control_plane_status="not_applicable",
                )
            )
        self.assertEqual(raised.exception.error_code, "automation_scheduled_at_required")

    def test_contract_registry_binding_detects_schedule_drift(self):
        registry_path = self.root / "tools" / "REGISTRY.yaml"
        registry_path.parent.mkdir(parents=True, exist_ok=True)
        registry_path.write_text(
            REPORT.yaml.safe_dump(
                {"automations": {"paper-pre": {"id": "paper-pre", "schedule": "08:15"}}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        contract = REPORT.yaml.safe_load(self.contract.read_text(encoding="utf-8"))
        contract["schedules"] = [contract["schedules"][0]]
        contract["schedules"][0]["registry_key"] = "paper-pre"
        contract["schedules"][0]["registry_schedule_fragment"] = "08:15"
        self.contract.write_text(
            REPORT.yaml.safe_dump(contract, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        REPORT.load_automation_contract(str(self.contract))
        registry_path.write_text(
            REPORT.yaml.safe_dump(
                {"automations": {"paper-pre": {"id": "paper-pre", "schedule": "08:16"}}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.load_automation_contract(str(self.contract))
        self.assertEqual(
            raised.exception.error_code, "automation_contract_registry_drift"
        )
        _, _, historical_hash, historical_schedules = (
            REPORT.load_automation_contract(
                str(self.contract),
                verify_current_registry_binding=False,
            )
        )
        self.assertEqual(historical_hash, REPORT.digest(self.contract))
        self.assertIn("day-pre-market", historical_schedules)

    def test_timed_new_risk_flow_requires_gate_and_is_ready_only_after_terminal_hash(self):
        self.set_now("2026-07-29T08:15:30+08:00")
        started, start_code = self.start("day-pre-market", "2026-07-29T08:15:00+08:00")
        self.assertEqual(start_code, 0)
        self.set_now("2026-07-29T08:16:00+08:00")
        gated, gate_code = REPORT.command_automation_gate(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                start_record=started["data"]["artifact"],
                control_plane_status="verified_active",
                dependency_record=[],
                new_risk=True,
            )
        )
        self.assertEqual(gate_code, 0)
        self.assertTrue(gated["data"]["new_risk_permitted"])
        self.set_now("2026-07-29T08:20:00+08:00")
        terminal, terminal_code = self.terminal(
            "day-pre-market",
            started["data"]["artifact"],
            "completed",
            gate_record=gated["data"]["artifact"],
            new_risk_attempted=True,
        )
        self.assertEqual(terminal_code, 0)
        readiness, readiness_code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                label="日盤Canary",
                required=["day-pre-market"],
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(readiness_code, 0)
        self.assertEqual(readiness["data"]["decision"], "operational_ready")
        self.assertTrue(Path(terminal["data"]["artifact"]).is_file())
        canary, canary_code = REPORT.command_automation_canary(
            Namespace(
                contract=str(self.contract),
                label="日盤Canary",
                required=["day-pre-market"],
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(canary_code, 5)
        self.assertEqual(canary["data"]["decision"], "canary_pending")
        self.assertEqual(canary["data"]["trailing_complete_cycles"], 1)
        audit_checks = []
        REPORT.audit_automation_validation(audit_checks)
        self.assertTrue(audit_checks)
        self.assertTrue(all(item["passed"] for item in audit_checks))

    def test_flat_cycle_completes_without_risk_gate_or_broker_effect(self):
        self.set_now("2026-07-29T08:15:20+08:00")
        watched, watch_code = REPORT.command_automation_watchdog(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                scheduled_at="2026-07-29T08:15:00+08:00",
            )
        )
        self.assertEqual(watch_code, 0)
        self.assertEqual(watched["data"]["action"], "run_primary")
        started, start_code = self.start(
            "day-pre-market",
            "2026-07-29T08:15:00+08:00",
        )
        self.assertEqual(start_code, 0)
        self.set_now("2026-07-29T08:18:00+08:00")
        terminal, terminal_code = self.terminal(
            "day-pre-market",
            started["data"]["artifact"],
            "completed",
            new_risk_attempted=False,
        )
        self.assertEqual(terminal_code, 0)
        readiness, readiness_code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                label="Flat E2E",
                required=["day-pre-market"],
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(readiness_code, 0)
        self.assertEqual(readiness["data"]["decision"], "operational_ready")
        terminal_record = json.loads(
            Path(terminal["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertFalse(terminal_record["new_risk_attempted"])
        self.assertEqual(terminal_record["capital_effect"], "none")

    def test_watchdog_authorizes_only_one_retry_when_start_is_missing(self):
        self.set_now("2026-07-29T08:16:00+08:00")
        retried, retry_code = REPORT.command_automation_watchdog(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                scheduled_at="2026-07-29T08:15:00+08:00",
            )
        )
        self.assertEqual(retry_code, 0)
        self.assertEqual(retried["data"]["action"], "retry_authorized")
        self.assertTrue(retried["data"]["workflow_start_permitted"])
        replayed, replay_code = REPORT.command_automation_watchdog(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                scheduled_at="2026-07-29T08:15:00+08:00",
            )
        )
        self.assertEqual(replay_code, 5)
        self.assertEqual(replayed["data"]["action"], "retry_already_claimed")
        self.assertFalse(replayed["data"]["workflow_start_permitted"])

    def test_watchdog_never_duplicates_an_existing_start(self):
        self.set_now("2026-07-29T08:15:10+08:00")
        started, start_code = self.start(
            "day-pre-market",
            "2026-07-29T08:15:00+08:00",
        )
        self.assertEqual(start_code, 0)
        self.set_now("2026-07-29T08:16:00+08:00")
        watched, watch_code = REPORT.command_automation_watchdog(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                scheduled_at="2026-07-29T08:15:00+08:00",
            )
        )
        self.assertEqual(watch_code, 0)
        self.assertEqual(watched["data"]["action"], "skip_in_progress")
        self.assertFalse(watched["data"]["workflow_start_permitted"])
        self.assertTrue(Path(started["data"]["artifact"]).is_file())

    def test_watchdog_fails_closed_after_original_start_deadline(self):
        self.set_now("2026-07-29T08:17:01+08:00")
        watched, watch_code = REPORT.command_automation_watchdog(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                scheduled_at="2026-07-29T08:15:00+08:00",
            )
        )
        self.assertEqual(watch_code, 5)
        self.assertEqual(
            watched["data"]["action"],
            "fail_closed_start_deadline_missed",
        )
        self.assertFalse(watched["data"]["workflow_start_permitted"])

    def test_config_inspection_never_claims_runtime_verified(self):
        config_path = (
            REPORT.AUTOMATION_CONFIG_ROOT
            / "paper-pre"
            / "automation.toml"
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            "\n".join(
                [
                    'version = 1',
                    'id = "paper-pre"',
                    'kind = "cron"',
                    'name = "Paper Pre"',
                    'prompt = "只供測試"',
                    'status = "ACTIVE"',
                    'rrule = "FREQ=WEEKLY;BYHOUR=8;BYMINUTE=15"',
                    'model = "gpt-5.6-sol"',
                    'reasoning_effort = "high"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        definition_path = (
            self.root
            / "workspace"
            / "automation"
            / "definitions"
            / "paper-pre.yaml"
        )
        definition_path.parent.mkdir(parents=True, exist_ok=True)
        definition_path.write_text(
            REPORT.yaml.safe_dump(
                {"automation": {"id": "paper-pre"}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        registry = self.root / "tools" / "REGISTRY.yaml"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(
            REPORT.yaml.safe_dump(
                {
                    "automations": {
                        "paper_pre": {
                            "id": "paper-pre",
                            "status": "active",
                            "automation_config_sha256": REPORT.digest(config_path),
                            "versioned_definition": definition_path.relative_to(
                                self.root
                            ).as_posix(),
                            "versioned_definition_sha256": REPORT.digest(
                                definition_path
                            ),
                        }
                    }
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.set_now("2026-07-29T08:14:00+08:00")
        inspected, inspect_code = REPORT.command_automation_config_inspect(
            Namespace(
                automation_id="paper-pre",
                runtime_status="unknown_handler_unavailable",
            )
        )
        self.assertEqual(inspect_code, 0)
        self.assertTrue(inspected["data"]["configuration_verified"])
        self.assertFalse(inspected["data"]["runtime_verified"])
        artifact = json.loads(
            Path(inspected["data"]["artifact"]).read_text(encoding="utf-8")
        )
        self.assertNotIn("prompt", artifact["configuration"])
        self.assertIn("prompt_sha256", artifact["configuration"])
        self.assertEqual(
            artifact["automation_definition"],
            {
                "path": definition_path.relative_to(self.root).as_posix(),
                "sha256": REPORT.digest(definition_path),
            },
        )
        rejected_no_op, rejected_no_op_code = (
            REPORT.command_automation_config_inspect(
                Namespace(
                    automation_id="paper-pre",
                    runtime_status=(
                        "configuration_verified_state_transition_not_required"
                    ),
                )
            )
        )
        self.assertEqual(rejected_no_op_code, 5)
        self.assertFalse(rejected_no_op["data"]["configuration_verified"])
        self.assertIsNone(rejected_no_op["data"]["state_transition_required"])

        paused_content = config_path.read_text(encoding="utf-8").replace(
            'status = "ACTIVE"',
            'status = "PAUSED"',
        )
        config_path.write_text(paused_content, encoding="utf-8")
        registry.write_text(
            REPORT.yaml.safe_dump(
                {
                    "automations": {
                        "paper_pre": {
                            "id": "paper-pre",
                            "status": "paused_no_exposure",
                            "automation_config_sha256": REPORT.digest(config_path),
                            "versioned_definition": definition_path.relative_to(
                                self.root
                            ).as_posix(),
                            "versioned_definition_sha256": REPORT.digest(
                                definition_path
                            ),
                        }
                    }
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.set_now("2026-07-29T08:15:00+08:00")
        accepted_no_op, accepted_no_op_code = (
            REPORT.command_automation_config_inspect(
                Namespace(
                    automation_id="paper-pre",
                    runtime_status=(
                        "configuration_verified_state_transition_not_required"
                    ),
                )
            )
        )
        self.assertEqual(accepted_no_op_code, 0)
        self.assertTrue(accepted_no_op["data"]["configuration_verified"])
        self.assertFalse(accepted_no_op["data"]["runtime_verified"])
        self.assertFalse(accepted_no_op["data"]["state_transition_required"])

    def test_config_inspection_uses_explicit_release_snapshot_without_main_fallback(self):
        config_path = REPORT.AUTOMATION_CONFIG_ROOT / "paper-pre" / "automation.toml"
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            "\n".join(
                [
                    'version = 1',
                    'id = "paper-pre"',
                    'kind = "cron"',
                    'name = "Paper Pre"',
                    'prompt = "只供測試"',
                    'status = "PAUSED"',
                    'rrule = "FREQ=WEEKLY;BYHOUR=8;BYMINUTE=15"',
                    'model = "gpt-5.6-sol"',
                    'reasoning_effort = "high"',
                    'updated_at = "2026-08-03T09:00:00+08:00"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        definition_path = self.root / "workspace" / "automation" / "definitions" / "paper-pre.yaml"
        definition_path.parent.mkdir(parents=True, exist_ok=True)
        definition_path.write_text(
            REPORT.yaml.safe_dump(
                {"automation": {"id": "paper-pre"}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        main_registry = self.root / "tools" / "REGISTRY.yaml"
        main_registry.parent.mkdir(parents=True, exist_ok=True)
        main_registry.write_text(
            REPORT.yaml.safe_dump(
                {"automations": {"paper_pre": {"id": "paper-pre", "status": "active"}}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        snapshot_path = self.root / "workspace" / "automation" / "registries" / "release.yaml"
        snapshot_path.parent.mkdir(parents=True, exist_ok=True)
        snapshot_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "registry_snapshot_schema_version": 1,
                    "registry_snapshot_id": "release-1",
                    "automations": {
                        "paper_pre": {
                            "id": "paper-pre",
                            "status": "paused_no_exposure",
                            "automation_definition_sha256": REPORT.digest(definition_path),
                            "automation_config_sha256": REPORT.digest(config_path),
                            "versioned_definition": definition_path.relative_to(self.root).as_posix(),
                            "versioned_definition_sha256": REPORT.digest(definition_path),
                        }
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.set_now("2026-08-03T09:05:00+08:00")
        inspected, inspect_code = REPORT.command_automation_config_inspect(
            Namespace(
                automation_id="paper-pre",
                runtime_status="configuration_verified_state_transition_not_required",
                registry_snapshot=str(snapshot_path.relative_to(self.root)),
                release_id="release-1",
            )
        )
        self.assertEqual(inspect_code, 0)
        self.assertTrue(inspected["data"]["configuration_verified"])
        self.assertEqual(inspected["data"]["control_plane_source"]["kind"], "release_snapshot")
        self.assertEqual(inspected["data"]["control_plane_source"]["release_id"], "release-1")

    def test_config_inspection_rejects_registry_prompt_binding_drift(self):
        original_root = REPORT.ROOT
        original_config_root = REPORT.AUTOMATION_CONFIG_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            REPORT.ROOT = root
            REPORT.AUTOMATION_CONFIG_ROOT = root / ".codex" / "automations"
            config_path = REPORT.AUTOMATION_CONFIG_ROOT / "paper-pre" / "automation.toml"
            config_path.parent.mkdir(parents=True, exist_ok=True)
            config_path.write_text(
                "\n".join(
                    [
                        'version = 1',
                        'id = "paper-pre"',
                        'kind = "cron"',
                        'name = "Paper Pre"',
                        'prompt = "workspace/automation/prompts/rc23.md"',
                        'status = "PAUSED"',
                        'rrule = "FREQ=WEEKLY;BYHOUR=8;BYMINUTE=15"',
                        'model = "gpt-5.6-sol"',
                        'reasoning_effort = "high"',
                        'updated_at = "2026-08-03T09:00:00+08:00"',
                    ]
                )
                + "\n",
                encoding="utf-8",
            )
            prompt_root = root / "workspace" / "automation" / "prompts"
            prompt_root.mkdir(parents=True, exist_ok=True)
            rc23_prompt = prompt_root / "rc23.md"
            rc24_prompt = prompt_root / "rc24.md"
            rc23_prompt.write_text("RC23 prompt\n", encoding="utf-8")
            rc24_prompt.write_text("RC24 prompt\n", encoding="utf-8")
            definition_path = root / "workspace" / "automation" / "definitions" / "paper-pre.yaml"
            definition_path.parent.mkdir(parents=True, exist_ok=True)
            definition_path.write_text(
                REPORT.yaml.safe_dump({"automation": {"id": "paper-pre"}}, sort_keys=False),
                encoding="utf-8",
            )
            snapshot_path = root / "workspace" / "automation" / "registries" / "release.yaml"
            snapshot_path.parent.mkdir(parents=True, exist_ok=True)
            snapshot_path.write_text(
                REPORT.yaml.safe_dump(
                    {
                        "registry_snapshot_schema_version": 1,
                        "registry_snapshot_id": "release-1",
                        "automations": {
                            "paper_pre": {
                                "id": "paper-pre",
                                "status": "paused_no_exposure",
                                "automation_definition_sha256": REPORT.digest(definition_path),
                                "automation_config_sha256": REPORT.digest(config_path),
                                "versioned_definition": definition_path.relative_to(root).as_posix(),
                                "versioned_definition_sha256": REPORT.digest(definition_path),
                                "prompt": "workspace/automation/prompts/rc24.md",
                                "prompt_sha256": REPORT.digest(rc24_prompt),
                            }
                        },
                    },
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            inspected, inspect_code = REPORT.command_automation_config_inspect(
                Namespace(
                    automation_id="paper-pre",
                    runtime_status="unknown_handler_unavailable",
                    registry_snapshot=str(snapshot_path.relative_to(root)),
                    release_id="release-1",
                )
            )
            self.assertEqual(inspect_code, 5)
            self.assertFalse(inspected["data"]["configuration_verified"])
            artifact = json.loads(
                Path(inspected["data"]["artifact"]).read_text(encoding="utf-8")
            )
            checks = {item["rule"]: item for item in artifact["checks"]}
            self.assertFalse(checks["prompt_path_matches_registry"]["passed"])
            self.assertFalse(checks["prompt_sha256_matches_registry"]["passed"])
        REPORT.ROOT = original_root
        REPORT.AUTOMATION_CONFIG_ROOT = original_config_root

    def test_operational_qa_template_declares_formal_runtime_constraints(self):
        template_path = (
            Path(__file__).resolve().parents[3]
            / "workspace"
            / "templates"
            / "operational-qa-test-plan.yaml"
        )
        template = REPORT.yaml.safe_load(template_path.read_text(encoding="utf-8"))
        constraints = template.get("execution_constraints")
        self.assertIsInstance(constraints, dict)
        self.assertTrue(constraints["native_evidence_only"])
        self.assertEqual(constraints["shell_capture_as_release_evidence"], "forbidden")
        self.assertIn("formal_runtime_identity_receipt_required", constraints)
        self.assertIn("formal_runtime_trigger_window", constraints)

    def test_config_inspection_rejects_exact_config_drift_when_definition_matches(self):
        config_path = (
            REPORT.AUTOMATION_CONFIG_ROOT
            / "paper-pre"
            / "automation.toml"
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            "\n".join(
                [
                    'version = 1',
                    'id = "paper-pre"',
                    'kind = "cron"',
                    'name = "Paper Pre"',
                    'prompt = "只供測試"',
                    'status = "PAUSED"',
                    'rrule = "FREQ=WEEKLY;BYHOUR=8;BYMINUTE=15"',
                    'model = "gpt-5.6-sol"',
                    'reasoning_effort = "high"',
                    'updated_at = "2026-07-29T08:14:00+08:00"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        definition_path = (
            self.root
            / "workspace"
            / "automation"
            / "definitions"
            / "paper-pre.yaml"
        )
        definition_path.parent.mkdir(parents=True, exist_ok=True)
        definition_path.write_text(
            REPORT.yaml.safe_dump(
                {"automation": {"id": "paper-pre"}},
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        config = REPORT.tomllib.loads(config_path.read_text(encoding="utf-8"))
        definition_hash = REPORT.automation_definition_hash(config)
        exact_config_hash = REPORT.digest(config_path)
        registry = self.root / "tools" / "REGISTRY.yaml"
        registry.parent.mkdir(parents=True, exist_ok=True)
        registry.write_text(
            REPORT.yaml.safe_dump(
                {
                    "automations": {
                        "paper_pre": {
                            "id": "paper-pre",
                            "status": "paused_no_exposure",
                            "automation_definition_sha256": definition_hash,
                            "automation_config_sha256": exact_config_hash,
                            "versioned_definition": definition_path.relative_to(
                                self.root
                            ).as_posix(),
                            "versioned_definition_sha256": REPORT.digest(
                                definition_path
                            ),
                        }
                    }
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        config_path.write_text(
            config_path.read_text(encoding="utf-8").replace(
                'updated_at = "2026-07-29T08:14:00+08:00"',
                'updated_at = "2026-07-29T08:15:00+08:00"',
            ),
            encoding="utf-8",
        )

        self.set_now("2026-07-29T08:15:00+08:00")
        inspected, inspect_code = REPORT.command_automation_config_inspect(
            Namespace(
                automation_id="paper-pre",
                runtime_status="unknown_handler_unavailable",
            )
        )

        self.assertEqual(inspect_code, 5)
        self.assertFalse(inspected["data"]["configuration_verified"])
        artifact = json.loads(
            Path(inspected["data"]["artifact"]).read_text(encoding="utf-8")
        )
        checks = {item["rule"]: item for item in artifact["checks"]}
        self.assertTrue(checks["definition_sha256_matches_registry"]["passed"])
        self.assertEqual(
            checks["definition_sha256_matches_registry"]["actual"],
            definition_hash,
        )
        self.assertEqual(
            checks["definition_sha256_matches_registry"]["limit"],
            definition_hash,
        )
        self.assertFalse(
            checks["configuration_sha256_matches_registry"]["passed"]
        )
        self.assertEqual(
            checks["configuration_sha256_matches_registry"]["actual"],
            REPORT.digest(config_path),
        )
        self.assertEqual(
            checks["configuration_sha256_matches_registry"]["limit"],
            exact_config_hash,
        )

    def test_heartbeat_verification_requires_formal_zero_transaction_receipt(self):
        automation_id = "qa-heartbeat"
        config_path = (
            REPORT.AUTOMATION_CONFIG_ROOT / automation_id / "automation.toml"
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            "\n".join(
                [
                    'version = 1',
                    f'id = "{automation_id}"',
                    'kind = "heartbeat"',
                    'name = "QA Heartbeat"',
                    'prompt = "僅回報健康狀態"',
                    'status = "ACTIVE"',
                    'rrule = "FREQ=MINUTELY;INTERVAL=15"',
                    'target_thread_id = "thread-test-001"',
                    'model = "gpt-5.6-sol"',
                    'reasoning_effort = "low"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        config = REPORT.tomllib.loads(config_path.read_text(encoding="utf-8"))
        definition_hash = REPORT.automation_definition_hash(config)
        registry_path = self.root / "tools" / "REGISTRY.yaml"
        registry_path.parent.mkdir(parents=True, exist_ok=True)
        registry_path.write_text(
            REPORT.yaml.safe_dump(
                {
                    "automations": {
                        "qa_heartbeat": {
                            "id": automation_id,
                            "status": "active_heartbeat",
                            "automation_definition_sha256": definition_hash,
                            "automation_config_sha256": REPORT.digest(config_path),
                        }
                    }
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        contract_path = (
            REPORT.AUTOMATION_CONTRACT_ROOT
            / "heartbeat-report-verification-1.0.0.yaml"
        )
        contract = {
            "heartbeat_automation_verification_contract_schema_version": 1,
            "automation_id": automation_id,
            "automation_kind": "heartbeat",
            "automation_definition_sha256": definition_hash,
            "verification_scope": "heartbeat_observation_only",
            "maximum_receipt_age_seconds": 300,
            "zero_transaction_authority": {
                "investment_decision": False,
                "risk_access": False,
                "broker_access": False,
                "new_risk": False,
                "paper_new_risk_confirmation": False,
                "live_effect": "none",
            },
        }
        contract_path.write_text(
            REPORT.yaml.safe_dump(contract, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        receipt_path = (
            self.root
            / "workspace"
            / "automation"
            / "heartbeat-receipts"
            / "qa-heartbeat.json"
        )
        receipt_path.parent.mkdir(parents=True, exist_ok=True)
        receipt = {
            "heartbeat_runtime_receipt_schema_version": 1,
            "observed_at": "2026-07-29T08:15:00+08:00",
            "evidence_source": "formal_automation_control_plane",
            "formal_run_id": "formal-heartbeat-run-001",
            "automation_id": automation_id,
            "automation_definition_sha256": definition_hash,
            "heartbeat_contract_sha256": REPORT.digest(contract_path),
            "target_thread_id": "thread-test-001",
            "heartbeat_delivery_status": "completed",
            "investment_decision": False,
            "risk_access": False,
            "broker_access": False,
            "new_risk": False,
            "paper_new_risk_confirmation": False,
            "live_effect": "none",
        }
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        self.set_now("2026-07-29T08:15:30+08:00")
        inspected, inspected_code = REPORT.command_heartbeat_automation_inspect(
            Namespace(automation_id=automation_id)
        )
        self.assertEqual(inspected_code, 0)
        self.assertTrue(inspected["data"]["configuration_verified"])
        self.assertFalse(inspected["data"]["runtime_verified"])
        inspection_artifact = Path(inspected["data"]["artifact"]).read_text(
            encoding="utf-8"
        )
        self.assertNotIn("thread-test-001", inspection_artifact)
        self.assertNotIn('"prompt"', inspection_artifact)
        snapshot_targets = {config_path, contract_path, receipt_path}
        original_snapshots = {path: path.read_bytes() for path in snapshot_targets}
        snapshot_reads = {path: 0 for path in snapshot_targets}
        original_read_bytes = Path.read_bytes

        def mutate_governed_input_after_snapshot(path):
            encoded = original_read_bytes(path)
            resolved = path.resolve()
            for target in snapshot_targets:
                if resolved == target.resolve():
                    snapshot_reads[target] += 1
                    if snapshot_reads[target] == 1:
                        target.write_bytes(encoded + b"\ninvalid-after-snapshot")
                    break
            return encoded

        try:
            with patch.object(
                Path,
                "read_bytes",
                new=mutate_governed_input_after_snapshot,
            ):
                verified, verified_code = REPORT.command_heartbeat_automation_verify(
                    Namespace(
                        automation_id=automation_id,
                        contract=str(contract_path),
                        heartbeat_receipt=str(receipt_path),
                    )
                )
        finally:
            for target, encoded in original_snapshots.items():
                target.write_bytes(encoded)
        self.assertEqual(set(snapshot_reads.values()), {1})
        self.assertEqual(verified_code, 0)
        self.assertTrue(verified["data"]["verified"])
        self.assertTrue(verified["data"]["runtime_verified"])
        self.assertFalse(verified["data"]["new_risk_permitted"])
        artifact = Path(verified["data"]["artifact"]).read_text(encoding="utf-8")
        self.assertNotIn("thread-test-001", artifact)
        self.assertNotIn('"prompt"', artifact)

        receipt["new_risk"] = True
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as unsafe_receipt:
            REPORT.command_heartbeat_automation_verify(
                Namespace(
                    automation_id=automation_id,
                    contract=str(contract_path),
                    heartbeat_receipt=str(receipt_path),
                )
            )
        self.assertEqual(
            unsafe_receipt.exception.error_code,
            "heartbeat_automation_verification_failed",
        )

        receipt["new_risk"] = False
        receipt_path.write_text(
            json.dumps(receipt, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        config_path.write_text(
            config_path.read_text(encoding="utf-8")
            + 'updated_at = "2026-07-29T08:16:00+08:00"\n',
            encoding="utf-8",
        )
        drifted_inspection, drifted_inspection_code = (
            REPORT.command_heartbeat_automation_inspect(
                Namespace(automation_id=automation_id)
            )
        )
        self.assertEqual(drifted_inspection_code, 5)
        self.assertFalse(drifted_inspection["data"]["configuration_verified"])
        with self.assertRaises(REPORT.CliError) as drifted_verification:
            REPORT.command_heartbeat_automation_verify(
                Namespace(
                    automation_id=automation_id,
                    contract=str(contract_path),
                    heartbeat_receipt=str(receipt_path),
                )
            )
        self.assertEqual(
            drifted_verification.exception.error_code,
            "heartbeat_automation_verification_failed",
        )

    def test_heartbeat_inspect_rejects_non_heartbeat_kind(self):
        automation_id = "qa-not-heartbeat"
        config_path = (
            REPORT.AUTOMATION_CONFIG_ROOT / automation_id / "automation.toml"
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        config_path.write_text(
            "\n".join(
                [
                    "version = 1",
                    f'id = "{automation_id}"',
                    'kind = "cron"',
                    'status = "PAUSED"',
                    'target_thread_id = "thread-test-001"',
                ]
            )
            + "\n",
            encoding="utf-8",
        )

        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.command_heartbeat_automation_inspect(
                Namespace(automation_id=automation_id)
            )

        self.assertEqual(
            raised.exception.error_code,
            "heartbeat_automation_config_invalid",
        )

    def test_late_start_is_preserved_but_fails_readiness(self):
        self.set_now("2026-07-29T08:18:01+08:00")
        started, start_code = self.start("day-pre-market", "2026-07-29T08:15:00+08:00")
        self.assertEqual(start_code, 5)
        self.set_now("2026-07-29T08:20:00+08:00")
        terminal, terminal_code = self.terminal(
            "day-pre-market", started["data"]["artifact"], "failed_closed"
        )
        self.assertEqual(terminal_code, 5)
        readiness, readiness_code = REPORT.command_automation_readiness(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                label="日盤Canary",
                required=["day-pre-market"],
                qa_decision=str(self.qa_decision),
            )
        )
        self.assertEqual(readiness_code, 5)
        self.assertEqual(readiness["data"]["decision"], "operational_not_ready")
        self.assertFalse(terminal["data"]["complete"])

    def test_missing_pre_session_forces_new_risk_gate_to_fail_closed(self):
        self.set_now("2026-07-29T15:00:30+08:00")
        started, start_code = self.start("night-entry", "2026-07-29T15:00:00+08:00")
        self.assertEqual(start_code, 0)
        self.set_now("2026-07-29T15:01:00+08:00")
        gated, gate_code = REPORT.command_automation_gate(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="night-entry",
                start_record=started["data"]["artifact"],
                control_plane_status="verified_active",
                dependency_record=[],
                new_risk=True,
            )
        )
        self.assertEqual(gate_code, 5)
        self.assertFalse(gated["data"]["new_risk_permitted"])
        self.set_now("2026-07-29T15:02:00+08:00")
        terminal, terminal_code = self.terminal(
            "night-entry",
            started["data"]["artifact"],
            "blocked_missing_dependency",
            gate_record=gated["data"]["artifact"],
            new_risk_attempted=True,
        )
        self.assertEqual(terminal_code, 5)
        self.assertFalse(terminal["data"]["complete"])

    def test_control_plane_unknown_blocks_new_risk(self):
        self.set_now("2026-07-29T08:15:30+08:00")
        started, start_code = self.start(
            "day-pre-market",
            "2026-07-29T08:15:00+08:00",
        )
        self.assertEqual(start_code, 0)
        self.set_now("2026-07-29T08:16:00+08:00")
        gated, gate_code = REPORT.command_automation_gate(
            Namespace(
                contract=str(self.contract),
                cycle="2026-07-29",
                schedule_id="day-pre-market",
                start_record=started["data"]["artifact"],
                control_plane_status="unknown",
                dependency_record=[],
                new_risk=True,
            )
        )
        self.assertEqual(gate_code, 5)
        self.assertFalse(gated["data"]["new_risk_permitted"])
        control_check = next(
            item
            for item in gated["data"]["checks"]
            if item["rule"] == "control_plane_verified_active_for_new_risk"
        )
        self.assertFalse(control_check["passed"])
        self.assertEqual(control_check["actual"], "unknown")


class OperationalPreflightReportTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.original_root = REPORT.ROOT
        self.original_preflight_root = REPORT.OPERATIONAL_PREFLIGHT_ROOT
        self.original_preflight_supersession_root = (
            REPORT.OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT
        )
        self.original_qa_plan_root = REPORT.OPERATIONAL_QA_PLAN_ROOT
        self.original_qa_decision_root = REPORT.OPERATIONAL_QA_DECISION_ROOT
        self.original_now = REPORT.now
        REPORT.ROOT = self.root
        REPORT.OPERATIONAL_PREFLIGHT_ROOT = (
            self.root / "workspace" / "release-preflight" / "results"
        )
        REPORT.OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT = (
            self.root / "workspace" / "release-preflight" / "supersessions"
        )
        REPORT.OPERATIONAL_QA_PLAN_ROOT = (
            self.root / "workspace" / "qa" / "test-plans"
        )
        REPORT.OPERATIONAL_QA_DECISION_ROOT = (
            self.root / "workspace" / "qa" / "decisions"
        )
        REPORT.now = lambda: "2026-07-29T16:40:00+08:00"
        self.scope = self.root / "workspace" / "governance" / "scope.yaml"
        self.scope.parent.mkdir(parents=True)
        self.scope.write_text(
            REPORT.yaml.safe_dump(
                {
                    "architecture_scope_schema_version": 1,
                    "scope_id": "test-scope",
                    "version": "1.0.0",
                    "status": "active",
                    "confirmation_status": "confirmed",
                    "markets": ["TAIFEX"],
                    "products": ["TMF"],
                    "sessions": {"day": "required", "night": "required"},
                    "pending_human_decisions": [],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.decision = self.root / "workspace" / "decisions" / "release.md"
        self.decision.parent.mkdir(parents=True)
        self.decision.write_text("# Release Decision\n", encoding="utf-8")
        self.release_manifest = (
            self.root / "workspace" / "releases" / "release-test.yaml"
        )
        self.release_manifest.parent.mkdir(parents=True)
        self.release_manifest.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 2,
                    "release_id": "release-test",
                },
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        self.scenario_evidence = self.root / "workspace" / "runs" / "offline.yaml"
        self.scenario_evidence.parent.mkdir(parents=True)
        self.scenario_evidence.write_text(
            "status: offline_verified\n",
            encoding="utf-8",
        )
        (
            self.qa_entry_decision,
            self.qa_operational_ready_decision,
        ) = self.create_qa_decisions()

    def create_qa_decisions(self):
        fixture = self.root / "workspace" / "qa-fixture"
        fixture.mkdir(parents=True)
        automation_id = "preflight-qa-runtime"
        bindings = {
            "contract": fixture / "contract.yaml",
            "automation_definition": fixture / "automation-definition.yaml",
            "context": fixture / "context.yaml",
            "model_policy": fixture / "model-policy.yaml",
            "cost_policy": fixture / "cost-policy.yaml",
        }
        for name, path in bindings.items():
            value = (
                {"automation": {"id": automation_id}}
                if name == "automation_definition"
                else {"id": name}
            )
            path.write_text(
                REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
        pre_trigger_observation = fixture / "pre-trigger-observation.json"
        write_test_pretrigger_observation(
            root=self.root,
            path=pre_trigger_observation,
            automation_id=automation_id,
            definition_path=bindings["automation_definition"],
            prefix="preflight",
        )
        bindings["automation_config_observation"] = pre_trigger_observation
        manifest = fixture / "release.yaml"
        manifest.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_release_manifest_schema_version": 1,
                    "release_id": "release-test",
                    "version": "1.0.0-rc1",
                    "bindings": [
                        {
                            "name": name,
                            "path": path.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(path),
                        }
                        for name, path in bindings.items()
                        if name != "automation_config_observation"
                    ],
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        layers = [
            "requirements_and_contract",
            "cli_and_database",
            "offline_replay",
            "formal_automation_runtime_smoke",
            "failure_injection_and_alerting",
            "accelerated_e2e",
            "real_market_canary",
        ]
        plan = fixture / "plan.yaml"
        plan.write_text(
            REPORT.yaml.safe_dump(
                {
                    "operational_qa_test_plan_schema_version": 1,
                    "qa_plan_id": "preflight-qa-plan",
                    "created_at": "2026-07-29T16:00:00+08:00",
                    "owner": "Operational QA Agent",
                    "status": "frozen",
                    "independence": {
                        "release_builder": "preflight-builder",
                        "qa_owner": "preflight-independent-qa",
                        "same_actor": False,
                        "verified": True,
                    },
                    "release": {
                        "release_id": "release-test",
                        "manifest": {
                            "path": manifest.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(manifest),
                        },
                    },
                    "scope": {
                        "path": self.scope.relative_to(self.root).as_posix(),
                        "sha256": REPORT.digest(self.scope),
                    },
                    "required_sessions": ["day", "night", "cross_midnight"],
                    "bindings": {
                        name: {
                            "path": path.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(path),
                        }
                        for name, path in bindings.items()
                    },
                    "layers": {layer: "planned" for layer in layers},
                    "scenarios": [
                        {
                            "scenario_id": (
                                REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
                                if layer == "formal_automation_runtime_smoke"
                                else f"scenario-{layer}"
                            ),
                            "layer": layer,
                            "required": True,
                            "execution_environment": "formal-automation",
                            "sessions": ["day", "night", "cross_midnight"],
                            "preconditions": [],
                            "stimulus": "preflight",
                            "expected_result": "passed",
                            "prohibited_effects": [
                                "investment_decision",
                                "market",
                                "portfolio",
                                "risk",
                                "broker",
                                "simulation",
                                "live",
                            ],
                            "status": "planned",
                        }
                        for layer in layers
                    ],
                    "authority": {
                        "capital_changed": False,
                        "risk_limits_changed": False,
                        "broker_authority_changed": False,
                        "paper_scope_expanded": False,
                        "live_authority_changed": False,
                    },
                },
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan_payload, plan_code = REPORT.command_operational_qa_plan(
            Namespace(plan=str(plan))
        )
        self.assertEqual(plan_code, 0)
        plan_artifact = Path(plan_payload["data"]["artifact"])
        evidence_dir = fixture / "evidence"
        evidence_dir.mkdir()

        def create_result(target):
            scenario_results = []
            target_layers = (
                layers[:-1] if target == "canary_entry" else layers
            )
            for index, layer in enumerate(target_layers):
                evidence = evidence_dir / f"{target}-{index:02d}.json"
                payload = {
                    "created_at": "2026-07-29T16:45:00+08:00",
                    "status": "passed",
                }
                evidence_type = "operational_qa_test_evidence"
                evidence_references = None
                if layer == "formal_automation_runtime_smoke":
                    evidence_references = write_test_runtime_post_pause_evidence(
                        root=self.root,
                        evidence_root=evidence_dir,
                        plan_artifact=plan_artifact,
                        release_id="release-test",
                        automation_id=automation_id,
                        prefix=f"preflight-{target}",
                        runtime_at=(
                            "2026-07-29T16:42:00+08:00"
                            if target == "canary_entry"
                            else "2026-07-29T17:00:00+08:00"
                        ),
                        paused_at=(
                            "2026-07-29T16:43:00+08:00"
                            if target == "canary_entry"
                            else "2026-07-29T17:05:00+08:00"
                        ),
                    )
                elif layer == "real_market_canary":
                    payload.update(
                        {
                            "automation_canary_schema_version": 2,
                            "release_id": "release-test",
                            "decision": "canary_passed",
                            "operational_qa_decision": {
                                "path": entry_decision.relative_to(
                                    self.root
                                ).as_posix(),
                                "sha256": REPORT.digest(entry_decision),
                            },
                        }
                    )
                    evidence_type = "automation_canary"
                if evidence_references is None:
                    evidence.write_text(json.dumps(payload), encoding="utf-8")
                    evidence_references = [
                        {
                            "type": evidence_type,
                            "path": evidence.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(evidence),
                        }
                    ]
                scenario_results.append(
                    {
                        "scenario_id": (
                            REPORT.AUTOMATION_RUNTIME_SCENARIO_ID
                            if layer == "formal_automation_runtime_smoke"
                            else f"scenario-{layer}"
                        ),
                        "status": "passed",
                        "evidence": evidence_references,
                    }
                )
            result = fixture / f"result-{target}.yaml"
            result.write_text(
                REPORT.yaml.safe_dump(
                    {
                        "operational_qa_result_schema_version": 1,
                        "qa_result_id": f"preflight-{target}",
                        "created_at": (
                            "2026-07-29T16:50:00+08:00"
                            if target == "canary_entry"
                            else "2026-07-29T17:10:00+08:00"
                        ),
                        "target": target,
                        "qa_owner": "preflight-independent-qa",
                        "plan": {
                            "path": plan_artifact.relative_to(self.root).as_posix(),
                            "sha256": REPORT.digest(plan_artifact),
                        },
                        "release_id": "release-test",
                        "scenario_results": scenario_results,
                        "exit_criteria": {
                            "all_required_scenarios_passed": True,
                            "formal_runtime_identity_verified": True,
                            "runtime_write_verified": True,
                            "retry_idempotency_verified": True,
                            "no_cycle_watchdog_verified": True,
                            "independent_alert_delivery_verified": True,
                            "day_night_cross_midnight_e2e_verified": True,
                            "post_runtime_paused_observation_verified": True,
                            "regression_passed": True,
                            "audit_passed": True,
                            "real_market_canary_verified": (
                                target == "operational_ready"
                            ),
                        },
                        "decision": {
                            "result": "passed",
                            "blocking_defects": [],
                            "can_enter_canary": True,
                            "can_be_operational_ready": (
                                target == "operational_ready"
                            ),
                        },
                        "authority": {
                            "capital_changed": False,
                            "risk_limits_changed": False,
                            "broker_authority_changed": False,
                            "paper_scope_expanded": False,
                            "live_authority_changed": False,
                        },
                    },
                    allow_unicode=True,
                    sort_keys=False,
                ),
                encoding="utf-8",
            )
            decision_payload, decision_code = REPORT.command_operational_qa(
                Namespace(result=str(result))
            )
            self.assertEqual(decision_code, 0)
            return Path(decision_payload["data"]["artifact"])

        entry_decision = create_result("canary_entry")
        return entry_decision, create_result("operational_ready")

    def tearDown(self):
        REPORT.ROOT = self.original_root
        REPORT.OPERATIONAL_PREFLIGHT_ROOT = self.original_preflight_root
        REPORT.OPERATIONAL_PREFLIGHT_SUPERSESSION_ROOT = (
            self.original_preflight_supersession_root
        )
        REPORT.OPERATIONAL_QA_PLAN_ROOT = self.original_qa_plan_root
        REPORT.OPERATIONAL_QA_DECISION_ROOT = self.original_qa_decision_root
        REPORT.now = self.original_now
        self.temporary.cleanup()

    def write_manifest(
        self,
        *,
        handler_status="unknown_handler_unavailable",
        readiness=None,
        omit_scenario=None,
        dedicated_runtime_traces=False,
        share_first_trace=False,
    ):
        scenarios = []
        first_trace = None
        for scenario_id in sorted(REPORT.REQUIRED_OFFLINE_SCENARIOS):
            if scenario_id == omit_scenario:
                continue
            evidence_path = self.scenario_evidence
            if dedicated_runtime_traces:
                evidence_path = (
                    self.root
                    / "workspace"
                    / "runs"
                    / f"{scenario_id}.json"
                )
                evidence_path.write_text(
                    json.dumps(
                        {
                            "runtime_replay_trace_schema_version": 1,
                            "scenario_id": scenario_id,
                            "decision": "passed",
                        }
                    ),
                    encoding="utf-8",
                )
                if first_trace is None:
                    first_trace = evidence_path
                elif share_first_trace and len(scenarios) == 1:
                    evidence_path = first_trace
            scenarios.append(
                {
                    "scenario_id": scenario_id,
                    "status": "passed",
                    "evidence": {
                        "path": str(evidence_path.relative_to(self.root)),
                        "sha256": REPORT.digest(evidence_path),
                    },
                }
            )
        manifest_payload = {
            "operational_preflight_schema_version": 1,
            "preflight_id": "preflight-test",
            "created_at": "2026-07-29T16:39:00+08:00",
            "release_id": "release-test",
            "scope": {
                "path": str(self.scope.relative_to(self.root)),
                "sha256": REPORT.digest(self.scope),
            },
            "decision": {
                "path": str(self.decision.relative_to(self.root)),
                "sha256": REPORT.digest(self.decision),
            },
            "release_manifest": {
                "path": str(self.release_manifest.relative_to(self.root)),
                "sha256": REPORT.digest(self.release_manifest),
            },
            "offline_scenarios": scenarios,
            "runtime": {
                "handler_status": handler_status,
                "required_complete_cycles": 3,
                "readiness_evidence": readiness or [],
                "operational_qa_decision": {
                    "path": REPORT.relative_repository_path(
                        self.qa_operational_ready_decision
                    ),
                    "sha256": REPORT.digest(self.qa_operational_ready_decision),
                },
            },
            "credentials": {"rotation_status": "unknown"},
            "authority": {
                "capital_changed": False,
                "risk_limits_changed": False,
                "broker_authority_changed": False,
                "live_authority_changed": False,
            },
        }
        if dedicated_runtime_traces:
            manifest_payload["scenario_evidence_mode"] = "dedicated_runtime_trace"
        manifest = self.root / "workspace" / "release-preflight" / "manifest.yaml"
        manifest.parent.mkdir(parents=True, exist_ok=True)
        manifest.write_text(
            REPORT.yaml.safe_dump(
                manifest_payload,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        return manifest

    def readiness_references(self):
        references = []
        for day in (27, 28, 29):
            path = (
                self.root
                / "workspace"
                / "automation"
                / "readiness"
                / f"2026-07-{day}.json"
            )
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(
                json.dumps(
                    {
                        "automation_readiness_schema_version": 3,
                        "decision": "operational_ready",
                        "cycle": f"2026-07-{day}",
                        "release_id": "release-test",
                        "operational_qa_decision": {
                            "path": REPORT.relative_repository_path(
                                self.qa_entry_decision
                            ),
                            "sha256": REPORT.digest(self.qa_entry_decision),
                        },
                        "evidence": [
                            {
                                "type": "operational_qa_canary_entry_decision",
                                "path": REPORT.relative_repository_path(
                                    self.qa_entry_decision
                                ),
                                "sha256": REPORT.digest(self.qa_entry_decision),
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            references.append(
                {
                    "path": str(path.relative_to(self.root)),
                    "sha256": REPORT.digest(path),
                }
            )
        return references

    def test_offline_release_is_distinct_from_runtime_readiness(self):
        manifest = self.write_manifest()
        offline, offline_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        runtime, runtime_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="paper_runtime")
        )
        self.assertEqual(offline_code, 0)
        self.assertEqual(offline["data"]["decision"], "offline_release_ready")
        self.assertFalse(offline["data"]["runtime_verified"])
        self.assertEqual(runtime_code, 5)
        self.assertEqual(runtime["data"]["decision"], "runtime_canary_pending")
        self.assertFalse(runtime["data"]["new_risk_permitted"])
        replay, replay_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        self.assertEqual(replay_code, 0)
        self.assertEqual(replay["data"]["artifact"], offline["data"]["artifact"])
        self.assertEqual(replay["data"]["sha256"], offline["data"]["sha256"])
        self.assertNotEqual(
            replay["data"]["execution_receipt"]["path"],
            offline["data"]["execution_receipt"]["path"],
        )
        first_receipt = REPORT.load_json(
            Path(offline["data"]["execution_receipt"]["path"]),
            "首次Preflight執行回執",
        )
        replay_receipt = REPORT.load_json(
            Path(replay["data"]["execution_receipt"]["path"]),
            "重跑Preflight執行回執",
        )
        self.assertEqual(
            first_receipt["operational_preflight_execution_receipt_schema_version"],
            1,
        )
        self.assertEqual(first_receipt["result"], replay_receipt["result"])
        self.assertEqual(first_receipt["created_at"], "2026-07-29T16:40:00+08:00")
        checks = []
        REPORT.audit_operational_preflight(checks)
        self.assertTrue(checks)
        self.assertTrue(all(item["passed"] for item in checks))

    def test_confirmed_pending_scope_allows_offline_preflight_only(self):
        scope = REPORT.yaml.safe_load(self.scope.read_text(encoding="utf-8"))
        scope["status"] = "approved_pending_operational_release"
        self.scope.write_text(
            REPORT.yaml.safe_dump(scope, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        manifest = self.write_manifest()

        offline, offline_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        runtime, runtime_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="paper_runtime")
        )

        self.assertEqual(offline_code, 0)
        self.assertEqual(offline["data"]["decision"], "offline_release_ready")
        self.assertEqual(runtime_code, 5)
        runtime_scope = next(
            item
            for item in runtime["data"]["checks"]
            if item["rule"] == "architecture_scope_confirmed"
        )
        self.assertFalse(runtime_scope["passed"])

    def test_offline_preflight_uses_one_snapshot_per_governed_input(self):
        manifest = self.write_manifest(dedicated_runtime_traces=True)
        manifest_document = REPORT.yaml.safe_load(
            manifest.read_text(encoding="utf-8")
        )
        manifest_document["decision"] = {
            "path": self.scope.relative_to(self.root).as_posix(),
            "sha256": REPORT.digest(self.scope),
        }
        manifest.write_text(
            REPORT.yaml.safe_dump(
                manifest_document,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        trace_paths = {
            (self.root / item["evidence"]["path"]).resolve()
            for item in manifest_document["offline_scenarios"]
        }
        self.assertEqual(len(trace_paths), 26)
        tracked_paths = {
            manifest.resolve(),
            self.scope.resolve(),
            *trace_paths,
        }
        original_read_bytes = Path.read_bytes
        original_snapshots = {
            path: original_read_bytes(path) for path in tracked_paths
        }
        original_hashes = {
            path: REPORT.digest_bytes(encoded)
            for path, encoded in original_snapshots.items()
        }
        replacements = {
            manifest.resolve(): b"operational_preflight_schema_version: 999\n",
            self.scope.resolve(): b"status: inactive\n",
            **{
                path: json.dumps(
                    {
                        "runtime_replay_trace_schema_version": 1,
                        "scenario_id": "replacement",
                        "decision": "failed",
                    }
                ).encode("utf-8")
                for path in trace_paths
            },
        }
        byte_reads = {path: 0 for path in tracked_paths}
        text_reads = {path: 0 for path in tracked_paths}
        original_read_text = Path.read_text

        def replace_after_first_snapshot(path):
            encoded = original_read_bytes(path)
            resolved = path.resolve()
            if resolved in byte_reads:
                byte_reads[resolved] += 1
                if byte_reads[resolved] == 1:
                    path.write_bytes(replacements[resolved])
            return encoded

        def replace_after_legacy_text_parse(path, *args, **kwargs):
            text = original_read_text(path, *args, **kwargs)
            resolved = path.resolve()
            if resolved in text_reads:
                text_reads[resolved] += 1
                if byte_reads[resolved] + text_reads[resolved] == 1:
                    path.write_bytes(replacements[resolved])
            return text

        with patch.object(
            Path,
            "read_bytes",
            new=replace_after_first_snapshot,
        ), patch.object(
            Path,
            "read_text",
            new=replace_after_legacy_text_parse,
        ):
            result, code = REPORT.command_operational_preflight(
                Namespace(manifest=str(manifest), target="offline_release")
            )

        self.assertEqual(code, 0)
        self.assertEqual(result["data"]["decision"], "offline_release_ready")
        self.assertEqual(set(byte_reads.values()), {1})
        self.assertEqual(set(text_reads.values()), {0})
        result_artifact = REPORT.load_json(
            Path(result["data"]["artifact"]),
            "Operational Preflight Result",
        )
        self.assertEqual(
            result_artifact["manifest"]["sha256"],
            original_hashes[manifest.resolve()],
        )
        self.assertEqual(
            result_artifact["scope"]["sha256"],
            original_hashes[self.scope.resolve()],
        )
        self.assertEqual(
            result_artifact["release_decision"]["sha256"],
            original_hashes[self.scope.resolve()],
        )
        scenario_hashes = {
            item["sha256"]
            for item in result_artifact["evidence"]
            if item.get("type") == "operational_preflight_scenario"
        }
        self.assertEqual(
            scenario_hashes,
            {original_hashes[path] for path in trace_paths},
        )

    def test_paper_runtime_readiness_uses_one_snapshot_per_evidence(self):
        readiness = self.readiness_references()
        manifest = self.write_manifest(
            handler_status="verified_active",
            readiness=readiness,
        )
        readiness_paths = {
            (self.root / reference["path"]).resolve()
            for reference in readiness
        }
        original_read_bytes = Path.read_bytes
        original_snapshots = {
            path: original_read_bytes(path) for path in readiness_paths
        }
        original_hashes = {
            path: REPORT.digest_bytes(encoded)
            for path, encoded in original_snapshots.items()
        }
        byte_reads = {path: 0 for path in readiness_paths}
        text_reads = {path: 0 for path in readiness_paths}
        original_read_text = Path.read_text

        def replace_after_first_snapshot(path):
            encoded = original_read_bytes(path)
            resolved = path.resolve()
            if resolved in byte_reads:
                byte_reads[resolved] += 1
                if byte_reads[resolved] == 1:
                    path.write_bytes(b'{"replacement":true}')
            return encoded

        def replace_after_legacy_text_parse(path, *args, **kwargs):
            text = original_read_text(path, *args, **kwargs)
            resolved = path.resolve()
            if resolved in text_reads:
                text_reads[resolved] += 1
                if byte_reads[resolved] + text_reads[resolved] == 1:
                    path.write_bytes(b'{"replacement":true}')
            return text

        with patch.object(
            Path,
            "read_bytes",
            new=replace_after_first_snapshot,
        ), patch.object(
            Path,
            "read_text",
            new=replace_after_legacy_text_parse,
        ):
            result, code = REPORT.command_operational_preflight(
                Namespace(manifest=str(manifest), target="paper_runtime")
            )

        self.assertEqual(code, 0)
        self.assertEqual(result["data"]["decision"], "operational_ready")
        self.assertEqual(set(byte_reads.values()), {1})
        self.assertEqual(set(text_reads.values()), {0})
        result_artifact = REPORT.load_json(
            Path(result["data"]["artifact"]),
            "Operational Preflight Result",
        )
        readiness_hashes = {
            item["sha256"]
            for item in result_artifact["evidence"]
            if item.get("type") == "automation_readiness"
        }
        self.assertEqual(
            readiness_hashes,
            {original_hashes[path] for path in readiness_paths},
        )

    def test_three_verified_runtime_cycles_are_required(self):
        manifest = self.write_manifest(
            handler_status="verified_active",
            readiness=self.readiness_references(),
        )
        result, code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="paper_runtime")
        )
        self.assertEqual(code, 0)
        self.assertEqual(result["data"]["decision"], "operational_ready")
        self.assertTrue(result["data"]["runtime_verified"])
        self.assertFalse(result["data"]["new_risk_permitted"])

    def test_runtime_readiness_without_operational_ready_qa_is_rejected(self):
        manifest = self.write_manifest(
            handler_status="verified_active",
            readiness=self.readiness_references(),
        )
        payload = REPORT.yaml.safe_load(manifest.read_text(encoding="utf-8"))
        payload["runtime"].pop("operational_qa_decision")
        manifest.write_text(
            REPORT.yaml.safe_dump(
                payload,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        result, code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="paper_runtime")
        )
        self.assertEqual(code, 5)
        self.assertEqual(result["data"]["decision"], "runtime_canary_pending")
        qa_check = next(
            item
            for item in result["data"]["checks"]
            if item["rule"] == "operational_ready_qa_decision"
        )
        self.assertFalse(qa_check["passed"])

    def test_missing_required_scenario_blocks_offline_release(self):
        manifest = self.write_manifest(omit_scenario="night_cash")
        result, code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        self.assertEqual(code, 5)
        self.assertEqual(result["data"]["decision"], "offline_release_blocked")
        scenario_check = next(
            item
            for item in result["data"]["checks"]
            if item["rule"] == "required_offline_scenarios_exact_and_passed"
        )
        self.assertEqual(scenario_check["actual"]["missing"], ["night_cash"])

    def test_dedicated_runtime_traces_reject_shared_evidence(self):
        manifest = self.write_manifest(
            dedicated_runtime_traces=True,
            share_first_trace=True,
        )
        result, code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        self.assertEqual(code, 5)
        self.assertEqual(result["data"]["decision"], "offline_release_blocked")
        scenario_check = next(
            item
            for item in result["data"]["checks"]
            if item["rule"] == "required_offline_scenarios_exact_and_passed"
        )
        self.assertTrue(scenario_check["actual"]["shared_evidence"])

    def create_finalized_evidence_correction_pair(self):
        manifest = self.write_manifest()
        original, original_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        self.assertEqual(original_code, 0)
        self.scenario_evidence.write_text(
            "status: offline_verified\nfinalized: true\n",
            encoding="utf-8",
        )
        manifest = self.write_manifest()
        corrected, corrected_code = REPORT.command_operational_preflight(
            Namespace(manifest=str(manifest), target="offline_release")
        )
        self.assertEqual(corrected_code, 0)
        self.assertNotEqual(
            original["data"]["artifact"],
            corrected["data"]["artifact"],
        )
        return Path(original["data"]["artifact"]), Path(corrected["data"]["artifact"])

    def test_finalized_evidence_supersession_preserves_history_and_unblocks_audit(self):
        original_path, corrected_path = (
            self.create_finalized_evidence_correction_pair()
        )
        before = []
        REPORT.audit_operational_preflight(before)
        original_before = next(
            item
            for item in before
            if item["rule"] == "operational_preflight_result_integrity"
            and Path(item["path"]) == original_path
        )
        self.assertFalse(original_before["passed"])

        result, code = REPORT.command_operational_preflight_supersede(
            Namespace(
                superseded_result=str(original_path),
                corrected_result=str(corrected_path),
            )
        )
        self.assertEqual(code, 0)
        self.assertFalse(result["data"]["idempotent_replay"])
        replay, replay_code = REPORT.command_operational_preflight_supersede(
            Namespace(
                superseded_result=str(original_path),
                corrected_result=str(corrected_path),
            )
        )
        self.assertEqual(replay_code, 0)
        self.assertTrue(replay["data"]["idempotent_replay"])
        self.assertEqual(result["data"]["sha256"], replay["data"]["sha256"])

        checks = []
        REPORT.audit_operational_preflight(checks)
        self.assertTrue(checks)
        self.assertTrue(all(item["passed"] for item in checks))
        original_after = next(
            item
            for item in checks
            if item["rule"] == "operational_preflight_result_integrity"
            and Path(item["path"]) == original_path
        )
        self.assertEqual(
            original_after["classification"],
            "superseded_operational_preflight_result",
        )
        generic_checks = []
        REPORT.audit_evidence_hashes(generic_checks)
        self.assertTrue(all(item["passed"] for item in generic_checks))

    def test_supersession_rejects_any_non_hash_result_change(self):
        original_path, corrected_path = (
            self.create_finalized_evidence_correction_pair()
        )
        corrected = json.loads(corrected_path.read_text(encoding="utf-8"))
        corrected["new_risk_permitted"] = True
        corrected_path.write_text(
            json.dumps(corrected, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as raised:
            REPORT.command_operational_preflight_supersede(
                Namespace(
                    superseded_result=str(original_path),
                    corrected_result=str(corrected_path),
                )
            )
        self.assertEqual(
            raised.exception.error_code,
            "operational_preflight_corrected_result_invalid",
        )

    def test_tampered_supersession_remains_blocking(self):
        original_path, corrected_path = (
            self.create_finalized_evidence_correction_pair()
        )
        result, code = REPORT.command_operational_preflight_supersede(
            Namespace(
                superseded_result=str(original_path),
                corrected_result=str(corrected_path),
            )
        )
        self.assertEqual(code, 0)
        supersession_path = Path(result["data"]["artifact"])
        artifact = json.loads(supersession_path.read_text(encoding="utf-8"))
        artifact["authority_effect"] = "expanded"
        supersession_path.write_text(
            json.dumps(artifact, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )
        checks = []
        REPORT.audit_operational_preflight(checks)
        supersession_check = next(
            item
            for item in checks
            if item["rule"] == "operational_preflight_supersession_integrity"
        )
        self.assertFalse(supersession_check["passed"])
        original_check = next(
            item
            for item in checks
            if item["rule"] == "operational_preflight_result_integrity"
            and Path(item["path"]) == original_path
        )
        self.assertFalse(original_check["passed"])


class AutomationRuntimeInspectorTests(unittest.TestCase):
    class FakeSession:
        def __init__(self, owner):
            self.owner = owner
            self.initialize_result = {
                "platformFamily": "windows",
                "platformOs": "windows",
                "userAgent": "Codex Desktop/0.145.0 (test)",
            }
            self.executable_sha256 = "e" * 64
            self.notification_count = 1
            self.stderr_sha256 = REPORT.hashlib.sha256(b"").hexdigest()
            self.calls = []

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return None

        def request(self, method, params):
            self.calls.append((method, json.loads(json.dumps(params))))
            if method == "thread/list":
                return {
                    "data": json.loads(json.dumps(self.owner.list_threads)),
                    "nextCursor": None,
                }
            if method == "thread/read":
                return {
                    "thread": json.loads(
                        json.dumps(self.owner.read_threads[params["threadId"]])
                    )
                }
            if method == "config/read":
                return json.loads(json.dumps(self.owner.app_config))
            if method == "remoteControl/status/read":
                return json.loads(json.dumps(self.owner.remote_status))
            raise AssertionError(f"unexpected method: {method}")

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.original_root = REPORT.ROOT
        self.original_now = REPORT.now
        self.original_automation_config_root = REPORT.AUTOMATION_CONFIG_ROOT
        REPORT.ROOT = self.root
        REPORT.AUTOMATION_CONFIG_ROOT = self.root / ".codex" / "automations"
        self.captured = datetime.now(REPORT.TAIPEI).replace(microsecond=0)
        REPORT.now = lambda: self.captured.isoformat()
        self.release_id = "tmf-paper-rc-20260802-17"
        self.automation_id = "ai-quant-lab-rc17-qa-runtime"
        self.actor = "Independent Operational QA Agent"
        self.thread_id = "019fc000-0000-7000-8000-000000000017"
        self.server_name = "PRIVATE-HOST-NAME"
        self.installation_id = "private-installation-id-001"
        self.host_id = "codex-app-server-local-" + REPORT.hashlib.sha256(
            f"{self.server_name}\0{self.installation_id}".encode("utf-8")
        ).hexdigest()
        self.git = {
            "sha": "1" * 40,
            "origin": "https://example.invalid/ai-quant-lab.git",
            "branch": "main",
        }
        self.prompt_text = "RC17 零交易 Runtime QA prompt"
        self._build_frozen_fixture()
        created = self.captured - timedelta(seconds=60)
        updated = self.captured - timedelta(seconds=10)
        wrapper = (
            "Automation: AI Quant Lab RC17 QA Runtime 零交易驗收\n"
            f"Automation ID: {self.automation_id}\n"
            "Automation memory: C:\\private\\memory.md\n"
            "Last run: never\n\n"
            + self.prompt_text
        )
        self.list_threads = [
            {
                "id": self.thread_id,
                "cwd": str(self.root),
                "createdAt": int(created.timestamp()),
                "threadSource": None,
            }
        ]
        self.read_threads = {
            self.thread_id: {
                "id": self.thread_id,
                "threadSource": "automation",
                "source": "vscode",
                "cwd": str(self.root),
                "createdAt": int(created.timestamp()),
                "updatedAt": int(updated.timestamp()),
                "status": {"type": "notLoaded"},
                "gitInfo": {
                    "sha": self.git["sha"],
                    "originUrl": self.git["origin"],
                    "branch": self.git["branch"],
                },
                "turns": [
                    {
                        "id": "019fc000-0000-7000-8000-000000000018",
                        "status": "inProgress",
                        "items": [
                            {
                                "id": "item-1",
                                "type": "userMessage",
                                "clientId": "client-private-001",
                                "content": [{"type": "text", "text": wrapper}],
                            }
                        ],
                    }
                ],
            }
        }
        self.app_config = {
            "config": {
                "sandbox_mode": "danger-full-access",
                "approval_policy": "never",
                "windows": {"sandbox": "elevated"},
            },
            "layers": [{"name": "user"}, {"name": "project"}],
        }
        self.remote_status = {
            "status": "disabled",
            "serverName": self.server_name,
            "installationId": self.installation_id,
            "environmentId": None,
        }

    def tearDown(self):
        REPORT.ROOT = self.original_root
        REPORT.now = self.original_now
        REPORT.AUTOMATION_CONFIG_ROOT = self.original_automation_config_root
        self.temporary.cleanup()

    def _write_yaml(self, path, value):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )

    def _relative(self, path):
        return path.relative_to(self.root).as_posix()

    def _build_frozen_fixture(self):
        handler = self.root / "tools" / "ops" / "bin" / "ops.py"
        handler.parent.mkdir(parents=True, exist_ok=True)
        handler.write_bytes(OPS_MODULE_PATH.read_bytes())
        producer = self.root / "tools" / "report" / "bin" / "report.py"
        producer.parent.mkdir(parents=True, exist_ok=True)
        producer.write_bytes(MODULE_PATH.read_bytes())
        contract = self.root / "workspace" / "automation" / "contracts" / "rc17.yaml"
        self._write_yaml(contract, {"contract_id": "rc17", "status": "active"})
        prompt = (
            self.root
            / "workspace"
            / "automation"
            / "prompts"
            / "rc17-runtime-prompt.md"
        )
        prompt.parent.mkdir(parents=True, exist_ok=True)
        prompt.write_text(self.prompt_text + "\n", encoding="utf-8")
        definition = (
            self.root
            / "workspace"
            / "automation"
            / "definitions"
            / "rc17-runtime-definition.yaml"
        )
        definition_value = {
            "automation_definition_record_schema_version": 1,
            "release_id": self.release_id,
            "contract": {
                "path": self._relative(contract),
                "sha256": REPORT.digest(contract),
            },
            "prompt": {
                "path": self._relative(prompt),
                "sha256": REPORT.digest(prompt),
            },
            "automation": {
                "id": self.automation_id,
                "name": "AI Quant Lab RC17 QA Runtime 零交易驗收",
                "kind": "cron",
                "host_id": "local",
                "desired_status": "PAUSED",
                "project_id": "project-rc17",
                "cwd": str(self.root),
                "handler": "ops qa runtime-smoke",
                "rrule": "FREQ=DAILY;BYHOUR=23;BYMINUTE=55",
                "model": "gpt-5.6-sol",
                "reasoning_effort": "xhigh",
                "sandbox": "danger-full-access",
                "windows_sandbox": "elevated",
                "approval_policy": "never",
                "prompt_binding": {
                    "release_id": self.release_id,
                    "contract_sha256": REPORT.digest(contract),
                    "prompt_sha256": REPORT.digest(prompt),
                },
            },
            "authority": {
                "investment_decision": False,
                "market_investment_analysis": False,
                "portfolio_access": False,
                "risk_access": False,
                "broker_access": False,
                "simulation_access": False,
                "new_risk": False,
                "paper_new_risk_confirmation": False,
                "canary_permitted": False,
                "watchdog_permitted": False,
                "live_effect": "none",
            },
        }
        definition_value["formal_control_plane"] = {
            "runtime_verified": False,
            "exact_config_binding_mode": "runtime_transition_lineage",
            "allowed_dynamic_config_fields": ["status", "updated_at"],
            "normalized_automation_definition_sha256": (
                REPORT.normalized_runtime_definition_hash(
                    definition_value["automation"]
                )
            ),
        }
        self._write_yaml(definition, definition_value)
        config_path = (
            REPORT.AUTOMATION_CONFIG_ROOT
            / self.automation_id
            / "automation.toml"
        )
        config_path.parent.mkdir(parents=True, exist_ok=True)
        created_at = (self.captured - timedelta(seconds=240)).isoformat()

        def config_text(status, updated_at):
            values = [
                "version = 1",
                f"id = {json.dumps(self.automation_id)}",
                'kind = "cron"',
                'name = "AI Quant Lab RC17 QA Runtime 零交易驗收"',
                f"prompt = {json.dumps(self.prompt_text, ensure_ascii=False)}",
                f"status = {json.dumps(status)}",
                'rrule = "FREQ=DAILY;BYHOUR=23;BYMINUTE=55"',
                f"cwd = {json.dumps(str(self.root))}",
                'model = "gpt-5.6-sol"',
                'reasoning_effort = "xhigh"',
                f"created_at = {json.dumps(created_at)}",
                f"updated_at = {json.dumps(updated_at)}",
            ]
            return "\n".join(values) + "\n"

        pre_trigger_config_bytes = config_text(
            "PAUSED",
            (self.captured - timedelta(seconds=180)).isoformat(),
        ).encode("utf-8")
        pre_trigger_config = REPORT.tomllib.loads(
            pre_trigger_config_bytes.decode("utf-8")
        )
        observed_definition = REPORT.automation_definition_hash(
            pre_trigger_config
        )
        observed_config = REPORT.digest_bytes(pre_trigger_config_bytes)
        observed_transition_lineage = REPORT.automation_transition_lineage_hash(
            pre_trigger_config
        )
        observation = (
            self.root
            / "workspace"
            / "automation"
            / "control-plane"
            / "rc17-config-observation.json"
        )
        observation.parent.mkdir(parents=True, exist_ok=True)
        observation_value = {
            "automation_control_plane_observation_schema_version": 1,
            "automation_id": self.automation_id,
            "observed_at": (self.captured - timedelta(seconds=180)).isoformat(),
            "automation_definition": {
                "path": self._relative(definition),
                "sha256": REPORT.digest(definition),
            },
            "configuration_verified": True,
            "runtime_verified": False,
            "configuration": {
                "status": "PAUSED",
                "model": "gpt-5.6-sol",
                "reasoning_effort": "xhigh",
                "prompt_sha256": REPORT.hashlib.sha256(
                    self.prompt_text.encode("utf-8")
                ).hexdigest(),
                "definition_sha256": observed_definition,
                "sha256": observed_config,
                "transition_lineage_sha256": observed_transition_lineage,
                "transition_lineage_dynamic_fields": ["status", "updated_at"],
            },
            "checks": [
                {
                    "rule": "registry_entry_present",
                    "passed": True,
                    "actual": "rc17_qa_runtime",
                },
                {
                    "rule": "definition_sha256_matches_registry",
                    "passed": True,
                    "actual": observed_definition,
                    "limit": observed_definition,
                },
            ],
            "new_risk_permitted": False,
        }
        observation.write_text(
            json.dumps(observation_value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        registry = self.root / "tools" / "REGISTRY.yaml"
        self._write_yaml(
            registry,
            {
                "automations": {
                    "rc17_qa_runtime": {
                        "id": self.automation_id,
                        "status": "paused_zero_transaction_qa",
                        "automation_definition_sha256": observed_definition,
                        "versioned_definition": self._relative(definition),
                        "versioned_definition_sha256": REPORT.digest(definition),
                    }
                }
            },
        )
        release = self.root / "workspace" / "releases" / f"{self.release_id}.yaml"
        release_value = {
            "operational_release_manifest_schema_version": 2,
            "release_id": self.release_id,
            "version": "1.0.0-rc17",
            "semantic_cross_binding_validation": {
                "schema_version": 1,
                "required": True,
            },
            "bindings": [
                {
                    "name": "automation.definition",
                    "path": self._relative(definition),
                    "sha256": REPORT.digest(definition),
                },
                {
                    "name": "automation.prompt",
                    "path": self._relative(prompt),
                    "sha256": REPORT.digest(prompt),
                },
                {
                    "name": "automation.contract",
                    "path": self._relative(contract),
                    "sha256": REPORT.digest(contract),
                },
                {
                    "name": "tools.registry",
                    "path": self._relative(registry),
                    "sha256": REPORT.digest(registry),
                },
            ],
        }
        self._write_yaml(release, release_value)
        source_plan = (
            self.root / "workspace" / "qa" / "test-plans" / "rc17-source-plan.yaml"
        )
        self._write_yaml(source_plan, {"qa_plan_id": "rc17-independent-qa-plan"})
        definition_reference = {
            "path": self._relative(definition),
            "sha256": REPORT.digest(definition),
        }
        observation_reference = {
            "path": self._relative(observation),
            "sha256": REPORT.digest(observation),
        }
        bindings = {
            "automation_definition": definition_reference,
            "automation_config_observation": observation_reference,
        }
        required_fields = [
            "automation_id",
            "project_id",
            "cwd",
            "handler",
            "model",
            "reasoning_effort",
            "sandbox",
            "windows_sandbox",
            "approval_policy",
            "host_id",
            "host_installation_fingerprint_sha256",
            "handler_sha256",
            "run_or_task_id",
            "prompt_sha256",
            "release_id",
            "scenario_id",
            "qa_plan",
            "provider_actual",
            "official_thread_timestamps",
            "source_evidence",
            "configured_status",
            "zero_transaction_authority",
            "runtime_transition_lineage",
            "pre_trigger_paused_observation",
            "single_trigger_observation",
        ]
        qa_plan = (
            self.root / "workspace" / "qa" / "test-plans" / "rc17-frozen-plan.json"
        )
        qa_plan_value = {
            "operational_qa_plan_artifact_schema_version": 1,
            "qa_plan_id": "rc17-independent-qa-plan",
            "frozen_at": (self.captured - timedelta(seconds=120)).isoformat(),
            "status": "frozen",
            "release_id": self.release_id,
            "qa_owner": self.actor,
            "release_builder": "Governance Release Manager Agent",
            "release_manifest": {
                "path": self._relative(release),
                "sha256": REPORT.digest(release),
            },
            "source_plan": {
                "path": self._relative(source_plan),
                "sha256": REPORT.digest(source_plan),
            },
            "bindings": bindings,
            "plan_snapshot": {
                "status": "frozen",
                "bindings": bindings,
                "independence": {
                    "qa_owner": self.actor,
                    "release_builder": "Governance Release Manager Agent",
                    "same_actor": False,
                    "verified": True,
                },
                "execution_constraints": {
                    "automation_id": self.automation_id,
                    "native_evidence_only": True,
                    "shell_capture_as_release_evidence": "forbidden",
                    "formal_runtime_identity_receipt_required": required_fields,
                    "formal_runtime_trigger_window": {
                        "mode": "bounded_single_schedule_trigger",
                        "status_before_activation": "PAUSED",
                        "trigger_status": "ACTIVE",
                        "allowed_status_at_runtime_inspector": [
                            "ACTIVE",
                            "PAUSED",
                        ],
                        "maximum_active_window_seconds": 300,
                        "exactly_one_automation_thread_required": True,
                        "allowed_dynamic_config_fields": [
                            "status",
                            "updated_at",
                        ],
                        "normalized_definition_sha256_must_remain_equal": True,
                        "required_status_after_runtime": "PAUSED",
                        "post_runtime_paused_observation_required": True,
                        "repeated_activation": "forbidden",
                        "exact_config_binding_mode": "runtime_transition_lineage",
                    },
                },
                "scenarios": [
                    {
                        "scenario_id": REPORT.AUTOMATION_RUNTIME_SCENARIO_ID,
                        "layer": "formal_automation_runtime_smoke",
                        "required": True,
                    }
                ],
            },
            "investment_decision": False,
            "risk_approval": False,
            "execution_authorization": False,
            "paper_expansion_permitted": False,
            "live_effect": "none",
        }
        qa_plan.parent.mkdir(parents=True, exist_ok=True)
        qa_plan.write_text(
            json.dumps(qa_plan_value, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        config_path.write_text(
            config_text(
                "ACTIVE",
                (self.captured - timedelta(seconds=90)).isoformat(),
            ),
            encoding="utf-8",
        )
        self.handler_path = handler
        self.producer_path = producer
        self.config_path = config_path
        self.prompt_path = prompt
        self.definition_path = definition
        self.observation_path = observation
        self.release_path = release
        self.qa_plan_path = qa_plan

    def _args(self):
        return Namespace(
            automation_id=self.automation_id,
            release_id=self.release_id,
            scenario_id=REPORT.AUTOMATION_RUNTIME_SCENARIO_ID,
            actor=self.actor,
            qa_plan=str(self.qa_plan_path),
            configuration_observation=str(self.observation_path),
        )

    def _run(self, session=None, args=None):
        session = session or self.FakeSession(self)
        with patch.object(
            REPORT, "CodexAppServerReadOnlySession", return_value=session
        ), patch.object(REPORT, "local_git_identity", return_value=self.git):
            return REPORT.command_automation_runtime_inspect(
                args or self._args()
            ), session

    def _rebind_observation(self, observation):
        self.observation_path.write_text(
            json.dumps(observation, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        observation_hash = REPORT.digest(self.observation_path)
        plan = REPORT.load_json(self.qa_plan_path, "plan")
        reference = {
            "path": self._relative(self.observation_path),
            "sha256": observation_hash,
        }
        plan["bindings"]["automation_config_observation"] = reference
        plan["plan_snapshot"]["bindings"]["automation_config_observation"] = reference
        self.qa_plan_path.write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def test_app_server_protocol_uses_one_fake_subprocess_connection(self):
        executable = self.root / "codex.cmd"
        executable.write_text("@echo off\n", encoding="utf-8")

        class RecordingInput(io.StringIO):
            def close(self):
                self.flush()

        class FakeProcess:
            def __init__(self):
                self.stdin = RecordingInput()
                self.stdout = io.StringIO(
                    "\n".join(
                        [
                            json.dumps(
                                {
                                    "id": 1,
                                    "result": {
                                        "platformFamily": "windows",
                                        "platformOs": "windows",
                                        "userAgent": "Codex Desktop/0.145.0",
                                    },
                                }
                            ),
                            json.dumps(
                                {
                                    "method": "remoteControl/status/changed",
                                    "params": {},
                                }
                            ),
                            json.dumps(
                                {
                                    "id": 2,
                                    "result": {"data": [], "nextCursor": None},
                                }
                            ),
                        ]
                    )
                    + "\n"
                )
                self.stderr = io.StringIO("")
                self.terminated = False

            def poll(self):
                return 0 if self.terminated else None

            def terminate(self):
                self.terminated = True

            def wait(self, timeout=None):
                self.terminated = True
                return 0

            def kill(self):
                self.terminated = True

        process = FakeProcess()
        with patch.object(REPORT.shutil, "which", return_value=str(executable)), patch.object(
            REPORT.subprocess, "Popen", return_value=process
        ):
            session = REPORT.CodexAppServerReadOnlySession()
            result = session.request("thread/list", {})
            session.close()
        self.assertEqual(result["data"], [])
        sent = process.stdin.getvalue()
        self.assertIn('"method":"initialize"', sent)
        self.assertIn('"method":"initialized"', sent)
        self.assertIn('"method":"thread/list"', sent)
        self.assertEqual(session.notification_count, 1)

    def test_runtime_frozen_bindings_use_one_snapshot_per_governed_document(self):
        targets = {
            "qa_plan": self.qa_plan_path,
            "definition": self.definition_path,
            "observation": self.observation_path,
            "release": self.release_path,
            "source_plan": (
                self.root
                / "workspace"
                / "qa"
                / "test-plans"
                / "rc17-source-plan.yaml"
            ),
        }
        original_read_bytes = Path.read_bytes
        for label, target in targets.items():
            with self.subTest(label=label):
                original_bytes = original_read_bytes(target)
                target_reads = 0

                def mutate_after_read(path):
                    nonlocal target_reads
                    encoded = original_read_bytes(path)
                    if path.resolve() == target.resolve():
                        target_reads += 1
                        if target_reads == 1:
                            target.write_bytes(encoded + b"\n")
                    return encoded

                try:
                    with patch.object(Path, "read_bytes", new=mutate_after_read):
                        bindings = REPORT.load_runtime_identity_frozen_bindings(
                            self._args()
                        )
                    self.assertEqual(target_reads, 1)
                    self.assertEqual(
                        bindings[
                            {
                                "qa_plan": "qa_plan_hash",
                                "definition": "definition_hash",
                                "observation": "observation_hash",
                                "release": "release_hash",
                                "source_plan": "source_plan_hash",
                            }[label]
                        ],
                        REPORT.digest_bytes(original_bytes),
                    )
                    self.assertNotEqual(
                        REPORT.digest(target),
                        REPORT.digest_bytes(original_bytes),
                    )
                finally:
                    target.write_bytes(original_bytes)

    def test_runtime_release_manifest_rejects_schema_type_confusion(self):
        original_release = REPORT.load_yaml(self.release_path, "release")
        original_plan = REPORT.load_json(self.qa_plan_path, "plan")
        invalid_cases = {
            "manifest-boolean": (True, {"schema_version": 1, "required": True}),
            "manifest-float": (2.0, {"schema_version": 1, "required": True}),
            "gate-boolean": (2, {"schema_version": True, "required": True}),
            "gate-float": (2, {"schema_version": 1.0, "required": True}),
        }
        for label, (manifest_schema, semantic_gate) in invalid_cases.items():
            with self.subTest(label=label):
                invalid_release = json.loads(json.dumps(original_release))
                invalid_release[
                    "operational_release_manifest_schema_version"
                ] = manifest_schema
                invalid_release[
                    "semantic_cross_binding_validation"
                ] = semantic_gate
                self._write_yaml(self.release_path, invalid_release)
                plan = json.loads(json.dumps(original_plan))
                plan["release_manifest"]["sha256"] = REPORT.digest(
                    self.release_path
                )
                self.qa_plan_path.write_text(
                    json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
                with self.assertRaises(REPORT.CliError) as type_confusion:
                    self._run()
                self.assertEqual(
                    type_confusion.exception.error_code,
                    "automation_runtime_release_binding_invalid",
                )
        self._write_yaml(self.release_path, original_release)
        self.qa_plan_path.write_text(
            json.dumps(original_plan, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )

    def test_runtime_inspector_derives_optional_observation_from_frozen_plan(self):
        args = self._args()
        args.configuration_observation = None
        (payload, code), _ = self._run(args=args)
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["runtime_identity_verified"])

    def test_runtime_inspector_writes_native_redacted_schema2_and_ops_accepts(self):
        (payload, code), session = self._run()
        self.assertEqual(code, 0)
        self.assertTrue(payload["data"]["runtime_identity_verified"])
        self.assertFalse(payload["data"]["handler_execution_verified"])
        methods = [method for method, _ in session.calls]
        self.assertEqual(
            methods,
            [
                "thread/list",
                "thread/read",
                "config/read",
                "remoteControl/status/read",
            ],
        )
        receipt_path = Path(payload["data"]["artifact"])
        source_path = Path(payload["data"]["source_artifact"])
        receipt_bytes = receipt_path.read_bytes()
        source_bytes = source_path.read_bytes()
        self.assertFalse(receipt_bytes.startswith(b"\xef\xbb\xbf"))
        self.assertFalse(source_bytes.startswith(b"\xef\xbb\xbf"))
        receipt = json.loads(receipt_bytes.decode("utf-8"))
        source = json.loads(source_bytes.decode("utf-8"))
        self.assertEqual(receipt["runtime_identity_receipt_schema_version"], 2)
        self.assertEqual(
            receipt["provider_actual_status"],
            "unavailable_from_formal_control_plane",
        )
        self.assertIsNone(receipt["provider_actual_model"])
        self.assertIsNone(receipt["provider_actual_reasoning_effort"])
        self.assertFalse(receipt["handler_execution_verified"])
        self.assertEqual(source["thread"]["source"], "automation")
        self.assertEqual(receipt["host_id"], "local")
        self.assertEqual(source["host_id"], "local")
        expected_host_fingerprint = REPORT.hashlib.sha256(
            f"{self.server_name}\0{self.installation_id}".encode("utf-8")
        ).hexdigest()
        self.assertEqual(
            receipt["host_installation_fingerprint_sha256"],
            expected_host_fingerprint,
        )
        self.assertEqual(
            source["app_server_protocol"][
                "host_installation_fingerprint_sha256"
            ],
            expected_host_fingerprint,
        )
        self.assertEqual(receipt["configured_status"], "ACTIVE")
        self.assertEqual(receipt["configured_status_phase"], "bounded_trigger")
        self.assertEqual(receipt["activation_count"], None)
        self.assertEqual(
            receipt["activation_history_status"],
            "unavailable_from_formal_control_plane",
        )
        self.assertEqual(receipt["qualifying_automation_thread_count"], 1)
        self.assertEqual(source["official_identifiers"], {"thread_id": self.thread_id})
        self.assertNotIn("formal_run_id", receipt)
        self.assertNotIn("task_id", receipt)
        self.assertNotIn("formal_thread_id", receipt)
        self.assertEqual(
            source["producer"]["path"],
            "tools/report/bin/report.py",
        )
        self.assertEqual(
            source["producer"]["sha256"],
            REPORT.digest(self.producer_path),
        )
        self.assertTrue(source["immutable"])
        self.assertEqual(
            source["cryptographic_issuer_signature"],
            "unavailable",
        )
        self.assertEqual(
            source["provenance_assurance"],
            "procedural_native_evidence",
        )
        self.assertFalse(source["cryptographic_unforgeability_claimed"])
        authority_fields = (
            "investment_decision",
            "market_investment_analysis",
            "portfolio_access",
            "risk_access",
            "broker_access",
            "simulation_access",
            "new_risk",
            "paper_new_risk_confirmation",
            "canary_permitted",
            "watchdog_permitted",
        )
        self.assertTrue(
            all(receipt[field] is False for field in authority_fields)
        )
        self.assertTrue(
            all(source[field] is False for field in authority_fields)
        )
        self.assertEqual(receipt["live_effect"], "none")
        self.assertEqual(source["live_effect"], "none")
        self.assertEqual(
            source_path.name,
            "formal-runtime-source-"
            + source["app_server_protocol"]["response_sha256"][:20]
            + ".json",
        )
        self.assertEqual(
            receipt_path.name,
            "formal-runtime-identity-"
            + REPORT.digest(source_path)[:20]
            + ".json",
        )
        combined = receipt_bytes + source_bytes
        self.assertNotIn(self.server_name.encode("utf-8"), combined)
        self.assertNotIn(self.installation_id.encode("utf-8"), combined)
        self.assertNotIn(self.prompt_text.encode("utf-8"), combined)

        original_ops_root = OPS.ROOT
        OPS.ROOT = self.root
        try:
            plan = REPORT.load_json(self.qa_plan_path, "plan")
            _, _, _, verification = OPS.validate_formal_runtime_identity_receipt(
                str(receipt_path),
                actor=self.actor,
                automation_id=self.automation_id,
                thread_id=self.thread_id,
                plan=plan,
                plan_path=self.qa_plan_path,
                plan_hash=REPORT.digest(self.qa_plan_path),
            )
        finally:
            OPS.ROOT = original_ops_root
        self.assertEqual(verification["automation_id"], self.automation_id)
        self.assertTrue(all(verification["checks"].values()))

    def test_runtime_inspector_rejects_paused_latest_update_that_can_hide_early_activation(self):
        original_config = self.config_path.read_text(encoding="utf-8")
        paused_after_runtime = original_config.replace(
            'status = "ACTIVE"',
            'status = "PAUSED"',
        ).replace(
            (self.captured - timedelta(seconds=90)).isoformat(),
            (self.captured - timedelta(seconds=5)).isoformat(),
        )
        self.config_path.write_text(paused_after_runtime, encoding="utf-8")

        with self.assertRaises(REPORT.CliError) as unavailable:
            self._run()

        self.assertEqual(
            unavailable.exception.error_code,
            "automation_runtime_activation_history_unavailable",
        )
        evidence_root = (
            self.root
            / "workspace"
            / "qa"
            / "evidence"
            / self.release_id
            / "runtime-identity-receipts"
        )
        self.assertFalse(evidence_root.exists())

    def test_runtime_inspector_rejects_unchanged_exact_config_transition(self):
        observation = REPORT.load_json(self.observation_path, "observation")
        observation["configuration"]["sha256"] = REPORT.digest(self.config_path)
        self._rebind_observation(observation)
        session = self.FakeSession(self)

        with self.assertRaises(REPORT.CliError) as unchanged:
            self._run(session=session)

        self.assertEqual(
            unchanged.exception.error_code,
            "automation_runtime_trigger_transition_not_observed",
        )
        self.assertEqual(session.calls, [])
        evidence_root = (
            self.root
            / "workspace"
            / "qa"
            / "evidence"
            / self.release_id
            / "runtime-identity-receipts"
        )
        self.assertFalse(evidence_root.exists())

    def test_runtime_inspector_rejects_ambiguous_or_wrong_thread_evidence(self):
        mutations = {
            "wrong_source": lambda thread: thread.update(threadSource="vscode"),
            "wrong_id": lambda thread: thread["turns"][0]["items"][0][
                "content"
            ][0].update(
                text=thread["turns"][0]["items"][0]["content"][0]["text"].replace(
                    f"Automation ID: {self.automation_id}",
                    "Automation ID: wrong-automation",
                )
            ),
            "wrong_cwd": lambda thread: thread.update(cwd=str(self.root / "other")),
            "wrong_git": lambda thread: thread["gitInfo"].update(sha="2" * 40),
            "wrong_prompt": lambda thread: thread["turns"][0]["items"][0][
                "content"
            ][0].update(
                text=thread["turns"][0]["items"][0]["content"][0]["text"]
                + " drift"
            ),
        }
        baseline = json.loads(json.dumps(self.read_threads[self.thread_id]))
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                self.read_threads[self.thread_id] = json.loads(json.dumps(baseline))
                mutate(self.read_threads[self.thread_id])
                with self.assertRaises(REPORT.CliError) as raised:
                    self._run()
                self.assertEqual(
                    raised.exception.error_code,
                    "automation_runtime_thread_not_unique",
                )
        self.read_threads[self.thread_id] = json.loads(json.dumps(baseline))
        second_id = "019fc000-0000-7000-8000-000000000019"
        second = json.loads(json.dumps(baseline))
        second["id"] = second_id
        self.read_threads[second_id] = second
        second_list = json.loads(json.dumps(self.list_threads[0]))
        second_list["id"] = second_id
        self.list_threads.append(second_list)
        with self.assertRaises(REPORT.CliError) as ambiguous:
            self._run()
        self.assertEqual(
            ambiguous.exception.error_code,
            "automation_runtime_thread_not_unique",
        )

    def test_runtime_inspector_rejects_config_observation_and_effective_sandbox_drift(self):
        observation = REPORT.load_json(self.observation_path, "observation")
        observation["checks"][1]["passed"] = False
        self._rebind_observation(observation)
        with self.assertRaises(REPORT.CliError) as config_drift:
            self._run()
        self.assertEqual(
            config_drift.exception.error_code,
            "automation_runtime_config_observation_invalid",
        )

        observation["checks"][1]["passed"] = True
        self._rebind_observation(observation)
        baseline_config = json.loads(json.dumps(self.app_config))
        mutations = {
            "sandbox": lambda config: config["config"].update(
                sandbox_mode="workspace-write"
            ),
            "approval": lambda config: config["config"].update(
                approval_policy="on-request"
            ),
            "windows_sandbox": lambda config: config["config"][
                "windows"
            ].update(sandbox="unelevated"),
        }
        for label, mutate in mutations.items():
            with self.subTest(label=label):
                self.app_config = json.loads(json.dumps(baseline_config))
                mutate(self.app_config)
                with self.assertRaises(REPORT.CliError) as config_drift:
                    self._run()
                self.assertEqual(
                    config_drift.exception.error_code,
                    "automation_runtime_app_server_config_drift",
                )

    def test_runtime_inspector_rejects_current_static_or_transition_policy_drift(self):
        original_config = self.config_path.read_text(encoding="utf-8")
        mutations = {
            "name": original_config.replace(
                'name = "AI Quant Lab RC17 QA Runtime 零交易驗收"',
                'name = "drifted"',
            ),
            "created_at": original_config.replace(
                'created_at = "',
                'created_at = "2099-',
                1,
            ),
            "status": original_config.replace(
                'status = "ACTIVE"',
                'status = "DISABLED"',
            ),
        }
        for label, mutated in mutations.items():
            with self.subTest(label=label):
                self.config_path.write_text(mutated, encoding="utf-8")
                with self.assertRaises(REPORT.CliError) as drift:
                    self._run()
                self.assertIn(
                    drift.exception.error_code,
                    {
                        "automation_runtime_current_config_drift",
                        "timestamp_invalid",
                    },
                )
                self.config_path.write_text(original_config, encoding="utf-8")

        plan = REPORT.load_json(self.qa_plan_path, "plan")
        plan["plan_snapshot"]["execution_constraints"][
            "formal_runtime_trigger_window"
        ]["maximum_active_window_seconds"] = 301
        self.qa_plan_path.write_text(
            json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        with self.assertRaises(REPORT.CliError) as trigger_policy_drift:
            self._run()
        self.assertEqual(
            trigger_policy_drift.exception.error_code,
            "automation_runtime_qa_plan_invalid",
        )


class WindowsServiceOperationalQAPlanContractTests(unittest.TestCase):
    """Schema 2 Windows Service QA plans must freeze without an Automation identity."""

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)
        self.originals = {
            "ROOT": REPORT.ROOT,
            "OPERATIONAL_QA_PLAN_ROOT": REPORT.OPERATIONAL_QA_PLAN_ROOT,
        }
        REPORT.ROOT = self.root
        REPORT.OPERATIONAL_QA_PLAN_ROOT = self.root / "workspace" / "qa" / "test-plans"

    def tearDown(self):
        for name, value in self.originals.items():
            setattr(REPORT, name, value)
        self.temporary.cleanup()

    def _write(self, relative, value):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(value, bytes):
            path.write_bytes(value)
        else:
            path.write_text(
                REPORT.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
        return path

    def test_windows_service_plan_freezes_with_native_binding_and_paused_legacy_automation(self):
        binary = self._write("bin/quant-runtime-service.exe", b"test-binary")
        config = self._write("config/runtime.json", b'{"mode":"qa"}\n')
        handler = self._write("handler.json", b'{"handler":"service"}\n')
        bindings = {
            "contract": self._write("contract.yaml", {"id": "contract"}),
            "context": self._write("context.yaml", {"id": "context"}),
            "model_policy": self._write("model-policy.yaml", {"id": "model"}),
            "cost_policy": self._write("cost-policy.yaml", {"id": "cost"}),
            "legacy_automation_definition": self._write(
                "legacy-automation-definition.yaml",
                {
                    "automation_definition_record_schema_version": 1,
                    "automation": {"id": "legacy-paper-automation"},
                },
            ),
            "legacy_automation_observation": self._write(
                "legacy-automation-observation.yaml",
                {
                    "automation_control_plane_observation_schema_version": 1,
                    "automation_id": "legacy-paper-automation",
                    "configuration_verified": True,
                    "runtime_verified": False,
                    "configuration": {"status": "PAUSED"},
                },
            ),
        }
        service_definition = self._write(
            "service-definition.yaml",
            {
                "windows_service_definition_schema_version": 1,
                "release_id": "service-release",
                "qa_plan_id": "service-plan",
                "service_name": "AIQuantLabRuntime",
                "service_type": "WIN32_OWN_PROCESS",
                "account": "NT AUTHORITY\\LocalService",
                "start_type": "Manual",
                "zero_transaction_authority": True,
                "plan_sha256": "a" * 64,
                "bundle_manifest_sha256": "b" * 64,
                "binary": {"path": binary.relative_to(self.root).as_posix(), "sha256": REPORT.digest(binary)},
                "runtime_config": {"path": config.relative_to(self.root).as_posix(), "sha256": REPORT.digest(config)},
                "handler": {"path": handler.relative_to(self.root).as_posix(), "sha256": REPORT.digest(handler)},
            },
        )
        bindings["service_definition"] = service_definition
        scope = self._write("scope.yaml", {"scope_id": "service-qa"})
        manifest = self._write(
            "release.yaml",
            {
                "operational_release_manifest_schema_version": 2,
                "release_id": "service-release",
                "version": "1.0.0-rc1",
                "control_plane": {"kind": "windows_service"},
                "semantic_cross_binding_validation": {"schema_version": 1, "required": True},
                "bindings": [
                    {"name": name, "path": path.relative_to(self.root).as_posix(), "sha256": REPORT.digest(path)}
                    for name, path in bindings.items()
                ],
            },
        )
        layers = [
            "requirements_and_contract", "cli_and_database", "offline_replay",
            "formal_windows_service_runtime_smoke", "failure_injection_and_alerting",
            "accelerated_e2e", "real_market_canary",
        ]
        plan = {
            "operational_qa_test_plan_schema_version": 2,
            "qa_plan_id": "service-plan",
            "created_at": "2026-08-10T08:00:00+08:00",
            "owner": "Operational QA Agent",
            "status": "frozen",
            "independence": {"release_builder": "terra", "qa_owner": "luna", "same_actor": False, "verified": True},
            "release": {"release_id": "service-release", "manifest": {"path": manifest.relative_to(self.root).as_posix(), "sha256": REPORT.digest(manifest)}},
            "scope": {"path": scope.relative_to(self.root).as_posix(), "sha256": REPORT.digest(scope)},
            "required_sessions": ["day", "night", "cross_midnight"],
            "control_plane": {"kind": "windows_service", "service_name": "AIQuantLabRuntime"},
            "bindings": {name: {"path": path.relative_to(self.root).as_posix(), "sha256": REPORT.digest(path)} for name, path in bindings.items()},
            "layers": {layer: "planned" for layer in layers},
            "scenarios": [
                {"scenario_id": "formal-service-same-identity-runtime-smoke" if layer == "formal_windows_service_runtime_smoke" else f"scenario-{layer}", "layer": layer, "required": True, "execution_environment": "windows-service", "sessions": ["day", "night", "cross_midnight"], "expected_result": "fail closed without native receipt", "prohibited_effects": ["investment_decision", "market", "portfolio", "risk", "broker", "simulation", "live"], "status": "planned"}
                for layer in layers
            ],
            "authority": {"capital_changed": False, "risk_limits_changed": False, "broker_authority_changed": False, "paper_scope_expanded": False, "live_authority_changed": False},
        }
        source = self._write("qa-plan.yaml", plan)
        REPORT.now = lambda: "2026-08-10T08:01:00+08:00"
        payload, code = REPORT.command_operational_qa_plan(Namespace(plan=str(source)))
        self.assertEqual(code, 0)
        artifact = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertEqual(artifact["control_plane"], plan["control_plane"])
        self.assertNotIn("automation_definition", artifact["bindings"])
        self.assertIn("legacy_automation_observation", artifact["bindings"])

        incomplete_service = REPORT.yaml.safe_load(
            service_definition.read_text(encoding="utf-8")
        )
        incomplete_service.pop("bundle_manifest_sha256")
        with self.assertRaises(REPORT.CliError) as incomplete:
            REPORT.validate_windows_service_definition(
                incomplete_service,
                release_id="service-release",
                qa_plan_id="service-plan",
                service_name="AIQuantLabRuntime",
            )
        self.assertEqual(
            incomplete.exception.error_code,
            "operational_qa_service_definition_invalid",
        )

        active_observation = REPORT.yaml.safe_load(
            bindings["legacy_automation_observation"].read_text(encoding="utf-8")
        )
        active_observation["configuration"]["status"] = "ACTIVE"
        bindings["legacy_automation_observation"].write_text(
            REPORT.yaml.safe_dump(
                active_observation,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan["bindings"]["legacy_automation_observation"]["sha256"] = (
            REPORT.digest(bindings["legacy_automation_observation"])
        )
        manifest_document = REPORT.yaml.safe_load(
            manifest.read_text(encoding="utf-8")
        )
        for binding in manifest_document["bindings"]:
            if binding["name"] == "legacy_automation_observation":
                binding["sha256"] = plan["bindings"][
                    "legacy_automation_observation"
                ]["sha256"]
        manifest.write_text(
            REPORT.yaml.safe_dump(
                manifest_document,
                allow_unicode=True,
                sort_keys=False,
            ),
            encoding="utf-8",
        )
        plan["release"]["manifest"]["sha256"] = REPORT.digest(manifest)
        with self.assertRaises(REPORT.CliError) as active:
            REPORT.validate_operational_qa_plan_source(plan)
        self.assertEqual(
            active.exception.error_code,
            "operational_qa_legacy_automation_not_paused",
        )

    def test_native_windows_service_receipt_is_bound_to_frozen_plan_and_service(self):
        sha_a = "a" * 64
        sha_b = "b" * 64
        sha_c = "c" * 64
        sha_d = "d" * 64
        sha_e = "e" * 64
        service_definition = self._write(
            "service-definition.yaml",
            {
                "windows_service_definition_schema_version": 1,
                "release_id": "service-release",
                "qa_plan_id": "service-plan",
                "service_name": "AIQuantLabRuntime",
                "service_type": "WIN32_OWN_PROCESS",
                "account": "NT AUTHORITY\\LocalService",
                "start_type": "Manual",
                "zero_transaction_authority": True,
                "plan_sha256": sha_a,
                "bundle_manifest_sha256": sha_b,
                "binary": {"path": "bin/service.exe", "sha256": sha_c},
                "runtime_config": {"path": "config/runtime.json", "sha256": sha_d},
                "handler": {"path": "handler.json", "sha256": sha_e},
            },
        )
        plan = {
            "release_id": "service-release",
            "qa_plan_id": "service-plan",
            "control_plane": {
                "kind": "windows_service",
                "service_name": "AIQuantLabRuntime",
            },
            "bindings": {
                "service_definition": {
                    "path": service_definition.relative_to(self.root).as_posix(),
                    "sha256": REPORT.digest(service_definition),
                }
            },
        }
        receipt = {
            "windows_service_runtime_receipt_schema_version": 1,
            "created_at": "2026-08-10T09:00:00+08:00",
            "release_id": "service-release",
            "qa_plan_id": "service-plan",
            "scenario_id": "formal-service-same-identity-runtime-smoke",
            "authorization_sha256": "f" * 64,
            "service": {
                "name": "AIQuantLabRuntime",
                "service_type": "WIN32_OWN_PROCESS",
                "account": "NT AUTHORITY\\LocalService",
                "start_type": "Manual",
                "state_before": "Stopped",
                "state_after": "Stopped",
                "binary_path": "C:\\ProgramData\\AIQuantLab\\bin\\quant-runtime-service.exe",
                "process_id": 1234,
            },
            "host": {
                "host_id": "windows-host",
                "installation_fingerprint_sha256": "1" * 64,
            },
            "bindings": {
                "plan_sha256": sha_a,
                "bundle_manifest_sha256": sha_b,
                "runtime_config_sha256": sha_d,
                "handler_sha256": sha_e,
            },
            "zero_transaction_authority": True,
            "schedule_triggers_started": False,
            "investment_decision": False,
            "risk_access": False,
            "broker_access": False,
            "new_risk": False,
            "live_effect": "none",
        }

        self.assertTrue(
            REPORT.validate_windows_service_runtime_receipt(receipt, plan)
        )
        receipt["service"]["state_after"] = "Running"
        with self.assertRaises(REPORT.CliError) as drift:
            REPORT.validate_windows_service_runtime_receipt(receipt, plan)
        self.assertEqual(
            drift.exception.error_code,
            "operational_qa_windows_service_runtime_receipt_invalid",
        )

    def test_schema2_canary_entry_uses_windows_service_pre_canary_layers(self):
        self.assertEqual(
            REPORT.operational_qa_target_layers(2, "canary_entry"),
            {
                "requirements_and_contract",
                "cli_and_database",
                "offline_replay",
                "formal_windows_service_runtime_smoke",
                "failure_injection_and_alerting",
                "accelerated_e2e",
            },
        )


if __name__ == "__main__":
    unittest.main()
