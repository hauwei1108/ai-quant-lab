"""Process adapter used only by the Dashboard runner behaviour tests."""
import json
import os
from pathlib import Path
import sys

name = sys.argv[1]
args = sys.argv[2:]
state_path = Path(os.environ["AIQL_RUNNER_FAKE_STATE"])
state = json.loads(state_path.read_text())
call = {"name": name, "args": args}
state["calls"].append(call)


def done(code=0, value=""):
    state_path.write_text(json.dumps(state))
    if value:
        print(value)
    raise SystemExit(code)


if name == "aiql-agent-paper":
    if args == ["configuration-mounts"]:
        # The Go control plane streams its events first and ends with the result.
        print(json.dumps({"stage": "host.control", "status": "observed", "occurred_at": "2026-10-23T09:00:00+08:00"}))
        if state.get("configuration_fails"):
            done(1, json.dumps({"status": "error", "error_code": "paper_configuration_pointer_changed", "transaction_authority": False, "live_effect": "none"}))
        mounts = state.get("configuration_mounts", [{"source": "/srv/aiql/paper/configuration/strategies", "target": "/opt/aiql/strategies"}])
        done(value=json.dumps({"status": "ok", "mounts": mounts, "transaction_authority": False, "live_effect": "none"}))
    done(2)

if name == "docker":
    action = args[0]
    if args[:2] == ["image", "inspect"]:
        done(0 if args[-1] in state["images"] else 1)
    if action == "inspect":
        item = state["containers"].get(args[-1])
        if item is None:
            done(1)
        done(value=item["image"])
    if action == "rm":
        state["containers"].pop(args[-1], None)
        done()
    if action == "create":
        target = args[args.index("--name") + 1]
        state["containers"][target] = {"image": args[-1], "state": "created"}
        done()
    if action == "exec":
        done(0 if state.get("paper_running") else 1)
    if action == "pull":
        done(1)
    if action == "run":
        call["stdin"] = sys.stdin.read()
        done(state.get("run_exit", 0))
    done(2)
done(2)
