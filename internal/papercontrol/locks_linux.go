//go:build linux

package papercontrol

import (
	"context"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"time"

	"golang.org/x/sys/unix"
)

type heldLock struct {
	file       *os.File
	references int
	borrowed   bool
	slot       int
}

// FileLocker is scoped to one short-lived control invocation. Re-entry within
// that invocation retains the same open-file description. Separate invocations
// (including independent safety workers) always use separate FileLockers.
type FileLocker struct {
	mu    sync.Mutex
	held  map[string]*heldLock
	empty *os.File
}

func NewFileLocker() *FileLocker { return &FileLocker{held: map[string]*heldLock{}} }

func inheritedLock(path string) (*os.File, error) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		return nil, nil
	}
	for _, fd := range []int{6, 7, 8, 9} {
		candidate, err := os.Stat(fmt.Sprintf("/proc/self/fd/%d", fd))
		if err != nil || !os.SameFile(info, candidate) {
			continue
		}
		if err = unix.Flock(fd, unix.LOCK_EX|unix.LOCK_NB); err != nil {
			return nil, fail("control_lock_busy")
		}
		duplicate, err := unix.Dup(fd)
		if err != nil {
			return nil, fail("control_lock_unavailable")
		}
		unix.CloseOnExec(duplicate)
		return os.NewFile(uintptr(duplicate), path), nil
	}
	return nil, nil
}

func (l *FileLocker) Owned(path string) bool {
	l.mu.Lock()
	defer l.mu.Unlock()
	if l.held[filepath.Clean(path)] != nil {
		return true
	}
	f, err := inheritedLock(path)
	if err != nil || f == nil {
		return false
	}
	_ = f.Close()
	return true
}

func lockSlot(path string) int {
	switch filepath.Base(path) {
	case "portfolio-runtime.lock":
		return 6
	case "agent-paper-safety.lock":
		return 7
	case "selector-control.lock":
		return 8
	case "control.lock":
		return 9
	default:
		return 10
	}
}

func (l *FileLocker) Lock(ctx context.Context, path string, timeout time.Duration) (Unlock, error) {
	if ctx == nil || !filepath.IsAbs(path) || timeout < 0 || timeout > 25*time.Minute {
		return nil, fail("control_lock_invalid")
	}
	path = filepath.Clean(path)
	l.mu.Lock()
	defer l.mu.Unlock()
	if held := l.held[path]; held != nil {
		held.references++
		return l.release(path), nil
	}
	if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
		return nil, fail("control_lock_unavailable")
	}
	f, err := inheritedLock(path)
	if err != nil {
		return nil, err
	}
	borrowed := f != nil
	if f == nil {
		fd, err := unix.Open(path, unix.O_RDWR|unix.O_CREAT|unix.O_CLOEXEC|unix.O_NOFOLLOW, 0600)
		if err != nil {
			return nil, fail("control_lock_unavailable")
		}
		f = os.NewFile(uintptr(fd), path)
		info, err := f.Stat()
		if err != nil || !info.Mode().IsRegular() {
			f.Close()
			return nil, fail("control_lock_invalid")
		}
		until := time.Now().Add(timeout)
		for {
			err = unix.Flock(fd, unix.LOCK_EX|unix.LOCK_NB)
			if err == nil {
				break
			}
			if err != unix.EAGAIN && err != unix.EWOULDBLOCK {
				f.Close()
				return nil, fail("control_lock_unavailable")
			}
			if timeout == 0 || !time.Now().Before(until) {
				f.Close()
				return nil, fail("control_lock_busy")
			}
			select {
			case <-ctx.Done():
				f.Close()
				return nil, fail("control_lock_cancelled")
			case <-time.After(25 * time.Millisecond):
			}
		}
	}
	slot := lockSlot(path)
	for {
		used := false
		for _, held := range l.held {
			if slot == held.slot {
				used = true
				break
			}
		}
		if !used {
			break
		}
		slot++
	}
	l.held[path] = &heldLock{file: f, references: 1, borrowed: borrowed, slot: slot}
	return l.release(path), nil
}

func (l *FileLocker) release(path string) Unlock {
	var once sync.Once
	return func() (err error) {
		once.Do(func() {
			l.mu.Lock()
			defer l.mu.Unlock()
			held := l.held[path]
			if held == nil {
				return
			}
			held.references--
			if held.references > 0 {
				return
			}
			delete(l.held, path)
			if !held.borrowed {
				_ = unix.Flock(int(held.file.Fd()), unix.LOCK_UN)
			}
			err = held.file.Close()
		})
		return err
	}
}

// Files preserves the existing fixed descriptor convention across registered
// Host adapters; inherited locks are not unlocked by a child invocation.
func (l *FileLocker) Files() []*os.File {
	l.mu.Lock()
	defer l.mu.Unlock()
	max := 0
	for _, held := range l.held {
		if held.slot > max {
			max = held.slot
		}
	}
	if max == 0 {
		return nil
	}
	if l.empty == nil {
		l.empty, _ = os.OpenFile("/dev/null", os.O_RDWR, 0)
	}
	files := make([]*os.File, max-2)
	for i := range files {
		files[i] = l.empty
	}
	for _, held := range l.held {
		files[held.slot-3] = held.file
	}
	return files
}

func (l *FileLocker) Close() error {
	l.mu.Lock()
	defer l.mu.Unlock()
	if len(l.held) != 0 {
		return fail("control_locks_still_held")
	}
	if l.empty != nil {
		return l.empty.Close()
	}
	return nil
}
