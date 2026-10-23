package dashboard

import (
	"bytes"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// The contract fixture is the read model the frontend validates
// (frontend/contract). Each section must decode into its Go type with no
// unknown field, re-encode to exactly the fixture's keys at every level, carry
// SchemaVersion wherever a schema_version appears, and show every omitempty
// field of the Dashboard's types at least once.

const contractFixturePath = "../../frontend/contract/dashboard-read-model-v2.json"

type dashboardContractFixture struct {
	SchemaVersion         int             `json:"schema_version"`
	HistoricalDay         json.RawMessage `json:"historical_day"`
	HistoricalPerformance json.RawMessage `json:"historical_performance"`
	HistoricalTrades      json.RawMessage `json:"historical_trades"`
	HistoricalStrategies  json.RawMessage `json:"historical_strategies"`
	HistoricalOperations  json.RawMessage `json:"historical_operations"`
	PortfolioPositions    json.RawMessage `json:"portfolio_positions"`
	// PortfolioPositionsCases are the books the main example cannot show:
	// a pending order and an untrusted ledger's last verified state.
	PortfolioPositionsCases []json.RawMessage `json:"portfolio_positions_cases"`
	PortfolioEquity         json.RawMessage   `json:"portfolio_equity"`
	Status                  json.RawMessage   `json:"status"`
	Logs                    json.RawMessage   `json:"logs"`
}

func TestDashboardReadModelContractFixture(t *testing.T) {
	raw, err := os.ReadFile(filepath.FromSlash(contractFixturePath))
	if err != nil {
		t.Fatal(err)
	}
	var fixture dashboardContractFixture
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err = decoder.Decode(&fixture); err != nil {
		t.Fatal(err)
	}
	if fixture.SchemaVersion != SchemaVersion {
		t.Fatalf("fixture schema=%d want=%d", fixture.SchemaVersion, SchemaVersion)
	}
	var document any
	if err = json.Unmarshal(raw, &document); err != nil {
		t.Fatal(err)
	}
	assertSchemaVersions(t, document, "fixture")

	var day HistoricalDayResponse
	var performance HistoricalPerformanceResponse
	var trades HistoricalTradesResponse
	var strategies HistoricalStrategiesResponse
	var operations HistoricalOperationsResponse
	var positions PortfolioPositionsResponse
	var equity PortfolioEquityResponse
	var status StatusResponse
	var logs LogsResponse
	sections := []struct {
		name    string
		payload json.RawMessage
		value   any
	}{
		{"historical_day", fixture.HistoricalDay, &day},
		{"historical_performance", fixture.HistoricalPerformance, &performance},
		{"historical_trades", fixture.HistoricalTrades, &trades},
		{"historical_strategies", fixture.HistoricalStrategies, &strategies},
		{"historical_operations", fixture.HistoricalOperations, &operations},
		{"portfolio_positions", fixture.PortfolioPositions, &positions},
		{"portfolio_equity", fixture.PortfolioEquity, &equity},
		{"status", fixture.Status, &status},
		{"logs", fixture.Logs, &logs},
	}
	cases := make([]PortfolioPositionsResponse, len(fixture.PortfolioPositionsCases))
	for index := range cases {
		sections = append(sections, struct {
			name    string
			payload json.RawMessage
			value   any
		}{fmt.Sprintf("portfolio_positions_cases[%d]", index), fixture.PortfolioPositionsCases[index], &cases[index]})
	}
	seen := map[string]bool{}
	for _, section := range sections {
		strict := json.NewDecoder(bytes.NewReader(section.payload))
		strict.DisallowUnknownFields()
		if err = strict.Decode(section.value); err != nil {
			t.Fatalf("%s: %v", section.name, err)
		}
		var want any
		if err = json.Unmarshal(section.payload, &want); err != nil {
			t.Fatal(err)
		}
		var got any
		if err = json.Unmarshal(marshalContract(t, section.value), &got); err != nil {
			t.Fatal(err)
		}
		assertSameKeys(t, section.name, want, got)
		markOmitemptySeen(reflect.ValueOf(section.value).Elem(), seen)
	}
	required := map[string]bool{}
	for _, section := range sections {
		collectOmitempty(reflect.TypeOf(section.value).Elem(), required, map[reflect.Type]bool{})
	}
	missing := []string{}
	for field := range required {
		if !seen[field] {
			missing = append(missing, field)
		}
	}
	sort.Strings(missing)
	if len(missing) > 0 {
		t.Fatalf("the fixture never shows these omitempty fields: %v", missing)
	}

	// The fixture covers what the frontend depends on.
	if day.Mode != ModePaper || day.Trades.PartialRecords == nil || *day.Trades.PartialRecords != 1 || day.Integrity.Chain != "verified" {
		t.Fatalf("day contract=%+v", day.ResponseMeta)
	}
	if day.Today.Selection == nil || day.Today.Selection.SelectorVersion == nil || *day.Today.Selection.SelectorVersion != "2.0.0" {
		t.Fatalf("selection contract=%+v", day.Today.Selection)
	}
	if !reflect.DeepEqual(day.Timeline.ExpectedStages, ExpectedTimelineStages) {
		t.Fatalf("expected stages %v, Go %v", day.Timeline.ExpectedStages, ExpectedTimelineStages)
	}
	evidence := map[string]bool{}
	for _, point := range performance.Daily {
		evidence[point.DayEvidence] = true
	}
	for _, class := range []dayEvidence{dayClosed, dayIdleFlat, dayProvenWithoutMarker, dayInProgress, dayUnknown, dayPreLedger, dayFuture} {
		if !evidence[string(class)] {
			t.Fatalf("the performance fixture lacks day_evidence %s", class)
		}
	}
	permanent := performanceUnknownFields(PerformanceMetrics{})[:4]
	for _, field := range permanent {
		if !contains(performance.UnknownFields, field) {
			t.Fatalf("performance fixture lacks the permanent unknown field %s", field)
		}
	}
	lifecycles := map[string]bool{}
	short, multiDay := false, false
	for _, trade := range trades.Trades {
		lifecycles[trade.Lifecycle] = true
		short = short || valueOrEmpty(trade.Direction) == "short"
		multiDay = multiDay || trade.Lifecycle == lifecycleClosed && valueOrEmpty(trade.EntryTradingDate) != valueOrEmpty(trade.ExitTradingDate)
	}
	if !lifecycles[lifecycleClosed] || !lifecycles[lifecycleOpen] || !lifecycles[lifecycleObservation] || !short || !multiDay {
		t.Fatalf("the trades fixture must hold a closed multi-day trip, a short lot, an open lot and an observation: %+v", lifecycles)
	}
	if trades.TotalRecords == nil || trades.UndatedRecords == nil || strategies.UnknownStrategyRecords == nil || operations.TotalRecords == nil {
		t.Fatalf("history counts lost null-or-number contract")
	}
	if positions.Status != positionsHolding || len(positions.Positions) != 1 || positions.Positions[0].Lane != string(multidaypaper.MultiDayLane) || positions.Positions[0].UnrealizedPNLTWD == nil {
		t.Fatalf("the positions fixture must hold one multi-day lot: %+v", positions)
	}
	pendingCase, verifiedCase := false, false
	for _, value := range cases {
		pendingCase = pendingCase || value.PendingOrder != nil && value.PendingOrder.CloseReason != nil && contains(value.StatusReasons, reasonPositionsPending) && valueOrEmpty(value.Account.UnrealizedReason) == string(markReasonPending)
		verifiedCase = verifiedCase || value.LastVerifiedState != nil && value.Positions == nil && contains(value.StatusReasons, reasonLedgerUntrusted)
	}
	if !pendingCase || !verifiedCase {
		t.Fatalf("the positions cases must show a pending close (unrealized_reason pending_order) and an untrusted ledger's last verified state: %+v", cases)
	}
	gaps := 0
	for _, point := range equity.Points {
		if point.Kind == equityKindGap {
			gaps++
		}
	}
	if gaps != 2 || equity.Summary.EndStatus != equityEndStale || equity.Summary.MissedGapCount != 2 || equity.Points[len(equity.Points)-1].Kind != equityKindGap {
		t.Fatalf("the equity fixture must hold one missed gap and one trailing gap: %+v", equity.Summary)
	}
	if status.Clock.CurrentTradingDate == nil || len(status.Commands.Items) == 0 || len(status.Alerts.Latest) == 0 {
		t.Fatalf("status fixture %+v", status.Clock)
	}
	for _, field := range statusPermanentUnknowns {
		if !contains(status.UnknownFields, field) {
			t.Fatalf("the status fixture lacks the permanent unknown field %s", field)
		}
	}
	details := map[string]bool{}
	invalidRow := false
	for _, row := range logs.Rows {
		details[row.DetailsStatus] = true
		invalidRow = invalidRow || row.RowStatus == "invalid" && len(row.InvalidFields) > 0
	}
	if !details["allowlisted"] || !details["invalid_json"] || !details["omitted_size"] || !invalidRow {
		t.Fatalf("the logs fixture must hold allowlisted, invalid_json, omitted_size and invalid rows: %+v", details)
	}
}

func marshalContract(t *testing.T, value any) []byte {
	t.Helper()
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return encoded
}

// assertSchemaVersions requires every schema_version in the document to be
// SchemaVersion.
func assertSchemaVersions(t *testing.T, value any, location string) {
	t.Helper()
	switch typed := value.(type) {
	case map[string]any:
		for key, child := range typed {
			if key == "schema_version" && child != float64(SchemaVersion) {
				t.Fatalf("%s.schema_version=%v want %d", location, child, SchemaVersion)
			}
			assertSchemaVersions(t, child, location+"."+key)
		}
	case []any:
		for _, child := range typed {
			assertSchemaVersions(t, child, location+"[]")
		}
	}
}

// assertSameKeys compares the key sets of two decoded JSON documents at every
// level. Go drops an empty omitempty field when it re-encodes, so a fixture
// that writes one empty (or misses a required key) fails here.
func assertSameKeys(t *testing.T, location string, want, got any) {
	t.Helper()
	switch wanted := want.(type) {
	case map[string]any:
		have, ok := got.(map[string]any)
		if !ok {
			t.Fatalf("%s: fixture has an object, Go encodes %T", location, got)
		}
		for key := range wanted {
			if _, found := have[key]; !found {
				t.Fatalf("%s: fixture key %q is not encoded by the Go type", location, key)
			}
		}
		for key := range have {
			if _, found := wanted[key]; !found {
				t.Fatalf("%s: the Go type encodes %q, which the fixture lacks", location, key)
			}
		}
		for key, child := range wanted {
			assertSameKeys(t, location+"."+key, child, have[key])
		}
	case []any:
		have, ok := got.([]any)
		if !ok || len(have) != len(wanted) {
			t.Fatalf("%s: array length differs", location)
		}
		for index := range wanted {
			assertSameKeys(t, location+"[]", wanted[index], have[index])
		}
	}
}

func jsonName(field reflect.StructField) (string, bool) {
	tag := field.Tag.Get("json")
	if tag == "-" || !field.IsExported() {
		return "", false
	}
	name, options, _ := strings.Cut(tag, ",")
	if name == "" {
		name = field.Name
	}
	return name, strings.Contains(","+options+",", ",omitempty,")
}

// collectOmitempty lists the omitempty fields of the Dashboard's own types
// reachable from typ.
func collectOmitempty(typ reflect.Type, result map[string]bool, visited map[reflect.Type]bool) {
	for typ.Kind() == reflect.Pointer || typ.Kind() == reflect.Slice || typ.Kind() == reflect.Map {
		typ = typ.Elem()
	}
	if typ.Kind() != reflect.Struct || visited[typ] {
		return
	}
	visited[typ] = true
	for index := 0; index < typ.NumField(); index++ {
		field := typ.Field(index)
		if field.Anonymous {
			collectOmitempty(field.Type, result, visited)
			continue
		}
		name, omitempty := jsonName(field)
		if name == "" {
			continue
		}
		if omitempty && typ.PkgPath() == reflect.TypeOf(Reader{}).PkgPath() {
			result[typ.Name()+"."+name] = true
		}
		collectOmitempty(field.Type, result, visited)
	}
}

// markOmitemptySeen records the omitempty fields value holds non-empty.
func markOmitemptySeen(value reflect.Value, seen map[string]bool) {
	switch value.Kind() {
	case reflect.Pointer, reflect.Interface:
		if !value.IsNil() {
			markOmitemptySeen(value.Elem(), seen)
		}
	case reflect.Slice, reflect.Array:
		for index := 0; index < value.Len(); index++ {
			markOmitemptySeen(value.Index(index), seen)
		}
	case reflect.Struct:
		typ := value.Type()
		for index := 0; index < typ.NumField(); index++ {
			field := typ.Field(index)
			if field.Anonymous {
				markOmitemptySeen(value.Field(index), seen)
				continue
			}
			name, omitempty := jsonName(field)
			if name == "" {
				continue
			}
			if omitempty && !value.Field(index).IsZero() {
				seen[typ.Name()+"."+name] = true
			}
			markOmitemptySeen(value.Field(index), seen)
		}
	}
}
