package agentpaper

import "fmt"

// FailedMarketRootSet admits only exact dependencies from the frozen Context.
// A denied refresh stays failed even when an older snapshot exists on disk.
func FailedMarketRootSet(expected, failed []string) (map[string]bool, error) {
	allowed := make(map[string]bool, len(expected))
	for _, root := range expected {
		allowed[root] = true
	}
	result := make(map[string]bool, len(failed))
	for _, root := range failed {
		if !allowed[root] || result[root] {
			return nil, fmt.Errorf("%w: failed market root outside Context or duplicated", ErrInvalidDecision)
		}
		result[root] = true
	}
	return result, nil
}

func CandidateMarketDataAvailable(profile DailyStrategy, failed map[string]bool) bool {
	for _, root := range profile.MarketRoots {
		if failed[root] {
			return false
		}
	}
	return true
}
