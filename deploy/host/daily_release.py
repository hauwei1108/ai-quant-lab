#!/usr/bin/env python3
"""One planned platform migration using the existing Paper recovery snapshot."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys

from paper_switch import Host, UnsafeState, CONTEXTS, FIXED


def safe_activation_failure(stdout, stderr):
    """Return step/code only; provider messages, account values and credentials stay private."""
    result = {"stage": "unknown", "error_code": "unavailable"}
    stages = {"verify_paused", "install_candidate_artifacts", "create_release", "control_rehearsal", "rehearsal_roots", "rehearsal_capture", "rehearsal_worker", "admit_release", "install_active_context", "enable_timers"}
    for line in stderr.splitlines():
        if re.fullmatch(r"AIQL_PAPER_STAGE=[a-z][a-z0-9_]{0,63}", line):
            stage = line.split("=", 1)[1]
            if stage in stages:
                result["stage"] = stage
    for line in stdout.splitlines():
        try:
            envelope = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(envelope, dict) or envelope.get("tool") not in {"ops", "market", "strategy", "broker"}:
            continue
        error = envelope.get("error")
        if isinstance(error, dict) and re.fullmatch(r"(?:daily|experimental_paper|operational|release|paper|input|broker|context|sqlite|market|signal|strategy|schema|tool)_[a-z0-9_]{1,72}", str(error.get("code", ""))):
            result["error_code"] = error["code"]
    known = {"Agent Paper control context is invalid": "control_context_invalid", "active Agent Paper context required": "capture_context_invalid", "Agent Paper SQLite is unavailable": "sqlite_unavailable", "market evidence unavailable": "market_evidence_unavailable", "bind source path does not exist": "decision_mount_source_missing", "Duplicate mount point": "decision_mount_destination_duplicate", "Cannot connect to the Docker daemon": "docker_daemon_unavailable"}
    for text, code in known.items():
        if text in stderr:
            result["error_code"] = code
    return result


class DailyHost(Host):
    def call(self, *command, input=None):
        if command[:2] not in (("/usr/local/bin/aiql-host", "release"),
                               ("/usr/local/bin/aiql-host", "apply-paper-configuration"),
                               ("/usr/local/bin/aiql-agent-paper", "activate-daily")):
            return super().call(*command, input=input)
        # Descendants retain the actual control-lock descriptor. A killed
        # parent cannot allow another migration to overlap its surviving child.
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True, encoding="utf-8",
                                 pass_fds=(9,), start_new_session=True)
        try:
            stdout, stderr = child.communicate(input, timeout=900)
        except subprocess.TimeoutExpired as error:
            # Stop the whole local process group. Docker daemon work may still
            # have an unknown terminal state, so never start rollback here.
            for sig in (signal.SIGTERM, signal.SIGKILL):
                try:
                    os.killpg(child.pid, sig)
                except ProcessLookupError:
                    pass
                try:
                    child.communicate(timeout=15)
                    break
                except subprocess.TimeoutExpired:
                    continue
            raise UnsafeState("release timed out; reconcile its terminal state before recovery") from error
        if child.returncode:
            print(json.dumps({"status": "daily_child_failed", "exit_code": child.returncode, **safe_activation_failure(stdout, stderr)}), flush=True)
            raise RuntimeError("platform release exited " + str(child.returncode))
        return stdout


def matches(host, metadata, state):
    context_path = host.runtime / CONTEXTS[0]
    context = json.loads(context_path.read_bytes()) if context_path.exists() else {}
    if state["image"] != metadata["image_digest"] or context.get("daily_context_schema_version") != 1 or context.get("operational_release_id") != metadata["release_id"]:
        return False
    return all(value == {"UnitFileState": "enabled" if unit in FIXED else "disabled",
                         "ActiveState": "active" if unit in FIXED else "inactive"}
               for unit, value in state["timers"].items())


def restore(host, before):
    if host.gate.exists():
        raise UnsafeState("recovery gate prohibits automatic resumption")
    host.pause()
    host.verify_flat()
    if (host.deployments / "paper.current").read_text().strip() != before["image"]:
        for path in before["contexts"]:
            Path(path).unlink(missing_ok=True)
        host.call("/usr/local/bin/aiql-host", "release", before["image"])
    host.restore(before)
    host.clear_pending()


def migrate(metadata, host):
    release = metadata["release_id"]
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", release):
        raise ValueError("invalid prepared daily release")
    if host.gate.exists():
        raise UnsafeState("existing recovery gate requires reconciliation")
    pending = host.pending()
    if pending:
        if pending.get("daily_target") != {"release_id": release, "image_digest": metadata["image_digest"]}:
            raise UnsafeState("another Paper operation requires its own recovery")
        before = {key: value for key, value in pending.items() if key != "daily_target"}
        try:
            # Acquiring the Host lock means any surviving release child has
            # ended. Do not infer success from an image pointer alone.
            host.idle()
            try:
                current = host.snapshot()
            except (RuntimeError, OSError):
                current = None
            if current is not None and matches(host, metadata, current):
                host.clear_pending()
                return result(metadata, before, replayed=True)
            restore(host, before)
        except Exception:
            host.hold_for_recovery()
            raise
    before = host.snapshot()
    if matches(host, metadata, before):
        return result(metadata, before, replayed=True)
    host.idle()
    saved = dict(before, daily_target={"release_id": release, "image_digest": metadata["image_digest"]})
    host.save_pending(saved)
    try:
        host.pause()
        host.verify_flat()
        for path in before["contexts"]:
            Path(path).unlink(missing_ok=True)
        host.call("/usr/local/bin/aiql-host", "release", metadata["image_digest"])
        host.call("/usr/local/bin/aiql-agent-paper", "activate-daily", release)
        if not matches(host, metadata, host.snapshot()):
            raise RuntimeError("daily Context/image/timers did not reach the intended state")
        host.clear_pending()
        return result(metadata, before, replayed=False)
    except Exception as error:
        restored = False
        if not isinstance(error, UnsafeState):
            try:
                restore(host, before)
                restored = True
            except Exception:
                host.hold_for_recovery()
        else:
            host.hold_for_recovery()
        print(json.dumps({"status": "daily_release_failed", "original_restored": restored, "live_effect": "none"}))
        raise


def result(metadata, before, replayed):
    return {"status": "daily_selection_configured", "release_id": metadata["release_id"],
            "image_digest": metadata["image_digest"], "paper_was_active": before["paper_was_active"],
            "timers_enabled_active": True, "strategy_count": len(metadata["roster"]["strategies"]),
            "idempotent_replay": replayed, "runtime_started": "not_observed",
            "full_cycle_completed": "not_observed", "live_effect": "none"}


def main(release):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", release):
        raise ValueError("invalid prepared daily release")
    directory = Path("/srv/aiql/daily-candidates") / release
    metadata = json.loads((directory / "prepared.json").read_bytes())
    if metadata["release_id"] != release:
        raise ValueError("prepared daily release differs")
    print(json.dumps(migrate(metadata, DailyHost())))


if __name__ == "__main__":
    main(sys.argv[1])
