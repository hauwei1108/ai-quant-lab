// Package serviceruntime 擁有 hash-bound Phase 3c Windows Service runtime。
// 它把 PreCanary QA smoke 與 Canary scheduler 切成不可互換 capability。
package serviceruntime

import (
	"context"
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"sync"

	"github.com/hauwei1108/ai-quant-lab/internal/releaseauth"
	"github.com/hauwei1108/ai-quant-lab/internal/runtimedeploy"
	"github.com/hauwei1108/ai-quant-lab/internal/serviceplan"
)

var ErrOperationalQAPending = errors.New("Phase 3c Operational QA 尚未通過")
var ErrQASmokeReceiptSinkUnavailable = errors.New("PreCanary QA smoke receipt sink 未提供")
var ErrQASmokeAlreadyCompleted = errors.New("PreCanary QA smoke 已完成")
var ErrProductionTriggerExecutorUnavailable = errors.New("正式 Paper trigger executor 未提供")

type authorizationKind uint8

const (
	unauthorized authorizationKind = iota
	preCanaryQASmoke
	canarySchedule
)

type smokeState struct {
	mu        sync.Mutex
	completed bool
}

type Candidate struct {
	plans                 []serviceplan.Plan
	jobCount              int
	binding               releaseauth.Binding
	kind                  authorizationKind
	sink                  QASmokeReceiptSink
	scheduler             *FiniteScheduler
	smoke                 *smokeState
	qaAuthorizationSHA256 string
}

func LoadCandidate(configPath string) (*Candidate, error) { return load(configPath) }

func LoadPreCanaryQASmokeCandidate(configPath string, capability releaseauth.PreCanaryQASmokeCapability) (*Candidate, error) {
	candidate, err := load(configPath)
	if err != nil {
		return nil, err
	}
	binding, err := runtimedeploy.InspectBundle(filepath.Dir(filepath.Dir(configPath)))
	if err != nil || !capability.Allows(binding) {
		return nil, ErrOperationalQAPending
	}
	candidate.binding, candidate.kind, candidate.qaAuthorizationSHA256 = binding, preCanaryQASmoke, capability.DocumentSHA256()
	return candidate, nil
}

func LoadCanaryCandidate(configPath string, capability releaseauth.CanaryCapability) (*Candidate, error) {
	candidate, err := load(configPath)
	if err != nil {
		return nil, err
	}
	binding, err := runtimedeploy.InspectBundle(filepath.Dir(filepath.Dir(configPath)))
	if err != nil || !capability.Allows(binding) {
		return nil, ErrOperationalQAPending
	}
	candidate.binding, candidate.kind = binding, canarySchedule
	return candidate, nil
}

func load(configPath string) (*Candidate, error) {
	loaded, err := serviceplan.Load(configPath)
	if err != nil {
		return nil, fmt.Errorf("載入 Windows Service Schedule Plan：%w", err)
	}
	plans, err := loaded.ExpandRange()
	if err != nil {
		return nil, fmt.Errorf("展開 Windows Service Schedule Plan：%w", err)
	}
	if len(plans) == 0 {
		return nil, errors.New("Windows Service Schedule Plan 沒有交易日")
	}
	jobs := 0
	for _, plan := range plans {
		jobs += len(plan.Jobs)
	}
	return &Candidate{plans: plans, jobCount: jobs, smoke: &smokeState{}}, nil
}

func (c *Candidate) PlanCount() int { return len(c.plans) }
func (c *Candidate) JobCount() int  { return c.jobCount }
func (c *Candidate) StartAuthorized() bool {
	return c != nil && (c.kind == preCanaryQASmoke || c.kind == canarySchedule)
}

func (c *Candidate) WithQASmokeReceiptSink(sink QASmokeReceiptSink) *Candidate {
	if c == nil {
		return nil
	}
	clone := *c
	clone.sink = sink
	return &clone
}

// WithFiniteScheduler 只設定 scheduler dependency；是否允許 Run 仍由 Canary
// capability 決定，不能以 executor 或 mode string 越過 authorization。
func (c *Candidate) WithFiniteScheduler(clock Clock, executor TriggerExecutor) (*Candidate, error) {
	if c == nil {
		return nil, errors.New("service candidate is required")
	}
	scheduler, err := NewFiniteScheduler(c.plans, clock, executor)
	if err != nil {
		return nil, err
	}
	clone := *c
	clone.scheduler = scheduler
	return &clone, nil
}

func (c *Candidate) Run(ctx context.Context) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	if c == nil {
		return ErrOperationalQAPending
	}
	switch c.kind {
	case preCanaryQASmoke:
		return c.runQASmoke()
	case canarySchedule:
		if c.scheduler == nil {
			return ErrProductionTriggerExecutorUnavailable
		}
		return c.scheduler.Run(ctx)
	default:
		return ErrOperationalQAPending
	}
}

func (c *Candidate) runQASmoke() error {
	if c.sink == nil {
		return ErrQASmokeReceiptSinkUnavailable
	}
	c.smoke.mu.Lock()
	defer c.smoke.mu.Unlock()
	if c.smoke.completed {
		return ErrQASmokeAlreadyCompleted
	}
	receipt := QASmokeReceipt{SchemaVersion: 1, Kind: "pre_canary_qa_smoke", Binding: c.binding, AuthorizationSHA256: c.qaAuthorizationSHA256, ZeroTransactionOnly: true, ScheduleTriggersStarted: false}
	if err := c.sink.Write(receipt); err != nil {
		return err
	}
	c.smoke.completed = true
	return nil
}

// NewFileQASmokeReceiptSink 只寫入 Service config 旁的零交易 QA receipt；內容含
// authorization 與 bundle binding，可由獨立 QA 重新讀取與雜湊核對。
func NewFileQASmokeReceiptSink(path string) QASmokeReceiptSink {
	return fileQASmokeReceiptSink{path: path}
}

type fileQASmokeReceiptSink struct{ path string }

func (s fileQASmokeReceiptSink) Write(receipt QASmokeReceipt) error {
	content := []byte(fmt.Sprintf(`{"schema_version":%d,"kind":%q,"release_id":%q,"plan_sha256":%q,"bundle_manifest_sha256":%q,"config_sha256":%q,"authorization_sha256":%q,"zero_transaction_only":%t,"schedule_triggers_started":%t}`+"\n", receipt.SchemaVersion, receipt.Kind, receipt.Binding.ReleaseID, receipt.Binding.PlanSHA256, receipt.Binding.BundleManifestSHA256, receipt.Binding.ConfigSHA256, receipt.AuthorizationSHA256, receipt.ZeroTransactionOnly, receipt.ScheduleTriggersStarted))
	return os.WriteFile(s.path, content, 0o600)
}
