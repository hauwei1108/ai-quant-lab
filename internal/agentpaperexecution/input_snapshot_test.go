package agentpaperexecution

import (
	"os"
	"path/filepath"
	"testing"
)

// copyInputSnapshotFixture copies one repository file into a disposable
// repository root so a test can bind a Context to exact file digests.
func copyInputSnapshotFixture(t *testing.T, sourceRoot, targetRoot, relative string) {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(sourceRoot, filepath.FromSlash(relative)))
	if err != nil {
		t.Fatal(err)
	}
	target := filepath.Join(targetRoot, filepath.FromSlash(relative))
	if err = os.MkdirAll(filepath.Dir(target), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(target, raw, 0o600); err != nil {
		t.Fatal(err)
	}
}
