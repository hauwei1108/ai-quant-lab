package main

import (
	"bytes"
	"encoding/json"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/cloudruntime"
)

func TestCheckPrintsFailClosedHealthEnvelope(t *testing.T) {
	var stdout, stderr bytes.Buffer
	code := run([]string{
		"check",
		"--environment", "development",
		"--db", filepath.Join(t.TempDir(), "runtime.sqlite3"),
		"--initialize-if-missing",
	}, &stdout, &stderr)
	if code != 0 {
		t.Fatalf("code=%d stderr=%q", code, stderr.String())
	}
	var health cloudruntime.Health
	if err := json.Unmarshal(stdout.Bytes(), &health); err != nil {
		t.Fatal(err)
	}
	if health.Environment != "development" || health.TransactionAuthority || health.LiveEffect != "none" {
		t.Fatalf("unexpected health: %+v", health)
	}
}

func TestRejectsUnknownCommandAndPartialConfiguration(t *testing.T) {
	for _, arguments := range [][]string{
		{},
		{"unknown", "--environment", "development", "--db", "runtime.sqlite3"},
		{"check", "--environment", "operational"},
	} {
		var stdout, stderr bytes.Buffer
		if code := run(arguments, &stdout, &stderr); code != 2 {
			t.Fatalf("arguments=%v code=%d stderr=%q", arguments, code, stderr.String())
		}
	}
}
