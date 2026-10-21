package dashboard

import (
	"context"
	"fmt"
	"io"
	"path/filepath"
	"strings"
	"sync"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// DataSourceStatus reports whether the read-only Runtime store is open. The
// health endpoint exposes it so a Dashboard that is up but cannot read Evidence
// is distinguishable from one that is serving data.
type DataSourceStatus interface {
	DataSourceAvailable(context.Context) bool
}

// LazyReader opens the read-only Reader on first use and retries after a
// failure, so the Dashboard stays up while the Runtime store is briefly
// unreadable, for example while Paper is stopped and the WAL index is absent
// (issue #102). Until the store opens every query fails with
// ErrDatabaseUnavailable, which the handler maps to dashboard_unavailable.
type LazyReader struct {
	config      Config
	retry       time.Duration
	now         func() time.Time
	log         io.Writer
	mu          sync.Mutex
	reader      *Reader
	nextAttempt time.Time
	// calendars serve /api/status while no Reader is open; loaded once.
	calendarsOnce sync.Once
	calendars     calendarSet
}

// NewLazyReader validates the configuration now, so an invalid mode or path
// still fails closed at start, and defers only opening the store.
func NewLazyReader(config Config, retry time.Duration, log io.Writer) (*LazyReader, error) {
	if (config.Mode != ModePaper && config.Mode != ModeLive) || strings.TrimSpace(config.RuntimeDBPath) == "" || retry <= 0 {
		return nil, ErrInvalidConfig
	}
	now := config.Now
	if now == nil {
		now = time.Now
	}
	config.evidenceSlots = make(chan struct{}, evidenceAcquisitionSlots)
	config.evidenceRoutes = make(chan struct{}, evidenceRouteSlots)
	config.evidenceCache = newEvidenceCache(config.evidenceSlots, log)
	config.contextCache = &runtimeContextCache{}
	return &LazyReader{config: config, retry: retry, now: now, log: log}, nil
}

func (l *LazyReader) current(ctx context.Context) (*Reader, error) {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.reader != nil {
		if !l.reader.replaced() {
			return l.reader, nil
		}
		// The Runtime file was replaced at its path: open the new one now
		// (this is not a store failure, so the retry interval does not apply).
		_ = l.reader.Close()
		l.reader = nil
	}
	if l.now().Before(l.nextAttempt) {
		return nil, ErrDatabaseUnavailable
	}
	reader, err := Open(ctx, l.config)
	if err != nil {
		l.nextAttempt = l.now().Add(l.retry)
		if l.log != nil {
			// The Host status classifies this exact sentence (aiql-host report_dashboard_journal).
			fmt.Fprintln(l.log, "dashboard data source is unavailable")
		}
		return nil, ErrDatabaseUnavailable
	}
	l.reader = reader
	// Build the generations now (cmd/aiql-dashboard opens the store at start
	// with a health check), not when the first history request arrives and
	// waits for, and times out on, the cold build.
	reader.warm()
	return reader, nil
}

// DataSourceAvailable reads the store now: an opened store that stops being
// readable is closed and reopened after the retry interval. A check that
// failed because the health request itself ended says nothing about the
// store, so it never closes the Reader.
func (l *LazyReader) DataSourceAvailable(ctx context.Context) bool {
	reader, err := l.current(ctx)
	if err != nil {
		return false
	}
	if verifyDashboardSchema(ctx, reader.db) == nil {
		return true
	}
	if ctx.Err() != nil {
		return false
	}
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.reader == reader {
		_ = reader.Close()
		l.reader = nil
		l.nextAttempt = l.now().Add(l.retry)
	}
	return false
}

func (l *LazyReader) Close() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.reader == nil {
		return nil
	}
	return l.reader.Close()
}

func (l *LazyReader) Today(ctx context.Context, tradingDate string) (TodayResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return TodayResponse{}, err
	}
	return reader.Today(ctx, tradingDate)
}

func (l *LazyReader) Position(ctx context.Context, tradingDate string) (PositionResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return PositionResponse{}, err
	}
	return reader.Position(ctx, tradingDate)
}

func (l *LazyReader) Trades(ctx context.Context, tradingDate string, limit int) (TradesResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return TradesResponse{}, err
	}
	return reader.Trades(ctx, tradingDate, limit)
}

func (l *LazyReader) PNL(ctx context.Context, tradingDate string) (PNLResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return PNLResponse{}, err
	}
	return reader.PNL(ctx, tradingDate)
}

func (l *LazyReader) Timeline(ctx context.Context, tradingDate string) (TimelineResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return TimelineResponse{}, err
	}
	return reader.Timeline(ctx, tradingDate)
}

func (l *LazyReader) SystemStatus(ctx context.Context, tradingDate string) (SystemStatusResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return SystemStatusResponse{}, err
	}
	return reader.SystemStatus(ctx, tradingDate)
}

func (l *LazyReader) HistoryBounds(ctx context.Context) (HistoryBoundsResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return HistoryBoundsResponse{}, err
	}
	return reader.HistoryBounds(ctx)
}

func (l *LazyReader) HistoricalPerformance(ctx context.Context, request HistoryRequest) (HistoricalPerformanceResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return HistoricalPerformanceResponse{}, err
	}
	return reader.HistoricalPerformance(ctx, request)
}

func (l *LazyReader) HistoricalTrades(ctx context.Context, request HistoryRequest) (HistoricalTradesResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return HistoricalTradesResponse{}, err
	}
	return reader.HistoricalTrades(ctx, request)
}

func (l *LazyReader) HistoricalStrategies(ctx context.Context, request HistoryRequest) (HistoricalStrategiesResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return HistoricalStrategiesResponse{}, err
	}
	return reader.HistoricalStrategies(ctx, request)
}

func (l *LazyReader) HistoricalOperations(ctx context.Context, request HistoryRequest) (HistoricalOperationsResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return HistoricalOperationsResponse{}, err
	}
	return reader.HistoricalOperations(ctx, request)
}

func (l *LazyReader) HistoricalDay(ctx context.Context, tradingDate string) (HistoricalDayResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return HistoricalDayResponse{}, err
	}
	return reader.HistoricalDay(ctx, tradingDate)
}

func (l *LazyReader) PaperSession(ctx context.Context, day, session string) (paperday.PortfolioSessionObservation, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, err
	}
	return reader.PaperSession(ctx, day, session)
}

func (l *LazyReader) PortfolioPositions(ctx context.Context) (PortfolioPositionsResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return PortfolioPositionsResponse{}, err
	}
	return reader.PortfolioPositions(ctx)
}

func (l *LazyReader) PortfolioEquity(ctx context.Context, request PortfolioEquityRequest) (PortfolioEquityResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return PortfolioEquityResponse{}, err
	}
	return reader.PortfolioEquity(ctx, request)
}

func (l *LazyReader) Logs(ctx context.Context, request LogsRequest) (LogsResponse, error) {
	reader, err := l.current(ctx)
	if err != nil {
		return LogsResponse{}, err
	}
	return reader.Logs(ctx, request)
}

// Status answers also while the store cannot be opened: the clock, the
// runtime context and the generations the shared cache still holds (reported
// unverified), with the Runtime store unavailable.
func (l *LazyReader) Status(ctx context.Context) (StatusResponse, error) {
	if ctx == nil {
		return StatusResponse{}, ErrInvalidConfig
	}
	if reader, err := l.current(ctx); err == nil {
		return reader.Status(ctx)
	}
	l.calendarsOnce.Do(func() { l.calendars = loadCalendarSet(l.config.RepositoryRoot) })
	path := l.config.RuntimeDBPath
	if absolute, err := filepath.Abs(path); err == nil {
		path = absolute
	}
	in := statusInputs{now: l.now(), mode: l.config.Mode, calendars: &l.calendars, context: l.config.contextCache.read(path), runtimeDB: "unavailable", operationLog: "not_configured", cache: l.config.evidenceCache}
	in.runtime = in.cache.runtime.current.Load()
	if strings.TrimSpace(l.config.OperationLogDBPath) != "" {
		in.operationLog = "unavailable"
		if in.operations = in.cache.operations.current.Load(); in.operations != nil {
			in.operationLog = "available"
		}
	}
	in.tables = statusTables{alerts: StatusAlerts{Status: "unavailable", Resolution: "unknown", Latest: []StatusAlert{}}}
	return composeStatus(in), ctx.Err()
}
