package main

import (
	"bytes"
	"context"
	"encoding/json"
	"strings"
	"testing"
)

func TestSelfCheckNeedsNoHostConfigurationAndBindsSource(t *testing.T) {
	old := sourceRevision
	t.Cleanup(func() { sourceRevision = old })
	// The revision is the SHA-256 content address of the Go build inputs.
	sourceRevision = strings.Repeat("a", 64)
	var output bytes.Buffer
	if code := run(context.Background(), []string{"self-check"}, &output); code != 0 {
		t.Fatalf("code=%d %s", code, output.String())
	}
	var value map[string]any
	if json.Unmarshal(output.Bytes(), &value) != nil || value["source_revision"] != sourceRevision || value["transaction_authority"] != false || value["live_effect"] != "none" {
		t.Fatal(value)
	}
	// A git commit, an unbuilt binary or a malformed digest is not source-bound.
	for _, invalid := range []string{"unbuilt", strings.Repeat("a", 40), strings.Repeat("A", 64), strings.Repeat("a", 63), strings.Repeat("a", 65), strings.Repeat("a", 63) + "g"} {
		sourceRevision = invalid
		output.Reset()
		if run(context.Background(), []string{"self-check"}, &output) == 0 {
			t.Fatal("unbound build accepted", invalid)
		}
	}
}
