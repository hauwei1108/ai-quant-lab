import copy
import hashlib
import json
import os
import importlib.util
import shutil
import tempfile
import unittest
from argparse import Namespace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from tools.ops.lib.trial_qa import (
    GO_TESTS,PYTHON_TESTS,PYTHON_REQUIRED_TESTS,TRIAL_GROUPS,
    TRIAL_SCENARIOS,TrialQAError,validate_native_receipt,
)

class NativeTrialReceiptTests(unittest.TestCase):
    def setUp(self):
        self.directory=tempfile.TemporaryDirectory();self.addCleanup(self.directory.cleanup)
        self.root=Path(self.directory.name)
        self.base="workspace/qa/evidence/native-trial/trial-test/"+"1"*32
        self.image="sha256:"+"a"*64
        self.active={"trial_context_schema_version":1,"mode":"paper","status":"active","product":"TMF","execution_session":"day","simulation":True,"live_effect":"none","task_id":"qualified-single-day-paper-trial-20260910","trial_date":"2026-09-10","eligible_strategy_id":"sector","eligible_strategy_version":"0.1.1","maximum_total_contracts":1,"maximum_planned_loss_twd":3960,"exact_image_digest":self.image}
        self.active.update(eligible_strategy_stage="provisional_paper",market_evidence_roots=["workspace/data/market/finmind/TaiwanFuturesDaily/TMF"])
        definition=self.write("strategies/library/sector/0.1.1.yaml",{"strategy_id":"sector","version":"0.1.1"})
        state=self.write("strategies/state/sector/0.1.1.json",{"strategy_id":"sector","version":"0.1.1","stage":"provisional_paper"})
        active_ref=self.write("workspace/automation/runtime-control/contexts/trial-test.json",self.active)
        self.plan={"qa_plan_id":"qa-test","release_id":"trial-test","frozen_at":"2026-09-09T14:00:00+00:00","control_plane":{"kind":"qualified_single_day_paper_trial"},"plan_snapshot":{"acceptance_scope":{"runtime_context":active_ref,"strategy_id":"sector","strategy_version":"0.1.1","trial_date":"2026-09-10","frozen_planned_loss_twd":3960,"exact_image_digest":self.image},"scenarios":[{"scenario_id":k,"layer":v[0],"required":True} for k,v in TRIAL_SCENARIOS.items()]}}
        plan_ref=self.write("workspace/qa/test-plans/plan.json",self.plan);self.plan_hash=plan_ref["sha256"]
        rehearsal={**self.active,"status":"rehearsal","task_id":"qualified-single-day-paper-trial-rehearsal-20260910"}
        rehearsal_ref=self.write(self.base+"/rehearsal-context.json",rehearsal)
        states={"protected_paper_state_sha256":"9"*64}
        trace_events=[{"type":k,"at":"2026-09-09T14:01:00Z","sha256":"a"*64} for k in ("cycle.opened","schedule.claimed","schedule.heartbeat","schedule.terminal")]
        checks={k:True for k in ("cycle_created","claim_acquired","duplicate_claim_rejected","invalid_token_rejected","heartbeat_recorded","terminal_recorded","terminal_replay_idempotent","terminal_conflict_rejected","terminal_readback","event_chain_valid")}
        payload={"agent_paper_control_smoke_schema_version":2,"candidate_release_id":"trial-test","task_context_sha256":rehearsal_ref["sha256"],"control_checks":checks,"control_trace":trace_events,"control_trace_sha256":self.hash(trace_events),"zero_transaction_authority":True}
        cases=[]
        for name in ("long_eod","short_eod","protective_stop","cash","backup_safety"):
            case={"case":name,"result":{"end_of_day_flat":True,"reconciled":True},"order_count":0 if name=="cash" else 3 if name=="backup_safety" else 2,"logical_close_at":"2026-09-10T13:44:00+08:00" if name=="backup_safety" else "2026-09-10T13:43:00+08:00"}
            if name=="backup_safety":case.update(result={"exit_reason":"end_of_day_close_failed"},independent_safety={"was_open":True,"flattened":True,"reconciled":True})
            cases.append(case)
        day_trace={"context_sha256":active_ref["sha256"],"clock":"simulated","broker":"fake_only","strategy_id":"sector","strategy_version":"0.1.1","maximum_planned_loss_twd":3960,"cases":cases}
        day_trace["input_handoff"]={"capture_passed":True,"worker_fallback_passed":True,"handoff_accepted":True,"context_sha256":active_ref["sha256"],"task_id":self.active["task_id"],"broker":"fake_host_tool_only","market_data":"synthetic_fixture_only","strategy":{"strategy_id":"sector","strategy_version":"0.1.1","stage":"provisional_paper","definition_sha256":definition["sha256"],"state_sha256":state["sha256"]},"market_roots":[{"path":r} for r in self.active["market_evidence_roots"]],"input_sha256":"f"*64,"receipt":{"input_sha256":"f"*64,"trading_date":"2026-09-10","operational_release_id":"trial-test","action":"cash","simulation":True,"live_effect":"none"}}
        tests=[]
        for suite in [*GO_TESTS,*PYTHON_TESTS]:
            if suite in GO_TESTS:
                names=GO_TESTS[suite];stdout="\n".join("--- PASS: "+n+" (0.01s)" for n in names)+"\n";stderr=""
                if suite=="agentpaperexecution":stdout+="AIQL_NATIVE_TRIAL_TRACE "+json.dumps(day_trace)+"\n"
            else:
                names=[n+" ("+suite+")" for n in sorted(PYTHON_REQUIRED_TESTS[suite])];stdout="";stderr="\n".join(n+" ... ok" for n in names)+"\nRan "+str(len(names))+" tests\nOK\n"
            output=self.write(self.base+"/"+suite+".json",{"exit_code":0,"test_names":names,"stdout":stdout,"stderr":stderr})
            tests.append({"suite":suite,"exit_code":0,"executed":len(names),"skipped":0,"test_names":names,"output":output})
        self.observation={"trial_native_qa_observation_schema_version":2,"execution_scope":"candidate_isolated","release_id":"trial-test","plan":plan_ref,"active_context":active_ref,"rehearsal_context":rehearsal_ref,"run_root":self.base,"started_at":"2026-09-09T14:01:00Z","completed_at":"2026-09-09T14:02:00Z","before":states,"after":copy.deepcopy(states),"image":{"bound_digest":self.image,"bound_image_id":self.image,"qa_image_id":self.image},"qa_isolation":{"network_mode":"none","readonly_rootfs":True,"privileged":False,"mounts":[{"destination":dest,"source":"/srv/aiql/candidates/trial-test/"+"1"*32+"/"+source,"read_only":ro} for dest,source,ro in (("/run/aiql-candidate/request.json","request.json",True),("/opt/aiql/workspace/automation/runtime-control","runtime-control",False),("/opt/aiql/workspace/qa","qa",False),("/var/lib/aiql","runtime",False))]},"transaction_authority":False,"broker_access":False,"live_effect":"none","groups":{k:{"status":"passed"} for k in TRIAL_GROUPS},"native_smoke":{"event_id":"event","event_hash":"c"*64,"payload":payload},"database_verification":{"passed":True,"integrity_check":"ok","event_chain":{"passed":True},"foreign_key_failures":[],"foreign_keys":True,"journal_mode":"wal"},"release_verification":{"release_id":"trial-test","passed":True,"manifest_match":True,"fingerprint_match":True,"drift":[],"semantic_cross_bindings":{"passed":True}},"tests":tests,"day_trace":day_trace}
        self.receipt=self.attest(self.observation)

    def hash(self,value):return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
    def write(self,path,value):
        p=self.root/path;p.parent.mkdir(parents=True,exist_ok=True);raw=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode();p.write_bytes(raw)
        return {"path":path,"sha256":hashlib.sha256(raw).hexdigest()}
    def verification(self,observed,source,**changes):
        """The host control plane's record beside the observation it hashed."""
        value={"trial_candidate_verification_schema_version":1,"candidate":"trial-test/"+"1"*32,"release_id":"trial-test","request_sha256":"d"*64,"observation_sha256":source["sha256"],"image":dict(observed["image"]),"protected_paper_state_sha256":observed["before"]["protected_paper_state_sha256"],"qa_exit_code":0,"verified_at":"2026-09-09T14:03:00Z","host_control":{"bundle_sha256":"b"*64,"binary_sha256":"e"*64},"origin":"aiql-agent-paper verify-trial-candidate","status":"candidate_verified","timers_activated":False,"broker_access":False,"live_effect":"none"}
        value.update(changes)
        return value
    def attest(self,observed,**changes):
        source=self.write(self.base+"/observation.json",observed)
        verification=self.write(self.base+"/verification.json",self.verification(observed,source,**changes))
        return {**observed,"trial_native_qa_receipt_schema_version":2,"source_observation":source,"local_verification":verification,"finalize_snapshot":observed["after"]}
    def test_native_receipt_accepts_all_observed_facets(self):
        self.assertTrue(validate_native_receipt(self.receipt,self.plan,self.root,self.plan_hash))
    def test_native_receipt_rejects_false_or_missing_facets(self):
        mutations=[lambda d:d["image"].update(qa_image_id="sha256:"+"d"*64),lambda d:d["qa_isolation"].update(network_mode="bridge"),lambda d:d["qa_isolation"]["mounts"].append({"destination":"/run/aiql-broker","read_only":True}),lambda d:d["tests"][0].update(executed=0),lambda d:d["tests"][0].update(skipped=1),lambda d:d["day_trace"]["cases"].pop(),lambda d:d["native_smoke"]["payload"]["control_checks"].update(invalid_token_rejected=False),lambda d:d["database_verification"].update(integrity_check="broken"),lambda d:d["after"].update(protected_paper_state_sha256="8"*64),lambda d:d["qa_isolation"]["mounts"][3].update(source="/srv/aiql/paper/runtime")]
        for mutate in mutations:
            with self.subTest(mutation=mutate):
                observed=copy.deepcopy(self.observation);mutate(observed);receipt=self.attest(observed)
                with self.assertRaises(TrialQAError):validate_native_receipt(receipt,self.plan,self.root,self.plan_hash)
    def test_extra_required_scenario_cannot_inherit_passed(self):
        plan=copy.deepcopy(self.plan);plan["plan_snapshot"]["scenarios"].append({"scenario_id":"never_executed","layer":"offline_replay","required":True})
        ref=self.write("workspace/qa/test-plans/extra.json",plan);observed=copy.deepcopy(self.observation);observed["plan"]=ref
        with self.assertRaises(TrialQAError):validate_native_receipt(self.attest(observed),plan,self.root,ref["sha256"])
    def test_host_verification_failure_and_changed_finalization_are_rejected(self):
        for changes in ({"qa_exit_code":1},{"status":"candidate_failed"},{"observation_sha256":"0"*64},{"candidate":"other/"+"1"*32},{"protected_paper_state_sha256":"8"*64},{"host_control":{"bundle_sha256":"b"*64}},{"verified_at":"2026-09-09T14:01:30Z"},{"image":{**self.observation["image"],"qa_image_id":"sha256:"+"e"*64}}):
            with self.subTest(changes=changes):
                receipt=self.attest(self.observation,**changes)
                with self.assertRaises(TrialQAError):validate_native_receipt(receipt,self.plan,self.root,self.plan_hash)
        receipt=copy.deepcopy(self.receipt);receipt["image"]["qa_image_id"]="sha256:"+"e"*64
        with self.assertRaises(TrialQAError):validate_native_receipt(receipt,self.plan,self.root,self.plan_hash)
        # A receipt whose verification record was replaced after the fact fails
        # on the recorded hash.
        receipt=copy.deepcopy(self.receipt);receipt["local_verification"]["sha256"]="0"*64
        with self.assertRaises(TrialQAError):validate_native_receipt(receipt,self.plan,self.root,self.plan_hash)

    def prepare_full_pipeline(self, canonical_smoke=True, frozen_yaml=False):
        from tools.ops.tests.test_paper_trial_release_semantic import QualifiedTrialReleaseSemanticTests
        repository=Path(__file__).resolve().parents[3]
        for folder in ("tools/common","tools/ops/lib","tools/ops/bin","tools/ops/migrations","tools/report/bin"):
            shutil.copytree(repository/folder,self.root/folder,dirs_exist_ok=True,ignore=shutil.ignore_patterns("__pycache__"))
        for relative in QualifiedTrialReleaseSemanticTests.paths:
            target=self.root/relative;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(repository/relative,target)
        def module(name,relative):
            spec=importlib.util.spec_from_file_location(name,self.root/relative);value=importlib.util.module_from_spec(spec);spec.loader.exec_module(value);return value
        ops=module("native_pipeline_ops","tools/ops/bin/ops.py")
        report=module("native_pipeline_report","tools/report/bin/report.py")
        db=str(self.root/"test.sqlite3");ops.command_db_init(Namespace(db=db))
        self.active.update(operational_release_id="trial-test",eligible_strategy_stage="provisional_paper",qualification_reference=self.write("workspace/fixture-admission.json",{}),paper_signal_config_reference=self.write("workspace/fixture-signal.json",{}))
        if frozen_yaml:
            refs = []
            for relative, raw in (("workspace/research/cycles/fixture/signal.yaml", b"protective_stop_points: 380\n"), ("workspace/research/cycles/fixture/contract.yaml", b"status: frozen\n")):
                path = self.root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(raw)
                refs.append({"path": relative, "sha256": hashlib.sha256(raw).hexdigest()})
            admission = self.write("workspace/validation/provisional-paper/sector-0.1.1.json", {"assessment": {"paper_signal_config_reference": refs[0], "data_contract_reference": refs[1]}})
            self.active.update(qualification_reference=admission, paper_signal_config_reference=refs[0])
            paths = ["strategies/library/sector/0.1.1.yaml", "strategies/state/sector/0.1.1.json", admission["path"], *(ref["path"] for ref in refs)]
            candidate_base = "/srv/aiql/candidates/trial-test/" + "1" * 32 + "/assets/"
            self.observation["qa_isolation"]["mounts"].extend({"destination": "/opt/aiql/" + path, "source": candidate_base + hashlib.sha256((self.root / path).read_bytes()).hexdigest() + ".data", "read_only": True} for path in paths)
        active=self.write("workspace/automation/runtime-control/contexts/trial-test.json",self.active)
        rehearsal=self.write(self.base+"/rehearsal-context.json",{**self.active,"status":"rehearsal","task_id":"qualified-single-day-paper-trial-rehearsal-20260910"})
        self.observation.update(active_context=active,rehearsal_context=rehearsal)
        self.observation["native_smoke"]["payload"]["task_context_sha256"]=rehearsal["sha256"]
        self.observation["day_trace"]["context_sha256"]=active["sha256"]
        self.observation["day_trace"]["input_handoff"]["context_sha256"]=active["sha256"]
        suite=next(t for t in self.observation["tests"] if t["suite"]=="agentpaperexecution")
        path=suite["output"]["path"];output=json.loads((self.root/path).read_bytes())
        output["stdout"]=output["stdout"].split("AIQL_NATIVE_TRIAL_TRACE")[0]+"AIQL_NATIVE_TRIAL_TRACE "+json.dumps(self.observation["day_trace"])+"\n"
        suite["output"]=self.write(path,output)
        names=("decision","entry_rule","operating_scope","queue_contract","trial_definition","trial_day_plan","trial_risk_policy","premarket_prompt","intraday_prompt","queue_runtime","queue_cli","tool_registry")
        bindings=[{"name":name,"path":path,"sha256":ops.digest(self.root/path)} for name,path in zip(names,QualifiedTrialReleaseSemanticTests.paths)]
        bindings.append({"name":"runtime_context",**active})
        manifest=self.write("workspace/releases/trial-test.json",{"operational_release_manifest_schema_version":2,"release_id":"trial-test","version":"1.0.0","semantic_cross_binding_validation":{"schema_version":1,"required":True},"control_plane":{"kind":"qualified_single_day_paper_trial","native_trial_qa_schema_version":1},"runtime":{"simulation":True,"live_effect":"none","exact_image_digest":self.image},"bindings":bindings})
        ops.command_release_create(Namespace(db=db,manifest=manifest["path"]))
        scenarios=[{"scenario_id":key,"layer":value[0]} for key,value in TRIAL_SCENARIOS.items()]+[{"scenario_id":"trial-real-market-day","layer":"real_market_canary"}]
        for item in scenarios:item.update(required=True,status="planned",sessions=["day"],execution_environment="isolated fixture",expected_result="exercise the fixed facet",prohibited_effects=["investment_decision","market","portfolio","risk","broker","simulation","live"])
        references={row["name"]:{k:row[k] for k in ("path","sha256")} for row in bindings}
        scope={**self.plan["plan_snapshot"]["acceptance_scope"],"runtime_context":active}
        source={"operational_qa_test_plan_schema_version":1,"qa_plan_id":"fixture-full-plan","created_at":datetime.now(timezone.utc).isoformat(),"owner":"Operational QA Agent","status":"frozen","control_plane":{"kind":"qualified_single_day_paper_trial"},"independence":{"release_builder":"fixture-builder","qa_owner":"fixture-independent-qa","same_actor":False,"verified":True},"release":{"release_id":"trial-test","manifest":manifest},"scope":references["operating_scope"],"required_sessions":["day"],"bindings":{k:references[k] for k in ("queue_contract","trial_definition","trial_day_plan","trial_risk_policy")},"layers":{s["layer"]:"planned" for s in scenarios},"scenarios":scenarios,"acceptance_scope":scope,"authority":{k:False for k in ("capital_changed","risk_limits_changed","broker_authority_changed","paper_scope_expanded","live_authority_changed")}}
        plan_source=self.write("workspace/qa/test-plans/source.yaml",source)
        result,code=report.command_operational_qa_plan(Namespace(plan=plan_source["path"]));self.assertEqual(code,0)
        plan_path=Path(result["data"]["artifact"]);self.plan=json.loads(plan_path.read_bytes());self.plan_hash=ops.digest(plan_path)
        ops.command_release_freeze(Namespace(db=db,release_id="trial-test",qa_plan=str(plan_path)))
        timestamp=datetime.now(timezone.utc)
        self.observation.update(plan={"path":plan_path.relative_to(self.root).as_posix(),"sha256":self.plan_hash},manifest=manifest,started_at=timestamp.isoformat(),completed_at=(timestamp+timedelta(seconds=1)).isoformat())
        if canonical_smoke:
            with ops.connect(Path(db)) as connection,ops.immediate(connection):
                event=ops.record_event(connection,event_type="paper.agent_control_smoke",release_id="trial-test",payload=self.observation["native_smoke"]["payload"])
            self.observation["native_smoke"].update(event_id=event["event_id"],event_hash=event["event_hash"])
        receipt=self.attest(self.observation,verified_at=(timestamp+timedelta(seconds=2)).isoformat())
        receipt.update(created_at=(timestamp+timedelta(seconds=3)).isoformat(),status="passed",decision="offline_release_ready",target="offline_release",offline_verified=True)
        receipt_ref=self.write(self.base+"/receipt.json",receipt)
        return ops,db,receipt_ref

    def test_full_frozen_plan_report_and_canary_transition_retries_idempotently(self):
        ops,db,receipt=self.prepare_full_pipeline()
        args=Namespace(db=db,release_id="trial-test",receipt=receipt["path"],qa_owner="fixture-independent-qa")
        first=ops.command_paper_trial_qa_finalize(args)
        second=ops.command_paper_trial_qa_finalize(args)
        self.assertEqual(first,second)
        self.assertEqual(first["state"],"candidate_verified")
        self.assertFalse(first["timers_activated"])
        with ops.connect(Path(db)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM runtime_events WHERE event_type='release.canary_activated'").fetchone()[0],0)
        admission=Namespace(db=db,release_id="trial-test",qa_decision=first["qa_decision"],preflight=receipt["path"],configuration_evidence=[receipt["path"]])
        self.assertEqual(ops.command_release_activate_canary(admission)["state"],"canary")
        self.assertEqual(ops.command_release_activate_canary(admission)["state"],"canary")
        with ops.connect(Path(db)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM runtime_events WHERE event_type='release.canary_activated'").fetchone()[0],1)
        self.assertTrue(ops.command_db_verify(Namespace(db=db))["passed"])

    def test_candidate_qa_cannot_activate_without_canonical_control_smoke(self):
        ops,db,receipt=self.prepare_full_pipeline(canonical_smoke=False)
        finalized=ops.command_paper_trial_qa_finalize(Namespace(db=db,release_id="trial-test",receipt=receipt["path"],qa_owner="fixture-independent-qa"))
        with self.assertRaises(ops.CliError):
            ops.command_release_activate_canary(Namespace(db=db,release_id="trial-test",qa_decision=finalized["qa_decision"],preflight=receipt["path"],configuration_evidence=[receipt["path"]]))
        with ops.connect(Path(db)) as connection:
            self.assertEqual(connection.execute("SELECT state FROM releases WHERE release_id='trial-test'").fetchone()[0],"frozen")

    def test_five_file_yaml_candidate_finalizes_and_admits_through_canonical_context(self):
        ops, db, receipt = self.prepare_full_pipeline(canonical_smoke=False, frozen_yaml=True)
        finalized = ops.command_paper_trial_qa_finalize(Namespace(db=db, release_id="trial-test", receipt=receipt["path"], qa_owner="fixture-independent-qa"))
        seen = []

        def native_control(command, **kwargs):
            context = Path(command[command.index("--task-context") + 1])
            self.assertEqual(context.parent, Path(db).parent)
            self.assertEqual(context.read_bytes(), (self.root / self.observation["rehearsal_context"]["path"]).read_bytes())
            seen.append(context)
            with ops.connect(Path(db)) as connection, ops.immediate(connection):
                ops.record_event(connection, event_type="paper.agent_control_smoke", release_id="trial-test", payload=self.observation["native_smoke"]["payload"])
            return Namespace(returncode=0)

        with patch.dict(os.environ, {"AIQL_IMAGE_DIGEST": self.image}), patch.object(ops.subprocess, "run", side_effect=native_control):
            result = ops.command_paper_trial_admit(Namespace(db=db, receipt=receipt["path"], qa_decision=finalized["qa_decision"]))
        self.assertEqual(result["state"], "canary")
        self.assertFalse(result["timers_activated"])
        self.assertEqual(len(seen), 1)
        self.assertFalse(seen[0].exists())
        self.assertTrue(ops.command_db_verify(Namespace(db=db))["passed"])

if __name__=="__main__":unittest.main()
