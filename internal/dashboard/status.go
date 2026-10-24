package dashboard

import (
	"context"
	"database/sql"
	"errors"
	"sort"
	"strings"
	"time"
)

// /api/status is the Dashboard's own view of Paper: the exchange clock, the
// bound release and image, the ledger's trust state, the latest run of each
// Paper command, the latest alerts and the Evidence cache. It always
// answers, also while the Runtime store is closed (LazyReader), and it never
// starts a cold build: it waits at most statusAcquireTimeout for a fresh
// generation (an append is allowed), then reports the current one as
// unverified, or the ledger and commands as unavailable.
//
// Host state (timers, services, the recovery gate, the Host Broker,
// CloudWatch and Live stopped) and the running images are not visible from
// the Dashboard's mounts, so they are always unknown fields.

const statusAcquireTimeout = 2 * time.Second

// statusPermanentUnknowns are never observable by the Dashboard.
var statusPermanentUnknowns = []string{"status.host_state", "status.running_paper_image", "status.dashboard_image"}

// statusInputs is everything a status response is composed from.
type statusInputs struct {
	now        time.Time
	mode       Mode
	calendars  *calendarSet
	context    runtimeContextState
	runtime    *runtimeGeneration
	fresh      bool
	runtimeDB  string
	operations *operationGeneration
	opsFresh   bool
	// operationLog is available, unavailable or not_configured.
	operationLog string
	tables       statusTables
	cache        *evidenceCache
	// chainRecordedInvalid is the Runtime's standing record of a definitive
	// chain failure (runtimeRecordedInvalid).
	chainRecordedInvalid bool
}

// chainValid is the generation's own verification, overruled by the Runtime's
// record of a definitive chain failure.
func (in statusInputs) chainValid() bool {
	return in.runtime != nil && in.runtime.chain.valid && !in.chainRecordedInvalid
}

// statusTables are the mutable Runtime tables status reads: the bound
// release's row and the latest alerts.
type statusTables struct {
	read           bool
	releaseState   *string
	releaseUpdated *time.Time
	alerts         StatusAlerts
	missing        []string
}

// Status composes the status from fresh evidence where it can be had within
// the acquisition timeout.
func (r *Reader) Status(ctx context.Context) (StatusResponse, error) {
	if ctx == nil {
		return StatusResponse{}, ErrInvalidConfig
	}
	in := statusInputs{now: r.now(), mode: r.mode, calendars: &r.calendars, context: r.contextCache.read(r.runtimeDBPath), runtimeDB: "available", operationLog: "not_configured", cache: r.cache, chainRecordedInvalid: runtimeRecordedInvalid(r.runtimeDBPath)}
	day, _ := r.cycleDayAt(in.now)
	acquire, cancel := context.WithTimeout(ctx, statusAcquireTimeout)
	in.runtime, in.fresh = r.statusRuntime(acquire, day)
	in.operations, in.opsFresh, in.operationLog = r.statusOperations(acquire)
	cancel()
	if err := ctx.Err(); err != nil {
		return StatusResponse{}, err
	}
	tables, cancelTables := context.WithTimeout(ctx, statusAcquireTimeout)
	in.tables = readStatusTables(tables, r.db, in.context)
	cancelTables()
	if !in.tables.read {
		in.runtimeDB = "unavailable"
	}
	return composeStatus(in), ctx.Err()
}

// statusRuntime is a fresh Runtime generation, or the current one (not
// fresh) when none can be had in time; nil when no generation exists or the
// current one is known to differ from the store.
func (r *Reader) statusRuntime(ctx context.Context, day string) (*runtimeGeneration, bool) {
	if r.cache.runtime.current.Load() == nil {
		return nil, false
	}
	gen, _, done, err := r.cache.acquireRuntime(ctx, r, day, acquireForStatus)
	if err == nil {
		done()
		return gen, true
	}
	if errors.Is(err, errStatusRebuild) {
		return nil, false
	}
	return r.cache.runtime.current.Load(), false
}

// statusOperations is the Operation Log generation like statusRuntime, and
// the log's availability.
func (r *Reader) statusOperations(ctx context.Context) (*operationGeneration, bool, string) {
	if r.opLog == nil {
		return nil, false, "not_configured"
	}
	if r.cache.operations.current.Load() == nil {
		return nil, false, "unavailable"
	}
	gen, done, err := r.cache.acquireOperations(ctx, r, acquireForStatus)
	switch {
	case err == nil:
		done()
		return gen, true, "available"
	case errors.Is(err, errOperationLogUnavailable):
		return nil, false, "unavailable"
	case errors.Is(err, errStatusRebuild):
		return nil, false, "available"
	}
	return r.cache.operations.current.Load(), false, "available"
}

// readStatusTables reads the bound release's row and the latest alerts in one
// read transaction; a table or column that is missing is reported, never
// guessed.
func readStatusTables(ctx context.Context, db *sql.DB, bound runtimeContextState) statusTables {
	result := statusTables{alerts: StatusAlerts{Status: "unavailable", Resolution: "unknown", Latest: []StatusAlert{}}, missing: []string{}}
	if db == nil {
		return result
	}
	tx, err := db.BeginTx(ctx, &sql.TxOptions{ReadOnly: true})
	if err != nil {
		return result
	}
	defer tx.Rollback()
	tables := map[string]bool{}
	rows, err := tx.QueryContext(ctx, `SELECT name FROM sqlite_master WHERE type='table' AND name IN ('releases','alerts','alert_delivery_events')`)
	if err != nil {
		return result
	}
	for rows.Next() {
		var name string
		if rows.Scan(&name) == nil {
			tables[name] = true
		}
	}
	if rows.Close() != nil || rows.Err() != nil {
		return result
	}
	result.read = true
	for _, name := range []string{"releases", "alerts", "alert_delivery_events"} {
		if !tables[name] {
			result.missing = append(result.missing, name)
		}
	}
	if tables["releases"] && bound.bound {
		var state, updated sql.NullString
		err := tx.QueryRowContext(ctx, `SELECT state,updated_at FROM releases WHERE release_id=?`, bound.releaseID).Scan(&state, &updated)
		if err == nil {
			if state.Valid && logIdentifier(state.String) {
				result.releaseState = stringPtr(state.String)
			}
			if at, parseErr := time.Parse(time.RFC3339Nano, updated.String); updated.Valid && parseErr == nil {
				result.releaseUpdated = timePtr(at.In(taipei))
			}
		}
	}
	if tables["alerts"] {
		result.alerts = readStatusAlerts(ctx, tx, tables["alert_delivery_events"])
	}
	return result
}

func readStatusAlerts(ctx context.Context, tx *sql.Tx, deliveries bool) StatusAlerts {
	alerts := StatusAlerts{Status: "unavailable", Resolution: "unknown", Latest: []StatusAlert{}}
	columns := map[string]bool{}
	rows, err := tx.QueryContext(ctx, `SELECT name FROM pragma_table_info('alerts')`)
	if err != nil {
		return alerts
	}
	for rows.Next() {
		var name string
		if rows.Scan(&name) == nil {
			columns[name] = true
		}
	}
	if rows.Close() != nil || rows.Err() != nil {
		return alerts
	}
	for _, name := range []string{"alert_id", "severity", "code", "created_at"} {
		if !columns[name] {
			return alerts
		}
	}
	optional := func(name string) string {
		if columns[name] {
			return name
		}
		return "NULL"
	}
	var total int
	if tx.QueryRowContext(ctx, `SELECT COUNT(*) FROM alerts`).Scan(&total) != nil {
		return alerts
	}
	rows, err = tx.QueryContext(ctx, `SELECT alert_id,severity,code,created_at,`+optional("occurred_at")+`,`+optional("release_id")+`,`+optional("schedule_id")+`,`+optional("delivery_authorized")+` FROM alerts ORDER BY rowid DESC LIMIT 20`)
	if err != nil {
		return alerts
	}
	type alertRow struct {
		view       StatusAlert
		id         string
		authorized sql.NullInt64
	}
	latest := []alertRow{}
	for rows.Next() {
		var id, severity, code, created, occurred, release, schedule sql.NullString
		var authorized sql.NullInt64
		if rows.Scan(&id, &severity, &code, &created, &occurred, &release, &schedule, &authorized) != nil {
			_ = rows.Close()
			return alerts
		}
		row := alertRow{id: id.String, authorized: authorized, view: StatusAlert{DeliveryStatus: "unknown"}}
		// Identifiers take the colon-free release pattern and codes the log
		// token pattern; a value that names an AWS resource or account (an
		// arn: prefix or twelve consecutive digits, namesAWSResource) is null,
		// not sent. The Runtime writes ops-alert-<hex> ids, release ids and
		// schedule names.
		row.view.AlertID = checkedNull(id, releaseIdentifier)
		row.view.Severity = checkedNull(severity, func(value string) bool { return value == "warning" || value == "critical" || value == "major_anomaly" })
		row.view.Code = checkedNull(code, logIdentifier)
		row.view.CreatedAt = timeNull(created)
		row.view.OccurredAt = timeNull(occurred)
		row.view.ReleaseID = checkedNull(release, releaseIdentifier)
		row.view.ScheduleID = checkedNull(schedule, releaseIdentifier)
		latest = append(latest, row)
	}
	if rows.Close() != nil || rows.Err() != nil {
		return alerts
	}
	for _, row := range latest {
		// The delivery status follows internal/alertstore: the latest delivery
		// event, else pending once authorized, else awaiting authorization.
		switch {
		case !columns["delivery_authorized"] || !row.authorized.Valid:
		case row.authorized.Int64 == 1:
			row.view.DeliveryStatus = "pending"
		default:
			row.view.DeliveryStatus = "awaiting_authorization"
		}
		if deliveries {
			var status, at sql.NullString
			err := tx.QueryRowContext(ctx, `SELECT status,occurred_at FROM alert_delivery_events WHERE alert_id=? ORDER BY delivery_event_sequence DESC LIMIT 1`, row.id).Scan(&status, &at)
			switch {
			case err == nil:
				row.view.DeliveryStatus = "unknown"
				if status.Valid && (status.String == "attempting" || status.String == "delivered" || status.String == "failed" || status.String == "unknown") {
					row.view.DeliveryStatus = status.String
				}
				row.view.DeliveryAt = timeNull(at)
			case !errors.Is(err, sql.ErrNoRows):
				row.view.DeliveryStatus = "unknown"
			}
		} else {
			row.view.DeliveryStatus = "unknown"
		}
		alerts.Latest = append(alerts.Latest, row.view)
	}
	alerts.Status, alerts.RecordedTotal = "available", intPtr(total)
	return alerts
}

func checkedNull(value sql.NullString, accept func(string) bool) *string {
	if !value.Valid || !accept(value.String) {
		return nil
	}
	return stringPtr(value.String)
}

func timeNull(value sql.NullString) *time.Time {
	if !value.Valid {
		return nil
	}
	at, err := time.Parse(time.RFC3339Nano, value.String)
	if err != nil {
		return nil
	}
	return timePtr(at.In(taipei))
}

// composeStatus builds the response from its inputs.
func composeStatus(in statusInputs) StatusResponse {
	unknown := append([]string{}, statusPermanentUnknowns...)
	partial := false
	response := StatusResponse{DataSources: StatusDataSources{RuntimeDB: in.runtimeDB, OperationLog: in.operationLog, MissingTables: append([]string{}, in.tables.missing...)}}
	if in.tables.missing == nil {
		response.DataSources.MissingTables = []string{}
	}
	if !in.tables.read {
		unknown = append(unknown, "status.missing_tables")
	}
	// Clock.
	response.Clock = StatusClock{Calendar: "available"}
	if day, err := in.calendars.currentCycleDay(in.now); err == nil {
		response.Clock.CurrentTradingDate = stringPtr(day)
		session, _, err := in.calendars.sessionAt(in.now)
		if err == nil {
			if session == "" {
				session = "closed"
			}
			response.Clock.Session = stringPtr(session)
		}
	} else {
		response.Clock.Calendar = "unavailable"
		unknown = append(unknown, "clock.current_trading_date", "clock.session")
		partial = true
	}
	if response.Clock.Session == nil && response.Clock.Calendar == "available" {
		unknown = append(unknown, "clock.session")
		partial = true
	}
	var fold *ledgerFold
	var facts runtimeFacts
	if in.runtime != nil {
		fold, facts = in.runtime.ledger, in.runtime.facts
	}
	// Identity.
	release := StatusRelease{Source: "runtime_context", Status: "unavailable"}
	if in.context.bound {
		release.Status, release.ReleaseID = "bound", stringPtr(in.context.releaseID)
		release.ReleaseState, release.ReleaseUpdatedAt = in.tables.releaseState, in.tables.releaseUpdated
		if release.ReleaseState == nil {
			unknown = append(unknown, "identity.paper_release.release_state")
			partial = true
		}
		if release.ReleaseState != nil && fold != nil && fold.latest != nil && facts.worker != nil {
			agrees := *release.ReleaseState == "canary" && fold.latest.releaseID == in.context.releaseID && facts.worker.releaseID == in.context.releaseID
			release.Corroborated = &agrees
		} else {
			unknown = append(unknown, "identity.paper_release.corroborated")
		}
	} else {
		release.Reason = stringPtr("runtime_context_" + in.context.reason)
		unknown = append(unknown, "identity.paper_release")
		partial = true
	}
	image := StatusImage{}
	if in.context.bound && in.context.digest != "" {
		image.BoundDigest = stringPtr(in.context.digest)
	} else {
		unknown = append(unknown, "identity.paper_image.bound_digest")
	}
	recorded, source := facts.worker, "decision_worker_receipt"
	if facts.wake != nil && (recorded == nil || facts.wake.seq > recorded.seq) {
		recorded, source = facts.wake, "control_wake"
	}
	if recorded != nil && recorded.digest != "" {
		image.RecordedDigest, image.RecordedAt, image.RecordedSource = stringPtr(recorded.digest), timePtr(recorded.at.In(taipei)), stringPtr(source)
	} else {
		unknown = append(unknown, "identity.paper_image.recorded_digest")
	}
	response.Identity = StatusIdentity{PaperRelease: release, PaperImage: image}
	// Ledger.
	response.Ledger = statusLedger(in, fold)
	if response.Ledger.Status != "verified" {
		unknown = append(unknown, "ledger."+response.Ledger.Status)
		partial = true
	}
	// Commands.
	response.Commands = statusCommands(in, fold, facts)
	if response.Commands.Status != "available" {
		unknown = append(unknown, "commands."+response.Commands.Status)
		partial = true
	} else if !in.opsFresh {
		unknown = append(unknown, "commands.evidence_stale")
		partial = true
	}
	// Alerts.
	response.Alerts = in.tables.alerts
	if response.Alerts.Status != "available" {
		unknown = append(unknown, "alerts")
		partial = true
	}
	response.Alerts.Resolution = "unknown"
	unknown = append(unknown, "alerts.resolution")
	// Cache.
	response.Cache = statusCache(in)
	integrity := IntegrityView{Chain: "unavailable", Ledger: "unavailable"}
	var asOf *time.Time
	if in.runtime != nil {
		integrity = integrityView(in.chainValid(), fold, runtimeTail(in.runtime))
		if fold != nil && fold.latest != nil {
			asOf = timePtr(fold.latest.createdAt.In(taipei))
		}
	}
	status := APIDataComplete
	if partial || !in.fresh {
		status = APIDataPartial
	}
	response.APIMeta = APIMeta{SchemaVersion: SchemaVersion, Mode: in.mode, GeneratedAt: in.now.In(taipei), EvidenceAsOf: asOf, DataStatus: status, UnknownFields: uniqueStrings(unknown), Integrity: integrity}
	return response
}

func runtimeTail(gen *runtimeGeneration) int64 {
	if gen == nil || gen.chain.cursor.rows == 0 {
		return 0
	}
	return gen.chain.cursor.seq
}

func statusLedger(in statusInputs, fold *ledgerFold) StatusLedger {
	ledger := StatusLedger{Status: "unavailable", IntegrityReasons: []string{}}
	if in.runtime == nil {
		reason := "runtime_generation_unavailable"
		if in.runtimeDB == "unavailable" {
			reason = "runtime_db_unavailable"
		}
		ledger.Reason = stringPtr(reason)
		return ledger
	}
	if !in.chainValid() {
		ledger.IntegrityReasons = append(ledger.IntegrityReasons, ledgerCutChainBreak)
	}
	if fold != nil && fold.latest != nil {
		latest := fold.latest
		revision, seq, pending := latest.revision, latest.seq, latest.ledger.Pending != nil
		ledger.Revision, ledger.EventSequence, ledger.PendingOrder = &revision, &seq, &pending
		ledger.RecordedAt = timePtr(latest.createdAt.In(taipei))
		ledger.CycleTradingDate = optionalString(portfolioCycleDate(latest.cycleID))
	}
	switch {
	case fold != nil && fold.cut != nil:
		ledger.Status, ledger.Reason = "untrusted", stringPtr(fold.cut.reason)
		ledger.IntegrityReasons = appendUnique(ledger.IntegrityReasons, fold.cut.reason)
	case fold == nil || fold.latest == nil:
		ledger.Reason = stringPtr(reasonLedgerUnavailable)
	case !in.fresh:
		ledger.Status, ledger.Reason = "unverified", stringPtr("evidence_stale")
		ledger.IntegrityReasons = append(ledger.IntegrityReasons, "evidence_stale")
	default:
		ledger.Status = "verified"
	}
	return ledger
}

// outcomeRank orders the outcomes of a Portfolio command's rows.
var outcomeRank = map[string]int{"closed": 4, "opened": 3, "order_intent_authorized": 2, "risk_rejected": 1}

func statusCommands(in statusInputs, ledger *ledgerFold, facts runtimeFacts) StatusCommands {
	commands := StatusCommands{Source: "operation_log", Completeness: "unknown", Status: in.operationLog, Items: []StatusCommand{}}
	if in.operations == nil {
		if commands.Status == "available" {
			commands.Status = "unavailable"
		}
		return commands
	}
	commands.Status = "available"
	stages := make([]string, 0, len(in.operations.commands))
	for stage := range in.operations.commands {
		stages = append(stages, stage)
	}
	sort.Strings(stages)
	for _, stage := range stages {
		commands.Items = append(commands.Items, statusCommand(in, stage, in.operations.commands[stage], ledger, facts))
	}
	return commands
}

func statusCommand(in statusInputs, stage string, command commandFold, ledger *ledgerFold, facts runtimeFacts) StatusCommand {
	item := StatusCommand{Stage: stage, DateBasis: "civil"}
	latest := command.latest
	if logIdentifier(latest.cycleID) {
		item.CycleID = stringPtr(latest.cycleID)
	}
	if validDate(latest.tradingDate) {
		item.TradingDate = stringPtr(latest.tradingDate)
		if portfolioCycleDate(latest.cycleID) == latest.tradingDate {
			item.DateBasis = "cycle"
		}
	}
	if command.hasStarted {
		item.StartedSequence, item.LastStartedAt = int64Ptr(command.started.seq), timePtr(command.started.at.In(taipei))
	}
	if command.hasTerminal {
		terminal := command.terminal
		item.TerminalSequence, item.LastTerminalAt = int64Ptr(terminal.seq), timePtr(terminal.at.In(taipei))
		if terminal.errorCode != "" && logIdentifier(terminal.errorCode) {
			item.ErrorCode = stringPtr(terminal.errorCode)
		}
		if terminal.exitCode != nil {
			code := *terminal.exitCode
			item.ExitCode = &code
		}
	}
	switch {
	case command.hasStarted && command.started.seq > command.maxTerminalSeq:
		item.LastProcessResult = stringPtr("started_without_terminal")
	case item.ExitCode != nil && *item.ExitCode == 0:
		item.LastProcessResult = stringPtr("exit_ok")
	case item.ExitCode != nil:
		item.LastProcessResult = stringPtr("exit_failed")
	}
	if strings.HasPrefix(stage, "paper-portfolio.") {
		item.LastOutcome = stringPtr(commandOutcome(in, item, command, ledger, facts))
	}
	return item
}

// commandOutcome is what a Portfolio command's last run did, from the trusted
// ledger actions and Risk rejections of its cycle between its started and
// terminal rows (plus a second for the log's second precision). no_action
// needs a clean exit and fresh, verified Runtime evidence: a Risk-rejected
// open still exits 0.
func commandOutcome(in statusInputs, item StatusCommand, command commandFold, ledger *ledgerFold, facts runtimeFacts) string {
	if item.LastProcessResult == nil || *item.LastProcessResult == "started_without_terminal" || !command.hasStarted || !command.hasTerminal || command.terminal.seq < command.started.seq || in.runtime == nil {
		return "unknown"
	}
	from, to := command.started.at, command.terminal.at.Add(time.Second)
	cycle := command.started.cycleID
	best := ""
	consider := func(outcome string) {
		if outcomeRank[outcome] > outcomeRank[best] {
			best = outcome
		}
	}
	inWindow := func(action ledgerAction) bool {
		return action.cycleID == cycle && !action.at.Before(from) && !action.at.After(to)
	}
	if ledger != nil {
		for _, action := range ledger.actions {
			if !inWindow(action) {
				continue
			}
			switch action.reason {
			case "confirmed_close":
				consider("closed")
			case "confirmed_open":
				consider("opened")
			case "authorized_order_intent":
				consider("order_intent_authorized")
			}
		}
	}
	for _, rejection := range facts.rejections {
		if inWindow(rejection) {
			consider("risk_rejected")
		}
	}
	if best != "" {
		return best
	}
	if *item.LastProcessResult == "exit_ok" && in.operationLog == "available" && in.opsFresh && in.fresh && in.chainValid() && ledger.trusted() {
		return "no_action"
	}
	return "unknown"
}

func statusCache(in statusInputs) StatusCache {
	cache := StatusCache{State: "empty", EquityBudgetBytes: equityBudget}
	if in.cache == nil {
		return cache
	}
	cache.BudgetBytes = in.cache.runtimeBudget + in.cache.operationBudget
	slot := &in.cache.runtime
	slot.mu.Lock()
	building := slot.inflight != nil
	slot.mu.Unlock()
	slot.block.mu.Lock()
	blocked := slot.block.err
	slot.block.mu.Unlock()
	current := slot.current.Load()
	switch {
	case current != nil:
		cache.State = "warm"
	case building:
		cache.State = "building"
	case blocked != nil && errors.Is(blocked, errOverBudget):
		cache.State = "over_budget"
	case blocked != nil:
		cache.State = "blocked"
	}
	gen := in.runtime
	if gen == nil {
		gen = current
	}
	if gen != nil {
		cache.RetainedBytes += gen.accounted
		if tail := runtimeTail(gen); tail > 0 {
			cache.RuntimeTailSequence = int64Ptr(tail)
		}
		if gen.ledger != nil {
			cache.EquityBytes = gen.ledger.equity.bytes
		}
		if days := int64(len(gen.observed)); days > 0 {
			cache.RetainedBytesPerTradingDay = int64Ptr(gen.accounted / days)
		}
	}
	operations := in.operations
	if operations == nil {
		operations = in.cache.operations.current.Load()
	}
	if operations != nil {
		cache.RetainedBytes += operations.accounted
		if operations.key.tail.exists {
			cache.OperationLogTailSequence = int64Ptr(operations.key.tail.seq)
		}
	}
	in.cache.reval.mu.Lock()
	cache.RevalidationPasses = in.cache.reval.passes
	if !in.cache.reval.last.IsZero() {
		cache.LastRevalidationAt = timePtr(in.cache.reval.last.In(taipei))
	}
	in.cache.reval.mu.Unlock()
	return cache
}
