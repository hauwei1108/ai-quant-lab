package main

import (
	"bytes"
	"context"
	"encoding/json"
	"path/filepath"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontrol"
)

func TestConfigureEventsStreamsDeploymentEvents(t *testing.T) {
	var output bytes.Buffer
	cfg := papercontrol.Config{}
	configureEvents(&cfg, &output)
	if cfg.Emit == nil {
		t.Fatal("upgrade-paper events would be dropped")
	}
	cfg.Emit(papercontrol.Event{Stage: "deployment.upgrade", Status: "started"})
	var event map[string]any
	if json.Unmarshal(output.Bytes(), &event) != nil || event["stage"] != "deployment.upgrade" {
		t.Fatal(output.String())
	}
}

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

func TestBootstrapHostNamesTheOwnersConfigurationExplicitly(t *testing.T) {
	for _, args := range [][]string{{"bootstrap-host"}, {"bootstrap-host", "--config"}, {"bootstrap-host", "--config", "x", "extra"}} {
		var output bytes.Buffer
		if code := run(context.Background(), args, &output); code != 1 || !strings.Contains(output.String(), `"error_code":"install_arguments_invalid"`) {
			t.Fatalf("%v: code=%d %s", args, code, output.String())
		}
	}
	var output bytes.Buffer
	if code := run(context.Background(), []string{"bootstrap-host", "--config", filepath.Join(t.TempDir(), "missing.conf")}, &output); code != 1 || !strings.Contains(output.String(), `"error_code":"host_configuration_unavailable"`) {
		t.Fatalf("code=%d %s", code, output.String())
	}
}
