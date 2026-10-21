package dashboard

import (
	"context"
	"database/sql"
	"strconv"
	"strings"
	"time"
)

// /api/logs pages the Operation Log rows of the Reader's mode, newest first,
// in one read transaction on the long-lived Operation Log handle. It does not
// read the cached generation, so it answers while the cache warms up.
//
//   - A page reads only a sequence window below before_sequence (at most
//     logScanWindow sequences), so it never scans the table: when the window
//     ends before the page is full and older rows exist, scan_truncated is set
//     and next_before_sequence continues below the window.
//   - details_json longer than logDetailsLimit bytes is not read
//     (omitted_size); the rest passes the allowlist (log_allowlist.go).
//   - Every column is checked; a value that fails is null and named in
//     invalid_fields.
//   - Rows of the mode marked replay are not listed; how many the window
//     holds is mode_mismatch_rows.
//   - completeness is always unknown: the writer drops rows when its queue
//     is full (internal/operationlog).

const (
	defaultLogRows  = 100
	maxLogRows      = 500
	logScanWindow   = 50000
	logDetailsLimit = 16384
	// logMismatchLimit bounds the replay-row count.
	logMismatchLimit = 10000
)

// logPageQuery selects a page's columns; octet_length reads the details'
// size without loading an oversized value.
var logPageQuery = `SELECT event_sequence,event_id,mode,trading_date,cycle_id,component,stage,status,error_code,occurred_at,duration_ms,` +
	`CASE WHEN octet_length(details_json)<=` + strconv.Itoa(logDetailsLimit) + ` THEN details_json END,octet_length(details_json) FROM operation_log_events`

// Logs reads one page of Operation Log rows.
func (r *Reader) Logs(ctx context.Context, request LogsRequest) (LogsResponse, error) {
	if ctx == nil {
		return LogsResponse{}, ErrInvalidConfig
	}
	if request.Limit == 0 {
		request.Limit = defaultLogRows
	}
	if request.Limit < 1 || request.Limit > maxLogRows || request.BeforeSequence < 0 || request.TradingDate != "" && !validDate(request.TradingDate) {
		return LogsResponse{}, ErrInvalidHistoryRequest
	}
	now := r.now()
	response := LogsResponse{Source: LogsSource{Status: "not_configured"}, Completeness: "unknown", Rows: []LogRow{}}
	meta := APIMeta{SchemaVersion: SchemaVersion, Mode: r.mode, GeneratedAt: now.In(taipei), DataStatus: APIDataUnavailable, UnknownFields: []string{"logs.completeness"}, Integrity: IntegrityView{Chain: "unavailable", Ledger: "unavailable"}}
	if r.opLog == nil {
		meta.UnknownFields = append(meta.UnknownFields, "logs.operation_log_not_configured")
		response.APIMeta = meta
		return response, nil
	}
	db, _, err := r.opLog.handle(ctx)
	if err != nil {
		if ctx.Err() != nil {
			return LogsResponse{}, ctx.Err()
		}
		response.Source.Status = "unavailable"
		meta.UnknownFields = append(meta.UnknownFields, "logs.operation_log_unavailable")
		response.APIMeta = meta
		return response, nil
	}
	page, err := readLogPage(ctx, db, r.mode, request)
	if err != nil {
		if ctx.Err() != nil {
			return LogsResponse{}, ctx.Err()
		}
		response.Source.Status = "unavailable"
		meta.UnknownFields = append(meta.UnknownFields, "logs.operation_log_unavailable")
		response.APIMeta = meta
		return response, nil
	}
	response.Source = LogsSource{Status: "available", TailSequence: page.tail}
	response.Rows, response.NextBeforeSequence, response.ScanTruncated = page.rows, page.next, page.truncated
	response.ModeMismatchRows = intPtr(page.mismatch)
	meta.DataStatus = APIDataComplete
	switch {
	case page.truncated:
		meta.DataStatus = APIDataPartial
		meta.UnknownFields = append(meta.UnknownFields, "logs.scan_truncated")
	case len(page.rows) == 0:
		meta.DataStatus = APIDataEmpty
	}
	if page.mismatch > 0 {
		meta.UnknownFields = append(meta.UnknownFields, "logs.operation_log_mode_mismatch")
	}
	for _, row := range page.rows {
		if row.RowStatus != "valid" {
			meta.UnknownFields = appendUnique(meta.UnknownFields, "logs.invalid_rows")
			if meta.DataStatus == APIDataComplete {
				meta.DataStatus = APIDataPartial
			}
		}
		if row.OccurredAt != nil && (meta.EvidenceAsOf == nil || row.OccurredAt.After(*meta.EvidenceAsOf)) {
			meta.EvidenceAsOf = timePtr(*row.OccurredAt)
		}
	}
	response.APIMeta = meta
	return response, nil
}

type logPage struct {
	tail      *int64
	rows      []LogRow
	next      *int64
	truncated bool
	mismatch  int
}

// readLogPage reads a page in one read transaction.
func readLogPage(ctx context.Context, db *sql.DB, mode Mode, request LogsRequest) (logPage, error) {
	tx, err := db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return logPage{}, err
	}
	defer tx.Rollback()
	page := logPage{rows: []LogRow{}}
	var tail, first sql.NullInt64
	if err = tx.QueryRowContext(ctx, `SELECT MAX(event_sequence),MIN(event_sequence) FROM operation_log_events`).Scan(&tail, &first); err != nil {
		return logPage{}, err
	}
	if !tail.Valid {
		return page, tx.Commit()
	}
	page.tail = int64Ptr(tail.Int64)
	before := tail.Int64 + 1
	if request.BeforeSequence > 0 && request.BeforeSequence < before {
		before = request.BeforeSequence
	}
	lower := before - logScanWindow
	if lower < 1 {
		lower = 1
	}
	// The unary + keeps the planner on the rowid range: the mode alone must
	// not select idx_operation_log_day, whose order is by trading date.
	query := logPageQuery + ` WHERE +mode=? AND replay=0 AND event_sequence<? AND event_sequence>=? ORDER BY event_sequence DESC LIMIT ?`
	args := []any{string(mode), before, lower, request.Limit}
	if request.TradingDate != "" {
		query = logPageQuery + ` WHERE mode=? AND trading_date=? AND replay=0 AND event_sequence<? AND event_sequence>=? ORDER BY event_sequence DESC LIMIT ?`
		args = []any{string(mode), request.TradingDate, before, lower, request.Limit}
	}
	rows, err := tx.QueryContext(ctx, query, args...)
	if err != nil {
		return logPage{}, err
	}
	for rows.Next() {
		row, err := scanLogRow(rows)
		if err != nil {
			_ = rows.Close()
			return logPage{}, err
		}
		page.rows = append(page.rows, row)
	}
	if err = rows.Err(); err != nil {
		_ = rows.Close()
		return logPage{}, err
	}
	_ = rows.Close()
	if err = tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM (SELECT 1 FROM operation_log_events WHERE +mode=? AND replay=1 AND event_sequence<? AND event_sequence>=? LIMIT ?)`, string(mode), before, lower, logMismatchLimit).Scan(&page.mismatch); err != nil {
		return logPage{}, err
	}
	switch {
	case len(page.rows) == request.Limit:
		page.next = int64Ptr(page.rows[len(page.rows)-1].Sequence)
	case lower > first.Int64:
		page.truncated = true
		page.next = int64Ptr(lower)
	}
	return page, tx.Commit()
}

// scanLogRow reads and checks one row. Columns are scanned as raw values,
// since SQLite constrains only mode, status and replay.
func scanLogRow(rows *sql.Rows) (LogRow, error) {
	var sequence int64
	var eventID, mode, tradingDate, cycleID, component, stage, status, errorCode, occurred, duration, details, detailsBytes any
	if err := rows.Scan(&sequence, &eventID, &mode, &tradingDate, &cycleID, &component, &stage, &status, &errorCode, &occurred, &duration, &details, &detailsBytes); err != nil {
		return LogRow{}, err
	}
	row := LogRow{Sequence: sequence, InvalidFields: []string{}, RowStatus: "valid", DateBasis: "civil"}
	invalid := func(field string) { row.InvalidFields = append(row.InvalidFields, field) }
	text := func(value any) (string, bool) {
		switch typed := value.(type) {
		case string:
			return typed, true
		case []byte:
			return string(typed), true
		}
		return "", false
	}
	checked := func(field string, value any, accept func(string) bool) *string {
		if raw, ok := text(value); ok && accept(raw) {
			return &raw
		}
		invalid(field)
		return nil
	}
	row.EventID = checked("event_id", eventID, logTokenPattern.MatchString)
	row.Mode = checked("mode", mode, func(value string) bool { return value == "paper" || value == "live" || value == "replay" })
	row.TradingDate = checked("trading_date", tradingDate, validDate)
	row.CycleID = checked("cycle_id", cycleID, logTokenPattern.MatchString)
	row.Component = checked("component", component, logTokenPattern.MatchString)
	row.Stage = checked("stage", stage, logTokenPattern.MatchString)
	row.Status = checked("status", status, func(value string) bool {
		return value == "started" || value == "succeeded" || value == "failed" || value == "skipped"
	})
	if errorCode != nil {
		row.ErrorCode = checked("error_code", errorCode, logTokenPattern.MatchString)
	}
	if raw, ok := text(occurred); ok {
		if at, err := time.Parse(time.RFC3339Nano, raw); err == nil {
			row.OccurredAt = timePtr(at.In(taipei))
		}
	}
	if row.OccurredAt == nil {
		invalid("occurred_at")
	}
	switch typed := duration.(type) {
	case int64:
		if typed >= 0 {
			row.DurationMS = &typed
		}
	}
	if row.DurationMS == nil {
		invalid("duration_ms")
	}
	if row.CycleID != nil && row.TradingDate != nil && portfolioCycleDate(*row.CycleID) == *row.TradingDate {
		row.DateBasis = "cycle"
	}
	if length, ok := detailsBytes.(int64); ok {
		row.DetailsBytes = length
	}
	raw, present := text(details)
	switch {
	case details == nil && row.DetailsBytes > logDetailsLimit:
		row.DetailsStatus = "omitted_size"
	case !present:
		row.DetailsStatus = "invalid_json"
	default:
		value, err := decodeLogDetails(raw)
		switch object, isObject := value.(map[string]any); {
		case err != nil:
			row.DetailsStatus = "invalid_json"
		case value == nil || isObject && len(object) == 0:
			row.DetailsStatus = "none"
		case !isObject:
			row.DetailsStatus = "not_object"
		default:
			row.Details, row.DetailsDroppedKeys, row.DetailsRedacted = allowlistDetails(object)
			row.DetailsStatus = "allowlisted"
		}
	}
	if len(row.InvalidFields) > 0 {
		row.RowStatus = "invalid"
	}
	return row, nil
}

// logQueryPlan is the EXPLAIN QUERY PLAN of a page query (tests).
func logQueryPlan(ctx context.Context, db *sql.DB, mode Mode, request LogsRequest) (string, error) {
	query := logPageQuery + ` WHERE +mode=? AND replay=0 AND event_sequence<? AND event_sequence>=? ORDER BY event_sequence DESC LIMIT ?`
	args := []any{string(mode), int64(100), int64(1), request.Limit}
	if request.TradingDate != "" {
		query = logPageQuery + ` WHERE mode=? AND trading_date=? AND replay=0 AND event_sequence<? AND event_sequence>=? ORDER BY event_sequence DESC LIMIT ?`
		args = []any{string(mode), request.TradingDate, int64(100), int64(1), request.Limit}
	}
	rows, err := db.QueryContext(ctx, "EXPLAIN QUERY PLAN "+query, args...)
	if err != nil {
		return "", err
	}
	defer rows.Close()
	var plan strings.Builder
	for rows.Next() {
		var id, parent, unused int
		var detail string
		if err = rows.Scan(&id, &parent, &unused, &detail); err != nil {
			return "", err
		}
		plan.WriteString(strconv.Itoa(id) + " " + detail + "\n")
	}
	return plan.String(), rows.Err()
}
