package multidaypaper

import (
	"encoding/json"
	"testing"
	"time"
)

func verifiedSnapshotFixture(at time.Time, equity int64, net map[string]int) AccountSnapshot {
	return AccountSnapshot{SnapshotID: "snapshot-" + at.Format("150405"), CapturedAt: at, VerifiedEquityTWD: equity, EquityVerified: true, Reconciled: true, NetByContract: net}
}

func TestObserveVerifiedAccountRecordsTheObservationUsedForThrottling(t *testing.T) {
	at := time.Date(2026, 10, 21, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	first := verifiedSnapshotFixture(at, 200_000, nil)
	observed, err := Ledger{}.ObserveVerifiedAccount(first, at)
	if err != nil || observed.LastVerifiedAccount == nil || observed.LastVerifiedAccount.SnapshotID != first.SnapshotID || !observed.LastVerifiedAt.Equal(at) {
		t.Fatalf("observed=%+v err=%v", observed, err)
	}
	first.NetByContract = map[string]int{"TMF202611": 1}
	if observed.LastVerifiedAccount.NetByContract["TMF202611"] != 0 {
		t.Fatal("the recorded observation aliased the caller's map")
	}
	cloned := observed.clone()
	cloned.LastVerifiedAccount.VerifiedEquityTWD = 1
	if observed.LastVerifiedAccount.VerifiedEquityTWD != 200_000 {
		t.Fatal("clone shared the recorded observation")
	}
	raw, err := json.Marshal(observed)
	if err != nil {
		t.Fatal(err)
	}
	var decoded Ledger
	if err = json.Unmarshal(raw, &decoded); err != nil || decoded.LastVerifiedAccount == nil || !decoded.LastVerifiedAt.Equal(at) {
		t.Fatalf("round trip lost the observation: %s err=%v", raw, err)
	}
	var legacy Ledger
	if err = json.Unmarshal([]byte(`{"positions":[],"realized_pnl_twd":0,"account_high_water_twd":100,"last_counted_trading_date":"","stopped_at_by_strategy":{}}`), &legacy); err != nil || legacy.LastVerifiedAccount != nil || !legacy.LastVerifiedAt.IsZero() {
		t.Fatalf("legacy ledger must decode as never recorded: %+v err=%v", legacy, err)
	}
}

func TestVerifiedSnapshotDueOnlyForChangesHeartbeatOrFirstObservation(t *testing.T) {
	at := time.Date(2026, 10, 21, 9, 0, 0, 0, time.FixedZone("Asia/Taipei", 8*60*60))
	base := verifiedSnapshotFixture(at, 200_000, nil)
	if !(Ledger{}).VerifiedSnapshotDue(base, at, VerifiedSnapshotHeartbeat) {
		t.Fatal("a ledger without a recorded observation must record")
	}
	recorded, err := Ledger{}.ObserveVerifiedAccount(base, at)
	if err != nil {
		t.Fatal(err)
	}
	unchanged := verifiedSnapshotFixture(at.Add(time.Minute), 200_000, nil)
	if recorded.VerifiedSnapshotDue(unchanged, at.Add(time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("an unchanged account one minute later must not record again")
	}
	if !recorded.VerifiedSnapshotDue(unchanged, at.Add(VerifiedSnapshotHeartbeat), VerifiedSnapshotHeartbeat) {
		t.Fatal("the heartbeat must force a record")
	}
	if !recorded.VerifiedSnapshotDue(verifiedSnapshotFixture(at.Add(time.Minute), 200_500, nil), at.Add(time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("a raised equity high-water must record")
	}
	lowerEquity := verifiedSnapshotFixture(at.Add(time.Minute), 199_000, nil)
	if !recorded.VerifiedSnapshotDue(lowerEquity, at.Add(time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("a changed verified equity must record")
	}
	if !recorded.VerifiedSnapshotDue(verifiedSnapshotFixture(at.Add(time.Minute), 200_000, map[string]int{"TMF202611": 1}), at.Add(time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("a changed net exposure must record")
	}
	unreconciled := unchanged
	unreconciled.Reconciled = false
	if !recorded.VerifiedSnapshotDue(unreconciled, at.Add(time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("a changed reconciliation flag must record")
	}
	stopped := unchanged
	stopped.ActiveStopConditions = []string{"daily_loss"}
	if !recorded.VerifiedSnapshotDue(stopped, at.Add(time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("a changed active stop condition must record")
	}
	if !recorded.VerifiedSnapshotDue(unchanged, at.Add(-time.Minute), VerifiedSnapshotHeartbeat) {
		t.Fatal("an observation older than the recorded one must record rather than trust the clock")
	}
	if !recorded.VerifiedSnapshotDue(unchanged, at.Add(time.Minute), 0) {
		t.Fatal("a zero heartbeat must always record")
	}
}
