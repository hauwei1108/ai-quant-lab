package dashboard

import (
	"context"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type PaperSessionQuery interface {
	PaperSession(context.Context, string, string) (paperday.PortfolioSessionObservation, error)
}

var observedReleaseID = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$`)

// PaperSession accepts only a date/session. Binding, calendar, mode and database
// come from this server's fixed read-only sources, never from HTTP parameters.
func (r *Reader) PaperSession(ctx context.Context, day, session string) (paperday.PortfolioSessionObservation, error) {
	if r.mode != ModePaper || session != "day" && session != "night" {
		return paperday.PortfolioSessionObservation{}, ErrInvalidConfig
	}
	now := r.now().In(taipei)
	// The default day is the current cycle trading day; the calendar is the
	// Reader's, loaded once (trading_day.go).
	resolved, _, err := r.resolveTradingDay(day)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, err
	}
	day = resolved
	year, _ := strconv.Atoi(day[:4])
	calendar, found := r.calendars.calendar(year)
	if !found {
		return paperday.PortfolioSessionObservation{}, ErrDatabaseUnavailable
	}
	unknown := func(code string) (paperday.PortfolioSessionObservation, error) {
		return paperday.ObservePortfolioSession(now, opsruntime.PortfolioSessionEvidence{TradingDate: day, Session: session, ObservedAt: now, SelectionAction: "not_observed", CashCategory: "unknown", DecisionReason: "not_observed", Unknowns: []string{code}, LiveEffect: "none"}, nil), nil
	}
	// The read-only Store verifies the whole Runtime chain for every session
	// observation, so it shares the Evidence slot with generation builds and
	// revalidation.
	release, err := r.acquireEvidence(ctx)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, err
	}
	defer release()
	store, err := opsruntime.OpenReadOnly(ctx, r.runtimeDBPath)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, ErrDatabaseUnavailable
	}
	defer store.Close()
	// Sessions are observed against the active Program; a day run by an
	// earlier Release does not match it and reads as unknown.
	program, ok := r.activePortfolioProgram(now)
	if !ok {
		return unknown("active_program_binding")
	}
	binding := opsruntime.PortfolioReviewBinding{ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), Strategies: program.StrategyKeys()}
	// The binding lookup and the session observation share this one read-only
	// Store, so the request opens the Runtime database once.
	return r.portfolioSession(ctx, store, opsruntime.PortfolioSessionQuery{TradingDate: day, Session: session, Calendar: calendar, Binding: binding}, nil)
}

// activePortfolioProgram is the Program of the Release the runtime context
// binds; false when none is bound or its file does not match the binding.
func (r *Reader) activePortfolioProgram(now time.Time) (agentpaperexecution.PortfolioProgramContext, bool) {
	if r.mode != ModePaper || r.repositoryRoot == "" {
		return agentpaperexecution.PortfolioProgramContext{}, false
	}
	current := r.contextCache.read(r.runtimeDBPath)
	if !current.bound {
		return agentpaperexecution.PortfolioProgramContext{}, false
	}
	programPath := filepath.Join(r.repositoryRoot, "workspace/automation/runtime-control/contexts", current.releaseID+"-portfolio-program.json")
	program, err := agentpaperexecution.LoadActivePortfolioProgramContext(programPath, r.repositoryRoot, current.image, now)
	if err != nil || program.OperationalReleaseID != current.releaseID {
		return agentpaperexecution.PortfolioProgramContext{}, false
	}
	return program, true
}

// paperProgramKeys lists the active Program's strategies in a stable order;
// nil when no Program is bound.
func (r *Reader) paperProgramKeys() []StrategyKey {
	program, ok := r.activePortfolioProgram(r.now().In(taipei))
	if !ok {
		return nil
	}
	keys := []StrategyKey{}
	for key := range program.StrategyKeys() {
		id, version, _ := strings.Cut(key, "@")
		keys = append(keys, StrategyKey{ID: id, Version: version})
	}
	sort.Slice(keys, func(i, j int) bool {
		if keys[i].ID != keys[j].ID {
			return keys[i].ID < keys[j].ID
		}
		return keys[i].Version < keys[j].Version
	})
	return keys
}

// PortfolioSession consumes the same read-only Store/pure observation seam as
// the Runtime CLI. The caller supplies the already-bound Program and Host
// snapshot; it cannot supply another database or override this Reader's clock.
func (r *Reader) PortfolioSession(ctx context.Context, query opsruntime.PortfolioSessionQuery, host *paperday.PortfolioHostObservation) (paperday.PortfolioSessionObservation, error) {
	if r == nil || r.db == nil || r.runtimeDBPath == "" || r.mode != ModePaper || ctx == nil || r.now == nil {
		return paperday.PortfolioSessionObservation{}, ErrInvalidConfig
	}
	query.Now = r.now().In(taipei)
	if query.TradingDate == "" && query.Session == "night" {
		day, err := query.Calendar.ExchangeTradingDateAt(query.Now, "night")
		if err != nil {
			return paperday.PortfolioSessionObservation{}, ErrInvalidTradingDate
		}
		query.TradingDate = day.Format("2006-01-02")
	}
	day, err := r.resolveTradingDate(query.TradingDate)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, err
	}
	query.TradingDate = day
	store, err := opsruntime.OpenReadOnly(ctx, r.runtimeDBPath)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, ErrDatabaseUnavailable
	}
	defer store.Close()
	return r.portfolioSession(ctx, store, query, host)
}

func (r *Reader) portfolioSession(ctx context.Context, store *opsruntime.Store, query opsruntime.PortfolioSessionQuery, host *paperday.PortfolioHostObservation) (paperday.PortfolioSessionObservation, error) {
	if query.Now.IsZero() {
		query.Now = r.now().In(taipei)
	}
	evidence, err := store.ObservePortfolioSession(ctx, query)
	if err != nil {
		return paperday.PortfolioSessionObservation{}, ErrDatabaseUnavailable
	}
	return paperday.ObservePortfolioSession(query.Now, evidence, host), nil
}
