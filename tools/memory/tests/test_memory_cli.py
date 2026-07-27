import hashlib
import importlib.util
import json
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

import yaml


MODULE_PATH = Path(__file__).resolve().parents[1] / "bin" / "memory.py"
SPEC = importlib.util.spec_from_file_location("memory_cli_under_test", MODULE_PATH)
MEMORY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MEMORY)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


class MemoryTests(unittest.TestCase):
    def setUp(self):
        self.original_root = MEMORY.ROOT
        self.original_memory_root = MEMORY.MEMORY_ROOT
        self.original_index_root = MEMORY.INDEX_ROOT
        self.original_recall_root = MEMORY.RECALL_ROOT
        self.original_lesson_root = MEMORY.LESSON_ROOT
        self.temporary = tempfile.TemporaryDirectory()
        root = Path(self.temporary.name)
        MEMORY.ROOT = root
        MEMORY.MEMORY_ROOT = root / "workspace" / "memory"
        MEMORY.INDEX_ROOT = MEMORY.MEMORY_ROOT / "indexes"
        MEMORY.RECALL_ROOT = MEMORY.MEMORY_ROOT / "recalls"
        MEMORY.LESSON_ROOT = MEMORY.MEMORY_ROOT / "lessons" / "proposed"

    def tearDown(self):
        MEMORY.ROOT = self.original_root
        MEMORY.MEMORY_ROOT = self.original_memory_root
        MEMORY.INDEX_ROOT = self.original_index_root
        MEMORY.RECALL_ROOT = self.original_recall_root
        MEMORY.LESSON_ROOT = self.original_lesson_root
        self.temporary.cleanup()

    def write_decision(self, name: str, created_at: str, body: str) -> Path:
        path = MEMORY.ROOT / "workspace" / "decisions" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            "---\n"
            f"decision_id: {name.removesuffix('.md')}\n"
            f"created_at: {created_at}\n"
            "status: approved\n"
            "---\n\n"
            f"# {body}\n",
            encoding="utf-8",
        )
        return path

    def test_index_excludes_future_and_recall_respects_cutoff(self):
        past = self.write_decision(
            "2026-07-24-past.md",
            "2026-07-24T12:00:00+08:00",
            "TMF Carry Paper經驗",
        )
        self.write_decision(
            "2026-07-26-future.md",
            "2026-07-26T12:00:00+08:00",
            "未來資訊",
        )
        payload, code = MEMORY.command_index(
            Namespace(as_of="2026-07-25T08:00:00+08:00")
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["source_count"], 1)
        index_path = Path(payload["data"]["artifact"])
        recall, recall_code = MEMORY.command_recall(
            Namespace(
                index=str(index_path),
                as_of="2026-07-25T08:00:00+08:00",
                query="TMF Carry",
                agent=None,
                product=None,
                strategy=None,
                regime=None,
                source_type=None,
                limit=10,
                dry_run=False,
            )
        )
        self.assertEqual(recall_code, 0)
        self.assertEqual(recall["data"]["result_count"], 1)
        self.assertEqual(recall["data"]["results"][0]["sha256"], sha(past))

    def test_recall_fails_closed_when_source_changes(self):
        source = self.write_decision(
            "2026-07-24-source.md",
            "2026-07-24T12:00:00+08:00",
            "原始內容",
        )
        payload, _ = MEMORY.command_index(
            Namespace(as_of="2026-07-25T08:00:00+08:00")
        )
        source.write_text(source.read_text(encoding="utf-8") + "改變", encoding="utf-8")
        with self.assertRaises(MEMORY.CliError) as raised:
            MEMORY.command_recall(
                Namespace(
                    index=payload["data"]["artifact"],
                    as_of="2026-07-25T08:00:00+08:00",
                    query="原始",
                    agent=None,
                    product=None,
                    strategy=None,
                    regime=None,
                    source_type=None,
                    limit=10,
                    dry_run=True,
                )
            )
        self.assertEqual(raised.exception.error_code, "memory_source_hash_mismatch")

    def test_propose_writes_only_non_authoritative_lesson(self):
        source = self.write_decision(
            "2026-07-24-evidence.md",
            "2026-07-24T12:00:00+08:00",
            "可驗證證據",
        )
        lesson = {
            "memory_schema_version": 1,
            "lesson_id": "lesson-tmf-test",
            "created_at": "2026-07-25T12:00:00+08:00",
            "created_by": "Memory Agent",
            "status": "proposed",
            "memory_type": "strategy",
            "as_of": "2026-07-25T11:00:00+08:00",
            "scope": {
                "products": ["TMF"],
                "strategies": ["tmf-test"],
                "regimes": [],
                "sessions": ["day"],
            },
            "facts": ["來源已記錄一項可驗證事件"],
            "inferences": [{"statement": "需要更多週期", "confidence": 0.5}],
            "recommendations": ["交給Validation Agent追蹤"],
            "sources": [{"path": str(source), "sha256": sha(source)}],
            "authority_effect": {
                "policy": False,
                "strategy_lifecycle": False,
                "portfolio": False,
                "risk": False,
                "execution": False,
                "broker": False,
            },
        }
        lesson_path = MEMORY.ROOT / "lesson.yaml"
        lesson_path.write_text(
            yaml.safe_dump(lesson, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        payload, code = MEMORY.command_propose(
            Namespace(file=str(lesson_path), dry_run=False)
        )
        self.assertEqual(code, 0)
        self.assertEqual(payload["data"]["status"], "proposed")
        saved = json.loads(Path(payload["data"]["artifact"]).read_text(encoding="utf-8"))
        self.assertTrue(all(value is False for value in saved["authority_effect"].values()))

    def test_propose_rejects_authority_effect(self):
        source = self.write_decision(
            "2026-07-24-risk.md",
            "2026-07-24T12:00:00+08:00",
            "風控證據",
        )
        lesson = {
            "memory_schema_version": 1,
            "lesson_id": "lesson-risk-change",
            "created_at": "2026-07-25T12:00:00+08:00",
            "created_by": "Memory Agent",
            "status": "proposed",
            "memory_type": "governance",
            "as_of": "2026-07-25T11:00:00+08:00",
            "scope": {},
            "facts": ["一項事實"],
            "inferences": [],
            "recommendations": [],
            "sources": [{"path": str(source), "sha256": sha(source)}],
            "authority_effect": {
                "policy": False,
                "strategy_lifecycle": False,
                "portfolio": False,
                "risk": True,
                "execution": False,
                "broker": False,
            },
        }
        lesson_path = MEMORY.ROOT / "lesson-risk.yaml"
        lesson_path.write_text(
            yaml.safe_dump(lesson, allow_unicode=True, sort_keys=False),
            encoding="utf-8",
        )
        with self.assertRaises(MEMORY.CliError) as raised:
            MEMORY.command_propose(Namespace(file=str(lesson_path), dry_run=True))
        self.assertEqual(raised.exception.error_code, "lesson_authority_effect_forbidden")

    def test_audit_verifies_complete_index(self):
        self.write_decision(
            "2026-07-24-audit.md",
            "2026-07-24T12:00:00+08:00",
            "Audit來源",
        )
        payload, _ = MEMORY.command_index(
            Namespace(as_of="2026-07-25T08:00:00+08:00")
        )
        audited, code = MEMORY.command_audit(
            Namespace(index=payload["data"]["artifact"])
        )
        self.assertEqual(code, 0)
        self.assertEqual(audited["data"]["new_failures"], 0)
        self.assertEqual(
            audited["data"]["checks_passed"],
            audited["data"]["checks_total"],
        )

    def test_index_and_recall_are_idempotent(self):
        self.write_decision(
            "2026-07-24-idempotent.md",
            "2026-07-24T12:00:00+08:00",
            "可重複召回",
        )
        first, _ = MEMORY.command_index(
            Namespace(as_of="2026-07-25T08:00:00+08:00")
        )
        second, _ = MEMORY.command_index(
            Namespace(as_of="2026-07-25T08:00:00+08:00")
        )
        self.assertEqual(first["data"]["artifact"], second["data"]["artifact"])
        recall_args = Namespace(
            index=first["data"]["artifact"],
            as_of="2026-07-25T08:00:00+08:00",
            query="可重複召回",
            agent=None,
            product=None,
            strategy=None,
            regime=None,
            source_type=None,
            limit=10,
            dry_run=False,
        )
        first_recall, _ = MEMORY.command_recall(recall_args)
        second_recall, _ = MEMORY.command_recall(recall_args)
        self.assertEqual(
            first_recall["data"]["artifact"],
            second_recall["data"]["artifact"],
        )


if __name__ == "__main__":
    unittest.main()
