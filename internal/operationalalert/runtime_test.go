package operationalalert

import (
	"context"
	"net/http"
	"path/filepath"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

func TestBuildRequiresMigratedAbsoluteRuntimeDatabaseAndTimeout(t *testing.T) {
	ctx := context.Background()
	dbPath := filepath.Join(t.TempDir(), "runtime.sqlite3")
	ops, err := opsruntime.Open(ctx, opsruntime.OpenConfig{Path: dbPath})
	if err != nil {
		t.Fatal(err)
	}
	if err = ops.Close(); err != nil {
		t.Fatal(err)
	}
	config := Config{DBPath: dbPath, HTTPClient: &http.Client{Timeout: time.Second}}
	runtime, err := Build(ctx, config)
	if err != nil {
		t.Fatal(err)
	}
	defer runtime.Close()
	config.DBPath = "relative"
	if _, err = Build(ctx, config); err == nil {
		t.Fatal("relative database path was accepted")
	}
}
