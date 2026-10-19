package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
)

func (i *Installer) snapshotFiles() (map[string]installFile, error) {
	files := map[string]installFile{}
	for path := range i.allowedTargets() {
		target, _ := i.target(path)
		item, _, err := installReadFile(target)
		if err != nil {
			return nil, err
		}
		files[path] = item
	}
	return files, nil
}
func (i *Installer) matchesSavedFiles(value any) bool {
	raw := recoveryCanonical(value)
	var expected map[string]installFile
	if json.Unmarshal(raw, &expected) != nil || len(expected) != len(i.allowedTargets()) {
		return false
	}
	actual, err := i.snapshotFiles()
	if err != nil {
		return false
	}
	for path, want := range expected {
		got, exists := actual[path]
		if !exists || !installSame(got, want) {
			return false
		}
	}
	return true
}

// A crash can leave only half the Host executable pair installed. Reconstruct
// the three fixed adapter inputs from the already verified durable backup;
// the complete original backup remains until paired recovery is terminal.
func (i *Installer) ensurePairedAdapter(requestSHA string) error {
	intent, err := i.pairedIntent(requestSHA)
	if err != nil {
		return err
	}
	for path, before := range intent.Before {
		target, _ := i.target(path)
		current, _, err := installReadFile(target)
		if err != nil || (!installSame(current, before) && !installSame(current, intent.Desired[path])) {
			return fail("install_foreign_file_change")
		}
	}
	for _, path := range []string{"/usr/local/bin/aiql-agent-paper", "/usr/local/bin/aiql-host", "/etc/aiql/host-control.conf"} {
		item, ok := intent.Desired[path]
		if !ok || !item.Present {
			return fail("install_paired_adapter_missing")
		}
		target, _ := i.target(path)
		current, _, readErr := installReadFile(target)
		if readErr != nil {
			return readErr
		}
		if installSame(current, item) {
			continue
		}
		raw, err := i.stored(intent, item)
		if err != nil {
			return err
		}
		if err = i.writeFile(target, raw, os.FileMode(item.Mode)); err != nil {
			return err
		}
		if err = installRestoreOwnership(target, item); err != nil {
			return err
		}
	}
	return nil
}

func (i *Installer) pairedIntent(requestSHA string) (installIntent, error) {
	var intent installIntent
	owner, ok := i.cfg.Locks.(interface{ Owned(string) bool })
	if !ok || !owner.Owned(filepath.Join(i.state, "control.lock")) || !recoverySHA.MatchString(requestSHA) {
		return intent, fail("install_paired_owner_required")
	}
	raw, err := deploymentRead(i.pending, 256*1024)
	if err != nil || json.Unmarshal(raw, &intent) != nil || intent.Version != 1 || intent.Scope != "bundle" || intent.PairedRequest != requestSHA || !validInstallDirectory(intent.Directory) || len(intent.Before) == 0 || len(intent.Before) != len(intent.Desired) {
		return intent, fail("install_paired_intent_invalid")
	}
	allowed := i.allowedTargets()
	for path := range intent.Before {
		if !allowed[path] {
			return intent, fail("install_recovery_target_invalid")
		}
		if _, ok := intent.Desired[path]; !ok {
			return intent, fail("install_paired_intent_invalid")
		}
	}
	return intent, nil
}
func (i *Installer) finishPaired(requestSHA string) error {
	intent, err := i.pairedIntent(requestSHA)
	if err != nil {
		return err
	}
	if intent.Phase != "committed" {
		return fail("install_paired_not_committed")
	}
	directory, err := installDirectoryState(i.state)
	if err != nil || directory != intent.DesiredDirectory {
		return fail("install_state_permissions_changed")
	}
	for path, want := range intent.Desired {
		target, _ := i.target(path)
		actual, _, err := installReadFile(target)
		if err != nil || !installSame(actual, want) {
			return fail("install_paired_terminal_changed")
		}
	}
	return i.clear(intent)
}
func (i *Installer) rollbackPaired(ctx context.Context, requestSHA string) error {
	intent, err := i.pairedIntent(requestSHA)
	if err != nil {
		return err
	}
	if err = i.requirePaused(ctx); err != nil {
		return err
	}
	return i.rollback(ctx, intent)
}
