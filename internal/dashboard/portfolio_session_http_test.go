package dashboard

import (
	"context"
	"net/http/httptest"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

type sessionHTTPQuery struct {
	*fakeQuery
	calls        int
	day, session string
}

func (q *sessionHTTPQuery) PaperSession(_ context.Context, day, session string) (paperday.PortfolioSessionObservation, error) {
	q.calls++
	q.day, q.session = day, session
	return paperday.PortfolioSessionObservation{Outcome: "unknown", Unknowns: []string{"fresh_host_snapshot"}, LiveEffect: "none"}, nil
}

func TestPaperSessionHTTPNeverAcceptsBindingModeOrDatabase(t *testing.T) {
	q := &sessionHTTPQuery{fakeQuery: &fakeQuery{}}
	h := Handler(q)
	for _, target := range []string{"/paper/session?session=night&mode=live", "/paper/session?session=day&release_id=foreign", "/paper/session?session=day&db=other", "/paper/session?session=day&program_sha256=other"} {
		w := httptest.NewRecorder()
		h.ServeHTTP(w, httptest.NewRequest("GET", target, nil))
		if w.Code != 400 || q.calls != 0 {
			t.Fatalf("%s status=%d calls=%d", target, w.Code, q.calls)
		}
	}
	w := httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("GET", "/paper/session?session=night&trading_date=2026-10-19", nil))
	if w.Code != 200 || q.calls != 1 || q.day != "2026-10-19" || q.session != "night" {
		t.Fatalf("%d %+v", w.Code, q)
	}
	w = httptest.NewRecorder()
	h.ServeHTTP(w, httptest.NewRequest("POST", "/paper/session?session=day", nil))
	if w.Code != 405 || q.calls != 1 {
		t.Fatal("mutation accepted")
	}
}
