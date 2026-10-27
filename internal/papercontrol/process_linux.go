//go:build linux

package papercontrol

import (
	"os"
	"os/exec"
	"syscall"

	"golang.org/x/sys/unix"
)

// openNoFollow opens a path for reading without following a final symlink and
// without blocking on a FIFO, so a file the Paper container controls can be
// inspected through its descriptor before it is used.
func openNoFollow(path string) (*os.File, error) {
	fd, err := unix.Open(path, unix.O_RDONLY|unix.O_NOFOLLOW|unix.O_NONBLOCK|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	return os.NewFile(uintptr(fd), path), nil
}

func configureProcess(command *exec.Cmd) {
	command.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	command.Cancel = func() error {
		if command.Process == nil {
			return os.ErrProcessDone
		}
		return syscall.Kill(-command.Process.Pid, syscall.SIGKILL)
	}
}

// availableKiB is the free space below a path for an unprivileged writer, in
// KiB, as df -Pk reports it.
func availableKiB(path string) (int64, bool) {
	var stat unix.Statfs_t
	if err := unix.Statfs(path, &stat); err != nil {
		return 0, false
	}
	return int64(stat.Bavail) * int64(stat.Bsize) / 1024, true
}

// hostOwner reports a path's owner without following a final link.
var hostOwner = func(path string) (uid, gid int, ok bool) {
	info, err := os.Lstat(path)
	if err != nil {
		return 0, 0, false
	}
	stat, ok := info.Sys().(*syscall.Stat_t)
	if !ok {
		return 0, 0, false
	}
	return int(stat.Uid), int(stat.Gid), true
}
