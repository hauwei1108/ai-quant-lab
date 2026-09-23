#!/usr/bin/env python3
"""One bounded strategy switch. Production and isolated tests cross this seam.

The Host owns the control lock for the whole call. The only durable operation
history is canonical SQLite; the root-owned pending file is crash recovery
material and disappears after a verified terminal state.
"""
from __future__ import annotations

import argparse
import base64
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess

from paper_configuration import checksum, mounts, regular_file

TAIPEI = timezone(timedelta(hours=8))
LEGACY_FIXED = tuple("aiql-agent-paper-" + phase for phase in ("decision-premarket", "decision-intraday", "session", "eod"))
PORTFOLIO_ONLY = ("aiql-portfolio-paper-tick",)
PORTFOLIO = (*LEGACY_FIXED[:2], *PORTFOLIO_ONLY)
FIXED = LEGACY_FIXED
ALL_FIXED = (*LEGACY_FIXED, *PORTFOLIO_ONLY)
TRIAL = tuple("aiql-qualified-paper-trial-" + phase for phase in ("decision-premarket", "decision-intraday", "session", "eod"))
CONTEXTS = ("agent-paper-runtime-context.json", "qualified-single-day-paper-trial-runtime-context.json")
CANDIDATE = re.compile(r"[A-Za-z0-9._-]{1,128}/[a-f0-9]{32}")


def fixed_schedule(state):
    active = {unit for unit in ALL_FIXED if state["timers"].get(unit, {"ActiveState": "inactive"})["ActiveState"] == "active"}
    legacy, portfolio = set(LEGACY_FIXED), set(PORTFOLIO)
    if not active:
        return "paused"
    if active == legacy:
        return "legacy"
    if active == portfolio:
        return "portfolio"
    raise UnsafeState("fixed Paper schedule is partial or mixed")


class UnsafeState(RuntimeError):
    """No automatic resumption is permissible until reconciliation succeeds."""


class SwitchFailed(RuntimeError):
    def __init__(self, result):
        self.result = result
        super().__init__(result["reason"])


def switch(request, host):
    """Select verified data, apply once, and restore the original configuration on failure."""
    host.validate_request(request)
    if host.pending():
        # A killed process must recover its existing work before any new switch.
        try:
            target = host.resolve(request)
            try:
                current = host.snapshot()
            except (RuntimeError, OSError):
                current = None  # The container may have been lost mid-recreate.
            if current is not None and host.matches(current, target):
                result = host.result(target, replayed=True)
                host.record(result)
                host.clear_pending()
                return result
            host.require_window(request["trial_date"])
            host.restore(host.pending())
            host.clear_pending()
        except Exception as error:
            host.hold_for_recovery()
            raise SwitchFailed({"status": "recovery_required", "configured": False, "reason": str(error), "live_effect": "none"}) from error
    target = host.resolve(request)
    before = host.snapshot()
    if host.matches(before, target):
        return host.result(target, replayed=True)
    host.precheck(target, before)
    host.save_pending(before)
    try:
        host.pause()
        host.verify_flat()
        host.install(target)
        host.admit(target)
        host.activate(target)
        if not host.matches(host.snapshot(), target):
            raise RuntimeError("target configuration or timers did not reach the requested state")
        result = host.result(target, replayed=False)
        host.record(result)
        host.clear_pending()
        return result
    except Exception as error:
        restored = False
        if not isinstance(error, UnsafeState):
            try:
                host.restore(before)
                restored = True
            except Exception:
                host.hold_for_recovery()
        else:
            host.hold_for_recovery()
        result = {"status": "switch_failed_original_restored" if restored else "recovery_required", "configured": False, "original_restored": restored, "strategy_id": request["strategy_id"], "strategy_version": request["strategy_version"], "trial_date": request["trial_date"], "reason": str(error), "runtime_started": "not_observed", "full_cycle_completed": "not_observed", "live_effect": "none"}
        try:
            host.record(result)
        except Exception:
            # Preserve recovery material when the canonical record cannot be written.
            raise SwitchFailed(result) from error
        if restored:
            host.clear_pending()
        raise SwitchFailed(result) from error


class Host:
    def __init__(self):
        self.candidates = Path("/srv/aiql/candidates")
        self.deployments = Path("/srv/aiql/deployments")
        self.runtime = Path("/srv/aiql/paper/runtime")
        self.mirror = Path("/var/lib/aiql")
        self.broker_socket = Path("/run/aiql-broker/broker.sock")
        self.paper = Path("/srv/aiql/paper")
        self.pending_path = Path("/var/lib/aiql-host/paper-switch.pending.json")
        self.gate = Path("/var/lib/aiql-host/RECOVERY_REQUIRES_RECONCILIATION")
        self.pointer = self.deployments / "paper.configuration"

    def canonicalize_paper_layout(self):
        # RuntimeLayoutAssociation explicitly installs this one legacy alias.
        # Resolve that directory once; every Context/candidate file beneath it
        # still goes through the strict regular-file and parent checks.
        if self.paper.is_symlink():
            canonical = self.paper.with_name("operational")
            if self.paper.readlink() != canonical or canonical.is_symlink() or not canonical.is_dir() or self.runtime != self.paper / "runtime":
                raise UnsafeState("unexpected Paper storage alias")
            self.paper = canonical
            self.runtime = canonical / "runtime"

    def call(self, *command, input=None):
        # FD 9 is the inherited, still-held Host control lock. Children verify
        # the descriptor's inode instead of trusting an environment flag.
        result = subprocess.run(command, input=input, capture_output=True, text=True,
                                encoding="utf-8", timeout=240, pass_fds=(9,))
        if result.returncode:
            raise RuntimeError(Path(command[0]).name + " " + str(command[1:3]) + " exited " + str(result.returncode))
        return result.stdout

    def ops(self, *args, input=None):
        raw = self.call("docker", "exec", "-i", "aiql-operational", "/opt/venv/bin/python", "-B", "/opt/aiql/tools/ops/bin/ops.py", "--db", "/var/lib/aiql/runtime.sqlite3", *args, input=input)
        value = json.loads(raw)
        if value.get("status") != "ok":
            raise RuntimeError("canonical Ops command was rejected")
        return value["data"]

    def validate_request(self, request):
        if not isinstance(request, dict) or set(request) != {"strategy_id", "strategy_version", "trial_date"} or any(not isinstance(value, str) for value in request.values()) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", request["strategy_id"]) or not re.fullmatch(r"[0-9]+[.][0-9]+[.][0-9]+", request["strategy_version"]):
            raise ValueError("provide only strategy_id, strategy_version and trial_date")
        if datetime.strptime(request["trial_date"], "%Y-%m-%d").date().isoformat() != request["trial_date"]:
            raise ValueError("invalid trial date")

    def pending(self):
        return json.loads(regular_file(self.pending_path)) if self.pending_path.exists() else None

    @staticmethod
    def write(path, raw):
        if path.is_symlink() or any(parent.is_symlink() for parent in path.parents):
            raise ValueError("symlink in switch installation")
        path.parent.mkdir(parents=True, exist_ok=True)
        pending = path.with_name(path.name + ".pending")
        with pending.open("xb") as output:
            output.write(raw)
            output.flush()
            os.fsync(output.fileno())
        pending.chmod(0o640)
        if hasattr(os, "chown"):
            os.chown(pending, 0, 10001)
        pending.replace(path)
        if os.name != "nt":
            descriptor = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(descriptor)
            finally:
                os.close(descriptor)

    def save_pending(self, before):
        self.write(self.pending_path, json.dumps(before, sort_keys=True).encode())

    def clear_pending(self):
        self.pending_path.unlink(missing_ok=True)

    def load_candidate(self, directory):
        if any(path.is_symlink() for path in (directory, *directory.rglob("*"))):
            raise ValueError("candidate contains a symlink")
        request_raw = regular_file(directory / "request.json")
        request = json.loads(request_raw)
        context = request["runtime_context"]
        release, nonce = directory.relative_to(self.candidates).parts
        result_root = directory / "qa/evidence/native-trial" / release / nonce
        accepted = json.loads(regular_file(directory / "attestation/finalized.json"))
        receipt_raw = regular_file(result_root / "receipt.json")
        receipt = json.loads(receipt_raw)
        if accepted.get("state") != "candidate_verified" or accepted.get("release_id") != release or accepted.get("timers_activated") is not False or accepted.get("receipt_sha256") != checksum(receipt_raw) or context["operational_release_id"] != release or receipt.get("configuration_sha256") != checksum(request_raw):
            raise ValueError("candidate has no matching independent acceptance")
        active = receipt["active_context"]
        canonical_context = directory / "runtime-control/contexts" / (release + ".json")
        if active["path"] != "workspace/automation/runtime-control/contexts/" + release + ".json" or checksum(regular_file(canonical_context)) != active["sha256"] or json.loads(regular_file(canonical_context)) != context:
            raise ValueError("candidate Context differs from its reviewed receipt")
        if receipt["image"]["bound_digest"] != context["exact_image_digest"]:
            raise ValueError("candidate image differs from its reviewed receipt")
        mounts(directory, complete=True)
        return {"candidate": release + "/" + nonce, "request_sha256": checksum(request_raw), "context": context, "context_sha256": active["sha256"], "receipt": "workspace/qa/evidence/native-trial/" + release + "/" + nonce + "/receipt.json", "qa_decision": accepted["qa_decision"]}

    def resolve(self, request):
        image = regular_file(self.deployments / "paper.current").decode().strip()
        matches = []
        for acceptance in sorted(self.candidates.glob("*/*/attestation/finalized.json")):
            directory = acceptance.parents[1]
            if not CANDIDATE.fullmatch(directory.relative_to(self.candidates).as_posix()):
                continue
            context = json.loads(regular_file(directory / "request.json"))["runtime_context"]
            if (context.get("eligible_strategy_id"), context.get("eligible_strategy_version"), context.get("trial_date")) != (request["strategy_id"], request["strategy_version"], request["trial_date"]):
                continue
            if context.get("exact_image_digest") == image:
                matches.append(self.load_candidate(directory))
        if not matches:
            raise ValueError("no accepted complete configuration for this strategy/date on the current image; candidate verification is required before switching")
        if len({(row["context_sha256"], tuple((destination, source.name) for source, destination in mounts(self.candidates / row["candidate"], complete=True))) for row in matches}) != 1:
            raise ValueError("multiple different accepted Contexts match the request")
        return matches[0]

    def unit(self, name, *properties):
        raw = self.call("systemctl", "show", name, *("--property=" + item for item in properties))
        result = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        if any(not result.get(key) for key in properties):
            raise UnsafeState("unknown systemd state: " + name)
        return result

    def snapshot(self):
        self.canonicalize_paper_layout()
        containers = json.loads(self.call("docker", "inspect", "aiql-operational", "aiql-live"))
        paper, live = containers
        if paper["State"]["Status"] != "running" or paper["State"].get("Health", {}).get("Status") != "healthy" or live["State"]["Status"] not in ("created", "exited"):
            raise UnsafeState("Paper health or Live isolation is unknown")
        image = regular_file(self.deployments / "paper.current").decode().strip()
        if paper["Config"]["Image"] != image:
            raise UnsafeState("Paper image differs from the selected executable")
        if self.unit("aiql-host-broker.service", "ActiveState")["ActiveState"] != "active" or not self.broker_socket.is_socket():
            raise UnsafeState("Host Broker is unavailable")
        configuration = regular_file(self.pointer).decode() if self.pointer.exists() else None
        expected_mounts = set()
        if configuration:
            pointer = json.loads(configuration)
            if not CANDIDATE.fullmatch(pointer["candidate"]):
                raise UnsafeState("invalid selected configuration")
            directory = self.candidates / pointer["candidate"]
            if checksum(regular_file(directory / "request.json")) != pointer["request_sha256"]:
                raise UnsafeState("selected configuration changed")
            expected_mounts = {(str(source), target, False) for source, target in mounts(directory, complete=True)}
        actual_mounts = {(item["Source"], item["Destination"], item["RW"]) for item in paper["Mounts"] if item["Destination"].startswith(("/opt/aiql/strategies/", "/opt/aiql/workspace/research/", "/opt/aiql/workspace/validation/"))}
        if actual_mounts != expected_mounts:
            raise UnsafeState("Paper mounts differ from the selected configuration")
        finmind = [item for item in paper["Mounts"] if item["Destination"] == "/run/secrets/FINMIND_TOKEN"]
        if len(finmind) > 1 or finmind and (finmind[0]["Source"] != "/run/aiql-secrets/FINMIND_TOKEN" or finmind[0]["RW"] is not False):
            raise UnsafeState("unexpected FinMind secret mount")
        result = {"image": image, "configuration": configuration, "contexts": {}, "timers": {}, "paper_was_active": False, "finmind_mounted": bool(finmind)}
        for name in CONTEXTS:
            for path in (self.runtime / name, self.mirror / name):
                result["contexts"][str(path)] = base64.b64encode(regular_file(path)).decode() if path.exists() else None
        for unit in (*ALL_FIXED, *TRIAL):
            state = self.unit(unit + ".timer", "UnitFileState", "ActiveState")
            if (state["UnitFileState"], state["ActiveState"]) not in (("enabled", "active"), ("disabled", "inactive")):
                raise UnsafeState("partial or unknown Paper timer state")
            result["timers"][unit] = state
        result["paper_was_active"] = any(state["ActiveState"] == "active" for state in result["timers"].values())
        return result

    def matches(self, state, target):
        if self.gate.exists():
            return False
        expected = {"candidate": target["candidate"], "request_sha256": target["request_sha256"]}
        if state["image"] != target["context"]["exact_image_digest"] or not state["configuration"] or json.loads(state["configuration"]) != expected:
            return False
        for unit, timer in state["timers"].items():
            if timer != {"UnitFileState": "enabled" if unit in TRIAL else "disabled", "ActiveState": "active" if unit in TRIAL else "inactive"}:
                return False
        for path, value in state["contexts"].items():
            if path.endswith(CONTEXTS[0]) and value is not None:
                return False
            if path.endswith(CONTEXTS[1]) and (not value or checksum(base64.b64decode(value)) != target["context_sha256"]):
                return False
        inspected = json.loads(self.call("docker", "inspect", "aiql-operational"))[0]
        actual = {(item["Source"], item["Destination"], item["RW"]) for item in inspected["Mounts"]}
        if not all((str(source), destination, False) in actual for source, destination in mounts(self.candidates / target["candidate"], complete=True)):
            return False
        return self.ops("release", "verify", "--release-id", target["context"]["operational_release_id"]).get("state") == "canary"

    def idle(self):
        for unit in (*ALL_FIXED, *TRIAL, "aiql-agent-paper-failure-safety", "aiql-portfolio-paper-failure-safety", "aiql-qualified-paper-trial-failure-safety"):
            if self.unit(unit + ".service", "ActiveState")["ActiveState"] not in ("inactive", "failed"):
                raise UnsafeState("Paper service is still running: " + unit)

    def precheck(self, target, before):
        if self.gate.exists():
            raise UnsafeState("Paper recovery requires reconciliation")
        self.require_window(target["context"]["trial_date"])
        self.idle()
        active_groups = 0
        fixed = fixed_schedule(before)
        fixed_context = before["contexts"][str(self.runtime / CONTEXTS[0])] is not None
        if fixed != "paused" and not fixed_context:
            raise UnsafeState("original fixed Paper schedule has no Context")
        active_groups += int(fixed != "paused")
        trial_active = [before["timers"][unit]["ActiveState"] == "active" for unit in TRIAL]
        trial_context = before["contexts"][str(self.runtime / CONTEXTS[1])] is not None
        if any(trial_active) and (not all(trial_active) or not trial_context):
            raise UnsafeState("original Trial Paper schedule is partial or has no Context")
        active_groups += int(any(trial_active))
        if active_groups > 1:
            raise UnsafeState("two Paper schedules are active")
        # All immutable data and acceptance are checked before the first pause.
        self.load_candidate(self.candidates / target["candidate"])
        capability = self.ops("paper-trial", "switch-capability")
        if capability.get("configuration_switch_version") != 1 or capability.get("configuration_files") != 5 or capability.get("image_digest") != before["image"]:
            raise ValueError("current executable does not support configuration-only switching")

    @staticmethod
    def require_window(day):
        now = datetime.now(TAIPEI)
        if not (day == now.date().isoformat() and (now.hour, now.minute) < (8, 15) or day == (now.date() + timedelta(days=1)).isoformat() and now.hour >= 14):
            raise ValueError("strategy switching is allowed only before 08:15 for today or after 14:00 for tomorrow")

    def pause(self):
        self.call("systemctl", "disable", "--now", *(unit + ".timer" for unit in (*ALL_FIXED, *TRIAL)))
        self.idle()
        for unit in (*ALL_FIXED, *TRIAL):
            if self.unit(unit + ".timer", "UnitFileState", "ActiveState") != {"UnitFileState": "disabled", "ActiveState": "inactive"}:
                raise UnsafeState("Paper pause could not be verified")

    def verify_flat(self):
        hidden = []
        try:
            # recovery-status owns the independent safety lock. Temporarily
            # hide only the fixed scheduler Context it requires absent; always
            # restore it so an unknown position retains its original exit Context.
            path = self.runtime / CONTEXTS[0]
            if path.exists():
                temporary = path.with_name(path.name + ".switch-probe")
                if temporary.exists():
                    raise UnsafeState("interrupted Broker probe requires recovery")
                path.replace(temporary)
                hidden.append((temporary, path))
            broker_context = self.paper / "workspace/automation/agent-paper-broker-context.json"
            if broker_context.exists() and regular_file(broker_context).lstrip().startswith(b"{"):
                # The ordinary session leaves a bounded JSON Context. The
                # registered cleanup verifies zero positions AND orders before
                # removing it; the independent recovery probe can then run.
                self.call("/usr/local/bin/aiql-host", "recover-agent-paper-context")
            result = json.loads(self.call("/usr/local/bin/aiql-agent-paper", "recovery-status"))
            if result.get("status") != "verified" or result.get("simulation") is not True or result.get("production_accessed") is not False or result.get("orders_verified") is not True or any(result.get(key) != 0 for key in ("current_total_contracts", "position_count", "active_order_count", "unknown_order_count")):
                raise ValueError("Broker snapshot is not flat")
        except Exception as error:
            raise UnsafeState("Broker position/order terminal state is unknown; Paper remains paused") from error
        finally:
            for temporary, path in hidden:
                temporary.replace(path)

    def install(self, target):
        directory = self.candidates / target["candidate"]
        self.load_candidate(directory)
        for source_dir, destination in ((directory / "runtime-control", self.paper / "workspace/automation/runtime-control"), (directory / "qa", self.paper / "workspace/qa"), (directory / "finalize-results", self.paper / "workspace/qa/results"), (directory / "finalize-decisions", self.paper / "workspace/qa/decisions")):
            for source in source_dir.rglob("*"):
                if source.is_dir():
                    continue
                raw = regular_file(source, maximum=4 * 1024 * 1024)
                target_path = destination / source.relative_to(source_dir)
                if target_path.exists():
                    if regular_file(target_path, maximum=4 * 1024 * 1024) != raw:
                        raise ValueError("immutable canonical artifact conflict")
                else:
                    self.write(target_path, raw)
        pointer = {key: target[key] for key in ("candidate", "request_sha256")}
        self.write(self.pointer, json.dumps(pointer, sort_keys=True).encode())
        self.call("/usr/local/bin/aiql-host", "apply-paper-configuration")
        for name in CONTEXTS:
            (self.runtime / name).unlink(missing_ok=True)
            (self.mirror / name).unlink(missing_ok=True)

    def admit(self, target):
        self.ops("paper-trial", "admit", "--receipt", target["receipt"], "--qa-decision", target["qa_decision"])

    def activate(self, target):
        self.call("/usr/local/bin/aiql-agent-paper", "install-trial-context", target["context"]["operational_release_id"])

    def restore(self, before):
        if self.gate.exists():
            raise UnsafeState("recovery gate prohibits automatic resumption")
        live = json.loads(self.call("docker", "inspect", "aiql-live"))[0]
        if live["State"]["Status"] not in ("created", "exited"):
            raise UnsafeState("Live isolation is unknown during recovery")
        self.pause()
        path = self.runtime / CONTEXTS[0]
        hidden = path.with_name(path.name + ".switch-probe")
        if hidden.exists():
            expected = before["contexts"].get(str(path))
            if not expected or regular_file(hidden) != base64.b64decode(expected) or path.exists():
                raise UnsafeState("interrupted Broker probe does not match its recovery snapshot")
            hidden.replace(path)
        if regular_file(self.deployments / "paper.current").decode().strip() != before["image"]:
            raise UnsafeState("executable changed during a configuration-only switch")
        if before["configuration"] is None:
            self.pointer.unlink(missing_ok=True)
        else:
            self.write(self.pointer, before["configuration"].encode())
        # Recreating the original container grants no new risk while all timers
        # are paused. Restore its health before the Broker probe, which depends
        # on the canonical Paper process being available.
        self.call("/usr/local/bin/aiql-host", "apply-paper-configuration")
        self.verify_flat()
        for path, raw in before["contexts"].items():
            if raw is not None:
                self.write(Path(path), base64.b64decode(raw))
            else:
                Path(path).unlink(missing_ok=True)
        schedule = fixed_schedule(before)
        if schedule == "legacy":
            self.call("docker", "exec", "aiql-operational", "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-day", "rehearse-control", "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", "/var/lib/aiql/" + CONTEXTS[0])
        elif schedule == "portfolio":
            context = json.loads(base64.b64decode(before["contexts"][str(self.runtime / CONTEXTS[0])]))
            release = context["operational_release_id"]
            program = f"/opt/aiql/workspace/automation/runtime-control/contexts/{release}-portfolio-program.json"
            self.call("docker", "exec", "aiql-operational", "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", "status", "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", program)
        if any(before["timers"][unit]["ActiveState"] == "active" for unit in TRIAL):
            self.call("docker", "exec", "aiql-operational", "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-day", "rehearse-control", "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3", "--task-context", "/var/lib/aiql/" + CONTEXTS[1])
        self.idle()
        for unit, state in before["timers"].items():
            if state["ActiveState"] == "active":
                self.call("systemctl", "enable", "--now", unit + ".timer")
        if self.snapshot() != before:
            raise UnsafeState("original configuration/timers were not restored exactly")

    def hold_for_recovery(self):
        self.gate.touch(mode=0o600)
        self.call("systemctl", "disable", "--now", *(unit + ".timer" for unit in (*ALL_FIXED, *TRIAL)))

    def record(self, result):
        self.ops("paper-trial", "switch-event", input=json.dumps(result))

    @staticmethod
    def result(target, replayed):
        context = target["context"]
        return {"status": "configured_for_one_trial_day", "configured": True, "strategy_id": context["eligible_strategy_id"], "strategy_version": context["eligible_strategy_version"], "trial_date": context["trial_date"], "image_digest": context["exact_image_digest"], "configuration_sha256": target["request_sha256"], "idempotent_replay": replayed, "runtime_started": "not_observed", "full_cycle_completed": "not_observed", "live_effect": "none"}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("request", type=Path)
    args = parser.parse_args()
    try:
        held = os.fstat(9)
        expected = os.stat("/var/lib/aiql-host/control.lock")
        if (held.st_dev, held.st_ino) != (expected.st_dev, expected.st_ino):
            raise ValueError("strategy switch requires the inherited Host control lock")
        value = switch(json.loads(regular_file(args.request)), Host())
        print(json.dumps(value, sort_keys=True))
    except SwitchFailed as error:
        print(json.dumps(error.result, sort_keys=True))
        raise SystemExit(1)
    except (ValueError, KeyError, RuntimeError, OSError) as error:
        print(json.dumps({"status": "not_switched", "configured": False, "reason": str(error), "live_effect": "none"}))
        raise SystemExit(1)


if __name__ == "__main__":
    main()
