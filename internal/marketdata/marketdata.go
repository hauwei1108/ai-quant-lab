// Package marketdata provides a read-only, fail-closed adapter for the existing
// Market CLI data status and summary contracts.
package marketdata

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

type Product string

const (
	ProductTX  Product = "TX"
	ProductTMF Product = "TMF"
)

type Session string

const (
	SessionDay   Session = "day"
	SessionNight Session = "night"
	SessionAll   Session = "all"
)

var (
	ErrConfiguration = errors.New("marketdata 設定無效")
	ErrContract      = errors.New("marketdata 契約失敗")
	sha256Pattern    = regexp.MustCompile(`^[0-9a-f]{64}$`)
	taipeiLocation   = time.FixedZone("Asia/Taipei", 8*60*60)
)

// Data is the small public seam for read-only market data access.
type Data interface {
	Status(context.Context, Product) (Status, error)
	Summary(context.Context, Product, Session) (Summary, error)
}

type ManifestEvidence struct {
	Type string
	Path string
}

type Status struct {
	Product          Product
	PartitionCount   int64
	RecordCount      int64
	DataStart        string
	DataEnd          string
	DaysOld          int64
	Sources          []string
	Sessions         []string
	ManifestEvidence []ManifestEvidence
}

type Evidence struct {
	Type   string
	Path   string
	SHA256 string
}

type SessionAggregate struct {
	Open            float64 `json:"open"`
	High            float64 `json:"high"`
	Low             float64 `json:"low"`
	Close           float64 `json:"close"`
	Volume          float64 `json:"volume"`
	SettlementPrice float64 `json:"settlement_price"`
	OpenInterest    float64 `json:"open_interest"`
}

type Summary struct {
	Product                        Product
	Date                           string
	RequestedSession               Session
	SourceLatestDate               string
	LatestIncompleteSessionSkipped bool
	SessionComplete                bool
	SessionCompletedAt             string
	Timezone                       string
	FrontContract                  string
	FrontContractSelection         string
	Sessions                       map[string]SessionAggregate
	OperationalSessionEvidenceUsed bool
	Evidence                       []Evidence
}

type productionAdapter struct{ runner toolclient.Runner }

func NewProductionAdapter(runner toolclient.Runner) (Data, error) {
	if runner == nil {
		return nil, fmt.Errorf("%w: runner 不可為 nil", ErrConfiguration)
	}
	return &productionAdapter{runner: runner}, nil
}

func (adapter *productionAdapter) Status(ctx context.Context, product Product) (Status, error) {
	if !validProduct(product) {
		return Status{}, fmt.Errorf("%w: 不支援的 product", ErrConfiguration)
	}
	result, err := adapter.runner.Run(ctx, toolclient.Market, "data", "status", "--product", string(product))
	if err != nil {
		return Status{}, err
	}
	if result.ExitCode != 0 || result.Envelope.Status != "ok" || result.Envelope.Tool != "market" || result.Envelope.Command != "data status" || result.Envelope.Error != nil {
		return Status{}, fmt.Errorf("%w: status 非成功結果", ErrContract)
	}
	var raw statusData
	if err := decodeStrict(result.Envelope.Data, &raw, "product", "partition_count", "record_count", "data_start", "data_end", "days_old", "sources", "sessions"); err != nil {
		return Status{}, err
	}
	if err := raw.validate(product, result.Envelope.Evidence); err != nil {
		return Status{}, err
	}
	return raw.toPublic(result.Envelope.Evidence), nil
}

func (adapter *productionAdapter) Summary(ctx context.Context, product Product, session Session) (Summary, error) {
	if !validProduct(product) || !validSession(session) {
		return Summary{}, fmt.Errorf("%w: 不支援的 product 或 session", ErrConfiguration)
	}
	result, err := adapter.runner.Run(ctx, toolclient.Market, "summary", "--product", string(product), "--session", string(session))
	if err != nil {
		return Summary{}, err
	}
	if result.ExitCode != 0 || result.Envelope.Status != "ok" || result.Envelope.Tool != "market" || result.Envelope.Command != "summary" || result.Envelope.Error != nil {
		return Summary{}, fmt.Errorf("%w: summary 非成功結果", ErrContract)
	}
	var raw summaryData
	if err := decodeStrict(result.Envelope.Data, &raw, "product", "date", "requested_session", "source_latest_date", "latest_incomplete_session_skipped", "session_complete", "session_completed_at", "timezone", "front_contract", "front_contract_selection", "sessions", "operational_session_evidence_used"); err != nil {
		return Summary{}, err
	}
	if err := requireSessionAggregateFields(result.Envelope.Data); err != nil {
		return Summary{}, err
	}
	if err := raw.validate(product, session, result.Envelope.Evidence); err != nil {
		return Summary{}, err
	}
	return raw.toPublic(result.Envelope.Evidence), nil
}

type statusData struct {
	Product        string   `json:"product"`
	PartitionCount int64    `json:"partition_count"`
	RecordCount    int64    `json:"record_count"`
	DataStart      string   `json:"data_start"`
	DataEnd        string   `json:"data_end"`
	DaysOld        int64    `json:"days_old"`
	Sources        []string `json:"sources"`
	Sessions       []string `json:"sessions"`
}

func (raw statusData) validate(product Product, evidence []map[string]any) error {
	if raw.Product != string(product) || raw.PartitionCount < 0 || raw.RecordCount < 0 || raw.DaysOld < 0 || !validDate(raw.DataStart) || !validDate(raw.DataEnd) || raw.DataStart > raw.DataEnd || len(raw.Sources) == 0 || len(raw.Sessions) == 0 || evidence == nil {
		return fmt.Errorf("%w: status 欄位無效", ErrContract)
	}
	manifestCount := 0
	for _, item := range evidence {
		typ, ok := item["type"].(string)
		path, pathOK := item["path"].(string)
		if ok && typ == "manifest" {
			if !pathOK || strings.TrimSpace(path) == "" {
				return fmt.Errorf("%w: manifest evidence path 無效", ErrContract)
			}
			manifestCount++
		}
	}
	if int64(manifestCount) != raw.PartitionCount {
		return fmt.Errorf("%w: partition_count 與 manifest evidence 不一致", ErrContract)
	}
	return nil
}

func (raw statusData) toPublic(evidence []map[string]any) Status {
	manifests := make([]ManifestEvidence, 0)
	for _, item := range evidence {
		if item["type"] == "manifest" {
			manifests = append(manifests, ManifestEvidence{Type: "manifest", Path: item["path"].(string)})
		}
	}
	return Status{Product: Product(raw.Product), PartitionCount: raw.PartitionCount, RecordCount: raw.RecordCount, DataStart: raw.DataStart, DataEnd: raw.DataEnd, DaysOld: raw.DaysOld, Sources: append([]string(nil), raw.Sources...), Sessions: append([]string(nil), raw.Sessions...), ManifestEvidence: append([]ManifestEvidence(nil), manifests...)}
}

type summaryData struct {
	Product                        string                      `json:"product"`
	Date                           string                      `json:"date"`
	RequestedSession               string                      `json:"requested_session"`
	SourceLatestDate               string                      `json:"source_latest_date"`
	LatestIncompleteSessionSkipped bool                        `json:"latest_incomplete_session_skipped"`
	SessionComplete                bool                        `json:"session_complete"`
	SessionCompletedAt             string                      `json:"session_completed_at"`
	Timezone                       string                      `json:"timezone"`
	FrontContract                  string                      `json:"front_contract"`
	FrontContractSelection         string                      `json:"front_contract_selection"`
	Sessions                       map[string]SessionAggregate `json:"sessions"`
	OperationalSessionEvidenceUsed bool                        `json:"operational_session_evidence_used"`
}

func (raw summaryData) validate(product Product, requested Session, evidence []map[string]any) error {
	if raw.Product != string(product) || raw.RequestedSession != string(requested) || !validDate(raw.Date) || !validDate(raw.SourceLatestDate) || !raw.SessionComplete || raw.Timezone != "Asia/Taipei" || strings.TrimSpace(raw.FrontContract) == "" || strings.TrimSpace(raw.FrontContractSelection) == "" || len(raw.Sessions) == 0 || len(evidence) == 0 || !validTimestamp(raw.SessionCompletedAt) {
		return fmt.Errorf("%w: summary 欄位無效", ErrContract)
	}
	if err := validateSessionShape(raw.Sessions, requested); err != nil {
		return err
	}
	completedAt, err := time.Parse(time.RFC3339, raw.SessionCompletedAt)
	if err != nil {
		return fmt.Errorf("%w: session_completed_at 無效", ErrContract)
	}
	completedDate := completedAt.In(taipeiLocation).Format("2006-01-02")
	if requested == SessionDay && completedDate != raw.Date {
		return fmt.Errorf("%w: day session_completed_at 日期必須等於 data.date", ErrContract)
	}
	if (requested == SessionNight || requested == SessionAll) && completedDate <= raw.Date {
		return fmt.Errorf("%w: night/all session_completed_at 日期必須晚於 data.date", ErrContract)
	}
	for name, aggregate := range raw.Sessions {
		if strings.TrimSpace(name) == "" || !finite(aggregate.Open) || !finite(aggregate.High) || !finite(aggregate.Low) || !finite(aggregate.Close) || aggregate.High < aggregate.Open || aggregate.High < aggregate.Close || aggregate.High < aggregate.Low || aggregate.Low > aggregate.Open || aggregate.Low > aggregate.Close || aggregate.Low > aggregate.High || aggregate.Volume < 0 || aggregate.OpenInterest < 0 || !finite(aggregate.Volume) || !finite(aggregate.SettlementPrice) || !finite(aggregate.OpenInterest) {
			return fmt.Errorf("%w: session aggregate 無效", ErrContract)
		}
	}
	for _, item := range evidence {
		typ, typeOK := item["type"].(string)
		path, pathOK := item["path"].(string)
		hash, hashOK := item["sha256"].(string)
		if !typeOK || strings.TrimSpace(typ) == "" || !pathOK || strings.TrimSpace(path) == "" || !hashOK || !sha256Pattern.MatchString(hash) {
			return fmt.Errorf("%w: summary evidence 無效", ErrContract)
		}
	}
	return nil
}

func validateSessionShape(sessions map[string]SessionAggregate, requested Session) error {
	expected := map[string]struct{}{}
	switch requested {
	case SessionDay:
		expected["position"] = struct{}{}
	case SessionNight:
		expected["after_market"] = struct{}{}
	case SessionAll:
		expected["position"] = struct{}{}
		expected["after_market"] = struct{}{}
	default:
		return fmt.Errorf("%w: 未支援的 session", ErrContract)
	}
	if len(sessions) != len(expected) {
		return fmt.Errorf("%w: sessions 與 requested_session 不一致", ErrContract)
	}
	for name := range sessions {
		if _, ok := expected[name]; !ok {
			return fmt.Errorf("%w: 非預期 session key %s", ErrContract, name)
		}
	}
	return nil
}

func (raw summaryData) toPublic(evidence []map[string]any) Summary {
	sessions := make(map[string]SessionAggregate, len(raw.Sessions))
	for name, aggregate := range raw.Sessions {
		sessions[name] = aggregate
	}
	items := make([]Evidence, 0, len(evidence))
	for _, item := range evidence {
		items = append(items, Evidence{Type: item["type"].(string), Path: item["path"].(string), SHA256: item["sha256"].(string)})
	}
	return Summary{Product: Product(raw.Product), Date: raw.Date, RequestedSession: Session(raw.RequestedSession), SourceLatestDate: raw.SourceLatestDate, LatestIncompleteSessionSkipped: raw.LatestIncompleteSessionSkipped, SessionComplete: raw.SessionComplete, SessionCompletedAt: raw.SessionCompletedAt, Timezone: raw.Timezone, FrontContract: raw.FrontContract, FrontContractSelection: raw.FrontContractSelection, Sessions: sessions, OperationalSessionEvidenceUsed: raw.OperationalSessionEvidenceUsed, Evidence: append([]Evidence(nil), items...)}
}

func decodeStrict(value any, target any, required ...string) error {
	if err := requireFields(value, required...); err != nil {
		return err
	}
	encoded, err := json.Marshal(value)
	if err != nil {
		return fmt.Errorf("%w: data 無法編碼", ErrContract)
	}
	decoder := json.NewDecoder(strings.NewReader(string(encoded)))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(target); err != nil {
		return fmt.Errorf("%w: data 欄位型別或結構無效", ErrContract)
	}
	return nil
}

func requireFields(value any, fields ...string) error {
	encoded, err := json.Marshal(value)
	if err != nil {
		return fmt.Errorf("%w: data 無法編碼", ErrContract)
	}
	var object map[string]json.RawMessage
	if err := json.Unmarshal(encoded, &object); err != nil || object == nil {
		return fmt.Errorf("%w: data 必須是 object", ErrContract)
	}
	for _, field := range fields {
		raw, present := object[field]
		if !present || string(raw) == "null" {
			return fmt.Errorf("%w: 缺少必要欄位 %s", ErrContract, field)
		}
	}
	return nil
}

func requireSessionAggregateFields(value any) error {
	encoded, err := json.Marshal(value)
	if err != nil {
		return fmt.Errorf("%w: summary data 無法編碼", ErrContract)
	}
	var object struct {
		Sessions map[string]json.RawMessage `json:"sessions"`
	}
	if err := json.Unmarshal(encoded, &object); err != nil || object.Sessions == nil {
		return fmt.Errorf("%w: sessions 結構無效", ErrContract)
	}
	for name, raw := range object.Sessions {
		if err := requireFields(raw, "open", "high", "low", "close", "volume", "settlement_price", "open_interest"); err != nil {
			return fmt.Errorf("%w: session %s: %v", ErrContract, name, err)
		}
	}
	return nil
}

func validProduct(product Product) bool { return product == ProductTX || product == ProductTMF }
func validSession(session Session) bool {
	return session == SessionDay || session == SessionNight || session == SessionAll
}
func validDate(value string) bool      { _, err := time.Parse("2006-01-02", value); return err == nil }
func validTimestamp(value string) bool { _, err := time.Parse(time.RFC3339, value); return err == nil }
func finite(value float64) bool        { return !math.IsNaN(value) && !math.IsInf(value, 0) }
