package papercontrol

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestReadMarketRootsResolvesEachContextKindWithinTheSupportedScope(t *testing.T) {
	f, c := capabilityHost(t)
	var seen []string
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		if !strings.Contains(text, " paper-day market-roots ") {
			return CommandResult{}, false
		}
		seen = append(seen, text)
		available := []any{marketRootTMF}
		if strings.Contains(text, "--input-snapshot") {
			available = []any{}
		}
		return recoveryTestObject(recoveryObject{"market_roots": []any{marketRootTMF, marketRootTXInstitute}, "available_market_roots": available, "daily_selection": true}), true
	}
	contextHost := filepath.Join(f.paper(), "runtime", deploymentContexts[0])
	roots, err := c.readMarketRoots(context.Background(), contextHost, "")
	if err != nil || strings.Join(roots.roots, ",") != marketRootTMF+","+marketRootTXInstitute || strings.Join(roots.available, ",") != strings.Join(roots.roots, ",") {
		t.Fatalf("roots=%v err=%v", roots, err)
	}
	if seen[0] != "docker exec aiql-operational /opt/aiql/bin/entrypoint quant-cloud-runtime paper-day market-roots --repository-root /opt/aiql --task-context /var/lib/aiql/agent-paper-runtime-context.json" {
		t.Fatalf("market-roots call: %s", seen[0])
	}
	// An existing input names the roots it found; the Host mounts only those.
	input := filepath.Join(f.paper(), "exports", "agent-paper-inputs", "qa", "probe", "premarket.input.json")
	roots, err = c.readMarketRoots(context.Background(), contextHost, input)
	if err != nil || len(roots.available) != 0 || !strings.HasSuffix(seen[1], " --input-snapshot /opt/aiql/workspace/exports/agent-paper-inputs/qa/probe/premarket.input.json") {
		t.Fatalf("roots=%v err=%v call=%s", roots, err, seen[1])
	}
	// The legacy and Trial Contexts carry their roots without the Runtime.
	legacy := filepath.Join(f.paper(), "runtime", "legacy.json")
	if err := os.WriteFile(legacy, recoveryCanonical(recoveryObject{"context_schema_version": 3}), 0o600); err != nil {
		t.Fatal(err)
	}
	roots, err = c.readMarketRoots(context.Background(), legacy, "")
	if err != nil || strings.Join(roots.roots, ",") != marketRootTMF+","+marketRootTXInstitute || len(seen) != 2 {
		t.Fatalf("legacy roots=%v err=%v", roots, err)
	}
	// Without a Runtime answer every listed root stays available, input or not.
	roots, err = c.readMarketRoots(context.Background(), legacy, input)
	if err != nil || strings.Join(roots.available, ",") != marketRootTMF+","+marketRootTXInstitute || len(seen) != 2 {
		t.Fatalf("legacy roots with input=%v err=%v", roots, err)
	}
	other := filepath.Join(f.paper(), "runtime", "other-context.json")
	// A retired Trial Context and an unknown Context fail closed.
	for name, value := range map[string]recoveryObject{
		"retired_trial": {"trial_context_schema_version": 1, "market_evidence_roots": []any{marketRootTX, marketRootTWSE}},
		"unknown":       {"schema": 9},
	} {
		if err := os.WriteFile(other, recoveryCanonical(value), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := c.readMarketRoots(context.Background(), other, ""); err == nil {
			t.Fatal("accepted", name)
		}
	}
	if _, err := c.readMarketRoots(context.Background(), filepath.Join(f.root, "elsewhere.json"), ""); err == nil || PublicError(err, nil).Code != "paper_market_roots_context_invalid" {
		t.Fatalf("foreign context: %v", err)
	}
}

// marketFake answers the Market CLI inside the Paper container: every command
// succeeds unless the test names a failing product, and TX summary and the
// securities lending status report the dates the auxiliary producers depend on.
func marketFake(f *hostFixture, failing map[string]int, trace *[]string) {
	f.exec = func(cmd Command) (CommandResult, bool) {
		text := execText(cmd)
		if !strings.Contains(text, "/tools/market/bin/market.py ") {
			return CommandResult{}, false
		}
		*trace = append(*trace, text)
		product := decisionArg(cmd.Args, "--product")
		if exit, ok := failing[product]; ok && strings.Contains(text, " data ") {
			return CommandResult{ExitCode: exit, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "finmind_http_error", "message": "PRIVATE_SECRET", "details": recoveryObject{"http_status": 400}}}), Stderr: []byte("PRIVATE_STDERR")}, true
		}
		switch {
		case strings.Contains(text, " summary --product TX --session day"):
			return recoveryTestObject(recoveryObject{"status": "ok", "data": recoveryObject{"date": "2026-10-22"}}), true
		case strings.Contains(text, " data status --product TAIWAN-SECURITIES-LENDING-ALL"):
			if exit, ok := failing["status"]; ok {
				return CommandResult{ExitCode: exit, Stdout: recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"code": "data_unavailable"}})}, true
			}
			return recoveryTestObject(recoveryObject{"status": "ok", "data": recoveryObject{"continuous_start": "2021-01-04", "continuous_end": "2026-09-30"}}), true
		case strings.Contains(text, " data sync --source twse "):
			return recoveryTestObject(recoveryObject{"status": "ok", "data": recoveryObject{"source": "resilient", "selected_provider": "taifex", "required_date": "2026-10-22", "used_verified_cache": false, "primary_error": "finmind_unavailable", "rows": []any{"PRIVATE_SECRET"}}}), true
		}
		return recoveryTestObject(recoveryObject{"status": "ok", "data": recoveryObject{"source": "finmind"}}), true
	}
}

func TestSyncMarketRootsRunsPrimariesFirstAndIsolatesFailuresOnlyForTheDailyCandidate(t *testing.T) {
	f, c := capabilityHost(t)
	all := marketRoots{roots: []string{marketRootGovernment, marketRootTX, marketRootLending, marketRootTMF}}
	var trace []string
	marketFake(f, map[string]int{}, &trace)
	diag := marketDiagnostics{phase: "premarket", day: "2026-10-23", sourceMode: "current"}
	synced, err := c.syncMarketRoots(context.Background(), all, "2026-10-22", "candidate-isolated", diag)
	if err != nil || len(synced.failed) != 0 || strings.Join(synced.available, ",") != marketRootTX+","+marketRootTMF+","+marketRootGovernment+","+marketRootLending || !synced.isolated {
		t.Fatalf("synced=%v err=%v", synced, err)
	}
	// Primary producers run first, each with its fixed start date; the
	// auxiliary producers use TX's completed date and the lending store's
	// verified coverage, in 31-day chunks, then rebuild the projection.
	want := []string{
		"data ensure --dataset futures-daily --product TX --start 2021-01-04 --end 2026-10-22",
		"data ensure --dataset futures-daily --product TMF --start 2024-07-29 --end 2026-10-22",
		"summary --product TX --session day",
		"data sync --source finmind --dataset government-bank-buy-sell-support --product TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT --start 2026-10-22 --end 2026-10-22",
		"data status --product TAIWAN-SECURITIES-LENDING-ALL",
		"data sync --source finmind --dataset securities-lending-all --product TAIWAN-SECURITIES-LENDING-ALL --start 2026-10-01 --end 2026-10-22",
		"data project --dataset securities-lending-fee-crowding --start 2021-01-04 --end 2026-10-22",
	}
	if len(trace) != len(want) {
		t.Fatalf("trace=%v", trace)
	}
	for i, call := range trace {
		if !strings.HasSuffix(call, " "+want[i]) || !strings.HasPrefix(call, "docker exec aiql-operational /opt/aiql/bin/entrypoint python /opt/aiql/tools/market/bin/market.py ") {
			t.Fatalf("call %d: %s", i, call)
		}
	}
	// A denied auxiliary dataset does not stop the other candidate producers.
	trace = nil
	marketFake(f, map[string]int{"TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT": 6}, &trace)
	synced, err = c.syncMarketRoots(context.Background(), all, "2026-10-22", "candidate-isolated", diag)
	if err != nil || strings.Join(synced.failed, ",") != marketRootGovernment || len(synced.available) != 3 || !strings.Contains(strings.Join(trace, "\n"), "data project --dataset securities-lending-fee-crowding") {
		t.Fatalf("synced=%v err=%v trace=%v", synced, err, trace)
	}
	// Strict mode stops at the first failure, before any later producer.
	trace = nil
	marketFake(f, map[string]int{"TX": 6}, &trace)
	synced, err = c.syncMarketRoots(context.Background(), all, "2026-10-22", "strict", diag)
	if err == nil || len(trace) != 1 || strings.Join(synced.failed, ",") != marketRootTX || len(synced.available) != 0 {
		t.Fatalf("synced=%v err=%v trace=%v", synced, err, trace)
	}
	// Once TX failed, the auxiliary producers that depend on its completed
	// date are not even attempted; a stale TX index is never reused.
	trace = nil
	marketFake(f, map[string]int{"TX": 6}, &trace)
	synced, err = c.syncMarketRoots(context.Background(), all, "2026-10-22", "candidate-isolated", diag)
	if err != nil || strings.Join(synced.failed, ",") != marketRootTX+","+marketRootGovernment+","+marketRootLending || strings.Join(synced.available, ",") != marketRootTMF || len(trace) != 2 {
		t.Fatalf("synced=%v err=%v trace=%v", synced, err, trace)
	}
	if _, err := c.syncMarketRoots(context.Background(), all, "2026-10-22", "lenient", diag); err == nil {
		t.Fatal("unknown sync mode accepted")
	}
	// A lending store that does not exist yet is seeded from 2021 in chunks;
	// any other status error stops the producer.
	trace = nil
	marketFake(f, map[string]int{"status": 4}, &trace)
	synced, err = c.syncMarketRoots(context.Background(), marketRoots{roots: []string{marketRootLending}}, "2021-03-10", "strict", diag)
	if err != nil || len(synced.failed) != 0 || len(trace) != 5 || !strings.HasSuffix(trace[1], "--start 2021-01-04 --end 2021-02-03") || !strings.HasSuffix(trace[2], "--start 2021-02-04 --end 2021-03-06") || !strings.HasSuffix(trace[3], "--start 2021-03-07 --end 2021-03-10") {
		t.Fatalf("synced=%v err=%v trace=%v", synced, err, trace)
	}
	f.assertNoPrivateOutput()
}

func TestSyncMarketRootsRecordsBoundedDiagnosticsAndTheBackupProvider(t *testing.T) {
	f, c := capabilityHost(t)
	var trace []string
	marketFake(f, map[string]int{"TX": 6}, &trace)
	diag := marketDiagnostics{phase: "premarket", day: "2026-10-23", sourceMode: "current"}
	_, err := c.syncMarketRoots(context.Background(), marketRoots{roots: []string{marketRootTWSE, marketRootTX}}, "2026-10-22", "candidate-isolated", diag)
	if err != nil {
		t.Fatal(err)
	}
	// The recorder receives the stage, the dataset, the dates and the Tool's
	// envelope on stdin, never on the command line; a backup-provider success
	// is recorded with the selection fields only.
	lines := f.diagnosticLines()
	if len(lines) != 2 || lines[0] != "premarket sync TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN 2026-10-23 2021-01-04 2026-10-22 succeeded 0 current" || lines[1] != "premarket sync TX 2026-10-23 2021-01-04 2026-10-22 failed 6 current" {
		t.Fatalf("diagnostics=%v", lines)
	}
	if strings.Contains(f.diagnostics[0].payload, "PRIVATE") || !strings.Contains(f.diagnostics[0].payload, `"selected_provider":"taifex"`) || !strings.Contains(f.diagnostics[1].payload, "finmind_http_error") {
		t.Fatalf("payloads=%q %q", f.diagnostics[0].payload, f.diagnostics[1].payload)
	}
	f.assertNoPrivateOutput()
	// Without the recorder nothing is recorded and nothing fails.
	if err := os.Remove(f.recorder); err != nil {
		t.Fatal(err)
	}
	f.diagnostics = nil
	if _, err := c.syncMarketRoots(context.Background(), marketRoots{roots: []string{marketRootTX}}, "2026-10-22", "candidate-isolated", diag); err != nil || len(f.diagnostics) != 0 {
		t.Fatalf("err=%v diagnostics=%v", err, f.diagnostics)
	}
}

func TestArchiveMarketRootsFingerprintsTheAvailableRootsAndRefusesSymlinks(t *testing.T) {
	f, _ := capabilityHost(t)
	f.marketDir(marketRootTMF)
	f.marketDir(marketRootTX)
	bundle := filepath.Join(f.paper(), "exports", "market-data-premarket.tar.gz")
	roots := marketRoots{roots: []string{marketRootTMF, marketRootTX, marketRootTWSE}, available: []string{marketRootTMF, marketRootTX, marketRootTWSE}, isolated: true}
	archived, sum, err := archiveMarketRoots(bundle, f.paper(), roots)
	if err != nil || strings.Join(archived.available, ",") != marketRootTMF+","+marketRootTX || strings.Join(archived.failed, ",") != marketRootTWSE {
		t.Fatalf("archived=%v err=%v", archived, err)
	}
	raw, err := os.ReadFile(bundle)
	if err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(raw)
	if hex.EncodeToString(digest[:]) != sum {
		t.Fatal("fingerprint does not match the written bundle")
	}
	reader, err := gzip.NewReader(strings.NewReader(string(raw)))
	if err != nil {
		t.Fatal(err)
	}
	names := []string{}
	archive := tar.NewReader(reader)
	for {
		header, err := archive.Next()
		if err == io.EOF {
			break
		}
		if err != nil {
			t.Fatal(err)
		}
		names = append(names, header.Name)
	}
	if strings.Join(names, " ") != marketRootTMF+"/ "+marketRootTMF+"/latest-index.json "+marketRootTX+"/ "+marketRootTX+"/latest-index.json" {
		t.Fatalf("entries=%v", names)
	}
	// Outside isolation a missing root is a failure, and a symlink inside a
	// root is refused rather than followed; neither leaves a bundle behind.
	_ = os.Remove(bundle)
	if _, _, err := archiveMarketRoots(bundle, f.paper(), marketRoots{roots: roots.roots, available: roots.available}); err == nil {
		t.Fatal("missing root archived outside isolation")
	}
	if err := os.Symlink("/etc/hostname", filepath.Join(f.paper(), filepath.FromSlash(marketRootTX), "planted.json")); err != nil {
		t.Fatal(err)
	}
	if _, _, err := archiveMarketRoots(bundle, f.paper(), marketRoots{roots: []string{marketRootTX}, available: []string{marketRootTX}}); err == nil {
		t.Fatal("symlink archived")
	}
	if _, err := os.Lstat(bundle); !os.IsNotExist(err) {
		t.Fatal("failed archive left a bundle")
	}
	// An empty set still yields a well-formed (empty) bundle and fingerprint.
	_, sum, err = archiveMarketRoots(bundle, f.paper(), marketRoots{isolated: true})
	if err != nil || !recoverySHA.MatchString(sum) {
		t.Fatalf("sum=%s err=%v", sum, err)
	}
}

func TestSyncMarketRootsRefreshesTAIEXForTXsCompletedDateAndKeepsTheTickHistoryFrozen(t *testing.T) {
	f, c := capabilityHost(t)
	b1 := marketRoots{roots: []string{marketRootTAIEX, marketRootTXTick, marketRootTX, marketRootTMF}}
	var trace []string
	marketFake(f, map[string]int{}, &trace)
	diag := marketDiagnostics{phase: "premarket", day: "2026-10-23", sourceMode: "current"}
	synced, err := c.syncMarketRoots(context.Background(), b1, "2026-10-22", "candidate-isolated", diag)
	if err != nil || len(synced.failed) != 0 || strings.Join(synced.available, ",") != marketRootTX+","+marketRootTMF+","+marketRootTAIEX+","+marketRootTXTick {
		t.Fatalf("synced=%v err=%v", synced, err)
	}
	want := []string{
		"data ensure --dataset futures-daily --product TX --start 2021-01-04 --end 2026-10-22",
		"data ensure --dataset futures-daily --product TMF --start 2024-07-29 --end 2026-10-22",
		"summary --product TX --session day",
		"data sync --source finmind --dataset taiex-price-index --product TAIEX-PRICE-INDEX --start 2026-10-22 --end 2026-10-22",
	}
	// The FinMind tick root is frozen history: B1's later 13:30 bars come from
	// the Host's own Shioaji capture, so nothing reaches FinMind's paid tick.
	if len(trace) != len(want) {
		t.Fatalf("trace=%v", trace)
	}
	for i, call := range trace {
		if !strings.HasSuffix(call, " "+want[i]) {
			t.Fatalf("call %d: %s", i, call)
		}
	}
	// A failed TAIEX sync isolates that root alone; a failed TX skips both
	// basis inputs, which depend on TX's completed date.
	trace = nil
	marketFake(f, map[string]int{"TAIEX-PRICE-INDEX": 1}, &trace)
	synced, err = c.syncMarketRoots(context.Background(), b1, "2026-10-22", "candidate-isolated", diag)
	if err != nil || strings.Join(synced.failed, ",") != marketRootTAIEX || len(synced.available) != 3 {
		t.Fatalf("synced=%v err=%v", synced, err)
	}
	trace = nil
	marketFake(f, map[string]int{"TX": 1}, &trace)
	synced, err = c.syncMarketRoots(context.Background(), b1, "2026-10-22", "candidate-isolated", diag)
	if err != nil || strings.Join(synced.failed, ",") != marketRootTX+","+marketRootTAIEX+","+marketRootTXTick || strings.Join(synced.available, ",") != marketRootTMF || len(trace) != 2 {
		t.Fatalf("synced=%v err=%v trace=%v", synced, err, trace)
	}
}
