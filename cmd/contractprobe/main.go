// contractprobe 以既有唯讀 Strategy 與 Market CLI 契約驗證 Go 相容 Adapter。
package main

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"io"
	"os"
	"strings"
	"sync/atomic"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/cli"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/marketdata"
	"github.com/hauwei1108/ai-quant-lab/internal/strategycatalog"
	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

const (
	contractFailureExitCode = 4
	toolName                = "contractprobe"
)

var (
	randomSource     = io.Reader(rand.Reader)
	loadLocation     = time.LoadLocation
	fallbackSequence atomic.Uint64
)

type operation string

const (
	strategyListOperation  operation = "strategy_list"
	strategyShowOperation  operation = "strategy_show"
	marketStatusOperation  operation = "market_status"
	marketSummaryOperation operation = "market_summary"
)

type request struct {
	operation operation
	strategy  strategycatalog.StrategyRef
	product   marketdata.Product
	session   marketdata.Session
}

type errorData struct {
	Operation operation `json:"operation"`
}

type errorDetail struct {
	Code string `json:"code"`
}

type strategySummaryDTO struct {
	StrategyID             string  `json:"strategy_id"`
	Version                string  `json:"version"`
	Stage                  string  `json:"stage"`
	Name                   string  `json:"name"`
	CandidateSchemaVersion int     `json:"candidate_schema_version"`
	EngineID               string  `json:"engine_id"`
	StrategyRole           *string `json:"strategy_role"`
	ResearchFamilyID       *string `json:"research_family_id"`
	EvaluationUse          *string `json:"evaluation_use"`
}

type strategyListDTO struct {
	Operation  operation            `json:"operation"`
	Count      int                  `json:"count"`
	Strategies []strategySummaryDTO `json:"strategies"`
}

type strategyShowDTO struct {
	Operation                   operation `json:"operation"`
	StrategyID                  string    `json:"strategy_id"`
	Version                     string    `json:"version"`
	CandidateStage              string    `json:"candidate_stage"`
	LifecycleStage              string    `json:"lifecycle_stage"`
	PortfolioEvaluationEligible bool      `json:"portfolio_evaluation_eligible"`
	PortfolioEligible           bool      `json:"portfolio_eligible"`
	LiveEligible                bool      `json:"live_eligible"`
	EngineID                    string    `json:"engine_id"`
	Market                      struct {
		Product   string `json:"product"`
		Session   string `json:"session"`
		Frequency string `json:"frequency"`
	} `json:"market"`
}

type marketStatusDTO struct {
	Operation      operation `json:"operation"`
	Product        string    `json:"product"`
	PartitionCount int64     `json:"partition_count"`
	RecordCount    int64     `json:"record_count"`
	DataStart      string    `json:"data_start"`
	DataEnd        string    `json:"data_end"`
	DaysOld        int64     `json:"days_old"`
	Sources        []string  `json:"sources"`
	Sessions       []string  `json:"sessions"`
}

type sessionAggregateDTO struct {
	Open            float64 `json:"open"`
	High            float64 `json:"high"`
	Low             float64 `json:"low"`
	Close           float64 `json:"close"`
	Volume          float64 `json:"volume"`
	SettlementPrice float64 `json:"settlement_price"`
	OpenInterest    float64 `json:"open_interest"`
}

type marketSummaryDTO struct {
	Operation                      operation                      `json:"operation"`
	Product                        string                         `json:"product"`
	Date                           string                         `json:"date"`
	RequestedSession               string                         `json:"requested_session"`
	SourceLatestDate               string                         `json:"source_latest_date"`
	LatestIncompleteSessionSkipped bool                           `json:"latest_incomplete_session_skipped"`
	SessionComplete                bool                           `json:"session_complete"`
	SessionCompletedAt             string                         `json:"session_completed_at"`
	Timezone                       string                         `json:"timezone"`
	FrontContract                  string                         `json:"front_contract"`
	FrontContractSelection         string                         `json:"front_contract_selection"`
	OperationalSessionEvidenceUsed bool                           `json:"operational_session_evidence_used"`
	Sessions                       map[string]sessionAggregateDTO `json:"sessions"`
}

type executionResult struct {
	data     any
	evidence []map[string]any
}

func main() {
	os.Exit(execute(os.Args[1:], os.Stdout))
}

func execute(args []string, stdout io.Writer) int {
	request, err := parseRequest(args)
	if err != nil {
		return writeEnvelope(stdout, "invalid", "error", errorData{Operation: "invalid"}, nil, errorDetail{Code: "usage_error"}, cli.UsageErrorExitCode)
	}
	root, err := os.Getwd()
	if err != nil {
		return writeEnvelope(stdout, string(request.operation), "error", errorData{Operation: request.operation}, nil, errorDetail{Code: "internal_failure"}, cli.RuntimeFailureExitCode)
	}
	runner, err := toolclient.NewProductionAdapter(root)
	if err != nil {
		return writeEnvelope(stdout, string(request.operation), "error", errorData{Operation: request.operation}, nil, errorDetail{Code: "internal_failure"}, cli.RuntimeFailureExitCode)
	}
	result, err := executeRequest(context.Background(), runner, request)
	if err != nil {
		return writeEnvelope(stdout, string(request.operation), "error", errorData{Operation: request.operation}, nil, errorFor(err), exitCodeFor(err))
	}
	return writeEnvelope(stdout, string(request.operation), "ok", result.data, result.evidence, nil, cli.SuccessExitCode)
}

func parseRequest(args []string) (request, error) {
	if len(args) < 2 {
		return request{}, errors.New("missing command")
	}
	switch args[0] {
	case "strategy":
		switch args[1] {
		case "list":
			if len(args) != 2 {
				return request{}, errors.New("strategy list has no options")
			}
			return request{operation: strategyListOperation}, nil
		case "show":
			options, err := parseOptions(args[2:], "--id", "--version")
			if err != nil {
				return request{}, err
			}
			return request{operation: strategyShowOperation, strategy: strategycatalog.StrategyRef{StrategyID: options["--id"], Version: options["--version"]}}, nil
		}
	case "market":
		switch args[1] {
		case "status":
			options, err := parseOptions(args[2:], "--product")
			if err != nil {
				return request{}, err
			}
			product := marketdata.Product(options["--product"])
			if product != marketdata.ProductTX && product != marketdata.ProductTMF {
				return request{}, errors.New("invalid product")
			}
			return request{operation: marketStatusOperation, product: product}, nil
		case "summary":
			options, err := parseOptions(args[2:], "--product", "--session")
			if err != nil {
				return request{}, err
			}
			product := marketdata.Product(options["--product"])
			session := marketdata.Session(options["--session"])
			if (product != marketdata.ProductTX && product != marketdata.ProductTMF) || (session != marketdata.SessionDay && session != marketdata.SessionNight && session != marketdata.SessionAll) {
				return request{}, errors.New("invalid market query")
			}
			return request{operation: marketSummaryOperation, product: product, session: session}, nil
		}
	}
	return request{}, errors.New("unknown command")
}

func parseOptions(args []string, required ...string) (map[string]string, error) {
	if len(args) != len(required)*2 {
		return nil, errors.New("option count invalid")
	}
	allowed := make(map[string]struct{}, len(required))
	for _, name := range required {
		allowed[name] = struct{}{}
	}
	values := make(map[string]string, len(required))
	for index := 0; index < len(args); index += 2 {
		name, value := args[index], args[index+1]
		if _, ok := allowed[name]; !ok || strings.TrimSpace(value) == "" || strings.HasPrefix(value, "--") || strings.ContainsRune(value, '\x00') {
			return nil, errors.New("option invalid")
		}
		if _, duplicate := values[name]; duplicate {
			return nil, errors.New("duplicate option")
		}
		values[name] = value
	}
	for _, name := range required {
		if _, ok := values[name]; !ok {
			return nil, errors.New("missing option")
		}
	}
	return values, nil
}

func executeRequest(ctx context.Context, runner toolclient.Runner, request request) (executionResult, error) {
	switch request.operation {
	case strategyListOperation:
		catalog, err := strategycatalog.NewProductionCatalog(runner)
		if err != nil {
			return executionResult{}, err
		}
		strategies, err := catalog.List(ctx, strategycatalog.ListQuery{})
		if err != nil {
			return executionResult{}, err
		}
		out := strategyListDTO{Operation: strategyListOperation, Count: len(strategies), Strategies: make([]strategySummaryDTO, 0, len(strategies))}
		for _, strategy := range strategies {
			out.Strategies = append(out.Strategies, strategySummaryDTO{strategy.StrategyID, strategy.Version, strategy.Stage, strategy.Name, strategy.CandidateSchema, strategy.EngineID, strategy.StrategyRole, strategy.ResearchFamilyID, strategy.EvaluationUse})
		}
		return executionResult{data: out}, nil
	case strategyShowOperation:
		catalog, err := strategycatalog.NewProductionCatalog(runner)
		if err != nil {
			return executionResult{}, err
		}
		details, err := catalog.Get(ctx, request.strategy)
		if err != nil {
			return executionResult{}, err
		}
		out := strategyShowDTO{Operation: strategyShowOperation, StrategyID: details.Ref.StrategyID, Version: details.Ref.Version, CandidateStage: details.CandidateStage, LifecycleStage: details.Lifecycle.Stage, PortfolioEvaluationEligible: details.PortfolioEvaluationEligible, PortfolioEligible: details.PortfolioEligible, LiveEligible: details.LiveEligible, EngineID: details.EngineID}
		out.Market.Product, out.Market.Session, out.Market.Frequency = details.Market.Product, details.Market.Session, details.Market.Frequency
		return executionResult{data: out, evidence: evidenceFromStrategy(details.EvidenceRefs)}, nil
	case marketStatusOperation:
		data, err := marketdata.NewProductionAdapter(runner)
		if err != nil {
			return executionResult{}, err
		}
		status, err := data.Status(ctx, request.product)
		if err != nil {
			return executionResult{}, err
		}
		out := marketStatusDTO{Operation: marketStatusOperation, Product: string(status.Product), PartitionCount: status.PartitionCount, RecordCount: status.RecordCount, DataStart: status.DataStart, DataEnd: status.DataEnd, DaysOld: status.DaysOld, Sources: append([]string(nil), status.Sources...), Sessions: append([]string(nil), status.Sessions...)}
		return executionResult{data: out, evidence: evidenceFromStatus(status.ManifestEvidence)}, nil
	case marketSummaryOperation:
		data, err := marketdata.NewProductionAdapter(runner)
		if err != nil {
			return executionResult{}, err
		}
		summary, err := data.Summary(ctx, request.product, request.session)
		if err != nil {
			return executionResult{}, err
		}
		out := marketSummaryDTO{Operation: marketSummaryOperation, Product: string(summary.Product), Date: summary.Date, RequestedSession: string(summary.RequestedSession), SourceLatestDate: summary.SourceLatestDate, LatestIncompleteSessionSkipped: summary.LatestIncompleteSessionSkipped, SessionComplete: summary.SessionComplete, SessionCompletedAt: summary.SessionCompletedAt, Timezone: summary.Timezone, FrontContract: summary.FrontContract, FrontContractSelection: summary.FrontContractSelection, OperationalSessionEvidenceUsed: summary.OperationalSessionEvidenceUsed, Sessions: make(map[string]sessionAggregateDTO, len(summary.Sessions))}
		for session, aggregate := range summary.Sessions {
			out.Sessions[session] = sessionAggregateDTO{aggregate.Open, aggregate.High, aggregate.Low, aggregate.Close, aggregate.Volume, aggregate.SettlementPrice, aggregate.OpenInterest}
		}
		return executionResult{data: out, evidence: evidenceFromMarket(summary.Evidence)}, nil
	default:
		return executionResult{}, errors.New("operation invalid")
	}
}

func evidenceFromStrategy(items []strategycatalog.EvidenceRef) []map[string]any {
	out := make([]map[string]any, 0, len(items))
	for _, item := range items {
		out = append(out, map[string]any{"type": item.Type, "path": item.Path, "sha256": item.SHA256})
	}
	return out
}

func evidenceFromStatus(items []marketdata.ManifestEvidence) []map[string]any {
	out := make([]map[string]any, 0, len(items))
	for _, item := range items {
		out = append(out, map[string]any{"type": item.Type, "path": item.Path})
	}
	return out
}

func evidenceFromMarket(items []marketdata.Evidence) []map[string]any {
	out := make([]map[string]any, 0, len(items))
	for _, item := range items {
		out = append(out, map[string]any{"type": item.Type, "path": item.Path, "sha256": item.SHA256})
	}
	return out
}

func exitCodeFor(err error) int {
	if errors.Is(err, toolclient.ErrContract) || errors.Is(err, strategycatalog.ErrContract) || errors.Is(err, marketdata.ErrContract) {
		return contractFailureExitCode
	}
	return cli.RuntimeFailureExitCode
}

func errorFor(err error) errorDetail {
	if exitCodeFor(err) == contractFailureExitCode {
		return errorDetail{Code: "adapter_contract_failure"}
	}
	return errorDetail{Code: "internal_failure"}
}

func writeEnvelope(stdout io.Writer, command, status string, data any, evidence []map[string]any, failure any, exitCode int) int {
	timestamp := taipeiNow()
	if evidence == nil {
		evidence = []map[string]any{}
	}
	envelope := contract.NewEnvelope(contract.EnvelopeInput{Tool: toolName, Command: command, RunID: randomRunID(), Timestamp: timestamp, Status: status, Data: data, Evidence: evidence, Warnings: []any{}, Error: failure})
	if err := cli.WriteJSON(stdout, cli.Result{Payload: envelope, ExitCode: exitCode}); err != nil {
		return cli.RuntimeFailureExitCode
	}
	return exitCode
}

func randomRunID() string {
	bytes := make([]byte, 16)
	if _, err := io.ReadFull(randomSource, bytes); err != nil {
		var seed [24]byte
		binary.LittleEndian.PutUint64(seed[0:8], uint64(os.Getpid()))
		binary.LittleEndian.PutUint64(seed[8:16], uint64(time.Now().UnixNano()))
		binary.LittleEndian.PutUint64(seed[16:24], fallbackSequence.Add(1))
		digest := sha256.Sum256(seed[:])
		return hex.EncodeToString(digest[:16])
	}
	return hex.EncodeToString(bytes)
}

func taipeiNow() string {
	location, err := loadLocation("Asia/Taipei")
	if err != nil {
		location = time.FixedZone("Asia/Taipei", 8*60*60)
	}
	return time.Now().In(location).Format(time.RFC3339)
}
