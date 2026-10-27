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
		func(p *DailyStrategy) { p.OpeningGapFilter = "none" },
	} {
		changed := profile
		mutate(&changed)
		if ValidateProvisionalDailyAdmission(root, changed) == nil {
			t.Fatal("candidate admission accepted a different frozen contract")
		}
	}
}

func TestScheduledResearchExecutionIsBoundWithoutBorrowingTheBGapFilter(t *testing.T) {
	root := t.TempDir()
	write := func(path string, value any) EvidenceReference {
		raw, err := json.Marshal(value)
		if err != nil {
			t.Fatal(err)
		}
		target := filepath.Join(root, filepath.FromSlash(path))
		if err := os.MkdirAll(filepath.Dir(target), 0750); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(target, raw, 0640); err != nil {
			t.Fatal(err)
		}
		return EvidenceReference{Path: path, SHA256: digest(raw)}
	}
	id, version := "government-test", "0.1.0"
	hypothesis := map[string]any{"hypothesis_id": id, "version": version, "status": "frozen", "engine_id": "tmf-government-bank-support-paper", "market": map[string]any{"product": "TMF", "session": "day"}, "parameters": map[string]any{"source_product": "TX"}, "execution_contract": map[string]any{"product": "TMF", "session": "day", "maximum_contracts": 1, "protective_stop_points": 380, "stress_round_trip_cost_twd": 160, "maximum_planned_loss_twd": 3960, "entry_at": "08:47", "exit_at": "13:43"}}
	hypRef := write("workspace/research/hypothesis.yaml", hypothesis)
	signalRef := write("workspace/research/config.yaml", map[string]any{"engine_id": "tmf-government-bank-support-paper", "status": "frozen", "product": "TMF", "session": "day", "cost_points_per_side": 6})
	contract := map[string]any{"paper_signal_contract_schema_version": 2, "strategy_id": id, "version": version, "status": "frozen", "product": "TMF", "session": "day", "execution_hypothesis_reference": hypRef, "market_evidence_roots": []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF"}, "signal": map[string]any{"opening_gap_filter": "none"}, "risk": map[string]any{"maximum_contracts": 1, "protective_stop_points": 380, "stress_cost_buffer_twd": 160, "maximum_planned_loss_twd": 3960, "absolute_paper_cap_twd": 4000, "simulation": true, "live_effect": "none"}}
	contractRef := write("workspace/research/contract.yaml", contract)
	definition := map[string]any{"candidate": map[string]any{"engine_id": "tmf-government-bank-support-paper", "market": map[string]any{"product": "TMF", "session": "day"}, "research_lineage": map[string]any{"hypothesis_id": id, "hypothesis_fingerprint": hypRef.SHA256}}}
	definitionRef := write("strategies/library/"+id+"/"+version+".yaml", definition)
	evidenceRef := write("workspace/research/evidence.yaml", map[string]any{"environment": "aws_development", "frozen_subject": map[string]any{"version": version, "product": "TMF", "hypothesis": hypRef.Path, "hypothesis_sha256": hypRef.SHA256}, "baseline": map[string]any{"run_id": "test-baseline", "artifact_sha256": testSHA, "ssm_status": "Success", "ssm_response_code": 0}, "stress": map[string]any{"run_id": "test-stress", "artifact_sha256": testSHA, "ssm_status": "Success", "ssm_response_code": 0}})
	assessment := map[string]any{"strategy_id": id, "version": version, "qualification_decision": "eligible_for_provisional_paper_observation", "qualification_authority": false, "frozen_planned_loss_twd": 3960, "data_contract_reference": contractRef, "paper_signal_config_reference": signalRef, "evidence_environment": "aws_development", "data_integrity_passed": true, "complete_round_trips": 0, "aws_development_evidence_reference": evidenceRef}
	admission := map[string]any{"provisional_paper_admission_schema_version": 1, "risk_approved": false, "broker_authorized": false, "live_effect": "none", "assessment": assessment}
	admissionPath := "workspace/validation/provisional-paper/" + id + "-" + version + ".json"
	state := map[string]any{"strategy_id": id, "version": version, "stage": "provisional_paper", "provisional_paper_admission": write(admissionPath, admission)}
	statePath := "strategies/state/" + id + "/" + version + ".json"
	binding := StrategyBinding{ID: id, Version: version, Stage: "provisional_paper", DefinitionSHA256: definitionRef.SHA256, StateSHA256: write(statePath, state).SHA256}
	profile, err := ResolveDailyStrategy(root, binding, PaperObservation{})
	if err != nil || profile.OpeningGapFilter != "none" || profile.MaximumPlannedLossTWD != 3960 || profile.RoundTripCostsTWD != 160 {
		t.Fatal("frozen execution contract was not resolved", profile, err)
	}
	if err := ValidateProvisionalDailyAdmission(root, profile); err != nil {
		t.Fatal("zero historical events were treated as an entry prerequisite", err)
	}
	// Since 2026-10-22 the frozen rerun runs in the Paper host's Development
	// environment: the development kind names its own reference and carries the
	// host Tool's status and exit code. Neither kind may borrow the other's
	// reference or run fields.
	evidenceRaw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(evidenceRef.Path)))
	if err != nil {
		t.Fatal(err)
	}
	original := func() map[string]any {
		var evidence map[string]any
		if err := json.Unmarshal(evidenceRaw, &evidence); err != nil {
			t.Fatal(err)
		}
		return evidence
	}
	local := func(mutate func(run map[string]any)) map[string]any {
		evidence := original()
		evidence["environment"] = "development"
		for _, name := range []string{"baseline", "stress"} {
			run := evidence[name].(map[string]any)
			delete(run, "ssm_status")
			delete(run, "ssm_response_code")
			run["run_status"] = "completed"
			run["exit_code"] = 0
			if mutate != nil {
				mutate(run)
			}
		}
		return evidence
	}
	admit := func(environment string, evidence map[string]any, references ...string) error {
		changed := map[string]any{}
		for key, value := range assessment {
			changed[key] = value
		}
		delete(changed, "aws_development_evidence_reference")
		changed["evidence_environment"] = environment
		reference := write("workspace/research/evidence-rerun.yaml", evidence)
		for _, name := range references {
			changed[name] = reference
		}
		admission["assessment"] = changed
		state["provisional_paper_admission"] = write(admissionPath, admission)
		rebound := binding
		rebound.StateSHA256 = write(statePath, state).SHA256
		resolved, err := ResolveDailyStrategy(root, rebound, PaperObservation{})
		if err != nil {
			return err
		}
		return ValidateProvisionalDailyAdmission(root, resolved)
	}
	if err := admit("development", local(nil), "development_evidence_reference"); err != nil {
		t.Fatal("frozen Development rerun on the Paper host was not admitted", err)
	}
	for name, err := range map[string]error{
		"both references":           admit("development", local(nil), "development_evidence_reference", "aws_development_evidence_reference"),
		"historical reference":      admit("development", local(nil), "aws_development_evidence_reference"),
		"historical evidence":       admit("development", original(), "development_evidence_reference"),
		"kind mismatch":             admit("aws_development", local(nil), "aws_development_evidence_reference"),
		"failed run":                admit("development", local(func(run map[string]any) { run["run_status"] = "failed" }), "development_evidence_reference"),
		"nonzero exit":              admit("development", local(func(run map[string]any) { run["exit_code"] = 1 }), "development_evidence_reference"),
		"missing exit":              admit("development", local(func(run map[string]any) { delete(run, "exit_code") }), "development_evidence_reference"),
		"SSM fields on a local run": admit("development", local(func(run map[string]any) { run["ssm_status"] = "Success"; run["ssm_response_code"] = 0 }), "development_evidence_reference"),
		"local fields on an AWS run": admit("aws_development", func() map[string]any {
			e := original()
			e["baseline"].(map[string]any)["run_status"] = "completed"
			return e
		}(), "aws_development_evidence_reference"),
		"unknown environment": admit("local", local(nil), "development_evidence_reference"),
	} {
		if err == nil {
			t.Fatalf("%s was admitted", name)
		}
	}
	if err := admit("aws_development", original(), "aws_development_evidence_reference"); err != nil {
		t.Fatal("frozen AWS Development evidence recorded before 2026-10-22 stopped passing", err)
	}
	admission["assessment"] = assessment
	delete(assessment, "complete_round_trips")
	state["provisional_paper_admission"] = write(admissionPath, admission)
	binding.StateSHA256 = write(statePath, state).SHA256
	profile, err = ResolveDailyStrategy(root, binding, PaperObservation{})
	if err != nil {
		t.Fatal(err)
	}
	if ValidateProvisionalDailyAdmission(root, profile) == nil {
		t.Fatal("missing count was treated as observed zero")
	}
	// An already-declared filter cannot be discarded by republishing references.
	hypothesis["parameters"].(map[string]any)["maximum_directional_gap_return"] = 0.1
	hypRef = write(hypRef.Path, hypothesis)
	contract["execution_hypothesis_reference"] = hypRef
	definition["candidate"].(map[string]any)["research_lineage"].(map[string]any)["hypothesis_fingerprint"] = hypRef.SHA256
	assessment["data_contract_reference"] = write(contractRef.Path, contract)
	state["provisional_paper_admission"] = write(admissionPath, admission)
	binding.DefinitionSHA256 = write(definitionRef.Path, definition).SHA256
	binding.StateSHA256 = write(statePath, state).SHA256
	if _, err := ResolveDailyStrategy(root, binding, PaperObservation{}); err == nil {
		t.Fatal("declared gap filter was removed")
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
