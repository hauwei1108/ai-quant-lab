package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"testing"
)

// The production host Broker gateway resolves the /srv/aiql/paper alias, so a
// snapshot artifact is reported at the canonical storage path of the file.
func TestRecoverySnapshotAcceptsTheGatewayCanonicalArtifact(t *testing.T) {
	f := newRecoveryFixture(t)
	root := f.r.cfg.Root
	if err := os.Rename(filepath.Join(root, "paper"), filepath.Join(root, "operational")); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(root, "operational"), filepath.Join(root, "paper")); err != nil {
		t.Skip("symlinks unavailable:", err)
	}
	f.artifactPath = func(path string) string {
		resolved, err := filepath.EvalSymlinks(path)
		if err != nil {
			t.Fatal(err)
		}
		if resolved == path {
			t.Fatal("fixture did not resolve the alias")
		}
		return resolved
	}
	snapshot, err := f.r.snapshot(context.Background())
	if err != nil || snapshot["safe_for_resume"] != true {
		t.Fatal(snapshot, err)
	}
	for _, other := range []string{filepath.Join(root, "elsewhere", "snapshot.json"), ""} {
		f.artifactPath = func(string) string { return other }
		_, err = f.r.snapshot(context.Background())
		recoveryWantCode(t, err, "broker_artifact_mismatch")
	}
}
