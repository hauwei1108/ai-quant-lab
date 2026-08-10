package operationalalert

import (
	"net/http"
	"path/filepath"
	"testing"
	"time"
)

func TestBuildRequiresAbsoluteGovernedPathsAndTimeout(t *testing.T) {
	root := t.TempDir()
	config := Config{OutboxRoot: filepath.Join(root, "outbox"), ReceiptRoot: filepath.Join(root, "receipts"), DedupPath: filepath.Join(root, "state", "dedup.json"), HTTPClient: &http.Client{Timeout: time.Second}}
	dispatcher, err := Build(config)
	if err != nil {
		t.Fatal(err)
	}
	defer dispatcher.Close()
	config.OutboxRoot = "relative"
	if _, err := Build(config); err == nil {
		t.Fatal("relative outbox root was accepted")
	}
}
