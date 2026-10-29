//go:build !linux

package papercontrol

import (
	"context"
	"net"
)

func dialDashboardReadSocket(context.Context, string) (net.Conn, error) {
	return nil, fail("host_linux_required")
}
