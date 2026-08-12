// quant-runtime owns offline rehearsal and bounded local Paper execution. It
// has no Live mode and no formal broker adapter.
package main

import (
	"bytes"
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"math"
	"os"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cli"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/integratedruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
	"github.com/hauwei1108/ai-quant-lab/internal/paperruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

const rejectedExitCode = 5
const invalidTimestamp = "1970-01-01T00:00:00Z"
const invalidRunIDFallback = "invalid-4f53cda18c2baa0c0354bb5f"
const foreignPositioningStrategyID = runtime.ForeignPositioningStrategyID

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	command, inputPath, outputPath, ok := parseArguments(arguments)
	if !ok {
		return writeEnvelope(stdout, cli.UsageError, command, "", "", "invalid", nil, nil, errorValue("invalid_arguments"))
	}
	if command == "run-integrated" {
		return runIntegrated(inputPath, outputPath, stdout, stderr)
	}
	if command == "run-paper" {
		return runPaper(inputPath, outputPath, stdout, stderr)
	}
	if command == "review-paper" {
		return reviewPaper(inputPath, outputPath, stdout, stderr)
	}
	return runReplay(inputPath, outputPath, stdout, stderr)
}

func runReplay(inputPath, outputPath string, stdout, stderr io.Writer) int {
	resolvedOutput, err := runtime.ResolveOfflineEvidencePath(outputPath)
	if err != nil {
		fmt.Fprintln(stderr, "輸出路徑遭拒絕")
		return writeEnvelope(stdout, cli.UsageError, "run", "", "", "invalid", nil, nil, errorValue("output_path_rejected"))
	}
	content, err := os.ReadFile(inputPath)
	if err != nil {
		fmt.Fprintln(stderr, "無法讀取輸入檔")
		return writeEnvelope(stdout, cli.UsageError, "run", "", "", "invalid", nil, nil, errorValue("invalid_fixture"))
	}
	fixture, err := decodeFixture(content)
	if err != nil {
		fmt.Fprintln(stderr, "輸入檔不是有效的離線 replay fixture")
		return writeEnvelope(stdout, cli.UsageError, "run", "", "", "invalid", nil, nil, errorValue("invalid_fixture"))
	}
	if _, err := policylease.DecodeStrict(fixture.LeaseJSON); err != nil {
		fmt.Fprintln(stderr, "policy lease 不符合嚴格 JSON 契約")
		return writeEnvelope(stdout, cli.UsageError, "run", fixture.CycleID, fixture.Timestamp, "invalid", nil, nil, errorValue("invalid_fixture"))
	}
	replay := runtime.NewReplayAdapter(runtime.ReplayConfig{Market: fixture.Market, Signals: fixture.Signals, Risk: fixture.Risk, Receipt: fixture.Receipt, Reconciliation: fixture.Reconciliation})
	result, err := runtime.Run(contextBackground{}, runtime.RunInput{CycleID: fixture.CycleID, At: fixture.At, LeaseJSON: fixture.LeaseJSON, EvidencePath: resolvedOutput, Ports: replay.Ports(), Evidence: runtime.ImmutableEvidencePublisher{}})
	if err != nil {
		fmt.Fprintln(stderr, "離線 runtime 執行失敗")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run", fixture.CycleID, fixture.Timestamp, "failed", result, nil, errorValue("runtime_failed"))
	}
	if result.Outcome == "risk_rejected" {
		return writeEnvelope(stdout, func(payload any) cli.Result { return cli.Result{Payload: payload, ExitCode: rejectedExitCode} }, "run", fixture.CycleID, fixture.Timestamp, "rejected", result, envelopeEvidence(result), errorValue("risk_rejected"))
	}
	return writeEnvelope(stdout, cli.Success, "run", fixture.CycleID, fixture.Timestamp, "ok", result, envelopeEvidence(result), nil)
}

// contextBackground 是無時鐘、不可取消的 context，避免 CLI 隱含外部時間來源。
type contextBackground struct{}

func (contextBackground) Deadline() (time.Time, bool) { return time.Time{}, false }
func (contextBackground) Done() <-chan struct{}       { return nil }
func (contextBackground) Err() error                  { return nil }
func (contextBackground) Value(any) any               { return nil }

func writeEnvelope(stdout io.Writer, factory func(any) cli.Result, command, runID, timestamp, status string, data any, evidence []map[string]any, failure any) int {
	if runID == "" {
		runID = newInvalidRunID()
	}
	if timestamp == "" {
		timestamp = invalidTimestamp
	}
	if evidence == nil {
		evidence = []map[string]any{}
	}
	envelope := contract.NewEnvelope(contract.EnvelopeInput{Tool: "quant-runtime", Command: command, RunID: runID, Timestamp: timestamp, Status: status, Data: data, Evidence: evidence, Warnings: []any{}, Error: failure})
	if err := cli.WriteJSON(stdout, factory(envelope)); err != nil {
		return cli.RuntimeFailureExitCode
	}
	return factory(envelope).ExitCode
}

func newInvalidRunID() string {
	var value [16]byte
	if _, err := rand.Read(value[:]); err != nil {
		return invalidRunIDFallback
	}
	return "invalid-" + hex.EncodeToString(value[:])
}

func envelopeEvidence(result runtime.RunResult) []map[string]any {
	if result.Evidence.Path == "" || result.Evidence.SHA256 == "" {
		return []map[string]any{}
	}
	return []map[string]any{{"path": result.Evidence.Path, "sha256": result.Evidence.SHA256, "replayed": result.Evidence.Replayed}}
}

func errorValue(code string) map[string]string { return map[string]string{"code": code} }

func parseArguments(arguments []string) (string, string, string, bool) {
	command := "run"
	if len(arguments) > 0 && arguments[0] == "run-integrated" {
		command = "run-integrated"
	}
	if len(arguments) > 0 && arguments[0] == "run-paper" {
		command = "run-paper"
		if len(arguments) == 3 && arguments[1] == "--input" && arguments[2] != "" {
			return command, arguments[2], "workspace/runtime/ai-quant-lab.sqlite3", true
		}
		if len(arguments) == 5 && arguments[1] == "--input" && arguments[2] != "" && arguments[3] == "--db" && arguments[4] != "" {
			return command, arguments[2], arguments[4], true
		}
		return command, "", "", false
	}
	if len(arguments) > 0 && arguments[0] == "review-paper" {
		command = "review-paper"
		if len(arguments) == 3 && arguments[1] == "--cycle-id" && arguments[2] != "" {
			return command, arguments[2], "workspace/runtime/ai-quant-lab.sqlite3", true
		}
		if len(arguments) == 5 && arguments[1] == "--cycle-id" && arguments[2] != "" && arguments[3] == "--db" && arguments[4] != "" {
			return command, arguments[2], arguments[4], true
		}
		return command, "", "", false
	}
	if len(arguments) != 5 || (command != "run" && command != "run-integrated") || arguments[0] != command || arguments[1] != "--input" || arguments[3] != "--output" || arguments[2] == "" || arguments[4] == "" {
		return command, "", "", false
	}
	return command, arguments[2], arguments[4], true
}

func reviewPaper(cycleID, dbPath string, stdout, stderr io.Writer) int {
	store, err := opsruntime.Open(contextBackground{}, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		fmt.Fprintln(stderr, "Runtime SQLite 無法使用")
		return writeEnvelope(stdout, cli.RuntimeFailure, "review-paper", cycleID, "", "failed", nil, nil, errorValue("sqlite_unavailable"))
	}
	defer store.Close()
	evidence, err := store.PaperCycleEvidence(contextBackground{}, cycleID)
	if err != nil {
		fmt.Fprintln(stderr, "Paper cycle evidence 不存在或無效")
		return writeEnvelope(stdout, cli.RuntimeFailure, "review-paper", cycleID, "", "failed", nil, nil, errorValue("evidence_unavailable"))
	}
	refs := []map[string]any{{"path": "sqlite://runtime_events/paper-cycle-" + digestForCLI(cycleID), "sha256": evidence.SHA256, "replayed": false}}
	return writeEnvelope(stdout, cli.Success, "review-paper", cycleID, evidence.CreatedAt.Format(time.RFC3339), "ok", evidence, refs, nil)
}

func digestForCLI(value string) string {
	digest := sha256.Sum256([]byte(value))
	return hex.EncodeToString(digest[:])[:32]
}

func runPaper(inputPath, dbPath string, stdout, stderr io.Writer) int {
	content, err := os.ReadFile(inputPath)
	if err != nil {
		fmt.Fprintln(stderr, "無法讀取 local Paper manifest")
		return writeEnvelope(stdout, cli.UsageError, "run-paper", "", "", "invalid", nil, nil, errorValue("invalid_manifest"))
	}
	manifest, err := decodePaperFixture(content)
	if err != nil {
		fmt.Fprintln(stderr, "local Paper manifest 無效")
		return writeEnvelope(stdout, cli.UsageError, "run-paper", "", "", "invalid", nil, nil, errorValue("invalid_manifest"))
	}
	store, err := opsruntime.Open(contextBackground{}, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		fmt.Fprintln(stderr, "Runtime SQLite 無法使用")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-paper", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("sqlite_unavailable"))
	}
	defer store.Close()
	journal, err := opsruntime.NewLocalPaperJournal(store, manifest.CycleID)
	if err != nil {
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-paper", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	cycle, err := paperruntime.NewPaperCycle(journal)
	if err != nil {
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-paper", manifest.CycleID, manifest.Timestamp, "failed", nil, nil, errorValue("runtime_failed"))
	}
	result, err := cycle.Run(contextBackground{}, paperruntime.PaperCycleRequest{CycleID: manifest.CycleID, At: manifest.At, LeaseJSON: manifest.LeaseJSON, PortfolioDecision: manifest.PortfolioDecision, Market: paperMarketPort{frame: manifest.Market}, Signals: paperSignalPort{signals: manifest.Signals, entry: manifest.EntryMarket, at: manifest.At}, Risk: manifest.Risk, EntryMarket: manifest.EntryMarket, ExitMarket: manifest.ExitMarket, ProtectiveStopTWD: manifest.ProtectiveStopTWD})
	if err != nil {
		fmt.Fprintln(stderr, "local Paper cycle fail closed")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-paper", manifest.CycleID, manifest.Timestamp, "failed", result, paperEnvelopeEvidence(result), errorValue("runtime_failed"))
	}
	if result.Runtime.Outcome == "risk_rejected" {
		return writeEnvelope(stdout, func(payload any) cli.Result { return cli.Result{Payload: payload, ExitCode: rejectedExitCode} }, "run-paper", manifest.CycleID, manifest.Timestamp, "rejected", result, paperEnvelopeEvidence(result), errorValue("risk_rejected"))
	}
	return writeEnvelope(stdout, cli.Success, "run-paper", manifest.CycleID, manifest.Timestamp, "ok", result, paperEnvelopeEvidence(result), nil)
}

func paperEnvelopeEvidence(result paperruntime.PaperCycleResult) []map[string]any {
	if result.SQLiteEvidence.Path == "" || result.SQLiteEvidence.SHA256 == "" {
		return []map[string]any{}
	}
	return []map[string]any{{"path": result.SQLiteEvidence.Path, "sha256": result.SQLiteEvidence.SHA256, "replayed": result.SQLiteEvidence.Replayed}}
}

func runIntegrated(inputPath, outputPath string, stdout, stderr io.Writer) int {
	root, err := os.Getwd()
	if err != nil {
		fmt.Fprintln(stderr, "無法取得 Repository root")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", "", "", "failed", nil, nil, errorValue("runtime_failed"))
	}
	result, err := integratedruntime.Run(contextBackground{}, integratedruntime.Request{RepositoryRoot: root, InputPath: inputPath, EvidencePath: outputPath})
	if err != nil {
		if errors.Is(err, integratedruntime.ErrOutputPath) {
			fmt.Fprintln(stderr, "輸出路徑遭拒絕")
			return writeEnvelope(stdout, cli.UsageError, "run-integrated", "", "", "invalid", nil, nil, errorValue("output_path_rejected"))
		}
		if errors.Is(err, integratedruntime.ErrInvalidInput) {
			fmt.Fprintln(stderr, "輸入檔不是有效的整合離線 manifest")
			return writeEnvelope(stdout, cli.UsageError, "run-integrated", "", "", "invalid", nil, nil, errorValue("invalid_manifest"))
		}
		fmt.Fprintln(stderr, "整合離線 runtime 執行失敗")
		return writeEnvelope(stdout, cli.RuntimeFailure, "run-integrated", result.Cycle.CycleID, result.At, "failed", result, nil, errorValue("runtime_failed"))
	}
	if result.Outcome == "risk_rejected" {
		return writeEnvelope(stdout, func(payload any) cli.Result { return cli.Result{Payload: payload, ExitCode: rejectedExitCode} }, "run-integrated", result.Cycle.CycleID, result.At, "rejected", result, envelopeEvidence(result), errorValue("risk_rejected"))
	}
	return writeEnvelope(stdout, cli.Success, "run-integrated", result.Cycle.CycleID, result.At, "ok", result, envelopeEvidence(result), nil)
}

type fixture struct {
	CycleID        string
	Timestamp      string
	At             time.Time
	LeaseJSON      []byte
	Market         runtime.MarketFrame
	Signals        []runtime.StrategySignal
	Risk           runtime.RiskDecision
	Receipt        runtime.ExecutionReceipt
	Reconciliation runtime.ReconciliationResult
}

type rawFixture struct {
	CycleID                 *string                     `json:"cycle_id"`
	At                      *string                     `json:"at"`
	PolicyLease             json.RawMessage             `json:"policy_lease"`
	Market                  *rawMarket                  `json:"market"`
	StrategySignals         *[]rawSignal                `json:"strategy_signals"`
	RiskDecision            *rawRiskDecision            `json:"risk_decision"`
	SimulatedReceipt        *rawSimulatedReceipt        `json:"simulated_receipt"`
	SimulatedReconciliation *rawSimulatedReconciliation `json:"simulated_reconciliation"`
}
type rawMarket struct {
	FrameID *string `json:"frame_id"`
	Session *string `json:"session"`
}
type rawSignal struct {
	StrategyID      *string             `json:"strategy_id"`
	StrategyVersion *string             `json:"strategy_version"`
	Direction       *int                `json:"direction"`
	OpeningGapGuard *rawOpeningGapGuard `json:"opening_gap_guard"`
}

type rawOpeningGapGuard struct {
	ExecutionDate               *string  `json:"execution_date"`
	Contract                    *string  `json:"contract"`
	PriorClose                  *float64 `json:"prior_close"`
	MaximumDirectionalGapReturn *float64 `json:"maximum_directional_gap_return"`
}
type rawRiskDecision struct {
	Allowed    *bool   `json:"allowed"`
	ReasonCode *string `json:"reason_code"`
}
type rawSimulatedReceipt struct {
	OrderID         *string `json:"order_id"`
	Target          *int    `json:"target"`
	FilledContracts *int    `json:"filled_contracts"`
	ReasonCode      *string `json:"reason_code"`
}
type rawSimulatedReconciliation struct {
	ActualPosition *int    `json:"actual_position"`
	Reconciled     *bool   `json:"reconciled"`
	ReasonCode     *string `json:"reason_code"`
}

func decodeFixture(content []byte) (fixture, error) {
	var raw rawFixture
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return fixture{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return fixture{}, errors.New("trailing JSON")
	}
	if raw.CycleID == nil || raw.At == nil || len(raw.PolicyLease) == 0 || raw.Market == nil || raw.StrategySignals == nil || raw.RiskDecision == nil || raw.SimulatedReceipt == nil || raw.SimulatedReconciliation == nil {
		return fixture{}, errors.New("missing fixture field")
	}
	if raw.Market.FrameID == nil || raw.Market.Session == nil || raw.RiskDecision.Allowed == nil || raw.RiskDecision.ReasonCode == nil || raw.SimulatedReceipt.OrderID == nil || raw.SimulatedReceipt.Target == nil || raw.SimulatedReceipt.FilledContracts == nil || raw.SimulatedReceipt.ReasonCode == nil || raw.SimulatedReconciliation.ActualPosition == nil || raw.SimulatedReconciliation.Reconciled == nil || raw.SimulatedReconciliation.ReasonCode == nil {
		return fixture{}, errors.New("missing nested fixture field")
	}
	at, err := time.Parse(time.RFC3339, *raw.At)
	if err != nil {
		return fixture{}, err
	}
	signals := make([]runtime.StrategySignal, 0, len(*raw.StrategySignals))
	for _, signal := range *raw.StrategySignals {
		if signal.StrategyID == nil || signal.StrategyVersion == nil || signal.Direction == nil {
			return fixture{}, errors.New("missing signal field")
		}
		signals = append(signals, runtime.StrategySignal{StrategyID: *signal.StrategyID, StrategyVersion: *signal.StrategyVersion, Direction: *signal.Direction})
	}
	return fixture{CycleID: *raw.CycleID, Timestamp: *raw.At, At: at, LeaseJSON: append([]byte(nil), raw.PolicyLease...), Market: runtime.MarketFrame{FrameID: *raw.Market.FrameID, Session: *raw.Market.Session}, Signals: signals, Risk: runtime.RiskDecision{Allowed: *raw.RiskDecision.Allowed, ReasonCode: *raw.RiskDecision.ReasonCode}, Receipt: runtime.ExecutionReceipt{OrderID: *raw.SimulatedReceipt.OrderID, Target: *raw.SimulatedReceipt.Target, FilledContracts: *raw.SimulatedReceipt.FilledContracts, ReasonCode: *raw.SimulatedReceipt.ReasonCode}, Reconciliation: runtime.ReconciliationResult{ActualPosition: *raw.SimulatedReconciliation.ActualPosition, Reconciled: *raw.SimulatedReconciliation.Reconciled, ReasonCode: *raw.SimulatedReconciliation.ReasonCode}}, nil
}

type paperFixture struct {
	CycleID           string
	Timestamp         string
	At                time.Time
	LeaseJSON         []byte
	PortfolioDecision *runtime.PortfolioDecision
	Market            runtime.MarketFrame
	Signals           []runtime.StrategySignal
	Risk              paperrisk.TMFPolicy13Request
	EntryMarket       paperbroker.TMFMarketSummary
	ExitMarket        paperbroker.TMFMarketSummary
	ProtectiveStopTWD float64
}

type rawPaperFixture struct {
	CycleID           *string               `json:"cycle_id"`
	At                *string               `json:"at"`
	PolicyLease       json.RawMessage       `json:"policy_lease"`
	PortfolioDecision *rawPortfolioDecision `json:"portfolio_decision"`
	Market            *rawMarket            `json:"market"`
	StrategySignals   *[]rawSignal          `json:"strategy_signals"`
	Risk              *rawPaperRisk         `json:"risk"`
	Broker            *rawPaperBroker       `json:"broker"`
}

type rawPortfolioDecision struct {
	Decision        *string `json:"decision"`
	StrategyID      *string `json:"strategy_id"`
	StrategyVersion *string `json:"strategy_version"`
	Rationale       *string `json:"rationale"`
}

type rawPaperBroker struct {
	EntryMarket       *rawPaperTMFMarket `json:"entry_market"`
	ExitMarket        *rawPaperTMFMarket `json:"exit_market"`
	ProtectiveStopTWD *float64           `json:"protective_stop_twd"`
}

type rawPaperTMFMarket struct {
	EvidenceID *string  `json:"evidence_id"`
	Contract   *string  `json:"contract"`
	Session    *string  `json:"session"`
	ObservedAt *string  `json:"observed_at"`
	Open       *float64 `json:"open"`
	Low        *float64 `json:"low"`
	High       *float64 `json:"high"`
	Close      *float64 `json:"close"`
	Completed  *bool    `json:"completed"`
}

type rawPaperRisk struct {
	Evidence *rawPaperEvidence `json:"evidence"`
}

type rawPaperEvidence struct {
	Kind   *string `json:"kind"`
	Path   *string `json:"path"`
	SHA256 *string `json:"sha256"`
}

func decodePaperFixture(content []byte) (paperFixture, error) {
	var raw rawPaperFixture
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return paperFixture{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return paperFixture{}, errors.New("trailing JSON")
	}
	if raw.CycleID == nil || raw.At == nil || len(raw.PolicyLease) == 0 || raw.Market == nil || raw.StrategySignals == nil || raw.Market.FrameID == nil || raw.Market.Session == nil {
		return paperFixture{}, errors.New("missing paper manifest field")
	}
	if *raw.CycleID == "" || *raw.Market.FrameID == "" || *raw.Market.Session != "day" {
		return paperFixture{}, errors.New("invalid paper manifest value")
	}
	at, err := time.Parse(time.RFC3339, *raw.At)
	if err != nil {
		return paperFixture{}, err
	}
	lease, err := policylease.DecodeStrict(raw.PolicyLease)
	if err != nil || lease.Session != policylease.SessionDay || lease.RiskBudget.MaxContracts < 0 || lease.RiskBudget.MaxContracts > 1 {
		return paperFixture{}, errors.New("local paper lease invalid")
	}
	signals := make([]runtime.StrategySignal, 0, len(*raw.StrategySignals))
	for _, signal := range *raw.StrategySignals {
		if signal.StrategyID == nil || signal.StrategyVersion == nil || signal.Direction == nil {
			return paperFixture{}, errors.New("missing paper signal field")
		}
		decoded := runtime.StrategySignal{StrategyID: *signal.StrategyID, StrategyVersion: *signal.StrategyVersion, Direction: *signal.Direction}
		if signal.OpeningGapGuard != nil {
			guard := signal.OpeningGapGuard
			if guard.ExecutionDate == nil || guard.Contract == nil || guard.PriorClose == nil || guard.MaximumDirectionalGapReturn == nil {
				return paperFixture{}, errors.New("missing opening gap guard field")
			}
			decoded.OpeningGapGuard = &runtime.OpeningGapGuard{ExecutionDate: *guard.ExecutionDate, Contract: *guard.Contract, PriorClose: *guard.PriorClose, MaximumDirectionalGapReturn: *guard.MaximumDirectionalGapReturn}
		}
		if decoded.StrategyID == foreignPositioningStrategyID && decoded.Direction != 0 && decoded.OpeningGapGuard == nil {
			return paperFixture{}, errors.New("foreign positioning entry requires opening gap guard")
		}
		signals = append(signals, decoded)
	}
	decision, err := decodePaperDecision(raw.PortfolioDecision, lease, signals)
	if err != nil {
		return paperFixture{}, err
	}
	if lease.NoTrade {
		if lease.RiskBudget.MaxContracts != 0 || len(lease.StrategyAllocations) != 0 || len(signals) != 0 {
			return paperFixture{}, errors.New("cash local Paper lease must have no allocations or signals")
		}
		return paperFixture{CycleID: *raw.CycleID, Timestamp: *raw.At, At: at, LeaseJSON: append([]byte(nil), raw.PolicyLease...), PortfolioDecision: decision, Market: runtime.MarketFrame{FrameID: *raw.Market.FrameID, Product: "TMF", Session: *raw.Market.Session}, Signals: []runtime.StrategySignal{}}, nil
	}
	if lease.RiskBudget.MaxContracts != 1 || len(lease.StrategyAllocations) != 1 || lease.StrategyAllocations[0].WeightBPS != 10000 {
		return paperFixture{}, errors.New("local paper requires one-contract allocation")
	}
	if raw.Risk == nil || raw.Risk.Evidence == nil || raw.Risk.Evidence.Kind == nil || raw.Risk.Evidence.Path == nil || raw.Risk.Evidence.SHA256 == nil || raw.Broker == nil || raw.Broker.EntryMarket == nil || raw.Broker.ExitMarket == nil || raw.Broker.ProtectiveStopTWD == nil {
		return paperFixture{}, errors.New("missing paper execution field")
	}
	evidence, err := paperrisk.NewEvidenceIdentity(*raw.Risk.Evidence.Kind, *raw.Risk.Evidence.Path, *raw.Risk.Evidence.SHA256)
	if err != nil {
		return paperFixture{}, err
	}
	entry, err := decodePaperMarket(raw.Broker.EntryMarket)
	if err != nil {
		return paperFixture{}, err
	}
	exit, err := decodePaperMarket(raw.Broker.ExitMarket)
	if err != nil {
		return paperFixture{}, err
	}
	if len(signals) != 1 || signals[0].Direction < -1 || signals[0].Direction > 1 {
		return paperFixture{}, errors.New("controlled Paper requires one bounded signal")
	}
	side := paperrisk.OrderSideBuy
	if signals[0].Direction < 0 {
		side = paperrisk.OrderSideSell
	}
	identity := paperrisk.TMFProposalIdentity{TaskID: paperrisk.TMFTaskID(*raw.CycleID), Mode: "paper", Product: "TMF", StrategyID: paperrisk.TMFStrategyID(signals[0].StrategyID), StrategyVersion: paperrisk.TMFStrategyVersion(signals[0].StrategyVersion), StrategyStatus: "experimental_paper"}
	plannedLoss := math.Abs(entry.Close-*raw.Broker.ProtectiveStopTWD)*paperrisk.TMFPointValueTWD + paperrisk.TMFRoundTripCostsTWD
	risk := paperrisk.TMFPolicy13Request{Context: identity, Proposal: identity, Snapshot: paperrisk.TMFAccountSnapshot{SourceTool: "broker", Verified: true, AsOf: at.Add(-time.Minute), EquityTWD: paperrisk.TMFCapitalTWD, AccountHighWaterTWD: paperrisk.TMFCapitalTWD, AvailableMarginTWD: paperrisk.TMFCapitalTWD}, Order: paperrisk.TMFOrder{Session: paperrisk.TMFTradingSessionDay, Quantity: 1, Side: side, PositionEffect: paperrisk.PositionEffectOpen, PlannedLossTWD: plannedLoss, EntryPriceTWD: entry.Close, ProtectiveStopTWD: *raw.Broker.ProtectiveStopTWD, PointValueTWD: paperrisk.TMFPointValueTWD, CostsTWD: paperrisk.TMFRoundTripCostsTWD, EstimatedMarginTWD: paperbroker.TMFEstimatedMarginTWD}, EvaluatedAt: at, Evidence: evidence}
	return paperFixture{CycleID: *raw.CycleID, Timestamp: *raw.At, At: at, LeaseJSON: append([]byte(nil), raw.PolicyLease...), PortfolioDecision: decision, Market: runtime.MarketFrame{FrameID: *raw.Market.FrameID, Product: "TMF", Session: *raw.Market.Session}, Signals: signals, Risk: risk, EntryMarket: entry, ExitMarket: exit, ProtectiveStopTWD: *raw.Broker.ProtectiveStopTWD}, nil
}

func decodePaperDecision(raw *rawPortfolioDecision, lease policylease.Lease, signals []runtime.StrategySignal) (*runtime.PortfolioDecision, error) {
	if raw == nil {
		return nil, nil
	}
	if raw.Decision == nil || raw.Rationale == nil || strings.TrimSpace(*raw.Rationale) == "" || strings.TrimSpace(*raw.Rationale) != *raw.Rationale {
		return nil, errors.New("invalid portfolio decision")
	}
	decision := &runtime.PortfolioDecision{Decision: *raw.Decision, Rationale: *raw.Rationale}
	if raw.StrategyID != nil {
		decision.StrategyID = *raw.StrategyID
	}
	if raw.StrategyVersion != nil {
		decision.StrategyVersion = *raw.StrategyVersion
	}
	switch decision.Decision {
	case "cash":
		if decision.StrategyID != "" || decision.StrategyVersion != "" || !lease.NoTrade {
			return nil, errors.New("cash portfolio decision does not match lease")
		}
	case "orders":
		if decision.StrategyID == "" || decision.StrategyVersion == "" || lease.NoTrade || len(lease.StrategyAllocations) != 1 || len(signals) != 1 {
			return nil, errors.New("orders portfolio decision does not match lease")
		}
		allocation := lease.StrategyAllocations[0]
		if allocation.StrategyID != decision.StrategyID || allocation.StrategyVersion != decision.StrategyVersion || signals[0].StrategyID != decision.StrategyID || signals[0].StrategyVersion != decision.StrategyVersion {
			return nil, errors.New("portfolio decision identity drift")
		}
	default:
		return nil, errors.New("portfolio decision type invalid")
	}
	return decision, nil
}

func decodePaperMarket(raw *rawPaperTMFMarket) (paperbroker.TMFMarketSummary, error) {
	if raw == nil || raw.EvidenceID == nil || raw.Session == nil || raw.ObservedAt == nil || raw.Open == nil || raw.Low == nil || raw.High == nil || raw.Close == nil || raw.Completed == nil || *raw.EvidenceID == "" || *raw.Session != "day" {
		return paperbroker.TMFMarketSummary{}, errors.New("invalid TMF market")
	}
	at, err := time.Parse(time.RFC3339, *raw.ObservedAt)
	if err != nil {
		return paperbroker.TMFMarketSummary{}, err
	}
	contract := ""
	if raw.Contract != nil {
		contract = *raw.Contract
	}
	return paperbroker.TMFMarketSummary{EvidenceID: *raw.EvidenceID, Contract: contract, Session: paperbroker.TMFSessionDay, ObservedAt: at, Open: *raw.Open, Low: *raw.Low, High: *raw.High, Close: *raw.Close, Completed: *raw.Completed}, nil
}

type paperMarketPort struct{ frame runtime.MarketFrame }

func (p paperMarketPort) Snapshot(context.Context, policylease.Lease) (runtime.MarketFrame, error) {
	return p.frame, nil
}

type paperSignalPort struct {
	signals []runtime.StrategySignal
	entry   paperbroker.TMFMarketSummary
	at      time.Time
}

func (p paperSignalPort) Calculate(context.Context, runtime.MarketFrame, []policylease.StrategyAllocation) ([]runtime.StrategySignal, error) {
	return runtime.ApplyOpeningGapGuards(p.signals, runtime.OpeningObservation{Contract: p.entry.Contract, ObservedAt: p.entry.ObservedAt, Open: p.entry.Open, Completed: p.entry.Completed, EvaluatedAt: p.at}), nil
}
