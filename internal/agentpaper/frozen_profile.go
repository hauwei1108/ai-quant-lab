package agentpaper

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"

	"gopkg.in/yaml.v3"
)

func readFrozenReference(root string, ref EvidenceReference) ([]byte, error) {
	if !validEvidenceReference(ref) {
		return nil, ErrSessionInvalid
	}
	raw, err := os.ReadFile(filepath.Join(root, filepath.FromSlash(ref.Path)))
	if err != nil || digest(raw) != ref.SHA256 {
		return nil, ErrSessionInvalid
	}
	return raw, nil
}

// ResolveDailyStrategy derives operational numbers from the strategy's frozen
// source. Roster numbers are verified projections, never editable risk policy.
func ResolveDailyStrategy(root string, binding StrategyBinding, proof PaperObservation) (DailyStrategy, error) {
	if validateStrategyBinding(root, binding) != nil {
		return DailyStrategy{}, ErrSessionInvalid
	}
	raw, err := os.ReadFile(filepath.Join(root, "strategies", "state", binding.ID, binding.Version+".json"))
	if err != nil {
		return DailyStrategy{}, err
	}
	var state struct {
		Admission EvidenceReference `json:"provisional_paper_admission"`
		Execution EvidenceReference `json:"paper_execution_reference"`
	}
	if json.Unmarshal(raw, &state) != nil {
		return DailyStrategy{}, ErrSessionInvalid
	}
	profile := DailyStrategy{Strategy: binding, PaperObservation: proof}
	if binding.Stage == "provisional_paper" {
		if state.Admission.Path != "workspace/validation/provisional-paper/"+binding.ID+"-"+binding.Version+".json" {
			return DailyStrategy{}, ErrSessionInvalid
		}
		body, readErr := readFrozenReference(root, state.Admission)
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		var admission struct {
			Schema           int    `json:"provisional_paper_admission_schema_version"`
			RiskApproved     bool   `json:"risk_approved"`
			BrokerAuthorized bool   `json:"broker_authorized"`
			LiveEffect       string `json:"live_effect"`
			Assessment       struct {
				ID          string            `json:"strategy_id"`
				Version     string            `json:"version"`
				Decision    string            `json:"qualification_decision"`
				Authority   bool              `json:"qualification_authority"`
				MaximumLoss float64           `json:"frozen_planned_loss_twd"`
				Contract    EvidenceReference `json:"data_contract_reference"`
				Signal      EvidenceReference `json:"paper_signal_config_reference"`
			} `json:"assessment"`
		}
		if json.Unmarshal(body, &admission) != nil || admission.Schema != 1 || admission.RiskApproved || admission.BrokerAuthorized || admission.LiveEffect != "none" || admission.Assessment.ID != binding.ID || admission.Assessment.Version != binding.Version || admission.Assessment.Authority || admission.Assessment.Decision != "eligible_for_provisional_paper_observation" {
			return DailyStrategy{}, ErrSessionInvalid
		}
		contractRaw, readErr := readFrozenReference(root, admission.Assessment.Contract)
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		var contract struct {
			Schema     int               `yaml:"paper_signal_contract_schema_version"`
			ID         string            `yaml:"strategy_id"`
			Version    string            `yaml:"version"`
			Status     string            `yaml:"status"`
			Product    string            `yaml:"product"`
			Session    string            `yaml:"session"`
			Roots      []string          `yaml:"market_evidence_roots"`
			Hypothesis EvidenceReference `yaml:"execution_hypothesis_reference"`
			Signal     struct {
				GapFilter string `yaml:"opening_gap_filter"`
			} `yaml:"signal"`
			Risk struct {
				Contracts  int     `yaml:"maximum_contracts"`
				Stop       float64 `yaml:"protective_stop_points"`
				Costs      float64 `yaml:"stress_cost_buffer_twd"`
				Loss       float64 `yaml:"maximum_planned_loss_twd"`
				Cap        float64 `yaml:"absolute_paper_cap_twd"`
				Simulation bool    `yaml:"simulation"`
				Live       string  `yaml:"live_effect"`
			} `yaml:"risk"`
		}
		if yaml.Unmarshal(contractRaw, &contract) != nil || contract.Schema != 1 && contract.Schema != 2 || contract.ID != binding.ID || contract.Version != binding.Version || contract.Status != "frozen" || contract.Product != "TMF" || contract.Session != "day" || contract.Risk.Contracts != 1 || contract.Risk.Cap != 4000 || !contract.Risk.Simulation || contract.Risk.Live != "none" || !finitePositive(contract.Risk.Stop) || contract.Risk.Stop*10+contract.Risk.Costs != contract.Risk.Loss || contract.Risk.Loss != admission.Assessment.MaximumLoss {
			return DailyStrategy{}, ErrSessionInvalid
		}
		signalRaw, readErr := readFrozenReference(root, admission.Assessment.Signal)
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		var signal struct {
			Stop float64 `yaml:"protective_stop_points"`
		}
		if contract.Schema == 1 {
			if contract.Signal.GapFilter != "" || yaml.Unmarshal(signalRaw, &signal) != nil || signal.Stop != contract.Risk.Stop {
				return DailyStrategy{}, ErrSessionInvalid
			}
		} else {
			stop, costs, loss, readErr := resolveScheduledResearchExecution(root, binding, contract.Hypothesis, signalRaw)
			if readErr != nil || contract.Signal.GapFilter != "none" || stop != contract.Risk.Stop || costs != contract.Risk.Costs || loss != contract.Risk.Loss {
				return DailyStrategy{}, ErrSessionInvalid
			}
			profile.OpeningGapFilter = "none"
		}
		profile.SignalConfig, profile.MarketRoots, profile.MaximumPlannedLossTWD, profile.RoundTripCostsTWD = admission.Assessment.Signal, contract.Roots, contract.Risk.Loss, contract.Risk.Costs
	} else if state.Execution.Path != "" {
		body, readErr := readFrozenReference(root, state.Execution)
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		var contract struct {
			Schema  int               `yaml:"paper_execution_contract_schema_version"`
			ID      string            `yaml:"strategy_id"`
			Version string            `yaml:"version"`
			Status  string            `yaml:"status"`
			Product string            `yaml:"product"`
			Session string            `yaml:"session"`
			Signal  EvidenceReference `yaml:"signal_config_reference"`
			Roots   []string          `yaml:"market_evidence_roots"`
			Risk    struct {
				Contracts  int     `yaml:"maximum_contracts"`
				Loss       float64 `yaml:"maximum_planned_loss_twd"`
				Costs      float64 `yaml:"round_trip_costs_twd"`
				Simulation bool    `yaml:"simulation"`
				Live       string  `yaml:"live_effect"`
			} `yaml:"risk"`
		}
		if yaml.Unmarshal(body, &contract) != nil || contract.Schema != 1 || contract.ID != binding.ID || contract.Version != binding.Version || contract.Status != "frozen" || contract.Product != "TMF" || contract.Session != "day" || contract.Risk.Contracts != 1 || !contract.Risk.Simulation || contract.Risk.Live != "none" {
			return DailyStrategy{}, ErrSessionInvalid
		}
		profile.SignalConfig, profile.MarketRoots, profile.MaximumPlannedLossTWD, profile.RoundTripCostsTWD = contract.Signal, contract.Roots, contract.Risk.Loss, contract.Risk.Costs
	} else {
		// Migration reader for the one deployed strategy predating execution
		// references. Its existing frozen operational contract remains the source.
		if binding.ID != "tmf-foreign-options-agreement-only" || binding.Version != "0.1.0" {
			return DailyStrategy{}, fmt.Errorf("strategy has no frozen Paper execution contract")
		}
		body, readErr := os.ReadFile(filepath.Join(root, "workspace", "automation", "contracts", "tmf-foreign-positioning-agent-paper-daily-1.0.0.yaml"))
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		var contract struct {
			Runtime struct {
				Strategy   string  `yaml:"eligible_strategy"`
				Product    string  `yaml:"product"`
				Session    string  `yaml:"session"`
				Contracts  int     `yaml:"maximum_contracts"`
				Loss       float64 `yaml:"maximum_planned_loss_twd"`
				Stop       float64 `yaml:"account_stop_distance_cap_points"`
				Simulation bool    `yaml:"simulation"`
				Live       string  `yaml:"live_effect"`
			} `yaml:"runtime"`
		}
		if yaml.Unmarshal(body, &contract) != nil || contract.Runtime.Strategy != binding.ID+"@"+binding.Version || contract.Runtime.Product != "TMF" || contract.Runtime.Session != "day" || contract.Runtime.Contracts != 1 || !contract.Runtime.Simulation || contract.Runtime.Live != "none" || contract.Runtime.Loss != 4000 || contract.Runtime.Stop != 392 {
			return DailyStrategy{}, ErrSessionInvalid
		}
		signalPath := "workspace/research/cycles/research-20260812-foreign-positioning-global/configs/qualification-cost10-20260815.yaml"
		signalRaw, readErr := os.ReadFile(filepath.Join(root, filepath.FromSlash(signalPath)))
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		profile.SignalConfig = EvidenceReference{Path: signalPath, SHA256: digest(signalRaw)}
		profile.MarketRoots = []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF", "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"}
		profile.MaximumPlannedLossTWD, profile.RoundTripCostsTWD = contract.Runtime.Loss, contract.Runtime.Loss-contract.Runtime.Stop*10
	}
	if !finitePositive(profile.MaximumPlannedLossTWD) || profile.MaximumPlannedLossTWD > 4000 || !finite(profile.RoundTripCostsTWD) || profile.RoundTripCostsTWD < 80 || profile.RoundTripCostsTWD >= profile.MaximumPlannedLossTWD || !validMarketEvidenceRoots(profile.MarketRoots) {
		return DailyStrategy{}, ErrSessionInvalid
	}
	if _, err = readFrozenReference(root, profile.SignalConfig); err != nil {
		return DailyStrategy{}, err
	}
	return profile, nil
}

func validateDailyFrozenProfile(root string, profile DailyStrategy) error {
	expected, err := ResolveDailyStrategy(root, profile.Strategy, profile.PaperObservation)
	if err != nil {
		return err
	}
	if profile.SignalConfig != expected.SignalConfig || profile.MaximumPlannedLossTWD != expected.MaximumPlannedLossTWD || profile.RoundTripCostsTWD != expected.RoundTripCostsTWD || profile.OpeningGapFilter != expected.OpeningGapFilter || !slices.Equal(profile.MarketRoots, expected.MarketRoots) {
		return fmt.Errorf("roster differs from the frozen Paper execution contract")
	}
	return nil
}

// The execution rules come from the same frozen research subject as the
// registered strategy. A roster cannot remove an existing strategy's filter.
func resolveScheduledResearchExecution(root string, binding StrategyBinding, ref EvidenceReference, configRaw []byte) (float64, float64, float64, error) {
	raw, err := readFrozenReference(root, ref)
	if err != nil {
		return 0, 0, 0, err
	}
	var hypothesis struct {
		ID         string         `yaml:"hypothesis_id"`
		Version    string         `yaml:"version"`
		Status     string         `yaml:"status"`
		Engine     string         `yaml:"engine_id"`
		Parameters map[string]any `yaml:"parameters"`
		Execution  struct {
			Product   string  `yaml:"product"`
			Session   string  `yaml:"session"`
			Contracts int     `yaml:"maximum_contracts"`
			Stop      float64 `yaml:"protective_stop_points"`
			Costs     float64 `yaml:"stress_round_trip_cost_twd"`
			Loss      float64 `yaml:"maximum_planned_loss_twd"`
			Entry     string  `yaml:"entry_at"`
			Exit      string  `yaml:"exit_at"`
		} `yaml:"execution_contract"`
	}
	var definition struct {
		Candidate struct {
			Engine  string `yaml:"engine_id"`
			Lineage struct {
				ID  string `yaml:"hypothesis_id"`
				SHA string `yaml:"hypothesis_fingerprint"`
			} `yaml:"research_lineage"`
		} `yaml:"candidate"`
	}
	definitionRaw, err := os.ReadFile(filepath.Join(root, "strategies", "library", binding.ID, binding.Version+".yaml"))
	var config struct {
		Engine  string  `yaml:"engine_id"`
		Status  string  `yaml:"status"`
		Product string  `yaml:"product"`
		Session string  `yaml:"session"`
		Cost    float64 `yaml:"cost_points_per_side"`
	}
	if err != nil || digest(definitionRaw) != binding.DefinitionSHA256 || yaml.Unmarshal(definitionRaw, &definition) != nil || yaml.Unmarshal(raw, &hypothesis) != nil || yaml.Unmarshal(configRaw, &config) != nil {
		return 0, 0, 0, ErrSessionInvalid
	}
	x := hypothesis.Execution
	_, fixedGap := hypothesis.Parameters["maximum_directional_gap_return"]
	_, adaptiveGap := hypothesis.Parameters["maximum_directional_gap_percentile"]
	if hypothesis.ID == "" || hypothesis.Engine == "" || hypothesis.Version != binding.Version || hypothesis.Status != "frozen" || definition.Candidate.Engine != hypothesis.Engine || definition.Candidate.Lineage.ID != hypothesis.ID || definition.Candidate.Lineage.SHA != ref.SHA256 || config.Engine != hypothesis.Engine || config.Status != "frozen" || config.Product != "TMF" || config.Session != "day" || config.Cost != 6 || x.Product != "TMF" || x.Session != "day" || x.Contracts != 1 || x.Entry != "08:47" || x.Exit != "13:43" || fixedGap || adaptiveGap {
		return 0, 0, 0, ErrSessionInvalid
	}
	return x.Stop, x.Costs, x.Loss, nil
}
