"""Data-only candidate seeds preserve atomic files, locks and source identity."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("paper_candidate", ROOT / "deploy/host/paper_candidate.py")
candidate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(candidate)


class AuxiliaryMarketSeedTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.source = Path(temporary.name) / "development"
        self.target = Path(temporary.name) / "paper"
        self.source.mkdir()
        self.target.mkdir()
        self.fee = candidate.AUXILIARY_ROOTS[1]
        root = self.source / self.fee
        root.mkdir(parents=True)
        (root / "latest-index.json").write_bytes(b'{"snapshots":[]}')
        (root / "facts.jsonl").write_bytes(b'{"date":"2026-09-22"}\n')
        (self.source / "research-history.duckdb").write_bytes(b"market-research-fixture")
        self.metadata = {"roster": {"strategies": [{"market_roots": ["workspace/data/market/" + self.fee]}]}}

    def test_seed_is_bounded_atomic_and_does_not_overwrite_paper_data(self):
        (self.source / "runtime.sqlite3").write_bytes(b"must-not-copy")
        result = candidate.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertEqual(result["seeded_datasets"], 2)
        self.assertFalse((self.target / "runtime.sqlite3").exists())
        database = self.target / "research-history.duckdb"
        database.write_bytes(b"existing-paper-cache")
        repeated = candidate.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertEqual(repeated["seeded_datasets"], 0)
        self.assertEqual(database.read_bytes(), b"existing-paper-cache")
        self.assertFalse(list(self.target.rglob(".market-seed-*")))

    def test_missing_projection_stops_before_any_target_is_published(self):
        (self.source / self.fee / "latest-index.json").unlink()
        with self.assertRaisesRegex(ValueError, "indexed market facts"):
            candidate.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertEqual(list(self.target.iterdir()), [])

    def test_a_changing_source_cannot_publish_a_partial_database(self):
        original = candidate.shutil.copyfile
        def changing_copy(source, target):
            original(source, target)
            if source.name == "research-history.duckdb":
                source.write_bytes(b"changed-source")
        with patch.object(candidate.shutil, "copyfile", changing_copy):
            with self.assertRaisesRegex(ValueError, "source changed"):
                candidate.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertFalse((self.target / "research-history.duckdb").exists())
        self.assertFalse(list(self.target.rglob(".market-seed-*")))

    def test_uncheckpointed_source_is_rejected_without_discarding_wal(self):
        wal = self.source / "research-history.duckdb.wal"
        wal.write_bytes(b"committed-data-not-in-base-file")
        with self.assertRaisesRegex(ValueError, "checkpoint"):
            candidate.seed_market_inputs(self.metadata, self.source, self.target)
        self.assertTrue(wal.exists())
        self.assertEqual(list(self.target.iterdir()), [])

    @unittest.skipIf(sys.platform == "win32", "Production lock and symlink layout is Linux")
    def test_formal_alias_and_actual_writer_locks_guard_the_initial_seed(self):
        import fcntl
        with tempfile.TemporaryDirectory() as directory:
            host = Path(directory)
            operational = host / "operational"
            target = operational / "workspace/data/market"
            target.mkdir(parents=True)
            (host / "paper").symlink_to(operational, target_is_directory=True)
            source = host / "development/workspace/data/market"
            candidate.shutil.copytree(self.source, source)
            control = operational / "runtime"
            control.mkdir()
            (control / "agent-paper-runtime-context.json").write_text(json.dumps({
                "context_schema_version": 3, "mode": "paper", "status": "active"
            }))
            prepared = host / "daily-candidates/test"
            prepared.mkdir(parents=True)
            (prepared / "prepared.json").write_text(json.dumps({"release_id": "test", **self.metadata}))
            locks = host / "locks"
            locks.mkdir()
            for name in ("development-control.lock", "control.lock"):
                with (locks / name).open("a+b") as held:
                    fcntl.flock(held.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    with self.assertRaisesRegex(ValueError, "runtime operation busy"):
                        candidate.seed_prepared_market("test", host, locks)
            with patch.object(candidate.subprocess, "check_output", return_value="false\n"):
                result = candidate.seed_prepared_market("test", host, locks)
            self.assertEqual(result["seeded_datasets"], 2)
            self.assertTrue((target / self.fee / "latest-index.json").is_file())

    def test_canonical_active_roster_binding_cannot_hide_auxiliary_inputs(self):
        # The Go bootstrap lays Paper out as a plain directory; no alias exists.
        with tempfile.TemporaryDirectory() as directory:
            host = Path(directory)
            runtime = host / "paper/runtime"
            runtime.mkdir(parents=True)
            relative = "workspace/automation/runtime-control/rosters/active.json"
            path = host / "paper" / relative
            path.parent.mkdir(parents=True)
            raw = json.dumps(self.metadata["roster"]).encode()
            path.write_bytes(raw)
            context = {"mode": "paper", "status": "active", "daily_context_schema_version": 1,
                       "roster_reference": {"path": relative, "sha256": candidate.hashlib.sha256(raw).hexdigest()}}
            (runtime / "agent-paper-runtime-context.json").write_text(json.dumps(context))
            self.assertIn("workspace/data/market/" + self.fee, candidate.active_market_roots(host))
            path.write_bytes(b'{"strategies":[]}')
            with self.assertRaisesRegex(ValueError, "binding differs"):
                candidate.active_market_roots(host)


class FreshHostSeedTests(unittest.TestCase):
    """A fresh host's first Context already names the auxiliary inputs."""

    @unittest.skipIf(sys.platform == "win32", "Production lock and symlink layout is Linux")
    def test_active_roster_inputs_seed_only_while_every_paper_unit_is_inactive(self):
        with tempfile.TemporaryDirectory() as directory:
            host = Path(directory)
            fee = candidate.AUXILIARY_ROOTS[1]
            source = host / "development/workspace/data/market"
            (source / fee).mkdir(parents=True)
            (source / fee / "latest-index.json").write_bytes(b'{"snapshots":[]}')
            (source / "research-history.duckdb").write_bytes(b"market-research-fixture")
            target = host / "paper/workspace/data/market"
            target.mkdir(parents=True)
            roster = {"strategies": [{"market_roots": ["workspace/data/market/" + fee]}]}
            raw = json.dumps(roster).encode()
            relative = "workspace/automation/runtime-control/rosters/active.json"
            (host / "paper" / relative).parent.mkdir(parents=True)
            (host / "paper" / relative).write_bytes(raw)
            (host / "paper/runtime").mkdir()
            (host / "paper/runtime/agent-paper-runtime-context.json").write_text(json.dumps({
                "mode": "paper", "status": "active", "daily_context_schema_version": 1,
                "roster_reference": {"path": relative, "sha256": candidate.hashlib.sha256(raw).hexdigest()}}))
            prepared = host / "daily-candidates/test"
            prepared.mkdir(parents=True)
            (prepared / "prepared.json").write_text(json.dumps({"release_id": "test", "roster": roster}))
            locks = host / "locks"
            locks.mkdir()
            units = ("aiql-portfolio-paper-tick.timer", "aiql-portfolio-paper-tick.service")

            import fcntl

            def held(name):
                with (locks / name).open("a+b") as stream:
                    try:
                        fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
                    except BlockingIOError:
                        return True
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
                    return False

            def systemd(states):
                def check_output(command, text):
                    if command[0] == "docker":
                        return "false\n"
                    # The units are read while the seeder holds both writer locks.
                    self.assertTrue(held("control.lock") and held("development-control.lock"))
                    self.assertEqual(command[-len(units):], list(units))
                    return "\n\n".join(f"Id={unit}\nActiveState={state}\nJob={job}"
                                       for unit, (state, job) in zip(units, states)) + "\n"
                return check_output

            refused = (([("active", ""), ("inactive", "")], units),
                       ([("inactive", ""), ("inactive", "4211")], units),
                       ([("inactive", "")], units),
                       ([], ()))
            for states, given in refused:
                with patch.object(candidate.subprocess, "check_output", side_effect=systemd(states)):
                    with self.assertRaisesRegex(ValueError, "while Paper can run"):
                        candidate.seed_prepared_market("test", host, locks, given)
            self.assertFalse((target / fee).exists())
            with patch.object(candidate.subprocess, "check_output", side_effect=systemd([("inactive", ""), ("failed", "0")])):
                result = candidate.seed_prepared_market("test", host, locks, units)
            self.assertEqual(result["seeded_datasets"], 2)
            self.assertTrue((target / fee / "latest-index.json").is_file())
