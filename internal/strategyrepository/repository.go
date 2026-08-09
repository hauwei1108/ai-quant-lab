// Package strategyrepository reads the frozen, repository-bound strategy
// material required by the deterministic Go strategy engines. It deliberately
// exposes one Build operation: callers receive a fully formed Request or no
// request at all.
package strategyrepository

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/strategyengine"
)

var (
	ErrConfiguration = errors.New("strategyrepository: configuration invalid")
	ErrIntegrity     = errors.New("strategyrepository: integrity validation failed")
	ErrUnavailable   = errors.New("strategyrepository: required data unavailable")
)

// BuildInput contains only immutable identity and the caller's fixed as-of
// window. It cannot carry arbitrary host paths or operational authority.
type BuildInput struct {
	StrategyID      string
	StrategyVersion string
	DefinitionPath  string
	ConfigPath      string
	Product         string
	Session         string
	AsOf            string
}

type Evidence struct{ Type, Path, SHA256 string }

type BuildResult struct {
	Request         strategyengine.Request
	ConfigStartDate string
	ConfigEndDate   string
	LifecycleStage  string
	Evidence        []Evidence
}

type Repository struct{ root string }

func New(root string) (*Repository, error) {
	resolved, err := canonicalDirectory(root)
	if err != nil {
		return nil, fmt.Errorf("%w: repository root", ErrConfiguration)
	}
	return &Repository{root: resolved}, nil
}

func (r *Repository) Build(ctx context.Context, input BuildInput) (BuildResult, error) {
	if err := ctx.Err(); err != nil {
		return BuildResult{}, err
	}
	if input.Product != "TMF" || (input.Session != "day" && input.Session != "night" && input.Session != "cross_midnight") || !validDate(input.AsOf) || !safeIdentity(input.StrategyID) || !validVersion(input.StrategyVersion) {
		return BuildResult{}, fmt.Errorf("%w: input identity/product/session/as-of", ErrConfiguration)
	}
	expectedDefinition := filepath.ToSlash(filepath.Join("strategies", "library", input.StrategyID, input.StrategyVersion+".yaml"))
	if input.DefinitionPath != expectedDefinition {
		return BuildResult{}, fmt.Errorf("%w: definition identity mapping", ErrConfiguration)
	}
	definitionPath, definitionBytes, err := r.readRelative(input.DefinitionPath, ".yaml")
	if err != nil {
		return BuildResult{}, err
	}
	configPath, configBytes, err := r.readRelative(input.ConfigPath, ".yaml")
	if err != nil {
		return BuildResult{}, err
	}
	strategy, err := parseStrategy(string(definitionBytes))
	if err != nil {
		return BuildResult{}, err
	}
	if strategy.ID != input.StrategyID || strategy.Version != input.StrategyVersion || strategy.Product != input.Product || !supportedEngine(strategy.EngineID) {
		return BuildResult{}, fmt.Errorf("%w: frozen strategy", ErrConfiguration)
	}
	expectedSession, ok := engineSession(strategy.EngineID)
	if !ok || input.Session != expectedSession {
		return BuildResult{}, fmt.Errorf("%w: strategy engine/session mismatch", ErrConfiguration)
	}
	statePath, stateBytes, err := r.readRelative(filepath.ToSlash(filepath.Join("strategies", "state", input.StrategyID, input.StrategyVersion+".json")), ".json")
	if err != nil {
		return BuildResult{}, err
	}
	lifecycleStage, err := parseState(stateBytes, input.StrategyID, input.StrategyVersion)
	if err != nil {
		return BuildResult{}, err
	}
	config, err := parseConfig(string(configBytes))
	if err != nil {
		return BuildResult{}, err
	}
	if input.AsOf < config.StartDate || input.AsOf > config.EndDate {
		return BuildResult{}, fmt.Errorf("%w: as-of outside frozen config", ErrConfiguration)
	}
	regimePath, regimeBytes, err := r.readRelative(strategy.RegimePath, ".yaml")
	if err != nil {
		return BuildResult{}, err
	}
	regime, err := parseRegime(string(regimeBytes))
	if err != nil {
		return BuildResult{}, err
	}
	productPath, productBytes, err := r.readRelative(strategy.ProductPath, ".json")
	if err != nil {
		return BuildResult{}, err
	}
	if err := validateProductSpec(productBytes, input.Product, strategy.ProductSpecID, strategy.ProductVersion); err != nil {
		return BuildResult{}, err
	}
	calendarPath, calendarBytes, err := r.readRelative(filepath.ToSlash(filepath.Join("rules", "calendars", "taifex-"+input.AsOf[:4]+".json")), ".json")
	if err != nil {
		return BuildResult{}, err
	}
	calendar, err := parseCalendar(calendarBytes, input.AsOf[:4])
	if err != nil {
		return BuildResult{}, err
	}
	requestCalendar := calendar
	calendarEvidence := []Evidence{{"official_market_calendar", relative(r.root, calendarPath), hash(calendarBytes)}}
	if strategy.EngineID == strategyengine.DayPriceShockCrossSessionEngineID {
		asOf, _ := time.Parse("2006-01-02", input.AsOf)
		nextDate := asOf.AddDate(0, 0, 1)
		if nextDate.Year() != asOf.Year() {
			nextYear := strconv.Itoa(nextDate.Year())
			nextCalendarPath, nextCalendarBytes, err := r.readRelative(filepath.ToSlash(filepath.Join("rules", "calendars", "taifex-"+nextYear+".json")), ".json")
			if err != nil {
				return BuildResult{}, err
			}
			requestCalendar, err = parseCalendar(nextCalendarBytes, nextYear)
			if err != nil {
				return BuildResult{}, err
			}
			calendarEvidence = append(calendarEvidence, Evidence{"official_next_year_market_calendar", relative(r.root, nextCalendarPath), hash(nextCalendarBytes)})
		}
	}
	rows, evidence, err := r.loadRows(input.Product)
	if err != nil {
		return BuildResult{}, err
	}
	observations, closes, err := buildObservations(rows, input.AsOf, calendar)
	if err != nil {
		return BuildResult{}, err
	}
	tags, err := tagRegimes(closes, regime)
	if err != nil {
		return BuildResult{}, err
	}
	for index := range observations {
		tag, ok := tags[observations[index].Date]
		if !ok {
			return BuildResult{}, fmt.Errorf("%w: curve/regime date alignment", ErrUnavailable)
		}
		observations[index].RegimeDirection, observations[index].RegimeVolatility = tag.direction, tag.volatility
	}
	details, err := strategy.details(config)
	if err != nil {
		return BuildResult{}, err
	}
	request := strategyengine.Request{EngineID: strategy.EngineID, AsOf: input.AsOf, Inputs: strategyengine.StrategyInputs{
		EvaluationWindow: strategyengine.EvaluationWindow{StartDate: config.EvaluationStartDate},
		TermStructure:    strategyengine.TermStructureEvidence{Observations: observations},
		Regime:           strategyengine.RegimeEvidence{Eligibility: strategy.Eligibility}, Details: details,
	}}
	if strategy.EngineID == strategyengine.DayPriceShockCrossSessionEngineID {
		asOf, _ := time.Parse("2006-01-02", input.AsOf)
		nextCalendarDayTrading := isTradingDay(asOf.AddDate(0, 0, 1), requestCalendar)
		request.Inputs.Session.NextCalendarDayTrading = &nextCalendarDayTrading
	}
	prefixEvidence := []Evidence{{"strategy", relative(r.root, definitionPath), hash(definitionBytes)}, {"strategy_state", relative(r.root, statePath), hash(stateBytes)}, {"config", relative(r.root, configPath), hash(configBytes)}, {"regime_spec", relative(r.root, regimePath), hash(regimeBytes)}, {"product_spec", relative(r.root, productPath), hash(productBytes)}}
	prefixEvidence = append(prefixEvidence, calendarEvidence...)
	evidence = append(prefixEvidence, evidence...)
	return BuildResult{Request: request, ConfigStartDate: config.StartDate, ConfigEndDate: config.EndDate, LifecycleStage: lifecycleStage, Evidence: evidence}, nil
}

func parseState(raw []byte, strategyID, strategyVersion string) (string, error) {
	var fields map[string]json.RawMessage
	if json.Unmarshal(raw, &fields) != nil || fields == nil {
		return "", fmt.Errorf("%w: strategy state JSON", ErrIntegrity)
	}
	read := func(key string) (string, error) {
		value, ok := fields[key]
		if !ok {
			return "", fmt.Errorf("%w: strategy state %s", ErrIntegrity, key)
		}
		var text string
		if json.Unmarshal(value, &text) != nil || text == "" || strings.TrimSpace(text) != text {
			return "", fmt.Errorf("%w: strategy state %s", ErrIntegrity, key)
		}
		return text, nil
	}
	id, err := read("strategy_id")
	if err != nil {
		return "", err
	}
	version, err := read("version")
	if err != nil {
		return "", err
	}
	stage, err := read("stage")
	if err != nil {
		return "", err
	}
	if id != strategyID || version != strategyVersion || !validLifecycleStage(stage) {
		return "", fmt.Errorf("%w: strategy state identity/stage", ErrIntegrity)
	}
	return stage, nil
}

func (r *Repository) readRelative(value, extension string) (string, []byte, error) {
	if strings.TrimSpace(value) != value || value == "" || strings.ContainsRune(value, 0) || filepath.IsAbs(value) || filepath.VolumeName(value) != "" {
		return "", nil, fmt.Errorf("%w: non-relative path", ErrConfiguration)
	}
	clean := filepath.Clean(value)
	if clean == "." || clean == ".." || strings.HasPrefix(clean, ".."+string(filepath.Separator)) || !strings.EqualFold(filepath.Ext(clean), extension) {
		return "", nil, fmt.Errorf("%w: path extension or traversal", ErrConfiguration)
	}
	candidate := filepath.Join(r.root, clean)
	resolved, err := filepath.EvalSymlinks(candidate)
	if err != nil || !within(r.root, resolved) {
		return "", nil, fmt.Errorf("%w: path escapes repository", ErrConfiguration)
	}
	info, err := os.Stat(resolved)
	if err != nil || !info.Mode().IsRegular() {
		return "", nil, fmt.Errorf("%w: path is not a regular file", ErrConfiguration)
	}
	bytes, err := os.ReadFile(resolved)
	if err != nil {
		return "", nil, err
	}
	return resolved, bytes, nil
}

type strategySpec struct {
	ID, Version, EngineID, Product, RegimePath, ProductPath, ProductSpecID, ProductVersion string
	Parameters                                                                             map[string]float64
	Eligibility                                                                            []strategyengine.RegimeRule
}

func parseStrategy(text string) (strategySpec, error) {
	values := yamlScalars(text)
	s := strategySpec{ID: values["candidate.strategy_id"], Version: values["candidate.version"], EngineID: values["candidate.engine_id"], Product: values["candidate.market.product"], RegimePath: values["candidate.regime_spec.path"], ProductPath: values["candidate.product_spec.path"], ProductSpecID: values["candidate.product_spec.id"], ProductVersion: values["candidate.product_spec.version"], Parameters: map[string]float64{}}
	for _, key := range []string{"reference_observations", "minimum_reference_observations", "lower_entry_percentile", "upper_entry_percentile", "lower_exit_percentile", "upper_exit_percentile", "minimum_next_to_near_volume_ratio", "maximum_next_to_near_volume_ratio", "minimum_trading_days_to_expiry", "max_holding_days", "shock_percentile", "atr_lookback", "minimum_true_range_atr_ratio"} {
		value, ok := values["candidate.parameters."+key]
		if !ok {
			continue
		}
		number, err := strconv.ParseFloat(value, 64)
		if err != nil {
			return strategySpec{}, fmt.Errorf("%w: strategy parameter %s", ErrConfiguration, key)
		}
		s.Parameters[key] = number
	}
	s.Eligibility = parseEligibility(text)
	if s.ID == "" || s.Version == "" || s.EngineID == "" || s.Product != "TMF" || s.RegimePath == "" || s.ProductPath == "" || len(s.Eligibility) == 0 {
		return strategySpec{}, fmt.Errorf("%w: strategy YAML contract", ErrConfiguration)
	}
	return s, nil
}

func (s strategySpec) details(c config) (strategyengine.StrategyDetails, error) {
	get := func(key string) (float64, bool) {
		if value, ok := c.Values[key]; ok {
			return value, true
		}
		value, ok := s.Parameters[key]
		return value, ok
	}
	number := func(key string) (float64, error) {
		value, ok := get(key)
		if !ok {
			return 0, fmt.Errorf("%w: frozen parameter %s", ErrConfiguration, key)
		}
		return value, nil
	}
	switch s.EngineID {
	case strategyengine.PriorDayCarryIntradayEngineID:
		reference, e1 := number("reference_observations")
		min, e2 := number("minimum_reference_observations")
		low, e3 := number("lower_entry_percentile")
		high, e4 := number("upper_entry_percentile")
		minRatio, e5 := number("minimum_next_to_near_volume_ratio")
		maxRatio, e6 := number("maximum_next_to_near_volume_ratio")
		expiry, e7 := number("minimum_trading_days_to_expiry")
		if err := firstError(e1, e2, e3, e4, e5, e6, e7); err != nil {
			return strategyengine.StrategyDetails{}, err
		}
		return strategyengine.StrategyDetails{PriorDayCarry: &strategyengine.PriorDayCarryParameters{ReferenceObservations: int(reference), MinimumReferenceObservations: int(min), LowerEntryPercentile: low, UpperEntryPercentile: high, MinimumNextToNearVolumeRatio: minRatio, MaximumNextToNearVolumeRatio: maxRatio, MinimumTradingDaysToLastTradingDay: int(expiry)}}, nil
	case strategyengine.DirectionalCarryEngineID:
		reference, e1 := number("reference_observations")
		min, e2 := number("minimum_reference_observations")
		le, e3 := number("lower_entry_percentile")
		ue, e4 := number("upper_entry_percentile")
		lx, e5 := number("lower_exit_percentile")
		ux, e6 := number("upper_exit_percentile")
		minRatio, e7 := number("minimum_next_to_near_volume_ratio")
		maxRatio, e8 := number("maximum_next_to_near_volume_ratio")
		expiry, e9 := number("minimum_trading_days_to_expiry")
		holding, e10 := number("max_holding_days")
		warmup, e11 := number("comparison_warmup")
		if err := firstError(e1, e2, e3, e4, e5, e6, e7, e8, e9, e10, e11); err != nil {
			return strategyengine.StrategyDetails{}, err
		}
		return strategyengine.StrategyDetails{DirectionalCarry: &strategyengine.DirectionalCarryParameters{ReferenceObservations: int(reference), MinimumReferenceObservations: int(min), LowerEntryPercentile: le, UpperEntryPercentile: ue, LowerExitPercentile: lx, UpperExitPercentile: ux, MinimumNextToNearVolumeRatio: minRatio, MaximumNextToNearVolumeRatio: maxRatio, MinimumTradingDaysToLastTradingDay: int(expiry), MaxHoldingDays: int(holding), ComparisonWarmup: int(warmup)}}, nil
	case strategyengine.PriorDayPriceShockIntradayEngineID, strategyengine.DayPriceShockNightEngineID, strategyengine.DayPriceShockCrossSessionEngineID:
		reference, e1 := number("reference_observations")
		min, e2 := number("minimum_reference_observations")
		percentile, e3 := number("shock_percentile")
		atr, e4 := number("atr_lookback")
		ratio, e5 := number("minimum_true_range_atr_ratio")
		expiry, e6 := number("minimum_trading_days_to_expiry")
		if err := firstError(e1, e2, e3, e4, e5, e6); err != nil {
			return strategyengine.StrategyDetails{}, err
		}
		return strategyengine.StrategyDetails{PriceShock: &strategyengine.PriceShockParameters{ReferenceObservations: int(reference), MinimumReferenceObservations: int(min), ShockPercentile: percentile, ATRLookback: int(atr), MinimumTrueRangeATRRatio: ratio, MinimumTradingDaysToLastTradingDay: int(expiry)}}, nil
	}
	return strategyengine.StrategyDetails{}, fmt.Errorf("%w: unsupported engine", ErrConfiguration)
}

type config struct {
	StartDate, EndDate, EvaluationStartDate string
	Values                                  map[string]float64
}

func parseConfig(text string) (config, error) {
	values := yamlScalars(text)
	c := config{StartDate: values["start_date"], EndDate: values["end_date"], EvaluationStartDate: values["evaluation_start_date"], Values: map[string]float64{}}
	if !validDate(c.StartDate) || !validDate(c.EndDate) || !validDate(c.EvaluationStartDate) || c.StartDate > c.EndDate {
		return config{}, fmt.Errorf("%w: config dates", ErrConfiguration)
	}
	for _, key := range []string{"reference_observations", "minimum_reference_observations", "lower_entry_percentile", "upper_entry_percentile", "lower_exit_percentile", "upper_exit_percentile", "minimum_next_to_near_volume_ratio", "maximum_next_to_near_volume_ratio", "minimum_trading_days_to_expiry", "max_holding_days", "shock_percentile", "atr_lookback", "minimum_true_range_atr_ratio", "comparison_warmup"} {
		if raw, ok := values[key]; ok {
			v, e := strconv.ParseFloat(raw, 64)
			if e != nil {
				return config{}, fmt.Errorf("%w: config %s", ErrConfiguration, key)
			}
			c.Values[key] = v
		}
	}
	return c, nil
}

// yamlScalars is deliberately narrow: it accepts only indentation-scoped scalar
// mappings used by frozen Strategy, Config, and Regime files. Unsupported YAML
// shapes are ignored and required fields subsequently fail closed.
func yamlScalars(text string) map[string]string {
	result := map[string]string{}
	type node struct {
		indent int
		key    string
	}
	stack := []node{}
	for _, line := range strings.Split(text, "\n") {
		if strings.TrimSpace(line) == "" || strings.HasPrefix(strings.TrimSpace(line), "#") {
			continue
		}
		indent := len(line) - len(strings.TrimLeft(line, " "))
		trimmed := strings.TrimSpace(line)
		if strings.HasPrefix(trimmed, "-") {
			continue
		}
		colon := strings.Index(trimmed, ":")
		if colon <= 0 {
			continue
		}
		key := strings.TrimSpace(trimmed[:colon])
		raw := strings.TrimSpace(trimmed[colon+1:])
		for len(stack) > 0 && stack[len(stack)-1].indent >= indent {
			stack = stack[:len(stack)-1]
		}
		if raw == "" {
			stack = append(stack, node{indent, key})
			continue
		}
		path := make([]string, 0, len(stack)+1)
		for _, part := range stack {
			path = append(path, part.key)
		}
		path = append(path, key)
		result[strings.Join(path, ".")] = strings.Trim(strings.TrimSpace(strings.Split(raw, " #")[0]), "'\"")
	}
	return result
}

func parseEligibility(text string) []strategyengine.RegimeRule {
	lines := strings.Split(text, "\n")
	active := false
	var rules []strategyengine.RegimeRule
	current := -1
	mode := ""
	for _, line := range lines {
		trimmed := strings.TrimSpace(line)
		if trimmed == "regime_eligibility:" {
			continue
		}
		if strings.HasPrefix(trimmed, "applicable:") {
			active = true
			continue
		}
		if !active {
			continue
		}
		if !strings.HasPrefix(line, " ") || strings.HasPrefix(trimmed, "prohibited:") {
			break
		}
		if strings.HasPrefix(trimmed, "- direction:") {
			rules = append(rules, strategyengine.RegimeRule{Direction: strings.Trim(strings.TrimSpace(strings.TrimPrefix(trimmed, "- direction:")), "'\"")})
			current = len(rules) - 1
			mode = ""
			continue
		}
		if current < 0 {
			continue
		}
		if trimmed == "volatility:" {
			mode = "volatility"
			continue
		}
		if trimmed == "allowed_positions:" {
			mode = "positions"
			continue
		}
		if strings.HasPrefix(trimmed, "- ") {
			value := strings.Trim(strings.TrimSpace(strings.TrimPrefix(trimmed, "- ")), "'\"")
			if mode == "volatility" {
				rules[current].Volatility = append(rules[current].Volatility, value)
			} else if mode == "positions" {
				rules[current].AllowedPositions = append(rules[current].AllowedPositions, value)
			}
		}
	}
	filtered := rules[:0]
	for _, rule := range rules {
		if rule.Direction != "" && len(rule.Volatility) > 0 && len(rule.AllowedPositions) > 0 {
			filtered = append(filtered, rule)
		}
	}
	return filtered
}

type regimeSpec struct {
	SMA, Return, Realized, Annualization, Reference int
	Bull, Bear, Low, High                           float64
}

func parseRegime(text string) (regimeSpec, error) {
	v := yamlScalars(text)
	integer := func(k string) (int, error) {
		n, e := strconv.Atoi(v[k])
		if e != nil {
			return 0, e
		}
		return n, nil
	}
	decimal := func(k string) (float64, error) { n, e := strconv.ParseFloat(v[k], 64); return n, e }
	sma, e1 := integer("dimensions.direction.close_sma_window")
	ret, e2 := integer("dimensions.direction.return_lookback")
	real, e3 := integer("dimensions.volatility.realized_window")
	ann, e4 := integer("dimensions.volatility.annualization_periods")
	ref, e5 := integer("dimensions.volatility.trailing_reference_window")
	bull, e6 := decimal("dimensions.direction.bull.minimum_return")
	bear, e7 := decimal("dimensions.direction.bear.maximum_return")
	low, e8 := decimal("dimensions.volatility.low_percentile")
	high, e9 := decimal("dimensions.volatility.high_percentile")
	if err := firstError(e1, e2, e3, e4, e5, e6, e7, e8, e9); err != nil || sma <= 1 || ret <= 0 || real <= 1 || ann <= 0 || ref <= 1 || low < 0 || high <= low || high > 1 || v["dimensions.volatility.reference_includes_current"] != "false" {
		return regimeSpec{}, fmt.Errorf("%w: regime spec", ErrConfiguration)
	}
	return regimeSpec{sma, ret, real, ann, ref, bull, bear, low, high}, nil
}

type marketRow struct {
	Date, Product, Contract, Session                         string
	Open, High, Low, Close, Settlement, Volume, OpenInterest *float64
}

func (r *Repository) loadRows(product string) ([]marketRow, []Evidence, error) {
	root := filepath.Join(r.root, "workspace", "data", "market", "finmind", "TaiwanFuturesDaily", product)
	resolved, err := filepath.EvalSymlinks(root)
	if err != nil || !within(r.root, resolved) {
		return nil, nil, fmt.Errorf("%w: market root", ErrConfiguration)
	}
	entries, err := os.ReadDir(resolved)
	if err != nil {
		return nil, nil, err
	}
	type manifest struct {
		path    string
		fetched string
		order   int
		value   struct {
			Product  string `json:"product"`
			DataPath string `json:"data_path"`
			SHA      string `json:"sha256"`
		}
	}
	orders := map[string]int{}
	indexPath := filepath.Join(resolved, "latest-index.json")
	if raw, e := os.ReadFile(indexPath); e == nil {
		var value struct {
			Snapshots []struct {
				ManifestPath string `json:"manifest_path"`
			} `json:"snapshots"`
		}
		if json.Unmarshal(raw, &value) != nil {
			return nil, nil, fmt.Errorf("%w: snapshot index", ErrIntegrity)
		}
		for i, item := range value.Snapshots {
			p, e := filepath.EvalSymlinks(item.ManifestPath)
			if e != nil || !within(r.root, p) {
				return nil, nil, fmt.Errorf("%w: snapshot manifest path", ErrIntegrity)
			}
			orders[strings.ToLower(p)] = i
		}
	}
	manifests := []manifest{}
	for _, entry := range entries {
		if entry.IsDir() || !strings.HasSuffix(entry.Name(), ".manifest.json") {
			continue
		}
		path := filepath.Join(resolved, entry.Name())
		raw, e := os.ReadFile(path)
		if e != nil {
			continue
		}
		var value manifest
		if json.Unmarshal(raw, &value.value) != nil || value.value.Product != product || len(value.value.SHA) != 64 {
			continue
		}
		var generic struct {
			FetchedAt string `json:"fetched_at"`
		}
		_ = json.Unmarshal(raw, &generic)
		value.path = path
		value.fetched = generic.FetchedAt
		value.order = -1
		if n, ok := orders[strings.ToLower(path)]; ok {
			value.order = n
		}
		manifests = append(manifests, value)
	}
	if len(manifests) == 0 {
		return nil, nil, fmt.Errorf("%w: manifests", ErrUnavailable)
	}
	sort.Slice(manifests, func(i, j int) bool {
		a, b := manifests[i], manifests[j]
		ai, bi := a.order >= 0, b.order >= 0
		if ai != bi {
			return !ai
		}
		if ai && a.order != b.order {
			return a.order < b.order
		}
		if a.fetched != b.fetched {
			return a.fetched < b.fetched
		}
		return a.path < b.path
	})
	dedup := map[string]marketRow{}
	evidence := []Evidence{}
	for _, m := range manifests {
		manifestBytes, e := os.ReadFile(m.path)
		if e != nil {
			return nil, nil, e
		}
		dataPath, e := filepath.EvalSymlinks(m.value.DataPath)
		if e != nil || !within(r.root, dataPath) {
			return nil, nil, fmt.Errorf("%w: dataset path", ErrIntegrity)
		}
		data, e := os.ReadFile(dataPath)
		if e != nil {
			return nil, nil, e
		}
		if hash(data) != m.value.SHA {
			return nil, nil, fmt.Errorf("%w: dataset SHA", ErrIntegrity)
		}
		evidence = append(evidence, Evidence{"manifest", relative(r.root, m.path), hash(manifestBytes)}, Evidence{"dataset", relative(r.root, dataPath), hash(data)})
		for _, line := range strings.Split(string(data), "\n") {
			if strings.TrimSpace(line) == "" {
				continue
			}
			row, e := parseMarketRow(line)
			if e != nil {
				return nil, nil, e
			}
			key := row.Date + "\x00" + row.Product + "\x00" + row.Contract + "\x00" + row.Session
			dedup[key] = row
		}
	}
	rows := make([]marketRow, 0, len(dedup))
	for _, row := range dedup {
		rows = append(rows, row)
	}
	sort.Slice(rows, func(i, j int) bool {
		if rows[i].Date != rows[j].Date {
			return rows[i].Date < rows[j].Date
		}
		if rows[i].Session != rows[j].Session {
			return rows[i].Session < rows[j].Session
		}
		return rows[i].Contract < rows[j].Contract
	})
	return rows, evidence, nil
}

func parseMarketRow(line string) (marketRow, error) {
	var raw map[string]json.RawMessage
	if json.Unmarshal([]byte(line), &raw) != nil {
		return marketRow{}, fmt.Errorf("%w: JSONL row", ErrIntegrity)
	}
	readString := func(key string) (string, error) {
		var s string
		if json.Unmarshal(raw[key], &s) != nil || s == "" {
			return "", fmt.Errorf("%w: row %s", ErrIntegrity, key)
		}
		return s, nil
	}
	date, e1 := readString("date")
	product, e2 := readString("futures_id")
	contract, e3 := readString("contract_date")
	session, e4 := readString("trading_session")
	if err := firstError(e1, e2, e3, e4); err != nil || !validDate(date) {
		return marketRow{}, fmt.Errorf("%w: row identity", ErrIntegrity)
	}
	number := func(key string) *float64 {
		value, ok := raw[key]
		if !ok || string(value) == "null" || string(value) == "\"\"" {
			return nil
		}
		var n float64
		if json.Unmarshal(value, &n) == nil {
			return &n
		}
		var s string
		if json.Unmarshal(value, &s) == nil {
			if f, e := strconv.ParseFloat(s, 64); e == nil {
				return &f
			}
		}
		return nil
	}
	return marketRow{date, product, contract, session, number("open"), number("max"), number("min"), number("close"), number("settlement_price"), number("volume"), number("open_interest")}, nil
}

func buildObservations(rows []marketRow, asOf string, calendar map[time.Time]bool) ([]strategyengine.Observation, map[string]float64, error) {
	byDate := map[string][]marketRow{}
	for _, row := range rows {
		if row.Session == "position" && row.Date <= asOf {
			byDate[row.Date] = append(byDate[row.Date], row)
		}
	}
	dates := make([]string, 0, len(byDate))
	for date := range byDate {
		dates = append(dates, date)
	}
	sort.Strings(dates)
	if len(dates) == 0 {
		return nil, nil, fmt.Errorf("%w: day data", ErrUnavailable)
	}
	observations := make([]strategyengine.Observation, 0, len(dates))
	closes := map[string]float64{}
	for _, date := range dates {
		rows := byDate[date]
		front, ok := frontRow(rows)
		if ok {
			closes[date] = *front.Close
		}
		obs := curveObservation(date, rows)
		observations = append(observations, obs)
	}
	if len(closes) != len(observations) {
		return nil, nil, fmt.Errorf("%w: regime close series", ErrUnavailable)
	}
	applyExpiry(observations, calendar)
	return observations, closes, nil
}
func frontRow(rows []marketRow) (marketRow, bool) {
	var result marketRow
	found := false
	for _, row := range rows {
		if strings.Contains(row.Contract, "/") || row.Close == nil || row.Volume == nil {
			continue
		}
		if !found || *row.Volume > *result.Volume || (*row.Volume == *result.Volume && row.Contract > result.Contract) {
			result = row
			found = true
		}
	}
	return result, found
}
func curveObservation(date string, rows []marketRow) strategyengine.Observation {
	trade, _ := time.Parse("2006-01-02", date)
	month := trade.Year()*12 + int(trade.Month()) - 1
	type contract struct {
		row   marketRow
		month int
	}
	items := []contract{}
	settle := map[string]float64{}
	open, high, low, close := map[string]float64{}, map[string]float64{}, map[string]float64{}, map[string]float64{}
	for _, row := range rows {
		index, ok := contractIndex(row.Contract)
		if !ok || index < month || row.Volume == nil || *row.Volume <= 0 || !hasPositiveMarketPrice(row) {
			continue
		}
		items = append(items, contract{row, index})
		if row.Settlement != nil && *row.Settlement > 0 {
			settle[row.Contract] = *row.Settlement
		}
		if row.Open != nil && *row.Open > 0 {
			open[row.Contract] = *row.Open
		}
		if row.High != nil && *row.High > 0 {
			high[row.Contract] = *row.High
		}
		if row.Low != nil && *row.Low > 0 {
			low[row.Contract] = *row.Low
		}
		if row.Close != nil && *row.Close > 0 {
			close[row.Contract] = *row.Close
		}
	}
	sort.Slice(items, func(i, j int) bool {
		return items[i].month < items[j].month || (items[i].month == items[j].month && items[i].row.Contract < items[j].row.Contract)
	})
	obs := strategyengine.Observation{Date: date, SettlementByContract: settle, OpenByContract: open, HighByContract: high, LowByContract: low, CloseByContract: close}
	if len(items) < 2 {
		return obs
	}
	near, next := items[0], items[1]
	nearID, nextID := near.row.Contract, next.row.Contract
	obs.NearContract = &nearID
	obs.NextContract = &nextID
	obs.Pair = &strategyengine.ContractPair{Near: nearID, Next: nextID}
	obs.NearOpenInterest = positivePointer(near.row.OpenInterest)
	obs.NextOpenInterest = positivePointer(next.row.OpenInterest)
	ratio := *next.row.Volume / *near.row.Volume
	obs.VolumeRatio = &ratio
	if next.month-near.month != 1 {
		return obs
	}
	if near.row.Settlement == nil || *near.row.Settlement <= 0 || next.row.Settlement == nil || *next.row.Settlement <= 0 {
		return obs
	}
	slope := *next.row.Settlement / *near.row.Settlement - 1
	obs.MonthlySlope = &slope
	obs.Complete = true
	return obs
}
func applyExpiry(observations []strategyengine.Observation, holidays map[time.Time]bool) {
	dates := make([]time.Time, 0, len(observations))
	index := map[string]int{}
	for i, obs := range observations {
		day, _ := time.Parse("2006-01-02", obs.Date)
		dates = append(dates, day)
		index[obs.Date] = i
	}
	last := dates[len(dates)-1]
	for i := range observations {
		obs := &observations[i]
		if obs.NearContract == nil {
			continue
		}
		year, month := parseContract(*obs.NearContract)
		if year == 0 {
			continue
		}
		nominal := thirdWednesday(year, time.Month(month))
		expiry := time.Time{}
		status := "calendar_incomplete"
		if !nominal.After(last) {
			for _, day := range dates {
				if day.Equal(nominal) || (day.After(nominal) && !day.After(nominal.AddDate(0, 0, 14))) {
					expiry = day
					if day.Equal(nominal) {
						status = "nominal_trading_day"
					} else {
						status = "adjusted_to_next_local_trading_day"
					}
					break
				}
			}
		} else if nominal.Year() == last.Year() {
			expiry = nextTradingDay(nominal, holidays)
			if expiry.Equal(nominal) {
				status = "official_schedule_nominal"
			} else {
				status = "official_schedule_adjusted"
			}
		}
		obs.ExpiryCalendarStatus = &status
		if !expiry.IsZero() {
			value := expiry.Format("2006-01-02")
			obs.VerifiedLastTradingDay = &value
			current, _ := time.Parse("2006-01-02", obs.Date)
			days := 0
			if !nominal.After(last) {
				// Historical expiry distance is defined by the observed local
				// trading-day sequence. The annual official calendar is only the
				// fail-closed source for an expiry after the dataset cutoff.
				days = index[value] - index[obs.Date]
			} else {
				days = tradingDaysBetween(current, expiry, holidays)
			}
			obs.TradingDaysToLastTradingDay = &days
		}
	}
}
func tagRegimes(closes map[string]float64, s regimeSpec) (map[string]struct{ direction, volatility string }, error) {
	dates := make([]string, 0, len(closes))
	for date := range closes {
		dates = append(dates, date)
	}
	sort.Strings(dates)
	values := make([]float64, len(dates))
	for i, date := range dates {
		values[i] = closes[date]
		if !finite(values[i]) || values[i] <= 0 {
			return nil, fmt.Errorf("%w: regime close", ErrIntegrity)
		}
	}
	returns := make([]*float64, len(values))
	for i := 1; i < len(values); i++ {
		v := values[i]/values[i-1] - 1
		returns[i] = &v
	}
	realized := make([]*float64, len(values))
	for i := range values {
		if i < s.Realized {
			continue
		}
		sample := returns[i-s.Realized+1 : i+1]
		if len(sample) != s.Realized {
			continue
		}
		numbers := []float64{}
		valid := true
		for _, item := range sample {
			if item == nil {
				valid = false
				break
			}
			numbers = append(numbers, *item)
		}
		if valid {
			mean := 0.
			for _, v := range numbers {
				mean += v
			}
			mean /= float64(len(numbers))
			sum := 0.
			for _, v := range numbers {
				sum += (v - mean) * (v - mean)
			}
			v := math.Sqrt(sum/float64(len(numbers)-1)) * math.Sqrt(float64(s.Annualization))
			realized[i] = &v
		}
	}
	result := map[string]struct{ direction, volatility string }{}
	for i, date := range dates {
		direction := "uncertain"
		if i+1 >= s.SMA && i >= s.Return {
			mean := 0.
			for _, v := range values[i-s.SMA+1 : i+1] {
				mean += v
			}
			mean /= float64(s.SMA)
			ret := values[i]/values[i-s.Return] - 1
			if values[i] > mean && ret >= s.Bull {
				direction = "Bull"
			} else if values[i] < mean && ret <= s.Bear {
				direction = "Bear"
			} else {
				direction = "Sideway"
			}
		}
		volatility := "uncertain"
		if realized[i] != nil && i >= s.Reference {
			prior := []float64{}
			for _, v := range realized[max(0, i-s.Reference):i] {
				if v != nil {
					prior = append(prior, *v)
				}
			}
			if len(prior) == s.Reference {
				low := percentile(prior, s.Low)
				high := percentile(prior, s.High)
				if *realized[i] <= low {
					volatility = "Low"
				} else if *realized[i] >= high {
					volatility = "High"
				} else {
					volatility = "Normal"
				}
			}
		}
		result[date] = struct{ direction, volatility string }{direction, volatility}
	}
	return result, nil
}

func validateProductSpec(raw []byte, product, id, version string) error {
	var value struct {
		Product string `json:"product"`
		ID      string `json:"product_spec_id"`
		Version string `json:"version"`
	}
	if json.Unmarshal(raw, &value) != nil || value.Product != product || value.ID != id || value.Version != version {
		return fmt.Errorf("%w: product spec", ErrConfiguration)
	}
	return nil
}
func parseCalendar(raw []byte, year string) (map[time.Time]bool, error) {
	var value struct {
		CalendarID    string   `json:"calendar_id"`
		Year          int      `json:"year"`
		Market        string   `json:"market"`
		Scheduled     []string `json:"scheduled_non_trading_dates"`
		Extraordinary []struct {
			Date string `json:"date"`
		} `json:"extraordinary_non_trading_dates"`
	}
	if json.Unmarshal(raw, &value) != nil || value.CalendarID != "taifex-futures-market-calendar" || strconv.Itoa(value.Year) != year || value.Market != "TAIFEX" {
		return nil, fmt.Errorf("%w: official calendar", ErrConfiguration)
	}
	result := map[time.Time]bool{}
	for _, text := range append(value.Scheduled, func() []string {
		v := []string{}
		for _, item := range value.Extraordinary {
			v = append(v, item.Date)
		}
		return v
	}()...) {
		date, e := time.Parse("2006-01-02", text)
		if e != nil {
			return nil, fmt.Errorf("%w: calendar date", ErrConfiguration)
		}
		result[date] = true
	}
	return result, nil
}
func canonicalDirectory(path string) (string, error) {
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil {
		return "", err
	}
	info, err := os.Stat(resolved)
	if err != nil || !info.IsDir() {
		return "", ErrConfiguration
	}
	return filepath.Clean(resolved), nil
}
func within(root, path string) bool {
	relative, err := filepath.Rel(root, path)
	return err == nil && relative != ".." && !strings.HasPrefix(relative, ".."+string(filepath.Separator)) && !filepath.IsAbs(relative)
}
func relative(root, path string) string {
	value, _ := filepath.Rel(root, path)
	return filepath.ToSlash(value)
}
func hash(data []byte) string     { value := sha256.Sum256(data); return hex.EncodeToString(value[:]) }
func validDate(value string) bool { _, err := time.Parse("2006-01-02", value); return err == nil }
func validVersion(value string) bool {
	parts := strings.Split(value, ".")
	if len(parts) != 3 {
		return false
	}
	for _, part := range parts {
		if _, err := strconv.Atoi(part); err != nil {
			return false
		}
	}
	return true
}
func validLifecycleStage(value string) bool {
	switch value {
	case "idea", "backtested", "validated_candidate", "experimental_paper", "paper", "live_eligible", "live", "rejected", "retired":
		return true
	}
	return false
}
func safeIdentity(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && !strings.ContainsAny(value, "/\\") && !strings.ContainsRune(value, 0)
}
func supportedEngine(value string) bool {
	switch value {
	case strategyengine.DirectionalCarryEngineID, strategyengine.PriorDayCarryIntradayEngineID, strategyengine.PriorDayPriceShockIntradayEngineID, strategyengine.DayPriceShockNightEngineID, strategyengine.DayPriceShockCrossSessionEngineID:
		return true
	}
	return false
}

func engineSession(value string) (string, bool) {
	switch value {
	case strategyengine.DirectionalCarryEngineID, strategyengine.PriorDayCarryIntradayEngineID, strategyengine.PriorDayPriceShockIntradayEngineID:
		return "day", true
	case strategyengine.DayPriceShockNightEngineID:
		return "night", true
	case strategyengine.DayPriceShockCrossSessionEngineID:
		return "cross_midnight", true
	}
	return "", false
}
func firstError(errors ...error) error {
	for _, err := range errors {
		if err != nil {
			return err
		}
	}
	return nil
}
func contractIndex(value string) (int, bool) {
	year, month := parseContract(value)
	return year*12 + month - 1, year >= 1900 && month >= 1 && month <= 12
}
func parseContract(value string) (int, int) {
	if len(value) != 6 {
		return 0, 0
	}
	year, e1 := strconv.Atoi(value[:4])
	month, e2 := strconv.Atoi(value[4:])
	if e1 != nil || e2 != nil {
		return 0, 0
	}
	return year, month
}
func thirdWednesday(year int, month time.Month) time.Time {
	first := time.Date(year, month, 1, 0, 0, 0, 0, time.UTC)
	offset := (int(time.Wednesday) - int(first.Weekday()) + 7) % 7
	return first.AddDate(0, 0, offset+14)
}
func nextTradingDay(day time.Time, holidays map[time.Time]bool) time.Time {
	for day.Weekday() == time.Saturday || day.Weekday() == time.Sunday || holidays[day] {
		day = day.AddDate(0, 0, 1)
	}
	return day
}

func isTradingDay(day time.Time, holidays map[time.Time]bool) bool {
	return day.Weekday() != time.Saturday && day.Weekday() != time.Sunday && !holidays[day]
}
func tradingDaysBetween(from, to time.Time, holidays map[time.Time]bool) int {
	if from.Equal(to) {
		return 0
	}
	sign := 1
	if from.After(to) {
		from, to = to, from
		sign = -1
	}
	count := 0
	for day := from.AddDate(0, 0, 1); !day.After(to); day = day.AddDate(0, 0, 1) {
		if day.Weekday() != time.Saturday && day.Weekday() != time.Sunday && !holidays[day] {
			count++
		}
	}
	return sign * count
}
func percentile(values []float64, fraction float64) float64 {
	sorted := append([]float64(nil), values...)
	sort.Float64s(sorted)
	position := float64(len(sorted)-1) * fraction
	lower := int(math.Floor(position))
	upper := int(math.Ceil(position))
	if lower == upper {
		return sorted[lower]
	}
	weight := position - float64(lower)
	return sorted[lower]*(1-weight) + sorted[upper]*weight
}
func finite(value float64) bool { return !math.IsNaN(value) && !math.IsInf(value, 0) }
func positivePointer(value *float64) *float64 {
	if value == nil || !finite(*value) || *value <= 0 {
		return nil
	}
	return value
}
func hasPositiveMarketPrice(row marketRow) bool {
	return row.Settlement != nil && finite(*row.Settlement) && *row.Settlement > 0 ||
		row.Close != nil && finite(*row.Close) && *row.Close > 0
}
func max(a, b int) int {
	if a > b {
		return a
	}
	return b
}
