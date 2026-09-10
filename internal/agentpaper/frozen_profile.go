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
			Schema  int      `yaml:"paper_signal_contract_schema_version"`
			ID      string   `yaml:"strategy_id"`
			Version string   `yaml:"version"`
			Status  string   `yaml:"status"`
			Product string   `yaml:"product"`
			Session string   `yaml:"session"`
			Roots   []string `yaml:"market_evidence_roots"`
			Risk    struct {
				Contracts  int     `yaml:"maximum_contracts"`
				Stop       float64 `yaml:"protective_stop_points"`
				Costs      float64 `yaml:"stress_cost_buffer_twd"`
				Loss       float64 `yaml:"maximum_planned_loss_twd"`
				Cap        float64 `yaml:"absolute_paper_cap_twd"`
				Simulation bool    `yaml:"simulation"`
				Live       string  `yaml:"live_effect"`
			} `yaml:"risk"`
		}
		if yaml.Unmarshal(contractRaw, &contract) != nil || contract.Schema != 1 || contract.ID != binding.ID || contract.Version != binding.Version || contract.Status != "frozen" || contract.Product != "TMF" || contract.Session != "day" || contract.Risk.Contracts != 1 || contract.Risk.Cap != 4000 || !contract.Risk.Simulation || contract.Risk.Live != "none" || !finitePositive(contract.Risk.Stop) || contract.Risk.Stop*10+contract.Risk.Costs != contract.Risk.Loss || contract.Risk.Loss != admission.Assessment.MaximumLoss {
			return DailyStrategy{}, ErrSessionInvalid
		}
		signalRaw, readErr := readFrozenReference(root, admission.Assessment.Signal)
		if readErr != nil {
			return DailyStrategy{}, readErr
		}
		var signal struct {
			Stop float64 `yaml:"protective_stop_points"`
		}
		if yaml.Unmarshal(signalRaw, &signal) != nil || signal.Stop != contract.Risk.Stop {
			return DailyStrategy{}, ErrSessionInvalid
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
	if profile.SignalConfig != expected.SignalConfig || profile.MaximumPlannedLossTWD != expected.MaximumPlannedLossTWD || profile.RoundTripCostsTWD != expected.RoundTripCostsTWD || !slices.Equal(profile.MarketRoots, expected.MarketRoots) {
		return fmt.Errorf("roster differs from the frozen Paper execution contract")
	}
	return nil
}
