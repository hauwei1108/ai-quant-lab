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


if name == "aiql-host":
    if args == ["container-name", "paper"]:
        done(value="aiql-operational")
    if args == ["configuration-mounts"]:
        if state.get("configuration_fails"):
            done(1)
        done(value="/srv/aiql/paper/configuration/strategies|/opt/aiql/strategies")
    done(2)

if name == "aws":
    if state.get("aws_fails"):
        print("An error occurred (AccessDeniedException) when calling the GetSecretValue operation", file=sys.stderr)
        done(255)
    done(value='{"google_client_id":"id","google_client_secret":"fixture-secret","allowed_email":"owner@example.test"}')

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
