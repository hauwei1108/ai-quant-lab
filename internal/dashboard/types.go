// Package dashboard exposes a read-only observability seam for Paper and Live
// Runtime data. It never exposes a trading, Risk, Broker, or Runtime mutation
// capability.
package dashboard

import (
	"context"
	"net/http"
	"time"
)

const SchemaVersion = 1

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

type ResponseMeta struct {
	SchemaVersion int      `json:"schema_version"`
	Mode          Mode     `json:"mode"`
	TradingDate   string   `json:"trading_date"`
	UnknownFields []string `json:"unknown_fields"`
}

type TodayStatus string

const (
	StatusCash      TodayStatus = "cash"
	StatusLong      TodayStatus = "long"
	StatusShort     TodayStatus = "short"
	StatusHolding   TodayStatus = "holding"
	StatusCompleted TodayStatus = "completed"
)

type TodayResponse struct {
	ResponseMeta
	Status       *TodayStatus     `json:"status"`
	StatusSource string           `json:"status_source"`
	CycleID      string           `json:"cycle_id,omitempty"`
	Decision     *DecisionSummary `json:"decision,omitempty"`
	Position     PositionView     `json:"position"`
	System       SystemStatusView `json:"system_status"`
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
}

type TimelineStage string

const (
	StageDecision  TimelineStage = "decision"
	StageGapCheck  TimelineStage = "gap_check"
	StageRisk      TimelineStage = "risk"
	StageOrder     TimelineStage = "order"
	StageFill      TimelineStage = "fill"
	StageExit      TimelineStage = "exit"
	StageEOD       TimelineStage = "eod"
	StageReconcile TimelineStage = "reconcile"
)

var ExpectedTimelineStages = []TimelineStage{
	StageDecision, StageGapCheck, StageRisk, StageOrder,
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

// Handler returns a GET-only HTTP handler for a Query implementation. It has
// no write route and never accepts a mode override; mode is fixed by Query.
func Handler(query Query) http.Handler { return newHandler(query) }

// NewHandler is an explicit constructor alias for callers that prefer the
// conventional New* naming at the HTTP seam.
func NewHandler(query Query) http.Handler { return Handler(query) }
