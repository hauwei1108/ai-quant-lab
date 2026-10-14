#!/usr/bin/env python3
"""One planned platform migration using the existing Paper recovery snapshot."""
import base64
import hashlib
import json
from contextlib import ExitStack
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from datetime import date, datetime
from zoneinfo import ZoneInfo


from paper_switch import Host, UnsafeState, CONTEXTS, FIXED, PORTFOLIO, regular_file

TAIPEI = ZoneInfo("Asia/Taipei")


AUXILIARY_ROOTS = (
    "finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
    "finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING",
)


def seed_market_inputs(metadata, source, target):
    """Seed only missing auxiliary caches; never replace an existing Paper dataset."""
    roots = {root for strategy in metadata["roster"]["strategies"]
             for root in strategy.get("market_roots", [])}
    selected = [name for name in AUXILIARY_ROOTS
                if "workspace/data/market/" + name in roots]
    paths = [*selected]
    if AUXILIARY_ROOTS[1] in selected:
        paths.insert(0, "research-history.duckdb")
    pending = []
    for name in paths:
        destination = target / name
        if any(p.is_symlink() for p in (destination, *destination.parents)):
            raise ValueError("Paper market seed destination must not contain symlinks")
        if destination.exists():
            continue
        origin = source / name
        if any(p.is_symlink() for p in (origin, *origin.parents)) or not origin.exists():
            raise ValueError("candidate auxiliary market data must be prepared in Development first")
        if name == "research-history.duckdb" and origin.with_suffix(".duckdb.wal").exists():
            raise ValueError("Development market store must finish checkpoint before seed; preserve its WAL")
        files = [origin] if origin.is_file() else list(origin.rglob("*"))
        if any(p.is_symlink() or not (p.is_file() or p.is_dir()) for p in files):
            raise ValueError("candidate market seed requires regular source files")
        if origin.is_dir() and (not (origin / "latest-index.json").is_file()
                                or any(p.is_file() and p.suffix not in (".json", ".jsonl") for p in files)):
            raise ValueError("candidate market seed must contain only indexed market facts")
        pending.append((origin, destination, files))
    required_bytes = sum(p.stat().st_size for _, _, files in pending for p in files if p.is_file())
    if shutil.disk_usage(target).free < required_bytes + 256 * 1024 * 1024:
        raise ValueError("insufficient space to seed auxiliary market data")

    def copy_verified(origin, destination):
        before = origin.stat()
        shutil.copyfile(origin, destination)
        def digest(path):
            result = hashlib.sha256()
            with path.open("rb") as stream:
                for block in iter(lambda: stream.read(1024 * 1024), b""):
                    result.update(block)
            return result.digest()
        after = origin.stat()
        if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns) or digest(origin) != digest(destination):
            raise ValueError("market source changed during seed")
        os.chmod(destination, 0o660)
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            os.chown(destination, 10001, 10001)

    for origin, destination, files in pending:
        destination.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix=".market-seed-", dir=destination.parent) as temporary:
            staged = Path(temporary) / destination.name
            if origin.is_file():
                copy_verified(origin, staged)
            else:
                staged.mkdir(mode=0o770)
                for item in files:
                    relative = item.relative_to(origin)
                    if item.is_dir():
                        (staged / relative).mkdir(mode=0o770, parents=True, exist_ok=True)
                    else:
                        (staged / relative).parent.mkdir(mode=0o770, parents=True, exist_ok=True)
                        copy_verified(item, staged / relative)
                if hasattr(os, "geteuid") and os.geteuid() == 0:
                    for directory in [staged, *(p for p in staged.rglob("*") if p.is_dir())]:
                        os.chown(directory, 10001, 10001)
            if destination.exists():
                raise ValueError("Paper market destination appeared during seed")
            staged.rename(destination)
    return {"seeded_datasets": len(pending), "seeded_bytes": required_bytes,
            "orders_submitted": 0, "live_effect": "none"}


def active_market_roots(host_root):
    context = json.loads((host_root / "operational/runtime/agent-paper-runtime-context.json").read_bytes())
    if context.get("mode") != "paper" or context.get("status") != "active":
        raise ValueError("active Paper input scope must be known before initial data seed")
    if context.get("daily_context_schema_version") == 1:
        ref = context["roster_reference"]
        relative = PurePosixPath(ref["path"])
        if not str(relative).startswith("workspace/automation/runtime-control/rosters/") or ".." in relative.parts:
            raise ValueError("active roster path is invalid")
        path = host_root / "operational" / relative
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError("active roster must use the canonical runtime root")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
            raise ValueError("active roster binding differs")
        roster = json.loads(raw)
        return {root for strategy in roster["strategies"] for root in strategy["market_roots"]}
    if context.get("context_schema_version") == 3:
        return {"workspace/data/market/finmind/TaiwanFuturesDaily/TMF",
                "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"}
    raise ValueError("active Paper input scope is unsupported")


def seed_prepared_market(release, host_root=Path("/srv/aiql"), lock_root=Path("/var/lib/aiql-host")):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", release):
        raise ValueError("invalid prepared daily release")
    metadata = json.loads((host_root / "daily-candidates" / release / "prepared.json").read_bytes())
    if metadata.get("release_id") != release:
        raise ValueError("prepared daily release differs")
    roots = {root for strategy in metadata["roster"]["strategies"]
             for root in strategy.get("market_roots", [])}
    needed = [name for name in AUXILIARY_ROOTS if "workspace/data/market/" + name in roots]
    if not needed:
        return {"seeded_datasets": 0, "seeded_bytes": 0, "orders_submitted": 0, "live_effect": "none"}
    # CloudFormation owns this one alias. Reject all other links below its target.
    alias, operational = host_root / "paper", host_root / "operational"
    if not alias.is_symlink() or alias.resolve() != operational or operational.is_symlink():
        raise ValueError("Paper alias differs from the formal operational layout")
    source = host_root / "development/workspace/data/market"
    target = operational / "workspace/data/market"
    if AUXILIARY_ROOTS[1] in needed:
        needed.append("research-history.duckdb")
    if all((target / name).exists() for name in needed):
        return seed_market_inputs(metadata, source, target)
    # prepare-daily itself holds candidate-control.lock. Lock the actual source
    # writer and Context publisher without waiting behind an active Paper session.
    import fcntl
    with ExitStack() as stack:
        for name in ("control.lock", "development-control.lock"):
            stream = stack.enter_context((lock_root / name).open("a+b"))
            try:
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as error:
                raise ValueError("runtime operation busy; retry the same prepared candidate") from error
        running = subprocess.check_output(
            ["docker", "inspect", "--format", "{{.State.Running}}", "aiql-development"], text=True
        ).strip()
        if running != "false":
            raise ValueError("Development must be stopped before seeding market data")
        active = active_market_roots(host_root)
        guarded = {name for name in needed if name != "research-history.duckdb" and not (target / name).exists()}
        if "research-history.duckdb" in needed and not (target / "research-history.duckdb").exists():
            guarded.add(AUXILIARY_ROOTS[1])
        for name in guarded:
            proposed = "workspace/data/market/" + name
            if any(proposed == root or proposed.startswith(root + "/") or root.startswith(proposed + "/") for root in active):
                raise ValueError("cannot seed inputs used by the active Paper roster")
        # Scheduled decisions need no new lock: they can only read the existing
        # disjoint roster; control.lock prevents a Context switch during publish.
        return seed_market_inputs(metadata, source, target)



SHA256 = re.compile(r"[a-f0-9]{64}")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")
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
REGIME_SPEC_VERSION = "2.1.0"
REGIME_SPEC_SHA256 = "4ec3edd75f651af90de90c9ba859f20ff8a0a790346be84312e8b14456c78efa"


def safe_activation_failure(stdout, stderr):
    """Return step/code only; provider messages, account values and credentials stay private."""
    result = {"stage": "unknown", "error_code": "unavailable"}
    stages = {"verify_paused", "verify_selector", "install_candidate_artifacts", "create_release", "control_rehearsal", "rehearsal_roots", "rehearsal_capture", "rehearsal_worker", "admit_release", "install_active_context", "night_input_rehearsal", "enable_timers"}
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
    known = {"Agent Paper control context is invalid": "control_context_invalid", "active Agent Paper context required": "capture_context_invalid", "Agent Paper SQLite is unavailable": "sqlite_unavailable", "market evidence unavailable": "market_evidence_unavailable", "bind source path does not exist": "decision_mount_source_missing", "Duplicate mount point": "decision_mount_destination_duplicate", "Cannot connect to the Docker daemon": "docker_daemon_unavailable", "canonical accepted proposal is unavailable": "offsession_proposal_unavailable", "canonical active Regime shadow is unavailable": "offsession_shadow_unavailable", "historical deterministic Regime shadow did not validate the selector": "offsession_shadow_recomputed_invalid", "proposal does not match original input": "offsession_input_mismatch", "candidate daily Context is invalid": "offsession_context_invalid", "candidate roster differs from original day": "offsession_roster_mismatch", "selected strategy lacks canonical eligibility": "offsession_strategy_ineligible", "real Strategy evaluation failed": "offsession_strategy_failed", "real receiving gate failed": "offsession_receiver_failed"}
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


def safe_active_selector_rehearsal(stdout):
    """Extract the exact v2 proposal/receiver rehearsal without child output."""
    prefix = "Active selector rehearsal evidence "
    matches = []
    for line in stdout.splitlines():
        if not line.startswith(prefix):
            continue
        try:
            value = json.loads(line[len(prefix):])
        except (ValueError, TypeError):
            return None
        if not isinstance(value, dict):
            return None
        action = value.get("decision_action")
        active = value.get("active_regime_verified")
        proposal_action = value.get("proposal_action")
        strategy_verified = value.get("strategy_eligibility_verified")
        cash_verified = value.get("cash_path_verified")
        selected = proposal_action == "select" and action in {"cash", "enter"} and active is True and strategy_verified is True and cash_verified is False
        cash = proposal_action == "cash" and action == "cash" and active is False and strategy_verified is False and cash_verified is True
        if (value.get("status") != "passed" or value.get("execution_scope") != "isolated_active_selection_and_acceptance"
                or value.get("selector_version") != "2.0.0" or value.get("regime_spec_version") != "2.1.0"
                or not (selected or cash)
                or SHA256.fullmatch(str(value.get("proposal_sha256", ""))) is None
                or value.get("broker_access") is not False or type(value.get("orders_submitted")) is not int or value.get("orders_submitted") != 0
                or value.get("canonical_decision_changed") is not False or value.get("simulation") is not True
                or value.get("live_effect") != "none"):
            return None
        matches.append({"status": "active_selector_rehearsal_recorded", "selector_version": "2.0.0",
                        "regime_spec_version": "2.1.0", "proposal_action": proposal_action,
                        "active_regime_verified": active, "strategy_eligibility_verified": strategy_verified,
                        "cash_path_verified": cash_verified,
                        "decision_action": action, "proposal_sha256": value["proposal_sha256"],
                        "broker_access": False, "orders_submitted": 0,
                        "canonical_decision_changed": False, "simulation": True, "live_effect": "none"})
        for field in ("available_candidate_count", "data_unavailable_candidate_count", "failed_market_root_count"):
            if field in value:
                if type(value[field]) is not int or not 0 <= value[field] <= 32:
                    return None
                matches[-1][field] = value[field]
    return matches[0] if len(matches) == 1 else None


def safe_offsession_selector_rehearsal(stdout):
    prefix = "Off-session selector replay evidence "
    matches = []
    for line in stdout.splitlines():
        if not line.startswith(prefix):
            continue
        try:
            value = json.loads(line[len(prefix):])
        except (ValueError, TypeError):
            return None
        if not isinstance(value, dict):
            return None
        try:
            replay_date = date.fromisoformat(value.get("trading_date", ""))
            anchor_date = date.fromisoformat(value.get("replay_anchor", ""))
        except (TypeError, ValueError):
            return None
        age = value.get("replay_age_days")
        status, reason = value.get("status"), value.get("reason", "")
        if (status not in {"passed", "not_observed"} or value.get("execution_scope") != "isolated_selection_and_acceptance"
                or status == "passed" and (reason != "" or value.get("selector_version") != "2.0.0"
                    or value.get("regime_binding_version") != "2.1.0"
                    or value.get("decision_action") not in {"cash", "enter"}
                    or value.get("strategy_eligibility_verified") is not True
                    or value.get("historical_regime_binding_verified") is not True
                    or value.get("canonical_shadow_reused") is not False)
                or status == "not_observed" and reason != "historical_control_incompatible"
                or SHA256.fullmatch(str(value.get("proposal_sha256", ""))) is None
                or type(age) is not int or not 0 <= age <= 7 or (anchor_date - replay_date).days != age
                or value.get("broker_access") is not False or value.get("orders_submitted") != 0
                or value.get("canonical_decision_changed") is not False
                or value.get("transaction_authority") is not False
                or value.get("simulation") is not True or value.get("live_effect") != "none"):
            return None
        safe = {"status": ("offsession_selector_replay_recorded" if status == "passed" else "offsession_selector_replay_not_observed"),
                "reason": reason, "replay_date": replay_date.isoformat(),
                "replay_anchor": anchor_date.isoformat(), "replay_age_days": age,
                "proposal_sha256": value["proposal_sha256"], "broker_access": False,
                "orders_submitted": 0, "canonical_decision_changed": False,
                "transaction_authority": False, "simulation": True, "live_effect": "none"}
        if status == "passed":
            safe.update({"selector_version": "2.0.0", "regime_binding_version": "2.1.0",
                         "decision_action": value["decision_action"]})
        matches.append(safe)
    return matches[0] if len(matches) == 1 else None


def safe_night_input_rehearsal(stdout):
    matches = []
    for line in stdout.splitlines():
        try:
            value = json.loads(line)
        except (ValueError, TypeError):
            continue
        if not isinstance(value, dict) or value.get("status") != "night_input_rehearsal_passed":
            continue
        if (not re.fullmatch(r"[^@\s]+@sha256:[a-f0-9]{64}", str(value.get("image_digest", "")))
                or not DATE.fullmatch(str(value.get("trading_date", "")))
                or not DATE.fullmatch(str(value.get("signal_date", "")))
                or value.get("strategy_id") != "tmf-day-price-shock-night-reversal"
                or value.get("strategy_version") != "0.2.0"
                or value.get("signal") not in {"flat", "long", "short"}
                or value.get("evidence_mode") not in {"current", "historical-rehearsal"}
                or value.get("regime_direction") not in REGIME_DIRECTIONS | {"uncertain"}
                or value.get("orders_submitted") != 0
                or value.get("canonical_decision_changed") is not False
                or value.get("simulation") is not True
                or value.get("live_effect") != "none"):
            return None
        matches.append({
            "status": "night_input_rehearsal_recorded",
            "image_digest": value["image_digest"],
            "trading_date": value["trading_date"],
            "signal_date": value["signal_date"],
            "evidence_mode": value["evidence_mode"],
            "strategy_id": value["strategy_id"],
            "strategy_version": value["strategy_version"],
            "signal": value["signal"],
            "regime_direction": value["regime_direction"],
            "orders_submitted": 0,
            "canonical_decision_changed": False,
            "simulation": True,
            "live_effect": "none",
        })
    return matches[0] if len(matches) == 1 else None


class DailyHost(Host):
    def __init__(self):
        super().__init__()
        self.selector = Path("/srv/aiql/paper-selector/current.json")
        self.daily_candidates = Path("/srv/aiql/daily-candidates")

    def snapshot(self):
        state = super().snapshot()
        state["selector"] = base64.b64encode(regular_file(self.selector, maximum=32768)).decode() if self.selector.exists() else None
        return state

    def review_timer_state(self):
        state = self.unit("aiql-daily-review.timer", "UnitFileState", "ActiveState")
        if state not in ({"UnitFileState": "enabled", "ActiveState": "active"},
                         {"UnitFileState": "disabled", "ActiveState": "inactive"}):
            raise UnsafeState("daily review timer state is partial or unknown")
        return state

    def pause_review_timer(self):
        self.call("systemctl", "disable", "--now", "aiql-daily-review.timer")
        if self.review_timer_state() != {"UnitFileState": "disabled", "ActiveState": "inactive"}:
            raise UnsafeState("daily review timer could not be safely paused")

    def restore_review_timer(self, state):
        if state == {"UnitFileState": "enabled", "ActiveState": "active"}:
            self.call("systemctl", "enable", "--now", "aiql-daily-review.timer")
        elif state == {"UnitFileState": "disabled", "ActiveState": "inactive"}:
            self.call("systemctl", "disable", "--now", "aiql-daily-review.timer")
        else:
            raise UnsafeState("saved daily review timer state is invalid")
        if self.review_timer_state() != state:
            raise UnsafeState("daily review timer rollback did not reach its original state")

    def hold_for_recovery(self):
        failures = []
        try:
            super().hold_for_recovery()
        except Exception as error:
            failures.append(error)
        try:
            self.pause_review_timer()
        except Exception as error:
            failures.append(error)
        if failures:
            raise UnsafeState("recovery hold could not safely pause all Paper and review timers") from failures[0]

    def selector_bytes(self, metadata):
        reference = metadata.get("selector")
        if (metadata.get("portfolio_candidate_schema_version") != 2 or not isinstance(reference, dict)
                or reference.get("path") != "selector.json"
                or SHA256.fullmatch(str(reference.get("sha256", ""))) is None):
            raise ValueError("daily candidate selector binding is invalid")
        path = self.daily_candidates / metadata["release_id"] / "selector.json"
        raw = regular_file(path, maximum=32768)
        if hashlib.sha256(raw).hexdigest() != reference["sha256"]:
            raise ValueError("daily candidate selector differs from its binding")
        value = json.loads(raw)
        if value.get("paper_selector_schema_version") != 1 or value.get("version") != "2.0.0":
            raise ValueError("daily candidate selector identity is invalid")
        return raw

    def install_selector(self, metadata):
        self.replace_selector(self.selector_bytes(metadata))

    def verify_paused_terminal(self, metadata):
        # A paused timer set exists before activation too. It cannot prove the
        # child reached admission, reconciliation or its final service checks.
        self.idle()
        self.verify_flat()
        if self.ops("release","verify","--release-id",metadata["release_id"]).get("state") != "canary":
            raise UnsafeState("paused candidate was not admitted")
        base = ["docker","exec","aiql-operational","/opt/aiql/bin/entrypoint","quant-cloud-runtime"]
        context = "/var/lib/aiql/" + CONTEXTS[0]
        self.call(*base,"paper-day","rehearse-control","--environment","paper","--repository-root","/opt/aiql","--db","/var/lib/aiql/runtime.sqlite3","--task-context",context)
        program = "/opt/aiql/" + metadata["portfolio_program_reference"]["path"]
        args = ["--environment","paper","--repository-root","/opt/aiql","--db","/var/lib/aiql/runtime.sqlite3","--task-context",program]
        reconciled = json.loads(self.call(*base,"paper-portfolio","reconcile",*args,"--trading-date",datetime.now(TAIPEI).date().isoformat()))
        observed = json.loads(self.call(*base,"paper-portfolio","status",*args))
        for value, status in ((reconciled,"reconciled"),(observed,"observed")):
            if (value.get("status") != status or value.get("release_id") != metadata["release_id"]
                    or value.get("program_sha256") != metadata["portfolio_program_reference"]["sha256"]
                    or value.get("day_lane_flat") is not True or value.get("multi_day_held") is not False
                    or value.get("pending_order") is not False or value.get("simulation") is not True or value.get("live_effect") != "none"):
                raise UnsafeState("paused candidate reconciliation terminal is unknown")
        self.idle()

    def replace_selector(self, raw):
        if os.name == "nt" and self.selector.exists():
            self.selector.chmod(0o600)
        self.write(self.selector, raw)
        self.selector.chmod(0o600 if os.name == "nt" else 0o440)

    def restore(self, before):
        selector = before.get("selector")
        if selector is None:
            self.selector.unlink(missing_ok=True)
        else:
            self.replace_selector(base64.b64decode(selector))
        return super().restore(before)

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
            selector_evidence = safe_active_selector_rehearsal(stdout)
            evidence = safe_regime_shadow_rehearsal(stdout)
            offsession_evidence = safe_offsession_selector_rehearsal(stdout)
            night_requested = len(command) == 4 and command[3].startswith("night-input-")
            night_evidence = safe_night_input_rehearsal(stdout) if night_requested else None
            normal_valid = selector_evidence is not None and evidence is not None
            offsession_valid = night_requested and offsession_evidence is not None
            if (not normal_valid and not offsession_valid) or (night_requested and night_evidence is None):
                raise RuntimeError("daily activation omitted validated active selector rehearsal evidence")
            if normal_valid:
                print(json.dumps(selector_evidence, separators=(",", ":")), flush=True)
                print(json.dumps(evidence, separators=(",", ":")), flush=True)
            else:
                print(json.dumps(offsession_evidence, separators=(",", ":")), flush=True)
            if night_evidence is not None:
                print(json.dumps(night_evidence, separators=(",", ":")), flush=True)
        return stdout


def matches(host, metadata, state, *, keep_paused=False):
    context_path = host.runtime / CONTEXTS[0]
    context = json.loads(context_path.read_bytes()) if context_path.exists() else {}
    selector = state.get("selector")
    selector_reference = metadata.get("selector", {})
    if (state["image"] != metadata["image_digest"] or context.get("daily_context_schema_version") != 1
            or context.get("operational_release_id") != metadata["release_id"] or not selector
            or hashlib.sha256(base64.b64decode(selector)).hexdigest() != selector_reference.get("sha256")):
        return False
    program_ref = metadata.get("portfolio_program_reference")
    if not isinstance(program_ref, dict) or not isinstance(program_ref.get("path"), str) or not isinstance(program_ref.get("sha256"), str):
        return False
    program_path = host.paper / program_ref["path"]
    if not program_path.is_file() or program_path.is_symlink():
        return False
    raw = program_path.read_bytes()
    try:
        program = json.loads(raw)
    except (ValueError, TypeError):
        return False
    if (hashlib.sha256(raw).hexdigest() != program_ref["sha256"]
            or program.get("operational_release_id") != metadata["release_id"]
            or program.get("exact_image_digest") != metadata["image_digest"]):
        return False
    return all(value == {"UnitFileState": "enabled" if unit in PORTFOLIO and not keep_paused else "disabled",
                         "ActiveState": "active" if unit in PORTFOLIO and not keep_paused else "inactive"}
               for unit, value in state["timers"].items())


def restore(host, before):
    if host.gate.exists():
        raise UnsafeState("recovery gate prohibits automatic resumption")
    live = json.loads(host.call("docker", "inspect", "aiql-live"))[0]
    if live["State"]["Status"] not in ("created", "exited"):
        raise UnsafeState("Live isolation is unknown before image recovery")
    host.pause_review_timer()
    host.pause()
    host.verify_flat()
    if (host.deployments / "paper.current").read_text().strip() != before["image"]:
        for path in before["contexts"]:
            Path(path).unlink(missing_ok=True)
        host.call("/usr/local/bin/aiql-host", "release", before["image"])
    host.restore({key: value for key, value in before.items() if key != "review_timer"})
    host.restore_review_timer(before.get("review_timer", {"UnitFileState": "disabled", "ActiveState": "inactive"}))
    host.clear_pending()


def require_paused_repair(state):
    if state["paper_was_active"] or not state["timers"] or any(
            timer != {"UnitFileState": "disabled", "ActiveState": "inactive"}
            for timer in state["timers"].values()):
        raise UnsafeState("intraday repair requires every Paper timer already paused")


def migrate(metadata, host, *, paused_repair=False, night_input_date=None, keep_paused=False):
    release = metadata["release_id"]
    if keep_paused and (not paused_repair or night_input_date is not None):
        raise ValueError("paused validation requires an explicit paused repair without activation")
    if night_input_date is not None and not paused_repair:
        raise ValueError("night input rehearsal requires an explicit paused repair")
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", release):
        raise ValueError("invalid prepared daily release")
    host.selector_bytes(metadata)
    if host.gate.exists():
        raise UnsafeState("existing recovery gate requires reconciliation")
    target = {"release_id": release, "image_digest": metadata["image_digest"]}
    if keep_paused:
        target["keep_paused"] = True
    if night_input_date is not None:
        target["night_input_date"] = night_input_date
    pending = host.pending()
    if pending:
        if pending.get("daily_target") != target:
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
            if current is not None and matches(host, metadata, current, keep_paused=keep_paused):
                disabled_review = {"UnitFileState": "disabled", "ActiveState": "inactive"}
                if host.review_timer_state() != disabled_review and (not keep_paused or host.review_timer_state() != before["review_timer"]):
                    raise UnsafeState("review timer was enabled before migration finalized")
                if keep_paused:
                    host.pause_review_timer()
                    host.verify_paused_terminal(metadata)
                    host.restore_review_timer(before["review_timer"])
                host.clear_pending()
                return result(metadata, before, replayed=True, keep_paused=keep_paused)
            if paused_repair:
                require_paused_repair(before)
            restore(host, before)
        except Exception:
            host.hold_for_recovery()
            raise
    before = host.snapshot()
    before["review_timer"] = host.review_timer_state()
    if matches(host, metadata, before, keep_paused=keep_paused):
        if keep_paused:
            try:
                host.pause_review_timer()
                host.verify_paused_terminal(metadata)
                host.restore_review_timer(before["review_timer"])
            except Exception:
                host.hold_for_recovery()
                raise
        return result(metadata, before, replayed=True, keep_paused=keep_paused)
    if paused_repair:
        require_paused_repair(before)
    host.idle()
    saved = dict(before, daily_target=target)
    host.save_pending(saved)
    try:
        host.pause_review_timer()
        host.pause()
        host.verify_flat()
        host.install_selector(metadata)
        for path in before["contexts"]:
            Path(path).unlink(missing_ok=True)
        host.call("/usr/local/bin/aiql-host", "release", metadata["image_digest"])
        activation = ["/usr/local/bin/aiql-agent-paper", "activate-daily", release]
        if keep_paused:
            activation.append("keep-paused")
        elif night_input_date is not None:
            activation.append("night-input-" + night_input_date)
        host.call(*activation)
        if not matches(host, metadata, host.snapshot(), keep_paused=keep_paused):
            raise RuntimeError("daily Context/image/timers did not reach the intended state")
        if keep_paused:
            host.restore_review_timer(before["review_timer"])
        host.clear_pending()
        return result(metadata, before, replayed=False, keep_paused=keep_paused)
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


def result(metadata, before, replayed, *, keep_paused=False):
    return {"status": "portfolio_paper_configured_paused" if keep_paused else "portfolio_paper_configured", "release_id": metadata["release_id"],
            "image_digest": metadata["image_digest"], "paper_was_active": before["paper_was_active"],
            "timers_enabled_active": not keep_paused, "safe_paused": keep_paused, "strategy_count": len(metadata["portfolio_program"]["strategy_contexts"]),
            "idempotent_replay": replayed, "runtime_started": "not_observed",
            "full_cycle_completed": "not_observed", "live_effect": "none"}


def migration_request(value, now=None):
    match = re.fullmatch(r"([A-Za-z0-9._-]{1,128})(?:/(paused-repair|paused-night-repair|paused-validation)-([0-9]{4}-[0-9]{2}-[0-9]{2}))?", value)
    if not match or match.group(1) in {".", ".."}:
        raise ValueError("invalid prepared daily release or paused repair request")
    at = (now or datetime.now(TAIPEI)).astimezone(TAIPEI)
    release, repair_kind, repair_date = match.groups()
    if repair_date:
        requested = date.fromisoformat(repair_date)
        if repair_kind == "paused-night-repair":
            age = (at.date() - requested).days
            if age < 0 or age > 7:
                raise ValueError("paused night repair must name a date in the last seven Taipei days")
        elif requested != at.date():
            raise ValueError("paused repair request must name today's Taipei date")
        return release, repair_date, repair_kind == "paused-night-repair"
    clock = at.strftime("%H:%M")
    if not (clock < "08:15" or clock > "13:59"):
        raise ValueError("daily migration requires the maintenance window")
    return release, None, False


def main(request):
    release, repair_date, require_night_input = migration_request(request)
    directory = Path("/srv/aiql/daily-candidates") / release
    metadata = json.loads((directory / "prepared.json").read_bytes())
    if metadata["release_id"] != release:
        raise ValueError("prepared daily release differs")
    print(json.dumps(migrate(
        metadata,
        DailyHost(),
        paused_repair=repair_date is not None,
        night_input_date=repair_date if require_night_input else None,
        keep_paused="/paused-validation-" in request,
    )))


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--seed-market":
        print(json.dumps(seed_prepared_market(sys.argv[2])))
    else:
        main(sys.argv[1])
