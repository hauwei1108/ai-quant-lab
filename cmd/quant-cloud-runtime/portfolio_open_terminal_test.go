package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"path/filepath"
	"testing"
)

func TestPortfolioOpenPrintsTerminalOnlyBeforeSubmission(t *testing.T) {
	root := t.TempDir()
	var stdout, stderr bytes.Buffer
	code := run([]string{"paper-portfolio", "open-daily", "--environment", "paper", "--repository-root", root, "--db", filepath.Join(root, "runtime.sqlite3"), "--task-context", filepath.Join(root, "missing-program.json"), "--selection-context", filepath.Join(root, "missing-context.json"), "--trading-date", "2026-10-19"}, &stdout, &stderr)
	if code == 0 {
		t.Fatal("missing program opened")
	}
	var terminal map[string]any
	line := bytes.TrimSpace(stdout.Bytes())
	if i := bytes.LastIndexByte(line, '\n'); i >= 0 {
		line = line[i+1:]
	}
	if json.Unmarshal(line, &terminal) != nil || terminal["status"] != "rejected" || terminal["order_submission_attempted"] != false || terminal["code"] != "program_unavailable" || terminal["live_effect"] != "none" {
		t.Fatalf("stdout=%q", stdout.String())
	}

	var other bytes.Buffer
	writeNotSubmittedTerminal(&other, errors.New("broker order call failed"))
	if other.Len() != 0 {
		t.Fatal("an unproven failure claimed no submission")
	}
}
