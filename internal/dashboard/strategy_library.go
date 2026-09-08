package dashboard

import (
	"encoding/json"
	"io/fs"
	"os"
	"strings"

	"gopkg.in/yaml.v3"
)

// Library metadata explains an already versioned strategy. It grants no
// eligibility and does not read research exports, credentials, or accounts.
func (r *Reader) strategyLibrary() []StrategyProfile {
	result := []StrategyProfile{}
	if r.repositoryRoot == "" {
		return result
	}
	root, err := os.OpenRoot(r.repositoryRoot)
	if err != nil {
		return result
	}
	defer root.Close()
	paths, err := fs.Glob(root.FS(), "strategies/library/*/*.yaml")
	if err != nil {
		return result
	}
	for _, path := range paths {
		raw, err := fs.ReadFile(root.FS(), path)
		if err != nil || len(raw) > 256*1024 {
			continue
		}
		var document struct {
			Candidate struct {
				ID         string `yaml:"strategy_id"`
				Version    string `yaml:"version"`
				Stage      string `yaml:"stage"`
				Hypothesis string `yaml:"hypothesis"`
				Market     struct {
					Product string `yaml:"product"`
					Session string `yaml:"session"`
				} `yaml:"market"`
				Rules struct {
					Signal string `yaml:"signal"`
					Entry  string `yaml:"entry"`
					Exit   string `yaml:"exit"`
				} `yaml:"rules"`
				Cost struct {
					RoundTrip *float64 `yaml:"round_trip_points"`
				} `yaml:"cost_assumption"`
				Governance struct {
					Disclosure string `yaml:"data_reuse_disclosure"`
				} `yaml:"trial_governance"`
			} `yaml:"candidate"`
		}
		if yaml.Unmarshal(raw, &document) != nil {
			continue
		}
		candidate := document.Candidate
		parts := strings.Split(path, "/")
		if candidate.ID != parts[2] || candidate.Version != strings.TrimSuffix(parts[3], ".yaml") {
			continue
		}
		stage := "unknown"
		var state struct {
			ID      string `json:"strategy_id"`
			Version string `json:"version"`
			Stage   string `json:"stage"`
		}
		if raw, err := fs.ReadFile(root.FS(), "strategies/state/"+candidate.ID+"/"+candidate.Version+".json"); err == nil && len(raw) <= 256*1024 && json.Unmarshal(raw, &state) == nil && state.ID == candidate.ID && state.Version == candidate.Version {
			stage = state.Stage
		}
		result = append(result, StrategyProfile{ID: candidate.ID, Version: candidate.Version, Stage: stage, Hypothesis: candidate.Hypothesis, Product: candidate.Market.Product, Session: candidate.Market.Session, Signal: candidate.Rules.Signal, Entry: candidate.Rules.Entry, Exit: candidate.Rules.Exit, RoundTripCostPoints: candidate.Cost.RoundTrip, EvidenceNote: candidate.Governance.Disclosure})
	}
	return result
}
