//go:build linux

package papercontrol

import (
	"context"
	"net"
	"os"
	"strconv"

	"golang.org/x/sys/unix"
)

// The socket directory is writable from inside the Paper container, so root
// never follows what is there: the socket is opened without following a
// symlink, checked to be a socket, and dialed through its own descriptor.
func dialDashboardReadSocket(ctx context.Context, socket string) (net.Conn, error) {
	descriptor, err := unix.Open(socket, unix.O_PATH|unix.O_NOFOLLOW|unix.O_CLOEXEC, 0)
	if err != nil {
		return nil, err
	}
	defer unix.Close(descriptor)
	var stat unix.Stat_t
	if err := unix.Fstat(descriptor, &stat); err != nil {
		return nil, err
	}
	if stat.Mode&unix.S_IFMT != unix.S_IFSOCK {
		return nil, os.ErrInvalid
	}
	return (&net.Dialer{}).DialContext(ctx, "unix", "/proc/self/fd/"+strconv.Itoa(descriptor))
}
