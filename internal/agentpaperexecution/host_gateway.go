package agentpaperexecution

import (
	"context"
	"os"

	"github.com/hauwei1108/ai-quant-lab/internal/hosttool"
)

// HostToolRunner is the narrow test seam for the Operational Unix-socket
// gateway. Production always uses the exact-digest hosttool client.
type HostToolRunner interface {
	Run(context.Context, string, ...string) (hosttool.Result, error)
}

func newHostToolRunner() (HostToolRunner, error) {
	socket := os.Getenv("AIQL_HOST_TOOL_SOCKET")
	if socket == "" {
		socket = "/run/aiql-broker/broker.sock"
	}
	return hosttool.New(socket)
}
