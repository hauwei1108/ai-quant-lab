package main

import (
	"bytes"
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/agentpaperexecution"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// Exercise the selected-enter rehearsal. Regime evaluation, Handoff and SQLite
// are production code; market/signal producer values are synthetic.
func TestRehearsedPremarketEnterKeepsTheCanonicalDatabase(t *testing.T) {
	for _, side := range []agentpaperexecution.Side{agentpaperexecution.Buy, agentpaperexecution.Sell} {
		t.Run(string(side), func(t *testing.T) {
			f := newLifecycleFixture(t, side)
			f.acceptEntry(t, side)
			for _, relative := range []string{"rules/market-regime/tmf-daily-3.0.0.yaml", "rules/calendars/taifex-2026.json"} {
				raw, err := os.ReadFile(filepath.Join(f.source, relative))
				if err != nil {
					t.Fatal(err)
				}
				path := filepath.Join(f.root, relative)
				if err = os.MkdirAll(filepath.Dir(path), 0700); err != nil {
					t.Fatal(err)
				}
				// Git on Windows may check this hashed policy out with CRLF.
				if err = os.WriteFile(path, bytes.ReplaceAll(raw, []byte("\r\n"), []byte("\n")), 0600); err != nil {
					t.Fatal(err)
				}
			}
			calendar, err := tradingcalendar.Load(filepath.Join(f.root, "rules/calendars/taifex-2026.json"))
			if err != nil {
				t.Fatal(err)
			}
			prior, err := calendar.PreviousTradingDate(f.at)
			if err != nil {
				t.Fatal(err)
			}
			for command, data := range map[string]any{
				"summary":    map[string]any{"product": "TX", "requested_session": "day", "date": prior.Format(time.DateOnly), "session_complete": true, "sessions": map[string]any{"position": map[string]any{"close": 45000}}},
				"indicators": map[string]any{"product": "TX", "session": "day", "data_end": prior.Format(time.DateOnly), "latest_close": 45000, "indicators": map[string]any{"sma120": 45000, "return60": 0, "volatility20": .2, "volatility20_p30_252": .15, "volatility20_p70_252": .3}},
			} {
				writeCommandJSON(t, filepath.Join(f.root, "tools/market/bin", command+".json"), map[string]any{"schema_version": "1", "tool": "market", "command": command, "run_id": "fixture", "timestamp": f.at.Format(time.RFC3339), "status": "ok", "data": data, "evidence": []map[string]any{{"type": "fixture", "path": "fixture.json", "sha256": strings.Repeat("a", 64)}}, "warnings": []string{}, "error": nil})
			}
			if err = os.WriteFile(filepath.Join(f.root, "tools/market/bin/market.py"), []byte("import sys\nfrom pathlib import Path\nprint(Path(__file__).with_name(sys.argv[1]+'.json').read_text())\n"), 0600); err != nil {
				t.Fatal(err)
			}
			before, err := os.ReadFile(f.config.DBPath)
			if err != nil {
				t.Fatal(err)
			}
			result, err := rehearseActiveDailySelection(context.Background(), f.root, f.config.DBPath, f.config.SelectionContextPath, filepath.Join(f.root, "fixture/input.json"), filepath.Join(f.root, "fixture/proposal.json"))
			if err != nil {
				t.Fatal(err)
			}
			if result["proposal_action"] != "select" || result["decision_action"] != agentpaper.ActionEnter || result["active_regime_verified"] != true || result["strategy_eligibility_verified"] != true {
				t.Fatalf("rehearsal did not accept enter: %+v", result)
			}
			after, err := os.ReadFile(f.config.DBPath)
			if err != nil || !bytes.Equal(before, after) {
				t.Fatalf("rehearsal changed the canonical database: %v", err)
			}
		})
	}
}
