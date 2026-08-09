package integratedruntime

import (
	"context"
	"errors"
	"path/filepath"
	"testing"
)

func TestRunRejectsUnreadableManifestAsInputError(t *testing.T) {
	_, err := Run(context.Background(), Request{RepositoryRoot: t.TempDir(), InputPath: filepath.Join(t.TempDir(), "missing.json"), EvidencePath: filepath.Join(t.TempDir(), "evidence.json")})
	if !errors.Is(err, ErrInvalidInput) {
		t.Fatalf("err = %v", err)
	}
}
