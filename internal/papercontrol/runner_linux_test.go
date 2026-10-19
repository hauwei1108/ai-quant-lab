//go:build linux

package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

var runnerControlTestLocks = []string{"portfolio-runtime.lock", "agent-paper-safety.lock", "selector-control.lock", "control.lock"}

func runnerControlTestCommand(dir, action string, timeout time.Duration) Command {
	return Command{Name: os.Args[0], Args: []string{"-test.run=^TestPaperControlLinuxProcessHelper$"}, Timeout: timeout, Env: []string{"AIQL_PAPER_CONTROL_TEST_HELPER=" + action, "AIQL_PAPER_CONTROL_TEST_DIR=" + dir}}
}
func runnerControlTestWantFailure(t *testing.T, err error, code string) {
	t.Helper()
	var f *Failure
	if !errors.As(err, &f) || f.Code != code {
		t.Fatalf("want %s, got %v", code, err)
	}
}
func runnerControlTestRun(t *testing.T, runner ExecRunner, cmd Command) CommandResult {
	t.Helper()
	result, err := runner.Run(context.Background(), cmd)
	if err != nil || result.ExitCode != 0 {
		t.Fatalf("child failed: code=%d error=%v (output intentionally suppressed)", result.ExitCode, err)
	}
	return result
}
func runnerControlTestTake(t *testing.T, l *FileLocker, dir string) []Unlock {
	t.Helper()
	var release []Unlock
	for _, name := range runnerControlTestLocks {
		u, e := l.Lock(context.Background(), filepath.Join(dir, name), 0)
		if e != nil {
			t.Fatal(e)
		}
		release = append(release, u)
	}
	return release
}
func runnerControlTestRelease(t *testing.T, l *FileLocker, release []Unlock) {
	t.Helper()
	for i := len(release) - 1; i >= 0; i-- {
		if e := release[i](); e != nil {
			t.Fatal(e)
		}
	}
	if e := l.Close(); e != nil {
		t.Fatal(e)
	}
}
func runnerControlTestProbe(t *testing.T, dir string, busy bool) {
	t.Helper()
	action := "probe-free"
	if busy {
		action = "probe-busy"
	}
	runnerControlTestRun(t, ExecRunner{}, runnerControlTestCommand(dir, action, 5*time.Second))
}

func TestFileLockerLinuxInheritedDescriptors(t *testing.T) {
	dir := t.TempDir()
	l := NewFileLocker()
	release := runnerControlTestTake(t, l, dir)
	defer func() {
		for _, u := range release {
			_ = u()
		}
		_ = l.Close()
	}()
	if len(l.Files()) != 7 {
		t.Fatalf("fd3..9 expected, got %d", len(l.Files()))
	}
	runnerControlTestRun(t, ExecRunner{Files: l.Files}, runnerControlTestCommand(dir, "borrow-and-close", 5*time.Second))
	runnerControlTestProbe(t, dir, true)
	runnerControlTestRelease(t, l, release)
	runnerControlTestProbe(t, dir, false)
	t.Log("fd6/7/8/9 exact inode inherited; child release and Close preserved parent; foreign process refused; parent release unlocked")
}

func TestDiagnosticSinkLinuxDoesNotInheritTradingDescriptors(t *testing.T) {
	dir := t.TempDir()
	locker := NewFileLocker()
	release := runnerControlTestTake(t, locker, dir)
	defer func() {
		for _, unlock := range release {
			_ = unlock()
		}
		_ = locker.Close()
	}()
	var child CommandResult
	var childErr error
	calls := 0
	sink := DiagnosticSink(Config{StateDir: dir, Runner: recoveryTestRunner(func(ctx context.Context, c Command) (CommandResult, error) {
		calls++
		if c.Name != "/usr/bin/python3" || c.ExtraFiles == nil || len(c.ExtraFiles) != 0 {
			t.Fatal("diagnostic command did not explicitly reject inherited descriptors")
		}
		// The real child tries to acquire each lock independently. It must see
		// contention, not borrow the parent's fd6/7/8/9 and succeed.
		probe := runnerControlTestCommand(dir, "probe-busy", c.Timeout)
		c.Name, c.Args, c.Input = probe.Name, probe.Args, nil
		c.Env = append(c.Env, probe.Env...)
		child, childErr = (ExecRunner{Files: locker.Files}).Run(ctx, c)
		return child, childErr
	})})
	sink(Event{Stage: "host.control", Status: "failed", ErrorCode: "broker_timeout", At: time.Now()})
	if calls != 1 || childErr != nil || child.ExitCode != 0 {
		t.Fatalf("diagnostic child inherited or could not check trading locks: calls=%d exit=%d err=%v", calls, child.ExitCode, childErr)
	}
	runnerControlTestProbe(t, dir, true)
	runnerControlTestRelease(t, locker, release)
	runnerControlTestProbe(t, dir, false)
}

func TestFileLockerLinuxReentry(t *testing.T) {
	dir := t.TempDir()
	l := NewFileLocker()
	release := runnerControlTestTake(t, l, dir)
	defer func() {
		for _, u := range release {
			_ = u()
		}
		_ = l.Close()
	}()
	again, e := l.Lock(context.Background(), filepath.Join(dir, runnerControlTestLocks[0]), 0)
	if e != nil {
		t.Fatal(e)
	}
	if e = again(); e != nil {
		t.Fatal(e)
	}
	runnerControlTestProbe(t, dir, true)
	runnerControlTestRelease(t, l, release)
	runnerControlTestProbe(t, dir, false)
}

func TestExecRunnerLinuxTimeoutKillsGroupAndReleasesLocks(t *testing.T) {
	dir := t.TempDir()
	started := time.Now()
	result, e := (ExecRunner{}).Run(context.Background(), runnerControlTestCommand(dir, "spawn-grandchild", 2*time.Second))
	runnerControlTestWantFailure(t, e, "control_command_timeout")
	if result.ExitCode == 0 || time.Since(started) > 5*time.Second {
		t.Fatal("timeout did not bound whole helper group")
	}
	raw, e := os.ReadFile(filepath.Join(dir, "grandchild-ready.json"))
	if e != nil {
		t.Fatal("grandchild never reached locked ready state")
	}
	var process struct{ PID, PGID, Parent int }
	if json.Unmarshal(raw, &process) != nil || process.PID <= 0 || process.Parent <= 0 || process.PGID != process.Parent {
		t.Fatal("grandchild did not share helper process group")
	}
	runnerControlTestProbe(t, dir, false)
	stat, e := os.ReadFile(fmt.Sprintf("/proc/%d/stat", process.PID))
	if e == nil {
		tail := strings.SplitN(string(stat), ") ", 2)
		if len(tail) != 2 || !strings.HasPrefix(tail[1], "Z ") {
			t.Fatal("grandchild remained alive after group timeout")
		}
	} else if !errors.Is(e, os.ErrNotExist) {
		t.Fatal(e)
	}
	t.Log("real child and inherited-lock grandchild killed as one process group; separate process reacquired all four locks")
}

func TestExecRunnerLinuxOrphanedPipeHolderDoesNotBlockRun(t *testing.T) {
	started := time.Now()
	result, e := (ExecRunner{}).Run(context.Background(), Command{Name: "sh", Args: []string{"-c", "sleep 30 & exit 0"}, Timeout: time.Minute})
	if e != nil || result.ExitCode != 0 {
		t.Fatalf("exit=%d err=%v", result.ExitCode, e)
	}
	if elapsed := time.Since(started); elapsed > commandWaitDelay+5*time.Second {
		t.Fatalf("Run waited %s for an orphaned pipe holder", elapsed)
	}
}

func TestExecRunnerLinuxBorrowedTimeoutPreservesParent(t *testing.T) {
	dir := t.TempDir()
	l := NewFileLocker()
	release := runnerControlTestTake(t, l, dir)
	defer func() {
		for _, u := range release {
			_ = u()
		}
		_ = l.Close()
	}()
	_, e := (ExecRunner{Files: l.Files}).Run(context.Background(), runnerControlTestCommand(dir, "borrow-and-wait", time.Second))
	runnerControlTestWantFailure(t, e, "control_command_timeout")
	if _, e = os.Stat(filepath.Join(dir, "borrowed-ready")); e != nil {
		t.Fatal("borrowed child never ready")
	}
	runnerControlTestProbe(t, dir, true)
	runnerControlTestRelease(t, l, release)
	runnerControlTestProbe(t, dir, false)
}

func TestExecRunnerLinuxOutputBoundAndPrivacy(t *testing.T) {
	for _, channel := range []string{"stdout", "stderr"} {
		t.Run(channel, func(t *testing.T) {
			result, e := (ExecRunner{}).Run(context.Background(), runnerControlTestCommand(t.TempDir(), "overflow-"+channel, 5*time.Second))
			runnerControlTestWantFailure(t, e, "control_command_output_limit")
			if len(result.Stdout) != 0 || len(result.Stderr) != 0 || strings.Contains(e.Error(), "PRIVATE_CANARY") {
				t.Fatal("overflow exposed private captured output")
			}
		})
	}
	cmd := runnerControlTestCommand(t.TempDir(), "private-failure", 5*time.Second)
	result, e := (ExecRunner{}).Run(context.Background(), cmd)
	if e != nil || result.ExitCode != 23 || !bytes.Equal(result.Stdout, []byte("private stdout PRIVATE_CANARY\n")) || !bytes.Equal(result.Stderr, []byte("private stderr PRIVATE_CANARY\n")) {
		t.Fatal("stdout/stderr or nonzero terminal separation changed")
	}
	r := &Recovery{cfg: Config{Runner: ExecRunner{}}}
	// command() does not carry test helper Env: use an explicit env executable to keep the real child path.
	args := []string{"env", "AIQL_PAPER_CONTROL_TEST_HELPER=private-failure", "AIQL_PAPER_CONTROL_TEST_DIR=" + t.TempDir(), os.Args[0], "-test.run=^TestPaperControlLinuxProcessHelper$"}
	_, e = r.command(context.Background(), args, "recovery_command_failed", 5*time.Second)
	runnerControlTestWantFailure(t, e, "recovery_command_failed")
	if strings.Contains(e.Error(), "PRIVATE_CANARY") {
		t.Fatal("Recovery exposed provider text")
	}
	var object map[string]any
	e = DecodeLastObject([]byte("PRIVATE_CANARY"), &object)
	runnerControlTestWantFailure(t, e, "control_response_invalid")
	if strings.Contains(e.Error(), "PRIVATE_CANARY") {
		t.Fatal("decoder exposed input")
	}
	t.Log("4 MiB per-stream limit enforced; channels retained internally; Recovery and decode errors redact sentinel")
}

func TestRecoveryResumeLinuxRejectsSameInodeTouchWithRestoredMtime(t *testing.T) {
	w := newRecoveryWakeFixture(t)
	w.afterReceipt = func() {
		before, err := os.Stat(w.f.r.gate)
		if err != nil {
			t.Fatal(err)
		}
		// Linux may reuse the same coarse timestamp within one clock tick.
		time.Sleep(25 * time.Millisecond)
		changed := before.ModTime().Add(time.Second)
		if err = os.Chtimes(w.f.r.gate, changed, changed); err != nil {
			t.Fatal(err)
		}
		if err = os.Chtimes(w.f.r.gate, before.ModTime(), before.ModTime()); err != nil {
			t.Fatal(err)
		}
		after, err := os.Stat(w.f.r.gate)
		if err != nil || !os.SameFile(before, after) || !before.ModTime().Equal(after.ModTime()) {
			t.Fatal("fixture did not preserve inode and mtime")
		}
		if recoveryFileIdentity(before) == recoveryFileIdentity(after) {
			t.Fatal("fixture ctime did not change")
		}
	}
	_, err := w.f.r.Execute(context.Background(), w.f.request("resume", nil))
	recoveryWantCode(t, err, "safety_gate_changed")
	if !recoveryExists(w.f.r.gate) || w.f.active {
		t.Fatal("touched gate removed or timers active")
	}
}

func TestPaperControlLinuxProcessHelper(t *testing.T) {
	action := os.Getenv("AIQL_PAPER_CONTROL_TEST_HELPER")
	if action == "" {
		t.Skip("subprocess helper only")
	}
	dir := os.Getenv("AIQL_PAPER_CONTROL_TEST_DIR")
	switch action {
	case "probe-busy", "probe-free":
		l := NewFileLocker()
		for _, name := range runnerControlTestLocks {
			u, e := l.Lock(context.Background(), filepath.Join(dir, name), 0)
			if action == "probe-busy" {
				if e == nil {
					_ = u()
					t.Fatalf("%s was unlocked", name)
				}
				runnerControlTestWantFailure(t, e, "control_lock_busy")
			} else {
				if e != nil {
					t.Fatal(e)
				}
				_ = u()
			}
		}
		if e := l.Close(); e != nil {
			t.Fatal(e)
		}
	case "borrow-and-close", "borrow-and-wait", "grandchild":
		l := NewFileLocker()
		var release []Unlock
		for i, name := range runnerControlTestLocks {
			path := filepath.Join(dir, name)
			disk, e := os.Stat(path)
			if e != nil {
				t.Fatal(e)
			}
			inherited, e := os.Stat(fmt.Sprintf("/proc/self/fd/%d", i+6))
			if e != nil || !os.SameFile(disk, inherited) {
				t.Fatalf("wrong descriptor %d", i+6)
			}
			if !l.Owned(path) {
				t.Fatal("inherited lock not owned")
			}
			u, e := l.Lock(context.Background(), path, 0)
			if e != nil {
				t.Fatal(e)
			}
			if !l.held[path].borrowed {
				t.Fatal("child opened independent lock")
			}
			release = append(release, u)
		}
		runnerControlTestRelease(t, l, release)
		if action == "borrow-and-close" {
			return
		}
		if action == "borrow-and-wait" {
			if e := os.WriteFile(filepath.Join(dir, "borrowed-ready"), []byte("ready"), 0600); e != nil {
				t.Fatal(e)
			}
		} else {
			pg, e := syscall.Getpgid(0)
			if e != nil {
				t.Fatal(e)
			}
			parent, e := strconv.Atoi(os.Getenv("AIQL_PAPER_CONTROL_TEST_PARENT"))
			if e != nil {
				t.Fatal(e)
			}
			raw, _ := json.Marshal(struct{ PID, PGID, Parent int }{os.Getpid(), pg, parent})
			if e = os.WriteFile(filepath.Join(dir, "grandchild-ready.json"), raw, 0600); e != nil {
				t.Fatal(e)
			}
		}
		for {
			time.Sleep(time.Second)
		}
	case "spawn-grandchild":
		l := NewFileLocker()
		_ = runnerControlTestTake(t, l, dir)
		child := exec.Command(os.Args[0], "-test.run=^TestPaperControlLinuxProcessHelper$")
		child.Env = append(os.Environ(), "AIQL_PAPER_CONTROL_TEST_HELPER=grandchild", "AIQL_PAPER_CONTROL_TEST_PARENT="+strconv.Itoa(os.Getpid()))
		child.ExtraFiles = l.Files()
		child.Stdout, child.Stderr = os.Stdout, os.Stderr
		if e := child.Start(); e != nil {
			t.Fatal(e)
		}
		for {
			time.Sleep(time.Second)
		}
	case "overflow-stdout", "overflow-stderr":
		target := os.Stdout
		if action == "overflow-stderr" {
			target = os.Stderr
		}
		data := append([]byte("PRIVATE_CANARY"), bytes.Repeat([]byte("x"), commandOutputLimit)...)
		if _, e := target.Write(data); e != nil {
			t.Fatal(e)
		}
		os.Exit(0)
	case "private-failure":
		fmt.Fprintln(os.Stdout, "private stdout PRIVATE_CANARY")
		fmt.Fprintln(os.Stderr, "private stderr PRIVATE_CANARY")
		os.Exit(23)
	default:
		t.Fatal("unknown helper action")
	}
}
