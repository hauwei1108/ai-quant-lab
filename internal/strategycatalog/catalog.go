// Package strategycatalog 提供正式 Strategy CLI 的唯讀目錄 Adapter。
package strategycatalog

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"regexp"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/toolclient"
)

var (
	ErrContract = errors.New("strategy catalog 契約失敗")
)

type Catalog interface {
	List(ctx context.Context, query ListQuery) ([]StrategySummary, error)
	Get(ctx context.Context, ref StrategyRef) (StrategyDetails, error)
}

type ListQuery struct{ Stage string }

type StrategyRef struct {
	StrategyID string
	Version    string
}

type StrategySummary struct {
	StrategyID       string  `json:"strategy_id"`
	Version          string  `json:"version"`
	Stage            string  `json:"stage"`
	Name             *string `json:"name"`
	CandidateSchema  int     `json:"candidate_schema_version"`
	EngineID         string  `json:"engine_id"`
	StrategyRole     *string `json:"strategy_role"`
	ResearchFamilyID *string `json:"research_family_id"`
	EvaluationUse    *string `json:"evaluation_use"`
}

type MarketContract struct {
	Product   string `json:"product"`
	Session   string `json:"session"`
	Frequency string `json:"frequency"`
}

type Lifecycle struct {
	StrategyID                  string `json:"strategy_id"`
	Version                     string `json:"version"`
	Stage                       string `json:"stage"`
	PortfolioEvaluationEligible bool   `json:"portfolio_evaluation_eligible"`
	PortfolioEligible           bool   `json:"portfolio_eligible"`
	LiveEligible                bool   `json:"live_eligible"`
}

type EvidenceRef struct {
	Type   string `json:"type"`
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

type StrategyDetails struct {
	Ref                         StrategyRef
	CandidateStage              string
	Lifecycle                   Lifecycle
	EngineID                    string
	Market                      MarketContract
	StrategyRole                string
	PortfolioEvaluationEligible bool
	PortfolioEligible           bool
	LiveEligible                bool
	RawCandidate                json.RawMessage
	EvidenceRefs                []EvidenceRef
}

type productionCatalog struct{ runner toolclient.Runner }

func NewProductionCatalog(runner toolclient.Runner) (Catalog, error) {
	if runner == nil {
		return nil, errors.New("strategy catalog runner 不可為 nil")
	}
	return &productionCatalog{runner: runner}, nil
}

func (c *productionCatalog) List(ctx context.Context, query ListQuery) ([]StrategySummary, error) {
	if ctx == nil {
		return nil, errors.New("context 不可為 nil")
	}
	if strings.TrimSpace(query.Stage) != "" && !validStage(query.Stage) {
		return nil, fmt.Errorf("%w: stage 無效", ErrContract)
	}
	result, err := c.runner.Run(ctx, toolclient.Strategy, "list")
	if err != nil {
		return nil, err
	}
	data, err := successfulData(result, "list")
	if err != nil {
		return nil, err
	}
	rowsValue, ok := data["strategies"]
	if !ok {
		return nil, fmt.Errorf("%w: list 缺少 strategies", ErrContract)
	}
	rows, ok := rowsValue.([]any)
	if !ok {
		return nil, fmt.Errorf("%w: strategies 型別無效", ErrContract)
	}
	count, err := requiredInt(data, "count")
	if err != nil || count != len(rows) {
		return nil, fmt.Errorf("%w: count 與 strategies 不一致", ErrContract)
	}
	resultRows := make([]StrategySummary, 0, len(rows))
	seen := map[StrategyRef]struct{}{}
	for _, value := range rows {
		row, ok := value.(map[string]any)
		if !ok {
			return nil, fmt.Errorf("%w: summary 型別無效", ErrContract)
		}
		summary, err := parseSummary(row)
		if err != nil {
			return nil, err
		}
		ref := StrategyRef{summary.StrategyID, summary.Version}
		if _, exists := seen[ref]; exists {
			return nil, fmt.Errorf("%w: strategy id/version 重複", ErrContract)
		}
		seen[ref] = struct{}{}
		if query.Stage == "" || summary.Stage == query.Stage {
			resultRows = append(resultRows, summary)
		}
	}
	return resultRows, nil
}

func (c *productionCatalog) Get(ctx context.Context, ref StrategyRef) (StrategyDetails, error) {
	if ctx == nil {
		return StrategyDetails{}, errors.New("context 不可為 nil")
	}
	if strings.TrimSpace(ref.StrategyID) == "" || strings.TrimSpace(ref.Version) == "" {
		return StrategyDetails{}, fmt.Errorf("%w: 查詢身分不可為空", ErrContract)
	}
	result, err := c.runner.Run(ctx, toolclient.Strategy, "show", "--id", ref.StrategyID, "--version", ref.Version)
	if err != nil {
		return StrategyDetails{}, err
	}
	data, err := successfulData(result, "show")
	if err != nil {
		return StrategyDetails{}, err
	}
	candidate, ok := data["candidate"].(map[string]any)
	if !ok {
		return StrategyDetails{}, fmt.Errorf("%w: candidate 缺漏或型別無效", ErrContract)
	}
	lifecycle, ok := data["lifecycle"].(map[string]any)
	if !ok {
		return StrategyDetails{}, fmt.Errorf("%w: lifecycle 缺漏或型別無效", ErrContract)
	}
	candidateID, err := requiredString(candidate, "strategy_id")
	if err != nil {
		return StrategyDetails{}, err
	}
	candidateVersion, err := requiredString(candidate, "version")
	if err != nil {
		return StrategyDetails{}, err
	}
	if candidateID != ref.StrategyID || candidateVersion != ref.Version {
		return StrategyDetails{}, fmt.Errorf("%w: candidate 身分與查詢不一致", ErrContract)
	}
	lifecycleID, err := requiredString(lifecycle, "strategy_id")
	if err != nil {
		return StrategyDetails{}, err
	}
	lifecycleVersion, err := requiredString(lifecycle, "version")
	if err != nil {
		return StrategyDetails{}, err
	}
	if lifecycleID != ref.StrategyID || lifecycleVersion != ref.Version {
		return StrategyDetails{}, fmt.Errorf("%w: lifecycle 身分與查詢不一致", ErrContract)
	}
	candidateStage, err := requiredString(candidate, "stage")
	if err != nil {
		return StrategyDetails{}, err
	}
	lifecycleStage, err := requiredString(lifecycle, "stage")
	if err != nil {
		return StrategyDetails{}, err
	}
	engine, err := requiredString(candidate, "engine_id")
	if err != nil {
		return StrategyDetails{}, err
	}
	marketMap, ok := candidate["market"].(map[string]any)
	if !ok {
		return StrategyDetails{}, fmt.Errorf("%w: market 缺漏或型別無效", ErrContract)
	}
	market := MarketContract{}
	market.Product, err = requiredString(marketMap, "product")
	if err != nil {
		return StrategyDetails{}, err
	}
	market.Session, err = requiredString(marketMap, "session")
	if err != nil {
		return StrategyDetails{}, err
	}
	market.Frequency, err = requiredString(marketMap, "frequency")
	if err != nil {
		return StrategyDetails{}, err
	}
	schema, err := requiredInt(candidate, "candidate_schema_version")
	if err != nil || !validSchema(schema) {
		return StrategyDetails{}, fmt.Errorf("%w: candidate schema version 無效", ErrContract)
	}
	role, err := strategyRole(candidate, schema)
	if err != nil {
		return StrategyDetails{}, err
	}
	_ = lifecycleStage
	pe, err := requiredBool(lifecycle, "portfolio_evaluation_eligible")
	if err != nil {
		return StrategyDetails{}, err
	}
	portfolio, err := requiredBool(lifecycle, "portfolio_eligible")
	if err != nil {
		return StrategyDetails{}, err
	}
	live, err := requiredBool(lifecycle, "live_eligible")
	if err != nil {
		return StrategyDetails{}, err
	}
	raw, err := json.Marshal(candidate)
	if err != nil {
		return StrategyDetails{}, fmt.Errorf("%w: candidate 無法序列化", ErrContract)
	}
	evidence, err := parseEvidence(result.Envelope.Evidence)
	if err != nil {
		return StrategyDetails{}, err
	}
	return StrategyDetails{Ref: ref, CandidateStage: candidateStage, Lifecycle: Lifecycle{StrategyID: lifecycleID, Version: lifecycleVersion, Stage: lifecycleStage, PortfolioEvaluationEligible: pe, PortfolioEligible: portfolio, LiveEligible: live}, EngineID: engine, Market: market, StrategyRole: role, PortfolioEvaluationEligible: pe, PortfolioEligible: portfolio, LiveEligible: live, RawCandidate: append(json.RawMessage(nil), raw...), EvidenceRefs: evidence}, nil
}

func successfulData(result toolclient.Result, command string) (map[string]any, error) {
	if result.ExitCode != 0 || result.Envelope.SchemaVersion != "1" || result.Envelope.Tool != "strategy" || result.Envelope.Command != command || result.Envelope.Status != "ok" {
		return nil, fmt.Errorf("%w: envelope 非 ok", ErrContract)
	}
	if result.Envelope.Error != nil {
		return nil, fmt.Errorf("%w: error 必須為 null", ErrContract)
	}
	data, ok := result.Envelope.Data.(map[string]any)
	if !ok {
		return nil, fmt.Errorf("%w: data 型別無效", ErrContract)
	}
	return data, nil
}

func parseSummary(row map[string]any) (StrategySummary, error) {
	var s StrategySummary
	var err error
	s.StrategyID, err = requiredString(row, "strategy_id")
	if err != nil {
		return s, err
	}
	s.Version, err = requiredString(row, "version")
	if err != nil {
		return s, err
	}
	s.Stage, err = requiredString(row, "stage")
	if err != nil {
		return s, err
	}
	s.Name, err = optionalStringPtr(row, "name")
	if err != nil {
		return s, err
	}
	s.CandidateSchema, err = requiredInt(row, "candidate_schema_version")
	if err != nil || !validSchema(s.CandidateSchema) {
		return s, fmt.Errorf("%w: summary schema version 無效", ErrContract)
	}
	s.EngineID, err = requiredString(row, "engine_id")
	if err != nil {
		return s, err
	}
	role, err := strategyRole(row, s.CandidateSchema)
	if err != nil {
		return s, err
	}
	if role != "" {
		s.StrategyRole = &role
	}
	s.ResearchFamilyID, err = optionalStringPtr(row, "research_family_id")
	if err != nil {
		return s, err
	}
	s.EvaluationUse, err = optionalStringPtr(row, "evaluation_use")
	if err != nil {
		return s, err
	}
	return s, nil
}

func parseEvidence(raw []map[string]any) ([]EvidenceRef, error) {
	out := make([]EvidenceRef, 0, len(raw))
	for _, item := range raw {
		typ, err := requiredString(item, "type")
		if err != nil {
			return nil, err
		}
		path, err := requiredString(item, "path")
		if err != nil {
			return nil, err
		}
		hash, err := requiredString(item, "sha256")
		if err != nil || !sha256Pattern.MatchString(hash) {
			return nil, fmt.Errorf("%w: sha256 必須為64字元 lowercase hex", ErrContract)
		}
		out = append(out, EvidenceRef{typ, path, hash})
	}
	return out, nil
}
func requiredString(m map[string]any, key string) (string, error) {
	v, ok := m[key]
	s, valid := v.(string)
	if !ok || !valid || strings.TrimSpace(s) == "" {
		return "", fmt.Errorf("%w: %s 必須為非空字串", ErrContract, key)
	}
	return s, nil
}
func optionalString(m map[string]any, key string) (string, error) {
	v := m[key]
	if v == nil {
		return "", nil
	}
	s, ok := v.(string)
	if !ok {
		return "", fmt.Errorf("%w: %s 型別無效", ErrContract, key)
	}
	return s, nil
}
func optionalStringPtr(m map[string]any, key string) (*string, error) {
	s, err := optionalString(m, key)
	if err != nil {
		return nil, err
	}
	if s == "" {
		return nil, nil
	}
	return &s, nil
}

func strategyRole(m map[string]any, schema int) (string, error) {
	role, err := optionalString(m, "strategy_role")
	if err != nil {
		return "", err
	}
	if schema >= 3 && role == "" {
		return "", fmt.Errorf("%w: Candidate Schema v3 以上必須指定 strategy_role", ErrContract)
	}
	if role != "" && role != "return_seeking" && role != "regime_specialist" && role != "hedge" {
		return "", fmt.Errorf("%w: strategy_role 值無效", ErrContract)
	}
	return role, nil
}
func requiredInt(m map[string]any, key string) (int, error) {
	v, ok := m[key]
	if !ok {
		return 0, fmt.Errorf("%w: %s 缺漏", ErrContract, key)
	}
	switch n := v.(type) {
	case int:
		return n, nil
	case int64:
		return int(n), nil
	case json.Number:
		i, e := n.Int64()
		if e == nil && i >= math.MinInt && i <= math.MaxInt {
			return int(i), nil
		}
	}
	return 0, fmt.Errorf("%w: %s 型別無效", ErrContract, key)
}
func requiredBool(m map[string]any, key string) (bool, error) {
	v, ok := m[key]
	b, valid := v.(bool)
	if !ok || !valid {
		return false, fmt.Errorf("%w: %s 必須為 bool", ErrContract, key)
	}
	return b, nil
}
func validSchema(v int) bool { return v >= 1 && v <= 5 }
func validStage(v string) bool {
	switch v {
	case "idea", "backtested", "validated_candidate", "experimental_paper", "live_eligible", "suspended", "retired":
		return true
	default:
		return false
	}
}

var sha256Pattern = regexp.MustCompile(`^[0-9a-f]{64}$`)
