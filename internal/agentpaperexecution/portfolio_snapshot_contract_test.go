package agentpaperexecution

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
	"github.com/hauwei1108/ai-quant-lab/internal/paperrisk"
)

type sdkPositionHost struct {
	root, python, workspace string
	now                     func() time.Time
	held                    bool
}

func (h *sdkPositionHost) Run(ctx context.Context, tool string, args ...string) (hosttool.Result, error) {
	if tool != "broker" || len(args) == 0 || args[0] != "simulation-snapshot" {
		return hosttool.Result{}, fmt.Errorf("unexpected fixture command: %s %v", tool, args)
	}
	value := func(flag string) string {
		for i := 0; i+1 < len(args); i++ {
			if args[i] == flag {
				return args[i+1]
			}
		}
		return ""
	}
	state := "flat"
	if h.held {
		state = "held"
	}
	command := exec.CommandContext(ctx, h.python, "-B", "-m", "tools.broker.tests.portfolio_snapshot_fixture",
		value("--context"), value("--output"), h.now().Format(time.RFC3339Nano), state)
	command.Dir = h.root
	out, err := command.CombinedOutput()
	if err != nil {
		return hosttool.Result{}, fmt.Errorf("offline snapshot producer: %w: %s", err, out)
	}
	// Model only the production Host/container mount translation; snapshot bytes
	// are produced by the real Python command and parsed by the real Go reader.
	var envelope map[string]any
	if err = json.Unmarshal(out, &envelope); err != nil {
		return hosttool.Result{}, err
	}
	relative, err := filepath.Rel(h.workspace, value("--output"))
	if err != nil {
		return hosttool.Result{}, err
	}
	envelope["data"].(map[string]any)["artifact"] = filepath.Join(filepath.FromSlash("/srv/aiql/paper/workspace"), relative)
	out, err = json.Marshal(envelope)
	if err != nil {
		return hosttool.Result{}, err
	}
	return hosttool.Result{Stdout: out}, nil
}

type sdkSnapshotPortfolioBroker struct {
	portfolioBrokerFixture
	reader *ShioajiBroker
}

func (b *sdkSnapshotPortfolioBroker) SnapshotForNewRisk(ctx context.Context, id string) (AccountSnapshot, error) {
	return b.reader.SnapshotForNewRisk(ctx, id)
}
func (b *sdkSnapshotPortfolioBroker) Cancel(context.Context, string) (OrderStatus, error) {
	// The order is already externally filled; cancellation cannot undo its fill.
	return b.status, nil
}

func TestPortfolioConfirmsSDKPositionThroughPythonSnapshotAndGoReader(t *testing.T) {
	python, err := exec.LookPath("python")
	if err != nil {
		python, err = exec.LookPath("python3")
	}
	if err != nil {
		t.Fatal("Python is required for the real snapshot producer regression")
	}
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	for _, recovery := range []bool{false, true} {
		t.Run(fmt.Sprintf("safety_recovery=%t", recovery), func(t *testing.T) {
			at := time.Date(2026, 10, 12, 8, 47, 3, 0, taipei())
			now := at
			host := &sdkPositionHost{root: root, python: python, now: func() time.Time { return now }}
			workspace := filepath.Join(t.TempDir(), "workspace")
			host.workspace = workspace
			reader, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: filepath.Dir(workspace), WorkspaceRoot: workspace,
				CycleID: "agent-paper-20261012", TaskID: "portfolio-task", HostTool: host, Now: host.now})
			if err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = reader.Cleanup() })
			broker := &sdkSnapshotPortfolioBroker{reader: reader}
			store := &portfolioStoreFixture{}
			caller, err := NewPortfolioCaller(PortfolioCallerConfig{ReleaseID: "fixture", CycleID: "agent-paper-20261012",
				SourceSHA256: strings.Repeat("a", 64), Broker: broker, Store: store, Now: host.now})
			if err != nil {
				t.Fatal(err)
			}
			request := portfolioOpenRequest(t, "TMF202610")
			request.Risk.Order.Side = paperrisk.OrderSideSell
			request.Risk.Order.EntryPriceTWD, request.Risk.Order.ProtectiveStopTWD = 49066, 49458
			request.Opening.Side = multidaypaper.Short
			id := "agent-paper-20261012-day-entry"
			if _, err = caller.Authorize(context.Background(), id, "", request); err != nil {
				t.Fatal(err)
			}
			host.held, now = true, at.Add(9*time.Second)
			broker.status = filledPortfolioOrder(id, at.Add(4*time.Second), 49066)
			if recovery {
				_, err = caller.CancelPending(context.Background())
			} else {
				_, err = caller.ConfirmOpen(context.Background(), id)
			}
			if err != nil {
				t.Fatalf("broker-confirmed SDK position did not enter the ledger: %v", err)
			}
			if store.ledger.Pending != nil || store.ledger.State.Book().Day == nil || store.ledger.State.Book().NetByContract()["TMF202610"] != -1 {
				t.Fatalf("filled short position was not recovered: %+v", store.ledger)
			}
		})
	}
}
