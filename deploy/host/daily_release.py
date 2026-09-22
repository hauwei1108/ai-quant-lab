#!/usr/bin/env python3
"""One planned platform migration using the existing Paper recovery snapshot."""
import json
import hashlib
from contextlib import ExitStack
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import signal
import subprocess
import sys
import tempfile

from paper_switch import Host, UnsafeState, CONTEXTS, FIXED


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
    if len(sys.argv) == 3 and sys.argv[1] == "--seed-market":
        print(json.dumps(seed_prepared_market(sys.argv[2])))
    else:
        main(sys.argv[1])
