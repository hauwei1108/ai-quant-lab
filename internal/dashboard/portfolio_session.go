package dashboard

import (
	"context"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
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
	year := now.Format("2006")
	if day != "" {
		resolved, err := r.resolveTradingDate(day)
		if err != nil {
			return paperday.PortfolioSessionObservation{}, err
		}
		day = resolved
		year = day[:4]
	}
	calendar, err := tradingcalendar.Load(filepath.Join(r.repositoryRoot, "rules/calendars/taifex-"+year+".json"))
	if err != nil {
		return paperday.PortfolioSessionObservation{}, ErrDatabaseUnavailable
	}
	if day == "" {
		if session == "night" {
			date, err := calendar.ExchangeTradingDateAt(now, "night")
			if err != nil {
				return paperday.PortfolioSessionObservation{}, ErrInvalidTradingDate
			}
			day = date.Format(time.DateOnly)
		} else {
			day = now.Format(time.DateOnly)
		}
	}
	unknown := func(code string) (paperday.PortfolioSessionObservation, error) {
		return paperday.ObservePortfolioSession(now, opsruntime.PortfolioSessionEvidence{TradingDate: day, Session: session, ObservedAt: now, SelectionAction: "not_observed", CashCategory: "unknown", DecisionReason: "not_observed", Unknowns: []string{code}, LiveEffect: "none"}, nil), nil
	}
	// The read-only Store verifies the whole Runtime chain for every session
	// observation, so it shares the Evidence slot with the history projections.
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
	binding, err := store.PortfolioReviewBindingForDate(ctx, day)
	if err != nil {
		return unknown("review_binding")
	}
	if binding.ReleaseID == "" {
		path := filepath.Join(filepath.Dir(r.runtimeDBPath), "agent-paper-runtime-context.json")
		info, err := os.Lstat(path)
		if err != nil || !info.Mode().IsRegular() || info.Size() > 128*1024 {
			return unknown("active_program_binding")
		}
		f, err := os.Open(path)
		if err != nil {
			return unknown("active_program_binding")
		}
		raw, err := io.ReadAll(io.LimitReader(f, 128*1024+1))
		_ = f.Close()
		if err != nil || len(raw) > 128*1024 {
			return unknown("active_program_binding")
		}
		var current struct {
			Release string `json:"operational_release_id"`
			Image   string `json:"exact_image_digest"`
			Mode    string `json:"mode"`
		}
		if json.Unmarshal(raw, &current) != nil || !observedReleaseID.MatchString(current.Release) || current.Mode != "paper" {
			return unknown("active_program_binding")
		}
		programPath := filepath.Join(r.repositoryRoot, "workspace/automation/runtime-control/contexts", current.Release+"-portfolio-program.json")
		program, err := agentpaperexecution.LoadActivePortfolioProgramContext(programPath, r.repositoryRoot, current.Image, now)
		if err != nil || program.OperationalReleaseID != current.Release {
			return unknown("active_program_binding")
		}
		binding = opsruntime.PortfolioReviewBinding{ReleaseID: program.OperationalReleaseID, ProgramSHA256: program.SHA256(), Strategies: program.StrategyKeys()}
	}
	// The binding lookup and the session observation share this one read-only
	// Store, so the request opens the Runtime database once.
	return r.portfolioSession(ctx, store, opsruntime.PortfolioSessionQuery{TradingDate: day, Session: session, Calendar: calendar, Binding: binding}, nil)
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
