package agentpaper

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
	"time"
)

// InputSnapshot is the sanitized, immutable bridge from the Paper AWS
// runtime to the decision-only GitHub job. It never contains credentials,
// account identifiers, orders, or the Paper SQLite database.
type InputSnapshot struct {
	SchemaVersion           int             `json:"agent_paper_input_schema_version"`
	TradingDate             string          `json:"trading_date"`
	Phase                   Phase           `json:"phase"`
	IssuedAt                time.Time       `json:"issued_at"`
	ExpiresAt               time.Time       `json:"expires_at"`
	OperationalReleaseID    string          `json:"operational_release_id"`
	ExactImageDigest        string          `json:"exact_image_digest"`
	TaskContextSHA256       string          `json:"task_context_sha256"`
	Strategy                StrategyBinding `json:"strategy"`
	MarketFiles             []EvidenceFile  `json:"market_files"`
	MarketBundleSHA256      string          `json:"market_bundle_sha256"`
	PremarketDecisionSHA256 string          `json:"premarket_decision_sha256,omitempty"`
	Position                PaperPosition   `json:"paper_position"`
	IntradayQuote           MarketQuote     `json:"intraday_quote,omitempty"`
	NewRiskPermitted        bool            `json:"new_risk_permitted"`
	Simulation              bool            `json:"simulation"`
	LiveEffect              string          `json:"live_effect"`
}

type EvidenceFile struct {
	Path   string `json:"path"`
	SHA256 string `json:"sha256"`
}

type PaperPosition struct {
	Verified              bool      `json:"verified"`
	AsOf                  time.Time `json:"as_of"`
	Contracts             int       `json:"contracts"`
	DailyRealizedPNLTWD   float64   `json:"daily_realized_pnl_twd"`
	DailyUnrealizedPNLTWD float64   `json:"daily_unrealized_pnl_twd"`
	IdentifiersRedacted   bool      `json:"identifiers_redacted"`
}

type MarketQuote struct {
	Verified      bool      `json:"verified"`
	Contract      string    `json:"contract"`
	DeliveryMonth string    `json:"delivery_month"`
	ObservedAt    time.Time `json:"observed_at"`
	Open          float64   `json:"open"`
	High          float64   `json:"high"`
	Low           float64   `json:"low"`
	Last          float64   `json:"last"`
}

type InputBinding struct {
	OperationalReleaseID    string `json:"operational_release_id"`
	TaskContextSHA256       string `json:"task_context_sha256"`
	InputSnapshotSHA256     string `json:"input_snapshot_sha256"`
	PremarketDecisionSHA256 string `json:"premarket_decision_sha256,omitempty"`
}

func LoadInputSnapshot(path string) (InputSnapshot, string, error) {
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > 128*1024 || bytes.HasPrefix(raw, []byte{0xef, 0xbb, 0xbf}) || bytes.IndexByte(raw, 0) >= 0 {
		return InputSnapshot{}, "", ErrInvalidDecision
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var snapshot InputSnapshot
	if err = decoder.Decode(&snapshot); err != nil {
		return InputSnapshot{}, "", ErrInvalidDecision
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return InputSnapshot{}, "", ErrInvalidDecision
	}
	value := sha256.Sum256(raw)
	return snapshot, hex.EncodeToString(value[:]), nil
}

func ValidateInputSnapshot(repositoryRoot string, snapshot InputSnapshot, now time.Time) error {
	return validateInputSnapshot(repositoryRoot, snapshot, now, "tmf-foreign-options-agreement-only", "0.1.0", []string{"workspace/data/market/finmind/TaiwanFuturesDaily/TMF", "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"})
}

func ValidateInputSnapshotForContext(repositoryRoot string, snapshot InputSnapshot, contextValue ExecutionContext, now time.Time) error {
	return validateInputSnapshot(repositoryRoot, snapshot, now, contextValue.StrategyID(), contextValue.StrategyVersion(), contextValue.MarketEvidenceRoots())
}

func validateInputSnapshot(repositoryRoot string, snapshot InputSnapshot, now time.Time, strategyID, strategyVersion string, roots []string) error {
	now = now.In(taipeiLocation())
	issued := snapshot.IssuedAt.In(taipeiLocation())
	expires := snapshot.ExpiresAt.In(taipeiLocation())
	positionAsOf := snapshot.Position.AsOf.In(taipeiLocation())
	if snapshot.SchemaVersion != 1 || snapshot.TradingDate != now.Format(time.DateOnly) || !validDate(snapshot.TradingDate) ||
		!identifierPattern.MatchString(snapshot.OperationalReleaseID) || !imageDigestPattern.MatchString(snapshot.ExactImageDigest) ||
		!hashPattern.MatchString(snapshot.TaskContextSHA256) || !snapshot.Simulation || snapshot.LiveEffect != "none" {
		return fmt.Errorf("%w: input identity", ErrInvalidDecision)
	}
	if issued.After(now) || now.Before(issued) || !now.Before(expires) || !issued.Before(expires) || expires.Sub(issued) > 30*time.Minute {
		return fmt.Errorf("%w: stale input", ErrInvalidDecision)
	}
	if !snapshot.Position.Verified || !snapshot.Position.IdentifiersRedacted || snapshot.Position.Contracts < -1 || snapshot.Position.Contracts > 1 || positionAsOf.After(now) || positionAsOf.Before(issued.Add(-5*time.Minute)) || positionAsOf.After(issued.Add(5*time.Minute)) {
		return fmt.Errorf("%w: Paper position", ErrInvalidDecision)
	}
	if snapshot.Strategy.ID != strategyID || snapshot.Strategy.Version != strategyVersion || snapshot.Strategy.Stage != "experimental_paper" && snapshot.Strategy.Stage != "provisional_paper" {
		return fmt.Errorf("%w: exact strategy", ErrInvalidDecision)
	}
	if err := validateStrategyBinding(repositoryRoot, snapshot.Strategy); err != nil {
		return err
	}
	if len(snapshot.MarketFiles) == 0 || len(snapshot.MarketFiles) > 128 || !hashPattern.MatchString(snapshot.MarketBundleSHA256) {
		return fmt.Errorf("%w: market evidence", ErrInvalidDecision)
	}
	seen := map[string]bool{}
	for _, evidence := range snapshot.MarketFiles {
		clean := filepath.ToSlash(filepath.Clean(evidence.Path))
		allowed := false
		for _, root := range roots {
			if strings.HasPrefix(clean, root+"/") {
				allowed = true
				break
			}
		}
		if clean != evidence.Path || seen[clean] || !hashPattern.MatchString(evidence.SHA256) || !allowed {
			return fmt.Errorf("%w: market evidence path", ErrInvalidDecision)
		}
		content, err := os.ReadFile(filepath.Join(repositoryRoot, filepath.FromSlash(clean)))
		if err != nil || digest(content) != evidence.SHA256 {
			return fmt.Errorf("%w: market evidence drift", ErrInvalidDecision)
		}
		seen[clean] = true
	}
	switch snapshot.Phase {
	case PhasePremarket:
		if snapshot.PremarketDecisionSHA256 != "" || snapshot.Position.Contracts != 0 || !snapshot.NewRiskPermitted || snapshot.IntradayQuote != (MarketQuote{}) {
			return fmt.Errorf("%w: premarket input", ErrInvalidDecision)
		}
	case PhaseIntraday:
		quote := snapshot.IntradayQuote
		quoteAt := quote.ObservedAt.In(taipeiLocation())
		if !hashPattern.MatchString(snapshot.PremarketDecisionSHA256) || snapshot.NewRiskPermitted || !quote.Verified || quote.Contract != "TMFR1" ||
			len(quote.DeliveryMonth) != 6 || quoteAt.After(now) || now.Sub(quoteAt) > 5*time.Minute || !finitePositive(quote.Open) || !finitePositive(quote.High) || !finitePositive(quote.Low) || !finitePositive(quote.Last) {
			return fmt.Errorf("%w: intraday input", ErrInvalidDecision)
		}
	default:
		return fmt.Errorf("%w: input phase", ErrInvalidDecision)
	}
	return nil
}

func ValidateDecisionInput(snapshot InputSnapshot, snapshotSHA string, decision Decision) error {
	if !hashPattern.MatchString(snapshotSHA) || decision.TradingDate != snapshot.TradingDate || decision.Phase != snapshot.Phase ||
		decision.Binding.OperationalReleaseID != snapshot.OperationalReleaseID || decision.Binding.TaskContextSHA256 != snapshot.TaskContextSHA256 ||
		decision.Binding.InputSnapshotSHA256 != snapshotSHA || decision.Binding.PremarketDecisionSHA256 != snapshot.PremarketDecisionSHA256 ||
		decision.IssuedAt.Before(snapshot.IssuedAt) || !decision.IssuedAt.Before(snapshot.ExpiresAt) {
		return fmt.Errorf("%w: input binding", ErrInvalidDecision)
	}
	if decision.Phase == PhaseIntraday && decision.Action != ActionHold && decision.Action != ActionFlatten {
		return fmt.Errorf("%w: intraday action", ErrInvalidDecision)
	}
	if decision.Action == ActionHold {
		expectedPosition := 1
		if decision.Side == SideSell {
			expectedPosition = -1
		}
		if decision.Side != SideBuy && decision.Side != SideSell || snapshot.Position.Contracts != expectedPosition {
			return fmt.Errorf("%w: hold position direction", ErrInvalidDecision)
		}
	}
	if decision.Action == ActionEnter && (!snapshot.NewRiskPermitted || snapshot.Position.Contracts != 0) {
		return fmt.Errorf("%w: entry input", ErrInvalidDecision)
	}
	return nil
}

// ValidateInputRuntime binds a staged AWS snapshot to the exact immutable
// image that is about to consume its decision. GitHub runners intentionally
// do not call this because they do not host the trading Runtime.
func ValidateInputRuntime(snapshot InputSnapshot, runningImageDigest string) error {
	if !imageDigestPattern.MatchString(runningImageDigest) || snapshot.ExactImageDigest != runningImageDigest {
		return fmt.Errorf("%w: input Runtime image", ErrInvalidDecision)
	}
	return nil
}
