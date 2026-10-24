package dashboard

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"sync/atomic"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

func statusOf(t *testing.T, query StatusQuery) StatusResponse {
	t.Helper()
	value, err := query.Status(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for _, field := range statusPermanentUnknowns {
		if !contains(value.UnknownFields, field) {
			t.Fatalf("status lacks the permanent unknown %s: %v", field, value.UnknownFields)
		}
	}
	return value
}

func writeRuntimeContext(t *testing.T, runtimePath, content string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(filepath.Dir(runtimePath), runtimeContextName), []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}

const statusImage = "sha256:" + "ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12ab12"

// TestStatusIdentity: the runtime context binds the release (missing,
// oversized, invalid and Live contexts do not), the release state comes from
// its row, the image is the local image ID (a registry reference binds none),
// and corroboration needs the release row, the ledger and a worker receipt to
// agree.
func TestStatusIdentity(t *testing.T) {
	for name, test := range map[string]struct {
		content string
		reason  string
	}{
		"missing":   {"", "runtime_context_missing"},
		"oversized": {`{"operational_release_id":"` + strings.Repeat("a", runtimeContextLimit) + `"}`, "runtime_context_unreadable"},
		"invalid":   {`{"operational_release_id":"../escape","mode":"paper"}`, "runtime_context_invalid"},
		"live":      {`{"operational_release_id":"` + ledgerWriterRelease + `","mode":"live"}`, "runtime_context_not_paper"},
		// A release id with an AWS account id inside matches the release
		// pattern but is not bound, so the account never reaches the status.
		"account_digits": {`{"operational_release_id":"aiql-123456789012-x","mode":"paper"}`, "runtime_context_invalid"},
	} {
		t.Run(name, func(t *testing.T) {
			f := newLedgerFixture(t)
			f.w.initial("2026-09-14", septemberAt(14, 8, 40))
			reader := f.reader(septemberAt(14, 9, 0), ModePaper)
			if test.content != "" {
				writeRuntimeContext(t, f.runtimePath, test.content)
			}
			value := statusOf(t, reader)
			release := value.Identity.PaperRelease
			if release.Status != "unavailable" || valueOrEmpty(release.Reason) != test.reason || release.ReleaseID != nil || release.Corroborated != nil || value.Identity.PaperImage.BoundDigest != nil {
				t.Fatalf("%s: status=%s reason=%s release=%s", name, release.Status, valueOrEmpty(release.Reason), valueOrEmpty(release.ReleaseID))
			}
		})
	}
	f := newLedgerFixture(t)
	db, err := openTestWriter(f.runtimePath)
	if err != nil {
		t.Fatal(err)
	}
	insertCanaryRelease(t, db, ledgerWriterRelease)
	_ = db.Close()
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.event(paperWorkerStartedEvent, "", map[string]any{"receipt": map[string]any{"release_id": ledgerWriterRelease, "image_digest": statusImage}}, septemberAt(14, 8, 20))
	reader := f.reader(septemberAt(14, 9, 0), ModePaper)
	writeRuntimeContext(t, f.runtimePath, `{"operational_release_id":"`+ledgerWriterRelease+`","exact_image_digest":"`+statusImage+`","mode":"paper"}`)
	cold := statusOf(t, reader)
	if cold.Identity.PaperRelease.Status != "bound" || valueOrEmpty(cold.Identity.PaperRelease.ReleaseState) != "canary" || cold.Identity.PaperRelease.Corroborated != nil || cold.Ledger.Status != "unavailable" || cold.Cache.State != "empty" {
		t.Fatalf("before any build: %+v ledger %+v cache %+v", cold.Identity, cold.Ledger, cold.Cache)
	}
	warmEvidence(t, reader)
	value := statusOf(t, reader)
	release, image := value.Identity.PaperRelease, value.Identity.PaperImage
	if release.Status != "bound" || valueOrEmpty(release.ReleaseID) != ledgerWriterRelease || release.Corroborated == nil || !*release.Corroborated || release.ReleaseUpdatedAt == nil {
		t.Fatalf("bound release %+v", release)
	}
	digest := "sha256:" + strings.Repeat("ab12", 16)
	if valueOrEmpty(image.BoundDigest) != digest || valueOrEmpty(image.RecordedDigest) != digest || valueOrEmpty(image.RecordedSource) != "decision_worker_receipt" {
		t.Fatalf("image %+v", image)
	}
	// A registry reference is not an image identity any more: it binds nothing.
	writeRuntimeContext(t, f.runtimePath, `{"operational_release_id":"`+ledgerWriterRelease+`","exact_image_digest":"example/aiql@`+statusImage+`","mode":"paper"}`)
	if registry := statusOf(t, reader).Identity.PaperImage; registry.BoundDigest != nil {
		t.Fatalf("a registry reference was bound as the image: %+v", registry)
	}
	writeRuntimeContext(t, f.runtimePath, `{"operational_release_id":"`+ledgerWriterRelease+`","exact_image_digest":"`+statusImage+`","mode":"paper"}`)
	encoded := string(encodeJSONWithoutHTML(value))
	if strings.Contains(encoded, "dkr.ecr") || strings.Contains(encoded, "123456789012") || strings.Contains(encoded, "manifest") {
		t.Fatalf("status leaked a repository, account or manifest path: %s", encoded)
	}
	if value.Ledger.Status != "verified" || value.Ledger.Revision == nil || *value.Ledger.Revision != 1 || value.Cache.State != "warm" || value.Cache.RuntimeTailSequence == nil || value.Cache.BudgetBytes == 0 || value.Cache.RetainedBytes == 0 {
		t.Fatalf("warm status ledger %+v cache %+v", value.Ledger, value.Cache)
	}
	if value.Clock.Calendar != "available" || valueOrEmpty(value.Clock.CurrentTradingDate) != "2026-09-14" || valueOrEmpty(value.Clock.Session) != "day" {
		t.Fatalf("clock %+v", value.Clock)
	}
}

// TestStatusMissingReleasesTable: the table is reported missing, never
// guessed.
func TestStatusMissingReleasesTable(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	reader := f.reader(septemberAt(14, 9, 0), ModePaper)
	writeRuntimeContext(t, f.runtimePath, `{"operational_release_id":"`+ledgerWriterRelease+`","exact_image_digest":"`+statusImage+`","mode":"paper"}`)
	if err := execRuntime(f.runtimePath, `DROP TABLE releases`); err != nil {
		t.Fatal(err)
	}
	value := statusOf(t, reader)
	if !contains(value.DataSources.MissingTables, "releases") || value.Identity.PaperRelease.ReleaseState != nil || !contains(value.UnknownFields, "identity.paper_release.release_state") || value.DataStatus != APIDataPartial {
		t.Fatalf("missing releases %+v %+v", value.DataSources, value.Identity)
	}
}

// statusCommandFixture writes Portfolio rows and the command log of 09-14.
func statusCommandFixture(t *testing.T) *ledgerFixture {
	f := newLedgerFixture(t)
	cycle := "agent-paper-20260914"
	day := "2026-09-14"
	f.w.initial(day, septemberAt(14, 8, 40))
	lot := f.w.open(day, multidaypaper.DayLane, multidaypaper.Long, 23000, septemberAt(14, 9, 0))
	f.w.close(day, lot, 23050, septemberAt(14, 13, 40))
	f.w.completed(day, septemberAt(14, 13, 46))
	f.w.event(riskRejectionEvent, cycle, map[string]any{"observation": map[string]any{"reason_code": "portfolio_lane_already_occupied"}}, septemberAt(14, 9, 20).Add(time.Second))
	log := func(stage, status string, at time.Time, exit int) {
		event := operationlog.Event{Mode: "paper", TradingDate: day, CycleID: cycle, Component: "runtime", Stage: stage, Status: status, OccurredAt: at}
		if status != "started" {
			event.Details = map[string]any{"exit_code": exit}
		}
		if status == "failed" {
			event.ErrorCode = "action_failed"
		}
		f.w.operationEvent(event)
	}
	log("paper-portfolio.open", "started", septemberAt(14, 8, 59), 0)
	log("paper-portfolio.open", "succeeded", septemberAt(14, 9, 0).Add(2*time.Second), 0)
	log("paper-portfolio.poll-risk", "started", septemberAt(14, 9, 20), 0)
	log("paper-portfolio.poll-risk", "succeeded", septemberAt(14, 9, 20).Add(2*time.Second), 0)
	log("paper-portfolio.close", "started", septemberAt(14, 13, 39), 0)
	log("paper-portfolio.close", "succeeded", septemberAt(14, 13, 40).Add(time.Second), 0)
	log("paper-portfolio.finalize", "started", septemberAt(14, 13, 50), 0)
	log("paper-portfolio.finalize", "succeeded", septemberAt(14, 13, 50).Add(time.Second), 0)
	log("paper-portfolio.tick", "started", septemberAt(14, 13, 55), 0)
	log("paper-portfolio.tick", "succeeded", septemberAt(14, 13, 55).Add(time.Second), 0)
	log("paper-portfolio.tick", "started", septemberAt(14, 13, 56), 0)
	f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: day, CycleID: "paper-day-20260914", Component: "runtime", Stage: "paper-day.capture-input", Status: "failed", ErrorCode: "action_failed", OccurredAt: septemberAt(14, 8, 10), Details: map[string]any{"exit_code": 3}})
	return f
}

// TestStatusCommands: the last run of each command, started_without_terminal
// by sequence, and what each Portfolio command did.
func TestStatusCommands(t *testing.T) {
	f := statusCommandFixture(t)
	reader := f.reader(septemberAt(14, 14, 0), ModePaper)
	warmEvidence(t, reader)
	value := statusOf(t, reader)
	if value.Commands.Status != "available" || value.Commands.Completeness != "unknown" {
		t.Fatalf("commands %+v", value.Commands)
	}
	items := map[string]StatusCommand{}
	for _, item := range value.Commands.Items {
		items[item.Stage] = item
	}
	want := map[string]struct{ result, outcome string }{
		"paper-portfolio.open":      {"exit_ok", "opened"},
		"paper-portfolio.poll-risk": {"exit_ok", "risk_rejected"},
		"paper-portfolio.close":     {"exit_ok", "closed"},
		"paper-portfolio.finalize":  {"exit_ok", "no_action"},
		"paper-portfolio.tick":      {"started_without_terminal", "unknown"},
		"paper-day.capture-input":   {"exit_failed", ""},
	}
	if len(items) != len(want) {
		t.Fatalf("items %+v", value.Commands.Items)
	}
	for stage, expected := range want {
		item := items[stage]
		if valueOrEmpty(item.LastProcessResult) != expected.result || valueOrEmpty(item.LastOutcome) != expected.outcome {
			t.Fatalf("%s: %+v (%s/%s)", stage, item, valueOrEmpty(item.LastProcessResult), valueOrEmpty(item.LastOutcome))
		}
	}
	if item := items["paper-portfolio.open"]; item.DateBasis != "cycle" || item.StartedSequence == nil || item.TerminalSequence == nil || *item.TerminalSequence <= *item.StartedSequence || item.ExitCode == nil || *item.ExitCode != 0 {
		t.Fatalf("open item %+v", item)
	}
	if item := items["paper-day.capture-input"]; item.DateBasis != "civil" || valueOrEmpty(item.ErrorCode) != "action_failed" || *item.ExitCode != 3 {
		t.Fatalf("capture item %+v", item)
	}
}

// TestStatusSameSecondPairMatchesExecutionFailure: a failed and a succeeded
// terminal row in the same second resolve, in either order, as the daily
// execution failure does (the later sequence wins).
func TestStatusSameSecondPairMatchesExecutionFailure(t *testing.T) {
	for _, failedLast := range []bool{false, true} {
		f := newLedgerFixture(t)
		f.w.initial("2026-09-14", septemberAt(14, 8, 40))
		at := septemberAt(14, 13, 45)
		rows := []operationlog.Event{
			{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-paper-20260914", Component: "runtime", Stage: "paper-portfolio.close-day", Status: "failed", ErrorCode: "action_failed", OccurredAt: at, Details: map[string]any{"exit_code": 1}},
			{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-paper-20260914", Component: "runtime", Stage: "paper-portfolio.close-day", Status: "succeeded", OccurredAt: at, Details: map[string]any{"exit_code": 0}},
		}
		if failedLast {
			rows[0], rows[1] = rows[1], rows[0]
		}
		f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-paper-20260914", Component: "runtime", Stage: "paper-portfolio.close-day", Status: "started", OccurredAt: at.Add(-time.Second)})
		for _, row := range rows {
			f.w.operationEvent(row)
		}
		reader := f.reader(septemberAt(14, 14, 0), ModePaper)
		warmEvidence(t, reader)
		value := statusOf(t, reader)
		var item StatusCommand
		for _, candidate := range value.Commands.Items {
			if candidate.Stage == "paper-portfolio.close-day" {
				item = candidate
			}
		}
		snapshot, release, err := reader.evidence(context.Background(), "2026-09-14")
		if err != nil {
			t.Fatal(err)
		}
		failure := snapshot.forDate("2026-09-14").executionFailure()
		release()
		v1Failed := failure != nil && failure.stage == "paper-portfolio.close-day"
		if (valueOrEmpty(item.LastProcessResult) == "exit_failed") != v1Failed || v1Failed != failedLast {
			t.Fatalf("failed last %v: status %s, v1 failure %v", failedLast, valueOrEmpty(item.LastProcessResult), failure)
		}
	}
}

// TestStatusAlertsAreValidated: payloads are never read, and identifiers and
// codes outside their patterns are null.
func TestStatusAlertsAreValidated(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	reader := f.reader(septemberAt(14, 9, 0), ModePaper)
	if err := execRuntime(f.runtimePath,
		`INSERT INTO alerts(alert_id,severity,code,status,payload_json,created_at,occurred_at,delivery_authorized) VALUES('alert-001','critical','runtime_failed_closed','open','{"recipient":"owner@example.com"}','2026-09-14T09:00:00+08:00','2026-09-14T08:59:00+08:00',1)`,
		`INSERT INTO alerts(alert_id,severity,code,status,payload_json,created_at,delivery_authorized) VALUES('alert 002','warning','Bad Code!','open','{}','2026-09-14T09:01:00+08:00',0)`,
		`INSERT INTO alert_delivery_events(delivery_event_id,alert_id,attempt,provider,status,deduplication_key_sha256,occurred_at) VALUES('delivery-1','alert-001',1,'gmail_api_oauth','delivered','`+strings.Repeat("a", 64)+`','2026-09-14T09:00:05+08:00')`,
		// ARN-like identifiers would carry an AWS account id.
		`INSERT INTO alerts(alert_id,release_id,schedule_id,severity,code,status,payload_json,created_at,delivery_authorized) VALUES('arn:aws:sns:ap-northeast-1:123456789012:alerts','arn:aws:lambda:ap-northeast-1:123456789012:function:x','arn:aws:events:ap-northeast-1:123456789012:rule/y','warning','runtime_failed_closed','open','{}','2026-09-14T09:02:00+08:00',0)`,
	); err != nil {
		t.Fatal(err)
	}
	value := statusOf(t, reader)
	alerts := value.Alerts
	if alerts.Status != "available" || alerts.RecordedTotal == nil || *alerts.RecordedTotal != 3 || len(alerts.Latest) != 3 || alerts.Resolution != "unknown" {
		t.Fatalf("alerts %+v", alerts)
	}
	if arn := alerts.Latest[0]; arn.AlertID != nil || arn.ReleaseID != nil || arn.ScheduleID != nil || valueOrEmpty(arn.Code) != "runtime_failed_closed" {
		t.Fatalf("ARN-like identifiers were sent: %+v", arn)
	}
	if strings.Contains(string(encodeJSONWithoutHTML(value)), "123456789012") {
		t.Fatal("an AWS account id reached the status")
	}
	newest, oldest := alerts.Latest[1], alerts.Latest[2]
	if newest.AlertID != nil || newest.Code != nil || valueOrEmpty(newest.Severity) != "warning" || newest.DeliveryStatus != "awaiting_authorization" {
		t.Fatalf("invalid alert %+v", newest)
	}
	if valueOrEmpty(oldest.AlertID) != "alert-001" || valueOrEmpty(oldest.Code) != "runtime_failed_closed" || oldest.DeliveryStatus != "delivered" || oldest.DeliveryAt == nil || oldest.OccurredAt == nil {
		t.Fatalf("delivered alert %+v", oldest)
	}
	if strings.Contains(string(encodeJSONWithoutHTML(value)), "owner@example.com") {
		t.Fatal("an alert payload reached the status")
	}
}

// TestStatusRejectsAWSIdentifiers: an identifier or code that names an AWS
// resource (an arn: prefix) or carries an AWS account id (twelve consecutive
// digits) is null, whatever pattern it otherwise matches: alert ids, codes,
// release and schedule ids, and the commands' cycle ids and error codes.
func TestStatusRejectsAWSIdentifiers(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-123456789012", Component: "runtime", Stage: "paper-portfolio.tick", Status: "started", OccurredAt: septemberAt(14, 9, 0)})
	f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-123456789012", Component: "runtime", Stage: "paper-portfolio.tick", Status: "failed", ErrorCode: "arn:aws:states:::x", OccurredAt: septemberAt(14, 9, 1), Details: map[string]any{"exit_code": 1}})
	f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-paper-20260914", Component: "runtime", Stage: "paper-portfolio.open", Status: "failed", ErrorCode: "e123456789012", OccurredAt: septemberAt(14, 9, 2), Details: map[string]any{"exit_code": 1}})
	reader := f.reader(septemberAt(14, 9, 5), ModePaper)
	if err := execRuntime(f.runtimePath,
		`INSERT INTO alerts(alert_id,release_id,schedule_id,severity,code,status,payload_json,created_at,delivery_authorized) VALUES('ops-alert-123456789012','aiql-123456789012-r','schedule-123456789012','warning','arn:aws:sns:ap-northeast-1:000000000000:alerts','open','{}','2026-09-14T09:02:00+08:00',0)`,
		`INSERT INTO alerts(alert_id,severity,code,status,payload_json,created_at,delivery_authorized) VALUES('ops-alert-abc','warning','arn:aws:sns','open','{}','2026-09-14T09:01:00+08:00',0)`,
	); err != nil {
		t.Fatal(err)
	}
	warmEvidence(t, reader)
	value := statusOf(t, reader)
	if len(value.Alerts.Latest) != 2 {
		t.Fatalf("alerts %+v", value.Alerts)
	}
	byMinute := map[int]StatusAlert{}
	for _, alert := range value.Alerts.Latest {
		byMinute[alert.CreatedAt.Minute()] = alert
	}
	if digits := byMinute[2]; digits.AlertID != nil || digits.ReleaseID != nil || digits.ScheduleID != nil || digits.Code != nil || valueOrEmpty(digits.Severity) != "warning" {
		t.Fatalf("an alert with an AWS account id was sent: id=%s release=%s schedule=%s code=%s", valueOrEmpty(digits.AlertID), valueOrEmpty(digits.ReleaseID), valueOrEmpty(digits.ScheduleID), valueOrEmpty(digits.Code))
	}
	if prefix := byMinute[1]; valueOrEmpty(prefix.AlertID) != "ops-alert-abc" || prefix.Code != nil {
		t.Fatalf("an arn: alert code was sent: id=%s code=%s", valueOrEmpty(prefix.AlertID), valueOrEmpty(prefix.Code))
	}
	items := map[string]StatusCommand{}
	for _, item := range value.Commands.Items {
		items[item.Stage] = item
	}
	if tick := items["paper-portfolio.tick"]; tick.CycleID != nil || tick.ErrorCode != nil || valueOrEmpty(tick.LastProcessResult) != "exit_failed" {
		t.Fatalf("a command's arn: error code or account cycle id was sent: cycle=%s error=%s", valueOrEmpty(tick.CycleID), valueOrEmpty(tick.ErrorCode))
	}
	if open := items["paper-portfolio.open"]; valueOrEmpty(open.CycleID) != "agent-paper-20260914" || open.ErrorCode != nil {
		t.Fatalf("a command's account error code was sent: cycle=%s error=%s", valueOrEmpty(open.CycleID), valueOrEmpty(open.ErrorCode))
	}
	encoded := string(encodeJSONWithoutHTML(value))
	if strings.Contains(encoded, "123456789012") || strings.Contains(encoded, "000000000000") || strings.Contains(encoded, "arn:") {
		t.Fatalf("an AWS identifier reached the status: %s", encoded)
	}
}

// TestStatusAnswersWithoutStore: a LazyReader whose store cannot open still
// answers with the clock and the context, and the store unavailable.
func TestStatusAnswersWithoutStore(t *testing.T) {
	root, err := filepath.Abs("../..")
	if err != nil {
		t.Fatal(err)
	}
	directory := t.TempDir()
	lazy, err := NewLazyReader(Config{Mode: ModePaper, RuntimeDBPath: filepath.Join(directory, "missing.sqlite3"), OperationLogDBPath: filepath.Join(directory, "operation-log.sqlite3"), RepositoryRoot: root, Now: func() time.Time { return septemberAt(14, 20, 0) }}, time.Minute, nil)
	if err != nil {
		t.Fatal(err)
	}
	defer lazy.Close()
	writeRuntimeContext(t, filepath.Join(directory, "missing.sqlite3"), `{"operational_release_id":"`+ledgerWriterRelease+`","exact_image_digest":"`+statusImage+`","mode":"paper"}`)
	value := statusOf(t, lazy)
	if value.DataSources.RuntimeDB != "unavailable" || value.DataSources.OperationLog != "unavailable" || valueOrEmpty(value.Clock.CurrentTradingDate) != "2026-09-15" || valueOrEmpty(value.Clock.Session) != "night" {
		t.Fatalf("closed store %+v %+v", value.DataSources, value.Clock)
	}
	if value.Identity.PaperRelease.Status != "bound" || value.Ledger.Status != "unavailable" || valueOrEmpty(value.Ledger.Reason) != "runtime_db_unavailable" || value.Integrity.Chain != "unavailable" || value.DataStatus != APIDataPartial {
		t.Fatalf("closed store identity %+v ledger %+v integrity %+v", value.Identity, value.Ledger, value.Integrity)
	}
}

// TestStatusDuringBuilds: status never starts or waits on a cold build, and
// while an append is in flight it reports the current generation unverified
// after its acquisition timeout.
func TestStatusDuringBuilds(t *testing.T) {
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	reader := f.reader(septemberAt(14, 9, 0), ModePaper)
	entered, proceed := make(chan struct{}), make(chan struct{})
	var once atomic.Bool
	reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
		if kind == "runtime" && once.CompareAndSwap(false, true) {
			close(entered)
			<-proceed
		}
		return nil
	}
	done := make(chan error, 1)
	go func() {
		_, err := reader.HistoricalTrades(context.Background(), warmRequest)
		done <- err
	}()
	<-entered
	started := time.Now()
	value := statusOf(t, reader)
	if time.Since(started) > statusAcquireTimeout || value.Cache.State != "building" || value.Ledger.Status != "unavailable" || valueOrEmpty(value.Ledger.Reason) != "runtime_generation_unavailable" {
		t.Fatalf("during a cold build (%s): cache %+v ledger %+v", time.Since(started), value.Cache, value.Ledger)
	}
	close(proceed)
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	// An append blocked in flight: status waits its timeout, then reports
	// the current generation as unverified.
	f.w.snapshot("2026-09-14", septemberAt(14, 9, 0), 0)
	f.w.write(f.runtimePath, f.operationLog)
	f.w.flushed()
	appended, release := make(chan struct{}), make(chan struct{})
	var appendOnce atomic.Bool
	reader.cache.hooks.chunk = func(_ context.Context, kind string) error {
		if kind == "runtime" && appendOnce.CompareAndSwap(false, true) {
			close(appended)
			<-release
		}
		return nil
	}
	go func() {
		_, err := reader.HistoricalTrades(context.Background(), warmRequest)
		done <- err
	}()
	<-appended
	stale := statusOf(t, reader)
	close(release)
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	if stale.Ledger.Status != "unverified" || !contains(stale.Ledger.IntegrityReasons, "evidence_stale") || stale.DataStatus != APIDataPartial || stale.Ledger.Revision == nil || *stale.Ledger.Revision != 1 {
		t.Fatalf("during an append: %+v", stale.Ledger)
	}
	fresh := statusOf(t, reader)
	if fresh.Ledger.Status != "verified" || *fresh.Ledger.Revision != 2 {
		t.Fatalf("after the append: %+v", fresh.Ledger)
	}
}
