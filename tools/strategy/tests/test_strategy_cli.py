import importlib.util
import hashlib
from concurrent.futures import ThreadPoolExecutor
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path
from unittest.mock import patch


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "strategy.py"
SPEC = importlib.util.spec_from_file_location("strategy_cli_under_test", MODULE_PATH)
STRATEGY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(STRATEGY)


def candidate():
    return {
        "candidate_schema_version": 3,
        "strategy_role": "regime_specialist",
        "strategy_id": "tx-test-strategy",
        "version": "0.1.0",
        "stage": "idea",
        "hypothesis": "可驗證假設",
        "falsifiable_claim": "可否證主張",
        "rules": {"signal": "defined"},
        "parameters": {"window": 20},
        "failure_conditions": ["失效"],
        "regime_spec": {
            "id": "tx-daily-two-dimensional",
            "version": "1.0.0",
            "path": "rules/market-regime/tx-daily-1.0.0.yaml",
        },
        "regime_eligibility": {
            "applicable": [{"direction": "Bull"}],
            "prohibited": {"direction": ["Sideway"]},
            "signal_conflict_result": "cash",
            "no_matching_regime_result": "cash",
            "exit_on_regime_change": "next_period_close",
            "minimum_live_market_agent_confidence": 0.7,
        },
    }


def autonomous_candidate():
    value = candidate()
    value.update(
        {
            "candidate_schema_version": 4,
            "strategy_id": "tx-autonomous-carry",
            "engine_id": "tx-directional-carry",
            "research_lineage": {
                "family_id": "tx-carry-family",
                "cycle_id": "research-20260724",
                "hypothesis_fingerprint": "a" * 64,
                "prior_result_access": "full_library_seen",
                "evaluation_use": "prospective_required",
                "trial_declared_before_backtest": True,
            },
            "trial_governance": {
                "ideas_considered": 15,
                "formal_candidates_selected": 2,
                "formal_candidate_rank": 1,
                "family_trial_number": 3,
                "selection_basis": "經濟機制、差異性與 Tool 可執行性",
                "data_reuse_disclosure": "已看過既有家族結果，只能作探索與前瞻觀察。",
            },
            "parameter_constraints": [
                "lower_entry_percentile < lower_exit_percentile < upper_exit_percentile < upper_entry_percentile",
                "lower_entry_percentile + upper_entry_percentile = 1",
                "lower_exit_percentile + upper_exit_percentile = 1",
                "minimum_reference_observations <= reference_observations",
                "minimum_trading_days_to_expiry >= 1",
                "所有滾動分位只使用訊號日前合格觀察",
                "每日只能持有單一明確 near 契約，不以主力契約替換持有契約",
            ],
        }
    )
    return value


class ProvisionalLifecycleTests(unittest.TestCase):
    def setUp(self):
        from tools.ops.tests.test_provisional_paper import candidate as admission_candidate
        from tools.ops.lib.provisional_paper import assess_provisional_admission
        temporary=tempfile.TemporaryDirectory();self.addCleanup(temporary.cleanup);self.root=Path(temporary.name)
        patched=patch.multiple(STRATEGY,ROOT=self.root,LIBRARY=self.root/"strategies/library",STATE_ROOT=self.root/"strategies/state");patched.start();self.addCleanup(patched.stop)
        self.contract=self.write("workspace/research/contract.yaml",{"paper_signal_contract_schema_version":1,"strategy_id":"candidate-a","version":"0.1.0","status":"frozen","product":"TMF","session":"day","exit_schedule":{"primary_flatten_at":"13:43","independent_safety_at":"13:44"},"risk":{"maximum_contracts":1,"protective_stop_points":380,"stress_cost_buffer_twd":160,"maximum_planned_loss_twd":3960,"absolute_paper_cap_twd":4000,"simulation":True,"live_effect":"none"}})
        contract=json.loads((self.root/self.contract["path"]).read_bytes());contract["signal"]={"maximum_directional_gap_return":0.1};self.contract=self.write(self.contract["path"],contract)
        hypothesis=self.write("workspace/research/hypothesis.yaml",{"hypothesis_id":"tmf-sector-test-hypothesis","engine_id":"tmf-sector-test","version":"0.1.0","status":"frozen","market":{"product":"TMF","session":"day"},"parameters":{"reference_observations":252,"lower_percentile":0.2,"protective_stop_points":380,"force_flat_at":"13:43"}})
        self.evidence=self.write("workspace/research/evidence.yaml",{"environment":"aws_development","integrity":{"data_integrity_passed":True},"frozen_subject":{"hypothesis":hypothesis["path"],"hypothesis_sha256":hypothesis["sha256"]},"baseline":{"cost_points_per_side":6,"metrics":{"round_trips":9,"net_pnl_points":100}},"stress":{"cost_points_per_side":8,"metrics":{"round_trips":9,"net_pnl_points":60,"net_without_largest_winner_points":10}}})
        config=self.write("workspace/research/config.yaml",{"status":"frozen","engine_id":"tmf-sector-test","product":"TMF","session":"day","protective_stop_points":380,"cost_points_per_side":6,"earlier_exit_at":"13:43"})
        source=admission_candidate(frozen_planned_loss_twd=3960,aws_development_evidence_reference=self.evidence,data_contract_reference=self.contract,paper_signal_config_reference=config,frozen_contract_sha256=self.contract["sha256"])
        source_ref=self.write("workspace/research/candidate.yaml",source)
        self.admission=self.write("workspace/validation/provisional-paper/candidate.json",{"provisional_paper_admission_schema_version":1,"candidate_source":source_ref,"assessment":assess_provisional_admission(source),"paper_activated":False,"risk_approved":False,"broker_authorized":False,"live_effect":"none"})
        self.library_path="strategies/library/candidate-a/0.1.0.yaml"
        self.library={"candidate":{"strategy_id":"candidate-a","version":"0.1.0","engine_id":"tmf-sector-test","market":{"product":"TMF","session":"day"},"parameters":{"protective_stop_points":380,"force_flat_at":"13:43"},"cost_assumption":{"points_per_side":6,"stress_points_per_side":8},"research_lineage":{"hypothesis_fingerprint":hypothesis["sha256"]},"provisional_paper_admission":self.admission}}
        self.library["candidate"]["parameters"].update(reference_observations=252,lower_percentile=0.2,maximum_directional_gap_return=0.1)
        self.library["candidate"]["research_lineage"]["hypothesis_id"]="tmf-sector-test-hypothesis"
        self.library["candidate"]["regime_eligibility"]={"minimum_live_market_agent_confidence":0.7}
        self.write(self.library_path,self.library)
        self.state_path="strategies/state/candidate-a/0.1.0.json"
        self.write(self.state_path,{"strategy_id":"candidate-a","version":"0.1.0","stage":"idea","history":[]})
        self.args=Namespace(id="candidate-a",version="0.1.0",admission=self.admission["path"],dry_run=False)
    def write(self,path,value):
        target=self.root/path;target.parent.mkdir(parents=True,exist_ok=True);raw=(json.dumps(value,sort_keys=True)+"\n").encode();target.write_bytes(raw)
        return {"path":path,"sha256":hashlib.sha256(raw).hexdigest()}
    def test_admission_is_dry_run_safe_idempotent_and_does_not_activate(self):
        before=(self.root/self.state_path).read_bytes();self.args.dry_run=True
        STRATEGY.command_admit_provisional(self.args);self.assertEqual((self.root/self.state_path).read_bytes(),before)
        self.args.dry_run=False;first,code=STRATEGY.command_admit_provisional(self.args);self.assertEqual(code,0)
        changed=(self.root/self.state_path).read_bytes();second,_=STRATEGY.command_admit_provisional(self.args)
        self.assertEqual((self.root/self.state_path).read_bytes(),changed);self.assertTrue(second["data"]["replayed"])
        value=json.loads(changed);self.assertEqual(value["stage"],"provisional_paper");self.assertEqual(len(value["history"]),1)
        self.assertFalse(value["paper_activated"]);self.assertFalse(value["live_eligible"]);self.assertFalse(value["qualification_authority"])

    def test_frozen_research_execution_contract_does_not_inherit_the_b_gap_filter(self):
        from tools.ops.lib.provisional_paper import assess_provisional_admission
        self.args.dry_run=True
        evidence=json.loads((self.root/self.evidence["path"]).read_bytes())
        hyp_path=evidence["frozen_subject"]["hypothesis"]
        hypothesis=json.loads((self.root/hyp_path).read_bytes())
        hypothesis["engine_id"]="tmf-government-bank-support-paper"
        hypothesis["parameters"]={"source_product":"TX","regime_direction":"Sideway"}
        execution={"product":"TMF","session":"day","maximum_contracts":1,"entry_at":"08:47","exit_at":"13:43","protective_stop_points":380,"stress_round_trip_cost_twd":160,"maximum_planned_loss_twd":3960}
        hypothesis["execution_contract"]=execution
        hyp_ref=self.write(hyp_path,hypothesis)
        evidence["frozen_subject"]["hypothesis_sha256"]=hyp_ref["sha256"]
        config_ref=self.write("workspace/research/config.yaml",{"engine_id":hypothesis["engine_id"],"status":"frozen","product":"TMF","session":"day","cost_points_per_side":6})
        contract=json.loads((self.root/self.contract["path"]).read_bytes())
        contract.update(paper_signal_contract_schema_version=2,execution_hypothesis_reference=hyp_ref,signal={"opening_gap_filter":"none"})
        contract_ref=self.write(self.contract["path"],contract)
        source=json.loads((self.root/"workspace/research/candidate.yaml").read_bytes())
        source.update(data_contract_reference=contract_ref,frozen_contract_sha256=contract_ref["sha256"],paper_signal_config_reference=config_ref,aws_development_evidence_reference=self.write(self.evidence["path"],evidence))
        source_ref=self.write("workspace/research/candidate.yaml",source)
        artifact=json.loads((self.root/self.admission["path"]).read_bytes())
        artifact.update(candidate_source=source_ref,assessment=assess_provisional_admission(source))
        defined=self.library["candidate"]
        defined.update(engine_id=hypothesis["engine_id"],parameters=dict(hypothesis["parameters"]),execution_contract=execution,provisional_paper_admission=self.write(self.admission["path"],artifact))
        defined["research_lineage"]["hypothesis_fingerprint"]=hyp_ref["sha256"]
        self.write(self.library_path,self.library)
        _,code=STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(code,0)
        defined["parameters"]["maximum_directional_gap_return"]=0.1
        self.write(self.library_path,self.library)
        with self.assertRaises(STRATEGY.CliError) as caught: STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(caught.exception.error_code,"provisional_signal_contract_mismatch")
    def test_paper_host_development_rerun_is_admitted_and_bound_to_its_environment(self):
        # Since 2026-10-22 the frozen rerun runs in the Paper host's Development
        # environment; its evidence names that environment and its own reference.
        from tools.ops.lib.provisional_paper import assess_provisional_admission
        self.args.dry_run=True
        evidence=json.loads((self.root/self.evidence["path"]).read_bytes())
        source=json.loads((self.root/"workspace/research/candidate.yaml").read_bytes())
        source.pop("aws_development_evidence_reference")
        source["evidence_environment"]="development"
        def publish(environment):
            evidence["environment"]=environment
            source["development_evidence_reference"]=self.write(self.evidence["path"],evidence)
            source_ref=self.write("workspace/research/candidate.yaml",source)
            artifact=json.loads((self.root/self.admission["path"]).read_bytes())
            artifact.update(candidate_source=source_ref,assessment=assess_provisional_admission(source))
            self.library["candidate"]["provisional_paper_admission"]=self.write(self.admission["path"],artifact)
            self.write(self.library_path,self.library)
        publish("development")
        result,code=STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(code,0);self.assertEqual(result["data"]["stage"],"provisional_paper")
        publish("aws_development")
        with self.assertRaises(STRATEGY.CliError) as caught: STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(caught.exception.error_code,"provisional_frozen_evidence_mismatch")
    def test_multi_day_lane_admission_binds_holding_stop_and_threshold(self):
        # The first multi-day lane strategy (E1 turn-of-month long) admits through
        # contract schema 3: the frozen hypothesis `execution` block, the Candidate's
        # multi_day declaration, the contract's holding block and the assessment all
        # state one holding window, one stop and one weekend/overnight exposure.
        from tools.ops.lib.provisional_paper import assess_provisional_admission
        from tools.ops.tests.test_provisional_paper import multi_day_candidate
        self.args.dry_run=True
        parameters={"event_family":"turn_of_month","direction":"long","entry_day":"last_trading_day_of_month","exit_trading_day_of_next_month":3,"protective_stop_points":380,"minimum_trading_days_to_expiry":3}
        hypothesis={"hypothesis_id":"tmf-turn-of-month-long","engine_id":"tx-daily-event-multiday","version":"0.1.0","status":"frozen","regime_gate":"none","market":{"product":"TMF","session":"day"},"parameters":parameters,"execution":{"entry":"day_session_open_of_last_trading_day","exit":"day_session_close_of_third_trading_day_of_next_month","maximum_contracts":1}}
        hyp_ref=self.write("workspace/research/hypothesis.yaml",hypothesis)
        evidence={"environment":"development","integrity":{"data_integrity_passed":True},"frozen_subject":{"hypothesis":hyp_ref["path"],"hypothesis_sha256":hyp_ref["sha256"]},"baseline":{"cost_points_per_side":6,"metrics":{"round_trips":27,"net_pnl_points":4131}},"stress":{"cost_points_per_side":8,"metrics":{"round_trips":27,"net_pnl_points":4023,"net_without_largest_winner_points":1774}}}
        evidence_ref=self.write(self.evidence["path"],evidence)
        config_ref=self.write("workspace/research/config.yaml",{"engine_id":"tx-daily-event-multiday","status":"frozen","product":"TMF","session":"day","cost_points_per_side":6,**parameters})
        holding={"maximum_trading_days":4,"weekend_holding":True,"weekend_stress_loss_twd":17130,"overnight_stress_twd":17130,"regime_policy":"ignore_after_entry","roll_allowed":False}
        contract={"paper_signal_contract_schema_version":3,"strategy_id":"candidate-a","version":"0.1.0","status":"frozen","product":"TMF","session":"day","lane":"multi_day","execution_hypothesis_reference":hyp_ref,"holding":holding,"exit_schedule":dict(STRATEGY.MULTI_DAY_EXIT_SCHEDULE),"risk":{"maximum_contracts":1,"protective_stop_points":380,"stress_cost_buffer_twd":160,"maximum_planned_loss_twd":3960,"absolute_paper_cap_twd":4000,"regime_confidence_threshold":0.6,"simulation":True,"live_effect":"none"}}
        def publish(contract,library_candidate):
            contract_ref=self.write(self.contract["path"],contract)
            source=multi_day_candidate(strategy_id="candidate-a",evidence_environment="development",development_evidence_reference=evidence_ref,data_contract_reference=contract_ref,paper_signal_config_reference=config_ref,frozen_contract_sha256=contract_ref["sha256"],normal_cost_net_twd=41310,stress_cost_net_twd=40230,net_without_largest_winner_twd=17740)
            source.pop("aws_development_evidence_reference")
            source_ref=self.write("workspace/research/candidate.yaml",source)
            artifact={"provisional_paper_admission_schema_version":1,"candidate_source":source_ref,"assessment":assess_provisional_admission(source),"paper_activated":False,"risk_approved":False,"broker_authorized":False,"live_effect":"none"}
            library_candidate["provisional_paper_admission"]=self.write(self.admission["path"],artifact)
            self.write(self.library_path,{"candidate":library_candidate})
        declaration={"maximum_holding_trading_days":4,"weekend_holding":True,"weekend_stress_loss_twd":17130,"overnight_stress_twd":17130,"regime_policy":"ignore_after_entry","roll_allowed":False}
        def library():
            return {"strategy_id":"candidate-a","version":"0.1.0","engine_id":"tx-daily-event-multiday","market":{"product":"TMF","session":"day","lane":"multi_day"},"parameters":dict(parameters),"multi_day":dict(declaration),"cost_assumption":{"points_per_side":6,"stress_points_per_side":8},"research_lineage":{"hypothesis_fingerprint":hyp_ref["sha256"],"hypothesis_id":"tmf-turn-of-month-long"},"regime_eligibility":{"minimum_live_market_agent_confidence":0.6}}
        publish(contract,library())
        result,code=STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(code,0);self.assertEqual(result["data"]["stage"],"provisional_paper")
        shorter=library();shorter["multi_day"]["maximum_holding_trading_days"]=3
        publish(contract,shorter)
        with self.assertRaises(STRATEGY.CliError) as caught: STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(caught.exception.error_code,"provisional_signal_contract_mismatch")
        loose=json.loads(json.dumps(contract));loose["risk"]["regime_confidence_threshold"]=0.5
        publish(loose,library())
        with self.assertRaises(STRATEGY.CliError) as caught: STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(caught.exception.error_code,"provisional_signal_contract_mismatch")
        day_exit=json.loads(json.dumps(contract));day_exit["exit_schedule"]={"primary_flatten_at":"13:43","independent_safety_at":"13:44"}
        publish(day_exit,library())
        with self.assertRaises(STRATEGY.CliError) as caught: STRATEGY.command_admit_provisional(self.args)
        self.assertEqual(caught.exception.error_code,"provisional_signal_contract_mismatch")
    def test_zero_event_aws_evidence_is_distinct_from_a_missing_metric(self):
        from tools.ops.lib.provisional_paper import assess_provisional_admission
        self.args.dry_run=True
        evidence=json.loads((self.root/self.evidence["path"]).read_bytes())
        evidence["baseline"]["metrics"]={"round_trips":0,"net_pnl_points":0}
        evidence["stress"]["metrics"]={"round_trips":0,"net_pnl_points":0,"net_without_largest_winner_points":None}
        source=json.loads((self.root/"workspace/research/candidate.yaml").read_bytes())
        source.update(complete_round_trips=0,normal_cost_net_twd=0,stress_cost_net_twd=0,net_without_largest_winner_twd=None,evidence_gaps=[])
        for invalid in (None,"missing_net","bool_trades"):
            evidence["stress"]["metrics"]={"round_trips":0,"net_pnl_points":0,"net_without_largest_winner_points":None}
            if invalid=="missing_net": del evidence["stress"]["metrics"]["net_pnl_points"]
            if invalid=="bool_trades": evidence["stress"]["metrics"]["round_trips"]=False
            source["aws_development_evidence_reference"]=self.write(self.evidence["path"],evidence)
            source_ref=self.write("workspace/research/candidate.yaml",source)
            artifact=json.loads((self.root/self.admission["path"]).read_bytes())
            artifact.update(candidate_source=source_ref,assessment=assess_provisional_admission(source))
            self.library["candidate"]["provisional_paper_admission"]=self.write(self.admission["path"],artifact)
            self.write(self.library_path,self.library)
            if invalid is not None:
                with self.assertRaises(STRATEGY.CliError) as caught: STRATEGY.command_admit_provisional(self.args)
                self.assertEqual(caught.exception.error_code,"provisional_frozen_evidence_mismatch")
            else:
                _,code=STRATEGY.command_admit_provisional(self.args)
                self.assertEqual(code,0)
    def test_admission_cannot_replace_operational_or_live_strategy(self):
        for stage in ("experimental_paper","paper","live","suspended"):
            self.write(self.state_path,{"strategy_id":"candidate-a","version":"0.1.0","stage":stage,"history":[]})
            before=(self.root/self.state_path).read_bytes()
            with self.assertRaises(STRATEGY.CliError):STRATEGY.command_admit_provisional(self.args)
            self.assertEqual((self.root/self.state_path).read_bytes(),before)
    def test_admission_rejects_rehashed_self_claimed_assessment(self):
        artifact=json.loads((self.root/self.admission["path"]).read_bytes());artifact["assessment"]["stress_cost_net_twd"]+=1
        self.library["candidate"]["provisional_paper_admission"]=self.write(self.admission["path"],artifact);self.write(self.library_path,self.library)
        with self.assertRaises(STRATEGY.CliError):STRATEGY.command_admit_provisional(self.args)
    def test_admission_rejects_evidence_drift_and_cross_candidate(self):
        (self.root/self.evidence["path"]).write_text("environment: local\n",encoding="utf-8")
        with self.assertRaises(STRATEGY.CliError):STRATEGY.command_admit_provisional(self.args)
        self.library["candidate"]["market"]["product"]="TX";self.write(self.library_path,self.library)
        with self.assertRaises(STRATEGY.CliError):STRATEGY.command_admit_provisional(self.args)

    def test_validation_rejections_cannot_be_readmitted(self):
        for rejection in ({"validation_status":"rejected"},{"validation_status":"needs_revision"},{"integrity_rejected_before_backtested":True}):
            self.write(self.state_path,{"strategy_id":"candidate-a","version":"0.1.0","stage":"idea","history":[],**rejection})
            with self.assertRaises(STRATEGY.CliError) as caught:STRATEGY.command_admit_provisional(self.args)
            self.assertEqual(caught.exception.error_code,"provisional_validation_rejected")

    def test_admitted_provisional_strategy_can_be_suspended_out_of_the_roster(self):
        STRATEGY.command_admit_provisional(self.args)
        payload,code=STRATEGY.command_deactivate_experimental(Namespace(id="candidate-a",version="0.1.0",to="suspended",reason="資料來源停訂，無法產生訊號。",dry_run=False))
        self.assertEqual(code,0);self.assertEqual(payload["data"]["stage"],"suspended")
        value=json.loads((self.root/self.state_path).read_bytes())
        self.assertEqual(value["stage"],"suspended");self.assertFalse(value["portfolio_eligible"]);self.assertFalse(value["live_eligible"])
        self.assertEqual(value["history"][-1]["from"],"provisional_paper");self.assertEqual(value["history"][-1]["event"],"provisional_paper_suspended")
        self.assertEqual(value["provisional_paper_admission"],self.admission)
        with self.assertRaises(STRATEGY.CliError) as caught:
            STRATEGY.command_deactivate_experimental(Namespace(id="candidate-a",version="0.1.0",to="retired",reason="資料來源停訂，無法產生訊號。",dry_run=False))
        self.assertEqual(caught.exception.error_code,"experimental_stage_invalid")

    def test_other_lifecycle_writers_cannot_interleave_admission(self):
        def attempt(function):
            try:function(self.args)
            except STRATEGY.CliError as exc:return exc.error_code
            return "unexpected_success"
        with STRATEGY.strategy_state_lock("candidate-a","0.1.0"):
            with ThreadPoolExecutor(max_workers=1) as pool:
                for function in (STRATEGY.command_admit_provisional,STRATEGY.command_record_validation,STRATEGY.command_deactivate_experimental):
                    self.assertEqual(pool.submit(attempt,function).result(timeout=3),"strategy_state_busy")
        self.assertEqual(json.loads((self.root/self.state_path).read_bytes())["stage"],"idea")

    def test_admission_rejects_different_cost_exit_or_hypothesis(self):
        for mutate in (lambda c:c["cost_assumption"].update(stress_points_per_side=9),lambda c:c["parameters"].update(force_flat_at="13:45"),lambda c:c["parameters"].update(lower_percentile=0.25),lambda c:c["parameters"].update(reference_observations=200),lambda c:c["research_lineage"].update(hypothesis_id="another-hypothesis"),lambda c:c["research_lineage"].update(hypothesis_fingerprint="b"*64)):
            original=json.loads(json.dumps(self.library));mutate(self.library["candidate"]);self.write(self.library_path,self.library)
            with self.assertRaises(STRATEGY.CliError):STRATEGY.command_admit_provisional(self.args)
            self.library=original

    def test_register_locks_and_writes_the_same_source_snapshot(self):
        first=candidate();second={**first,"strategy_id":"tx-another-strategy"}
        with patch.object(STRATEGY,"load_yaml",side_effect=[(first,self.root/"candidate.yaml","a"*64),(second,self.root/"candidate.yaml","b"*64)]) as reader:
            STRATEGY.command_register(Namespace(file="unused"))
        self.assertEqual(reader.call_count,1)
        self.assertTrue((self.root/"strategies/state/tx-test-strategy/0.1.0.json").is_file())
        self.assertFalse((self.root/"strategies/state/tx-another-strategy/0.1.0.json").exists())


class CandidateSchemaTests(unittest.TestCase):
    def test_research_disposition_preserves_lifecycle_and_detects_source_drift(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            library = root / "strategies/library/tx-test-strategy/0.1.0.yaml"
            state = root / "strategies/state/tx-test-strategy/0.1.0.json"
            evidence = root / "workspace/research/cycles/test/conclusion.yaml"
            for path in (library, state, evidence):
                path.parent.mkdir(parents=True, exist_ok=True)
            library.write_text(json.dumps({"candidate":candidate()}), encoding="utf-8")
            original = {"stage":"backtested","history":[],"portfolio_eligible":False,"live_eligible":False}
            state.write_text(json.dumps(original), encoding="utf-8")
            evidence.write_text("decision: rejected\n", encoding="utf-8")
            args = Namespace(id="tx-test-strategy",version="0.1.0",status="retired",reason="原凍結規則成本後已失敗",evidence=evidence.relative_to(root).as_posix(),dry_run=True)
            with patch.multiple(STRATEGY,ROOT=root,LIBRARY=root/"strategies/library",STATE_ROOT=root/"strategies/state"):
                STRATEGY.command_research_disposition(args)
                self.assertEqual(json.loads(state.read_text()), original)
                args.dry_run=False
                STRATEGY.command_research_disposition(args)
                _, code = STRATEGY.command_research_disposition(args)
                recorded = json.loads(state.read_text(encoding="utf-8"))
                self.assertEqual(code,0)
                self.assertEqual(recorded["stage"],"backtested")
                self.assertFalse(recorded["portfolio_eligible"])
                self.assertEqual(len(recorded["history"]),1)
                self.assertEqual(STRATEGY.verified_research_disposition(recorded)["status"],"retired")
                evidence.write_text("decision: changed\n",encoding="utf-8")
                self.assertEqual(STRATEGY.verified_research_disposition(recorded)["status"],"unknown")

    def test_research_disposition_cannot_change_an_operational_strategy(self):
        with tempfile.TemporaryDirectory() as temporary:
            root=Path(temporary)
            path=root/"tx-test-strategy/0.1.0.json"
            path.parent.mkdir(parents=True)
            before=json.dumps({"stage":"experimental_paper","portfolio_eligible":True})
            path.write_text(before,encoding="utf-8")
            args=Namespace(id="tx-test-strategy",version="0.1.0",status="retired",reason="研究整理不能變更營運策略",evidence="unused",dry_run=False)
            with patch.object(STRATEGY,"STATE_ROOT",root),patch.object(STRATEGY,"get_registered",return_value=({},path,"")):
                with self.assertRaises(STRATEGY.CliError): STRATEGY.command_research_disposition(args)
            self.assertEqual(path.read_text(),before)

    def test_securities_lending_fee_candidate_accepts_exact_coverage_evidence(self):
        candidate_path = (
            STRATEGY.ROOT
            / "workspace"
            / "research"
            / "cycles"
            / "research-20260826-finmind-securities-lending-fee-crowding"
            / "candidates"
            / "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-0.1.0.yaml"
        )
        value, _, _ = STRATEGY.load_yaml(str(candidate_path))

        profile = STRATEGY.research_coverage_profile(value)
        STRATEGY.verify_research_coverage(value)

        self.assertEqual(
            profile["engine_id"],
            "tx-taiwan-securities-lending-fee-crowding-sideway-rebound-intraday",
        )
        self.assertEqual(profile["event_filter"]["minimum_long_events"], 100)
    def test_schema_v5_accepts_registered_sector_five_day_leadership_engine_before_evidence(self):
        value = autonomous_candidate()
        value.update(
            {
                "candidate_schema_version": 5,
                "engine_id": "tx-twse-sector-five-day-leadership-sideway-continuation-intraday",
                "market": {"product": "TX"},
                "research_coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "event_filter": {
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
                        "minimum_total_events": 120,
                        "minimum_long_events": 30,
                        "minimum_short_events": 30,
                        "minimum_recent_window_events": {
                            "recent_oos_1": 40,
                            "recent_oos_2": 40,
                        },
                        "recent_windows": [
                            {"name": "recent_oos_1", "start": "2021-01-11", "end": "2022-12-30"},
                            {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
                        ],
                    },
                },
            }
        )

        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)

        self.assertEqual(error.exception.error_code, "research_coverage_evidence_missing")

    def test_evaluate_requests_prospective_extension_only_for_operational_purpose(self):
        originals = {
            "get_registered": STRATEGY.get_registered,
            "load_state": STRATEGY.load_state,
            "state_path": STRATEGY.state_path,
            "load_regime_artifact": STRATEGY.load_regime_artifact,
            "SIGNAL_ROOT": STRATEGY.SIGNAL_ROOT,
            "subprocess_run": STRATEGY.subprocess.run,
        }
        captured_commands = []
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            strategy_path = root / "strategy.yaml"
            state_path = root / "state.json"
            regime_path = root / "regime.json"
            strategy_path.write_text("strategy", encoding="utf-8")
            state_path.write_text("state", encoding="utf-8")
            regime_path.write_text("regime", encoding="utf-8")
            registration = {
                "candidate": {
                    "regime_eligibility": {
                        "applicable": [
                            {
                                "direction": "Bull",
                                "volatility": ["Normal"],
                                "allowed_positions": ["long"],
                            }
                        ],
                        "minimum_live_market_agent_confidence": 0.7,
                    }
                }
            }
            STRATEGY.get_registered = lambda *_args: (
                registration,
                strategy_path,
                "strategy-hash",
            )
            STRATEGY.load_state = lambda *_args: {
                "stage": "experimental_paper",
                "portfolio_eligible": True,
            }
            STRATEGY.state_path = lambda *_args: state_path
            STRATEGY.load_regime_artifact = lambda *_args: (
                {
                    "direction": "Bull",
                    "volatility": "Normal",
                    "confidence": 0.9,
                },
                regime_path,
                "regime-hash",
            )
            STRATEGY.SIGNAL_ROOT = root / "signals"

            def fake_run(command, **_kwargs):
                captured_commands.append(command)
                operational = "--allow-prospective-as-of" in command

                class Completed:
                    returncode = 0
                    stdout = json.dumps(
                        {
                            "status": "ok",
                            "data": {
                                "signal": {
                                    "as_of": "2026-07-27",
                                    "raw_signal": "long",
                                    "opening_gap_guard": {
                                        "execution_date": "2026-07-27",
                                        "contract": "202608",
                                        "prior_close": 45000.0,
                                        "maximum_directional_gap_return": 0.01,
                                    },
                                    "protective_stop_distance_points": 250.0,
                                },
                                "signal_window": {
                                    "config_start_date": "2024-07-29",
                                    "config_end_date": "2026-07-24",
                                    "as_of": "2026-07-27",
                                    "prospective_extension_requested": operational,
                                    "prospective_extension_used": operational,
                                    "historical_config_unchanged": True,
                                    "market_data_cutoff": "2026-07-27",
                                },
                            },
                            "evidence": [],
                            "warnings": [],
                        }
                    )

                return Completed()

            STRATEGY.subprocess.run = fake_run
            try:
                paper_payload, paper_code = STRATEGY.command_evaluate(
                    Namespace(
                        id="tmf-prior-day-carry-intraday",
                        version="0.1.0",
                        data="TMF",
                        config="frozen.yaml",
                        as_of="2026-07-27",
                        purpose="paper",
                        market_regime=str(regime_path),
                        dry_run=True,
                    )
                )
                research_payload, research_code = STRATEGY.command_evaluate(
                    Namespace(
                        id="tmf-prior-day-carry-intraday",
                        version="0.1.0",
                        data="TMF",
                        config="frozen.yaml",
                        as_of="2026-07-27",
                        purpose="research",
                        market_regime=None,
                        dry_run=True,
                    )
                )
            finally:
                STRATEGY.get_registered = originals["get_registered"]
                STRATEGY.load_state = originals["load_state"]
                STRATEGY.state_path = originals["state_path"]
                STRATEGY.load_regime_artifact = originals[
                    "load_regime_artifact"
                ]
                STRATEGY.SIGNAL_ROOT = originals["SIGNAL_ROOT"]
                STRATEGY.subprocess.run = originals["subprocess_run"]
        self.assertEqual(paper_code, 0)
        self.assertEqual(research_code, 0)
        self.assertIn("--allow-prospective-as-of", captured_commands[0])
        self.assertNotIn("--allow-prospective-as-of", captured_commands[1])
        self.assertTrue(
            paper_payload["data"]["signal_runtime_window"][
                "prospective_extension_used"
            ]
        )
        self.assertTrue(
            research_payload["data"]["signal_runtime_window"][
                "historical_config_unchanged"
            ]
        )
        self.assertFalse(
            research_payload["data"]["signal_runtime_window"][
                "prospective_extension_requested"
            ]
        )
        self.assertFalse(
            research_payload["data"]["signal_runtime_window"][
                "prospective_extension_used"
            ]
        )
        self.assertEqual(
            paper_payload["data"]["opening_gap_guard"]["contract"],
            "202608",
        )
        self.assertEqual(
            paper_payload["data"]["protective_stop_distance_points"],
            250.0,
        )

    def test_evaluate_artifact_hash_is_identical_across_fresh_signal_roots(self):
        """The proposer and the Decision receiver evaluate in separate containers,
        each with an empty workspace/signals; the recorded intent is accepted only
        when both artifacts hash the same, so nothing time-dependent may be written."""
        originals = {
            "get_registered": STRATEGY.get_registered,
            "load_state": STRATEGY.load_state,
            "state_path": STRATEGY.state_path,
            "load_regime_artifact": STRATEGY.load_regime_artifact,
            "SIGNAL_ROOT": STRATEGY.SIGNAL_ROOT,
            "subprocess_run": STRATEGY.subprocess.run,
            "now": STRATEGY.now,
        }
        ticks = iter(range(1, 60))
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            strategy_path = root / "strategy.yaml"
            state_path = root / "state.json"
            regime_path = root / "regime.json"
            strategy_path.write_text("strategy", encoding="utf-8")
            state_path.write_text("state", encoding="utf-8")
            regime_path.write_text("regime", encoding="utf-8")
            registration = {"candidate": {"regime_eligibility": {"applicable": [{"direction": "Bull", "volatility": ["Normal"], "allowed_positions": ["long"]}], "minimum_live_market_agent_confidence": 0.7}}}
            STRATEGY.get_registered = lambda *_args: (registration, strategy_path, "strategy-hash")
            STRATEGY.load_state = lambda *_args: {"stage": "experimental_paper", "portfolio_eligible": True}
            STRATEGY.state_path = lambda *_args: state_path
            STRATEGY.load_regime_artifact = lambda *_args: ({"direction": "Bull", "volatility": "Normal", "confidence": 0.9}, regime_path, "regime-hash")
            STRATEGY.now = lambda: "2026-11-09T08:15:%02d+08:00" % next(ticks)

            def fake_run(command, **_kwargs):
                class Completed:
                    returncode = 0
                    stdout = json.dumps({"status": "ok", "data": {"signal": {"as_of": "2026-11-09", "raw_signal": "long", "execution_binding": {"execution_date": "2026-11-09", "contract": "202611"}, "protective_stop_distance_points": 380.0}, "signal_window": {"config_start_date": "2024-07-29", "config_end_date": "2026-11-06", "as_of": "2026-11-09", "prospective_extension_requested": True, "prospective_extension_used": True, "historical_config_unchanged": True, "market_data_cutoff": "2026-11-09"}}, "evidence": [], "warnings": []})

                return Completed()

            STRATEGY.subprocess.run = fake_run
            try:
                results = []
                for container in ("proposer", "receiver"):
                    STRATEGY.SIGNAL_ROOT = root / container / "signals"
                    payload, code = STRATEGY.command_evaluate(Namespace(id="tmf-three-down-days-long", version="0.1.0", data="TMF", config="frozen.yaml", as_of="2026-11-09", purpose="paper", market_regime=str(regime_path), dry_run=False))
                    self.assertEqual(code, 0)
                    results.append(payload["data"])
            finally:
                for name, value in originals.items():
                    if name == "subprocess_run":
                        STRATEGY.subprocess.run = value
                    else:
                        setattr(STRATEGY, name, value)
            proposer, receiver = results
            self.assertEqual(proposer["signal_id"], receiver["signal_id"])
            self.assertEqual(proposer["sha256"], receiver["sha256"])
            self.assertNotEqual(proposer["artifact"], receiver["artifact"])
            artifact = json.loads(Path(proposer["artifact"]).read_text(encoding="utf-8"))
            self.assertNotIn("created_at", artifact)
            self.assertEqual(artifact["effective_signal"], "long")

    def test_regime_gate_requires_confidence_and_allowed_position(self):
        value = candidate()
        value["regime_eligibility"]["applicable"][0].update(
            {
                "volatility": ["Normal"],
                "allowed_positions": ["long"],
            }
        )
        allowed, reason = STRATEGY.regime_allows_signal(
            value,
            {
                "direction": "Bull",
                "volatility": "Normal",
                "confidence": 0.8,
            },
            "long",
        )
        self.assertTrue(allowed)
        self.assertEqual(reason, "market_regime_applicable")
        denied, denied_reason = STRATEGY.regime_allows_signal(
            value,
            {
                "direction": "Bull",
                "volatility": "Normal",
                "confidence": 0.6,
            },
            "long",
        )
        self.assertFalse(denied)
        self.assertEqual(denied_reason, "market_regime_confidence_below_minimum")

    def test_schema_v3_accepts_complete_regime_governance(self):
        self.assertEqual(
            STRATEGY.validate(candidate()),
            ("tx-test-strategy", "0.1.0"),
        )

    def test_schema_v3_rejects_missing_cash_fallback(self):
        value = candidate()
        value["regime_eligibility"]["no_matching_regime_result"] = "trade"
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "cash_fallback_required")

    def test_schema_v3_rejects_missing_strategy_role(self):
        value = candidate()
        value.pop("strategy_role")
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "strategy_role_invalid")

    def test_schema_v4_accepts_bounded_autonomous_research_lineage(self):
        self.assertEqual(
            STRATEGY.validate(autonomous_candidate()),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_rejects_more_than_two_formal_candidates(self):
        value = autonomous_candidate()
        value["trial_governance"]["formal_candidates_selected"] = 3
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "trial_governance_invalid")

    def test_schema_v5_requires_hash_bound_coverage_evidence_before_register(self):
        original_root = STRATEGY.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            value = autonomous_candidate()
            value.update(
                {
                    "candidate_schema_version": 5,
                    "market": {"product": "TMF"},
                    "research_coverage": {
                        "minimum_eligible_regime_observations": 12,
                    },
                }
            )
            with self.assertRaises(STRATEGY.CliError) as missing:
                STRATEGY.validate(value)
            self.assertEqual(
                missing.exception.error_code,
                "research_coverage_evidence_missing",
            )
            profile = STRATEGY.research_coverage_profile(value)
            artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": profile,
                "candidate_coverage_profile_sha256": STRATEGY.canonical_sha256(profile),
                "coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "eligible_regime_observations": 12,
                },
                "backtest_executed": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "strategy_registered": False,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
                "lifecycle_effect": "none",
            }
            path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            try:
                self.assertEqual(
                    STRATEGY.validate(value),
                    ("tx-autonomous-carry", "0.1.0"),
                )
                value["research_coverage"]["minimum_eligible_regime_observations"] = 13
                with self.assertRaises(STRATEGY.CliError) as mismatch:
                    STRATEGY.validate(value)
                self.assertEqual(
                    mismatch.exception.error_code,
                    "research_coverage_evidence_invalid",
                )
            finally:
                STRATEGY.ROOT = original_root

    def test_schema_v5_accepts_hash_bound_night_session_intersection_coverage(self):
        original_root = STRATEGY.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            value = autonomous_candidate()
            value.update(
                {
                    "candidate_schema_version": 5,
                    "engine_id": "tx-day-price-shock-night-reversal",
                    "market": {"product": "TMF"},
                    "research_coverage": {
                        "minimum_eligible_regime_observations": 12,
                        "session_intersection": {
                            "signal_session": "day",
                            "execution_session": "night",
                            "contract_identity": "same_explicit_near_contract",
                            "required_execution_prices": ["open", "close"],
                            "position_after_session_close": 0,
                        },
                    },
                }
            )
            profile = STRATEGY.research_coverage_profile(value)
            artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": profile,
                "candidate_coverage_profile_sha256": STRATEGY.canonical_sha256(profile),
                "coverage": {
                    "minimum_eligible_regime_observations": 12,
                    "eligible_regime_observations": 12,
                    "session_intersection_observations": 12,
                },
                "backtest_executed": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "strategy_registered": False,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
                "lifecycle_effect": "none",
            }
            path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            try:
                STRATEGY.verify_research_coverage(value)
                artifact["coverage"]["session_intersection_observations"] = 11
                path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
                value["research_coverage"]["evidence"]["sha256"] = (
                    STRATEGY.hashlib.sha256(path.read_bytes()).hexdigest()
                )
                with self.assertRaises(STRATEGY.CliError) as invalid:
                    STRATEGY.verify_research_coverage(value)
                self.assertEqual(
                    invalid.exception.error_code,
                    "research_coverage_evidence_invalid",
                )
            finally:
                STRATEGY.ROOT = original_root

    def test_schema_v5_accepts_hash_bound_institutional_disagreement_coverage_only_engine(self):
        original_root = STRATEGY.ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            value = autonomous_candidate()
            value.update(
                {
                    "candidate_schema_version": 5,
                    "strategy_id": "tx-institutional-disagreement-test",
                    "engine_id": "tx-taiwan-foreign-trust-disagreement-sideway-reversal-intraday",
                    "market": {"product": "TX"},
                    "regime_attribution_lag": "prior_completed_day",
                }
            )
            value["regime_eligibility"] = {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {"direction": ["Bull", "Bear", "uncertain"]},
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
                "exit_on_regime_change": "day_session_close",
                "minimum_live_market_agent_confidence": 0.7,
            }
            event_filter = {
                "institutional_product": "TAIWAN-FOREIGN-TRUST-DISAGREEMENT-BREADTH",
                "disagreement_condition": "disagreement_stock_count > agreement_stock_count",
                "signal_day_tx_return": "nonzero",
                "direction_alignment": "Sideway_reverse_signal_day_return",
                "minimum_long_events": 0,
                "minimum_short_events": 0,
                "minimum_events_each_recent_window": 40,
                "recent_windows": [
                    {"name": "recent_discovery", "start": "2019-01-02", "end": "2022-12-30"},
                    {"name": "recent_validation", "start": "2023-01-03", "end": "2025-08-19"},
                ],
            }
            value["research_coverage"] = {
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
            }
            expected_profile = {
                "research_coverage_schema_version": 1,
                "engine_id": value["engine_id"],
                "product": "TX",
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "regime_eligibility": value["regime_eligibility"],
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
                "regime_attribution_lag": "prior_completed_day",
            }
            artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": expected_profile,
                "candidate_coverage_profile_sha256": STRATEGY.canonical_sha256(expected_profile),
                "coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "eligible_regime_observations": 267,
                },
                "backtest_executed": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "strategy_registered": False,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
                "lifecycle_effect": "none",
            }
            path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(path.read_bytes()).hexdigest(),
            }
            try:
                self.assertEqual(
                    STRATEGY.validate(value),
                    ("tx-institutional-disagreement-test", "0.1.0"),
                )
            finally:
                STRATEGY.ROOT = original_root

    def test_register_accepts_bull_total_turnover_coverage_with_zero_short_and_two_recent_windows(self):
        originals = {
            "ROOT": STRATEGY.ROOT,
            "LIBRARY": STRATEGY.LIBRARY,
            "STATE_ROOT": STRATEGY.STATE_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            value = autonomous_candidate()
            value.update(
                {
                    "candidate_schema_version": 5,
                    "strategy_id": "tx-total-turnover-bull-test",
                    "engine_id": "tx-taiwan-total-turnover-participation-bull-continuation-intraday",
                    "market": {"product": "TX", "session": "day", "frequency": "daily"},
                    "regime_attribution_lag": "prior_completed_day",
                }
            )
            value["regime_eligibility"] = {
                "applicable": [
                    {
                        "direction": "Bull",
                        "volatility": ["Low", "Normal", "High"],
                        "allowed_positions": ["long"],
                    }
                ],
                "prohibited": {
                    "direction": ["Bear", "Sideway", "uncertain"],
                    "volatility": ["uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
                "exit_on_regime_change": "day_session_close",
                "minimum_live_market_agent_confidence": 0.7,
            }
            event_filter = {
                "source_product": "TAIWAN-TOP10-TURNOVER-CONCENTRATION",
                "signal_field": "total_turnover_money_twd",
                "reference_observations": 252,
                "minimum_prior_observations": 126,
                "upper_percentile": 0.70,
                "require_positive_tx_signal_day_open_to_close": True,
                "maximum_calendar_gap_days": 4,
                "direction_alignment": "Bull_positive_long_only",
                "minimum_total_events": 120,
                "minimum_long_events": 120,
                "minimum_short_events": 0,
                "minimum_recent_window_events": {
                    "recent_oos_1": 40,
                    "recent_oos_2": 40,
                },
                "recent_windows": [
                    {"name": "recent_oos_1", "start": "2019-01-02", "end": "2022-12-30"},
                    {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
                ],
            }
            value["research_coverage"] = {
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
            }
            expected_profile = {
                "research_coverage_schema_version": 1,
                "engine_id": value["engine_id"],
                "product": "TX",
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "regime_eligibility": value["regime_eligibility"],
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
                "regime_attribution_lag": "prior_completed_day",
            }
            artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": expected_profile,
                "candidate_coverage_profile_sha256": STRATEGY.canonical_sha256(expected_profile),
                "coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "eligible_regime_observations": 182,
                    "eligible_long_events": 182,
                    "eligible_short_events": 0,
                    "minimum_long_events": 120,
                    "minimum_short_events": 0,
                    "minimum_recent_window_events": {
                        "recent_oos_1": 40,
                        "recent_oos_2": 40,
                    },
                    "recent_window_event_counts": {
                        "recent_oos_1": 90,
                        "recent_oos_2": 92,
                    },
                    "failed_gates": [],
                },
                "backtest_executed": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "strategy_registered": False,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
                "lifecycle_effect": "none",
            }
            coverage_path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            coverage_path.parent.mkdir(parents=True)
            coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
            }
            candidate_path = root / "candidate.yaml"
            candidate_path.write_text(
                STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            try:
                payload, code = STRATEGY.command_register(Namespace(file=str(candidate_path)))
                registration = STRATEGY.yaml.safe_load(
                    Path(payload["data"]["artifact"]).read_text(encoding="utf-8")
                )
                artifact["coverage"]["recent_window_event_counts"]["recent_oos_2"] = 39
                coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
                value["research_coverage"]["evidence"]["sha256"] = (
                    STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest()
                )
                candidate_path.write_text(
                    STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                with self.assertRaises(STRATEGY.CliError) as invalid_window:
                    STRATEGY.command_register(Namespace(file=str(candidate_path)))
            finally:
                for name, original in originals.items():
                    setattr(STRATEGY, name, original)

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["strategy_id"], value["strategy_id"])
        self.assertEqual(payload["data"]["stage"], "idea")
        self.assertEqual(registration["candidate"]["engine_id"], value["engine_id"])
        self.assertEqual(
            registration["candidate"]["research_coverage"]["event_filter"]["minimum_short_events"],
            0,
        )
        self.assertEqual(
            invalid_window.exception.error_code,
            "research_coverage_evidence_invalid",
        )

    def test_register_accepts_exact_sideway_failed_breakout_coverage_and_rejects_shortfall(self):
        originals = {
            "ROOT": STRATEGY.ROOT,
            "LIBRARY": STRATEGY.LIBRARY,
            "STATE_ROOT": STRATEGY.STATE_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            value = autonomous_candidate()
            value.update(
                {
                    "candidate_schema_version": 5,
                    "strategy_id": "tx-sideway-failed-breakout-test",
                    "engine_id": "tx-prior-day-failed-breakout-sideway-reversal-intraday",
                    "market": {"product": "TX", "session": "day", "frequency": "daily"},
                    "regime_attribution_lag": "prior_completed_day",
                }
            )
            value["regime_eligibility"] = {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Low", "Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {
                    "direction": ["Bull", "Bear", "uncertain"],
                    "volatility": ["High", "uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
                "exit_on_regime_change": "day_session_close",
                "minimum_live_market_agent_confidence": 0.7,
            }
            event_filter = {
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
                "minimum_total_events": 120,
                "minimum_long_events": 30,
                "minimum_short_events": 30,
                "minimum_recent_window_events": {
                    "recent_oos_1": 40,
                    "recent_oos_2": 40,
                },
                "recent_windows": [
                    {"name": "recent_oos_1", "start": "2019-01-02", "end": "2022-12-30"},
                    {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
                ],
            }
            value["research_coverage"] = {
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
            }
            expected_profile = {
                "research_coverage_schema_version": 1,
                "engine_id": value["engine_id"],
                "product": "TX",
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "regime_eligibility": value["regime_eligibility"],
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
                "regime_attribution_lag": "prior_completed_day",
            }
            artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": expected_profile,
                "candidate_coverage_profile_sha256": STRATEGY.canonical_sha256(expected_profile),
                "coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "eligible_regime_observations": 150,
                    "eligible_long_events": 72,
                    "eligible_short_events": 78,
                    "minimum_long_events": 30,
                    "minimum_short_events": 30,
                    "minimum_recent_window_events": {
                        "recent_oos_1": 40,
                        "recent_oos_2": 40,
                    },
                    "recent_window_event_counts": {
                        "recent_oos_1": 70,
                        "recent_oos_2": 80,
                    },
                    "failed_gates": [],
                },
                "backtest_executed": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "strategy_registered": False,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
                "lifecycle_effect": "none",
            }
            coverage_path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            coverage_path.parent.mkdir(parents=True)
            coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
            }
            candidate_path = root / "candidate.yaml"
            candidate_path.write_text(
                STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            try:
                payload, code = STRATEGY.command_register(Namespace(file=str(candidate_path)))
                artifact["coverage"]["eligible_long_events"] = 121
                artifact["coverage"]["eligible_short_events"] = 29
                artifact["coverage"]["eligible_regime_observations"] = 150
                coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
                value["research_coverage"]["evidence"]["sha256"] = (
                    STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest()
                )
                candidate_path.write_text(
                    STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                with self.assertRaises(STRATEGY.CliError) as invalid_short_count:
                    STRATEGY.command_register(Namespace(file=str(candidate_path)))
            finally:
                for name, original in originals.items():
                    setattr(STRATEGY, name, original)

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["strategy_id"], value["strategy_id"])
        self.assertEqual(
            invalid_short_count.exception.error_code,
            "research_coverage_evidence_invalid",
        )

    def test_register_accepts_exact_sideway_range_contraction_coverage_and_rejects_shortfall(self):
        originals = {
            "ROOT": STRATEGY.ROOT,
            "LIBRARY": STRATEGY.LIBRARY,
            "STATE_ROOT": STRATEGY.STATE_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            value = autonomous_candidate()
            value.update(
                {
                    "candidate_schema_version": 5,
                    "strategy_id": "tx-sideway-range-contraction-test",
                    "engine_id": "tx-prior-day-range-contraction-sideway-reversal-intraday",
                    "market": {"product": "TX", "session": "day", "frequency": "daily"},
                    "regime_attribution_lag": "prior_completed_day",
                }
            )
            value["regime_eligibility"] = {
                "applicable": [
                    {
                        "direction": "Sideway",
                        "volatility": ["Low", "Normal"],
                        "allowed_positions": ["long", "short"],
                    }
                ],
                "prohibited": {
                    "direction": ["Bull", "Bear", "uncertain"],
                    "volatility": ["High", "uncertain"],
                },
                "signal_conflict_result": "cash",
                "no_matching_regime_result": "cash",
                "exit_on_regime_change": "day_session_close",
                "minimum_live_market_agent_confidence": 0.7,
            }
            event_filter = {
                "source_product": "TX",
                "previous_reference_sessions": 1,
                "contraction_comparison": "signal_range_strictly_less_than_previous_range",
                "positive_body_direction": "short",
                "negative_body_direction": "long",
                "doji_result": "cash",
                "require_reference_signal_execution_same_contract": True,
                "maximum_calendar_gap_days": 4,
                "direction_alignment": "Sideway_contracted_positive_short_negative_long",
                "minimum_total_events": 120,
                "minimum_long_events": 30,
                "minimum_short_events": 30,
                "minimum_recent_window_events": {
                    "recent_oos_1": 40,
                    "recent_oos_2": 40,
                },
                "recent_windows": [
                    {"name": "recent_oos_1", "start": "2019-01-02", "end": "2022-12-30"},
                    {"name": "recent_oos_2", "start": "2023-01-03", "end": "2025-08-19"},
                ],
            }
            value["research_coverage"] = {
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
            }
            expected_profile = {
                "research_coverage_schema_version": 1,
                "engine_id": value["engine_id"],
                "product": "TX",
                "regime_spec": {
                    "id": "tx-daily-two-dimensional",
                    "version": "1.0.0",
                    "path": "rules/market-regime/tx-daily-1.0.0.yaml",
                },
                "regime_eligibility": value["regime_eligibility"],
                "minimum_eligible_regime_observations": 120,
                "event_filter": event_filter,
                "regime_attribution_lag": "prior_completed_day",
            }
            artifact = {
                "research_coverage_precheck_schema_version": 1,
                "decision": "coverage_sufficient",
                "candidate_coverage_profile": expected_profile,
                "candidate_coverage_profile_sha256": STRATEGY.canonical_sha256(expected_profile),
                "coverage": {
                    "minimum_eligible_regime_observations": 120,
                    "eligible_regime_observations": 200,
                    "eligible_long_events": 96,
                    "eligible_short_events": 104,
                    "minimum_long_events": 30,
                    "minimum_short_events": 30,
                    "minimum_recent_window_events": {
                        "recent_oos_1": 40,
                        "recent_oos_2": 40,
                    },
                    "recent_window_event_counts": {
                        "recent_oos_1": 90,
                        "recent_oos_2": 110,
                    },
                    "failed_gates": [],
                },
                "backtest_executed": False,
                "performance_metrics_calculated": False,
                "signal_generated": False,
                "strategy_registered": False,
                "portfolio_decision": False,
                "risk_approved": False,
                "execution_authorized": False,
                "lifecycle_effect": "none",
            }
            coverage_path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            coverage_path.parent.mkdir(parents=True)
            coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
            }
            candidate_path = root / "candidate.yaml"
            candidate_path.write_text(
                STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            try:
                payload, code = STRATEGY.command_register(Namespace(file=str(candidate_path)))
                artifact["coverage"]["eligible_long_events"] = 171
                artifact["coverage"]["eligible_short_events"] = 29
                coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
                value["research_coverage"]["evidence"]["sha256"] = (
                    STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest()
                )
                candidate_path.write_text(
                    STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                with self.assertRaises(STRATEGY.CliError) as invalid_short_count:
                    STRATEGY.command_register(Namespace(file=str(candidate_path)))
            finally:
                for name, original in originals.items():
                    setattr(STRATEGY, name, original)

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["strategy_id"], value["strategy_id"])
        self.assertEqual(
            invalid_short_count.exception.error_code,
            "research_coverage_evidence_invalid",
        )

    def test_register_accepts_exact_oi_strike_magnet_coverage_and_rejects_direction_shortfall(self):
        repository_root = Path(__file__).resolve().parents[3]
        source_candidate = repository_root / "workspace" / "research" / "cycles" / "research-20260825-txo-oi-strike-magnet-sideway-reversion" / "candidates" / "txo-oi-strike-magnet-sideway-reversion-0.1.0.yaml"
        source_coverage = repository_root / "workspace" / "research" / "cycles" / "research-20260825-txo-oi-strike-magnet-sideway-reversion" / "coverage" / "recent-pre-holdout.json"
        value = STRATEGY.yaml.safe_load(source_candidate.read_text(encoding="utf-8"))
        artifact = json.loads(source_coverage.read_text(encoding="utf-8"))
        originals = {
            "ROOT": STRATEGY.ROOT,
            "LIBRARY": STRATEGY.LIBRARY,
            "STATE_ROOT": STRATEGY.STATE_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            coverage_path = root / "workspace" / "research" / "cycles" / "test" / "coverage.json"
            coverage_path.parent.mkdir(parents=True)
            coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
            value["research_coverage"]["evidence"] = {
                "path": "workspace/research/cycles/test/coverage.json",
                "sha256": STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest(),
            }
            candidate_path = root / "candidate.yaml"
            candidate_path.write_text(
                STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                encoding="utf-8",
            )
            try:
                payload, code = STRATEGY.command_register(Namespace(file=str(candidate_path)))
                artifact["coverage"]["eligible_long_events"] = 111
                artifact["coverage"]["eligible_short_events"] = 29
                artifact["coverage"]["eligible_regime_observations"] = 140
                coverage_path.write_text(json.dumps(artifact, ensure_ascii=False), encoding="utf-8")
                value["research_coverage"]["evidence"]["sha256"] = (
                    STRATEGY.hashlib.sha256(coverage_path.read_bytes()).hexdigest()
                )
                candidate_path.write_text(
                    STRATEGY.yaml.safe_dump(value, allow_unicode=True, sort_keys=False),
                    encoding="utf-8",
                )
                with self.assertRaises(STRATEGY.CliError) as invalid_short_count:
                    STRATEGY.command_register(Namespace(file=str(candidate_path)))
            finally:
                for name, original in originals.items():
                    setattr(STRATEGY, name, original)

        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["strategy_id"], value["strategy_id"])
        self.assertEqual(
            invalid_short_count.exception.error_code,
            "research_coverage_evidence_invalid",
        )

    def test_schema_v5_rejects_missing_night_session_intersection_declaration(self):
        value = autonomous_candidate()
        value.update(
            {
                "candidate_schema_version": 5,
                "engine_id": "tx-day-price-shock-night-reversal",
                "market": {"product": "TMF"},
                "research_coverage": {
                    "minimum_eligible_regime_observations": 12,
                },
            }
        )

        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.research_coverage_profile(value)

        self.assertEqual(
            error.exception.error_code,
            "research_coverage_session_intersection_invalid",
        )

    def test_schema_v4_rejects_reused_history_as_independent_validation(self):
        value = autonomous_candidate()
        value["research_lineage"]["evaluation_use"] = "historical_validation_allowed"
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "historical_reuse_not_independent")

    def test_schema_v4_directional_carry_rejects_missing_parameter_constraints(self):
        value = autonomous_candidate()
        value.pop("parameter_constraints")
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "parameter_constraints_incomplete")

    def test_schema_v4_accepts_prior_day_intraday_engine_constraints(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-prior-day-carry-intraday"
        value["parameter_constraints"] = [
            "lower_entry_percentile < upper_entry_percentile",
            "lower_entry_percentile + upper_entry_percentile = 1",
            "minimum_reference_observations <= reference_observations",
            "minimum_trading_days_to_expiry >= 1",
            "所有滾動分位只使用訊號日前合格觀察",
            "每筆部位只存在於下一個完整日盤，日盤收盤後部位必須為零",
            "日內損益只使用訊號日明確 near 契約在執行日的 open 與 close",
        ]
        self.assertEqual(
            STRATEGY.validate(value),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_accepts_price_shock_intraday_engine_constraints(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-prior-day-price-shock-intraday-reversal"
        value["parameter_constraints"] = [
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
        ]
        self.assertEqual(
            STRATEGY.validate(value),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_accepts_day_flat_feature_research_constraints(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-prior-day-session-feature-intraday"
        value["parameter_constraints"] = sorted(
            STRATEGY.DAY_FLAT_FEATURE_CONSTRAINTS
        )
        value["regime_eligibility"]["applicable"] = [
            {
                "direction": "Bull",
                "volatility": ["Low", "Normal", "High"],
                "allowed_positions": ["long"],
            }
        ]
        value["regime_eligibility"]["prohibited"] = {
            "direction": ["uncertain"],
            "volatility": ["uncertain"],
        }
        self.assertEqual(
            STRATEGY.validate(value),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_accepts_frozen_foreign_options_signal_constraints(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-foreign-positioning-global-intraday"
        value["parameters"] = {
            "mechanism": "foreign_options_agreement_only",
            "require_futures_position_and_change_agreement": True,
            "end_of_day_flat": True,
            "maximum_round_trips_per_day": 1,
        }
        value["parameter_constraints"] = sorted(
            STRATEGY.FOREIGN_POSITIONING_INTRADAY_CONSTRAINTS
        )

        self.assertEqual(
            STRATEGY.validate(value),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_rejects_day_flat_feature_unknown_position_scope(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-prior-day-session-feature-intraday"
        value["parameter_constraints"] = sorted(
            STRATEGY.DAY_FLAT_FEATURE_CONSTRAINTS
        )
        value["regime_eligibility"]["applicable"] = [
            {
                "direction": "Bull",
                "volatility": ["Normal"],
                "allowed_positions": ["long", "flat"],
            }
        ]
        value["regime_eligibility"]["prohibited"] = {
            "direction": ["uncertain"],
            "volatility": ["uncertain"],
        }
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "regime_eligibility_invalid")

    def test_schema_v4_rejects_day_flat_feature_missing_future_boundary(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-prior-day-session-feature-intraday"
        value["parameter_constraints"] = [
            item
            for item in STRATEGY.DAY_FLAT_FEATURE_CONSTRAINTS
            if item
            != "all rolling references exclude the signal day and future observations"
        ]
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "parameter_constraints_incomplete")

    def test_schema_v4_rejects_price_shock_missing_future_data_boundary(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-prior-day-price-shock-intraday-reversal"
        value["parameter_constraints"] = [
            item
            for item in STRATEGY.PRICE_SHOCK_INTRADAY_CONSTRAINTS
            if item != "衝擊分位與ATR只使用訊號日前合格觀察"
        ]
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "parameter_constraints_incomplete")

    def test_schema_v4_accepts_price_shock_night_engine_constraints(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-day-price-shock-night-reversal"
        value["parameter_constraints"] = sorted(
            STRATEGY.PRICE_SHOCK_NIGHT_CONSTRAINTS
        )
        self.assertEqual(
            STRATEGY.validate(value),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_accepts_price_shock_cross_session_engine_constraints(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-day-price-shock-cross-session-reversal"
        value["parameter_constraints"] = sorted(
            STRATEGY.PRICE_SHOCK_CROSS_SESSION_CONSTRAINTS
        )
        self.assertEqual(
            STRATEGY.validate(value),
            ("tx-autonomous-carry", "0.1.0"),
        )

    def test_schema_v4_rejects_cross_session_missing_gap_fill_boundary(self):
        value = autonomous_candidate()
        value["engine_id"] = "tx-day-price-shock-cross-session-reversal"
        value["parameter_constraints"] = [
            item
            for item in STRATEGY.PRICE_SHOCK_CROSS_SESSION_CONSTRAINTS
            if item
            != "05:00至08:45停損不可執行，跳空穿越停損時以下一日盤open保守成交"
        ]
        with self.assertRaises(STRATEGY.CliError) as error:
            STRATEGY.validate(value)
        self.assertEqual(error.exception.error_code, "parameter_constraints_incomplete")

    def test_record_validation_updates_lifecycle_through_tool(self):
        original_library = STRATEGY.LIBRARY
        original_state = STRATEGY.STATE_ROOT
        original_validation = STRATEGY.VALIDATION_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.LIBRARY = root / "library"
            STRATEGY.STATE_ROOT = root / "state"
            STRATEGY.VALIDATION_ROOT = root / "validation"
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "strategy_id": "tx-test-strategy",
                        "version": "0.1.0",
                        "stage": "backtested",
                        "history": [],
                    }
                ),
                encoding="utf-8",
            )
            validation_path = STRATEGY.VALIDATION_ROOT / "val-test.json"
            validation_path.parent.mkdir(parents=True)
            validation_path.write_text(
                json.dumps(
                    {
                        "validation_id": "val-test",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "decision": "rejected",
                    }
                ),
                encoding="utf-8",
            )
            payload, code = STRATEGY.command_record_validation(
                Namespace(
                    id="tx-test-strategy",
                    version="0.1.0",
                    validation="val-test",
                    dry_run=False,
                )
            )
            self.assertEqual(code, 0)
            self.assertEqual(payload["data"]["validation_status"], "rejected")
            saved = json.loads(state_path.read_text(encoding="utf-8"))
            self.assertFalse(saved["portfolio_eligible"])
        STRATEGY.LIBRARY = original_library
        STRATEGY.STATE_ROOT = original_state
        STRATEGY.VALIDATION_ROOT = original_validation

    def test_integrity_rejection_can_be_recorded_from_idea_without_stage_upgrade(self):
        original_library = STRATEGY.LIBRARY
        original_state = STRATEGY.STATE_ROOT
        original_validation = STRATEGY.VALIDATION_ROOT
        original_backtest = STRATEGY.BACKTEST_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.LIBRARY = root / "library"
            STRATEGY.STATE_ROOT = root / "state"
            STRATEGY.VALIDATION_ROOT = root / "validation"
            STRATEGY.BACKTEST_ROOT = root / "backtests"
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "strategy_id": "tx-test-strategy",
                        "version": "0.1.0",
                        "stage": "idea",
                        "history": [],
                    }
                ),
                encoding="utf-8",
            )
            failed_path = STRATEGY.BACKTEST_ROOT / "bt-failed.json"
            failed_path.parent.mkdir(parents=True)
            failed_path.write_text(
                json.dumps(
                    {
                        "execution_status": "failed",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "result": None,
                        "integrity_failure": {"code": "held_leg_price_missing"},
                    }
                ),
                encoding="utf-8",
            )
            failed_hash = STRATEGY.hashlib.sha256(failed_path.read_bytes()).hexdigest()
            validation_path = STRATEGY.VALIDATION_ROOT / "val-integrity.json"
            validation_path.parent.mkdir(parents=True)
            validation_path.write_text(
                json.dumps(
                    {
                        "validation_id": "val-integrity",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "decision": "rejected",
                        "short_circuit_reason": "integrity_failure",
                        "checks": [
                            {
                                "rule": "backtest_integrity_failure",
                                "gate": "integrity",
                                "failure_effect": "rejected",
                                "passed": False,
                            }
                        ],
                        "evidence": [
                            {
                                "type": "failed_baseline_run",
                                "path": str(failed_path),
                                "sha256": failed_hash,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            try:
                payload, code = STRATEGY.command_record_validation(
                    Namespace(
                        id="tx-test-strategy",
                        version="0.1.0",
                        validation="val-integrity",
                        dry_run=False,
                    )
                )
                saved = json.loads(state_path.read_text(encoding="utf-8"))
            finally:
                STRATEGY.LIBRARY = original_library
                STRATEGY.STATE_ROOT = original_state
                STRATEGY.VALIDATION_ROOT = original_validation
                STRATEGY.BACKTEST_ROOT = original_backtest
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["stage"], "idea")
        self.assertTrue(payload["data"]["integrity_rejected_before_backtested"])
        self.assertEqual(saved["validation_status"], "rejected")
        self.assertFalse(saved["portfolio_eligible"])

    def test_ordinary_rejection_still_cannot_be_recorded_from_idea(self):
        original_library = STRATEGY.LIBRARY
        original_state = STRATEGY.STATE_ROOT
        original_validation = STRATEGY.VALIDATION_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.LIBRARY = root / "library"
            STRATEGY.STATE_ROOT = root / "state"
            STRATEGY.VALIDATION_ROOT = root / "validation"
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps({"stage": "idea", "history": []}),
                encoding="utf-8",
            )
            validation_path = STRATEGY.VALIDATION_ROOT / "val-test.json"
            validation_path.parent.mkdir(parents=True)
            validation_path.write_text(
                json.dumps(
                    {
                        "validation_id": "val-test",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "decision": "rejected",
                    }
                ),
                encoding="utf-8",
            )
            try:
                with self.assertRaises(STRATEGY.CliError) as error:
                    STRATEGY.command_record_validation(
                        Namespace(
                            id="tx-test-strategy",
                            version="0.1.0",
                            validation="val-test",
                            dry_run=True,
                        )
                    )
            finally:
                STRATEGY.LIBRARY = original_library
                STRATEGY.STATE_ROOT = original_state
                STRATEGY.VALIDATION_ROOT = original_validation
        self.assertEqual(error.exception.error_code, "validation_stage_invalid")

    def activate_experimental_with_bias_check(self, bias_change=None):
        original_root = STRATEGY.ROOT
        original_library = STRATEGY.LIBRARY
        original_state = STRATEGY.STATE_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "strategy_id": "tx-test-strategy",
                        "version": "0.1.0",
                        "stage": "backtested",
                        "history": [],
                    }
                ),
                encoding="utf-8",
            )

            def write_json(name, value):
                path = root / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
                return {
                    "artifact": str(path),
                    "sha256": STRATEGY.hashlib.sha256(path.read_bytes()).hexdigest(),
                }

            context_ref = write_json(
                "context.json",
                {
                    "task_id": "experimental-test",
                    "status": "active",
                    "mode": "experimental_paper_planning",
                    "experimental_paper_activation_approved": True,
                },
            )
            mandate_ref = write_json(
                "mandate.json",
                {
                    "version": "2.0.1",
                    "status": "approved",
                    "agent_authority": {
                        "experimental_paper": {
                            "activation": "agent_autonomous_after_tool_gates"
                        }
                    },
                },
            )
            run_value = {
                "run_id": "bt-0123456789abcdef0123",
                "execution_status": "completed",
                "strategy_id": "tx-test-strategy",
                "strategy_version": "0.1.0",
                "integrity_failure": None,
                "result": {
                    "metrics": {
                        "total_return_price_normalized": 0.05,
                    }
                },
            }
            baseline_ref = write_json("baseline.json", run_value)
            realistic_ref = write_json("realistic.json", run_value)
            stress_ref = write_json(
                "stress.json",
                {
                    "strategy_id": "tx-test-strategy",
                    "strategy_version": "0.1.0",
                    "decision": "account_limits_passed",
                    "paper_approved": False,
                    "live_approved": False,
                },
            )
            bias_value = {
                "bias_check_schema_version": 1,
                "decision": "passed",
                "run_id": "bt-0123456789abcdef0123",
                "run_sha256": baseline_ref["sha256"],
                "strategy_id": "tx-test-strategy",
                "strategy_version": "0.1.0",
                "qualification_authority": False,
            }
            bias_value.update(bias_change or {})
            bias_ref = write_json("bias-check.json", bias_value)
            qualification = {
                "qualification_schema_version": 1,
                "qualification_id": "exp-test",
                "task_id": "experimental-test",
                "decision": "eligible_for_experimental_paper",
                "decision_owner": "Validation Agent_and_Portfolio Agent",
                "strategy_id": "tx-test-strategy",
                "strategy_version": "0.1.0",
                "rationale": "所有事前Experimental Paper閘門均已通過。",
                "gates": {
                    "successful_backtest": True,
                    "evidence_integrity": True,
                    "realistic_cost_resilience": True,
                    "actual_product_account_risk": True,
                    "deterministic_signal_runtime": True,
                    "paper_broker_and_reconciliation_available": True,
                    "no_lookahead_or_recursive_bias": True,
                },
                "context": context_ref,
                "mandate": mandate_ref,
                "baseline_run": baseline_ref,
                "realistic_cost_run": realistic_ref,
                "account_risk_stress": stress_ref,
                "bias_check": bias_ref,
            }
            qualification_path = root / "qualification.yaml"
            qualification_path.write_text(
                json.dumps(qualification, ensure_ascii=False),
                encoding="utf-8",
            )
            try:
                payload, code = STRATEGY.command_activate_experimental(
                    Namespace(
                        id="tx-test-strategy",
                        version="0.1.0",
                        qualification=str(qualification_path),
                        dry_run=False,
                    )
                )
                state = json.loads(
                    (STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json").read_text(encoding="utf-8")
                )
                suspended, suspended_code = STRATEGY.command_deactivate_experimental(
                    Namespace(
                        id="tx-test-strategy",
                        version="0.1.0",
                        to="suspended",
                        reason="Portfolio Agent判斷目前市場狀態不再適用。",
                        dry_run=False,
                    )
                )
            finally:
                STRATEGY.ROOT = original_root
                STRATEGY.LIBRARY = original_library
                STRATEGY.STATE_ROOT = original_state
        return payload, code, state, bias_ref, suspended, suspended_code

    def test_agent_can_activate_and_suspend_qualified_experimental_paper(self):
        payload, code, state, bias_ref, suspended, suspended_code = (
            self.activate_experimental_with_bias_check()
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["stage"], "experimental_paper")
        self.assertTrue(payload["data"]["portfolio_eligible"])
        self.assertFalse(payload["data"]["live_eligible"])
        self.assertEqual(suspended_code, 0)
        self.assertEqual(suspended["data"]["stage"], "suspended")
        self.assertEqual(
            state["experimental_paper_qualification"]["bias_check_sha256"],
            bias_ref["sha256"],
        )

    def test_experimental_paper_requires_a_passed_bias_check_of_the_baseline_run(self):
        for change in (
            {"decision": "failed"},
            {"decision": "inconclusive"},
            {"run_id": "bt-ffffffffffffffffffff"},
            {"run_sha256": "0" * 64},
            {"strategy_version": "0.2.0"},
            {"qualification_authority": True},
        ):
            with self.subTest(change=change):
                with self.assertRaises(STRATEGY.CliError) as error:
                    self.activate_experimental_with_bias_check(change)
                self.assertEqual(error.exception.error_code, "experimental_bias_check_not_passed")


    def test_rejected_strategy_cannot_activate_experimental_paper(self):
        original_library = STRATEGY.LIBRARY
        original_state = STRATEGY.STATE_ROOT
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.LIBRARY = root / "library"
            STRATEGY.STATE_ROOT = root / "state"
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "strategy_id": "tx-test-strategy",
                        "version": "0.1.0",
                        "stage": "backtested",
                        "validation_status": "rejected",
                        "history": [],
                    }
                ),
                encoding="utf-8",
            )
            qualification_path = root / "qualification.yaml"
            qualification_path.write_text(
                json.dumps(
                    {
                        "qualification_schema_version": 1,
                        "decision": "eligible_for_experimental_paper",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "decision_owner": "Validation Agent_and_Portfolio Agent",
                        "rationale": "測試拒絕狀態不得被繞過。",
                        "gates": {
                            "successful_backtest": True,
                            "evidence_integrity": True,
                            "realistic_cost_resilience": True,
                            "actual_product_account_risk": True,
                            "deterministic_signal_runtime": True,
                            "paper_broker_and_reconciliation_available": True,
                            "no_lookahead_or_recursive_bias": True,
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            try:
                with self.assertRaises(STRATEGY.CliError) as error:
                    STRATEGY.command_activate_experimental(
                        Namespace(
                            id="tx-test-strategy",
                            version="0.1.0",
                            qualification=str(qualification_path),
                            dry_run=True,
                        )
                    )
            finally:
                STRATEGY.LIBRARY = original_library
                STRATEGY.STATE_ROOT = original_state
        self.assertIn(
            error.exception.error_code,
            {"experimental_qualification_invalid", "experimental_validation_blocked"},
        )

    def test_verified_readiness_can_only_create_live_eligibility_recommendation(self):
        originals = {
            "ROOT": STRATEGY.ROOT,
            "LIBRARY": STRATEGY.LIBRARY,
            "STATE_ROOT": STRATEGY.STATE_ROOT,
            "LIVE_READINESS_VERIFIED_ROOT": STRATEGY.LIVE_READINESS_VERIFIED_ROOT,
            "LIVE_RECOMMENDATION_ROOT": STRATEGY.LIVE_RECOMMENDATION_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            STRATEGY.LIVE_READINESS_VERIFIED_ROOT = (
                root / "workspace" / "live-readiness" / "verified"
            )
            STRATEGY.LIVE_RECOMMENDATION_ROOT = (
                root / "workspace" / "validation" / "live-recommendations"
            )
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "strategy_id": "tx-test-strategy",
                        "version": "0.1.0",
                        "stage": "experimental_paper",
                        "portfolio_eligible": True,
                        "live_eligible": False,
                        "history": [],
                    }
                ),
                encoding="utf-8",
            )
            assessment_path = (
                STRATEGY.LIVE_READINESS_VERIFIED_ROOT / "verified-test.json"
            )
            assessment_path.parent.mkdir(parents=True)
            assessment_path.write_text(
                json.dumps(
                    {
                        "source_tool": "report",
                        "command": "live-readiness",
                        "verification_id": "verified-test",
                        "created_at": "2026-07-25T12:00:00+08:00",
                        "verified": True,
                        "decision": "recommend_first_live",
                        "all_evidence_hash_bound": True,
                        "human_approval_required_for_live": True,
                        "live_activation": False,
                        "capital_effect": "none",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "checks": [{"rule": "all", "passed": True}],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            try:
                first, code = STRATEGY.command_recommend_live(
                    Namespace(
                        id="tx-test-strategy",
                        version="0.1.0",
                        assessment=str(assessment_path),
                        dry_run=False,
                    )
                )
                second, second_code = STRATEGY.command_recommend_live(
                    Namespace(
                        id="tx-test-strategy",
                        version="0.1.0",
                        assessment=str(assessment_path),
                        dry_run=False,
                    )
                )
                state = json.loads(state_path.read_text(encoding="utf-8"))
            finally:
                for name, value in originals.items():
                    setattr(STRATEGY, name, value)
        self.assertEqual((code, second_code), (0, 0))
        self.assertEqual(first["data"]["recommendation_id"], second["data"]["recommendation_id"])
        self.assertEqual(state["stage"], "live_eligible")
        self.assertTrue(state["live_eligible"])
        self.assertEqual(
            len(
                [
                    item
                    for item in state["history"]
                    if item.get("event") == "live_eligible_recommended"
                ]
            ),
            1,
        )
        self.assertFalse(first["data"]["live_activation"])
        self.assertEqual(first["data"]["capital_effect"], "none")

    def test_continue_paper_readiness_cannot_create_live_eligibility(self):
        originals = {
            "ROOT": STRATEGY.ROOT,
            "LIBRARY": STRATEGY.LIBRARY,
            "STATE_ROOT": STRATEGY.STATE_ROOT,
            "LIVE_READINESS_VERIFIED_ROOT": STRATEGY.LIVE_READINESS_VERIFIED_ROOT,
        }
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            STRATEGY.ROOT = root
            STRATEGY.LIBRARY = root / "strategies" / "library"
            STRATEGY.STATE_ROOT = root / "strategies" / "state"
            STRATEGY.LIVE_READINESS_VERIFIED_ROOT = (
                root / "workspace" / "live-readiness" / "verified"
            )
            library_path = STRATEGY.LIBRARY / "tx-test-strategy" / "0.1.0.yaml"
            library_path.parent.mkdir(parents=True)
            library_path.write_text(
                json.dumps({"candidate": candidate()}, ensure_ascii=False),
                encoding="utf-8",
            )
            state_path = STRATEGY.STATE_ROOT / "tx-test-strategy" / "0.1.0.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps(
                    {
                        "stage": "experimental_paper",
                        "portfolio_eligible": True,
                        "live_eligible": False,
                        "history": [],
                    }
                ),
                encoding="utf-8",
            )
            assessment_path = (
                STRATEGY.LIVE_READINESS_VERIFIED_ROOT / "continue-paper.json"
            )
            assessment_path.parent.mkdir(parents=True)
            assessment_path.write_text(
                json.dumps(
                    {
                        "source_tool": "report",
                        "command": "live-readiness",
                        "verified": True,
                        "decision": "continue_paper",
                        "all_evidence_hash_bound": False,
                        "human_approval_required_for_live": True,
                        "live_activation": False,
                        "capital_effect": "none",
                        "strategy_id": "tx-test-strategy",
                        "strategy_version": "0.1.0",
                        "checks": [{"rule": "all", "passed": True}],
                    }
                ),
                encoding="utf-8",
            )
            try:
                with self.assertRaises(STRATEGY.CliError) as error:
                    STRATEGY.command_recommend_live(
                        Namespace(
                            id="tx-test-strategy",
                            version="0.1.0",
                            assessment=str(assessment_path),
                            dry_run=True,
                        )
                    )
            finally:
                for name, value in originals.items():
                    setattr(STRATEGY, name, value)
        self.assertEqual(error.exception.error_code, "live_readiness_not_recommended")


if __name__ == "__main__":
    unittest.main()
