package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// assertRuntimeHealthy intentionally does not require a trading Context.
// Isolated rehearsal can diagnose a missing/invalid Context independently.
func (c *Controller) assertRuntimeHealthy(ctx context.Context) (string, error) {
	raw, err := readBounded(filepath.Join(c.cfg.Root, "deployments/paper.current"), 4096)
	if err != nil {
		return "", fail("paper_image_unavailable")
	}
	image := strings.TrimSpace(string(raw))
	if !recoveryImage.MatchString(image) {
		return "", fail("paper_image_invalid")
	}
	for _, probe := range []struct {
		args []string
		want string
	}{
		{[]string{"docker", "inspect", "--format", "{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.Image}}", c.cfg.Paper}, "running|healthy|" + image},
		{[]string{"systemctl", "is-active", "aiql-host-broker.service"}, "active"},
	} {
		out, e := c.recovery.command(ctx, probe.args, "paper_health_unknown", 5*time.Second)
		if e != nil || string(out) != probe.want {
			return "", fail("paper_health_unknown")
		}
	}
	live, err := c.recovery.command(ctx, []string{"docker", "inspect", "--format", "{{.State.Status}}", "aiql-live"}, "live_state_unknown", 5*time.Second)
	if err != nil || !recoveryHas([]string{"created", "exited"}, string(live)) {
		return "", fail("live_not_stopped")
	}
	broker, err := c.recovery.command(ctx, []string{"readlink", "-f", "/opt/aiql/host-broker/current"}, "broker_image_unknown", 5*time.Second)
	if err != nil || filepath.Base(string(broker)) != image[strings.LastIndex(image, ":")+1:] {
		return "", fail("broker_image_mismatch")
	}
	if _, err = c.recovery.command(ctx, []string{"docker", "exec", c.cfg.Paper, "test", "-S", "/run/aiql-broker/broker.sock"}, "broker_socket_unavailable", 5*time.Second); err != nil {
		return "", err
	}
	return image, nil
}

func (c *Controller) validationPaused(ctx context.Context) (Outcome, error) {
	out := c.outcome("assert-paused", "verified_paused", "", Binding{})
	if err := c.recovery.paused(ctx); err != nil {
		return out, err
	}
	if _, err := c.recovery.serviceState(ctx, false); err != nil {
		return out, err
	}
	if _, _, pending, err := runtimeCommandObservation(c.runtimeCommandPath()); err != nil || pending {
		return out, fail("runtime_command_terminal_unknown")
	}
	_, err := c.assertRuntimeHealthy(ctx)
	return out, err
}

func (c *Controller) validationSnapshot(ctx context.Context) (any, error) {
	if _, err := c.validationPaused(ctx); err != nil {
		return nil, err
	}
	value, err := c.recovery.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	if _, err = c.validationPaused(ctx); err != nil {
		return nil, err
	}
	out := map[string]any{"status": "passed", "scope": "real_read_only_snapshot", "observed_at": value["as_of"], "orders_verified": true, "simulation": true, "live_effect": "none", "transaction_authority": false}
	for _, key := range []string{"current_total_contracts", "active_order_count", "unknown_order_count"} {
		out[key] = value[key]
	}
	return out, nil
}

// Only the risk-reducing safety path can repair its existing Broker mount.
// The bounded setup attempt never grants entry or removes the Safety Gate.
func (c *Controller) ensureSafetyBroker(ctx context.Context) error {
	gate, err := c.recovery.gateObservation()
	if err != nil || gate == nil {
		return fail("safety_gate_missing")
	}
	ctx, cancel := context.WithTimeout(ctx, 30*time.Second)
	defer cancel()
	raw, err := readBounded(filepath.Join(c.cfg.Root, "deployments/paper.current"), 4096)
	if err != nil {
		return fail("paper_image_unavailable")
	}
	image := strings.TrimSpace(string(raw))
	if !recoveryImage.MatchString(image) {
		return fail("paper_image_invalid")
	}
	state, activeErr := c.recovery.command(ctx, []string{"systemctl", "is-active", hostBrokerUnit}, "broker_unavailable", 2*time.Second)
	if activeErr != nil || string(state) != "active" || !hostBrokerListening(newHostBroker(c.cfg).socket) {
		// The Go installer reuses the extracted release of the current image and
		// restarts the unit until its socket listens: a bounded setup, never a pull.
		if _, err = hostBrokerInstall(ctx, c.cfg, image); err != nil {
			return fail("broker_setup_failed")
		}
	}
	probe := func() error {
		_, err := c.recovery.command(ctx, []string{"docker", "exec", c.cfg.Paper, "test", "-S", "/run/aiql-broker/broker.sock"}, "broker_socket_unavailable", 2*time.Second)
		return err
	}
	if probe() == nil {
		return nil
	}
	if _, err = c.recovery.command(ctx, []string{"docker", "restart", c.cfg.Paper}, "paper_restart_unknown", 10*time.Second); err != nil {
		return err
	}
	// The safety path started Paper again, so the Owner's earlier stop no
	// longer describes it; heal and the watchdog watch it from here on.
	_ = os.Remove(ownerStoppedPath(c.cfg))
	for i := 0; i < 12; i++ {
		if _, err = c.assertRuntimeHealthy(ctx); err == nil {
			return nil
		}
		if err = c.decisionSleep(ctx, 2*time.Second); err != nil {
			return err
		}
	}
	return fail("broker_socket_unavailable")
}
