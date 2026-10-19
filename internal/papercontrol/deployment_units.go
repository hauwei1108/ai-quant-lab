package papercontrol

import (
	"context"
	"encoding/base64"
	"errors"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// UnitReplacement describes only the fixed Paper units owned by this release.
// The installer records these exact bytes BEFORE changing a unit. This closes
// the kill-after-install/before-return recovery gap without trusting whatever
// a later process happens to find on disk.
type UnitReplacement struct {
	Content []byte
	Mode    os.FileMode
	Remove  bool
}

func (d *Deployment) StageUnitReplacement(changes map[string]UnitReplacement) error {
	owner, ok := d.cfg.Locks.(interface{ Owned(string) bool })
	if !ok || !owner.Owned(filepath.Join(d.cfg.StateDir, "control.lock")) {
		return unsafeDeployment("paper_unit_stage_requires_control_lock")
	}
	pending, err := d.pending()
	if err != nil {
		return err
	}
	if pending == nil {
		return unsafeDeployment("paper_unit_stage_requires_pending_operation")
	}
	if err = d.validateUnitOwnership(pending, recoveryMap(pending["installed_units"])); err != nil {
		return err
	}
	expected, err := d.unitFiles()
	if err != nil {
		return err
	}
	for name, change := range changes {
		if !recoveryHas(deploymentUnitFiles(), name) {
			return fail("paper_unit_replacement_scope_invalid")
		}
		if change.Remove {
			if len(change.Content) != 0 {
				return fail("paper_unit_replacement_invalid")
			}
			expected[name] = nil
			continue
		}
		if len(change.Content) == 0 || len(change.Content) > 256*1024 || change.Mode.Perm() != change.Mode || change.Mode > 0777 {
			return fail("paper_unit_replacement_invalid")
		}
		expected[name] = recoveryObject{"content_base64": base64.StdEncoding.EncodeToString(change.Content), "sha256": recoveryHash(change.Content), "mode": int(installEffectiveMode(change.Mode))}
	}
	// The original snapshot is already an allowed terminal. When staging its
	// restoration, retain proof of the intermediate version too: a kill before
	// the first rollback write must remain recoverable.
	baseline, prior := recoveryMap(pending["unit_files"]), recoveryMap(pending["installed_units"])
	for name, value := range expected {
		if recoveryEqual(value, baseline[name]) {
			if old, exists := prior[name]; exists {
				expected[name] = old
			}
		}
	}
	pending["installed_units"] = expected
	return d.savePending(pending)
}

func deploymentUnitFiles() []string {
	names := map[string]bool{}
	for _, name := range recoveryAllTimers() {
		names[name] = true
		names[strings.TrimSuffix(name, ".timer")+".service"] = true
	}
	for _, name := range recoveryServices {
		names[name] = true
	}
	out := []string{}
	for name := range names {
		out = append(out, name)
	}
	sort.Strings(out)
	return out
}
func (d *Deployment) unitFiles() (recoveryObject, error) {
	out := recoveryObject{}
	for _, name := range deploymentUnitFiles() {
		path := filepath.Join(d.systemd, name)
		if !recoveryExists(path) {
			out[name] = nil
			continue
		}
		raw, err := deploymentRead(path, 256*1024)
		if err != nil {
			return nil, err
		}
		info, err := os.Lstat(path)
		if err != nil {
			return nil, err
		}
		out[name] = recoveryObject{"content_base64": base64.StdEncoding.EncodeToString(raw), "sha256": recoveryHash(raw), "mode": int(info.Mode().Perm())}
	}
	return out, nil
}
func (d *Deployment) rememberInstalledUnits() error {
	pending, err := d.pending()
	if err != nil || pending == nil {
		return err
	}
	if owned := recoveryMap(pending["installed_units"]); len(owned) > 0 {
		return d.validateUnitOwnership(pending, owned)
	}
	units, err := d.unitFiles()
	if err != nil {
		return err
	}
	if !recoveryEqual(units, pending["unit_files"]) {
		return unsafeDeployment("paper_unit_mutation_not_staged")
	}
	pending["installed_units"] = units
	return d.savePending(pending)
}
func (d *Deployment) restoreUnitFiles(ctx context.Context, before recoveryObject, owned recoveryObject) error {
	if err := d.validateUnitOwnership(before, owned); err != nil {
		return err
	}
	saved := recoveryMap(before["unit_files"])
	if len(saved) == 0 {
		return nil
	}
	if len(saved) != len(deploymentUnitFiles()) {
		return unsafeDeployment("paper_unit_snapshot_invalid")
	}
	current, err := d.unitFiles()
	if err != nil {
		return err
	}
	for _, name := range deploymentUnitFiles() {
		old, known := saved[name]
		if !known {
			return unsafeDeployment("paper_unit_snapshot_invalid")
		}
		if recoveryEqual(current[name], old) {
			continue
		}
		expected, ownedExists := owned[name]
		retired := current[name] == nil && (strings.HasPrefix(name, "aiql-agent-paper-decision-") || name == "aiql-agent-paper-session.timer" || name == "aiql-agent-paper-eod.timer")
		if !retired && (!ownedExists || !recoveryEqual(current[name], expected)) {
			return unsafeDeployment("paper_unit_changed_outside_operation")
		}
	}
	for _, name := range deploymentUnitFiles() {
		old := saved[name]
		path := filepath.Join(d.systemd, name)
		if recoveryEqual(current[name], old) {
			continue
		}
		if old == nil {
			if err = os.Remove(path); err != nil && !errors.Is(err, os.ErrNotExist) {
				return unsafeDeployment("paper_unit_restore_failed")
			}
			continue
		}
		entry := recoveryMap(old)
		raw, err := base64.StdEncoding.Strict().DecodeString(recoveryString(entry, "content_base64"))
		mode, ok := recoveryInt(entry["mode"])
		if err != nil || len(raw) == 0 || len(raw) > 256*1024 || recoveryHash(raw) != entry["sha256"] || !ok || mode < 0 || mode > 0777 {
			return unsafeDeployment("paper_unit_snapshot_invalid")
		}
		// Unit definitions remain owned by the Host control identity. The
		// Runtime sharing callback must never grant the Runtime write access.
		if err = repairWrite(path, raw); err != nil {
			return err
		}
		if err = os.Chmod(path, os.FileMode(mode)); err != nil {
			return unsafeDeployment("paper_unit_restore_failed")
		}
	}
	if _, err = d.call(ctx, []string{"systemctl", "daemon-reload"}, nil, "paper_unit_reload_failed", false); err != nil {
		return err
	}
	return nil
}

func (d *Deployment) validateUnitOwnership(before, owned recoveryObject) error {
	saved := recoveryMap(before["unit_files"])
	if len(saved) == 0 {
		return nil
	}
	if len(saved) != len(deploymentUnitFiles()) {
		return unsafeDeployment("paper_unit_snapshot_invalid")
	}
	current, err := d.unitFiles()
	if err != nil {
		return err
	}
	for _, name := range deploymentUnitFiles() {
		old, known := saved[name]
		if !known {
			return unsafeDeployment("paper_unit_snapshot_invalid")
		}
		if recoveryEqual(old, current[name]) {
			continue
		}
		expected, owns := owned[name]
		if !owns || !recoveryEqual(current[name], expected) {
			return unsafeDeployment("paper_unit_changed_outside_operation")
		}
	}
	return nil
}

func deploymentFixedSchedule(state recoveryObject) (string, error) {
	timers := recoveryMap(state["timers"])
	for _, unit := range retiredRecoveryUnits {
		if strings.HasSuffix(unit, ".timer") && recoveryMap(timers[strings.TrimSuffix(unit, ".timer")])["ActiveState"] == "active" {
			return "", unsafeDeployment("paper_retired_schedule_active")
		}
	}
	active := []string{}
	legacy := []string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-agent-paper-session", "aiql-agent-paper-eod"}
	oldPortfolio := []string{"aiql-agent-paper-decision-premarket", "aiql-agent-paper-decision-intraday", "aiql-portfolio-paper-tick"}
	for _, name := range append(append([]string{}, legacy...), "aiql-portfolio-paper-tick") {
		if recoveryMap(timers[name])["ActiveState"] == "active" {
			active = append(active, name)
		}
	}
	same := func(a, b []string) bool {
		if len(a) != len(b) {
			return false
		}
		for _, v := range a {
			if !recoveryHas(b, v) {
				return false
			}
		}
		return true
	}
	if len(active) == 0 {
		return "paused", nil
	}
	if same(active, legacy) {
		return "legacy", nil
	}
	if same(active, oldPortfolio) {
		return "portfolio_legacy", nil
	}
	if same(active, []string{"aiql-portfolio-paper-tick"}) {
		return "portfolio", nil
	}
	return "", unsafeDeployment("paper_fixed_schedule_partial_or_mixed")
}
