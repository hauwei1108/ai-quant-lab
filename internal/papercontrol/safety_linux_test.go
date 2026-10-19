//go:build linux

package papercontrol

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"sync"
	"testing"
	"time"
)

func TestSafetyGateLinuxRespectsForeignProcesses(t *testing.T) {
	root := t.TempDir()
	state := filepath.Join(root, "host")
	l := NewFileLocker()
	defer l.Close()
	c, e := NewController(Config{Root: root, StateDir: state, Locks: l, Runner: ExecRunner{Files: l.Files}})
	if e != nil {
		t.Fatal(e)
	}
	hold := func() func() {
		t.Helper()
		_ = os.Remove(filepath.Join(state, "grandchild-ready.json"))
		spec := runnerControlTestCommand(state, "spawn-grandchild", 5*time.Second)
		cmd := exec.CommandContext(context.Background(), spec.Name, spec.Args...)
		cmd.Env = append(os.Environ(), spec.Env...)
		configureProcess(cmd)
		if e := cmd.Start(); e != nil {
			t.Fatal(e)
		}
		var once sync.Once
		stop := func() { once.Do(func() { _ = cmd.Cancel(); _ = cmd.Wait(); time.Sleep(25 * time.Millisecond) }) }
		t.Cleanup(stop)
		until := time.Now().Add(3 * time.Second)
		for {
			if _, e := os.Stat(filepath.Join(state, "grandchild-ready.json")); e == nil {
				break
			}
			if time.Now().After(until) {
				stop()
				t.Fatal("foreign locking process not ready")
			}
			time.Sleep(5 * time.Millisecond)
		}
		return stop
	}
	stop := hold()
	started := time.Now()
	stamp, e := c.beginSafetyGate()
	stop()
	if e == nil || stamp != nil || recoveryExists(c.recovery.gate) || time.Since(started) > time.Second {
		t.Fatal("Gate writer bypassed foreign safety mutex")
	}
	stamp, e = c.beginSafetyGate()
	if e != nil || stamp == nil {
		t.Fatal(e)
	}
	stop = hold()
	started = time.Now()
	e = c.finishSafetyGate(context.Background(), stamp)
	stop()
	if e == nil || !recoveryExists(c.recovery.gate) || time.Since(started) > time.Second {
		t.Fatal("Gate cleanup waited for or bypassed in-flight producer")
	}
	if e = c.finishSafetyGate(context.Background(), stamp); e != nil || recoveryExists(c.recovery.gate) {
		t.Fatal("unchanged owned Gate failed safe cleanup", e)
	}
}
