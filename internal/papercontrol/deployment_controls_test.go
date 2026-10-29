package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"strings"
	"testing"
)

func TestDeploymentPublicSelectionControlPreservesBoundedContract(t *testing.T) {
	p := newDeploymentFixture(t)
	base := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if strings.Contains(strings.Join(c.Args, " "), "selection-source") {
			return recoveryTestObject(recoveryObject{"status": "selection_requested", "trading_date": "2026-10-02", "idempotent_replay": false, "live_effect": "none", "private": "PRIVATE"}), true
		}
		return base(c)
	}
	cash := recoveryObject{"selection_mode": "manual", "strategy_id": "cash", "strategy_version": "", "trial_date": "2026-10-02"}
	result, err := p.d.SelectStrategy(context.Background(), base64.RawURLEncoding.EncodeToString(recoveryCanonical(cash)))
	if err != nil || result["status"] != "selection_requested" || result["private"] != nil {
		t.Fatal(result, err)
	}
	// Every strategy judges each day on its own rules, so a single-strategy
	// or "ai" choice is no longer a request the host accepts.
	for _, source := range []recoveryObject{{"selection_mode": "ai", "strategy_id": "", "strategy_version": "", "trial_date": "2026-10-02"}, {"selection_mode": "manual", "strategy_id": "approved", "strategy_version": "1.2.3", "trial_date": "2026-10-02"}} {
		if result, err := p.d.SelectStrategy(context.Background(), base64.RawURLEncoding.EncodeToString(recoveryCanonical(source))); err == nil {
			t.Fatal(source, result)
		}
	}
	p.f.assertNoToggle()
}
func TestDeploymentStaleContextCleanupRefusesActiveOrUnknownThenRemovesOnlyOwnFiles(t *testing.T) {
	for _, kind := range []string{"active", "unknown", "clean"} {
		t.Run(kind, func(t *testing.T) {
			p := newDeploymentFixture(t)
			p.paused()
			if kind != "active" {
				_ = os.Remove(p.f.r.contextPath)
			}
			p.f.write("paper/workspace/automation/agent-paper-broker-context.json", recoveryCanonical(recoveryObject{"task_id": "approved:stale", "mode": "simulation", "status": "active", "test_only": true, "products": []string{"TMF"}, "trading": true, "execution_authorization_ttl_minutes": 15}))
			if kind == "unknown" {
				p.f.write("host/runtime-command.pending.json", []byte("invalid"))
			}
			result, err := p.d.RecoverStaleContext(context.Background())
			if kind == "clean" {
				if err != nil || result["status"] != "stale_context_removed" || recoveryExists(p.f.r.brokerContext) {
					t.Fatal(result, err)
				}
			} else if err == nil || !recoveryExists(p.f.r.brokerContext) {
				t.Fatal(result, err)
			}
			p.f.assertNoToggle()
		})
	}
}
func TestDeploymentPublicReleaseRotationRetainsGateAndContext(t *testing.T) {
	p, _, _ := newUpgradeFixture(t)
	p.paused()
	p.f.write("host/RECOVERY_REQUIRES_RECONCILIATION", []byte("foreign safety gate\n"))
	before, _ := os.ReadFile(p.f.r.contextPath)
	result, err := p.d.Release(context.Background(), recoveryTestImage)
	if err != nil || result["status"] != "deployed" || result["recovery_gate_retained"] != true || p.releases != 1 {
		t.Fatal(result, err)
	}
	after, _ := os.ReadFile(p.f.r.contextPath)
	gate, _ := os.ReadFile(p.d.gate)
	if string(after) != string(before) || string(gate) != "foreign safety gate\n" {
		t.Fatal("rotation altered context or Gate")
	}
	p.assertNoRisk(t)
}
func TestDeploymentPublicReleaseNewImageWithoutContextStaysPaused(t *testing.T) {
	p, _, _ := newUpgradeFixture(t)
	p.paused()
	_ = os.Remove(p.f.r.contextPath)
	result, err := p.d.Release(context.Background(), recoveryString(p.metadata, "image_digest"))
	if err != nil || result["status"] != "deployed" || p.releases != 1 {
		t.Fatal(result, err)
	}
	p.assertNoRisk(t)
}
func TestDeploymentPublicReleaseCannotRebindUnapprovedScope(t *testing.T) {
	p := newDeploymentFixture(t)
	_, err := p.d.Release(context.Background(), recoveryString(p.metadata, "image_digest"))
	if err == nil || p.releases != 0 || recoveryExists(p.d.pendingPath) {
		t.Fatal(err)
	}
	p.f.assertNoToggle()
}
