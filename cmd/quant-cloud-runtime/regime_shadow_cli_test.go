package main

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func regimeShadowCLI(t *testing.T, p *paperControlTestFixture, extra ...string) (int, []byte) {
	t.Helper()
	args := []string{"paper-day", "regime-shadow", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--trading-date", p.f.config.TradingDate}
	var out, stderr bytes.Buffer
	code := run(append(args, extra...), &out, &stderr)
	if strings.Contains(out.String(), "PRIVATE_SHADOW_SENTINEL") || strings.Contains(stderr.String(), "PRIVATE_SHADOW_SENTINEL") {
		t.Fatal("private proposal text escaped shadow CLI")
	}
	return code, out.Bytes()
}

func TestRegimeShadowCLIUsesExactCanonicalProposalWithoutTransportCopy(t *testing.T) {
	p := newPaperControlTestFixture(t)
	ctx := context.Background()
	proposalPath := filepath.Join(p.f.root, "fixture/proposal.json")
	inputPath := filepath.Join(p.f.root, "fixture/input.json")
	raw, err := os.ReadFile(proposalPath)
	if err != nil {
		t.Fatal(err)
	}
	var proposal agentpaper.DailyProposal
	if json.Unmarshal(raw, &proposal) != nil {
		t.Fatal("fixture proposal invalid")
	}
	proposal.Rationale = "PRIVATE_SHADOW_SENTINEL"
	proposalRaw, _ := json.MarshalIndent(proposal, "", "  ")
	proposalRaw = append(proposalRaw, '\n')
	if err = os.WriteFile(proposalPath, proposalRaw, 0600); err != nil {
		t.Fatal(err)
	}
	var acceptedOutput, acceptedError bytes.Buffer
	if code := run([]string{"paper-day", "accept-selection", "--environment", "paper", "--repository-root", p.f.root, "--db", p.f.config.DBPath, "--task-context", p.f.config.SelectionContextPath, "--input-snapshot", inputPath, "--proposal", proposalPath}, &acceptedOutput, &acceptedError); code != 0 {
		t.Fatal("fixture did not reach actual acceptance")
	}
	if err = os.Remove(proposalPath); err != nil {
		t.Fatal(err)
	}
	store, err := opsruntime.OpenReadOnly(ctx, p.f.config.DBPath)
	if err != nil {
		t.Fatal(err)
	}
	defer store.Close()
	before, _ := store.Recover(ctx)
	code, out := regimeShadowCLI(t, p)
	if code != 0 || !strings.Contains(string(out), `"canonical_replay":false`) {
		t.Fatalf("canonical source failed: %s", out)
	}
	_, found, err := store.DailyRegimeShadow(ctx, p.f.config.TradingDate, proposalRaw)
	if err != nil || !found {
		t.Fatal("original proposal bytes were not the shadow binding", err)
	}
	code, out = regimeShadowCLI(t, p)
	if code != 0 || !strings.Contains(string(out), `"canonical_replay":true`) {
		t.Fatalf("canonical replay failed: %s", out)
	}
	after, _ := store.Recover(ctx)
	if after.EventCount != before.EventCount+1 {
		t.Fatal("shadow replay rewrote or duplicated evidence")
	}
	accepted, found, err := store.AcceptedDailyDecision(ctx, p.f.config.TradingDate, agentpaper.PhasePremarket)
	if err != nil || !found || !bytes.Equal(accepted.ProposalBytes, proposalRaw) {
		t.Fatal("accepted bytes changed")
	}
	canonicalProposal := filepath.Join(p.f.root, "workspace/automation/agent-paper-inbox", p.f.config.TradingDate, "premarket.proposal.json")
	if _, err = os.Stat(canonicalProposal); !os.IsNotExist(err) {
		t.Fatal("retired proposal transport was recreated")
	}
	proposal.Rationale = "different proposal"
	writeCommandJSON(t, proposalPath, proposal)
	if code, _ = regimeShadowCLI(t, p, "--proposal", proposalPath); code == 0 {
		t.Fatal("foreign proposal bypassed canonical hash binding")
	}
}

func TestRegimeShadowCLIRejectsMissingAndMalformedCanonicalProposal(t *testing.T) {
	for _, kind := range []string{"missing", "unknown_field"} {
		t.Run(kind, func(t *testing.T) {
			p := newPaperControlTestFixture(t)
			if kind == "unknown_field" {
				store, err := opsruntime.Open(context.Background(), opsruntime.OpenConfig{Path: p.f.config.DBPath})
				if err != nil {
					t.Fatal(err)
				}
				decision := agentpaper.Decision{SchemaVersion: 2, TradingDate: p.f.config.TradingDate, Phase: agentpaper.PhasePremarket, CycleID: "agent-paper-20261013", IssuedAt: p.f.at, ExpiresAt: p.f.at.Add(10 * time.Minute), Action: agentpaper.ActionCash, Simulation: true, LiveEffect: "none", Binding: agentpaper.InputBinding{OperationalReleaseID: p.binding.ReleaseID}}
				input := agentpaper.InputSnapshot{SchemaVersion: 3, TradingDate: decision.TradingDate, Phase: decision.Phase, OperationalReleaseID: p.binding.ReleaseID}
				decisionRaw, _ := json.Marshal(decision)
				inputRaw, _ := json.Marshal(input)
				malformed := []byte(`{"daily_proposal_schema_version":1,"trading_date":"2026-10-13","phase":"premarket","action":"cash","unknown":"PRIVATE_SHADOW_SENTINEL"}`)
				if _, err = store.AcceptDailyDecision(context.Background(), p.binding.ReleaseID, decision, opsruntime.AcceptedDailyDecision{DecisionBytes: decisionRaw, InputBytes: inputRaw, ProposalBytes: malformed}, p.f.at); err != nil {
					t.Fatal(err)
				}
				store.Close()
			}
			if code, _ := regimeShadowCLI(t, p); code == 0 {
				t.Fatal("unverified source became a shadow observation")
			}
		})
	}
}

func TestRetiredNightSignalFlagsAreNotAcceptedByPortfolioCLI(t *testing.T) {
	for _, item := range []struct{ name, value string }{{"signal-side", "flat"}, {"signal-date", "2026-10-13"}, {"source-sha256", strings.Repeat("a", 64)}} {
		t.Run(item.name, func(t *testing.T) {
			missing := filepath.Join(t.TempDir(), "must-not-create.sqlite3")
			var out, stderr bytes.Buffer
			code := run([]string{"paper-portfolio", "status", "--environment", "paper", "--db", missing, "--" + item.name, item.value}, &out, &stderr)
			if code != 2 || !strings.Contains(stderr.String(), "flag provided but not defined") {
				t.Fatal("retired flag retained an entry point")
			}
			if _, err := os.Stat(missing); !os.IsNotExist(err) {
				t.Fatal("retired flag reached database creation")
			}
		})
	}
}
