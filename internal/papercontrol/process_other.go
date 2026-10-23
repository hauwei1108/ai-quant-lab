//go:build !linux

package papercontrol

import (
	"errors"
	"os"
	"os/exec"
)

func configureProcess(command *exec.Cmd) {}

// openNoFollow refuses a symlink by a prior check only; the Paper host is Linux.
func openNoFollow(path string) (*os.File, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return nil, err
	}
	if info.Mode()&os.ModeSymlink != 0 {
		return nil, errors.New("path is a symlink")
	}
	return os.Open(path)
}

// availableKiB is unknown off Linux; the Paper host is Linux.
func availableKiB(string) (int64, bool) { return 0, false }

// hostOwner is unknown off Linux; the Paper host is Linux.
var hostOwner = func(path string) (uid, gid int, ok bool) { return 0, 0, false }
