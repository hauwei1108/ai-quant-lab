package dashboard

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
)

// Research summaries remain separate from all Paper/Live performance metrics.
// This reader neither creates the source database nor upgrades any strategy.
func (r *Reader) researchTrials(ctx context.Context) ResearchView {
	return readResearchTrials(ctx, r.mode, r.researchDBPath)
}

// readResearchTrials is shared by the Reader and the Dashboard-side
// RemoteReadAPI, which owns the research mount when the Paper container
// serves the rest.
func readResearchTrials(ctx context.Context, mode Mode, path string) ResearchView {
	result := ResearchView{Status: "unavailable", Trials: []ResearchTrial{}}
	if mode != ModePaper || path == "" {
		return result
	}
	db, err := openReadOnly(ctx, path)
	if err != nil {
		return result
	}
	defer db.Close()
	var total int
	if db.QueryRowContext(ctx, "SELECT COUNT(*) FROM research_trials").Scan(&total) != nil {
		return result
	}
	rows, err := db.QueryContext(ctx, "SELECT payload,sha256 FROM research_trials ORDER BY created_at DESC,run_id DESC LIMIT 200")
	if err != nil {
		return result
	}
	defer rows.Close()
	for rows.Next() {
		var payload, expected string
		if rows.Scan(&payload, &expected) != nil {
			return result
		}
		digest := sha256.Sum256([]byte(payload))
		var item ResearchTrial
		if len(payload) > 256*1024 || hex.EncodeToString(digest[:]) != expected || json.Unmarshal([]byte(payload), &item) != nil || item.AuthorityEffect != "none" || item.RunID == "" || item.StrategyID == "" {
			return ResearchView{Status: "integrity_failed", Trials: []ResearchTrial{}}
		}
		result.Trials = append(result.Trials, item)
	}
	if rows.Err() != nil {
		return ResearchView{Status: "unavailable", Trials: []ResearchTrial{}}
	}
	result.Status, result.TotalRecords = "available", intPtr(total)
	return result
}
