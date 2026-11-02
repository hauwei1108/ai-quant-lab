"""Data-only preparation for a frozen candidate; no switch or timer policy."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import sys
import tempfile
from contextlib import ExitStack

AUXILIARY_ROOTS = (
    "finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT",
    "finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING",
    "finmind/FuturesKbars1mFromTick/TX",
    "finmind/TaiwanStockPrice/TAIEX-PRICE-INDEX",
)

def roster_market_roots(roster):
    """Every root a daily input reads: the day strategies' and the multi-day
    lane strategies' roots no day strategy reads."""
    return ({root for strategy in roster["strategies"] for root in strategy.get("market_roots", [])}
            | set(roster.get("multi_day_market_roots", [])))

def seed_market_inputs(metadata, source, target):
    """Seed only missing auxiliary caches; never replace an existing Paper dataset."""
    roots = roster_market_roots(metadata["roster"])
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

def paper_root(host_root):
    """The Paper storage: the plain directory the Go bootstrap creates, or the
    previous host layout's alias (paper -> operational) resolved once."""
    paper = host_root / "paper"
    if paper.is_symlink():
        operational = host_root / "operational"
        if paper.resolve() != operational or operational.is_symlink() or not operational.is_dir():
            raise ValueError("Paper alias differs from the formal operational layout")
        return operational
    if not paper.is_dir():
        raise ValueError("Paper storage is missing")
    return paper

def active_market_roots(host_root):
    root = paper_root(host_root)
    context = json.loads((root / "runtime/agent-paper-runtime-context.json").read_bytes())
    if context.get("mode") != "paper" or context.get("status") != "active":
        raise ValueError("active Paper input scope must be known before initial data seed")
    if context.get("daily_context_schema_version") == 1:
        ref = context["roster_reference"]
        relative = PurePosixPath(ref["path"])
        if not str(relative).startswith("workspace/automation/runtime-control/rosters/") or ".." in relative.parts:
            raise ValueError("active roster path is invalid")
        path = root / relative
        if any(p.is_symlink() for p in (path, *path.parents)):
            raise ValueError("active roster must use the canonical runtime root")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != ref["sha256"]:
            raise ValueError("active roster binding differs")
        roster = json.loads(raw)
        return roster_market_roots(roster)
    if context.get("context_schema_version") == 3:
        return {"workspace/data/market/finmind/TaiwanFuturesDaily/TMF",
                "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"}
    raise ValueError("active Paper input scope is unsupported")

def paper_paused(units):
    """Every Paper timer and service the host named is inactive with no queued
    job, as the Go installer's paused-and-idle check requires, so no decision
    can read an input while it is seeded."""
    if not units:
        return False
    shown = subprocess.check_output(
        ["systemctl", "show", "--property=Id,ActiveState,Job", "--", *units], text=True
    )
    blocks = [dict(line.split("=", 1) for line in block.splitlines() if "=" in line)
              for block in shown.strip().split("\n\n")]
    return (len(blocks) == len(units)
            and all(block.get("ActiveState") in ("inactive", "failed") and block.get("Job", "") in ("", "0")
                    for block in blocks))

def seed_prepared_market(release, host_root=Path("/srv/aiql"), lock_root=Path("/var/lib/aiql-host"), paused_units=()):
    if not re.fullmatch(r"[A-Za-z0-9._-]{1,128}", release):
        raise ValueError("invalid prepared daily release")
    metadata = json.loads((host_root / "daily-candidates" / release / "prepared.json").read_bytes())
    if metadata.get("release_id") != release:
        raise ValueError("prepared daily release differs")
    roots = roster_market_roots(metadata["roster"])
    needed = [name for name in AUXILIARY_ROOTS if "workspace/data/market/" + name in roots]
    if not needed:
        return {"seeded_datasets": 0, "seeded_bytes": 0, "orders_submitted": 0, "live_effect": "none"}
    operational = paper_root(host_root)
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
        conflicts = [name for name in guarded
                     if any(("workspace/data/market/" + name) == root
                            or ("workspace/data/market/" + name).startswith(root + "/")
                            or root.startswith("workspace/data/market/" + name + "/") for root in active)]
        # A fresh host's first Context may already name these inputs; they are
        # seeded only while every Paper unit is inactive, checked under
        # control.lock so no Context switch or timer enable can follow it.
        if conflicts and not paper_paused(paused_units):
            raise ValueError("cannot seed inputs used by the active Paper roster while Paper can run")
        # Scheduled decisions need no new lock: they can only read the existing
        # disjoint roster; control.lock prevents a Context switch during publish.
        return seed_market_inputs(metadata, source, target)

if __name__ == "__main__":
    if len(sys.argv) < 3 or sys.argv[1] != "--seed-market":
        raise SystemExit(2)
    print(json.dumps(seed_prepared_market(sys.argv[2], paused_units=tuple(sys.argv[3:]))))
