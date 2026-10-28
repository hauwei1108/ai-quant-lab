package agentpaper

import (
	"encoding/json"
	"testing"
	"time"
)

const optionalGovernmentRoot = "workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"

func TestCandidateOnlyDataFailureKeepsOtherCandidateAvailable(t *testing.T) {
	root, _, image, ctx, profiles := dailyFixture(t)
	for i := range profiles {
		profiles[i].MarketRoots = []string{ActiveDailyRegimeMarketRoot}
	}
	profiles[1].MarketRoots = append(profiles[1].MarketRoots, optionalGovernmentRoot)
	writeInputFile(t, root, ActiveDailyRegimeMarketRoot+"/fixture.json", []byte("{}\n"))
	// A denied refresh can leave old files behind. They must not revive B.
	writeInputFile(t, root, optionalGovernmentRoot+"/stale.json", []byte("{}\n"))
	market, err := FingerprintMarketRoot(root, ActiveDailyRegimeMarketRoot)
	if err != nil {
		t.Fatal(err)
	}
	now := taipeiTime(t, "2026-08-14T08:20:00+08:00")
	snapshot := InputSnapshot{SchemaVersion: 3, TradingDate: "2026-08-14", Phase: PhasePremarket,
		IssuedAt: now, ExpiresAt: now.Add(20 * time.Minute), OperationalReleaseID: ctx.OperationalReleaseID,
		ExactImageDigest: image, TaskContextSHA256: testSHA, SelectorSHA256: testSHA,
		MarketBundleSHA256: testSHA, MarketRoots: []MarketEvidenceRoot{market},
		Candidates: []DailyCandidate{{DailyStrategy: profiles[0], Eligible: true}, {DailyStrategy: profiles[1], Eligible: false, Reason: "market_data_unavailable"}},
		Selection:  DailySelectionSource{Mode: "ai"}, Position: PaperPosition{Verified: true, IdentifiersRedacted: true, AsOf: now},
		NewRiskPermitted: true, Simulation: true, LiveEffect: "none"}
	raw, _ := json.Marshal(snapshot)
	var wire map[string]any
	_ = json.Unmarshal(raw, &wire)
	wire["failed_market_roots"] = []string{optionalGovernmentRoot}
	raw, _ = json.Marshal(wire)
	_ = json.Unmarshal(raw, &snapshot)
	if err = validateInputSnapshot(root, snapshot, now, "", "", []string{ActiveDailyRegimeMarketRoot, optionalGovernmentRoot}, profiles); err != nil {
		t.Fatalf("unrelated candidate data blocked usable TX and candidate A: %v", err)
	}
	expected := []string{ActiveDailyRegimeMarketRoot, optionalGovernmentRoot}
	for name, mutate := range map[string]func(*InputSnapshot){
		"reactivate unavailable":  func(s *InputSnapshot) { s.Candidates[1].Eligible, s.Candidates[1].Reason = true, "" },
		"eligible yet suspended":  func(s *InputSnapshot) { s.Candidates[0].Eligible, s.Candidates[0].Reason = true, "auto_suspended" },
		"suspended data-missing":  func(s *InputSnapshot) { s.Candidates[1].Eligible, s.Candidates[1].Reason = false, "auto_suspended" },
		"unreported missing root": func(s *InputSnapshot) { s.FailedMarketRoots = nil },
		"duplicate failure":       func(s *InputSnapshot) { s.FailedMarketRoots = append(s.FailedMarketRoots, optionalGovernmentRoot) },
		"outside Context":         func(s *InputSnapshot) { s.FailedMarketRoots = []string{"workspace/data/market/not-approved"} },
		"overlap": func(s *InputSnapshot) {
			gov, _ := FingerprintMarketRoot(root, optionalGovernmentRoot)
			s.MarketRoots = append(s.MarketRoots, gov)
		},
		"unreported healthy root missing": func(s *InputSnapshot) { s.MarketRoots = nil },
		"manual unavailable candidate permits risk": func(s *InputSnapshot) {
			s.Selection = DailySelectionSource{Mode: "manual", StrategyID: profiles[1].Strategy.ID, StrategyVersion: profiles[1].Strategy.Version}
		},
	} {
		t.Run(name, func(t *testing.T) {
			raw, _ := json.Marshal(snapshot)
			var bad InputSnapshot
			_ = json.Unmarshal(raw, &bad)
			mutate(&bad)
			if validateInputSnapshot(root, bad, now, "", "", expected, profiles) == nil {
				t.Fatal("invalid data partition or eligibility accepted")
			}
		})
	}
	gov, _ := FingerprintMarketRoot(root, optionalGovernmentRoot)
	commonFailed := snapshot
	commonFailed.Candidates = append([]DailyCandidate(nil), snapshot.Candidates...)
	commonFailed.FailedMarketRoots = []string{ActiveDailyRegimeMarketRoot}
	commonFailed.MarketRoots = []MarketEvidenceRoot{gov}
	for i := range commonFailed.Candidates {
		commonFailed.Candidates[i].Eligible = false
		commonFailed.Candidates[i].Reason = "market_data_unavailable"
	}
	commonFailed.NewRiskPermitted = false
	commonFailed.CashOnlyReason = "market_data_unavailable"
	if err := validateInputSnapshot(root, commonFailed, now, "", "", expected, profiles); err != nil {
		t.Fatalf("safe common-data cash rejected: %v", err)
	}
	commonFailed.NewRiskPermitted = true
	commonFailed.CashOnlyReason = ""
	if validateInputSnapshot(root, commonFailed, now, "", "", expected, profiles) == nil {
		t.Fatal("missing TX granted risk")
	}
	allFailed := commonFailed
	allFailed.NewRiskPermitted = false
	allFailed.CashOnlyReason = "market_data_unavailable"
	allFailed.FailedMarketRoots = expected
	allFailed.MarketRoots = nil
	if err := validateInputSnapshot(root, allFailed, now, "", "", expected, profiles); err != nil {
		t.Fatalf("safe empty-roster cash rejected: %v", err)
	}
	writeInputFile(t, root, ActiveDailyRegimeMarketRoot+"/fixture.json", []byte("{\"changed\":true}\n"))
	if validateInputSnapshot(root, snapshot, now, "", "", expected, profiles) == nil {
		t.Fatal("available root drift was ignored")
	}
}
