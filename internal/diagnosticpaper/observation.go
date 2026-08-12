package diagnosticpaper

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"
)

type ObservationConfig struct {
	RepositoryRoot string
	WorkspaceRoot  string
	CycleID        string
	Now            func() time.Time
	HostTool       HostToolRunner
}

type Observation struct {
	SchemaVersion int            `json:"diagnostic_paper_observation_schema_version"`
	CycleID       string         `json:"cycle_id"`
	ObservedAt    string         `json:"observed_at"`
	Product       string         `json:"product"`
	Session       string         `json:"session"`
	Contract      map[string]any `json:"contract"`
	Quote         map[string]any `json:"quote"`
	ReadOnly      bool           `json:"read_only"`
	OrderEffect   string         `json:"order_effect"`
}

func Observe(ctx context.Context, config ObservationConfig) (Observation, []byte, string, error) {
	if config.RepositoryRoot == "" || config.WorkspaceRoot == "" || config.CycleID == "" {
		return Observation{}, nil, "", ErrInvalidRequest
	}
	if config.Now == nil {
		config.Now = time.Now
	}
	now := config.Now().In(time.FixedZone("Asia/Taipei", 8*60*60))
	date := now.Format("20060102")
	if config.CycleID != "diagnostic-"+date || now.Hour() != 8 || now.Minute() < 45 || now.Minute() > 59 {
		return Observation{}, nil, "", ErrInvalidRequest
	}
	workspace, _ := filepath.Abs(config.WorkspaceRoot)
	contextPath := filepath.Join(workspace, "automation", "diagnostic-market-context.json")
	contextValue := map[string]any{"task_id": "diagnostic-paper-" + date, "status": "active", "realtime_market_data": map[string]any{"source": "sinopac_shioaji", "environment": "production_market_data", "read_only_login_approved": true, "account_queries": false, "trading": false, "subscribe_trade": false}}
	if err := writeImmutableOrEqual(contextPath, contextValue); err != nil {
		return Observation{}, nil, "", err
	}
	defer os.Remove(contextPath)
	runner, err := newMarketRunner(config.HostTool)
	if err != nil {
		return Observation{}, nil, "", err
	}
	suffix := now.Format("20060102T150405.000000")
	contractsPath := filepath.Join(workspace, "data", "market", "realtime", config.CycleID+"-"+suffix+"-contracts.json")
	defer os.Remove(contractsPath)
	contracts, err := runner.run(ctx, "contracts", "--product", "TMF", "--context", contextPath, "--output", contractsPath, "--format", "json")
	if err != nil {
		return Observation{}, nil, "", err
	}
	rows, ok := contracts.Data["contracts"].([]any)
	if !ok || len(rows) == 0 {
		return Observation{}, nil, "", ErrBrokerStateUnknown
	}
	contract, ok := currentContract(rows, now)
	if !ok {
		return Observation{}, nil, "", ErrBrokerStateUnknown
	}
	contractCode, ok := stringValue(contract, "code")
	if !ok || contractCode == "" {
		return Observation{}, nil, "", ErrBrokerStateUnknown
	}
	quotePath := filepath.Join(workspace, "data", "market", "realtime", config.CycleID+"-"+suffix+"-quote.json")
	defer os.Remove(quotePath)
	quote, err := runner.run(ctx, "quote", "--product", "TMF", "--contract", contractCode, "--max-age-seconds", "60", "--context", contextPath, "--output", quotePath, "--format", "json")
	if err != nil {
		return Observation{}, nil, "", err
	}
	observation, ok := quote.Data["observation"].(map[string]any)
	if !ok {
		return Observation{}, nil, "", ErrBrokerStateUnknown
	}
	fresh, freshOK := boolValue(observation, "fresh")
	orderEffect, effectOK := stringValue(quote.Data, "order_effect")
	readOnly, readOnlyOK := boolValue(quote.Data, "read_only")
	if !freshOK || !fresh || !effectOK || orderEffect != "none" || !readOnlyOK || !readOnly {
		return Observation{}, nil, "", ErrBrokerStateUnknown
	}
	result := Observation{SchemaVersion: 1, CycleID: config.CycleID, ObservedAt: now.Format(time.RFC3339Nano), Product: "TMF", Session: "day", Contract: contract, Quote: observation, ReadOnly: true, OrderEffect: "none"}
	raw, err := json.Marshal(result)
	if err != nil {
		return Observation{}, nil, "", err
	}
	digest := sha256.Sum256(raw)
	return result, raw, hex.EncodeToString(digest[:]), nil
}

func currentContract(rows []any, now time.Time) (map[string]any, bool) {
	currentMonth := now.Format("200601")
	available := make([]map[string]any, 0, len(rows))
	for _, row := range rows {
		value, rowOK := row.(map[string]any)
		if !rowOK {
			continue
		}
		deliveryMonth, monthOK := stringValue(value, "delivery_month")
		code, codeOK := stringValue(value, "code")
		if !monthOK || len(deliveryMonth) != 6 || deliveryMonth < currentMonth || !codeOK || code == "" {
			continue
		}
		available = append(available, value)
	}
	sort.Slice(available, func(left, right int) bool {
		leftMonth, _ := stringValue(available[left], "delivery_month")
		rightMonth, _ := stringValue(available[right], "delivery_month")
		if leftMonth == rightMonth {
			leftCode, _ := stringValue(available[left], "code")
			rightCode, _ := stringValue(available[right], "code")
			return leftCode < rightCode
		}
		return leftMonth < rightMonth
	})
	if len(available) == 0 {
		return nil, false
	}
	return available[0], true
}

type marketRunner struct {
	hostTool HostToolRunner
}

func newMarketRunner(hostTool HostToolRunner) (*marketRunner, error) {
	var err error
	if hostTool == nil {
		hostTool, err = newHostToolRunner()
		if err != nil {
			return nil, fmt.Errorf("host Market Tool unavailable: %w", err)
		}
	}
	return &marketRunner{hostTool: hostTool}, nil
}

func (r *marketRunner) run(ctx context.Context, command string, arguments ...string) (brokerResult, error) {
	if command != "contracts" && command != "quote" {
		return brokerResult{}, ErrInvalidRequest
	}
	result, err := r.hostTool.Run(ctx, "market", append([]string{command}, arguments...)...)
	if err != nil || result.ExitCode != 0 {
		return brokerResult{}, fmt.Errorf("market %s failed", command)
	}
	var envelope struct {
		SchemaVersion string         `json:"schema_version"`
		Tool          string         `json:"tool"`
		Command       string         `json:"command"`
		Status        string         `json:"status"`
		Data          map[string]any `json:"data"`
	}
	decoder := json.NewDecoder(bytes.NewReader(result.Stdout))
	decoder.UseNumber()
	if err := decoder.Decode(&envelope); err != nil || envelope.SchemaVersion != "1" || envelope.Tool != "market" || envelope.Command != command || envelope.Status != "ok" || envelope.Data == nil {
		return brokerResult{}, fmt.Errorf("market %s contract invalid", command)
	}
	if source, ok := stringValue(envelope.Data, "source_environment"); !ok || source != "production_market_data" {
		return brokerResult{}, fmt.Errorf("market %s source mismatch", command)
	}
	if effect, exists := stringValue(envelope.Data, "order_effect"); exists && effect != "none" {
		return brokerResult{}, fmt.Errorf("market %s order effect invalid", command)
	}
	return brokerResult{Data: envelope.Data}, nil
}

func safeObservationIdentity(value string) bool {
	return strings.TrimSpace(value) == value && value != ""
}
