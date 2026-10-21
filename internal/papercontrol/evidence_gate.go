package papercontrol

import (
	"path/filepath"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// evidenceInvalidPath is the host view of the record the Runtime writes beside
// the canonical SQLite when a verification found the event chain or the
// database definitively invalid (deploy_container bind-mounts <paper>/runtime
// at /var/lib/aiql in the container). While the record exists the Runtime keeps
// its HEALTHCHECK failing and refuses to open positions itself; the open guard
// and the Trial guard refuse first, so no Runtime decision or open call is
// spent on an entry that cannot proceed. Close, finalize, poll-risk, Safety and
// every recovery entry never consult it: an evidence failure may block new
// risk, never its reduction.
func (r *Recovery) evidenceInvalidPath() string {
	return opsruntime.ChainInvalidPath(filepath.Join(r.paper, "runtime", "runtime.sqlite3"))
}
