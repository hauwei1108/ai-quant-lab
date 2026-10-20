package dashboard

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/binary"
	"errors"
	"fmt"
	"os"
	"regexp"
	"strings"
)

// fileIdentity is the file a handle opened: its device and inode (compared
// with os.SameFile) and its size when it was stat'ed.
type fileIdentity struct {
	info os.FileInfo
	size int64
}

func statIdentity(path string) (fileIdentity, error) {
	info, err := os.Stat(path)
	if err != nil {
		return fileIdentity{}, err
	}
	if !info.Mode().IsRegular() {
		return fileIdentity{}, ErrDatabaseUnavailable
	}
	return fileIdentity{info: info, size: info.Size()}, nil
}

func (a fileIdentity) same(b fileIdentity) bool {
	return a.info != nil && b.info != nil && os.SameFile(a.info, b.info)
}

// evidenceTable names an append-only Evidence table, the column that
// identifies a row's content at a sequence (event_hash for the hash-chained
// Runtime events, event_id for the Operation Log) and its append-only
// triggers.
type evidenceTable struct {
	name, keyColumn              string
	updateTrigger, deleteTrigger string
}

var (
	runtimeEventsTable   = evidenceTable{name: "runtime_events", keyColumn: "event_hash", updateTrigger: "runtime_events_no_update", deleteTrigger: "runtime_events_no_delete"}
	operationEventsTable = evidenceTable{name: "operation_log_events", keyColumn: "event_id", updateTrigger: "operation_log_events_no_update", deleteTrigger: "operation_log_events_no_delete"}
)

// evidenceTail is the highest-sequence row of a table and its key column.
type evidenceTail struct {
	exists bool
	seq    int64
	key    string
}

// generationKey is what a generation was built against. A probe that differs
// from it in anything but an advanced tail forces a cold build.
type generationKey struct {
	identity      fileIdentity
	schemaVersion int64
	triggers      string
	tail          evidenceTail
}

// sourceProbe is one request's view of a table, read in one transaction.
type sourceProbe struct {
	identity fileIdentity
	tail     evidenceTail
	// cachedKey is the key column at the cached generation's tail sequence.
	cachedKey     string
	cachedFound   bool
	schemaVersion int64
	// triggers is the normalized SQL of both append-only triggers; appendOnly
	// reports that both exist and only raise an abort.
	triggers   string
	appendOnly bool
}

type refreshDecision int

const (
	reuseGeneration refreshDecision = iota
	appendRows
	coldBuild
)

// decideRefresh compares a generation with a fresh probe. Only a tail that
// moved forward over the same row is an append; a lower or rewritten tail, a
// shrunk or different file, or a schema or trigger change rebuilds.
func decideRefresh(base *generationKey, probe sourceProbe) (refreshDecision, string) {
	if base == nil {
		return coldBuild, ""
	}
	switch {
	case !base.identity.same(probe.identity):
		return coldBuild, "file identity changed"
	case probe.identity.size < base.identity.size:
		return coldBuild, "file shrank"
	case probe.schemaVersion != base.schemaVersion:
		return coldBuild, "schema version changed"
	case probe.triggers != base.triggers:
		return coldBuild, "append-only triggers changed"
	case base.tail.exists && (!probe.cachedFound || probe.cachedKey != base.tail.key):
		return coldBuild, "cached tail row changed"
	case base.tail.exists && (!probe.tail.exists || probe.tail.seq < base.tail.seq):
		return coldBuild, "tail sequence went down"
	case probe.tail == base.tail:
		return reuseGeneration, ""
	default:
		return appendRows, ""
	}
}

// probeSource reads the table's tail, the key at the cached tail, the schema
// cookie and the append-only triggers.
func probeSource(ctx context.Context, db queryer, table evidenceTable, cached evidenceTail) (sourceProbe, error) {
	var probe sourceProbe
	err := db.QueryRowContext(ctx, `SELECT event_sequence,`+table.keyColumn+` FROM `+table.name+` ORDER BY event_sequence DESC LIMIT 1`).Scan(&probe.tail.seq, &probe.tail.key)
	switch {
	case err == nil:
		probe.tail.exists = true
	case errors.Is(err, sql.ErrNoRows):
	default:
		return sourceProbe{}, err
	}
	if cached.exists {
		err = db.QueryRowContext(ctx, `SELECT `+table.keyColumn+` FROM `+table.name+` WHERE event_sequence=?`, cached.seq).Scan(&probe.cachedKey)
		switch {
		case err == nil:
			probe.cachedFound = true
		case errors.Is(err, sql.ErrNoRows):
		default:
			return sourceProbe{}, err
		}
	}
	if err = db.QueryRowContext(ctx, `PRAGMA schema_version`).Scan(&probe.schemaVersion); err != nil {
		return sourceProbe{}, err
	}
	rows, err := db.QueryContext(ctx, `SELECT name,COALESCE(sql,'') FROM sqlite_master WHERE type='trigger' AND name IN (?,?) ORDER BY name`, table.updateTrigger, table.deleteTrigger)
	if err != nil {
		return sourceProbe{}, err
	}
	defer rows.Close()
	found := map[string]string{}
	for rows.Next() {
		var name, text string
		if err = rows.Scan(&name, &text); err != nil {
			return sourceProbe{}, err
		}
		found[name] = normalizeTriggerSQL(text)
	}
	if err = rows.Err(); err != nil {
		return sourceProbe{}, err
	}
	update, delete := found[table.updateTrigger], found[table.deleteTrigger]
	probe.triggers = update + "\n" + delete
	probe.appendOnly = appendOnlyTrigger(update, table.updateTrigger, "update", table.name) && appendOnlyTrigger(delete, table.deleteTrigger, "delete", table.name)
	return probe, nil
}

func normalizeTriggerSQL(text string) string {
	return strings.ToLower(strings.Join(strings.Fields(text), " "))
}

var appendOnlyTriggerPattern = regexp.MustCompile(`^create trigger (?:if not exists )?"?([a-z_]+)"? before (update|delete) on "?([a-z_]+)"? (?:for each row )?begin select raise ?\( ?abort ?, ?'[^']*' ?\) ?; ?end;?$`)

// appendOnlyTrigger accepts exactly "BEFORE <event> ON <table> BEGIN SELECT
// RAISE(ABORT, '…'); END" with no WHEN clause and no other statement, so a
// trigger that no longer refuses every update or delete is never trusted.
func appendOnlyTrigger(normalized, name, event, table string) bool {
	match := appendOnlyTriggerPattern.FindStringSubmatch(normalized)
	return match != nil && match[1] == name && match[2] == event && match[3] == table
}

// runtimeProbe is the Runtime probe plus the mutable tables, read in the same
// transaction so one request's tail, cycles, schedules and alerts belong to one
// snapshot.
type runtimeProbe struct {
	sourceProbe
	mutable mutableEvidence
}

func probeRuntime(ctx context.Context, db *sql.DB, cached evidenceTail, tradingDate string) (runtimeProbe, error) {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return runtimeProbe{}, err
	}
	defer tx.Rollback()
	source, err := probeSource(ctx, tx, runtimeEventsTable, cached)
	if err != nil {
		return runtimeProbe{}, err
	}
	mutable, err := readMutableEvidence(ctx, tx, tradingDate)
	if err != nil {
		return runtimeProbe{}, err
	}
	return runtimeProbe{sourceProbe: source, mutable: mutable}, nil
}

func probeOperations(ctx context.Context, db *sql.DB, cached evidenceTail) (sourceProbe, error) {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return sourceProbe{}, err
	}
	defer tx.Rollback()
	return probeSource(ctx, tx, operationEventsTable, cached)
}

// errStopRange ends a range read early from inside visit without an error.
var errStopRange = errors.New("dashboard evidence range read stopped")

// readRuntimeRange reads at most limit rows with after < event_sequence <=
// upTo, in sequence order, with the columns and scan rules of the full read.
// It returns the number of rows visited.
func readRuntimeRange(ctx context.Context, db queryer, after, upTo int64, limit int, visit func(*runtimeEvent) error) (int, error) {
	rows, err := db.QueryContext(ctx, `SELECT `+runtimeEventColumns+` FROM runtime_events WHERE event_sequence>? AND event_sequence<=? ORDER BY event_sequence LIMIT ?`, after, upTo, limit)
	if err != nil {
		return 0, fmt.Errorf("%w: runtime events", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	count := 0
	for rows.Next() {
		event, _, err := scanRuntimeEvent(rows)
		if err != nil {
			return count, fmt.Errorf("%w: runtime events", ErrDatabaseUnavailable)
		}
		count++
		if err = visit(&event); err != nil {
			return count, err
		}
	}
	if err = rows.Err(); err != nil {
		return count, fmt.Errorf("%w: runtime events", ErrDatabaseUnavailable)
	}
	return count, nil
}

// readOperationRange reads at most limit rows of mode with after <
// event_sequence <= upTo, in sequence order, with the columns of the full read.
// NOT INDEXED keeps it a rowid range: idx_operation_log_day would visit every
// row of the mode and sort them.
func readOperationRange(ctx context.Context, db queryer, mode Mode, after, upTo int64, limit int, visit func(operationRow) error) (int, error) {
	rows, err := db.QueryContext(ctx, `SELECT `+operationEventColumns+` FROM operation_log_events NOT INDEXED WHERE event_sequence>? AND event_sequence<=? AND mode=? ORDER BY event_sequence LIMIT ?`, after, upTo, string(mode), limit)
	if err != nil {
		return 0, fmt.Errorf("%w: operation log", ErrDatabaseUnavailable)
	}
	defer rows.Close()
	count := 0
	for rows.Next() {
		row, err := scanOperationRow(rows)
		if err != nil {
			return count, errOperationRowUnreadable
		}
		count++
		if err = visit(row); err != nil {
			return count, err
		}
	}
	if err = rows.Err(); err != nil {
		return count, fmt.Errorf("%w: operation log", ErrDatabaseUnavailable)
	}
	return count, nil
}

// errOperationRowUnreadable is a row the full read could not scan either; the
// full read then reports the whole log unavailable, so the cache does not
// keep the log and every request falls back to the full read.
var errOperationRowUnreadable = errors.New("dashboard operation log row unreadable")

// operationRowDigest fingerprints every column of an Operation Log row.
func operationRowDigest(row operationRow) [sha256.Size]byte {
	hash := sha256.New()
	var number [8]byte
	writeInt := func(value int64) {
		binary.BigEndian.PutUint64(number[:], uint64(value))
		hash.Write(number[:])
	}
	writeString := func(value string) {
		writeInt(int64(len(value)))
		hash.Write([]byte(value))
	}
	writeInt(row.sequence)
	writeString(row.eventID)
	writeString(row.cycleID)
	writeString(row.tradingDate)
	writeString(row.stage)
	writeString(row.status)
	writeString(row.errorCode)
	writeString(row.occurred)
	writeInt(row.duration)
	writeInt(int64(row.replay))
	writeString(row.details)
	var digest [sha256.Size]byte
	hash.Sum(digest[:0])
	return digest
}

// indexEntry is one row of a generation: its sequence and the first bytes of
// its content digest, so revalidation can detect an edited, removed or
// inserted row without keeping the row.
type indexEntry struct {
	seq int64
	row [8]byte
}
