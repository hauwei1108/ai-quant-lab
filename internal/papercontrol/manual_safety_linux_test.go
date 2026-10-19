//go:build linux

package papercontrol

import (
	"context"
	"io"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
)

func TestManualSafeCloseRetiresDirectoryAliasButPreservesChangedAlias(t *testing.T) {
	for _, scenario := range []string{"same_directory_alias", "different_hardlink_entry", "alias_changed"} {
		t.Run(scenario, func(t *testing.T) {
			p := newManualSafetyFixture(t)
			mirror := p.c.cfg.Configuration["runtime_state_dir"]
			mirrorFile := filepath.Join(mirror, "agent-paper-runtime-context.json")
			if err := os.Remove(mirrorFile); err != nil {
				t.Fatal(err)
			}
			if scenario == "different_hardlink_entry" {
				if err := os.Link(p.f.r.contextPath, mirrorFile); err != nil {
					t.Fatal(err)
				}
			} else {
				if err := os.Remove(mirror); err != nil {
					t.Fatal(err)
				}
				if err := os.Symlink(filepath.Dir(p.f.r.contextPath), mirror); err != nil {
					t.Fatal(err)
				}
			}
			if scenario == "alias_changed" {
				foreign := t.TempDir()
				if err := os.WriteFile(filepath.Join(foreign, filepath.Base(mirrorFile)), []byte(`{"foreign":true}`), 0600); err != nil {
					t.Fatal(err)
				}
				p.afterClose = func() {
					if err := os.Remove(mirror); err != nil {
						t.Fatal(err)
					}
					if err := os.Symlink(foreign, mirror); err != nil {
						t.Fatal(err)
					}
				}
			}
			out, err := p.c.ManualSafeClose(context.Background())
			if scenario == "alias_changed" {
				if err == nil || out.ContextsRetired || !p.contextExists() || !recoveryExists(p.c.recovery.gate) {
					t.Fatal("retargeted alias was retired", out, err)
				}
				if raw, e := os.ReadFile(mirrorFile); e != nil || string(raw) != `{"foreign":true}` {
					t.Fatal("foreign Context was changed", e)
				}
			} else if err != nil || !out.ContextsRetired || p.contextExists() || recoveryExists(p.c.recovery.gate) {
				t.Fatal("same Context directory entries were not retired", out, err)
			}
		})
	}
}

func TestManualSafeCloseUsesRealProducerAndRetirementLocks(t *testing.T) {
	for _, busy := range []bool{false, true} {
		name := "idle"
		if busy {
			name = "producer_in_flight"
		}
		t.Run(name, func(t *testing.T) {
			p := newManualSafetyFixture(t)
			locks := NewFileLocker()
			t.Cleanup(func() { _ = locks.Close() })
			cfg := p.c.cfg
			cfg.Locks = locks
			var err error
			p.c, err = NewController(cfg)
			if err != nil {
				t.Fatal(err)
			}
			if busy {
				// A separate process is required: inherited lock descriptors in
				// one invocation deliberately share their open-file description.
				if err := os.MkdirAll(cfg.StateDir, 0700); err != nil {
					t.Fatal(err)
				}
				foreign := exec.Command("flock", "-n", "-x", filepath.Join(cfg.StateDir, "portfolio-runtime.lock"), "sh", "-c", "printf ready; cat >/dev/null")
				input, e := foreign.StdinPipe()
				if e != nil {
					t.Fatal(e)
				}
				output, e := foreign.StdoutPipe()
				if e != nil {
					t.Fatal(e)
				}
				if err = foreign.Start(); err != nil {
					t.Fatal(err)
				}
				t.Cleanup(func() { _ = input.Close(); _ = foreign.Wait() })
				ready := make([]byte, 5)
				if _, err = io.ReadFull(output, ready); err != nil || string(ready) != "ready" {
					t.Fatal("foreign producer lock was not acquired", err)
				}
			}
			out, err := p.c.ManualSafeClose(context.Background())
			if busy {
				if err == nil || out.ContextsRetired || !p.contextExists() || !recoveryExists(p.c.recovery.gate) {
					t.Fatal("in-flight producer lost Context or Gate", out, err)
				}
			} else if err != nil || !out.ContextsRetired || p.contextExists() || recoveryExists(p.c.recovery.gate) {
				t.Fatal("verified retirement failed with real locks", out, err)
			}
		})
	}
}
