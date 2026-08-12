// Package paperentry is the registered daily Agent-to-Go Paper entry.  The
// caller supplies only the active Context, Regime, immutable strategy config
// mapping, and the Agent's explicit choice.  It cannot supply an Assessment,
// Lease, or Signal set.
package paperentry

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperselection"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	traderuntime "github.com/hauwei1108/ai-quant-lab/internal/runtime"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimeintegration"
	"github.com/hauwei1108/ai-quant-lab/internal/strategycatalog"
	"github.com/hauwei1108/ai-quant-lab/internal/strategypapereval"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

var (
	ErrInvalidInput  = errors.New("daily Paper input invalid")
	ErrNotConfigured = errors.New("daily Paper production entry not configured")
)

type Configuration struct {
	StrategyID          string `json:"strategy_id"`
	StrategyVersion     string `json:"strategy_version"`
	DefinitionPath      string `json:"definition_path"`
	ConfigPath          string `json:"config_path"`
	MarketRegimePath    string `json:"market_regime_path"`
	SessionEvidencePath string `json:"session_evidence_path,omitempty"`
}

// DailyInput intentionally has no assessment, lease, signal, or order fields.
// Those values are created only after the selector evaluates the current
// catalog. Context and Regime digests bind the exact JSON supplied to this
// process.
type DailyInput struct {
	SchemaVersion  int                             `json:"paper_daily_schema_version"`
	CycleID        string                          `json:"cycle_id"`
	At             time.Time                       `json:"at"`
	Context        papercontract.TaskContext       `json:"task_context"`
	ContextSHA256  string                          `json:"task_context_sha256"`
	Regime         papercontract.MarketRegime      `json:"market_regime"`
	RegimeSHA256   string                          `json:"market_regime_sha256"`
	Contract       papercontract.Contract          `json:"contract"`
	Configurations []Configuration                 `json:"strategy_configurations"`
	AgentDecision  *traderuntime.PortfolioDecision `json:"agent_decision"`
	Execution      *ExecutionInput                 `json:"execution,omitempty"`
}

type ExecutionInput struct {
	RiskEvidence      papercontract.Evidence `json:"risk_evidence"`
	EntryMarket       MarketInput            `json:"entry_market"`
	ExitMarket        MarketInput            `json:"exit_market"`
	ProtectiveStopTWD float64                `json:"protective_stop_twd"`
}

type MarketInput struct {
	EvidenceID string    `json:"evidence_id"`
	Contract   string    `json:"contract,omitempty"`
	Session    string    `json:"session"`
	ObservedAt time.Time `json:"observed_at"`
	Open       float64   `json:"open"`
	Low        float64   `json:"low"`
	High       float64   `json:"high"`
	Close      float64   `json:"close"`
	Completed  bool      `json:"completed"`
}

type Journal interface {
	traderuntime.PaperCycleJournalPort
	traderuntime.TMFJournalPort
	traderuntime.AgentDecisionJournalPort
}

type Dependencies struct {
	Selector    *paperselection.Selector
	Market      traderuntime.MarketSnapshotPort
	OpenJournal func(string) (Journal, error)
}

type Result struct {
	Assessment paperselection.Assessment      `json:"assessment"`
	Decision   traderuntime.PortfolioDecision `json:"decision"`
	RequestID  string                         `json:"request_id"`
	Cycle      paperruntime.PaperCycleResult  `json:"cycle"`
}

func NewRunner(dependencies Dependencies) (*Runner, error) {
	if dependencies.Selector == nil || dependencies.Market == nil || dependencies.OpenJournal == nil {
		return nil, ErrNotConfigured
	}
	return &Runner{dependencies: dependencies}, nil
}

type Runner struct{ dependencies Dependencies }

func (r *Runner) Run(ctx context.Context, input DailyInput) (Result, error) {
	if ctx == nil || r == nil || r.dependencies.Selector == nil || r.dependencies.Market == nil || r.dependencies.OpenJournal == nil {
		return Result{}, ErrInvalidInput
	}
	if err := validateInput(input); err != nil {
		return Result{}, err
	}
	date, _ := papercontract.DateAt(input.At)
	if digest, err := papercontract.Digest(input.Context); err != nil || digest != strings.ToLower(input.ContextSHA256) {
		return Result{}, fmt.Errorf("%w: Task Context digest", ErrInvalidInput)
	}
	if digest, err := papercontract.Digest(input.Regime); err != nil || digest != strings.ToLower(input.RegimeSHA256) {
		return Result{}, fmt.Errorf("%w: Market Regime digest", ErrInvalidInput)
	}
	if err := papercontract.ValidateTaskContext(input.Context, "TMF", "day", date); err != nil {
		return Result{}, err
	}
	if err := papercontract.ValidateRegime(input.Regime, "TMF", "day", date); err != nil {
		return Result{}, err
	}
	if err := papercontract.ValidateContract(input.Contract, "TMF", "day"); err != nil {
		return Result{}, err
	}
	if input.AgentDecision == nil {
		return Result{}, fmt.Errorf("%w: Agent decision required", ErrInvalidInput)
	}
	frame, err := r.dependencies.Market.Snapshot(ctx, policylease.Lease{Session: policylease.SessionDay})
	if err != nil {
		return Result{}, fmt.Errorf("%w: market unavailable", ErrInvalidInput)
	}
	assessment, err := r.dependencies.Selector.Assess(ctx, paperselection.AssessmentRequest{CycleID: input.CycleID, At: input.At, Market: frame, Context: input.Context, Regime: input.Regime, Contract: input.Contract})
	if err != nil {
		return Result{}, err
	}
	request, err := r.dependencies.Selector.BuildLocalPaperRequest(assessment, *input.AgentDecision)
	if err != nil {
		return Result{}, err
	}
	journal, err := r.dependencies.OpenJournal(input.CycleID)
	if err != nil || journal == nil {
		if err != nil {
			return Result{}, err
		}
		return Result{}, ErrInvalidInput
	}
	if _, err := journal.JournalAgentDecision(ctx, traderuntime.AgentDecisionJournalInput{
		CycleID: input.CycleID, At: input.At, RequestID: request.RequestID,
		AssessmentDigest: request.AssessmentDigest, ContextDigest: request.ContextDigest,
		Decision: *input.AgentDecision,
	}); err != nil {
		return Result{}, err
	}
	bindings, err := bindingsFor(input, assessment, request)
	if err != nil {
		return Result{}, err
	}
	bound, err := request.BindLocalPaper(bindings)
	if err != nil {
		return Result{}, err
	}
	cycle, err := paperruntime.NewPaperCycle(journal)
	if err != nil {
		return Result{}, err
	}
	cycleResult, err := cycle.Run(ctx, bound)
	return Result{Assessment: assessment, Decision: *input.AgentDecision, RequestID: request.RequestID, Cycle: cycleResult}, err
}

// Production constructs the real read-only Strategy/Market adapters. It does
// not enable Paper, Live, Shioaji, or Automation; the caller still has to pass
// a local Paper binding fixture for an orders rehearsal.
type Production struct {
	root    string
	catalog paperselection.Catalog
	data    marketdata.Data
	source  runtimeintegration.PaperEvaluationSource
	store   *opsruntime.Store
}

func NewProduction(ctx context.Context, root, dbPath string) (*Production, error) {
	if ctx == nil || strings.TrimSpace(root) == "" || strings.TrimSpace(dbPath) == "" {
		return nil, ErrNotConfigured
	}
	runner, err := toolclient.NewProductionAdapter(root)
	if err != nil {
		return nil, err
	}
	data, err := marketdata.NewProductionAdapter(runner)
	if err != nil {
		return nil, err
	}
	catalog, err := strategycatalog.NewProductionCatalog(runner)
	if err != nil {
		return nil, err
	}
	source := strategypapereval.NewAdapter(runner)
	store, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		return nil, err
	}
	return &Production{root: root, catalog: catalog, data: data, source: source, store: store}, nil
}

func (p *Production) Close() error {
	if p == nil || p.store == nil {
		return nil
	}
	return p.store.Close()
}

func (p *Production) Run(ctx context.Context, input DailyInput) (Result, error) {
	if p == nil || p.catalog == nil || p.data == nil || p.source == nil || p.store == nil {
		return Result{}, ErrNotConfigured
	}
	configs := make([]runtimeintegration.StrategyConfiguration, 0, len(input.Configurations))
	for _, value := range input.Configurations {
		configs = append(configs, runtimeintegration.StrategyConfiguration{Identity: runtimeintegration.StrategyIdentity{ID: value.StrategyID, Version: value.StrategyVersion, DefinitionPath: value.DefinitionPath}, ConfigPath: value.ConfigPath, MarketRegimePath: value.MarketRegimePath, SessionEvidencePath: value.SessionEvidencePath})
	}
	adapter, err := runtimeintegration.NewPaperAdapter(marketdata.ProductTMF, p.data, p.source, configs)
	if err != nil {
		return Result{}, err
	}
	selector, err := paperselection.NewPaperRuntimeSelector(marketdata.ProductTMF, p.data, p.catalog, p.source, configs)
	if err != nil {
		return Result{}, err
	}
	journalFactory := func(cycleID string) (Journal, error) { return opsruntime.NewLocalPaperJournal(p.store, cycleID) }
	runner, err := NewRunner(Dependencies{Selector: selector, Market: adapter, OpenJournal: journalFactory})
	if err != nil {
		return Result{}, err
	}
	return runner.Run(ctx, input)
}

func RunFile(ctx context.Context, root, dbPath, inputPath string, stdout, stderr io.Writer) int {
	content, err := readInput(root, inputPath)
	if err != nil {
		return writeEnvelope(stdout, "", "invalid", nil, errorCode("invalid_daily_input"), 2)
	}
	var input DailyInput
	decoder := json.NewDecoder(strings.NewReader(string(content)))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&input); err != nil {
		return writeEnvelope(stdout, "", "invalid", nil, errorCode("invalid_daily_input"), 2)
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return writeEnvelope(stdout, input.CycleID, "invalid", nil, errorCode("invalid_daily_input"), 2)
	}
	production, err := NewProduction(ctx, root, resolveDB(root, dbPath))
	if err != nil {
		fmt.Fprintln(stderr, "daily Paper production entry unavailable")
		return writeEnvelope(stdout, input.CycleID, "failed", nil, errorCode("entry_unavailable"), 1)
	}
	defer production.Close()
	result, err := production.Run(ctx, input)
	if err != nil {
		fmt.Fprintln(stderr, "daily Paper fail closed")
		return writeEnvelope(stdout, input.CycleID, "failed", result, errorCode("paper_failed"), 1)
	}
	if result.Cycle.Runtime.Outcome == "risk_rejected" {
		return writeEnvelope(stdout, input.CycleID, "rejected", result, errorCode("risk_rejected"), 5)
	}
	return writeEnvelope(stdout, input.CycleID, "ok", result, nil, 0)
}

func validateInput(input DailyInput) error {
	if input.SchemaVersion != 1 || strings.TrimSpace(input.CycleID) == "" || input.At.IsZero() || input.ContextSHA256 == "" || input.RegimeSHA256 == "" {
		return ErrInvalidInput
	}
	return nil
}

func bindingsFor(input DailyInput, assessment paperselection.Assessment, request paperselection.LocalPaperRequest) (paperselection.LocalPaperBindings, error) {
	bindings := paperselection.LocalPaperBindings{Market: staticMarket{frame: assessment.Market}}
	if request.Decision.Decision == papercontract.DecisionCash {
		return bindings, nil
	}
	if input.Execution == nil {
		return paperselection.LocalPaperBindings{}, fmt.Errorf("%w: order execution fixture missing", ErrInvalidInput)
	}
	entry, err := marketFromInput(input.Execution.EntryMarket)
	if err != nil {
		return paperselection.LocalPaperBindings{}, err
	}
	exit, err := marketFromInput(input.Execution.ExitMarket)
	if err != nil {
		return paperselection.LocalPaperBindings{}, err
	}
	evidence, err := paperrisk.NewEvidenceIdentity(input.Execution.RiskEvidence.Type, input.Execution.RiskEvidence.Path, input.Execution.RiskEvidence.SHA256)
	if err != nil {
		return paperselection.LocalPaperBindings{}, err
	}
	selected := request.Signals[0]
	side := paperrisk.OrderSideBuy
	if selected.Direction < 0 {
		side = paperrisk.OrderSideSell
	}
	if !finitePositive(input.Execution.ProtectiveStopTWD) || entry.Close <= 0 {
		return paperselection.LocalPaperBindings{}, ErrInvalidInput
	}
	plannedLoss := math.Abs(entry.Close-input.Execution.ProtectiveStopTWD)*paperrisk.TMFPointValueTWD + paperrisk.TMFRoundTripCostsTWD
	status := "experimental_paper"
	for _, candidate := range assessment.Candidates {
		if candidate.Ref.StrategyID == selected.StrategyID && candidate.Ref.Version == selected.StrategyVersion {
			status = candidate.Stage
		}
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(input.Context.TaskID), Mode: "paper", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(selected.StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(selected.StrategyVersion), StrategyStatus: paperrisk.TMFStrategyStatus(status)}
	bindingRisk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: input.At.Add(-time.Minute), EquityTWD: paperrisk.TMFCapitalTWD, AccountHighWaterTWD: paperrisk.TMFCapitalTWD, AvailableMarginTWD: paperrisk.TMFCapitalTWD}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: side, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: plannedLoss, EntryPriceTWD: entry.Close, ProtectiveStopTWD: input.Execution.ProtectiveStopTWD, PointValueTWD: paperrisk.TMFPointValueTWD, CostsTWD: paperrisk.TMFRoundTripCostsTWD, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD}, EvaluatedAt: input.At, Evidence: evidence}
	bindings.Risk, bindings.EntryMarket, bindings.ExitMarket, bindings.ProtectiveStopTWD = bindingRisk, entry, exit, input.Execution.ProtectiveStopTWD
	return bindings, nil
}

func marketFromInput(input MarketInput) (paperbroker.TMFMarketSummary, error) {
	if strings.TrimSpace(input.EvidenceID) == "" || input.Session != "day" || input.ObservedAt.IsZero() || !finitePositive(input.Open) || !finitePositive(input.Low) || !finitePositive(input.High) || !finitePositive(input.Close) || !input.Completed || input.High < input.Low || input.Close < input.Low || input.Close > input.High {
		return paperbroker.TMFMarketSummary{}, ErrInvalidInput
	}
	return paperbroker.TMFMarketSummary{EvidenceID: input.EvidenceID, Contract: input.Contract, Session: paperbroker.TMFSessionDay, ObservedAt: input.ObservedAt, Open: input.Open, Low: input.Low, High: input.High, Close: input.Close, Completed: input.Completed}, nil
}

type staticMarket struct{ frame traderuntime.MarketFrame }

func (s staticMarket) Snapshot(context.Context, policylease.Lease) (traderuntime.MarketFrame, error) {
	return s.frame, nil
}

func readInput(root, value string) ([]byte, error) {
	path := value
	if !filepath.IsAbs(path) {
		path = filepath.Join(root, path)
	}
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil {
		return nil, err
	}
	rootResolved, err := filepath.EvalSymlinks(root)
	if err != nil {
		return nil, err
	}
	relative, err := filepath.Rel(rootResolved, resolved)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) {
		return nil, ErrInvalidInput
	}
	return os.ReadFile(resolved)
}

func resolveDB(root, value string) string {
	if filepath.IsAbs(value) {
		return value
	}
	return filepath.Join(root, value)
}
func finitePositive(value float64) bool {
	return !math.IsNaN(value) && !math.IsInf(value, 0) && value > 0
}
func errorCode(code string) map[string]string { return map[string]string{"code": code} }

func writeEnvelope(stdout io.Writer, runID, status string, data any, failure any, exitCode int) int {
	if runID == "" {
		runID = "paper-invalid"
	}
	envelope := contract.NewEnvelope(contract.EnvelopeInput{Tool: "paper", Command: "daily", RunID: runID, Timestamp: time.Now().UTC().Format(time.RFC3339), Status: status, Data: data, Evidence: []map[string]any{}, Warnings: []any{}, Error: failure})
	encoded, err := json.Marshal(envelope)
	if err != nil {
		return 1
	}
	_, _ = stdout.Write(append(encoded, '\n'))
	return exitCode
}
