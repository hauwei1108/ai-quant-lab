package dashboard

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

// phase2Query records the parsed requests of the Phase 2a routes.
type phase2Query struct {
	fakeQuery
	equity PortfolioEquityRequest
	logs   LogsRequest
}

func (q *phase2Query) PortfolioPositions(context.Context) (PortfolioPositionsResponse, error) {
	return PortfolioPositionsResponse{Status: positionsFlat, Positions: []PortfolioLot{}}, nil
}

func (q *phase2Query) PortfolioEquity(_ context.Context, request PortfolioEquityRequest) (PortfolioEquityResponse, error) {
	q.equity = request
	return PortfolioEquityResponse{Points: []EquityPoint{}}, nil
}

func (q *phase2Query) Status(context.Context) (StatusResponse, error) { return StatusResponse{}, nil }

func (q *phase2Query) Logs(_ context.Context, request LogsRequest) (LogsResponse, error) {
	q.logs = request
	return LogsResponse{Rows: []LogRow{}}, nil
}

// TestPhase2RoutesValidateQueries: GET only, each route's own keys at most
// once, bounded values, and 503 from a Reader without the capability.
func TestPhase2RoutesValidateQueries(t *testing.T) {
	query := &phase2Query{}
	handler := Handler(query)
	serve := func(method, target string) (int, string) {
		response := httptest.NewRecorder()
		handler.ServeHTTP(response, httptest.NewRequest(method, target, nil))
		var body struct {
			Error string `json:"error"`
		}
		_ = json.Unmarshal(response.Body.Bytes(), &body)
		return response.Code, body.Error
	}
	for target, want := range map[string]struct {
		code  int
		error string
	}{
		"/portfolio/positions":                                         {http.StatusOK, ""},
		"/portfolio/positions?range=all":                               {http.StatusBadRequest, "unsupported_query_parameter"},
		"/portfolio/equity":                                            {http.StatusOK, ""},
		"/portfolio/equity?range=1w&max_points=50":                     {http.StatusOK, ""},
		"/portfolio/equity?range=custom&from=2026-09-01&to=2026-09-30": {http.StatusOK, ""},
		"/portfolio/equity?range=custom&from=2026-09-30&to=2026-09-01": {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?range=custom&from=2026-09-01":               {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?range=7d&from=2026-09-01":                   {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?range=week":                                 {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?max_points=49":                              {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?max_points=2001":                            {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?max_points=abc":                             {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?range=all&range=7d":                         {http.StatusBadRequest, "invalid_request"},
		"/portfolio/equity?strategy_id=x":                              {http.StatusBadRequest, "unsupported_query_parameter"},
		"/status":                                                      {http.StatusOK, ""},
		"/status?trading_date=2026-09-14":                              {http.StatusBadRequest, "unsupported_query_parameter"},
		"/logs":                                                        {http.StatusOK, ""},
		"/logs?limit=500&before_sequence=10&trading_date=2026-09-14":   {http.StatusOK, ""},
		"/logs?limit=0":                                                {http.StatusBadRequest, "invalid_request"},
		"/logs?limit=501":                                              {http.StatusBadRequest, "invalid_request"},
		"/logs?before_sequence=0":                                      {http.StatusBadRequest, "invalid_request"},
		"/logs?trading_date=2026-02-30":                                {http.StatusBadRequest, "invalid_request"},
		"/logs?offset=1":                                               {http.StatusBadRequest, "unsupported_query_parameter"},
	} {
		if code, errorCode := serve(http.MethodGet, target); code != want.code || errorCode != want.error {
			t.Fatalf("%s: %d %q, want %d %q", target, code, errorCode, want.code, want.error)
		}
	}
	serve(http.MethodGet, "/portfolio/equity?range=1w&max_points=50")
	if query.equity.Range != "1w" || query.equity.MaxPoints != 50 {
		t.Fatalf("equity request %+v", query.equity)
	}
	serve(http.MethodGet, "/portfolio/equity")
	if query.equity.Range != HistoryRangeAll || query.equity.MaxPoints != defaultEquityPoints {
		t.Fatalf("default equity request %+v", query.equity)
	}
	serve(http.MethodGet, "/logs")
	if query.logs.Limit != defaultLogRows || query.logs.BeforeSequence != 0 || query.logs.TradingDate != "" {
		t.Fatalf("default logs request %+v", query.logs)
	}
	for _, target := range []string{"/portfolio/positions", "/portfolio/equity", "/status", "/logs"} {
		if code, errorCode := serve(http.MethodPost, target); code != http.StatusMethodNotAllowed || errorCode != "method_not_allowed" {
			t.Fatalf("POST %s: %d %s", target, code, errorCode)
		}
	}
	plain := Handler(&fakeQuery{})
	for _, target := range []string{"/portfolio/positions", "/portfolio/equity", "/status", "/logs"} {
		response := httptest.NewRecorder()
		plain.ServeHTTP(response, httptest.NewRequest(http.MethodGet, target, nil))
		if response.Code != http.StatusServiceUnavailable {
			t.Fatalf("%s without the capability: %d", target, response.Code)
		}
	}
}
