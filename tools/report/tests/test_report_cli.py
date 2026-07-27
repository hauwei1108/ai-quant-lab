import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "report.py"
SPEC = importlib.util.spec_from_file_location("report_cli_under_test", MODULE_PATH)
REPORT = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(REPORT)


class ReportTests(unittest.TestCase):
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
            "HANDOFF_ROOT": REPORT.HANDOFF_ROOT,
            "RUN_ROOT": REPORT.RUN_ROOT,
            "LIVE_READINESS_VERIFIED_ROOT": REPORT.LIVE_READINESS_VERIFIED_ROOT,
            "LIVE_READINESS_SNAPSHOT_ROOT": REPORT.LIVE_READINESS_SNAPSHOT_ROOT,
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
        REPORT.HANDOFF_ROOT = self.root / "workspace" / "handoffs"
        REPORT.RUN_ROOT = self.root / "workspace" / "runs"
        REPORT.LIVE_READINESS_VERIFIED_ROOT = (
            self.root / "workspace" / "live-readiness" / "verified"
        )
        REPORT.LIVE_READINESS_SNAPSHOT_ROOT = (
            self.root / "workspace" / "live-readiness" / "snapshots"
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


if __name__ == "__main__":
    unittest.main()
