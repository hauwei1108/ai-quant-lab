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
	sourceRevision = strings.Repeat("a", 40)
	var output bytes.Buffer
	if code := run(context.Background(), []string{"self-check"}, &output); code != 0 {
		t.Fatalf("code=%d %s", code, output.String())
	}
	var value map[string]any
	if json.Unmarshal(output.Bytes(), &value) != nil || value["source_revision"] != sourceRevision || value["transaction_authority"] != false || value["live_effect"] != "none" {
		t.Fatal(value)
	}
	sourceRevision = "unbuilt"
	output.Reset()
	if run(context.Background(), []string{"self-check"}, &output) == 0 {
		t.Fatal("unbound build accepted")
	}
}
