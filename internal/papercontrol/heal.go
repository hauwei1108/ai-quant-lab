package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// Heal is the watchdog's bounded repair of the approved Paper runtime: it never
// releases, never changes the image and does nothing unless the container
// already runs exactly paper.current. It is the Go owner of the retired bash
// heal_paper and keeps its rules. The control lock and the trading tick lock
// are taken without waiting: a tick in flight, possibly inside an order step,
// defers heal to the next watchdog run. A Recovery Gate before or after the
// Broker restart leaves the container to failure safety. A recorded definitive
// evidence failure beside the canonical SQLite keeps the container running for
// cancel, flatten, Snapshot and Reconcile, so heal then only repairs a Host
// Broker that is not listening. The tick lock is released before the health
// wait so the next tick is not failed by it.
func (c *Controller) Heal(ctx context.Context) (map[string]any, error) {
	out := map[string]any{"status": "heal_skipped", "transaction_authority": false, "live_effect": "none"}
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil {
		return nil, err
	}
	if image == "" {
		out["reason"] = "paper_absent"
		return out, nil
	}
	if !recoveryImage.MatchString(image) {
		return nil, fail("paper_image_invalid")
	}
	control, err := c.recovery.lock(ctx, "control.lock")
	if err != nil {
		out["reason"] = "control_busy"
		return out, nil
	}
	defer control()
	if recoveryExists(c.recovery.gate) {
		out["reason"] = "recovery_gate"
		return out, nil
	}
	running, err := hostRun(ctx, c.cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.Image}}", c.cfg.Paper)
	if err != nil || string(running) != image {
		out["reason"] = "container_not_on_current"
		return out, nil
	}
	broker := newHostBroker(c.cfg)
	required := recoveryExists(filepath.Join(c.cfg.Root, "deployments", "paper.host-broker-required"))
	state, _ := hostRun(ctx, c.cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.State.Status}} {{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}", c.cfg.Paper)
	// The Owner stopped Paper on purpose (`stop paper`): while that same
	// container is still exited at the recorded moment, only `start paper` or a
	// release brings it back. A record that no longer describes the container
	// (something started it since) is stale and ignored; one docker cannot
	// confirm keeps heal away from Paper and the watchdog's alert still fires.
	// Beside invalid evidence heal never touches Paper anyway and only repairs
	// a Host Broker that is not listening, which it still does then.
	evidenceInvalid := opsruntime.ChainInvalidPath(filepath.Join(c.cfg.Root, "paper", "runtime", "runtime.sqlite3"))
	ownerStop := ownerStopState(ctx, c.cfg)
	switch ownerStop {
	case "honoured":
		out["reason"] = "owner_stopped"
		return out, nil
	case "unknown":
		if !recoveryExists(evidenceInvalid) {
			out["reason"] = "paper_state_unknown"
			return out, nil
		}
	}
	if string(state) == "running healthy" && (!required || broker.active(ctx)) {
		out["reason"] = "already_healthy"
		return out, nil
	}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
	if err != nil {
		out["reason"] = "tick_in_progress"
		return out, nil
	}
	released := false
	release := func() {
		if !released {
			released = true
			_ = unlock()
		}
	}
	defer release()
	// Failure safety does not take the tick lock; a Gate that appeared since
	// the first check means a safety close owns the Broker right now.
	if recoveryExists(c.recovery.gate) {
		out["reason"] = "recovery_gate"
		return out, nil
	}
	if recoveryExists(evidenceInvalid) {
		out["reason"] = "evidence_invalid"
		if broker.active(ctx) {
			out["broker"] = "listening"
			return out, nil
		}
		// A safety close that began while the Broker was probed owns its repair.
		if recoveryExists(c.recovery.gate) {
			out["reason"] = "recovery_gate"
			return out, nil
		}
		if _, err := hostRun(ctx, c.cfg, "broker_restart_failed", 60*time.Second, "systemctl", "restart", hostBrokerUnit); err != nil {
			return nil, err
		}
		if err := broker.waitListening(ctx, 20); err != nil {
			out["broker"] = "not_listening"
			return out, nil
		}
		out["broker"] = "restarted"
		return out, nil
	}
	// The evidence record went away meanwhile; an unconfirmed Owner stop still
	// keeps heal away from Paper.
	if ownerStop == "unknown" {
		out["reason"] = "paper_state_unknown"
		return out, nil
	}
	if _, err := hostRun(ctx, c.cfg, "broker_restart_failed", 60*time.Second, "systemctl", "restart", hostBrokerUnit); err != nil {
		return nil, err
	}
	// A tick that failed while heal held the lock starts failure safety, which
	// creates the Gate and then closes through the Broker.
	if recoveryExists(c.recovery.gate) {
		out["reason"] = "recovery_gate_after_broker_restart"
		return out, nil
	}
	if _, err := hostRun(ctx, c.cfg, "paper_restart_unknown", 60*time.Second, "docker", "restart", c.cfg.Paper); err != nil {
		return nil, err
	}
	// A stale record names a stop this Paper no longer is in; once heal has
	// started it again the record is removed, so later runs do not consult it.
	// `stop paper` writes it only under the control lock heal holds.
	if ownerStop == "stale" {
		_ = os.Remove(ownerStoppedPath(c.cfg))
	}
	// Only the restarts endanger an in-flight step; the next tick can work
	// against a starting container and fails closed on its own lock wait.
	release()
	d, err := NewDeployment(c.cfg)
	if err != nil {
		return nil, err
	}
	if err := d.waitHealthy(ctx, "paper"); err != nil {
		return nil, err
	}
	out["status"] = "healed"
	return out, nil
}
