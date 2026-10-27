package dashboard

import (
	"errors"
	"os"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// runtimeRecordedInvalid reports whether the Runtime's record of a definitive
// event-chain failure stands beside the database (<db>.chain-invalid.json,
// opsruntime.ChainInvalidPath), or cannot be checked. While it does, every
// route reports the chain untrusted, whatever this reader's own verification
// finds: a truncated chain verifies clean on its own, and the record is the
// Runtime's only witness of it. Only the Owner removes the record after
// repairing the data.
func runtimeRecordedInvalid(dbPath string) bool {
	_, err := os.Lstat(opsruntime.ChainInvalidPath(dbPath))
	return !errors.Is(err, os.ErrNotExist)
}
