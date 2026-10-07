from contextlib import closing
import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
spec = importlib.util.spec_from_file_location("paper_signal_evidence", ROOT / "deploy/host/paper_signal_evidence.py")
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


class SignalEvidenceTests(unittest.TestCase):
    def fixture(self, root, canonical=False):
        day = "2026-10-07"
        blob = lambda v: json.dumps(v, sort_keys=True).encode()
        b64 = lambda v: base64.b64encode(v).decode()
        snapshot = blob({"trading_date":day,"phase":"premarket","issued_at":"2026-10-07T08:17:30+08:00"})
        sha = hashlib.sha256(snapshot).hexdigest()
        proposal = {"trading_date":day,"phase":"premarket","action":"select","strategy_id":"strategy-a","strategy_version":"1.0.0","input_sha256":sha,"regime":{"direction":"Bull"}}
        decision = {"trading_date":day,"phase":"premarket","action":"cash","issued_at":"2026-10-07T08:18:37+08:00","input_binding":{"input_snapshot_sha256":sha}}
        artifact = {"schema_version":"1","signal_id":"sig-"+"a"*20,"created_at":"2026-10-07T08:18:50+08:00","strategy_id":"strategy-a","strategy_version":"1.0.0","purpose":"paper","as_of":day,"data_product":"TMF","raw_signal":"flat","effective_signal":"flat","portfolio_eligible":True,"portfolio_decision":False,"risk_approved":False,"execution_authorized":False,"lifecycle_effect":"none","signal_detail":{"as_of":day,"raw_signal":"flat","decision_reason":"foreign_signal_not_confirmed"},"regime_gate":{"passed":True,"reason":"matched","market_agent_regime":proposal["regime"]}}
        raw = blob(artifact)
        payload = {"decision_bytes":b64(blob(decision)),"input_bytes":b64(snapshot),"proposal_bytes":b64(blob(proposal))}
        if canonical:
            payload["signal_evaluation"] = {"status":"observed","artifact_bytes":b64(raw),"artifact_sha256":hashlib.sha256(raw).hexdigest()}
        db = root / "runtime.sqlite3"
        with closing(sqlite3.connect(db)) as conn, conn:
            conn.execute("CREATE TABLE runtime_events(event_sequence INTEGER, event_type TEXT, schedule_id TEXT,payload_json TEXT,created_at TEXT)")
            conn.execute("INSERT INTO runtime_events VALUES(1,?,?,?,?)", ("paper.daily_decision.accepted","paper-decision-"+day+"-premarket",json.dumps(payload),"2026-10-07T08:18:55+08:00"))
        path = root / "signals" / day / (artifact["signal_id"]+".json")
        path.parent.mkdir(parents=True)
        path.write_bytes(raw)
        return db, path, payload, artifact

    def test_legacy_reason_read_without_upgrading_its_binding(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); db, path, _, _ = self.fixture(root)
            before = db.read_bytes()
            result = reader.inspect_signal("2026-10-07", db, root/"signals")
            self.assertEqual(result["signal"]["decision_reason"], "foreign_signal_not_confirmed")
            self.assertEqual(result["binding"], "legacy_identity_and_time_only")
            self.assertFalse(result["canonical_signal_binding"])
            self.assertFalse(result["transaction_authority"])
            self.assertEqual(before, db.read_bytes())

    def test_canonical_evidence_survives_removing_container_artifact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); db, path, _, _ = self.fixture(root, True)
            path.unlink()
            result = reader.inspect_signal("2026-10-07", db, root/"signals")
            self.assertEqual(result["binding"], "canonical_journal")
            self.assertEqual(result["signal"]["raw_signal"], "flat")

    def test_legacy_ambiguity_stale_and_missing_are_not_guessed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); db, path, _, a = self.fixture(root)
            a["signal_id"]="sig-"+"b"*20
            other = path.with_name(a["signal_id"]+".json"); other.write_text(json.dumps(a))
            self.assertEqual(reader.inspect_signal("2026-10-07",db,root/"signals")["reason"],"legacy_signal_artifact_ambiguous")
            other.unlink(); a["created_at"]="2026-10-07T08:10:00+08:00"; a["signal_id"]=path.stem; path.write_text(json.dumps(a))
            self.assertEqual(reader.inspect_signal("2026-10-07",db,root/"signals")["reason"],"legacy_signal_artifact_unavailable")
            a["created_at"]="2026-10-07T08:18:56+08:00"; path.write_text(json.dumps(a))
            self.assertEqual(reader.inspect_signal("2026-10-07",db,root/"signals")["reason"],"legacy_signal_artifact_unavailable")
            path.unlink()
            self.assertEqual(reader.inspect_signal("2026-10-07",db,root/"signals")["status"],"not_observed")

    def test_invalid_hash_and_dates_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp); db, _, payload, _ = self.fixture(root, True)
            payload["signal_evaluation"]["artifact_sha256"]="0"*64
            with closing(sqlite3.connect(db)) as conn, conn: conn.execute("UPDATE runtime_events SET payload_json=?", (json.dumps(payload),))
            with self.assertRaises(ValueError): reader.inspect_signal("2026-10-07",db,root/"signals")
            for day in ("../2026-10-07", "2026-02-30", "2026-10-07/signals"):
                with self.assertRaises(ValueError): reader.inspect_signal(day,db,root/"signals")


if __name__ == "__main__": unittest.main()
