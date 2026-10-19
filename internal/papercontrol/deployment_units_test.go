package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"testing"
)

func TestDeploymentUnitMutationMustBeStagedBeforeChangingFiles(t *testing.T) {
	p := newDeploymentFixture(t)
	name := "aiql-portfolio-paper-tick.service"
	old := recoveryMap(p.oldUnits[name])
	mode, _ := recoveryInt(old["mode"])
	changes := map[string]UnitReplacement{name: {Content: []byte("new control\n"), Mode: os.FileMode(mode)}}
	if err := p.d.StageUnitReplacement(changes); err == nil {
		t.Fatal("unlocked staging accepted")
	}
	unlock, err := p.d.lock(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	defer unlock()
	before, err := p.d.snapshot(context.Background(), true)
	if err != nil {
		t.Fatal(err)
	}
	if err = p.d.savePending(before); err != nil {
		t.Fatal(err)
	}
	if err = p.d.StageUnitReplacement(changes); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(p.d.systemd, name)
	if err = repairWrite(path, changes[name].Content); err != nil {
		t.Fatal(err)
	}
	oldRaw, _ := base64.StdEncoding.DecodeString(recoveryString(old, "content_base64"))
	if err = p.d.StageUnitReplacement(map[string]UnitReplacement{name: {Content: oldRaw, Mode: os.FileMode(mode)}}); err != nil {
		t.Fatal(err)
	}
	saved, _ := p.d.pending()
	if err = p.d.validateUnitOwnership(saved, recoveryMap(saved["installed_units"])); err != nil {
		t.Fatal("kill before rollback is unrecoverable", err)
	}
	if err = repairWrite(path, []byte("foreign administrator unit\n")); err != nil {
		t.Fatal(err)
	}
	if err = p.d.rememberInstalledUnits(); err == nil {
		t.Fatal("recaptured foreign bytes as owned")
	}
	if err = p.d.restoreUnitFiles(context.Background(), before, recoveryMap(saved["installed_units"])); err == nil {
		t.Fatal("overwrote foreign unit")
	}
	actual, _ := os.ReadFile(path)
	if string(actual) != "foreign administrator unit\n" {
		t.Fatal("foreign unit modified")
	}
}
func TestDeploymentControlFilesDoNotUseRuntimeOwnershipCallback(t *testing.T) {
	p := newDeploymentFixture(t)
	seen := []string{}
	p.d.cfg.ShareFile = func(path string) error { seen = append(seen, path); return nil }
	if err := p.d.write(p.d.pendingPath, []byte(`{"test":true}`)); err != nil {
		t.Fatal(err)
	}
	if err := p.d.write(p.d.pointer, []byte(`{"test":true}`)); err != nil {
		t.Fatal(err)
	}
	if err := p.d.write(p.d.selector, []byte(`{"test":true}`)); err != nil {
		t.Fatal(err)
	}
	if len(seen) != 0 {
		t.Fatal("runtime owns control state", seen)
	}
}
func TestDeploymentRehearsalReceiptsRejectAuthorityAndProviderFields(t *testing.T) {
	raw := []byte(deploymentValidSelectorEvidence())
	active, err := deploymentActiveEvidence(raw)
	if err != nil || active["cash_path_verified"] != true {
		t.Fatal(active, err)
	}
	regime, err := deploymentRegimeEvidence(raw)
	if err != nil {
		t.Fatal(err)
	}
	if _, exists := regime["private"]; exists {
		t.Fatal("private field")
	}
	value, _ := deploymentTagged(raw, "Active selector rehearsal evidence ")
	value["broker_access"] = true
	if _, err = deploymentActiveEvidence([]byte("Active selector rehearsal evidence " + string(recoveryCanonical(value)))); err == nil {
		t.Fatal("Broker-enabled rehearsal accepted")
	}
	envelope, _ := deploymentTagged(raw, "Regime shadow rehearsal evidence ")
	recoveryMap(envelope["observation"])["spec_id"] = "PRIVATE_SECRET"
	if _, err = deploymentRegimeEvidence([]byte("Regime shadow rehearsal evidence " + string(recoveryCanonical(envelope)))); err == nil {
		t.Fatal("private unregistered spec projected")
	}
	envelope, _ = deploymentTagged(raw, "Regime shadow rehearsal evidence ")
	recoveryMap(envelope["observation"])["reason"] = map[string]any{"private": "SECRET"}
	if _, err = deploymentRegimeEvidence([]byte("Regime shadow rehearsal evidence " + string(recoveryCanonical(envelope)))); err == nil {
		t.Fatal("malformed reason projected")
	}
}
