package dashboard

import (
	"encoding/json"
	"errors"
	"net/http"
	"strconv"
	"strings"
)

type httpHandler struct {
	query Query
}

func newHandler(query Query) http.Handler { return &httpHandler{query: query} }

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
	tradingDate := request.URL.Query().Get("trading_date")
	switch request.URL.Path {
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

func (h *httpHandler) writeResult(writer http.ResponseWriter, value any, err error) {
	if err != nil {
		status := http.StatusServiceUnavailable
		code := "dashboard_unavailable"
		if errors.Is(err, ErrInvalidTradingDate) || errors.Is(err, ErrInvalidConfig) {
			status, code = http.StatusBadRequest, "invalid_request"
		}
		writeError(writer, status, code)
		return
	}
	writeJSON(writer, http.StatusOK, value)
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
