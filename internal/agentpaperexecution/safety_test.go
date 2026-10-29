package agentpaperexecution

import (
	"context"
	"encoding/json"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

type fakeHostTool struct {
	results []hosttool.Result
	calls   []hostToolCall
}

func TestSafetyBindsVerifiedExecutionOwnerThroughHostGateway(t *testing.T) {
	root := t.TempDir()
	host := &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: []byte(`{"schema_version":"1","tool":"broker","command":"execution-evidence","status":"ok","data":{"cycle_id":"agent-paper-20260907","task_id":"original-task","records":[{"task_id":"original-task","client_order_id":"agent-paper-20260907-entry"}],"simulation":true,"production_accessed":false,"read_only":true}}`)}}}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260907", TaskID: "fallback-task", HostTool: host, RiskReducingOnly: true})
	if err != nil {
		t.Fatal(err)
	}
	oldPath := broker.contextPath
	if err := broker.BindExecutionOwner(context.Background()); err != nil {
		t.Fatal(err)
	}
	if broker.ExecutionTaskID() != "original-task" || !broker.riskReducingOnly || broker.contextPath == oldPath {
		t.Fatal("verified ownership was not rebound to an isolated safety context")
	}
	if _, err := os.Stat(oldPath); !os.IsNotExist(err) {
		t.Fatalf("old owned context still present: %v", err)
	}
	raw, err := os.ReadFile(broker.contextPath)
	if err != nil {
		t.Fatal(err)
	}
	var value map[string]any
	if json.Unmarshal(raw, &value) != nil || value["task_id"] != "original-task" || value["risk_reducing_only"] != true || value["execution_cycle_id"] != "agent-paper-20260907" {
		t.Fatalf("invalid rebound context: %s", raw)
	}
}

func TestConcurrentSafetyAdaptersOwnSeparateContexts(t *testing.T) {
	root := t.TempDir()
	config := ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260907", TaskID: "agent-paper-eod-safety", RiskReducingOnly: true, HostTool: &fakeHostTool{}}
	first, err := NewShioajiBroker(config)
	if err != nil {
		t.Fatal(err)
	}
	second, err := NewShioajiBroker(config)
	if err != nil {
		t.Fatal(err)
	}
	if first.contextPath == second.contextPath {
		t.Fatal("independent safety invocations share context ownership")
	}
	if err := first.Cleanup(); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(second.contextPath); err != nil {
		t.Fatalf("another safety invocation lost its context: %v", err)
	}
	if err := second.Cleanup(); err != nil {
		t.Fatal(err)
	}
}

func TestRehearsalAdapterOwnsPrivateContextsAndCannotSubmit(t *testing.T) {
	root := t.TempDir()
	workspace := filepath.Join(root, "workspace")
	active, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: workspace, CycleID: "agent-paper-20260923", TaskID: "active-paper", HostTool: &fakeHostTool{}})
	if err != nil {
		t.Fatal(err)
	}
	defer active.Cleanup()
	rehearsalCycle := "agent-paper-replay-20260923-abcdef123456"
	rehearsal, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: workspace, CycleID: rehearsalCycle, TaskID: "rehearsal", HostTool: &fakeHostTool{}, RehearsalOnly: true})
	if err != nil {
		t.Fatal(err)
	}
	if rehearsal.contextPath == active.contextPath || rehearsal.marketContextPath == active.marketContextPath {
		t.Fatal("rehearsal shares the active Paper Context")
	}
	if _, err = rehearsal.SubmitPrepared(context.Background(), PreparedOrder{}); !errors.Is(err, ErrInvalidRequest) {
		t.Fatalf("rehearsal submit err=%v", err)
	}
	rehearsalObservation := filepath.Join(workspace, "data", "market", "realtime", rehearsalCycle+"-opening-observation.json")
	rehearsalAuthorization := filepath.Join(workspace, "execution", "authorizations", rehearsalCycle+"-day-entry-1.json")
	activeAuthorization := filepath.Join(workspace, "execution", "authorizations", "agent-paper-20260923-day-entry-1.json")
	if err = os.MkdirAll(filepath.Dir(rehearsalObservation), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.MkdirAll(filepath.Dir(rehearsalAuthorization), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(rehearsalObservation, []byte("{}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(rehearsalAuthorization, []byte("{}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(activeAuthorization, []byte("{}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err = rehearsal.Cleanup(); err != nil {
		t.Fatal(err)
	}
	if _, err = os.Stat(rehearsalObservation); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("rehearsal observation remains: %v", err)
	}
	if _, err = os.Stat(rehearsalAuthorization); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("rehearsal authorization remains: %v", err)
	}
	if _, err = os.Stat(activeAuthorization); err != nil {
		t.Fatalf("rehearsal cleanup removed active authorization: %v", err)
	}
	for _, path := range []string{active.contextPath, active.marketContextPath} {
		if _, err = os.Stat(path); err != nil {
			t.Fatalf("rehearsal cleanup removed active Paper state %s: %v", path, err)
		}
	}
}

type hostToolCall struct {
	tool      string
	arguments []string
}

func (f *fakeHostTool) Run(_ context.Context, tool string, arguments ...string) (hosttool.Result, error) {
	f.calls = append(f.calls, hostToolCall{tool: tool, arguments: append([]string(nil), arguments...)})
	if len(f.results) == 0 {
		return hosttool.Result{}, errors.New("unexpected host Tool call")
	}
	result := f.results[0]
	f.results = f.results[1:]
	return result, nil
}

func TestExpiredUnusedAuthorizationCanRefreshButSubmittedOrderCannot(t *testing.T) {
	directory := t.TempDir()
	path := filepath.Join(directory, "authorization.json")
	requestPath := filepath.Join(directory, "execution", "request.json")
	now := time.Date(2026, 8, 13, 9, 0, 0, 0, taipei())
	old := testAuthorization(now.Add(-20*time.Minute), now.Add(-5*time.Minute))
	if err := writeImmutableOrEqual(path, old); err != nil {
		t.Fatal(err)
	}
	fresh := testAuthorization(now, now.Add(15*time.Minute))
	if err := writeRefreshableAuthorization(path, requestPath, fresh, now); err != nil {
		t.Fatal(err)
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	var stored map[string]any
	if json.Unmarshal(raw, &stored) != nil || stored["issued_at"] != now.Format(time.RFC3339Nano) {
		t.Fatalf("authorization was not refreshed: %s", raw)
	}
	if err = os.MkdirAll(filepath.Dir(requestPath), 0o700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(requestPath, []byte("{}\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	later := now.Add(20 * time.Minute)
	if err = writeRefreshableAuthorization(path, requestPath, testAuthorization(later, later.Add(15*time.Minute)), later); !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("err=%v, want broker state unknown", err)
	}
}

func TestShioajiBrokerUsesHostGatewayAndRequiresSimulationProof(t *testing.T) {
	root := t.TempDir()
	host := &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: []byte(`{"schema_version":"1","tool":"broker","command":"simulation-instrument","status":"ok","data":{"production_accessed":false,"instrument":{"reference":321.5}}}`)}}}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260814", TaskID: "tmf-agent-paper-canary-operational-release", HostTool: host})
	if err != nil {
		t.Fatal(err)
	}
	price, err := broker.ReferencePrice(context.Background(), "TMFR1")
	if err != nil || price != 321.5 {
		t.Fatalf("price=%v err=%v", price, err)
	}
	if len(host.calls) != 1 || host.calls[0].tool != "broker" || host.calls[0].arguments[0] != "simulation-instrument" {
		t.Fatalf("calls=%#v", host.calls)
	}

	host.results = []hosttool.Result{{ExitCode: 0, Stdout: []byte(`{"schema_version":"1","tool":"broker","command":"simulation-instrument","status":"ok","data":{"production_accessed":true,"instrument":{"reference":321.5}}}`)}}
	if _, err = broker.ReferencePrice(context.Background(), "TMFR1"); err == nil {
		t.Fatal("production access proof must fail closed")
	}
}

func TestShioajiBrokerAcceptsSDKNoiseOnlyBeforeTheFinalEnvelope(t *testing.T) {
	root := t.TempDir()
	envelope := `{"schema_version":"1","tool":"broker","command":"simulation-instrument","status":"ok","data":{"production_accessed":false,"instrument":{"reference":321.5}}}`
	host := &fakeHostTool{results: []hosttool.Result{{ExitCode: 0, Stdout: []byte("Shioaji SDK initialized\n" + envelope + "\n")}}}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260821", TaskID: "tmf-agent-paper-canary-operational-release", HostTool: host})
	if err != nil {
		t.Fatal(err)
	}
	price, err := broker.ReferencePrice(context.Background(), "TMFR1")
	if err != nil || price != 321.5 {
		t.Fatalf("price=%v err=%v", price, err)
	}

	host.results = []hosttool.Result{{ExitCode: 0, Stdout: []byte(envelope + "\nuntrusted trailing output\n")}}
	if _, err = broker.ReferencePrice(context.Background(), "TMFR1"); err == nil {
		t.Fatal("non-envelope trailing output must fail closed")
	}
}

func TestSimulationTMFPositionRejectsOtherProducts(t *testing.T) {
	_, _, _, _, _, _, err := simulationTMFPosition([]simulationPosition{{Code: "TXFR1", Direction: "Buy", Quantity: 1}})
	if !errors.Is(err, ErrBrokerStateUnknown) {
		t.Fatalf("err=%v", err)
	}
}

func TestPaperArtifactPathAcceptsOnlyTheGatewayTranslation(t *testing.T) {
	workspace := filepath.FromSlash("/opt/aiql/workspace")
	output := filepath.Join(workspace, "risk", "snapshots", "agent-paper-20260821-simulation-1.json")
	hostArtifact := filepath.FromSlash("/srv/aiql/paper/workspace/risk/snapshots/agent-paper-20260821-simulation-1.json")
	if !matchesPaperArtifactPath(hostArtifact, output, workspace) {
		t.Fatal("registered host gateway translation must be accepted")
	}
	if matchesPaperArtifactPath(filepath.FromSlash("/tmp/agent-paper.json"), output, workspace) {
		t.Fatal("artifact outside the Paper workspace must fail closed")
	}
}

func TestPaperArtifactPathAcceptsLegacyHostAdapterTranslation(t *testing.T) {
	workspace := filepath.FromSlash("/opt/aiql/workspace")
	output := filepath.Join(workspace, "risk", "snapshots", "agent-paper-20260827-simulation-1.json")
	legacyHostArtifact := filepath.FromSlash("/srv/aiql/operational/workspace/risk/snapshots/agent-paper-20260827-simulation-1.json")
	if !matchesPaperArtifactPath(legacyHostArtifact, output, workspace) {
		t.Fatal("the private exact-digest Host Broker adapter translation must be accepted")
	}
}

func TestPaperArtifactPathRejectsContainerLocalTranslation(t *testing.T) {
	workspace := filepath.FromSlash("/opt/aiql/workspace")
	output := filepath.Join(workspace, "risk", "snapshots", "agent-paper-20260827-simulation-1.json")
	if matchesPaperArtifactPath(output, output, workspace) {
		t.Fatal("Host Broker evidence must use one of the two approved Host roots")
	}
}

func TestIntradayQuoteReadsTheRegisteredMarketEnvelope(t *testing.T) {
	for _, readOnly := range []bool{false, true} {
		t.Run(map[bool]string{false: "execution", true: "observation"}[readOnly], func(t *testing.T) {
			root := t.TempDir()
			workspace := filepath.Join(root, "workspace")
			cycleID := "agent-paper-20260820"
			host := &fakeHostTool{}
			broker, err := NewShioajiBroker(ShioajiBrokerConfig{
				RepositoryRoot: root, WorkspaceRoot: workspace, CycleID: cycleID,
				TaskID: "tmf-agent-paper-canary-operational-release", ReadOnly: readOnly,
				Now: func() time.Time { return time.Date(2026, 8, 20, 11, 0, 0, 0, taipei()) }, HostTool: host,
			})
			if err != nil {
				t.Fatal(err)
			}
			output := broker.observationOutput("data/market/realtime", "-intraday-quote.json")
			if err := os.MkdirAll(filepath.Dir(output), 0o700); err != nil {
				t.Fatal(err)
			}
			payload := `{"schema_version":"1","tool":"market","command":"quote","status":"ok","data":{"artifact":"` + filepath.ToSlash(output) + `","read_only":true,"account_queries":false,"order_effect":"none","observation":{"contract":"TMFR1","delivery_month":"202608","observed_at":"2026-08-20T11:00:00+08:00","open":321,"high":323,"low":320,"last":322,"fresh":true}}}`
			relative, err := filepath.Rel(workspace, output)
			if err != nil {
				t.Fatal(err)
			}
			hostArtifact := filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)
			payload = strings.Replace(payload, filepath.ToSlash(output), filepath.ToSlash(hostArtifact), 1)
			if err := os.WriteFile(output, []byte(payload), 0o600); err != nil {
				t.Fatal(err)
			}
			host.results = []hosttool.Result{{ExitCode: 0, Stdout: []byte(payload)}}
			quote, err := broker.IntradayQuote(context.Background())
			if err != nil {
				t.Fatal(err)
			}
			if quote.Contract != "TMFR1" || quote.DeliveryMonth != "202608" || quote.Last != 322 || !quote.Verified {
				t.Fatalf("quote=%#v", quote)
			}
			if err = broker.Cleanup(); err != nil {
				t.Fatal(err)
			}
			if _, err = os.Stat(output); !errors.Is(err, os.ErrNotExist) {
				t.Fatalf("quote artifact retained: %v", err)
			}
		})
	}
}

func TestHostToolFailureReportsOnlyTheBoundedErrorCode(t *testing.T) {
	root := t.TempDir()
	host := &fakeHostTool{results: []hosttool.Result{{ExitCode: 4, Stdout: []byte(`{"schema_version":"1","tool":"market","command":"quote","status":"error","data":{},"error":{"code":"quote_unavailable","message":"sensitive detail"}}`)}}}
	broker, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: "agent-paper-20260821", TaskID: "tmf-agent-paper-canary-operational-release", HostTool: host})
	if err != nil {
		t.Fatal(err)
	}
	_, err = broker.IntradayQuote(context.Background())
	if err == nil || err.Error() != "market quote failed: quote_unavailable" {
		t.Fatalf("err=%v", err)
	}
	if strings.Contains(err.Error(), "sensitive") {
		t.Fatal("unbounded Tool error content leaked")
	}
}

func TestBrokerAuthorizationTimeUsesCrossVersionWholeSecondISO8601(t *testing.T) {
	value := time.Date(2026, 8, 26, 11, 30, 18, 604064653, time.FixedZone("Asia/Taipei", 8*60*60))
	if got := brokerAuthorizationTime(value); got != "2026-08-26T11:30:18+08:00" {
		t.Fatalf("got=%s", got)
	}
}

func TestVerifiedOrderStateRetriesStatusAndReconciliationWithoutResubmit(t *testing.T) {
	originalDelay := brokerStateRetryDelay
	brokerStateRetryDelay = 0
	t.Cleanup(func() { brokerStateRetryDelay = originalDelay })
	broker := &recordingBroker{statusFailures: 1, reconcileFailures: 1}
	status, err := verifiedOrderState(context.Background(), broker, "agent-paper-20260826-entry")
	if err != nil || status.State != "filled" {
		t.Fatalf("status=%+v err=%v", status, err)
	}
	if len(broker.orders) != 0 {
		t.Fatalf("status retry resubmitted an order: %+v", broker.orders)
	}
	want := []string{"status:agent-paper-20260826-entry", "status:agent-paper-20260826-entry", "reconcile:agent-paper-20260826-entry", "reconcile:agent-paper-20260826-entry"}
	if !slices.Equal(broker.operations, want) {
		t.Fatalf("operations=%v", broker.operations)
	}
}

func testAuthorization(issuedAt, expiresAt time.Time) map[string]any {
	return map[string]any{
		"schema_version": 1, "authorization_id": "go-risk-test", "source_tool": "risk", "authorized": true, "overridable": false,
		"issued_at": issuedAt.Format(time.RFC3339Nano), "expires_at": expiresAt.Format(time.RFC3339Nano), "task_id": "tmf-agent-paper-canary-operational-release", "mode": "simulation",
		"order": map[string]any{"product": "TMF", "contract": "TMFR1", "action": "Buy", "position_effect": "Open", "quantity": 1, "price_type": "MKT", "price": 0, "time_in_force": "IOC", "estimated_margin": 31800},
		"risk":  map[string]any{"reason_code": "approved", "state": "normal"},
	}
}
