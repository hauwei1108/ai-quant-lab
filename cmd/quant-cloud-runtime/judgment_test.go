package main

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

func judgmentCandidate(id string, eligible bool, reason string) agentpaper.DailyCandidate {
	candidate := agentpaper.DailyCandidate{Eligible: eligible, Reason: reason}
	candidate.Strategy = agentpaper.StrategyBinding{ID: id, Version: "0.1.0", Stage: "experimental_paper"}
	return candidate
}

func TestPremarketJudgmentsNameEveryCandidate(t *testing.T) {
	snapshot := agentpaper.InputSnapshot{TradingDate: "2026-11-10", Candidates: []agentpaper.DailyCandidate{judgmentCandidate("s3", true, ""), judgmentCandidate("sector", true, ""), judgmentCandidate("shock", false, "regime_not_allowed"), judgmentCandidate("other", true, "")}}
	long := agentpaper.StrategyIntent{Strategy: snapshot.Candidates[0].Strategy, Side: "long", Contracts: 1, SignalID: "sig-1", ArtifactSHA256: strings.Repeat("b", 64), RawSignal: "long"}
	flat := agentpaper.StrategyIntent{Strategy: snapshot.Candidates[1].Strategy, Side: "flat", Reason: "signal_not_triggered", SignalID: "sig-2", ArtifactSHA256: strings.Repeat("c", 64), RawSignal: "flat"}
	rejected := agentpaper.StrategyIntent{Strategy: snapshot.Candidates[3].Strategy, Side: "short", Contracts: 1, RawSignal: "short"}
	proposal := agentpaper.DailyProposal{TradingDate: "2026-11-10", Intents: []agentpaper.StrategyIntent{long, flat, rejected}}
	decision := agentpaper.Decision{CycleID: "agent-paper-20261110", Legs: []agentpaper.DecisionLeg{{Strategy: long.Strategy, Side: agentpaper.SideBuy}}}
	judgments := premarketJudgments(snapshot, proposal, decision)
	if len(judgments) != 4 {
		t.Fatalf("judgments=%d", len(judgments))
	}
	expect := []struct {
		id, reason, raw, source string
		entered                 bool
	}{{"s3", "decision_leg", "long", "runtime_intent", false}, {"sector", "signal_not_triggered", "flat", "runtime_intent", false}, {"shock", "regime_not_allowed", "", "runtime_intent", false}, {"other", "leg_not_accepted", "short", "runtime_intent", false}}
	for index, want := range expect {
		got := judgments[index]
		if got.StrategyID != want.id || got.Reason != want.reason || got.RawSignal != want.raw || got.Entered != want.entered || got.Source != want.source || got.Lane != "day" || got.Phase != "premarket" || got.CycleID != "agent-paper-20261110" {
			t.Fatalf("%d: %+v", index, got)
		}
		if _, err := got.Event(time.Now()); err != nil {
			t.Fatalf("%d: %v", index, err)
		}
	}
	if judgments[0].ArtifactSHA256 != strings.Repeat("b", 64) || judgments[0].SignalID != "sig-1" {
		t.Fatalf("binding lost: %+v", judgments[0])
	}
	// A fallback proposal evaluated nobody: every eligible candidate is
	// not_evaluated with the fallback reason, the ineligible keeps its own.
	fallback := agentpaper.DailyProposal{TradingDate: "2026-11-10", FallbackReason: "selection_rejected"}
	judgments = premarketJudgments(snapshot, fallback, agentpaper.Decision{CycleID: "agent-paper-20261110"})
	if judgments[0].Reason != "not_evaluated" || judgments[0].Source != "fallback" || judgments[0].FallbackReason != "selection_rejected" || judgments[2].Reason != "regime_not_allowed" || judgments[0].Entered {
		t.Fatalf("fallback judgments=%+v", judgments)
	}
	// A select proposal without intents names one strategy: its accepted leg
	// is its judgment, the others were not selected.
	named := agentpaper.DailyProposal{TradingDate: "2026-11-10", Action: "select", StrategyID: "s3", StrategyVersion: "0.1.0"}
	judgments = premarketJudgments(snapshot, named, decision)
	if judgments[0].Reason != "decision_leg" || judgments[0].EffectiveSignal != "long" || judgments[0].Entered || judgments[1].Reason != "not_selected" || judgments[1].Source != "runtime_intent" {
		t.Fatalf("named selection judgments=%+v", judgments)
	}
	// A reason outside the vocabulary still leaves a row for the strategy.
	snapshot.Candidates[2].Reason = "PRIVATE reason text"
	judgments = premarketJudgments(snapshot, fallback, agentpaper.Decision{CycleID: "agent-paper-20261110"})
	if judgments[2].Reason != "reason_unrecorded" {
		t.Fatalf("unvetted reason: %+v", judgments[2])
	}
	if _, err := judgments[2].Event(time.Now()); err != nil {
		t.Fatal(err)
	}
}

func TestRecordJudgmentWritesTheHostViewAndTimelineFiltersIt(t *testing.T) {
	root := t.TempDir()
	path := filepath.Join(root, "operation-log.sqlite3")
	// A neighbouring event of another stage must stay out of the view.
	recorder, err := operationlog.OpenSQLite(path)
	if err != nil {
		t.Fatal(err)
	}
	recorder.Record(operationlog.Event{Mode: "paper", TradingDate: "2026-11-10", CycleID: "agent-paper-20261110", Component: "decision", Stage: "agent.decision", Status: "succeeded", OccurredAt: time.Now()})
	if err = recorder.Close(context.Background()); err != nil {
		t.Fatal(err)
	}
	var stdout, stderr bytes.Buffer
	args := []string{"paper-day", "record-judgment", "--environment", "paper", "--operation-log-db", path, "--trading-date", "2026-11-10", "--strategy-id", "tmf-channel-breakout-long", "--strategy-version", "0.1.0", "--lane", "multi_day", "--raw-signal", "flat", "--effective-signal", "flat", "--reason", "no_breakout", "--entered=false"}
	if code := run(args, &stdout, &stderr); code != 0 {
		t.Fatalf("code=%d stderr=%s", code, stderr.String())
	}
	var recorded struct {
		Status  string `json:"status"`
		EventID string `json:"event_id"`
		Stage   string `json:"stage"`
	}
	if json.Unmarshal(stdout.Bytes(), &recorded) != nil || recorded.Status != "recorded" || recorded.EventID == "" || recorded.Stage != operationlog.StrategyJudgmentStage {
		t.Fatalf("stdout=%s", stdout.String())
	}
	for name, bad := range map[string][]string{
		"reason_text":  {"paper-day", "record-judgment", "--environment", "paper", "--operation-log-db", path, "--trading-date", "2026-11-10", "--strategy-id", "x", "--strategy-version", "0.1.0", "--lane", "multi_day", "--reason", "PRIVATE text"},
		"entered_flat": {"paper-day", "record-judgment", "--environment", "paper", "--operation-log-db", path, "--trading-date", "2026-11-10", "--strategy-id", "x", "--strategy-version", "0.1.0", "--lane", "day", "--effective-signal", "flat", "--reason", "entry_filled", "--entered=true"},
		"development":  {"paper-day", "record-judgment", "--environment", "development", "--operation-log-db", path, "--trading-date", "2026-11-10", "--strategy-id", "x", "--strategy-version", "0.1.0", "--lane", "day", "--reason", "x"},
	} {
		stdout.Reset()
		stderr.Reset()
		if code := run(bad, &stdout, &stderr); code == 0 || strings.Contains(stderr.String(), "PRIVATE text") {
			t.Fatalf("%s: code=%d stderr=%s", name, code, stderr.String())
		}
	}
	stdout.Reset()
	stderr.Reset()
	if code := run([]string{"paper-day", "timeline", "--operation-log-db", path, "--trading-date", "2026-11-10", "--mode", "paper", "--stage", operationlog.StrategyJudgmentStage}, &stdout, &stderr); code != 0 {
		t.Fatalf("timeline code=%d stderr=%s", code, stderr.String())
	}
	var view struct {
		EventCount int                  `json:"event_count"`
		Stage      string               `json:"stage"`
		Events     []operationlog.Event `json:"events"`
	}
	if json.Unmarshal(stdout.Bytes(), &view) != nil || view.EventCount != 1 || view.Stage != operationlog.StrategyJudgmentStage || len(view.Events) != 1 || view.Events[0].Details["strategy_id"] != "tmf-channel-breakout-long" || view.Events[0].Details["source"] != "host_work" || view.Events[0].Details["phase"] != "entry" {
		t.Fatalf("view=%s", stdout.String())
	}
	stdout.Reset()
	if code := run([]string{"paper-day", "timeline", "--operation-log-db", path, "--trading-date", "2026-11-10", "--mode", "paper"}, &stdout, &stderr); code != 0 || !strings.Contains(stdout.String(), `"event_count":2`) {
		t.Fatalf("unfiltered timeline must keep both events: %s", stdout.String())
	}
	// The recording subcommand writes no started/succeeded wrapper rows.
	events, err := operationlog.Timeline(context.Background(), path, "paper", "2026-11-10")
	if err != nil || len(events) != 2 {
		t.Fatalf("events=%d err=%v", len(events), err)
	}
}
