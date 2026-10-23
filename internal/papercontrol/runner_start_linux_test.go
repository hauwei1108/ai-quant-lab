package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

// The background runner hands a secret to a child on stdin: the bytes are
// written before Start returns (the caller clears its copy right after), the
// child inherits no other descriptor, its output is discarded, an oversized or
// unbounded command never starts, and a finished context ends the whole
// process group.
func TestExecRunnerStartHandsTheInputOverBeforeReturningAndKeepsNothingElse(t *testing.T) {
	dir := t.TempDir()
	stdin, fds := filepath.Join(dir, "stdin.txt"), filepath.Join(dir, "fds.txt")
	key := []byte("PRIVATE_KEY_VALUE\n")
	runner := ExecRunner{}
	// ls lists the shell's descriptors from outside, so its own directory
	// handle does not appear in the listing.
	process, err := runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", `cat >"$1"; exec >"$2"; ls -1 /proc/$$/fd; echo discarded >&2`, "sh", stdin, fds}, Input: key, Timeout: 20 * time.Second})
	if err != nil {
		t.Fatal(err)
	}
	for i := range key {
		key[i] = 0
	}
	if err := process.Wait(context.Background()); err != nil {
		t.Fatal(err)
	}
	if raw, err := os.ReadFile(stdin); err != nil || string(raw) != "PRIVATE_KEY_VALUE\n" {
		t.Fatalf("stdin %q %v", raw, err)
	}
	raw, err := os.ReadFile(fds)
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range strings.Fields(string(raw)) {
		if name := filepath.Base(entry); name != "0" && name != "1" && name != "2" {
			t.Fatalf("child inherited descriptor %s: %s", name, raw)
		}
	}
	if _, err := runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", "cat >/dev/null"}, Input: make([]byte, backgroundInputLimit+1), Timeout: time.Second}); err == nil || PublicError(err, nil).Code != "control_command_invalid" {
		t.Fatalf("oversized input: %v", err)
	}
	if _, err := runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", "true"}, Timeout: 0}); err == nil || PublicError(err, nil).Code != "control_command_invalid" {
		t.Fatalf("unbounded command: %v", err)
	}
	// A finished context kills the process group, children included.
	process, err = runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", "sleep 30 & sleep 30"}, Timeout: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	waitCtx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	started := time.Now()
	_ = process.Wait(waitCtx)
	if time.Since(started) > 10*time.Second {
		t.Fatal("Wait did not end the process group")
	}
	// A child that exits before reading its input cannot hang Start.
	done := make(chan struct{})
	go func() {
		defer close(done)
		if process, err := runner.Start(context.Background(), Command{Name: "true", Input: []byte("unused\n"), Timeout: 5 * time.Second}); err == nil {
			_ = process.Wait(context.Background())
		}
	}()
	select {
	case <-done:
	case <-time.After(10 * time.Second):
		t.Fatal("Start hung on a child that never read its input")
	}
}
