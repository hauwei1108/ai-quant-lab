package dashboard

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
	"slices"
	"strconv"
	"strings"
	"time"
)

type httpHandler struct {
	query DashboardReadModel
}

func newHandler(query DashboardReadModel) http.Handler { return &httpHandler{query: query} }

func (h *httpHandler) ServeHTTP(writer http.ResponseWriter, request *http.Request) {
	if request.Method != http.MethodGet {
		writer.Header().Set("Allow", http.MethodGet)
		writeError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
		return
	}
	if h == nil || h.query == nil {
		writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
		return
	}
	// End CPU projections before the HTTP server's 15-second write deadline.
	ctx, cancel := context.WithTimeout(request.Context(), 10*time.Second)
	defer cancel()
	request = request.WithContext(ctx)
	if strings.HasPrefix(request.URL.Path, "/history/") {
		h.handleHistorical(writer, request, h.query)
		return
	}
	switch request.URL.Path {
	case "/portfolio/positions", "/portfolio/equity", "/status", "/logs":
		h.handleReadOnlyAPI(writer, request)
		return
	}
	tradingDate := request.URL.Query().Get("trading_date")
	switch request.URL.Path {
	case "/paper/session":
		for key := range request.URL.Query() {
			if key != "trading_date" && key != "session" {
				writeError(writer, http.StatusBadRequest, "unsupported_query_parameter")
				return
			}
		}
		query, ok := h.query.(PaperSessionQuery)
		if !ok {
			writeError(writer, http.StatusServiceUnavailable, "paper_observation_unavailable")
			return
		}
		value, err := query.PaperSession(request.Context(), tradingDate, request.URL.Query().Get("session"))
		h.writeResult(writer, value, err)
	case "/today":
		value, err := h.query.Today(request.Context(), tradingDate)
		h.writeResult(writer, value, err)
	case "/position":
		value, err := h.query.Position(request.Context(), tradingDate)
		h.writeResult(writer, value, err)
	case "/trades":
		limit, err := parseLimit(request.URL.Query().Get("limit"))
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_limit")
			return
		}
		value, queryErr := h.query.Trades(request.Context(), tradingDate, limit)
		h.writeResult(writer, value, queryErr)
	case "/pnl":
		value, err := h.query.PNL(request.Context(), tradingDate)
		h.writeResult(writer, value, err)
	case "/timeline":
		value, err := h.query.Timeline(request.Context(), tradingDate)
		h.writeResult(writer, value, err)
	case "/system-status":
		value, err := h.query.SystemStatus(request.Context(), tradingDate)
		h.writeResult(writer, value, err)
	default:
		writeError(writer, http.StatusNotFound, "not_found")
	}
}

func (h *httpHandler) handleHistorical(writer http.ResponseWriter, request *http.Request, query DashboardReadModel) {
	switch request.URL.Path {
	case "/history/bounds":
		value, err := query.HistoryBounds(request.Context())
		h.writeResult(writer, value, err)
	case "/history/performance":
		req, err := parseHistoryRequestStrict(request.URL.Query())
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
		value, queryErr := query.HistoricalPerformance(request.Context(), req)
		h.writeResult(writer, value, queryErr)
	case "/history/trades":
		req, err := parseHistoryRequestStrict(request.URL.Query())
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
		value, queryErr := query.HistoricalTrades(request.Context(), req)
		h.writeResult(writer, value, queryErr)
	case "/history/strategies":
		req, err := parseHistoryRequestStrict(request.URL.Query())
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
		value, queryErr := query.HistoricalStrategies(request.Context(), req)
		h.writeResult(writer, value, queryErr)
	case "/history/operations":
		req, err := parseHistoryRequestStrict(request.URL.Query())
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
		value, queryErr := query.HistoricalOperations(request.Context(), req)
		h.writeResult(writer, value, queryErr)
	case "/history/day":
		value, err := query.HistoricalDay(request.Context(), request.URL.Query().Get("trading_date"))
		h.writeResult(writer, value, err)
	default:
		writeError(writer, http.StatusNotFound, "not_found")
	}
}

// handleReadOnlyAPI serves the Phase 2a routes. Each accepts only its own
// query keys, each at most once; an unknown key is unsupported_query_parameter
// and a bad value invalid_request. A Reader without the route's capability
// answers 503.
func (h *httpHandler) handleReadOnlyAPI(writer http.ResponseWriter, request *http.Request) {
	values := request.URL.Query()
	allowed := map[string][]string{
		"/portfolio/positions": nil,
		"/portfolio/equity":    {"range", "from", "to", "max_points"},
		"/status":              nil,
		"/logs":                {"limit", "before_sequence", "trading_date"},
	}[request.URL.Path]
	for key, list := range values {
		if !slices.Contains(allowed, key) {
			writeError(writer, http.StatusBadRequest, "unsupported_query_parameter")
			return
		}
		if len(list) != 1 {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
	}
	switch request.URL.Path {
	case "/portfolio/positions":
		query, ok := h.query.(PortfolioQuery)
		if !ok {
			writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
			return
		}
		value, err := query.PortfolioPositions(request.Context())
		h.writeResult(writer, value, err)
	case "/portfolio/equity":
		parsed, err := parseEquityRequest(values)
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
		query, ok := h.query.(PortfolioQuery)
		if !ok {
			writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
			return
		}
		value, queryErr := query.PortfolioEquity(request.Context(), parsed)
		h.writeResult(writer, value, queryErr)
	case "/status":
		query, ok := h.query.(StatusQuery)
		if !ok {
			writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
			return
		}
		value, err := query.Status(request.Context())
		h.writeResult(writer, value, err)
	case "/logs":
		parsed, err := parseLogsRequest(values)
		if err != nil {
			writeError(writer, http.StatusBadRequest, "invalid_request")
			return
		}
		query, ok := h.query.(LogsQuery)
		if !ok {
			writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
			return
		}
		value, queryErr := query.Logs(request.Context(), parsed)
		h.writeResult(writer, value, queryErr)
	}
}

// parseEquityRequest validates the equity query: a history range or alias,
// custom dates, and max_points from 50 to 2000 (default 500).
func parseEquityRequest(values map[string][]string) (PortfolioEquityRequest, error) {
	first := func(key string) string {
		if list := values[key]; len(list) > 0 {
			return list[0]
		}
		return ""
	}
	request := PortfolioEquityRequest{Range: HistoryRange(strings.ToLower(strings.TrimSpace(first("range")))), From: first("from"), To: first("to"), MaxPoints: defaultEquityPoints}
	switch request.Range {
	case "":
		request.Range = HistoryRangeAll
	case HistoryRangeToday, HistoryRange7D, "1w", HistoryRange1M, "1month", HistoryRange3M, "3month", HistoryRangeYTD, HistoryRangeAll, HistoryRangeCustom:
	default:
		return PortfolioEquityRequest{}, ErrInvalidHistoryRequest
	}
	if request.Range == HistoryRangeCustom {
		from, err := parseHistoryDate(request.From)
		if err != nil {
			return PortfolioEquityRequest{}, err
		}
		to, err := parseHistoryDate(request.To)
		if err != nil || from.After(to) {
			return PortfolioEquityRequest{}, ErrInvalidHistoryRequest
		}
	} else if request.From != "" || request.To != "" {
		return PortfolioEquityRequest{}, ErrInvalidHistoryRequest
	}
	if value := first("max_points"); value != "" {
		points, err := strconv.Atoi(value)
		if err != nil || points < minEquityPoints || points > maxEquityPoints {
			return PortfolioEquityRequest{}, ErrInvalidHistoryRequest
		}
		request.MaxPoints = points
	}
	return request, nil
}

// parseLogsRequest validates the logs query: limit 1 to 500 (default 100), a
// positive before_sequence and a trading_date.
func parseLogsRequest(values map[string][]string) (LogsRequest, error) {
	first := func(key string) string {
		if list := values[key]; len(list) > 0 {
			return list[0]
		}
		return ""
	}
	request := LogsRequest{Limit: defaultLogRows}
	if value := first("limit"); value != "" {
		limit, err := strconv.Atoi(value)
		if err != nil || limit < 1 || limit > maxLogRows {
			return LogsRequest{}, ErrInvalidHistoryRequest
		}
		request.Limit = limit
	}
	if value := first("before_sequence"); value != "" {
		before, err := strconv.ParseInt(value, 10, 64)
		if err != nil || before < 1 {
			return LogsRequest{}, ErrInvalidHistoryRequest
		}
		request.BeforeSequence = before
	}
	if value := first("trading_date"); value != "" {
		if !validDate(value) {
			return LogsRequest{}, ErrInvalidHistoryRequest
		}
		request.TradingDate = value
	}
	return request, nil
}

func (h *httpHandler) writeResult(writer http.ResponseWriter, value any, err error) {
	if err != nil {
		status := http.StatusServiceUnavailable
		code := "dashboard_unavailable"
		if errors.Is(err, context.DeadlineExceeded) {
			status, code = http.StatusGatewayTimeout, "request_timeout"
		}
		if errors.Is(err, ErrInvalidTradingDate) || errors.Is(err, ErrInvalidConfig) || errors.Is(err, ErrInvalidHistoryRequest) {
			status, code = http.StatusBadRequest, "invalid_request"
		}
		writeError(writer, status, code)
		return
	}
	writeJSON(writer, http.StatusOK, value)
}

func parseHistoryRequestStrict(values map[string][]string) (HistoryRequest, error) {
	return parseHistoryRequestValue(values)
}

func parseHistoryRequestValue(values map[string][]string) (HistoryRequest, error) {
	first := func(key string) string {
		if value := values[key]; len(value) > 0 {
			return value[0]
		}
		return ""
	}
	request := HistoryRequest{Range: HistoryRange(strings.ToLower(strings.TrimSpace(first("range")))), From: first("from"), To: first("to"), StrategyID: first("strategy_id"), Product: first("product"), Side: first("side")}
	if value := first("limit"); value != "" {
		limit, err := strconv.Atoi(value)
		if err != nil || limit < 1 || limit > 500 {
			return HistoryRequest{}, ErrInvalidHistoryRequest
		}
		request.Limit = limit
	}
	if value := first("offset"); value != "" {
		offset, err := strconv.Atoi(value)
		if err != nil || offset < 0 {
			return HistoryRequest{}, ErrInvalidHistoryRequest
		}
		request.Offset = offset
	}
	return request, nil
}

func parseLimit(value string) (int, error) {
	if strings.TrimSpace(value) == "" {
		return 20, nil
	}
	limit, err := strconv.Atoi(value)
	if err != nil || limit < 1 || limit > 100 {
		return 0, ErrInvalidConfig
	}
	return limit, nil
}

func writeJSON(writer http.ResponseWriter, status int, value any) {
	writer.Header().Set("Content-Type", "application/json; charset=utf-8")
	writer.Header().Set("Cache-Control", "no-store")
	writer.WriteHeader(status)
	_ = json.NewEncoder(writer).Encode(value)
}

func writeError(writer http.ResponseWriter, status int, code string) {
	writeJSON(writer, status, map[string]any{"error": code})
}
