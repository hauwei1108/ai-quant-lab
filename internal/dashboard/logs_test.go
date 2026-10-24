package dashboard

import (
	"context"
	"database/sql"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math/rand/v2"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

// TestLogDetailsAllowlist runs the shared case table: the uploader's
// sanitize_details without rationale, then redaction and forbidden keys.
func TestLogDetailsAllowlist(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("testdata", "log-allowlist-cases.json"))
	if err != nil {
		t.Fatal(err)
	}
	var table struct {
		Cases []struct {
			Name     string          `json:"name"`
			Details  json.RawMessage `json:"details"`
			Want     map[string]any  `json:"want"`
			Dropped  int             `json:"dropped"`
			Redacted bool            `json:"redacted"`
		} `json:"cases"`
	}
	if err = json.Unmarshal(raw, &table); err != nil || len(table.Cases) == 0 {
		t.Fatalf("case table: %v", err)
	}
	for _, test := range table.Cases {
		value, err := decodeLogDetails(string(test.Details))
		if err != nil {
			t.Fatalf("%s: %v", test.Name, err)
		}
		safe, dropped, redacted := allowlistDetails(value.(map[string]any))
		var got map[string]any
		if err = json.Unmarshal(encodeJSONWithoutHTML(safe), &got); err != nil {
			t.Fatal(err)
		}
		if !reflect.DeepEqual(got, test.Want) || dropped != test.Dropped || redacted != test.Redacted {
			t.Fatalf("%s: got %v dropped %d redacted %v, want %v %d %v", test.Name, got, dropped, redacted, test.Want, test.Dropped, test.Redacted)
		}
	}
	for _, input := range []string{`{"a":1} {"b":2}`, `{"a":`, `[1,2]`} {
		value, err := decodeLogDetails(input)
		if _, isObject := value.(map[string]any); err == nil && isObject {
			t.Fatalf("%q decoded as an object", input)
		}
	}
}

// logsFixture is an Operation Log written through the production recorder,
// plus raw rows the recorder would refuse.
func logsFixture(t *testing.T) (*Reader, string) {
	t.Helper()
	f := newLedgerFixture(t)
	f.w.initial("2026-09-14", septemberAt(14, 8, 40))
	for index := 0; index < 250; index++ {
		at := septemberAt(14, 9, 0).Add(time.Duration(index) * time.Second)
		f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-14", CycleID: "agent-paper-20260914", Component: "runtime", Stage: "paper-portfolio.poll-risk", Status: "succeeded", OccurredAt: at, Details: map[string]any{"exit_code": 0, "rationale": "free text", "error": "provider text"}})
	}
	f.w.operationEvent(operationlog.Event{Mode: "paper", TradingDate: "2026-09-15", CycleID: "paper-day-20260915", Component: "runtime", Stage: "paper-day.session", Status: "started", OccurredAt: septemberAt(15, 8, 50)})
	f.w.operationEvent(operationlog.Event{Mode: "live", TradingDate: "2026-09-15", CycleID: "live-cycle", Component: "runtime", Stage: "live.tick", Status: "started", OccurredAt: septemberAt(15, 8, 51)})
	reader := f.reader(septemberAt(15, 9, 0), ModePaper)
	return reader, f.operationLog
}

func execLogRows(t *testing.T, path string, statements ...string) {
	t.Helper()
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, statement := range statements {
		if _, err = db.Exec(statement); err != nil {
			t.Fatalf("%s: %v", statement, err)
		}
	}
}

func logsOf(t *testing.T, reader *Reader, request LogsRequest) LogsResponse {
	t.Helper()
	value, err := reader.Logs(context.Background(), request)
	if err != nil {
		t.Fatal(err)
	}
	if value.Completeness != "unknown" || !contains(value.UnknownFields, "logs.completeness") {
		t.Fatalf("logs completeness %+v", value)
	}
	// The writer may drop rows, so a read page is never complete or empty.
	if value.Source.Status == "available" && value.DataStatus != APIDataPartial {
		t.Fatalf("a read page is %s, not partial", value.DataStatus)
	}
	return value
}

// TestLogsPaging: newest first, keyset pages without overlap, the mode only,
// allowlisted details, and the trading date filter.
func TestLogsPaging(t *testing.T) {
	reader, _ := logsFixture(t)
	first := logsOf(t, reader, LogsRequest{Limit: 100})
	if len(first.Rows) != 100 || first.NextBeforeSequence == nil || first.ScanTruncated || first.DataStatus != APIDataPartial || first.Source.Status != "available" || first.Source.TailSequence == nil {
		t.Fatalf("first page %+v", first)
	}
	if valueOrEmpty(first.Rows[0].Stage) != paperDaySessionStage || first.Rows[0].DateBasis != "civil" {
		t.Fatalf("the newest paper row comes first: %+v", first.Rows[0])
	}
	seen := map[int64]bool{}
	pages := []LogsResponse{first}
	next := first.NextBeforeSequence
	for next != nil {
		page := logsOf(t, reader, LogsRequest{Limit: 100, BeforeSequence: *next})
		pages = append(pages, page)
		next = page.NextBeforeSequence
		if len(pages) > 10 {
			t.Fatal("paging never ended")
		}
	}
	total := 0
	for _, page := range pages {
		for index, row := range page.Rows {
			if seen[row.Sequence] || index > 0 && row.Sequence >= page.Rows[index-1].Sequence || valueOrEmpty(row.Mode) != "paper" {
				t.Fatalf("row %d repeated, out of order or of another mode", row.Sequence)
			}
			seen[row.Sequence] = true
			total++
		}
	}
	if total != 251 {
		t.Fatalf("listed %d rows", total)
	}
	row := first.Rows[1]
	if row.DetailsStatus != "allowlisted" || !reflect.DeepEqual(row.Details, map[string]any{"exit_code": int64(0)}) || row.DetailsDroppedKeys != 2 || row.DateBasis != "cycle" || row.RowStatus != "valid" || len(row.InvalidFields) != 0 {
		t.Fatalf("details %+v", row)
	}
	encoded := string(encodeJSONWithoutHTML(first))
	if strings.Contains(encoded, "free text") || strings.Contains(encoded, "provider text") {
		t.Fatal("a details value outside the allowlist was sent")
	}
	dated := logsOf(t, reader, LogsRequest{Limit: 500, TradingDate: "2026-09-15"})
	if len(dated.Rows) != 1 || valueOrEmpty(dated.Rows[0].TradingDate) != "2026-09-15" || dated.NextBeforeSequence != nil {
		t.Fatalf("dated page %+v", dated.Rows)
	}
	empty := logsOf(t, reader, LogsRequest{Limit: 10, TradingDate: "2026-09-30"})
	if len(empty.Rows) != 0 || empty.DataStatus != APIDataPartial || empty.Rows == nil {
		t.Fatalf("empty page %+v", empty)
	}
}

// TestLogsInvalidRowsAndLimits: failing columns are null and listed, the
// details cap omits large values unread, replay rows are counted, and a page
// that runs out of its scan window says so.
func TestLogsInvalidRowsAndLimits(t *testing.T) {
	reader, path := logsFixture(t)
	big := strings.Repeat("x", logDetailsLimit)
	execLogRows(t, path,
		`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES('BAD ID','paper','2026-13-01','Bad Cycle','runtime','Stage!','failed','Bad Code','yesterday',-5,0,'{"state":"filled"')`,
		`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('row-big','paper','2026-09-15','agent-paper-20260915','runtime','paper-portfolio.tick','succeeded','2026-09-15T09:00:00+08:00','abc',0,'{"state":"`+big+`"}')`,
		`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('row-list','paper','2026-09-15','agent-paper-20260915','runtime','paper-portfolio.tick','succeeded','2026-09-15T09:00:01+08:00',3,0,'[1,2]')`,
		`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('row-replay','paper','2026-09-15','agent-paper-20260915','runtime','paper-portfolio.tick','succeeded','2026-09-15T09:00:02+08:00',3,1,'{}')`,
	)
	value := logsOf(t, reader, LogsRequest{Limit: 5})
	if value.ModeMismatchRows == nil || *value.ModeMismatchRows != 1 || !contains(value.UnknownFields, "logs.operation_log_mode_mismatch") || value.DataStatus != APIDataPartial || !contains(value.UnknownFields, "logs.invalid_rows") {
		t.Fatalf("logs %+v", value)
	}
	rows := map[string]LogRow{}
	for _, row := range value.Rows {
		if row.EventID != nil {
			rows[*row.EventID] = row
		} else {
			rows["invalid"] = row
		}
	}
	invalid := rows["invalid"]
	wantInvalid := []string{"event_id", "trading_date", "cycle_id", "stage", "error_code", "occurred_at", "duration_ms"}
	if invalid.RowStatus != "invalid" || !reflect.DeepEqual(invalid.InvalidFields, wantInvalid) || invalid.CycleID != nil || invalid.Stage != nil || invalid.OccurredAt != nil || invalid.DurationMS != nil || invalid.DetailsStatus != "invalid_json" || valueOrEmpty(invalid.Status) != "failed" {
		t.Fatalf("invalid row %+v", invalid)
	}
	if large := rows["row-big"]; large.DetailsStatus != "omitted_size" || large.Details != nil || large.DetailsBytes <= logDetailsLimit || !reflect.DeepEqual(large.InvalidFields, []string{"duration_ms"}) {
		t.Fatalf("large row %+v", large)
	}
	if list := rows["row-list"]; list.DetailsStatus != "not_object" || list.Details != nil || list.RowStatus != "valid" {
		t.Fatalf("list row %+v", list)
	}
	if _, listed := rows["row-replay"]; listed {
		t.Fatal("a replay row was listed")
	}
	// Rows far apart: the 50k-sequence window runs out before the page fills.
	_, sparsePath := logsFixture(t)
	execLogRows(t, sparsePath, fmt.Sprintf(`INSERT INTO operation_log_events(event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES(%d,'row-far','paper','2026-09-16','agent-paper-20260916','runtime','paper-portfolio.tick','started','2026-09-16T09:00:00+08:00',0,0,'{}')`, 200000))
	sparse, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: reader.runtimeDBPath, OperationLogDBPath: sparsePath, RepositoryRoot: reader.repositoryRoot, Now: reader.now})
	if err != nil {
		t.Fatal(err)
	}
	defer sparse.Close()
	truncated := logsOf(t, sparse, LogsRequest{Limit: 10})
	if len(truncated.Rows) != 1 || !truncated.ScanTruncated || truncated.DataStatus != APIDataPartial || truncated.NextBeforeSequence == nil || *truncated.NextBeforeSequence != 200001-logScanWindow {
		t.Fatalf("truncated %+v", truncated)
	}
	// Each page scans one window: empty truncated pages lead down to the rows.
	rest := truncated
	for hops := 0; len(rest.Rows) <= 1; hops++ {
		if hops > 4 || rest.NextBeforeSequence == nil || !rest.ScanTruncated {
			t.Fatalf("continued page %+v", rest)
		}
		rest = logsOf(t, sparse, LogsRequest{Limit: 10, BeforeSequence: *rest.NextBeforeSequence})
	}
	if len(rest.Rows) != 10 || rest.ScanTruncated || rest.NextBeforeSequence == nil {
		t.Fatalf("continued page %+v", rest)
	}
}

// TestLogsRejectAWSIdentifiers: a column or details token that names an AWS
// resource (an arn: prefix) or carries an AWS account id (twelve consecutive
// digits) is null and listed invalid, or dropped from the details, whatever
// pattern it otherwise matches.
func TestLogsRejectAWSIdentifiers(t *testing.T) {
	reader, path := logsFixture(t)
	execLogRows(t, path,
		`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,replay,details_json) VALUES('arn:aws:sns:ap-northeast-1:123456789012:x','paper','2026-09-15','agent-123456789012','arn:aws:iam::000000000000:role','stage-123456789012','failed','arn:aws:states','2026-09-15T09:00:00+08:00',3,0,'{"model":"arn:aws:bedrock:ap-northeast-1:111111111111:foundation-model","reason":"account-222222222222","client_order_id":"agent-paper-20260915-entry","contract":"333333333333","state":"filled"}')`,
	)
	value := logsOf(t, reader, LogsRequest{Limit: 1})
	row := value.Rows[0]
	wantInvalid := []string{"event_id", "cycle_id", "component", "stage", "error_code"}
	if row.RowStatus != "invalid" || !reflect.DeepEqual(row.InvalidFields, wantInvalid) || row.EventID != nil || row.CycleID != nil || row.Component != nil || row.Stage != nil || row.ErrorCode != nil {
		t.Fatalf("AWS identifiers were sent in the columns: event=%s cycle=%s component=%s stage=%s error=%s invalid=%v", valueOrEmpty(row.EventID), valueOrEmpty(row.CycleID), valueOrEmpty(row.Component), valueOrEmpty(row.Stage), valueOrEmpty(row.ErrorCode), row.InvalidFields)
	}
	if !reflect.DeepEqual(row.Details, map[string]any{"client_order_id": "agent-paper-20260915-entry", "state": "filled"}) || row.DetailsDroppedKeys != 3 {
		t.Fatalf("AWS identifiers were sent in the details: %+v dropped %d", row.Details, row.DetailsDroppedKeys)
	}
	encoded := string(encodeJSONWithoutHTML(value))
	for _, leaked := range []string{"arn:", "123456789012", "000000000000", "111111111111", "222222222222", "333333333333"} {
		if strings.Contains(encoded, leaked) {
			t.Fatalf("%s reached the logs: %s", leaked, encoded)
		}
	}
}

// TestLogsAcceptRandomEventIDs: an Operation Log event id is 16 random bytes
// in hex (operationlog.newID), or the night diagnostic's batch id; like a
// SHA-256 digest it names no account, so a run of twelve digits inside one is
// valid. Any other id still passes the identifier check with its AWS guard.
func TestLogsAcceptRandomEventIDs(t *testing.T) {
	digits := "aaaa" + "123456789012" + strings.Repeat("b", 16)
	ids := []struct {
		id    string
		valid bool
	}{
		{digits, true},
		{"agent-paper-stage-" + digits, true},
		{digits[1:], false},   // 31 hex
		{"a" + digits, false}, // 33 hex
		{strings.ToUpper(digits), false},
		{"x" + digits[1:], false},
		{"agent-paper-stage-" + digits[1:], false},
	}
	reader, path := logsFixture(t)
	statements := make([]string, 0, len(ids))
	for _, value := range ids {
		statements = append(statements, fmt.Sprintf(`INSERT INTO operation_log_events(event_id,mode,trading_date,cycle_id,component,stage,status,occurred_at,duration_ms,replay,details_json) VALUES('%s','paper','2026-09-15','agent-paper-20260915','runtime','paper-portfolio.tick','succeeded','2026-09-15T09:00:00+08:00',1,0,'{}')`, value.id))
	}
	execLogRows(t, path, statements...)
	rows := logsOf(t, reader, LogsRequest{Limit: len(ids)}).Rows
	if len(rows) != len(ids) {
		t.Fatalf("%d rows, want %d", len(rows), len(ids))
	}
	// Rows are newest first.
	for index, row := range rows {
		value := ids[len(ids)-1-index]
		if value.valid != (row.EventID != nil && *row.EventID == value.id) || value.valid == contains(row.InvalidFields, "event_id") {
			t.Fatalf("%s: valid %v, event_id %s, invalid %v", value.id, value.valid, valueOrEmpty(row.EventID), row.InvalidFields)
		}
	}
	rng := rand.New(rand.NewPCG(128, 3))
	guarded := 0
	for range 10_000 {
		raw := make([]byte, 16)
		binary.BigEndian.PutUint64(raw, rng.Uint64())
		binary.BigEndian.PutUint64(raw[8:], rng.Uint64())
		id := hex.EncodeToString(raw)
		if !logEventID(id) {
			t.Fatalf("a random event id %s is invalid", id)
		}
		if namesAWSResource(id) {
			guarded++
		}
	}
	if guarded == 0 {
		t.Fatal("no random id held twelve digits: the test no longer covers the guard")
	}
}

// TestLogsWithoutOperationLog: an unconfigured or missing log is never an
// empty one.
func TestLogsWithoutOperationLog(t *testing.T) {
	reader, _ := logsFixture(t)
	unconfigured, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: reader.runtimeDBPath, RepositoryRoot: reader.repositoryRoot, Now: reader.now})
	if err != nil {
		t.Fatal(err)
	}
	defer unconfigured.Close()
	if value := logsOf(t, unconfigured, LogsRequest{}); value.Source.Status != "not_configured" || value.DataStatus != APIDataUnavailable {
		t.Fatalf("unconfigured %+v", value)
	}
	missing, err := Open(context.Background(), Config{Mode: ModePaper, RuntimeDBPath: reader.runtimeDBPath, OperationLogDBPath: filepath.Join(t.TempDir(), "absent.sqlite3"), RepositoryRoot: reader.repositoryRoot, Now: reader.now})
	if err != nil {
		t.Fatal(err)
	}
	defer missing.Close()
	if value := logsOf(t, missing, LogsRequest{}); value.Source.Status != "unavailable" || value.DataStatus != APIDataUnavailable {
		t.Fatalf("missing %+v", value)
	}
}

// TestLogsQueryPlan: a page never scans the table or sorts in a temporary
// B-tree.
func TestLogsQueryPlan(t *testing.T) {
	reader, _ := logsFixture(t)
	db, _, err := reader.opLog.handle(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	for _, request := range []LogsRequest{{Limit: 100}, {Limit: 100, TradingDate: "2026-09-14"}} {
		plan, err := logQueryPlan(context.Background(), db, ModePaper, request)
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(plan, "TEMP B-TREE") || strings.Contains(plan, "SCAN operation_log_events") && !strings.Contains(plan, "USING") {
			t.Fatalf("plan for %+v:\n%s", request, plan)
		}
		if !strings.Contains(plan, "SEARCH") {
			t.Fatalf("plan for %+v does not search:\n%s", request, plan)
		}
	}
}
