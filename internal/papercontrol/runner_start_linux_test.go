package papercontrol

import (
	"context"
	"os"
	"os/exec"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// The background runner hands a secret to a child on stdin: the bytes are
// written before Start returns (the caller clears its copy right after), the
// owned trading lock descriptors stay home, the child's output is discarded, an
// oversized or unbounded command never starts, and a finished context ends the
// whole process group, grandchildren included.
func TestExecRunnerStartHandsTheInputOverBeforeReturningAndKeepsNothingElse(t *testing.T) {
	dir := t.TempDir()
	stdin, fds := filepath.Join(dir, "stdin.txt"), filepath.Join(dir, "fds.txt")
	lock, err := os.OpenFile(filepath.Join(dir, "portfolio-runtime.lock"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		t.Fatal(err)
	}
	defer lock.Close()
	key := []byte("PRIVATE_KEY_VALUE\n")
	// Run would lend the lock descriptors to a child; Start never does.
	runner := ExecRunner{Files: func() []*os.File { return []*os.File{lock} }}
	process, err := runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", `cat >"$1"; exec >"$2"; ls -l /proc/$$/fd; echo discarded >&2`, "sh", stdin, fds}, Input: key, Timeout: 20 * time.Second})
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
	listing, err := os.ReadFile(fds)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(listing), lock.Name()) || strings.Contains(string(listing), "portfolio-runtime.lock") {
		t.Fatalf("child inherited a trading lock descriptor:\n%s", listing)
	}
	// The shell's table holds exactly what a plain child of this process
	// holds (its three standard descriptors plus whatever the test runner
	// itself leaked to every child): the lock descriptors lent to Run never
	// reach a Start child.
	baselineFds := filepath.Join(dir, "baseline-fds.txt")
	if err := exec.Command("sh", "-c", `exec >"$1"; ls -l /proc/$$/fd`, "sh", baselineFds).Run(); err != nil {
		t.Fatal(err)
	}
	baseline, err := os.ReadFile(baselineFds)
	if err != nil {
		t.Fatal(err)
	}
	if got, want := listedDescriptors(string(listing)), listedDescriptors(string(baseline)); got != want {
		t.Fatalf("child descriptors %s, a plain child holds %s:\n%s", got, want, listing)
	}
	if _, err := runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", "cat >/dev/null"}, Input: make([]byte, backgroundInputLimit+1), Timeout: time.Second}); err == nil || PublicError(err, nil).Code != "control_command_invalid" {
		t.Fatalf("oversized input: %v", err)
	}
	if _, err := runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", "true"}, Timeout: 0}); err == nil || PublicError(err, nil).Code != "control_command_invalid" {
		t.Fatalf("unbounded command: %v", err)
	}
	// A finished Wait context kills the process group: the grandchild the
	// shell left behind is gone, not merely orphaned.
	pidFile := filepath.Join(dir, "grandchild.pid")
	process, err = runner.Start(context.Background(), Command{Name: "sh", Args: []string{"-c", `sleep 30 & echo $! >"$1"; wait`, "sh", pidFile}, Timeout: time.Minute})
	if err != nil {
		t.Fatal(err)
	}
	var grandchild int
	for attempt := 0; attempt < 100 && grandchild == 0; attempt++ {
		if raw, err := os.ReadFile(pidFile); err == nil && len(strings.TrimSpace(string(raw))) > 0 {
			grandchild, _ = strconv.Atoi(strings.TrimSpace(string(raw)))
		} else {
			time.Sleep(50 * time.Millisecond)
		}
	}
	if grandchild <= 0 {
		t.Fatal("grandchild never reported its pid")
	}
	waitCtx, cancel := context.WithTimeout(context.Background(), 200*time.Millisecond)
	defer cancel()
	_ = process.Wait(waitCtx)
	alive := true
	for attempt := 0; attempt < 100 && alive; attempt++ {
		// A reaped or killed process answers ESRCH; a zombie still answers, so
		// its state is read as well.
		if err := syscall.Kill(grandchild, 0); err != nil {
			alive = false
			break
		}
		if stat, err := os.ReadFile("/proc/" + strconv.Itoa(grandchild) + "/stat"); err != nil || strings.Contains(strings.SplitN(string(stat), ") ", 2)[1], "Z ") {
			alive = false
			break
		}
		time.Sleep(50 * time.Millisecond)
	}
	if alive {
		t.Fatal("grandchild survived the process group kill")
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

// listedDescriptors returns the sorted descriptor numbers of an `ls -l
// /proc/<pid>/fd` listing.
func listedDescriptors(listing string) string {
	descriptors := []string{}
	for _, line := range strings.Split(listing, "\n") {
		fields := strings.Fields(line)
		for i, field := range fields {
			if field == "->" && i > 0 {
				descriptors = append(descriptors, fields[i-1])
			}
		}
	}
	sort.Strings(descriptors)
	return strings.Join(descriptors, ",")
}
