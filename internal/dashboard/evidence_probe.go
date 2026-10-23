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
	// tailRow fingerprints the tail row as the build read it (see
	// runtimeRowFingerprint and operationRowFingerprint), so the next probe
	// sees a tail row replaced in place (INSERT OR REPLACE fires no delete
	// trigger). rows counts every row of the table up to the tail; each
	// revalidation tick compares it with the store (checkRowCounts), which
	// finds a row inserted into a sequence gap or moved by INSERT OR REPLACE.
	tailRow [8]byte
	rows    int64
}

// sourceProbe is one request's view of a table, read in one transaction.
type sourceProbe struct {
	identity fileIdentity
	tail     evidenceTail
	// rows counts every row of the table; it is read only by a probe without
	// a cached tail, whose build is a cold one.
	rows int64
	// cachedKey and cachedRow are the key column and the fingerprint of the
	// row at the cached generation's tail sequence, and rowsAbove counts the
	// rows after it: the rows an append build must read.
	cachedKey     string
	cachedRow     [8]byte
	cachedFound   bool
	rowsAbove     int64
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
// shrunk or different file, or a schema or trigger change rebuilds. So does
// the first row of an empty generation: without a cached tail the probe
// counted the whole table (rows) and no rows after a tail (rowsAbove), and
// only a cold build is checked against that count.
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
	case base.tail.exists && (!probe.cachedFound || probe.cachedKey != base.tail.key || probe.cachedRow != base.tailRow):
		return coldBuild, "cached tail row changed"
	case base.tail.exists && (!probe.tail.exists || probe.tail.seq < base.tail.seq):
		return coldBuild, "tail sequence went down"
	case !base.tail.exists && probe.tail.exists:
		return coldBuild, "first rows after an empty generation"
	case probe.tail == base.tail:
		return reuseGeneration, ""
	default:
		return appendRows, ""
	}
}

// rowFingerprint reads the row at a sequence and returns its key column and
// fingerprint; found is false for a missing row and for one the full read
// could not scan (which the caller then treats as changed).
type rowFingerprint func(ctx context.Context, db queryer, sequence int64) (key string, fingerprint [8]byte, found bool, err error)

// probeSource reads the table's tail, the key, fingerprint and the rows after
// the cached tail (a rowid range over the rows appended since), or without a
// cached tail the table's row count, the schema cookie and the append-only
// triggers. The whole-table count is not read on every request: it scans the
// smallest index (about 55 MB of pages at the go180 fixture, 250k Runtime and
// 694k Operation Log rows), which took a warm history request that projects
// almost nothing from 2 ms to 73 ms in the 256 MiB container cgroup and kept
// the cgroup at its limit with page cache. checkRowCounts reads it once per
// revalidation tick instead.
func probeSource(ctx context.Context, db queryer, table evidenceTable, cached evidenceTail, fingerprint rowFingerprint) (sourceProbe, error) {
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
		if probe.cachedKey, probe.cachedRow, probe.cachedFound, err = fingerprint(ctx, db, cached.seq); err != nil {
			return sourceProbe{}, err
		}
		if probe.rowsAbove, err = countRowsAbove(ctx, db, table.name, cached.seq); err != nil {
			return sourceProbe{}, err
		}
	} else if err = db.QueryRowContext(ctx, `SELECT COUNT(*) FROM `+table.name).Scan(&probe.rows); err != nil {
		return sourceProbe{}, err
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

// countRowsAbove counts the rows after a sequence (a rowid range).
func countRowsAbove(ctx context.Context, db queryer, table string, sequence int64) (int64, error) {
	var rows int64
	err := db.QueryRowContext(ctx, `SELECT COUNT(*) FROM `+table+` WHERE event_sequence>?`, sequence).Scan(&rows)
	return rows, err
}

// countRowsUpTo counts the rows up to a sequence in one read transaction as
// the whole-table count (the smallest index) less the rows after it, so it
// costs one index scan plus the appended rows instead of a table scan.
func countRowsUpTo(ctx context.Context, db *sql.DB, table string, sequence int64) (int64, error) {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()
	var total int64
	if err = tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM `+table).Scan(&total); err != nil {
		return 0, err
	}
	above, err := countRowsAbove(ctx, tx, table, sequence)
	if err != nil {
		return 0, err
	}
	return total - above, nil
}

// runtimeRowFingerprint is a Runtime row's event_hash and the prefix of its
// own digest, exactly as the build's index entry for the row: the digest
// covers every column the projections read except event_hash, which is
// compared as the key.
func runtimeRowFingerprint(ctx context.Context, db queryer, sequence int64) (string, [8]byte, bool, error) {
	rows, err := db.QueryContext(ctx, `SELECT `+runtimeEventColumns+` FROM runtime_events WHERE event_sequence=?`, sequence)
	if err != nil {
		return "", [8]byte{}, false, err
	}
	defer rows.Close()
	if !rows.Next() {
		return "", [8]byte{}, false, rows.Err()
	}
	event, _, err := scanRuntimeEvent(rows)
	if err != nil {
		return "", [8]byte{}, false, nil
	}
	return event.eventHash, rowPrefix(newCanonicalDigester().sum(&event, event.previousEventHash)), true, rows.Err()
}

// otherModeFingerprint stands for an Operation Log row of another mode at the
// tail: the generation does not contain it, so only its mode matters.
var otherModeFingerprint = rowPrefix(sha256.Sum256([]byte("dashboard operation log row of another mode")))

// operationRowFingerprint is an Operation Log row's event_id and, for a row of
// mode, the prefix of its operationRowDigest (as the build folds it), or
// otherModeFingerprint.
func operationRowFingerprint(mode Mode) rowFingerprint {
	return func(ctx context.Context, db queryer, sequence int64) (string, [8]byte, bool, error) {
		var eventID string
		var rowMode sql.NullString
		err := db.QueryRowContext(ctx, `SELECT event_id,mode FROM operation_log_events WHERE event_sequence=?`, sequence).Scan(&eventID, &rowMode)
		switch {
		case errors.Is(err, sql.ErrNoRows):
			return "", [8]byte{}, false, nil
		case err != nil:
			return "", [8]byte{}, false, err
		case !rowMode.Valid || rowMode.String != string(mode):
			return eventID, otherModeFingerprint, true, nil
		}
		rows, err := db.QueryContext(ctx, `SELECT `+operationEventColumns+` FROM operation_log_events WHERE event_sequence=?`, sequence)
		if err != nil {
			return "", [8]byte{}, false, err
		}
		defer rows.Close()
		if !rows.Next() {
			return "", [8]byte{}, false, rows.Err()
		}
		row, err := scanOperationRow(rows)
		if err != nil {
			return "", [8]byte{}, false, nil
		}
		return eventID, rowPrefix(operationRowDigest(row)), true, rows.Err()
	}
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
	source, err := probeSource(ctx, tx, runtimeEventsTable, cached, runtimeRowFingerprint)
	if err != nil {
		return runtimeProbe{}, err
	}
	mutable, err := readMutableEvidence(ctx, tx, tradingDate)
	if err != nil {
		return runtimeProbe{}, err
	}
	return runtimeProbe{sourceProbe: source, mutable: mutable}, nil
}

func probeOperations(ctx context.Context, db *sql.DB, cached evidenceTail, mode Mode) (sourceProbe, error) {
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return sourceProbe{}, err
	}
	defer tx.Rollback()
	return probeSource(ctx, tx, operationEventsTable, cached, operationRowFingerprint(mode))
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
