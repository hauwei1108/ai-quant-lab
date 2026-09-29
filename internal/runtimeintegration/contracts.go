// Package runtimeintegration 定義 Runtime caller 所有的唯讀整合契約。
package runtimeintegration

import (
	"context"

	"github.com/hauwei1108/ai-quant-lab/internal/runtime"
)

// EvaluationSource 只執行固定 research dry-run 策略評估，不能要求交易權限。
type EvaluationSource interface {
	Evaluate(context.Context, EvaluationRequest) (EvaluationResult, error)
}

// PaperEvaluationSource is the explicit prospective Paper counterpart to
// EvaluationSource.  Keeping it separate prevents a research dry-run source
// from being silently reused by the daily Paper path.
type PaperEvaluationSource interface {
	EvaluatePaper(context.Context, PaperEvaluationRequest) (EvaluationResult, error)
}

// EvaluationRequest 是呼叫端提供的策略身分與唯讀評估範圍。
type EvaluationRequest struct {
	Identity   StrategyIdentity
	Product    string
	Session    string
	AsOf       string
	ConfigPath string
}

type PaperEvaluationRequest struct {
	EvaluationRequest
	MarketRegimePath    string
	SessionEvidencePath string
}

// StrategyIdentity 將凍結策略身分與其 Repository-relative 定義位置一起傳遞。
type StrategyIdentity struct {
	ID             string
	Version        string
	DefinitionPath string
}

// EvaluationResult 保留評估的資料窗口、原始及有效訊號、權限與可驗證證據。
type EvaluationResult struct {
	PortfolioEligible bool
	Identity          StrategyIdentity
	Product           string
	Session           string
	AsOf              string
	Window            EvaluationWindow
	Signal            EvaluatedSignal
	Authority         EvaluationAuthority
	Evidence          []EvidenceReference
}

type EvaluationWindow struct {
	ConfigStartDate           string
	ConfigEndDate             string
	MarketDataCutoff          string
	HistoricalConfigUnchanged bool
}

type EvaluatedSignal struct {
	ID                           string
	ArtifactPath                 string
	ArtifactSHA256               string
	ProtectiveStopDistancePoints float64
	Raw                          string
	Effective                    string
	OpeningGapGuard              *runtime.OpeningGapGuard
	Execution                    *SignalExecutionBinding
}

type SignalExecutionBinding struct {
	ExecutionDate string `json:"execution_date"`
	Contract      string `json:"contract"`
}

// EvaluationAuthority 必須保持 evaluate 結果沒有 Portfolio、Risk 或 Execution 授權。
type EvaluationAuthority struct {
	Purpose             string
	DryRun              bool
	PortfolioDecision   bool
	RiskApproved        bool
	ExecutionAuthorized bool
}

// ResearchDryRunAuthority 是此契約唯一允許的 authority 組合。
func ResearchDryRunAuthority() EvaluationAuthority {
	return EvaluationAuthority{Purpose: "research", DryRun: true}
}

func PaperReadOnlyAuthority() EvaluationAuthority {
	return EvaluationAuthority{Purpose: "paper", DryRun: false}
}

// EvidenceReference 是來源 artifact 的身分與 SHA-256，不依賴任何 adapter package。
type EvidenceReference struct {
	Type   string
	Path   string
	SHA256 string
}
