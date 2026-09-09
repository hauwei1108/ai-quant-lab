#!/usr/bin/python3
"""Bounded Host collector for the existing Trial control action; never trades."""
from __future__ import annotations
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import uuid

ROOT=pathlib.Path("/srv/aiql/paper")
PAPER="aiql-paper"
TIMERS=["aiql-agent-paper-"+s+".timer" for s in ("decision-premarket","decision-intraday","session","eod")]+["aiql-qualified-paper-trial-"+s+".timer" for s in ("decision-premarket","decision-intraday","session","eod")]

def now(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def digest(raw): return hashlib.sha256(raw).hexdigest()
def wire(value): return (json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))+"\n").encode()
def run(argv,timeout=180):
    return subprocess.run(argv,check=True,capture_output=True,timeout=timeout).stdout
def json_run(argv,timeout=180): return json.loads(run(argv,timeout))
def ops(*arguments):
    value=json_run(["docker","exec",PAPER,"/opt/aiql/bin/entrypoint","/opt/venv/bin/python","-B","/opt/aiql/tools/ops/bin/ops.py","--db","/var/lib/aiql/runtime.sqlite3",*arguments])
    if value.get("status")!="ok": raise RuntimeError("Native Ops command failed")
    return value["data"]
def publish(path,value):
    return publish_bytes(path,wire(value))
def publish_bytes(path,raw):
    path.parent.mkdir(parents=True,exist_ok=True)
    descriptor=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o440)
    with os.fdopen(descriptor,"wb") as stream: stream.write(raw);stream.flush();os.fsync(stream.fileno())
    os.chown(path,10001,10001)
    return {"path":path.relative_to(ROOT).as_posix(),"sha256":digest(raw)}
def inspect(name): return json_run(["docker","inspect",name])[0]
def host_snapshot():
    timers={}
    for unit in TIMERS:
        value=run(["systemctl","show",unit,"--property=UnitFileState","--property=ActiveState"]).decode()
        fields=dict(line.split("=",1) for line in value.splitlines() if "=" in line)
        row={"unit_file_state":fields.get("UnitFileState"),"active_state":fields.get("ActiveState")}
        if row!={"unit_file_state":"disabled","active_state":"inactive"}: raise RuntimeError("Trial QA requires safely paused timers")
        timers[unit]=row
    live=inspect("aiql-live")["State"]["Status"]
    if live not in ("created","exited"): raise RuntimeError("Live must be stopped")
    return {"observed_at":now(),"timers":timers,"live_state":live}
def ssm_lineage():
    pid=os.getppid()
    pattern=re.compile(rb"/var/lib/amazon/ssm/(i-[a-z0-9]+)/document/orchestration/([a-f0-9-]{36})/")
    for _ in range(16):
        if pid<=1: break
        try:
            command=pathlib.Path("/proc/%s/cmdline"%pid).read_bytes()
            found=pattern.search(command)
            if found:return {"instance_id":found[1].decode(),"command_id":found[2].decode(),"origin":"ssm_ancestor_script_path","provider_terminal":"pending"}
            fields=pathlib.Path("/proc/%s/stat"%pid).read_text().rsplit(")",1)[1].split()
            pid=int(fields[1])
        except (OSError,ValueError,IndexError):break
    raise RuntimeError("SSM invocation lineage is unavailable")

def verify(envelope):
    release=envelope["release_id"]
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}",release): raise RuntimeError("Invalid release id")
    pending=ROOT/"runtime/qualified-single-day-paper-trial-context.pending.json"
    rehearsal_raw=pending.read_bytes();rehearsal=json.loads(rehearsal_raw)
    metadata=ops("paper-trial","qa-metadata","--release-id",release,"--context-sha256",digest(rehearsal_raw))
    if metadata.get("native_smoke") is None:raise RuntimeError("Native control smoke is missing")
    active_path=ROOT/metadata["active_context"]["path"];active_raw=active_path.read_bytes();active=json.loads(active_raw)
    if digest(active_raw)!=metadata["active_context"]["sha256"]:raise RuntimeError("Active Context changed")
    image=active["exact_image_digest"]
    bound=json_run(["docker","image","inspect",image])[0]
    paper=inspect(PAPER)
    if paper["Image"]!=bound["Id"] or image not in bound.get("RepoDigests",[]):raise RuntimeError("Paper is not running the bound image content")
    started=now();before=host_snapshot();lineage=ssm_lineage()
    run_root=ROOT/"workspace/qa/evidence/native-trial"/release/uuid.uuid4().hex
    run_root.mkdir(parents=True);os.chown(run_root,10001,10001);os.chmod(run_root,0o770)
    relative=run_root.relative_to(ROOT).as_posix();output=relative+"/tests.json"
    name="aiql-trial-qa-"+uuid.uuid4().hex[:12]
    create=["docker","create","--name",name,"--network","none","--read-only","--user","10001:10001","--cap-drop","ALL","--security-opt","no-new-privileges:true","--memory","768m","--cpus","1","--pids-limit","256","--tmpfs","/tmp:rw,nosuid,nodev,size=384m","--env","AIQL_ENVIRONMENT=development","--env","AIQL_TRIAL_QA_ISOLATED=1","--mount","type=bind,src="+str(active_path.parent)+",dst=/opt/aiql/workspace/automation/runtime-control/contexts,readonly","--mount","type=bind,src="+str(run_root)+",dst=/opt/aiql/"+relative,image,"/opt/venv/bin/python","-B","/opt/aiql/tools/ops/bin/ops.py","paper-trial","qa-run","--context",metadata["active_context"]["path"],"--output",output,"--image-digest",image]
    run(create)
    try:
        qa=inspect(name)
        if qa["Image"]!=bound["Id"]:raise RuntimeError("QA image content differs")
        result=run(["docker","start","-a",name],timeout=900)
        terminal=inspect(name)
        if terminal["State"]["ExitCode"]!=0:raise RuntimeError("Isolated QA container failed")
        tests=json.loads((ROOT/output).read_bytes())
        after=host_snapshot();database=ops("db","verify");release_verification=ops("release","verify","--release-id",release)
        rehearsal_ref=publish_bytes(run_root/"rehearsal-context.json",rehearsal_raw)
        document={"trial_native_qa_observation_schema_version":1,"created_at":now(),"started_at":started,"completed_at":now(),"release_id":release,"plan":metadata["plan"],"active_context":metadata["active_context"],"rehearsal_context":rehearsal_ref,"manifest":metadata["manifest"],"run_root":relative,"ssm_lineage":lineage,"image":{"bound_digest":image,"bound_image_id":bound["Id"],"paper_image_id":paper["Image"],"qa_image_id":qa["Image"],"repo_digests":bound.get("RepoDigests",[])},"qa_isolation":{"network_mode":qa["HostConfig"]["NetworkMode"],"readonly_rootfs":qa["HostConfig"]["ReadonlyRootfs"],"privileged":qa["HostConfig"]["Privileged"],"mounts":[{"destination":m["Destination"],"source":m["Source"],"read_only":not m["RW"]} for m in qa["Mounts"] if m["Type"]=="bind"]},"before":before,"after":after,"native_smoke":metadata["native_smoke"],"database_verification":database,"release_verification":release_verification,"tests":tests["tests"],"day_trace":tests["day_trace"],"groups":{name:{"status":"passed"} for name in ("context_contract","database","signal_cost_replay","control_smoke","failure_rejection","day_e2e")},"transaction_authority":False,"broker_access":False,"live_effect":"none","producer":{"path":"deploy/host/trial_qa.py","sha256":digest(pathlib.Path(__file__).read_bytes()),"trust":"procedural_native_cli","cryptographic_issuer_signature_verified":False}}
        reference=publish(run_root/"observation.json",document)
        print(json.dumps({"status":"native_qa_observed","observation":reference,"ssm_lineage":lineage,"provider_terminal":"pending","live_effect":"none"},separators=(",",":")))
    finally:
        subprocess.run(["docker","rm","-f",name],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def finalize(envelope):
    reference=envelope.get("qa_observation",{})
    relative=reference.get("path","")
    if not re.fullmatch(r"workspace/qa/evidence/native-trial/[A-Za-z0-9._-]+/[a-f0-9]{32}/observation.json",relative):raise RuntimeError("Invalid reviewed observation path")
    raw=(ROOT/relative).read_bytes()
    if digest(raw)!=reference.get("sha256"):raise RuntimeError("Reviewed observation changed")
    observed=json.loads(raw)
    if observed["release_id"]!=envelope["release_id"]:raise RuntimeError("Reviewed release changed")
    metadata=ops("paper-trial","qa-metadata","--release-id",envelope["release_id"],"--context-sha256",observed["rehearsal_context"]["sha256"])
    if metadata["plan"]!=observed["plan"] or metadata["active_context"]!=observed["active_context"]:raise RuntimeError("Frozen QA bindings changed")
    image=observed["image"]["bound_digest"]
    bound=json_run(["docker","image","inspect",image])[0]
    if inspect(PAPER)["Image"]!=bound["Id"] or bound["Id"]!=observed["image"]["bound_image_id"]:raise RuntimeError("Paper image changed after verification")
    key=envelope.get("ssm_terminal_object_key","")
    if not re.fullmatch(r"paper-controls/[A-Za-z0-9._-]+[.]json",key):raise RuntimeError("Invalid provider terminal object")
    provider=run(["aws","s3","cp","s3://"+os.environ["ARTIFACT_BUCKET"]+"/"+key,"-","--region",os.environ["REGION"],"--only-show-errors"])
    if len(provider)>131072 or digest(provider)!=envelope.get("ssm_terminal_sha256"):raise RuntimeError("Provider terminal bytes changed")
    terminal=json.loads(provider)
    if terminal.get("CommandId")!=observed["ssm_lineage"]["command_id"] or terminal.get("InstanceId")!=observed["ssm_lineage"]["instance_id"] or terminal.get("Status")!="Success" or terminal.get("ResponseCode")!=0 or reference["sha256"] not in terminal.get("StandardOutputContent",""):raise RuntimeError("Provider did not confirm the reviewed invocation")
    folder=(ROOT/relative).parent/"finalization"/digest((reference["sha256"]+digest(provider)).encode())[:32]
    folder.mkdir(parents=True,exist_ok=True);os.chown(folder,10001,10001);os.chmod(folder,0o770)
    current_snapshot=host_snapshot()
    receipt_path=folder/"receipt.json"
    if receipt_path.exists():
        previous=json.loads(receipt_path.read_bytes())
        if previous.get("source_observation")!=reference or previous.get("provider_terminal",{}).get("sha256")!=digest(provider):raise RuntimeError("Existing finalization differs")
        receipt={"path":receipt_path.relative_to(ROOT).as_posix(),"sha256":digest(receipt_path.read_bytes())}
    else:
        provider_path=folder/"provider-terminal.json"
        if provider_path.exists():
            if provider_path.read_bytes()!=provider:raise RuntimeError("Existing provider terminal differs")
            provider_ref={"path":provider_path.relative_to(ROOT).as_posix(),"sha256":digest(provider)}
        else:provider_ref=publish_bytes(provider_path,provider)
        attested={**observed,"trial_native_qa_receipt_schema_version":1,"created_at":now(),"source_observation":reference,"provider_terminal":provider_ref,"finalize_snapshot":current_snapshot,"status":"passed","decision":"offline_release_ready","target":"offline_release","offline_verified":True}
        receipt=publish(receipt_path,attested)
    result=ops("paper-trial","qa-finalize","--release-id",envelope["release_id"],"--receipt",receipt["path"],"--qa-owner",envelope["qa_owner"])
    print(json.dumps({"status":"qa_finalized_canary_not_activated","result":result,"live_effect":"none"},separators=(",",":")))

if __name__=="__main__":
    envelope=json.loads(pathlib.Path(sys.argv[1]).read_bytes())
    if envelope.get("qa_phase")=="verify":verify(envelope)
    elif envelope.get("qa_phase")=="finalize":finalize(envelope)
    else:raise SystemExit("Unsupported native QA phase")
