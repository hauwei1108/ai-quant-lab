package dashboard

import (
	"context"
	"encoding/json"
	"errors"
	"net/http"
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
