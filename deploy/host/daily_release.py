#!/usr/bin/env python3
"""One planned platform migration using the existing Paper recovery snapshot."""
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
from datetime import date

from paper_switch import Host, UnsafeState, CONTEXTS, FIXED


SHA256 = re.compile(r"[a-f0-9]{64}")
REGIME_DIRECTIONS = {"Bull", "Bear", "Sideway"}
REGIME_VOLATILITIES = {"Low", "Normal", "High"}
REGIME_SHADOW_REASONS = {
    "shadow_configuration_invalid", "shadow_evidence_digest_failed",
    "shadow_indicators_invalid", "shadow_indicators_unavailable",
    "shadow_market_evidence_incomplete", "shadow_market_tool_unavailable",
    "shadow_source_date_invalid", "shadow_spec_drift", "shadow_spec_invalid",
    "shadow_spec_unavailable", "shadow_summary_invalid",
    "shadow_summary_unavailable", "shadow_trading_date_invalid",
}
REGIME_SPEC_ID = "tmf-daily-tx-source-two-dimensional"
REGIME_SPEC_VERSION = "2.0.0"
REGIME_SPEC_SHA256 = "f49bf5d4d261dfe096a903e69e6f9202e966372bf5f7b0bc4c682c3ea2333012"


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


def safe_regime_shadow_rehearsal(stdout):
    """Extract the one non-authoritative Shadow result without forwarding child output."""
    prefix = "Regime shadow rehearsal evidence "
    matches = []
    for line in stdout.splitlines():
        if not line.startswith(prefix):
            continue
        try:
            value = json.loads(line[len(prefix):])
        except (ValueError, TypeError):
            return None
        observation = value.get("observation") if isinstance(value, dict) else None
        status = value.get("status") if isinstance(value, dict) else None
        if (not isinstance(status, str) or status not in {"observed", "not_observed"} or not isinstance(observation, dict)
                or observation.get("status") != status
                or observation.get("regime_shadow_observation_schema_version") != 1
                or value.get("transaction_authority") is not False or value.get("live_effect") != "none"
                or observation.get("selector_effect") != "none"
                or observation.get("paper_effect") != "none"
                or observation.get("live_effect") != "none"):
            return None
        try:
            trading_date = date.fromisoformat(observation.get("trading_date", ""))
        except (TypeError, ValueError):
            return None
        if observation.get("source_product") != "TX" or type(observation.get("active_regime_observed")) is not bool:
            return None
        spec_id, spec_version = observation.get("spec_id"), observation.get("spec_version")
        spec_sha = observation.get("spec_sha256")
        if (not all(isinstance(item, str) for item in (spec_id, spec_version, spec_sha))
                or spec_id not in {"", REGIME_SPEC_ID} or spec_version not in {"", REGIME_SPEC_VERSION}
                or spec_sha != "" and SHA256.fullmatch(spec_sha) is None):
            return None
        source_as_of = observation.get("source_as_of", "")
        if not isinstance(source_as_of, str):
            return None
        if source_as_of:
            try:
                if date.fromisoformat(source_as_of) >= trading_date:
                    return None
            except (TypeError, ValueError):
                return None
        direction, volatility = observation.get("direction", ""), observation.get("volatility", "")
        evidence_sha = observation.get("evidence_sha256", "")
        if (not all(isinstance(item, str) for item in (direction, volatility, evidence_sha))
                or direction not in REGIME_DIRECTIONS | {""} or volatility not in REGIME_VOLATILITIES | {""}
                or evidence_sha != "" and SHA256.fullmatch(evidence_sha) is None):
            return None
        active = observation["active_regime_observed"]
        active_direction, active_volatility = observation.get("active_direction", ""), observation.get("active_volatility", "")
        direction_match, volatility_match = observation.get("direction_match"), observation.get("volatility_match")
        if not all(isinstance(item, str) for item in (active_direction, active_volatility)):
            return None
        if active:
            if (active_direction not in REGIME_DIRECTIONS or active_volatility not in REGIME_VOLATILITIES
                    or type(direction_match) is not bool or type(volatility_match) is not bool
                    or direction_match != (active_direction == direction)
                    or volatility_match != (active_volatility == volatility)):
                return None
        elif active_direction != "" or active_volatility != "" or direction_match is not None or volatility_match is not None:
            return None
        reason = observation.get("reason", "")
        if not isinstance(reason, str):
            return None
        if status == "observed":
            if (reason != "" or source_as_of == "" or spec_id != REGIME_SPEC_ID
                    or spec_version != REGIME_SPEC_VERSION or spec_sha != REGIME_SPEC_SHA256
                    or direction not in REGIME_DIRECTIONS or volatility not in REGIME_VOLATILITIES
                    or SHA256.fullmatch(evidence_sha) is None):
                return None
        elif reason not in REGIME_SHADOW_REASONS:
            return None
        safe_keys = (
            "regime_shadow_observation_schema_version", "status", "reason",
            "trading_date", "source_product", "source_as_of",
            "spec_id", "spec_version", "spec_sha256", "direction", "volatility",
            "evidence_sha256", "active_regime_observed", "active_direction",
            "active_volatility", "direction_match", "volatility_match",
            "selector_effect", "paper_effect", "live_effect",
        )
        safe_observation = {key: observation[key] for key in safe_keys if key in observation}
        matches.append({"status": "regime_shadow_rehearsal_recorded",
                        "observation": safe_observation,
                        "transaction_authority": False, "live_effect": "none"})
    return matches[0] if len(matches) == 1 else None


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
        if command[:2] == ("/usr/local/bin/aiql-agent-paper", "activate-daily"):
            evidence = safe_regime_shadow_rehearsal(stdout)
            if evidence is None:
                raise RuntimeError("daily activation omitted validated regime shadow rehearsal evidence")
            print(json.dumps(evidence, separators=(",", ":")), flush=True)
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
