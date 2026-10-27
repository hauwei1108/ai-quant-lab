package dashboard

import (
	"os"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// TestRuntimeRecordOfAnInvalidChainOverrulesTheDashboardsOwnVerification:
// while the Runtime's record of a definitive chain failure stands beside the
// database, status and the Evidence routes report the chain untrusted even
// though the rows still verify on their own (a truncated chain does); once the
// Owner removes the record after repairing the data, the chain verifies again.
func TestRuntimeRecordOfAnInvalidChainOverrulesTheDashboardsOwnVerification(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.dayRound(14, 23000, 23050, true)
	reader := f.reader(septemberAt(17, 9, 0), ModePaper)
	warmEvidence(t, reader)
	if status := statusOf(t, reader); status.Integrity.Chain != "verified" {
		t.Fatalf("before the record: %+v", status.Integrity)
	}
	if performance := performanceOf(t, reader, septemberRange(14, 16)); performance.Integrity.Chain != "verified" {
		t.Fatalf("before the record: %+v", performance.Integrity)
	}
	if err := opsruntime.InvalidateChainMark(f.runtimePath, "the marked row is missing"); err != nil {
		t.Fatal(err)
	}
	status := statusOf(t, reader)
	if status.Integrity.Chain != "untrusted" || !contains(status.Ledger.IntegrityReasons, ledgerCutChainBreak) {
		t.Fatalf("status beside the record: integrity %+v ledger %+v", status.Integrity, status.Ledger)
	}
	if performance := performanceOf(t, reader, septemberRange(14, 16)); performance.Integrity.Chain != "untrusted" || performance.DataStatus == APIDataComplete {
		t.Fatalf("performance beside the record: %+v %s", performance.Integrity, performance.DataStatus)
	}
	if err := os.Remove(opsruntime.ChainInvalidPath(f.runtimePath)); err != nil {
		t.Fatal(err)
	}
	if status := statusOf(t, reader); status.Integrity.Chain != "verified" {
		t.Fatalf("after the record is removed: %+v", status.Integrity)
	}
}
