// Package dashboard exposes a read-only observability seam for Paper and Live
// Runtime data. It never exposes a trading, Risk, Broker, or Runtime mutation
// capability.
package dashboard

import (
	"context"
	"net/http"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

const SchemaVersion = 2

// Mode is fixed when a Reader is opened. A request cannot switch the mode of
// an already configured reader, which keeps the Paper and Live stores
// separate at the module interface.
type Mode string

const (
	ModePaper Mode = "paper"
	ModeLive  Mode = "live"
)

type Config struct {
	Mode               Mode
	RuntimeDBPath      string
	OperationLogDBPath string
	Now                func() time.Time
	RepositoryRoot     string
	ResearchDBPath     string
	// ConfigurationUnavailable is set when the Host could not mount Paper's frozen
	// Program/strategy files; the image's own copies may differ from what Paper runs.
	ConfigurationUnavailable bool
	// evidenceSlots, when set, is shared by every Reader opened from this
	// Config, so a Reader reopened after a failure queues behind requests
	// still running on the previous one. Open makes a private one otherwise.
	evidenceSlots chan struct{}
	// evidenceRoutes, when set, is shared the same way: it bounds the Evidence
	// routes projecting at once (Reader.acquireRoute).
	evidenceRoutes chan struct{}
	// evidenceCache, when set, is shared by every Reader opened from this
	// Config, like evidenceSlots, so a reopened Reader keeps the verified
	// generation (evidence_cache.go). Open makes a private one otherwise.
	evidenceCache *evidenceCache
	// contextCache, when set, is shared the same way: the decoded runtime
	// context file by its stat (runtime_context.go).
	contextCache *runtimeContextCache
}

// Query is the deliberately read-only interface consumed by the HTTP Handler.
// Implementations must not mutate Runtime, Broker, Risk, or Evidence state.
type Query interface {
	Today(context.Context, string) (TodayResponse, error)
	Position(context.Context, string) (PositionResponse, error)
	Trades(context.Context, string, int) (TradesResponse, error)
	PNL(context.Context, string) (PNLResponse, error)
	Timeline(context.Context, string) (TimelineResponse, error)
	SystemStatus(context.Context, string) (SystemStatusResponse, error)
}

// HistoricalQuery supplies the retained read-only projections. Implementations
// must use the configured mode's append-only Evidence only; they must not
// mutate Runtime, Broker, Risk, or trading state.
type HistoricalQuery interface {
	HistoryBounds(context.Context) (HistoryBoundsResponse, error)
	HistoricalPerformance(context.Context, HistoryRequest) (HistoricalPerformanceResponse, error)
	HistoricalTrades(context.Context, HistoryRequest) (HistoricalTradesResponse, error)
	HistoricalStrategies(context.Context, HistoryRequest) (HistoricalStrategiesResponse, error)
	HistoricalOperations(context.Context, HistoryRequest) (HistoricalOperationsResponse, error)
	HistoricalDay(context.Context, string) (HistoricalDayResponse, error)
}

// DashboardReadModel is the whole read-only interface at the HTTP seam. The
// Dashboard now needs both daily and historical projections, so neither is an
// optional route capability. Implementations must use the configured mode's
// append-only Evidence only; they must not mutate Runtime, Broker, Risk, or
// trading state.
type DashboardReadModel interface {
	Query
	HistoricalQuery
}

type HistoryRange string

const (
	HistoryRangeToday  HistoryRange = "today"
	HistoryRange7D     HistoryRange = "7d"
	HistoryRange1M     HistoryRange = "1m"
	HistoryRange3M     HistoryRange = "3m"
	HistoryRangeYTD    HistoryRange = "ytd"
	HistoryRangeAll    HistoryRange = "all"
	HistoryRangeCustom HistoryRange = "custom"
)

// APIDataStatus is how complete a response, a day or a point is: null and
// unknown mean the evidence cannot prove a value, never zero or flat.
type APIDataStatus string

const (
	APIDataComplete    APIDataStatus = "complete"
	APIDataPartial     APIDataStatus = "partial"
	APIDataUnknown     APIDataStatus = "unknown"
	APIDataUnavailable APIDataStatus = "unavailable"
	APIDataEmpty       APIDataStatus = "empty"
)

// IntegrityView is the trust state behind a response: the Runtime hash chain
// as verified when its rows arrived, and the Portfolio ledger replay
// (ledger_replay.go). untrusted_from_sequence is the first Runtime row that
// no financial value reads. Chain is "unavailable" only on /api/status when
// no verified generation could be read.
type IntegrityView struct {
	Chain                 string  `json:"chain"`
	Ledger                string  `json:"ledger"`
	EvidenceTailSequence  *int64  `json:"evidence_tail_sequence"`
	UntrustedFromSequence *int64  `json:"untrusted_from_sequence"`
	Reason                *string `json:"reason"`
}

type HistoryRecordCompleteness string

const (
	HistoryRecordComplete HistoryRecordCompleteness = "complete"
	HistoryRecordPartial  HistoryRecordCompleteness = "partial"
)

// HistoryRequest is shared by the performance, trades, and strategies
// endpoints.  A named range resolves in Asia/Taipei.  Custom ranges require
// both From and To in YYYY-MM-DD form, inclusive.
type HistoryRequest struct {
	Range      HistoryRange
	From       string
	To         string
	StrategyID string
	Product    string
	Side       string
	Limit      int
	Offset     int
}

type HistoryMeta struct {
	SchemaVersion int           `json:"schema_version"`
	Mode          Mode          `json:"mode"`
	Range         HistoryRange  `json:"range"`
	RequestedFrom string        `json:"requested_from"`
	RequestedTo   string        `json:"requested_to"`
	AvailableFrom *string       `json:"available_from"`
	AvailableTo   *string       `json:"available_to"`
	DataStatus    APIDataStatus `json:"data_status"`
	DataMessage   string        `json:"data_message"`
	MissingDates  []string      `json:"missing_dates"`
	UnknownFields []string      `json:"unknown_fields"`
	Integrity     IntegrityView `json:"integrity"`
}

type HistoryBoundsResponse struct {
	HistoryMeta
	ObservedDates   []string `json:"observed_dates"`
	EvidenceSources []string `json:"evidence_sources"`
}

type HistoricalPerformanceResponse struct {
	HistoryMeta
	Metrics      PerformanceMetrics `json:"metrics"`
	Daily        []PerformancePoint `json:"daily"`
	Observations ObservationSummary `json:"observations"`
}

type ObservationSummary struct {
	ObservedDays  int `json:"observed_days"`
	CompletedDays int `json:"completed_days"`
	FailedDays    int `json:"failed_days"`
	CashDays      int `json:"cash_days"`
	KnownPNLDays  int `json:"known_pnl_days"`
}

type PerformanceMetrics struct {
	RealizedPNLTWD              *float64 `json:"realized_pnl_twd"`
	FeesTWD                     *float64 `json:"fees_twd"`
	NetRealizedPNLTWD           *float64 `json:"net_realized_pnl_twd"`
	CumulativeRealizedPNLTWD    *float64 `json:"cumulative_realized_pnl_twd"`
	CumulativeFeesTWD           *float64 `json:"cumulative_fees_twd"`
	CumulativeNetRealizedPNLTWD *float64 `json:"cumulative_net_realized_pnl_twd"`
	CurrentUnrealizedPNLTWD     *float64 `json:"current_unrealized_pnl_twd"`
	TotalTrades                 *int     `json:"total_trades"`
	VerifiedTrades              *int     `json:"verified_trades"`
	PartialRecords              *int     `json:"partial_records"`
	WinningTrades               *int     `json:"winning_trades"`
	LosingTrades                *int     `json:"losing_trades"`
	FlatTrades                  *int     `json:"flat_trades"`
	WinRate                     *float64 `json:"win_rate"`
	ProfitFactor                *float64 `json:"profit_factor"`
	AverageWinTWD               *float64 `json:"average_win_twd"`
	AverageLossTWD              *float64 `json:"average_loss_twd"`
	RealizedDrawdownTWD         *float64 `json:"realized_drawdown_twd"`
	MaxRealizedDrawdownTWD      *float64 `json:"max_realized_drawdown_twd"`
	// The metrics are computed through KnownThroughTradingDate, the last day
	// before the first unknown one.
	KnownThroughTradingDate    *string `json:"known_through_trading_date"`
	FirstUnknownTradingDate    *string `json:"first_unknown_trading_date"`
	NonPortfolioTradesExcluded *int    `json:"non_portfolio_trades_excluded"`
	PreLedgerTradesExcluded    *int    `json:"pre_ledger_trades_excluded"`
}

type PerformancePoint struct {
	TradingDate                 string        `json:"trading_date"`
	DataStatus                  APIDataStatus `json:"data_status"`
	DayEvidence                 string        `json:"day_evidence"`
	UnknownReason               *string       `json:"unknown_reason"`
	RealizedPNLTWD              *float64      `json:"realized_pnl_twd"`
	FeesTWD                     *float64      `json:"fees_twd"`
	NetRealizedPNLTWD           *float64      `json:"net_realized_pnl_twd"`
	CumulativeNetRealizedPNLTWD *float64      `json:"cumulative_net_realized_pnl_twd"`
	VerifiedTrades              *int          `json:"verified_trades"`
	PartialRecords              *int          `json:"partial_records"`
}

type HistoricalTradesResponse struct {
	HistoryMeta
	Trades         []HistoricalTrade `json:"trades"`
	TotalRecords   *int              `json:"total_records"`
	VerifiedTrades *int              `json:"verified_trades"`
	PartialRecords *int              `json:"partial_records"`
	// UndatedRecords counts rows that no rule dates (they are in no window).
	UndatedRecords *int `json:"undated_records"`
}

type HistoricalTrade struct {
	ID              string                    `json:"id"`
	TradingDate     string                    `json:"trading_date"`
	CycleID         string                    `json:"cycle_id"`
	StrategyID      *string                   `json:"strategy_id"`
	StrategyVersion *string                   `json:"strategy_version"`
	Product         *string                   `json:"product"`
	Contract        *string                   `json:"contract"`
	Side            *string                   `json:"side"`
	Direction       *string                   `json:"direction"`
	Quantity        *int                      `json:"quantity"`
	EntryAt         *time.Time                `json:"entry_at"`
	EntryPriceTWD   *float64                  `json:"entry_price_twd"`
	ExitAt          *time.Time                `json:"exit_at"`
	ExitPriceTWD    *float64                  `json:"exit_price_twd"`
	RealizedPNLTWD  *float64                  `json:"realized_pnl_twd"`
	FeeTWD          *float64                  `json:"fee_twd"`
	NetPNLTWD       *float64                  `json:"net_pnl_twd"`
	Result          *string                   `json:"result"`
	Completeness    HistoryRecordCompleteness `json:"completeness"`
	Verified        bool                      `json:"verified"`
	Source          string                    `json:"source"`
	UnknownFields   []string                  `json:"unknown_fields"`
	// Lifecycle is closed, open or observation. A Portfolio round trip
	// carries its lot's fields; prices are index points (PriceUnit).
	Lifecycle          string     `json:"lifecycle"`
	Lane               *string    `json:"lane"`
	PositionID         *string    `json:"position_id"`
	EntryTradingDate   *string    `json:"entry_trading_date"`
	ExitTradingDate    *string    `json:"exit_trading_date"`
	EntryRecordedAt    *time.Time `json:"entry_recorded_at"`
	EntryAuthorizedAt  *time.Time `json:"entry_authorized_at"`
	ExitReason         *string    `json:"exit_reason"`
	StopPriceTWD       *float64   `json:"stop_price_twd"`
	PlannedLossTWD     *float64   `json:"planned_loss_twd"`
	HoldingTradingDays *int       `json:"holding_trading_days"`
	PriceUnit          *string    `json:"price_unit"`
	FeeBasis           *string    `json:"fee_basis"`
}

type HistoricalStrategiesResponse struct {
	HistoryMeta
	Strategies             []StrategyPerformance `json:"strategies"`
	UnknownStrategyRecords *int                  `json:"unknown_strategy_records"`
	UndatedRecords         *int                  `json:"undated_records"`
	Library                []StrategyProfile     `json:"library"`
	Research               ResearchView          `json:"research"`
}

type ResearchView struct {
	Status       string          `json:"status"`
	TotalRecords *int            `json:"total_records"`
	Trials       []ResearchTrial `json:"trials"`
}

type ResearchTrial struct {
	RunID           string  `json:"run_id"`
	CreatedAt       string  `json:"created_at"`
	StrategyID      string  `json:"strategy_id"`
	StrategyVersion string  `json:"strategy_version"`
	DataProduct     *string `json:"data_product"`
	Sample          struct {
		Start string `json:"start"`
		End   string `json:"end"`
	} `json:"sample"`
	CostPointsPerSide *float64 `json:"cost_points_per_side"`
	RoundTrips        *int     `json:"round_trips"`
	NetPNLPoints      *float64 `json:"net_pnl_points"`
	IntegrityFailure  *string  `json:"integrity_failure"`
	AuthorityEffect   string   `json:"authority_effect"`
}

type StrategyProfile struct {
	ID                  string   `json:"id"`
	Version             string   `json:"version"`
	Stage               string   `json:"stage"`
	Hypothesis          string   `json:"hypothesis"`
	Product             string   `json:"product"`
	Session             string   `json:"session"`
	Signal              string   `json:"signal"`
	Entry               string   `json:"entry"`
	Exit                string   `json:"exit"`
	RoundTripCostPoints *float64 `json:"round_trip_cost_points"`
	EvidenceNote        string   `json:"evidence_note"`
}

type HistoricalOperationsResponse struct {
	HistoryMeta
	Events       []HistoricalOperation `json:"events"`
	TotalRecords *int                  `json:"total_records"`
}

type HistoricalOperation struct {
	ID            string        `json:"id"`
	TradingDate   string        `json:"trading_date"`
	CycleID       string        `json:"cycle_id"`
	Stage         TimelineStage `json:"stage"`
	OriginalStage string        `json:"original_stage,omitempty"`
	Status        string        `json:"status"`
	HumanStatus   string        `json:"human_status"`
	ErrorCode     string        `json:"error_code,omitempty"`
	At            time.Time     `json:"at"`
	Source        string        `json:"source"`
}

type StrategyPerformance struct {
	StrategyID             string          `json:"strategy_id"`
	StrategyVersion        *string         `json:"strategy_version"`
	UsageCount             *int            `json:"usage_count"`
	VerifiedTrades         *int            `json:"verified_trades"`
	PartialRecords         *int            `json:"partial_records"`
	RealizedPNLTWD         *float64        `json:"realized_pnl_twd"`
	FeesTWD                *float64        `json:"fees_twd"`
	NetRealizedPNLTWD      *float64        `json:"net_realized_pnl_twd"`
	WinRate                *float64        `json:"win_rate"`
	ProfitFactor           *float64        `json:"profit_factor"`
	MaxRealizedDrawdownTWD *float64        `json:"max_realized_drawdown_twd"`
	LastUsedAt             *time.Time      `json:"last_used_at"`
	Trend                  []StrategyPoint `json:"trend"`
}

type StrategyPoint struct {
	TradingDate    string   `json:"trading_date"`
	RealizedPNLTWD *float64 `json:"realized_pnl_twd"`
	VerifiedTrades *int     `json:"verified_trades"`
}

type HistoricalDayResponse struct {
	ResponseMeta
	DataStatus   APIDataStatus                   `json:"data_status"`
	DataMessage  string                          `json:"data_message"`
	Today        TodayResponse                   `json:"today"`
	Position     PositionResponse                `json:"position"`
	PNL          PNLResponse                     `json:"pnl"`
	Trades       HistoricalTradesResponse        `json:"trades"`
	Timeline     TimelineResponse                `json:"timeline"`
	System       SystemStatusResponse            `json:"system_status"`
	Session      TradingSessionView              `json:"session"`
	Review       *opsruntime.DailyResearchReview `json:"review"`
	LatestReview *opsruntime.DailyResearchReview `json:"latest_review"`
}

type TradingSessionState string

const (
	SessionWaitingForEntry TradingSessionState = "waiting_for_entry"
	SessionEntrySubmitted  TradingSessionState = "entry_submitted"
	SessionFilled          TradingSessionState = "filled"
	SessionHolding         TradingSessionState = "holding"
	SessionStopTriggered   TradingSessionState = "stop_triggered"
	SessionExitSubmitted   TradingSessionState = "exit_submitted"
	SessionFlat            TradingSessionState = "flat"
	SessionCompleted       TradingSessionState = "completed"
	SessionFailedClosed    TradingSessionState = "failed_closed"
	SessionNoPosition      TradingSessionState = "no_active_position"
)

type TradingSessionView struct {
	State                *TradingSessionState `json:"state"`
	Strategy             *SessionStrategyView `json:"strategy"`
	Position             PositionView         `json:"position"`
	TodayRealizedPNLTWD  *float64             `json:"today_realized_pnl_twd"`
	TodayFeesTWD         *float64             `json:"today_fees_twd"`
	HoldingSince         *time.Time           `json:"holding_since"`
	EODFlatAt            *time.Time           `json:"eod_flat_at"`
	NextExpectedAction   *string              `json:"next_expected_action"`
	DistanceToStopPoints *float64             `json:"distance_to_stop_points"`
	Risk                 SessionRiskView      `json:"risk"`
	Orders               []SessionOrderView   `json:"orders"`
	PriceSeries          []SessionPricePoint  `json:"price_series"`
	Timeline             []TimelineEvent      `json:"timeline"`
	UnknownFields        []string             `json:"unknown_fields"`
}

type SessionStrategyView struct {
	ID      string `json:"id"`
	Version string `json:"version"`
	Action  string `json:"action"`
	Side    string `json:"side,omitempty"`
	Reason  string `json:"reason,omitempty"`
}

type SessionRiskView struct {
	Status                string     `json:"status"`
	PositionContracts     *int       `json:"position_contracts"`
	MaximumContracts      *int       `json:"maximum_contracts"`
	MaximumPlannedLossTWD *float64   `json:"maximum_planned_loss_twd"`
	StopActive            *bool      `json:"stop_active"`
	DailyLossWithinLimit  *bool      `json:"daily_loss_within_limit"`
	EODFlatArmed          *bool      `json:"eod_flat_armed"`
	BrokerConnected       *bool      `json:"broker_connected"`
	AsOf                  *time.Time `json:"as_of"`
}

type SessionOrderView struct {
	ClientOrderID string     `json:"client_order_id"`
	Effect        string     `json:"effect"`
	Side          *string    `json:"side"`
	Quantity      *int       `json:"quantity"`
	PriceType     *string    `json:"price_type"`
	LimitPriceTWD *float64   `json:"limit_price_twd"`
	Status        string     `json:"status"`
	SubmittedAt   *time.Time `json:"submitted_at"`
	ConfirmedAt   *time.Time `json:"confirmed_at"`
	FillPriceTWD  *float64   `json:"fill_price_twd"`
	ExitReason    *string    `json:"exit_reason"`
}

type SessionPricePoint struct {
	At               time.Time `json:"at"`
	PriceTWD         float64   `json:"price_twd"`
	UnrealizedPNLTWD *float64  `json:"unrealized_pnl_twd"`
}

type ResponseMeta struct {
	SchemaVersion int           `json:"schema_version"`
	Mode          Mode          `json:"mode"`
	TradingDate   string        `json:"trading_date"`
	UnknownFields []string      `json:"unknown_fields"`
	EvidenceAsOf  *time.Time    `json:"evidence_as_of"`
	Integrity     IntegrityView `json:"integrity"`
}

type TodayStatus string

const (
	StatusCash       TodayStatus = "cash"
	StatusLong       TodayStatus = "long"
	StatusShort      TodayStatus = "short"
	StatusHolding    TodayStatus = "holding"
	StatusCompleted  TodayStatus = "completed"
	StatusFailed     TodayStatus = "failed"
	StatusIncomplete TodayStatus = "incomplete"
	StatusFlat       TodayStatus = "flat"
)

type TodayResponse struct {
	ResponseMeta
	Status       *TodayStatus      `json:"status"`
	StatusSource string            `json:"status_source"`
	CycleID      string            `json:"cycle_id,omitempty"`
	Selection    *SelectionSummary `json:"selection"`
	Decision     *DecisionSummary  `json:"decision,omitempty"`
	Position     PositionView      `json:"position"`
	System       SystemStatusView  `json:"system_status"`
	Execution    ExecutionSummary  `json:"execution"`
	Advice       *AdviceSummary    `json:"advice"`
}

type SelectionSummary struct {
	Source                   string               `json:"source"`
	SelectorSHA256           string               `json:"selector_sha256"`
	SelectorVersion          *string              `json:"selector_version"`
	OperationalReleaseID     string               `json:"operational_release_id"`
	ProposalAction           string               `json:"proposal_action"`
	CandidateStrategyID      *string              `json:"candidate_strategy_id"`
	CandidateStrategyVersion *string              `json:"candidate_strategy_version"`
	Rationale                string               `json:"rationale"`
	FallbackReason           *string              `json:"fallback_reason"`
	CashOnlyReason           *string              `json:"cash_only_reason"`
	Candidates               []SelectionCandidate `json:"candidates"`
	Regime                   *RegimeSummary       `json:"regime"`
	Audit                    *RegimeAuditSummary  `json:"audit"`
	AcceptedAt               time.Time            `json:"accepted_at"`
}

type SelectionCandidate struct {
	StrategyID      string  `json:"strategy_id"`
	StrategyVersion string  `json:"strategy_version"`
	Stage           string  `json:"stage"`
	Eligible        bool    `json:"eligible"`
	Reason          *string `json:"reason"`
}

type RegimeSummary struct {
	ID           string  `json:"id"`
	AsOf         string  `json:"as_of"`
	Direction    string  `json:"direction"`
	Volatility   string  `json:"volatility"`
	Confidence   float64 `json:"confidence"`
	FinalDecider string  `json:"final_decider"`
}

type RegimeAuditSummary struct {
	Status          string    `json:"status"`
	Reason          *string   `json:"reason"`
	SpecVersion     *string   `json:"spec_version"`
	SourceAsOf      *string   `json:"source_as_of"`
	Direction       *string   `json:"direction"`
	Volatility      *string   `json:"volatility"`
	DirectionMatch  *bool     `json:"direction_match"`
	VolatilityMatch *bool     `json:"volatility_match"`
	ObservedAt      time.Time `json:"observed_at"`
}

type AdviceSummary struct {
	Status         string     `json:"status"`
	Action         *string    `json:"action"`
	Rationale      *string    `json:"rationale"`
	At             *time.Time `json:"at"`
	PositionEffect string     `json:"position_effect"`
}

type ExecutionSummary struct {
	Message     string     `json:"message"`
	FailedStage *string    `json:"failed_stage"`
	ErrorCode   *string    `json:"error_code"`
	AsOf        *time.Time `json:"as_of"`
}

type DecisionSummary struct {
	Action          string     `json:"action"`
	Side            string     `json:"side,omitempty"`
	StrategyID      string     `json:"strategy_id,omitempty"`
	StrategyVersion string     `json:"strategy_version,omitempty"`
	Rationale       string     `json:"rationale,omitempty"`
	At              *time.Time `json:"at,omitempty"`
	Source          string     `json:"source"`
}

type PositionView struct {
	Product          *string    `json:"product"`
	Contract         *string    `json:"contract"`
	Direction        *string    `json:"direction"`
	Contracts        *int       `json:"contracts"`
	EntryPriceTWD    *float64   `json:"entry_price_twd"`
	CurrentPriceTWD  *float64   `json:"current_price_twd"`
	UnrealizedPNLTWD *float64   `json:"unrealized_pnl_twd"`
	StopPriceTWD     *float64   `json:"stop_price_twd"`
	AsOf             *time.Time `json:"as_of"`
	Verified         bool       `json:"verified"`
	Source           string     `json:"source"`
}

type PositionResponse struct {
	ResponseMeta
	Position PositionView `json:"position"`
}

type TradeView struct {
	ID             string    `json:"id"`
	Product        *string   `json:"product"`
	Contract       *string   `json:"contract"`
	Effect         string    `json:"effect"`
	Side           *string   `json:"side"`
	Direction      *string   `json:"direction"`
	Quantity       *int      `json:"quantity"`
	PriceTWD       *float64  `json:"price_twd"`
	RealizedPNLTWD *float64  `json:"realized_pnl_twd"`
	FeeTWD         *float64  `json:"fee_twd"`
	Status         string    `json:"status"`
	At             time.Time `json:"at"`
	CycleID        string    `json:"cycle_id"`
	Source         string    `json:"source"`
	// portfolio marks a trade projected from the Portfolio ledger.
	portfolio bool
}

type TradesResponse struct {
	ResponseMeta
	Trades      []TradeView `json:"trades"`
	TotalTrades int         `json:"total_trades"`
}

type PNLResponse struct {
	ResponseMeta
	TodayRealizedPNLTWD      *float64   `json:"today_realized_pnl_twd"`
	CumulativeRealizedPNLTWD *float64   `json:"cumulative_realized_pnl_twd"`
	TodayFeesTWD             *float64   `json:"today_fees_twd"`
	CumulativeFeesTWD        *float64   `json:"cumulative_fees_twd"`
	TodayNetPNLTWD           *float64   `json:"today_net_pnl_twd"`
	CumulativePNLTWD         *float64   `json:"cumulative_pnl_twd"`
	CurrentUnrealizedPNLTWD  *float64   `json:"current_unrealized_pnl_twd"`
	AsOf                     *time.Time `json:"as_of"`
	EvidenceStatus           string     `json:"evidence_status"`
	EvidenceMessage          string     `json:"evidence_message"`
	Source                   string     `json:"source"`
}

type TimelineStage string

const (
	StagePreparation TimelineStage = "preparation"
	StageRuntime     TimelineStage = "runtime"
	StageDecision    TimelineStage = "decision"
	StageGapCheck    TimelineStage = "gap_check"
	StageRisk        TimelineStage = "risk"
	StageOrder       TimelineStage = "order"
	StageFill        TimelineStage = "fill"
	StageExit        TimelineStage = "exit"
	StageEOD         TimelineStage = "eod"
	StageReconcile   TimelineStage = "reconcile"
)

var ExpectedTimelineStages = []TimelineStage{
	StagePreparation, StageDecision, StageGapCheck, StageRisk, StageOrder,
	StageFill, StageExit, StageEOD, StageReconcile,
}

type TimelineEvent struct {
	ID            string        `json:"id"`
	Stage         TimelineStage `json:"stage"`
	Source        string        `json:"source"`
	OriginalStage string        `json:"original_stage,omitempty"`
	CycleID       string        `json:"cycle_id"`
	Status        string        `json:"status"`
	ErrorCode     string        `json:"error_code,omitempty"`
	At            time.Time     `json:"at"`
}

type TimelineResponse struct {
	ResponseMeta
	ExpectedStages []TimelineStage `json:"expected_stages"`
	MissingStages  []TimelineStage `json:"missing_stages"`
	Events         []TimelineEvent `json:"events"`
}

type SystemState string

const (
	SystemNormal  SystemState = "normal"
	SystemWarning SystemState = "warning"
)

type SystemStatusView struct {
	Status  SystemState `json:"status"`
	Reasons []string    `json:"reasons"`
}

type SystemStatusResponse struct {
	ResponseMeta
	SystemStatusView
}

// Handler returns a GET-only HTTP handler for a DashboardReadModel. It has
// no write route and never accepts a mode override; mode is fixed by the
// DashboardReadModel adapter.
func Handler(query DashboardReadModel) http.Handler { return newHandler(query) }

// NewHandler is an explicit constructor alias for callers that prefer the
// conventional New* naming at the HTTP seam.
func NewHandler(query DashboardReadModel) http.Handler { return Handler(query) }
