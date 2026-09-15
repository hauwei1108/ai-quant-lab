package agentpaper

import (
	"encoding/json"
	"os"
	"path/filepath"
	"testing"

	"gopkg.in/yaml.v3"
)

func TestFrozenProvisionalCandidateDoesNotRequireAPreviousPaperFill(t *testing.T) {
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	id, version := "tmf-sector-relative-sideway-reversal-provisional", "0.1.1"
	definition, err := os.ReadFile(filepath.Join(root, "strategies", "library", id, version+".yaml"))
	if err != nil {
		t.Fatal(err)
	}
	state, err := os.ReadFile(filepath.Join(root, "strategies", "state", id, version+".json"))
	if err != nil {
		t.Fatal(err)
	}
	binding := StrategyBinding{ID: id, Version: version, Stage: "provisional_paper", DefinitionSHA256: digest(definition), StateSHA256: digest(state)}
	profile, err := ResolveDailyStrategy(root, binding, PaperObservation{})
	if err != nil {
		t.Fatal(err)
	}
	if err := ValidateProvisionalDailyAdmission(root, profile); err != nil {
		t.Fatalf("frozen AWS-tested candidate must be able to start Paper: %v", err)
	}
	for _, mutate := range []func(*DailyStrategy){
		func(p *DailyStrategy) { p.MaximumPlannedLossTWD = 4000 },
		func(p *DailyStrategy) { p.RoundTripCostsTWD = 80 },
		func(p *DailyStrategy) { p.SignalConfig.SHA256 = testSHA },
		func(p *DailyStrategy) { p.Strategy.Stage = "backtested" },
	} {
		changed := profile
		mutate(&changed)
		if ValidateProvisionalDailyAdmission(root, changed) == nil {
			t.Fatal("candidate admission accepted a different frozen contract")
		}
	}
}

func TestProvisionalResearchCannotKeepItsNameAndChangeItsExposure(t *testing.T) {
	source, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	id, version := "tmf-sector-relative-sideway-reversal-provisional", "0.1.1"
	base := "workspace/research/cycles/research-20260909-sector-paper-exit/"
	definitionPath, statePath := "strategies/library/"+id+"/"+version+".yaml", "strategies/state/"+id+"/"+version+".json"
	admissionPath := "workspace/validation/provisional-paper/" + id + "-" + version + ".json"
	for _, scenario := range []string{"research_product", "research_session", "research_engine", "signal_engine"} {
		t.Run(scenario, func(t *testing.T) {
			root := t.TempDir()
			write := func(name string, raw []byte) EvidenceReference {
				path := filepath.Join(root, filepath.FromSlash(name))
				if err := os.MkdirAll(filepath.Dir(path), 0o750); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(path, raw, 0o640); err != nil {
					t.Fatal(err)
				}
				return EvidenceReference{Path: name, SHA256: digest(raw)}
			}
			for _, name := range []string{definitionPath, statePath, admissionPath, base + "hypothesis-0.1.1.yaml", base + "baseline-0.1.1.yaml", base + "paper-contract-0.1.1.yaml", base + "aws-development-evidence.yaml"} {
				raw, err := os.ReadFile(filepath.Join(source, filepath.FromSlash(name)))
				if err != nil {
					t.Fatal(err)
				}
				write(name, raw)
			}
			read := func(name string) map[string]any {
				raw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(name)))
				if err != nil {
					t.Fatal(err)
				}
				var value map[string]any
				if err := yaml.Unmarshal(raw, &value); err != nil {
					t.Fatal(err)
				}
				return value
			}
			publish := func(name string, value any) EvidenceReference {
				raw, err := json.Marshal(value)
				if err != nil {
					t.Fatal(err)
				}
				return write(name, raw)
			}
			hypothesis, definition, admission, state, evidence := read(base+"hypothesis-0.1.1.yaml"), read(definitionPath), read(admissionPath), read(statePath), read(base+"aws-development-evidence.yaml")
			switch scenario {
			case "research_product":
				hypothesis["market"].(map[string]any)["product"] = "TX"
			case "research_session":
				hypothesis["market"].(map[string]any)["session"] = "night"
			case "research_engine":
				hypothesis["engine_id"] = "different-engine"
			case "signal_engine":
				signal := read(base + "baseline-0.1.1.yaml")
				signal["engine_id"] = "different-engine"
				admission["assessment"].(map[string]any)["paper_signal_config_reference"] = publish(base+"baseline-0.1.1.yaml", signal)
			}
			hypothesisRef := publish(base+"hypothesis-0.1.1.yaml", hypothesis)
			evidence["frozen_subject"].(map[string]any)["hypothesis_sha256"] = hypothesisRef.SHA256
			definition["candidate"].(map[string]any)["research_lineage"].(map[string]any)["hypothesis_fingerprint"] = hypothesisRef.SHA256
			admission["assessment"].(map[string]any)["aws_development_evidence_reference"] = publish(base+"aws-development-evidence.yaml", evidence)
			state["provisional_paper_admission"] = publish(admissionPath, admission)
			binding := StrategyBinding{ID: id, Version: version, Stage: "provisional_paper", DefinitionSHA256: publish(definitionPath, definition).SHA256, StateSHA256: publish(statePath, state).SHA256}
			profile, err := ResolveDailyStrategy(root, binding, PaperObservation{})
			if err != nil {
				t.Fatal(err)
			}
			if ValidateProvisionalDailyAdmission(root, profile) == nil {
				t.Fatal("same-name research for a different exposure or engine was admitted")
			}
		})
	}
}
