package releaseauthtest

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
)

const planSHA = "1111111111111111111111111111111111111111111111111111111111111111"
const bundleSHA = "2222222222222222222222222222222222222222222222222222222222222222"
const configSHA = "3333333333333333333333333333333333333333333333333333333333333333"

func TestPreCanaryQASmokeAndCanaryCapabilitiesAreNotInterchangeable(t *testing.T) {
	want := releaseauth.Binding{ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: planSHA, BundleManifestSHA256: bundleSHA, ConfigSHA256: configSHA}
	qa, err := releaseauth.LoadPreCanaryQASmoke(writeDecision(t, "pre_canary_qa_smoke", "passed", false, planSHA, bundleSHA, configSHA, false), want)
	if err != nil || !qa.Allows(want) {
		t.Fatalf("pre-canary capability err=%v", err)
	}
	canary, err := releaseauth.LoadCanaryEntry(writeDecision(t, "canary_entry", "passed", true, planSHA, bundleSHA, configSHA, false), want)
	if err != nil || !canary.Allows(want) {
		t.Fatalf("canary capability err=%v", err)
	}
	if _, err = releaseauth.LoadCanaryEntry(writeDecision(t, "pre_canary_qa_smoke", "passed", true, planSHA, bundleSHA, configSHA, false), want); !errors.Is(err, releaseauth.ErrCanaryEntryDenied) {
		t.Fatalf("QA smoke document created canary capability: %v", err)
	}
	if _, err = releaseauth.LoadPreCanaryQASmoke(writeDecision(t, "canary_entry", "passed", true, planSHA, bundleSHA, configSHA, false), want); !errors.Is(err, releaseauth.ErrPreCanaryQASmokeDenied) {
		t.Fatalf("canary document created QA smoke capability: %v", err)
	}
}

func TestAuthorizationReadersRejectNonPassedAuthorityExpansionOrDifferentBinding(t *testing.T) {
	want := releaseauth.Binding{ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: planSHA, BundleManifestSHA256: bundleSHA, ConfigSHA256: configSHA}
	for _, test := range []struct {
		name      string
		result    string
		canary    bool
		plan      string
		bundle    string
		config    string
		expansion bool
	}{
		{name: "failed", result: "failed", plan: planSHA, bundle: bundleSHA, config: configSHA},
		{name: "unknown", result: "unknown", plan: planSHA, bundle: bundleSHA, config: configSHA},
		{name: "authority expansion", result: "passed", canary: true, plan: planSHA, bundle: bundleSHA, config: configSHA, expansion: true},
		{name: "different plan", result: "passed", canary: true, plan: strings.Repeat("4", 64), bundle: bundleSHA, config: configSHA},
		{name: "different bundle", result: "passed", canary: true, plan: planSHA, bundle: strings.Repeat("5", 64), config: configSHA},
		{name: "different config", result: "passed", canary: true, plan: planSHA, bundle: bundleSHA, config: strings.Repeat("6", 64)},
	} {
		t.Run(test.name, func(t *testing.T) {
			_, err := releaseauth.LoadCanaryEntry(writeDecision(t, "canary_entry", test.result, test.canary, test.plan, test.bundle, test.config, test.expansion), want)
			if !errors.Is(err, releaseauth.ErrCanaryEntryDenied) {
				t.Fatalf("error=%v", err)
			}
		})
	}
}

func TestPreCanaryQASmokeRejectsDifferentBundleOrConfig(t *testing.T) {
	want := releaseauth.Binding{ReleaseID: "go-agent-runtime-phase-3c", PlanSHA256: planSHA, BundleManifestSHA256: bundleSHA, ConfigSHA256: configSHA}
	for _, test := range []struct {
		name, bundle, config string
	}{
		{name: "different bundle", bundle: strings.Repeat("5", 64), config: configSHA},
		{name: "different config", bundle: bundleSHA, config: strings.Repeat("6", 64)},
	} {
		t.Run(test.name, func(t *testing.T) {
			_, err := releaseauth.LoadPreCanaryQASmoke(writeDecision(t, "pre_canary_qa_smoke", "passed", false, planSHA, test.bundle, test.config, false), want)
			if !errors.Is(err, releaseauth.ErrPreCanaryQASmokeDenied) {
				t.Fatalf("error=%v", err)
			}
		})
	}
}

func writeDecision(t *testing.T, target, result string, canary bool, plan, bundle, config string, expansion bool) string {
	t.Helper()
	path := filepath.Join(t.TempDir(), "authorization.json")
	releaseState := "frozen"
	if target == "canary_entry" {
		releaseState = "canary"
	}
	content := `{
  "operational_qa_decision_artifact_schema_version": 1,
  "target": "` + target + `",
  "release_id": "go-agent-runtime-phase-3c",
  "result": "` + result + `",
  "can_enter_canary": ` + map[bool]string{true: "true", false: "false"}[canary] + `,
  "offline_release_preflight": "passed",
  "zero_transaction_only": true,
  "release_canary_state": "` + releaseState + `",
  "plan": {"sha256": "` + plan + `"},
  "bundle_manifest_sha256": "` + bundle + `",
  "config_sha256": "` + config + `",
  "capital_effect": "none",
  "execution_authorization": false,
  "investment_decision": false,
  "live_effect": "none",
  "paper_expansion_permitted": ` + map[bool]string{true: "true", false: "false"}[expansion] + `,
  "risk_approval": false,
  "broker_authority_changed": false
}`
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
	return path
}
