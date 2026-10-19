package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestDeploymentPublicSelectorControlsPreserveBoundedContract(t *testing.T) {
	p := newDeploymentFixture(t)
	base := p.f.override
	p.f.override = func(c Command) (CommandResult, bool) {
		if strings.Contains(strings.Join(c.Args, " "), "selector-config") {
			raw, _ := os.ReadFile(filepath.Join(p.d.runtime, "selector.pending.json"))
			return recoveryTestObject(recoveryObject{"status": "validated", "version": "2.0.0", "sha256": recoveryHash(raw), "live_effect": "none", "private": "PRIVATE"}), true
		}
		if strings.Contains(strings.Join(c.Args, " "), "selection-source") {
			return recoveryTestObject(recoveryObject{"status": "selection_requested", "trading_date": "2026-10-02", "idempotent_replay": false, "live_effect": "none", "private": "PRIVATE"}), true
		}
		return base(c)
	}
	raw := []byte(`{"version":"2.0.0","paper_selector_schema_version":1}`)
	result, err := p.d.UpdateSelector(context.Background(), base64.RawURLEncoding.EncodeToString(raw))
	if err != nil || result["sha256"] != recoveryHash(raw) || result["private"] != nil {
		t.Fatal(result, err)
	}
	actual, _ := os.ReadFile(p.d.selector)
	if string(actual) != string(raw) || recoveryExists(filepath.Join(p.d.runtime, "selector.pending.json")) {
		t.Fatal("selector did not publish cleanly")
	}
	for _, source := range []recoveryObject{{"selection_mode": "ai", "strategy_id": "", "strategy_version": "", "trial_date": "2026-10-02"}, {"selection_mode": "manual", "strategy_id": "cash", "strategy_version": "", "trial_date": "2026-10-02"}, {"selection_mode": "manual", "strategy_id": "approved", "strategy_version": "1.2.3", "trial_date": "2026-10-02"}} {
		result, err = p.d.SelectStrategy(context.Background(), base64.RawURLEncoding.EncodeToString(recoveryCanonical(source)))
		if err != nil || result["status"] != "selection_requested" || result["private"] != nil {
			t.Fatal(result, err)
		}
	}
	p.f.now = time.Date(2026, 10, 1, 10, 0, 0, 0, p.f.now.Location())
	if _, err = p.d.UpdateSelector(context.Background(), base64.RawURLEncoding.EncodeToString(raw)); err == nil {
		t.Fatal("intraday selector mutation allowed")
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
func TestDeploymentImageAdapterRequiresInheritedLockAndExactDurableIntent(t *testing.T) {
	p := newDeploymentFixture(t)
	ctx := context.Background()
	if _, err := p.d.AuthorizeImage(ctx, recoveryTestImage); err == nil {
		t.Fatal("adapter created its own authority")
	}
	unlock, _ := p.d.lock(ctx)
	defer unlock()
	if _, err := p.d.AuthorizeImage(ctx, recoveryTestImage); err == nil {
		t.Fatal("missing intent accepted")
	}
	if err := p.d.savePending(recoveryObject{"image": recoveryTestImage, "release_target": recoveryObject{"image_digest": p.metadata["image_digest"]}}); err != nil {
		t.Fatal(err)
	}
	for _, image := range []string{recoveryTestImage, recoveryString(p.metadata, "image_digest")} {
		if _, err := p.d.AuthorizeImage(ctx, image); err != nil {
			t.Fatal(err)
		}
	}
	if _, err := p.d.AuthorizeImage(ctx, strings.Replace(recoveryTestImage, strings.Repeat("a", 64), strings.Repeat("f", 64), 1)); err == nil {
		t.Fatal("foreign image accepted")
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
