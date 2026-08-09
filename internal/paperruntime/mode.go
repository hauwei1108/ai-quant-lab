// Package paperruntime 定義尚未放行的全 Go Paper Runtime Candidate 模式契約。
package paperruntime

import (
	"context"
	"errors"
)

// OperationalEffect 表示一次 runtime run 對營運狀態可造成的效果。
type OperationalEffect uint8

const (
	OperationalEffectNone OperationalEffect = iota
)

type modeKind uint8

const (
	modeOfflineRehearsal modeKind = iota + 1
	modePaperCandidate
)

// Mode 是受限的 runtime 模式值；呼叫端只能使用建構子取得合法模式，
// 不能以任意輸入字串把正式路徑切換到其他狀態。
type Mode struct{ kind modeKind }

// OfflineRehearsal 回傳只使用 replay adapter 的既有離線模式。
func OfflineRehearsal() Mode { return Mode{kind: modeOfflineRehearsal} }

// PaperCandidate 回傳 Operational QA 前的全 Go Paper Runtime Candidate 模式。
func PaperCandidate() Mode { return Mode{kind: modePaperCandidate} }

// Name 回傳稽核用途的固定模式名稱。
func (m Mode) Name() string {
	switch m.kind {
	case modeOfflineRehearsal:
		return "offline_rehearsal"
	case modePaperCandidate:
		return "paper_candidate"
	default:
		return "invalid"
	}
}

// OperationalEffect 在 Phase 3a1 對所有合法模式都固定為 none。
func (Mode) OperationalEffect() OperationalEffect { return OperationalEffectNone }

// AllowsNewRisk 在 Operational QA 前一律為 false。
func (Mode) AllowsNewRisk() bool { return false }

// CanaryEligible 在 Operational QA 與 Canary Entry Gate 前一律為 false。
func (Mode) CanaryEligible() bool { return false }

var ErrInvalidMode = errors.New("paper runtime mode 無效")

// RunRequest 是 Paper Runtime Candidate 的最小啟動介面；它刻意不接受模式字串。
type RunRequest struct{ Mode Mode }

// RunResult 是一次模式啟動的不可變安全描述。
type RunResult struct{ mode Mode }

func (r RunResult) Mode() Mode                           { return r.mode }
func (r RunResult) OperationalEffect() OperationalEffect { return r.mode.OperationalEffect() }
func (r RunResult) AllowsNewRisk() bool                  { return r.mode.AllowsNewRisk() }
func (r RunResult) CanaryEligible() bool                 { return r.mode.CanaryEligible() }

// Run 只確認合法模式並回傳固定的 Phase 3a1 權限；它不會產生 Paper 狀態或新風險。
func Run(ctx context.Context, request RunRequest) (RunResult, error) {
	if err := ctx.Err(); err != nil {
		return RunResult{}, err
	}
	if request.Mode.kind != modeOfflineRehearsal && request.Mode.kind != modePaperCandidate {
		return RunResult{}, ErrInvalidMode
	}
	return RunResult{mode: request.Mode}, nil
}
