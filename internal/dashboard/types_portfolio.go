package dashboard

import (
	"context"
	"time"
)

// The Phase 2a read-only routes: the Portfolio book and its equity line, the
// Dashboard's own status and the Operation Log rows. Each response embeds
// APIMeta. A null value is unknown or unavailable; 0 and [] appear only when
// the evidence proves them.

// PortfolioQuery serves /api/portfolio/positions and /api/portfolio/equity.
type PortfolioQuery interface {
	PortfolioPositions(context.Context) (PortfolioPositionsResponse, error)
	PortfolioEquity(context.Context, PortfolioEquityRequest) (PortfolioEquityResponse, error)
}

// StatusQuery serves /api/status. It always answers, also while the Runtime
// store is closed.
type StatusQuery interface {
	Status(context.Context) (StatusResponse, error)
}

// LogsQuery serves /api/logs.
type LogsQuery interface {
	Logs(context.Context, LogsRequest) (LogsResponse, error)
}

// APIMeta is the common metadata of the Phase 2a routes.
type APIMeta struct {
	SchemaVersion int           `json:"schema_version"`
	Mode          Mode          `json:"mode"`
	GeneratedAt   time.Time     `json:"generated_at"`
	EvidenceAsOf  *time.Time    `json:"evidence_as_of"`
	DataStatus    APIDataStatus `json:"data_status"`
	UnknownFields []string      `json:"unknown_fields"`
	Integrity     IntegrityView `json:"integrity"`
}

// Portfolio positions.

type PortfolioPositionsResponse struct {
	APIMeta
	// Status is holding, flat, unknown or unavailable.
	Status            string               `json:"status"`
	StatusReasons     []string             `json:"status_reasons"`
	Ledger            LedgerIntegrityView  `json:"ledger"`
	LastVerifiedState *LastVerifiedState   `json:"last_verified_state"`
	PendingOrder      *PendingOrderView    `json:"pending_order"`
	Account           PortfolioAccountView `json:"account"`
	// Positions is null when the book cannot be read, [] only when the
	// trusted ledger proves it flat.
	Positions []PortfolioLot `json:"positions"`
}

// LedgerIntegrityView is the latest trusted ledger row and where trust ends.
type LedgerIntegrityView struct {
	Revision              *uint64    `json:"revision"`
	EventSequence         *int64     `json:"event_sequence"`
	RecordedAt            *time.Time `json:"recorded_at"`
	Integrity             string     `json:"integrity"`
	UntrustedFromSequence *int64     `json:"untrusted_from_sequence"`
	UntrustedReason       *string    `json:"untrusted_reason"`
}

// LastVerifiedState is the last trusted book when the ledger is untrusted
// after it.
type LastVerifiedState struct {
	AsOfSequence int64     `json:"as_of_sequence"`
	Revision     uint64    `json:"revision"`
	RecordedAt   time.Time `json:"recorded_at"`
	LotCount     int       `json:"lot_count"`
	PendingOrder bool      `json:"pending_order"`
}

type PendingOrderView struct {
	ClientOrderID  string    `json:"client_order_id"`
	PositionEffect string    `json:"position_effect"`
	Lane           string    `json:"lane"`
	AuthorizedAt   time.Time `json:"authorized_at"`
	CloseReason    *string   `json:"close_reason"`
}

// PortfolioAccountView is the 200k model account. Unrealized P&L is the
// latest verified account's model equity minus capital and realized P&L.
type PortfolioAccountView struct {
	Basis              string     `json:"basis"`
	ModelCapitalTWD    int64      `json:"model_capital_twd"`
	VerifiedEquityTWD  *int64     `json:"verified_equity_twd"`
	CapturedAt         *time.Time `json:"captured_at"`
	SnapshotAgeSeconds *int64     `json:"snapshot_age_seconds"`
	RealizedPNLTWD     *float64   `json:"realized_pnl_twd"`
	UnrealizedPNLTWD   *float64   `json:"unrealized_pnl_twd"`
	UnrealizedStatus   string     `json:"unrealized_status"`
	UnrealizedReason   *string    `json:"unrealized_reason"` // why the value is withheld; null when known or never classified (Live, untrusted, unavailable)
	GrossContracts     *int       `json:"gross_contracts"`
}

// PortfolioLot is one held lot from the trusted ledger state. Prices are
// index points (PriceUnit); the *_price_twd names match the trade rows.
type PortfolioLot struct {
	Lane                  string     `json:"lane"`
	PositionID            string     `json:"position_id"`
	EntryOrderID          string     `json:"entry_order_id"`
	StrategyID            *string    `json:"strategy_id"`
	StrategyVersion       *string    `json:"strategy_version"`
	Product               string     `json:"product"`
	Contract              *string    `json:"contract"`
	Side                  string     `json:"side"`
	Contracts             int        `json:"contracts"`
	PriceUnit             string     `json:"price_unit"`
	EntryPriceTWD         float64    `json:"entry_price_twd"`
	StopPriceTWD          float64    `json:"stop_price_twd"`
	PlannedLossTWD        int64      `json:"planned_loss_twd"`
	ModelRoundTripCostTWD float64    `json:"model_round_trip_cost_twd"`
	EntryCycleID          string     `json:"entry_cycle_id"`
	EntryTradingDate      *string    `json:"entry_trading_date"`
	EntryRecordedAt       *time.Time `json:"entry_recorded_at"`
	EntryAuthorizedAt     *time.Time `json:"entry_authorized_at"`
	HoldingTradingDays    int        `json:"holding_trading_days"`
	MaximumHoldingDays    int        `json:"maximum_holding_days"`
	UnrealizedPNLTWD      *float64   `json:"unrealized_pnl_twd"`
	UnrealizedStatus      string     `json:"unrealized_status"`
	UnrealizedBasis       *string    `json:"unrealized_basis"`
	UnknownFields         []string   `json:"unknown_fields"`
}

// Portfolio equity.

// PortfolioEquityRequest selects the equity window. Range takes the history
// ranges and aliases; From and To are cycle trading days for custom.
type PortfolioEquityRequest struct {
	Range     HistoryRange
	From      string
	To        string
	MaxPoints int
}

type PortfolioEquityResponse struct {
	APIMeta
	Basis           string           `json:"basis"`
	ModelCapitalTWD int64            `json:"model_capital_twd"`
	Window          EquityWindow     `json:"window"`
	Summary         EquitySummary    `json:"summary"`
	Points          []EquityPoint    `json:"points"`
	Downsampling    DownsamplingInfo `json:"downsampling"`
}

type EquityWindow struct {
	Range                  HistoryRange `json:"range"`
	From                   *string      `json:"from"`
	To                     *string      `json:"to"`
	LedgerStartTradingDate *string      `json:"ledger_start_trading_date"`
	DateBasis              string       `json:"date_basis"`
}

// EquitySummary is computed at full resolution, whatever the downsampling.
type EquitySummary struct {
	StartEquityTWD         *int64     `json:"start_equity_twd"`
	StartAt                *time.Time `json:"start_at"`
	EndEquityTWD           *int64     `json:"end_equity_twd"`
	EndAt                  *time.Time `json:"end_at"`
	EndStatus              string     `json:"end_status"`
	ChangeTWD              *int64     `json:"change_twd"`
	ReturnPct              *float64   `json:"return_pct"`
	PeakEquityTWD          *int64     `json:"peak_equity_twd"`
	PeakAt                 *time.Time `json:"peak_at"`
	TroughEquityTWD        *int64     `json:"trough_equity_twd"`
	TroughAt               *time.Time `json:"trough_at"`
	HighWaterTWD           *int64     `json:"high_water_twd"`
	DrawdownReference      string     `json:"drawdown_reference"`
	MaxDrawdownTWD         *int64     `json:"max_drawdown_twd"`
	MaxDrawdownPct         *float64   `json:"max_drawdown_pct"`
	MaxDrawdownAt          *time.Time `json:"max_drawdown_at"`
	WindowMaxDrawdownTWD   *int64     `json:"window_max_drawdown_twd"`
	WindowMaxDrawdownPct   *float64   `json:"window_max_drawdown_pct"`
	MaxDrawdownStatus      string     `json:"max_drawdown_status"`
	SamplingIntervalSecs   int        `json:"sampling_interval_seconds"`
	CurrentDrawdownTWD     *int64     `json:"current_drawdown_twd"`
	ObservationCount       int        `json:"observation_count"`
	MissedGapCount         int        `json:"missed_gap_count"`
	ScheduledUnobservedSec *int64     `json:"scheduled_unobserved_seconds"`
}

// EquityPoint is an observation (an exact source value) or a missed gap,
// whose values are null so the line breaks there.
type EquityPoint struct {
	At          time.Time `json:"at"`
	TradingDate *string   `json:"trading_date"`
	Kind        string    `json:"kind"`
	Basis       *string   `json:"basis"`
	EquityTWD   *int64    `json:"equity_twd"`
	DrawdownTWD *int64    `json:"drawdown_twd"`
	DrawdownPct *float64  `json:"drawdown_pct"`
}

type DownsamplingInfo struct {
	Method         string `json:"method"`
	Status         string `json:"status"`
	SourcePoints   int    `json:"source_points"`
	ReturnedPoints int    `json:"returned_points"`
	MaxPoints      int    `json:"max_points"`
	Applied        bool   `json:"applied"`
}

// Status.

type StatusResponse struct {
	APIMeta
	Clock       StatusClock       `json:"clock"`
	Identity    StatusIdentity    `json:"identity"`
	Ledger      StatusLedger      `json:"ledger"`
	Commands    StatusCommands    `json:"commands"`
	Alerts      StatusAlerts      `json:"alerts"`
	Cache       StatusCache       `json:"cache"`
	DataSources StatusDataSources `json:"data_sources"`
}

type StatusClock struct {
	CurrentTradingDate *string `json:"current_trading_date"`
	// Session is day, night or closed (null without a calendar).
	Session  *string `json:"session"`
	Calendar string  `json:"calendar"`
}

type StatusIdentity struct {
	PaperRelease StatusRelease `json:"paper_release"`
	PaperImage   StatusImage   `json:"paper_image"`
}

// StatusRelease is the Paper release the runtime context binds. The current
// release is never inferred from the releases table.
type StatusRelease struct {
	ReleaseID        *string    `json:"release_id"`
	Source           string     `json:"source"`
	Status           string     `json:"status"`
	Reason           *string    `json:"reason"`
	ReleaseState     *string    `json:"release_state"`
	ReleaseUpdatedAt *time.Time `json:"release_updated_at"`
	Corroborated     *bool      `json:"corroborated"`
}

// StatusImage carries image digests as "sha256:<hex>" only: the repository
// part of an image reference names the registry host and is not shown.
type StatusImage struct {
	BoundDigest    *string    `json:"bound_digest"`
	RecordedDigest *string    `json:"recorded_digest"`
	RecordedAt     *time.Time `json:"recorded_at"`
	RecordedSource *string    `json:"recorded_source"`
}

type StatusLedger struct {
	Status           string     `json:"status"`
	Revision         *uint64    `json:"revision"`
	EventSequence    *int64     `json:"event_sequence"`
	Reason           *string    `json:"reason"`
	CycleTradingDate *string    `json:"cycle_trading_date"`
	RecordedAt       *time.Time `json:"recorded_at"`
	PendingOrder     *bool      `json:"pending_order"`
	IntegrityReasons []string   `json:"integrity_reasons"`
}

type StatusCommands struct {
	Source       string          `json:"source"`
	Completeness string          `json:"completeness"`
	Status       string          `json:"status"`
	Items        []StatusCommand `json:"items"`
}

type StatusCommand struct {
	Stage             string     `json:"stage"`
	CycleID           *string    `json:"cycle_id"`
	TradingDate       *string    `json:"trading_date"`
	DateBasis         string     `json:"date_basis"`
	LastProcessResult *string    `json:"last_process_result"`
	LastStartedAt     *time.Time `json:"last_started_at"`
	LastTerminalAt    *time.Time `json:"last_terminal_at"`
	StartedSequence   *int64     `json:"started_sequence"`
	TerminalSequence  *int64     `json:"terminal_sequence"`
	ErrorCode         *string    `json:"error_code"`
	ExitCode          *int       `json:"exit_code"`
	LastOutcome       *string    `json:"last_outcome"`
}

type StatusAlerts struct {
	Status        string        `json:"status"`
	RecordedTotal *int          `json:"recorded_total"`
	Resolution    string        `json:"resolution"`
	Latest        []StatusAlert `json:"latest"`
}

type StatusAlert struct {
	AlertID        *string    `json:"alert_id"`
	Severity       *string    `json:"severity"`
	Code           *string    `json:"code"`
	CreatedAt      *time.Time `json:"created_at"`
	OccurredAt     *time.Time `json:"occurred_at"`
	ReleaseID      *string    `json:"release_id"`
	ScheduleID     *string    `json:"schedule_id"`
	DeliveryStatus string     `json:"delivery_status"`
	DeliveryAt     *time.Time `json:"delivery_at"`
}

// StatusCache is what the Evidence cache of #117 can report: the generation
// state, the retained bytes against the budgets and revalidation progress.
type StatusCache struct {
	State                      string     `json:"state"`
	RuntimeTailSequence        *int64     `json:"runtime_tail_sequence"`
	OperationLogTailSequence   *int64     `json:"operation_log_tail_sequence"`
	RetainedBytes              int64      `json:"retained_bytes"`
	BudgetBytes                int64      `json:"budget_bytes"`
	EquityBytes                int64      `json:"equity_bytes"`
	EquityBudgetBytes          int64      `json:"equity_budget_bytes"`
	RetainedBytesPerTradingDay *int64     `json:"retained_bytes_per_trading_day"`
	RevalidationPasses         int        `json:"revalidation_passes"`
	LastRevalidationAt         *time.Time `json:"last_revalidation_at"`
}

type StatusDataSources struct {
	RuntimeDB     string   `json:"runtime_db"`
	OperationLog  string   `json:"operation_log"`
	MissingTables []string `json:"missing_tables"`
}

// Logs.

// LogsRequest pages the Operation Log rows of the mode, newest first.
type LogsRequest struct {
	Limit          int
	BeforeSequence int64
	TradingDate    string
}

type LogsResponse struct {
	APIMeta
	Source             LogsSource `json:"source"`
	Completeness       string     `json:"completeness"`
	Rows               []LogRow   `json:"rows"`
	NextBeforeSequence *int64     `json:"next_before_sequence"`
	ScanTruncated      bool       `json:"scan_truncated"`
	ModeMismatchRows   *int       `json:"mode_mismatch_rows"`
}

type LogsSource struct {
	Status       string `json:"status"`
	TailSequence *int64 `json:"tail_sequence"`
}

// LogRow is one Operation Log row. A field that fails its check is null and
// named in InvalidFields; Details holds only allowlisted keys.
type LogRow struct {
	Sequence           int64          `json:"sequence"`
	EventID            *string        `json:"event_id"`
	Mode               *string        `json:"mode"`
	TradingDate        *string        `json:"trading_date"`
	DateBasis          string         `json:"date_basis"`
	CycleID            *string        `json:"cycle_id"`
	Component          *string        `json:"component"`
	Stage              *string        `json:"stage"`
	Status             *string        `json:"status"`
	ErrorCode          *string        `json:"error_code"`
	OccurredAt         *time.Time     `json:"occurred_at"`
	DurationMS         *int64         `json:"duration_ms"`
	RowStatus          string         `json:"row_status"`
	InvalidFields      []string       `json:"invalid_fields"`
	Details            map[string]any `json:"details"`
	DetailsStatus      string         `json:"details_status"`
	DetailsBytes       int64          `json:"details_bytes"`
	DetailsDroppedKeys int            `json:"details_dropped_keys"`
	DetailsRedacted    bool           `json:"details_redacted"`
}
