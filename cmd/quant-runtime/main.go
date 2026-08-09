// quant-runtime 僅執行離線確定性演練，不提供任何營運、風控或券商能力。
package main

import (
	"bytes"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cli"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/integratedruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/policylease"
	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

const rejectedExitCode = 5
const invalidTimestamp = "1970-01-01T00:00:00Z"
const invalidRunIDFallback = "invalid-4f53cda18c2baa0c0354bb5f"

func main() { os.Exit(run(os.Args[1:], os.Stdout, os.Stderr)) }

func run(arguments []string, stdout, stderr io.Writer) int {
	command, inputPath, outputPath, ok := parseArguments(arguments)
	if !ok {
		return writeEnvelope(stdout, cli.UsageError, command, "", "", "invalid", nil, nil, errorValue("invalid_arguments"))
	}
	if command == "run-integrated" {
		return runIntegrated(inputPath, outputPath, stdout, stderr)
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
	if len(arguments) != 5 || (command != "run" && command != "run-integrated") || arguments[0] != command || arguments[1] != "--input" || arguments[3] != "--output" || arguments[2] == "" || arguments[4] == "" {
		return command, "", "", false
	}
	return command, arguments[2], arguments[4], true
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
	StrategyID      *string `json:"strategy_id"`
	StrategyVersion *string `json:"strategy_version"`
	Direction       *int    `json:"direction"`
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
