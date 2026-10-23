"""Shared validation of scoped, native Trial QA evidence; no authority or I/O effects."""
from __future__ import annotations

import hashlib
import json
import re
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

TRIAL_RUNTIME_SCENARIO = "trial-control-rehearsal-same-image"
TRIAL_CRITERIA = {
    "all_required_scenarios_passed", "formal_runtime_identity_verified",
    "runtime_write_verified", "retry_idempotency_verified",
    "day_session_e2e_verified", "context_bound_verified",
    "protected_paper_state_unchanged", "regression_passed", "binding_integrity_verified",
}
TRIAL_SCENARIOS={
    "trial-exact-context-contract-and-timers":("requirements_and_contract","context_contract"),
    "trial-cli-and-sqlite-integrity":("cli_and_database","database"),
    "trial-frozen-signal-stage-and-cost-replay":("offline_replay","signal_cost_replay"),
    "trial-control-rehearsal-same-image":("formal_automation_runtime_smoke","control_smoke"),
    "trial-prestage-and-failure-rejection":("failure_injection_and_alerting","failure_rejection"),
    "trial-accelerated-day-control-and-safety-cycle":("accelerated_e2e","day_e2e"),
}
TRIAL_GROUPS = {"context_contract", "database", "signal_cost_replay", "control_smoke", "failure_rejection", "day_e2e"}
GO_TESTS = {
    "agentpaper": ["TestLoadRuntimeContextBindsExactImageAndCurrentDefinitions","TestRuntimeContextRestrictsCanaryToOneStrategyAndNoSwitch","TestLoadTrialRuntimeContextBindsQueueContractAndSixThousandCap","TestLoadTrialRuntimeContextAcceptsBoundedProvisionalAdmission","TestValidateTrialDecisionBindsContextStrategyAndSixThousandLimit"],
    "agentpaperexecution": ["TestAgentExecutorUsesRiskBrokerStatusAndReconciliationForOpenAndClose","TestProvisionalExecutorPreservesFrozenStopAndStressCosts","TestAgentExecutorOpeningGapFailureStaysCashWithoutRiskOrOrder","TestAgentExecutorRejectsRiskReductionSideOppositeToVerifiedPosition","TestNativeFrozenTrialSession"],
    "paperday": ["TestTimersAreRenderedFromPlan","TestTrialPlanResolvesSessionAndIndependentSafety","TestDefaultExecutionProfileKeepsFixedPlanAndPrompt","TestFallbackDecisionKeepsContextFrozenLossInsteadOfTrialCap"],
}
# The Host input adapter's candidate isolation is proven by the Go control
# plane's own tests (internal/papercontrol); the Runtime image does not carry it.
PYTHON_TESTS = ["tools.backtest.tests.test_sector_relative_performance"]
PYTHON_REQUIRED_TESTS={
    PYTHON_TESTS[0]:{"test_health_and_binding","test_provisional_signal_uses_only_completed_sector_and_prior_tx_regime","test_early_exit_excludes_later_prices_and_keeps_causal_stops"},
}

class TrialQAError(ValueError):
    pass

def run_isolated_tests(root: Path, context_path: Path, output_path: Path, image: str):
    from tools.common.evidence import publish_immutable_bytes
    _require(os.environ.get("AIQL_TRIAL_QA_ISOLATED")=="1","Native tests require the isolated QA container")
    _require(not Path("/run/aiql-broker/broker.sock").exists(),"QA must not have a Broker socket")
    _require(not any(os.environ.get(k) for k in ("FINMIND_TOKEN","SHIOAJI_API_KEY","SHIOAJI_SECRET_KEY","OPENAI_API_KEY","AWS_ACCESS_KEY_ID","AWS_SECRET_ACCESS_KEY","AWS_SESSION_TOKEN")),"QA must not receive runtime credentials")
    _require(output_path.resolve().is_relative_to((root/"workspace/qa/evidence").resolve()),"QA output is outside the isolated evidence mount")
    raw_context=context_path.read_bytes();active=json.loads(raw_context)
    _require(active.get("exact_image_digest")==image,"QA Context image differs")
    output_path.parent.mkdir(parents=True,exist_ok=True)
    environment={"PATH":os.environ.get("PATH",""),"HOME":"/tmp","TMPDIR":"/tmp","PYTHONUTF8":"1","PYTHONIOENCODING":"utf-8"}
    summaries=[];day_trace=None
    for suite in [*GO_TESTS,*PYTHON_TESTS]:
        if suite in GO_TESTS:
            command=[str(root/"bin"/("qa-"+suite+".test")),"-test.v","-test.run","^("+"|".join(GO_TESTS[suite])+")$"]
            if suite=="agentpaperexecution":
                command += ["-trial-qa-context",str(context_path),"-trial-qa-root",str(root),"-trial-qa-image",image,"-trial-qa-date",active["trial_date"]]
        else:
            command=[sys.executable,"-B","-m","unittest","-v",suite]
        started=datetime.now().astimezone().isoformat()
        result=subprocess.run(command,cwd=root,env=environment,text=True,encoding="utf-8",capture_output=True,timeout=180)
        _require(len(result.stdout.encode())+len(result.stderr.encode())<=4*1024*1024,"Native test output exceeded its bound")
        if suite in GO_TESTS:
            names=re.findall(r"(?m)^--- PASS: ([A-Za-z0-9_]+) \(",result.stdout)
            expected=set(GO_TESTS[suite])
            skipped=len(re.findall(r"(?m)^--- SKIP:",result.stdout))
            if suite=="agentpaperexecution":
                matches=re.findall(r"(?m)^AIQL_NATIVE_TRIAL_TRACE (.+)$",result.stdout)
                if len(matches)==1: day_trace=json.loads(matches[0])
        else:
            names=re.findall(r"(?m)^(test[^\n]+) \.\.\. ok$",result.stderr)
            match=re.search(r"Ran (\d+) tests?",result.stderr)
            expected=set(names) if match and int(match.group(1))==len(names) else set()
            skipped=result.stderr.lower().count("skipped")
        document={"suite":suite,"command":command,"started_at":started,"completed_at":datetime.now().astimezone().isoformat(),"exit_code":result.returncode,"stdout":result.stdout,"stderr":result.stderr,"test_names":names}
        output=output_path.parent/("tests-"+suite.replace(".","-")+".json")
        encoded=(json.dumps(document,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
        publish_immutable_bytes(output,encoded)
        summaries.append({"suite":suite,"exit_code":result.returncode,"executed":len(names),"skipped":skipped,"test_names":names,"output":{"path":output.relative_to(root).as_posix(),"sha256":hashlib.sha256(encoded).hexdigest()}})
        _require(result.returncode==0 and names and set(names)==expected and skipped==0,"Native test suite failed or did not run completely: "+suite)
    _require(day_trace is not None and day_trace.get("context_sha256")==hashlib.sha256(raw_context).hexdigest(),"Native session did not exercise the frozen Context")
    document={"trial_isolated_test_results_schema_version":1,"created_at":datetime.now().astimezone().isoformat(),"tests":summaries,"day_trace":day_trace,"broker_access":False,"transaction_authority":False,"live_effect":"none"}
    encoded=(json.dumps(document,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
    publish_immutable_bytes(output_path,encoded)
    return {"artifact":output_path.relative_to(root).as_posix(),"sha256":hashlib.sha256(encoded).hexdigest(),"status":"passed","live_effect":"none"}

def _require(ok, message):
    if not ok:
        raise TrialQAError(message)

def _time(value):
    parsed=datetime.fromisoformat(str(value))
    _require(parsed.tzinfo is not None,"QA time has no timezone")
    return parsed

def reference_bytes(root: Path, value: dict):
    _require(isinstance(value,dict),"QA reference is missing")
    rel=value.get("path","")
    _require(isinstance(rel,str) and rel.startswith("workspace/") and ".." not in Path(rel).parts and not any(part.startswith(".env") for part in Path(rel).parts),"QA reference path is outside workspace")
    path=root/rel
    _require(path.resolve().is_relative_to(root.resolve()) and not path.is_symlink(),"QA reference escapes repository")
    raw=path.read_bytes()
    _require(hashlib.sha256(raw).hexdigest()==value.get("sha256"),"QA reference hash changed")
    return raw


def reference(root: Path, value: dict):
    raw = reference_bytes(root, value)
    return json.loads(raw), raw

def unchanged_paper(before: dict, after: dict):
    value = before.get("protected_paper_state_sha256") if isinstance(before, dict) else None
    _require(isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None, "Protected Paper observation is missing")
    _require(isinstance(after, dict) and after.get("protected_paper_state_sha256") == value, "Candidate verification changed the protected Paper state")


def validate_native_receipt(document: dict, plan: dict, root: Path, plan_sha256: str):
    """Validate every native facet, including the host's verification record.

    Hashes preserve exact observed bytes; independent QA still verifies the actual
    formal run. The host control plane (aiql-agent-paper verify-trial-candidate)
    writes the verification record beside the observation it hashes. This is
    procedural provenance, not a cryptographic issuer signature.
    """
    _require(document.get("trial_native_qa_receipt_schema_version")==2,"Wrong Trial receipt schema")
    _require(document.get("execution_scope") == "candidate_isolated", "QA did not run in a candidate namespace")
    original,_=reference(root,document.get("source_observation"))
    allowed_changes={"trial_native_qa_receipt_schema_version","created_at","local_verification","source_observation","status","decision","target","offline_verified","finalize_snapshot"}
    _require(all(document.get(k)==v for k,v in original.items() if k not in allowed_changes) and set(document)-set(original)<=allowed_changes,"Attestation altered the original observation")
    _require(plan.get("control_plane",{}).get("kind")=="qualified_single_day_paper_trial","Wrong control plane")
    _require(document.get("release_id")==plan.get("release_id") and document.get("plan",{}).get("sha256")==plan_sha256,"Receipt belongs to another release/plan")
    loaded_plan,_=reference(root,document.get("plan"))
    _require(loaded_plan==plan,"Receipt references a different frozen plan")
    snapshot=plan.get("plan_snapshot",{})
    required_scenarios={s.get("scenario_id"):s.get("layer") for s in snapshot.get("scenarios",[]) if s.get("required") is True and s.get("layer")!="real_market_canary"}
    _require(required_scenarios=={key:value[0] for key,value in TRIAL_SCENARIOS.items()},"Trial Plan contains an unimplemented or missing required scenario")
    scope=snapshot.get("acceptance_scope",{})
    _require(scope.get("runtime_context")==document.get("active_context"),"Receipt is not bound to the frozen active Context")
    active,_=reference(root,document.get("active_context"))
    _require(active.get("trial_context_schema_version")==1 and active.get("mode")=="paper" and active.get("status")=="active" and active.get("product")=="TMF" and active.get("execution_session")=="day" and active.get("simulation") is True and active.get("live_effect")=="none","Active Context scope is invalid")
    _require(active.get("eligible_strategy_id")==scope.get("strategy_id") and active.get("eligible_strategy_version")==scope.get("strategy_version") and active.get("trial_date")==scope.get("trial_date"),"Trial identity differs from the QA target")
    _require(active.get("maximum_total_contracts")==1 and active.get("maximum_planned_loss_twd")==scope.get("frozen_planned_loss_twd") and active.get("maximum_planned_loss_twd",0)<=4000,"Trial loss scope changed")
    image=document.get("image",{})
    _require(image.get("bound_digest")==active.get("exact_image_digest")==scope.get("exact_image_digest"),"Image digest differs from Context")
    ids=[image.get(key) for key in ("bound_image_id","qa_image_id")]
    _require(all(isinstance(v,str) and re.fullmatch(r"sha256:[a-f0-9]{64}",v) for v in ids) and len(set(ids))==1,"Actual image content IDs differ")
    # The bound image identity is the local image ID itself (no registry digest
    # exists for a local build), so the QA host must have resolved exactly it.
    _require(image.get("bound_image_id")==image["bound_digest"],"Bound digest is not the local image ID")
    isolation=document.get("qa_isolation",{})
    _require(isolation.get("network_mode")=="none" and isolation.get("readonly_rootfs") is True and isolation.get("privileged") is False,"QA container isolation is invalid")
    mounts=isolation.get("mounts",[])
    run_root=document.get("run_root","")
    _require(isinstance(run_root,str) and re.fullmatch(r"workspace/qa/evidence/native-trial/[A-Za-z0-9._-]+/[a-f0-9]{32}",run_root),"QA output root is invalid")
    candidate_base = "/srv/aiql/candidates/" + plan["release_id"] + "/" + run_root.rsplit("/", 1)[-1] + "/"
    expected_sources = {"/run/aiql-candidate/request.json": ("request.json", True), "/opt/aiql/workspace/automation/runtime-control": ("runtime-control", False), "/opt/aiql/workspace/qa": ("qa", False), "/var/lib/aiql": ("runtime", False)}
    if len(mounts) == 7:
        strategy_id, version = active["eligible_strategy_id"], active["eligible_strategy_version"]
        _require(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", strategy_id) is not None and re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version) is not None, "Candidate strategy identity is invalid")
        admission = "workspace/validation/provisional-paper/" + strategy_id + "-" + version + ".json"
        _require(active.get("qualification_reference", {}).get("path") == admission, "Candidate admission path differs")
        expected_sources.update({"/opt/aiql/strategies/library/" + strategy_id + "/" + version + ".yaml": ("assets/definition", True), "/opt/aiql/strategies/state/" + strategy_id + "/" + version + ".json": ("assets/state", True), "/opt/aiql/" + admission: ("assets/admission", True)})
    elif len(mounts) == 9:
        from tools.ops.lib.paper_configuration import checksum, data_path, regular_file
        strategy_id, version = active["eligible_strategy_id"], active["eligible_strategy_version"]
        _require(re.fullmatch(r"[A-Za-z0-9_-]{1,128}", strategy_id) is not None and re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", version) is not None, "Candidate strategy identity is invalid")
        admission, _ = reference(root, active["qualification_reference"])
        references = (active["qualification_reference"], active["paper_signal_config_reference"], admission["assessment"]["data_contract_reference"])
        for ref in references:
            reference_bytes(root, ref)
        for ref in references[1:]:
            data_path(ref["path"])
        paths = [f"strategies/library/{strategy_id}/{version}.yaml", f"strategies/state/{strategy_id}/{version}.json", *(ref["path"] for ref in references)]
        _require(paths[2] == f"workspace/validation/provisional-paper/{strategy_id}-{version}.json", "Candidate admission path differs")
        for path in paths:
            expected_sources["/opt/aiql/" + path] = ("assets/" + checksum(regular_file(root / path)) + ".data", True)
    _require(isinstance(mounts,list) and {m.get("destination") for m in mounts} == set(expected_sources), "Unexpected QA mounts")
    _require(len(mounts) == len(expected_sources) and all(m.get("source") == candidate_base + expected_sources[m["destination"]][0] and m.get("read_only") is expected_sources[m["destination"]][1] for m in mounts), "QA mounts are not confined to the candidate namespace")
    _require(document.get("transaction_authority") is False and document.get("broker_access") is False and document.get("live_effect")=="none","QA claims transaction authority")
    unchanged_paper(document.get("before"), document.get("after"))
    _require(_time(document["started_at"])>=_time(plan["frozen_at"]) and _time(document["completed_at"])>=_time(document["started_at"]),"QA execution predates its Frozen Plan")
    groups=document.get("groups",{})
    _require(set(groups)==TRIAL_GROUPS and all(g.get("status")=="passed" for g in groups.values()),"A required native QA facet is missing or failed")
    smoke=document.get("native_smoke",{})
    payload=smoke.get("payload",{})
    required={"cycle_created","claim_acquired","duplicate_claim_rejected","invalid_token_rejected","heartbeat_recorded","terminal_recorded","terminal_replay_idempotent","terminal_conflict_rejected","terminal_readback","event_chain_valid"}
    checks=payload.get("control_checks",{})
    control_trace=payload.get("control_trace",[])
    _require(payload.get("agent_paper_control_smoke_schema_version")==2 and set(checks)==required and all(v is True for v in checks.values()),"Control lifecycle checks are incomplete")
    _require([e.get("type") for e in control_trace]==["cycle.opened","schedule.claimed","schedule.heartbeat","schedule.terminal"],"Control trace is incomplete")
    _require(hashlib.sha256(json.dumps(control_trace,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()==payload.get("control_trace_sha256"),"Control trace hash differs")
    _require(payload.get("candidate_release_id")==plan["release_id"] and payload.get("task_context_sha256")==document.get("rehearsal_context",{}).get("sha256") and payload.get("zero_transaction_authority") is True,"Control smoke belongs to another Context")
    rehearsal,_=reference(root,document.get("rehearsal_context"))
    comparison=dict(rehearsal)
    _require(comparison.get("status")=="rehearsal" and comparison.get("task_id")=="qualified-single-day-paper-trial-rehearsal-"+active["trial_date"].replace("-",""),"Rehearsal identity is invalid")
    comparison["status"]=active["status"];comparison["task_id"]=active["task_id"]
    _require(comparison==active,"Rehearsal changed an authority or data binding")
    _require(document.get("database_verification",{}).get("passed") is True and document.get("release_verification",{}).get("passed") is True,"Native database/release verification failed")
    db=document["database_verification"]
    _require(db.get("integrity_check")=="ok" and db.get("event_chain",{}).get("passed") is True and db.get("foreign_key_failures")==[] and db.get("foreign_keys") is True and db.get("journal_mode")=="wal","Database facet lacks its native checks")
    verification=document["release_verification"]
    _require(verification.get("release_id")==plan["release_id"] and verification.get("manifest_match") is True and verification.get("fingerprint_match") is True and verification.get("drift")==[] and verification.get("semantic_cross_bindings",{}).get("passed") is True,"Binding integrity facet is invalid")
    tests=document.get("tests",[])
    _require(isinstance(tests,list) and tests and all(t.get("exit_code")==0 and t.get("executed",0)>0 and t.get("skipped")==0 for t in tests),"QA tests failed, skipped or did not execute")
    _require({t.get("suite") for t in tests}==set(GO_TESTS)|set(PYTHON_TESTS) and len(tests)==len(GO_TESTS)+len(PYTHON_TESTS),"Native test suite coverage changed")
    for test in tests:
        output,raw=reference(root,test.get("output"))
        _require(output.get("exit_code")==0 and output.get("test_names")==test.get("test_names") and len(output.get("test_names",[]))==test.get("executed"),"Native test output does not support the summary")
        if test["suite"] in GO_TESTS:
            _require(set(test["test_names"])==set(GO_TESTS[test["suite"]]),"Required Go tests were not executed")
            observed_names=re.findall(r"(?m)^--- PASS: ([A-Za-z0-9_]+) \(",output.get("stdout",""))
            _require(observed_names==test["test_names"],"Go stdout does not prove the declared execution list")
            if test["suite"]=="agentpaperexecution":
                traces=re.findall(r"(?m)^AIQL_NATIVE_TRIAL_TRACE (.+)$",output.get("stdout",""))
                _require(len(traces)==1 and json.loads(traces[0])==document.get("day_trace"),"Declared day trace differs from the actual test stdout")
        else:
            observed_names=re.findall(r"(?m)^(test[^\n]+) \.\.\. ok$",output.get("stderr",""))
            count=re.search(r"Ran (\d+) tests?",output.get("stderr",""))
            _require(count is not None and int(count.group(1))==len(observed_names) and observed_names==test["test_names"],"Python stderr does not prove the declared execution list")
            _require(PYTHON_REQUIRED_TESTS[test["suite"]]<={name.split(" (")[0] for name in observed_names},"Required Python cases were not executed")
        _require("SKIP" not in output.get("stdout","") and "skipped" not in output.get("stderr","").lower(),"Native test output contains a skip")
    trace=document.get("day_trace",{})
    _require(trace.get("context_sha256")==document["active_context"]["sha256"] and trace.get("clock")=="simulated" and trace.get("broker")=="fake_only","Accelerated session used another Context or a real Broker")
    _require(trace.get("strategy_id")==active["eligible_strategy_id"] and trace.get("strategy_version")==active["eligible_strategy_version"] and trace.get("maximum_planned_loss_twd")==active["maximum_planned_loss_twd"],"Accelerated session strategy or cap differs")
    handoff=trace.get("input_handoff",{})
    _require(all(handoff.get(key) is True for key in ("capture_passed","worker_fallback_passed","handoff_accepted")) and handoff.get("context_sha256")==document["active_context"]["sha256"] and handoff.get("task_id")==active["task_id"] and handoff.get("broker")=="fake_host_tool_only" and handoff.get("market_data")=="synthetic_fixture_only","Frozen input capture/worker/handoff was not exercised")
    strategy=handoff.get("strategy",{})
    _require(strategy.get("strategy_id")==active["eligible_strategy_id"] and strategy.get("strategy_version")==active["eligible_strategy_version"] and strategy.get("stage")==active["eligible_strategy_stage"],"Input handoff used another strategy")
    for folder,extension,key in (("library","yaml","definition_sha256"),("state","json","state_sha256")):
        path=root/"strategies"/folder/active["eligible_strategy_id"]/(active["eligible_strategy_version"]+"."+extension)
        _require(hashlib.sha256(path.read_bytes()).hexdigest()==strategy.get(key),"Input handoff strategy bytes differ from the exact image")
    _require([row.get("path") for row in handoff.get("market_roots",[])]==active["market_evidence_roots"],"Input capture omitted a frozen data root")
    accepted=handoff.get("receipt",{})
    _require(re.fullmatch(r"[a-f0-9]{64}",str(handoff.get("input_sha256",""))) and accepted.get("input_sha256")==handoff["input_sha256"] and accepted.get("trading_date")==active["trial_date"] and accepted.get("operational_release_id")==plan["release_id"] and accepted.get("action")=="cash" and accepted.get("simulation") is True and accepted.get("live_effect")=="none","Input handoff receipt is invalid")
    cases=trace.get("cases",[])
    _require({c.get("case") for c in cases}=={"long_eod","short_eod","protective_stop","cash","backup_safety"} and len(cases)==5,"Accelerated session cases missing")
    for case in cases:
        if case["case"]=="backup_safety":
            safety=case.get("independent_safety",{})
            _require(case.get("result",{}).get("exit_reason")=="end_of_day_close_failed" and all(safety.get(k) is True for k in ("was_open","flattened","reconciled")) and case.get("order_count")==3 and case.get("logical_close_at")==active["trial_date"]+"T13:44:00+08:00","Independent bound Trial safety was not exercised")
        else:
            _require(case.get("result",{}).get("end_of_day_flat") is True and case.get("result",{}).get("reconciled") is True and case.get("order_count")== (0 if case["case"]=="cash" else 2),"Accelerated session terminal is unsafe")
            if case["case"] in {"long_eod","short_eod"}:
                _require(case.get("logical_close_at")==active["trial_date"]+"T13:43:00+08:00","Primary exit clock differs from the approved rule")
    verification,_=reference(root,document.get("local_verification"))
    _require(verification.get("trial_candidate_verification_schema_version")==1 and verification.get("status")=="candidate_verified" and verification.get("timers_activated") is False and verification.get("broker_access") is False and verification.get("live_effect")=="none","Host verification is invalid")
    _require(verification.get("observation_sha256")==document["source_observation"]["sha256"],"Host verification does not identify this observation")
    _require(verification.get("candidate")==plan["release_id"]+"/"+run_root.rsplit("/",1)[-1] and verification.get("release_id")==plan["release_id"],"Host verification belongs to another candidate")
    _require(verification.get("image",{}).get("bound_image_id")==image["bound_image_id"] and verification.get("image",{}).get("qa_image_id")==image["qa_image_id"],"Host verification binds another image")
    _require(verification.get("protected_paper_state_sha256")==document["before"]["protected_paper_state_sha256"],"Host verification binds another Paper state")
    control=verification.get("host_control",{})
    _require(all(isinstance(control.get(key),str) and re.fullmatch(r"[a-f0-9]{64}",control[key]) for key in ("bundle_sha256","binary_sha256")),"Host verification lacks the control identity")
    _require(verification.get("qa_exit_code")==0,"Host verification records a failed QA run")
    _require(_time(verification["verified_at"])>=_time(document["completed_at"]),"Host verification predates the collector")
    return True
