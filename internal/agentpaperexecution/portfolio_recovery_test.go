package agentpaperexecution

import (
	"context"
	"encoding/json"
	"errors"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

type recoveryProofTool struct {
	id, cycle, owner                     string
	status, reconcile                    string
	statusVerified                       bool
	statusSHA, reconcileSHA, metadataSHA string
	order                                map[string]any
	calls                                []string
}

func (p *recoveryProofTool) Run(_ context.Context, tool string, args ...string) (hosttool.Result, error) {
	command := args[0]
	p.calls = append(p.calls, command)
	data := map[string]any{"production_accessed": false, "mode": "simulation"}
	if command == "execution-evidence" {
		data["cycle_id"], data["task_id"], data["simulation"], data["read_only"] = p.cycle, p.owner, true, true
		data["records"] = []any{map[string]any{"client_order_id": p.id, "task_id": p.owner, "request_sha256": p.metadataSHA, "authorization_sha256": strings.Repeat("b", 64), "order": p.order}}
	} else {
		state, sha, verified := p.status, p.statusSHA, p.statusVerified
		if command == "execution-reconcile" {
			state, sha, verified = p.reconcile, p.reconcileSHA, true
			data["matched"] = true
		}
		data["client_order_id"], data["state"], data["external_state_verified"], data["request_sha256"] = p.id, state, verified, sha
		data["last_event_sha256"] = strings.Repeat("c", 64)
		external := map[string]any{"order_quantity": 1, "deal_quantity": 0, "cancel_quantity": 1}
		if state == "filled" {
			external["deal_quantity"], external["cancel_quantity"], external["filled_quantity"], external["fill_price"] = 1, 0, 1, 45000
		}
		data["external_status"] = external
	}
	raw, err := json.Marshal(map[string]any{"schema_version": "1", "tool": tool, "command": command, "status": "ok", "data": data})
	return hosttool.Result{Stdout: raw}, err
}

func TestBrokerRecoveryRequiresMatchingExternalCancellationAndOrderIdentity(t *testing.T) {
	for _, test := range []struct {
		name   string
		mutate func(*recoveryProofTool)
		valid  bool
		calls  int
	}{
		{"confirmed_cancel", func(*recoveryProofTool) {}, true, 3},
		{"status_filled_reconcile_cancelled", func(p *recoveryProofTool) { p.status = "filled" }, false, 1},
		{"status_unknown_reconcile_cancelled", func(p *recoveryProofTool) { p.status = "unknown" }, false, 1},
		{"status_active", func(p *recoveryProofTool) { p.status = "submitted" }, false, 1},
		{"status_not_verified", func(p *recoveryProofTool) { p.statusVerified = false }, false, 1},
		{"reconcile_filled", func(p *recoveryProofTool) { p.reconcile = "filled" }, false, 2},
		{"different_requests", func(p *recoveryProofTool) { p.reconcileSHA = strings.Repeat("d", 64) }, false, 2},
		{"metadata_request_changed", func(p *recoveryProofTool) { p.metadataSHA = strings.Repeat("d", 64) }, false, 3},
		{"another_owner", func(p *recoveryProofTool) { p.owner = "another-program" }, false, 3},
		{"wrong_side", func(p *recoveryProofTool) { p.order["action"] = "Buy" }, false, 3},
		{"opening_order", func(p *recoveryProofTool) { p.order["position_effect"] = "Open" }, false, 3},
		{"wrong_contract", func(p *recoveryProofTool) { p.order["contract"] = "TXFR1" }, false, 3},
		{"multiple_contracts", func(p *recoveryProofTool) { p.order["quantity"] = 2 }, false, 3},
		{"wrong_order_type", func(p *recoveryProofTool) { p.order["time_in_force"] = "ROD" }, false, 3},
	} {
		t.Run(test.name, func(t *testing.T) {
			cycle := "agent-paper-20261013"
			p := &recoveryProofTool{id: cycle + "-day-exit-1", cycle: cycle, owner: "program", status: "cancelled", reconcile: "cancelled", statusVerified: true, statusSHA: strings.Repeat("a", 64), reconcileSHA: strings.Repeat("a", 64), metadataSHA: strings.Repeat("a", 64), order: map[string]any{"product": "TMF", "contract": "TMFR1", "action": "Sell", "position_effect": "Close", "quantity": 1, "price_type": "MKT", "price": 0, "time_in_force": "IOC"}}
			test.mutate(p)
			root := t.TempDir()
			b, err := NewShioajiBroker(ShioajiBrokerConfig{RepositoryRoot: root, WorkspaceRoot: filepath.Join(root, "workspace"), CycleID: cycle, TaskID: "program", HostTool: p})
			if err != nil {
				t.Fatal(err)
			}
			err = b.VerifyCancelledClose(context.Background(), p.id, Sell)
			if test.valid && err != nil || !test.valid && !errors.Is(err, ErrBrokerStateUnknown) {
				t.Fatalf("proof result=%v calls=%v", err, p.calls)
			}
			if len(p.calls) != test.calls {
				t.Fatalf("unexpected later query or mutation: %v", p.calls)
			}
		})
	}
}

func TestBrokerConflictingOrderEvidenceIsNotRetried(t *testing.T) {
	calls := 0
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	_, err := retryBrokerOrderState(ctx, func() (OrderStatus, error) {
		calls++
		return OrderStatus{}, &brokerToolFailure{Tool: "broker", Command: "execution-status", Code: "simulation_order_status_inconsistent"}
	}, func(OrderStatus) bool { return false })
	var failure *brokerToolFailure
	if !errors.As(err, &failure) || calls != 1 {
		t.Fatalf("contradiction was retried: calls=%d error=%v", calls, err)
	}
}
