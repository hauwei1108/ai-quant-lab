package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

func basisContractsEnvelope(contracts ...recoveryObject) recoveryObject {
	items := []any{}
	for _, contract := range contracts {
		items = append(items, contract)
	}
	return recoveryObject{"status": "ok", "data": recoveryObject{"source": "sinopac_shioaji", "source_environment": "production_market_data", "product": "TX", "read_only": true, "account_queries": false, "order_effect": "none", "contracts": items}}
}

func basisTX(code, month, last string) recoveryObject {
	return recoveryObject{"code": code, "delivery_month": month, "canonical_contract": "TXF" + month, "delivery_date": last}
}

func basisEvidence(day string, historical bool) recoveryObject {
	return recoveryObject{"tool": "market", "command": "session-evidence", "status": "ok", "data": recoveryObject{"date": day, "product": "TX", "session": "day", "source": "sinopac_shioaji", "source_environment": "production_market_data", "session_complete": true, "read_only": true, "account_queries": false, "subscribe_trade": false, "order_effect": "none", "historical_rehearsal": historical, "contracts": []any{recoveryObject{}, recoveryObject{}}}}
}

func TestBasisContractsPickTheNearAndNextMonthForTheDate(t *testing.T) {
	listed := basisContractsEnvelope(basisTX("TXFL6", "202612", "2026/12/16"), basisTX("TXFK6", "202611", "2026/11/18"), basisTX("TXFC7", "202703", "2027/03/17"))
	for _, tc := range []struct {
		day, near, next string
		expiring        bool
	}{
		{"2026-11-03", "TXFK6", "TXFL6", false},
		{"2026-11-18", "TXFK6", "TXFL6", true},
		{"2026-11-19", "TXFL6", "TXFC7", false},
	} {
		near, next, expiring, ok := basisContracts(listed, tc.day)
		if !ok || near != tc.near || next != tc.next || expiring != tc.expiring {
			t.Fatalf("%s: %s %s %v %v", tc.day, near, next, expiring, ok)
		}
	}
	for name, value := range map[string]recoveryObject{
		"not_tx":         basisContractsEnvelope(basisTX("MXFK6", "202611", "2026/11/18"), basisTX("TXFL6", "202612", "2026/12/16")),
		"canonical":      basisContractsEnvelope(recoveryObject{"code": "TXFK6", "delivery_month": "202611", "canonical_contract": "TMF202611", "delivery_date": "2026/11/18"}, basisTX("TXFL6", "202612", "2026/12/16")),
		"no_date":        basisContractsEnvelope(basisTX("TXFK6", "202611", ""), basisTX("TXFL6", "202612", "2026/12/16")),
		"duplicate_near": basisContractsEnvelope(basisTX("TXFK6", "202611", "2026/11/18"), basisTX("TXFK6X", "202611", "2026/11/18"), basisTX("TXFL6", "202612", "2026/12/16")),
		"no_next":        basisContractsEnvelope(basisTX("TXFK6", "202611", "2026/11/18"), basisTX("TXFJ6", "202610", "2026/10/21")),
		"one":            basisContractsEnvelope(basisTX("TXFK6", "202611", "2026/11/18")),
	} {
		if _, _, _, ok := basisContracts(value, "2026-11-03"); ok {
			t.Fatalf("%s accepted", name)
		}
	}
	simulated := basisContractsEnvelope(basisTX("TXFK6", "202611", "2026/11/18"), basisTX("TXFL6", "202612", "2026/12/16"))
	recoveryMap(simulated["data"])["source_environment"] = "simulation"
	if _, _, _, ok := basisContracts(simulated, "2026-11-03"); ok {
		t.Fatal("simulation contracts accepted")
	}
}

// basisFake answers the basis capture's Host Tool calls the way the Paper
// container would; the session-evidence call writes the artifact it names.
type basisFake struct {
	f        *hostFixture
	trace    []string
	contract recoveryObject
	evidence recoveryObject
	failure  string
}

func newBasisFake(t *testing.T) (*basisFake, *Controller) {
	t.Helper()
	f, c := capabilityHost(t)
	f.now = time.Date(2026, 11, 3, 14, 0, 5, 0, paperday.Taipei())
	b := &basisFake{f: f, contract: basisContractsEnvelope(basisTX("TXFK6", "202611", "2026/11/18"), basisTX("TXFL6", "202612", "2026/12/16")), evidence: basisEvidence("2026-11-03", false)}
	host := func(container string) string {
		return filepath.Join(f.paper(), "workspace", filepath.FromSlash(strings.TrimPrefix(container, containerWorkspace+"/")))
	}
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		b.trace = append(b.trace, text)
		errorEnvelope := CommandResult{ExitCode: 4, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "provider_unavailable", "message": "PRIVATE_SECRET"}})}
		switch {
		case strings.Contains(text, " quant-host-tool market contracts "):
			if b.failure == "contracts" {
				return errorEnvelope, true
			}
			out := host(decisionArg(cmd.Args, "--output"))
			_ = os.MkdirAll(filepath.Dir(out), 0o755)
			_ = os.WriteFile(out, recoveryCanonical(b.contract), 0o644)
			return CommandResult{Stdout: append([]byte("SDK CHATTER\n"), recoveryCanonical(b.contract)...)}, true
		case strings.Contains(text, " cat "+containerWorkspace+"/data/market/realtime/tx-contracts-"):
			raw, err := os.ReadFile(host(cmd.Args[len(cmd.Args)-1]))
			if err != nil {
				return CommandResult{ExitCode: 1}, true
			}
			return CommandResult{Stdout: raw}, true
		case strings.Contains(text, " quant-host-tool market session-evidence "):
			out := host(decisionArg(cmd.Args, "--output"))
			_ = os.MkdirAll(filepath.Dir(out), 0o755)
			if b.failure == "evidence" {
				_ = os.WriteFile(out, errorEnvelope.Stdout, 0o644)
				return errorEnvelope, true
			}
			_ = os.WriteFile(out, recoveryCanonical(b.evidence), 0o644)
			return CommandResult{Stdout: recoveryCanonical(recoveryObject{"status": "ok"})}, true
		case strings.Contains(text, "paper-portfolio") || strings.Contains(text, "paper-day") || strings.Contains(text, " broker "):
			f.t.Fatal("basis capture reached the Runtime or the Broker", text)
		}
		return CommandResult{}, false
	}
	return b, c
}

func basisWork(day string, at time.Time) paperday.PortfolioWork {
	return paperday.PortfolioWork{Kind: paperday.BasisEvidenceKind, Session: "day", TradingDate: day, ScheduledAt: at, DeadlineAt: at.Add(paperday.PortfolioTickTimeout)}
}

func (b *basisFake) evidencePath(day string) string {
	return filepath.Join(b.f.paper(), "workspace", "data", "market", "session-evidence", basisEvidenceName(day))
}

func (b *basisFake) count(fragment string) int {
	n := 0
	for _, call := range b.trace {
		if strings.Contains(call, fragment) {
			n++
		}
	}
	return n
}

func TestBasisCaptureStoresTheCompletedTXSessionOnceAndReadOnly(t *testing.T) {
	b, c := newBasisFake(t)
	at := time.Date(2026, 11, 3, 14, 0, 0, 0, paperday.Taipei())
	step := c.captureBasisEvidence(context.Background(), basisWork("2026-11-03", at))
	if step.Status != "basis_evidence_captured" || step.Reason != "" || !basisEvidenceCached(b.evidencePath("2026-11-03"), "2026-11-03") {
		t.Fatalf("step=%+v trace=%v", step, b.trace)
	}
	joined := strings.Join(b.trace, "\n")
	if !strings.Contains(joined, " quant-host-tool market session-evidence --product TX --near-contract TXFK6 --next-contract TXFL6 --date 2026-11-03 --context "+nightMarketContext+" --output "+containerWorkspace+"/data/market/session-evidence/tx-basis-2026-11-03.json") || strings.Contains(joined, "--allow-historical-rehearsal") {
		t.Fatalf("trace=%v", b.trace)
	}
	// A second run reuses both the contracts and the evidence.
	step = c.captureBasisEvidence(context.Background(), basisWork("2026-11-03", at))
	if step.Status != "basis_evidence_captured" || step.Reason != "already_captured" || b.count("market session-evidence") != 1 || b.count("market contracts") != 1 {
		t.Fatalf("rerun step=%+v trace=%v", step, b.trace)
	}
	// A removed evidence file is captured again from the cached contracts.
	_ = os.Remove(b.evidencePath("2026-11-03"))
	step = c.captureBasisEvidence(context.Background(), basisWork("2026-11-03", at))
	if step.Status != "basis_evidence_captured" || b.count("market contracts") != 1 || b.count(" cat ") != 1 || b.count("market session-evidence") != 2 {
		t.Fatalf("cached contracts step=%+v trace=%v", step, b.trace)
	}
}

func TestBasisCaptureSkipsTheNearExpiryDay(t *testing.T) {
	b, c := newBasisFake(t)
	b.f.now = time.Date(2026, 11, 18, 14, 0, 5, 0, paperday.Taipei())
	step := c.captureBasisEvidence(context.Background(), basisWork("2026-11-18", time.Date(2026, 11, 18, 14, 0, 0, 0, paperday.Taipei())))
	if step.Status != "basis_evidence_skipped" || step.Reason != "near_contract_expiry_day" || b.count("session-evidence") != 0 {
		t.Fatalf("step=%+v trace=%v", step, b.trace)
	}
}

func TestBasisCaptureFailuresLeaveNoArtifactAndNeverFailTheTick(t *testing.T) {
	at := time.Date(2026, 11, 3, 14, 0, 0, 0, paperday.Taipei())
	for _, tc := range []struct{ failure, reason string }{
		{"contracts", "basis_contracts_failed"},
		{"evidence", "basis_session_evidence_failed"},
		{"rehearsal", "basis_session_evidence_invalid"},
		{"window", "basis_capture_window_invalid"},
		{"night", "basis_capture_window_invalid"},
	} {
		b, c := newBasisFake(t)
		b.failure = tc.failure
		work := basisWork("2026-11-03", at)
		switch tc.failure {
		case "rehearsal":
			b.evidence = basisEvidence("2026-11-03", true)
		case "window":
			b.f.now = at.Add(-time.Minute)
		case "night":
			work.Session = "night"
		}
		step := c.captureBasisEvidence(context.Background(), work)
		if step.Status != "basis_evidence_unavailable" || step.Reason != tc.reason {
			t.Fatalf("%s: step=%+v", tc.failure, step)
		}
		if _, err := os.Lstat(b.evidencePath("2026-11-03")); !os.IsNotExist(err) {
			t.Fatalf("%s left an artifact", tc.failure)
		}
		b.f.assertNoPrivateOutput(step.Reason)
	}
}

func TestBasisCaptureRefusesAPlantedSymlink(t *testing.T) {
	b, c := newBasisFake(t)
	path := b.evidencePath("2026-11-03")
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(b.f.root, "elsewhere.json")
	if err := os.WriteFile(target, recoveryCanonical(basisEvidence("2026-11-03", false)), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(target, path); err != nil {
		t.Fatal(err)
	}
	step := c.captureBasisEvidence(context.Background(), basisWork("2026-11-03", time.Date(2026, 11, 3, 14, 0, 0, 0, paperday.Taipei())))
	if step.Status != "basis_evidence_unavailable" || step.Reason != "basis_evidence_path_invalid" || b.count("session-evidence") != 0 {
		t.Fatalf("step=%+v", step)
	}
	if _, err := os.Stat(target); err != nil {
		t.Fatal("planted target removed")
	}
}
