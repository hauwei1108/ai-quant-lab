package runtime

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"sync"

	"github.com/hauwei1108/ai-quant-lab/internal/evidence"
)

// EvidenceDocument 是唯一可發布的離線證據內容。
type EvidenceDocument struct {
	Result RunResult `json:"result"`
}

type EvidenceReference struct {
	Path     string `json:"path"`
	SHA256   string `json:"sha256"`
	Replayed bool   `json:"replayed"`
}

type EvidencePublisher interface {
	offlineEvidencePublisher()
	Publish(context.Context, string, EvidenceDocument) (EvidenceReference, error)
}

// ImmutableEvidencePublisher 以既有 CanonicalJSON 與 PublishImmutable 發布不可變證據。
type ImmutableEvidencePublisher struct{}

func (ImmutableEvidencePublisher) offlineEvidencePublisher() {}

func (ImmutableEvidencePublisher) Publish(ctx context.Context, path string, document EvidenceDocument) (EvidenceReference, error) {
	if err := ctx.Err(); err != nil {
		return EvidenceReference{}, err
	}
	resolvedPath, err := ResolveOfflineEvidencePath(path)
	if err != nil {
		return EvidenceReference{}, err
	}
	content, err := evidence.CanonicalJSON(document.canonicalValue())
	if err != nil {
		return EvidenceReference{}, err
	}
	published, err := evidence.PublishImmutable(resolvedPath, content)
	if err != nil {
		return EvidenceReference{}, err
	}
	return EvidenceReference{Path: published.Path, SHA256: published.SHA256, Replayed: published.Replayed}, nil
}

// MemoryEvidencePublisher 是測試用的不可變 sink，保留與正式 adapter 相同的 replay/conflict 語意。
type MemoryEvidencePublisher struct {
	mu      sync.Mutex
	content map[string][]byte
}

func (*MemoryEvidencePublisher) offlineEvidencePublisher() {}

func NewMemoryEvidencePublisher() *MemoryEvidencePublisher {
	return &MemoryEvidencePublisher{content: make(map[string][]byte)}
}

type failingMemoryEvidencePublisher struct{ cause error }

// NewFailingMemoryEvidencePublisher 提供 sealed、無檔案副作用的測試失敗 seam。
func NewFailingMemoryEvidencePublisher(cause error) EvidencePublisher {
	if cause == nil {
		cause = errors.New("memory evidence sink unavailable")
	}
	return failingMemoryEvidencePublisher{cause: cause}
}

func (failingMemoryEvidencePublisher) offlineEvidencePublisher() {}
func (p failingMemoryEvidencePublisher) Publish(ctx context.Context, _ string, _ EvidenceDocument) (EvidenceReference, error) {
	if err := ctx.Err(); err != nil {
		return EvidenceReference{}, err
	}
	return EvidenceReference{}, p.cause
}

// ResolveOfflineEvidencePath 將 filesystem evidence 限制在 os.TempDir() 的已解析實體路徑下。
func ResolveOfflineEvidencePath(value string) (string, error) {
	if value == "" {
		return "", errors.New("empty evidence output")
	}
	temporary, err := filepath.Abs(os.TempDir())
	if err != nil {
		return "", err
	}
	output, err := filepath.Abs(value)
	if err != nil {
		return "", err
	}
	if err := ensureWithin(temporary, output); err != nil {
		return "", err
	}
	if info, err := os.Lstat(output); err == nil && info.Mode()&os.ModeSymlink != 0 {
		return "", errors.New("symlink evidence output")
	} else if err != nil && !errors.Is(err, os.ErrNotExist) {
		return "", err
	}
	parent := filepath.Dir(output)
	for {
		if _, err := os.Stat(parent); err == nil {
			break
		}
		next := filepath.Dir(parent)
		if next == parent {
			return "", errors.New("missing evidence output parent")
		}
		parent = next
	}
	resolvedParent, err := filepath.EvalSymlinks(parent)
	if err != nil {
		return "", err
	}
	resolvedTemporary, err := filepath.EvalSymlinks(temporary)
	if err != nil {
		return "", err
	}
	if err := ensureWithin(resolvedTemporary, resolvedParent); err != nil {
		return "", err
	}
	return output, nil
}

func ensureWithin(parent, child string) error {
	relative, err := filepath.Rel(parent, child)
	if err != nil || relative == ".." || strings.HasPrefix(relative, ".."+string(filepath.Separator)) || filepath.IsAbs(relative) {
		return errors.New("outside temporary directory")
	}
	return nil
}

func (p *MemoryEvidencePublisher) Publish(ctx context.Context, path string, document EvidenceDocument) (EvidenceReference, error) {
	if err := ctx.Err(); err != nil {
		return EvidenceReference{}, err
	}
	if path == "" {
		return EvidenceReference{}, errors.New("evidence path 不可為空")
	}
	content, err := evidence.CanonicalJSON(document.canonicalValue())
	if err != nil {
		return EvidenceReference{}, err
	}
	p.mu.Lock()
	defer p.mu.Unlock()
	if existing, found := p.content[path]; found {
		if string(existing) != string(content) {
			return EvidenceReference{}, errors.New("immutable evidence conflict")
		}
		return EvidenceReference{Path: path, SHA256: sha256Hex(content), Replayed: true}, nil
	}
	p.content[path] = append([]byte(nil), content...)
	return EvidenceReference{Path: path, SHA256: sha256Hex(content)}, nil
}

func sha256Hex(content []byte) string {
	digest := sha256.Sum256(content)
	return hex.EncodeToString(digest[:])
}

func (document EvidenceDocument) canonicalValue() map[string]any {
	result := document.Result
	events := make([]any, 0, len(result.Cycle.Events))
	for _, event := range result.Cycle.Events {
		events = append(events, map[string]any{"sequence": event.Sequence, "type": event.Type, "reason_code": event.ReasonCode})
	}
	value := map[string]any{
		"runtime_mode": result.RuntimeMode, "operational_effect": result.OperationalEffect,
		"new_risk": result.NewRisk, "risk_access": result.RiskAccess, "broker_access": result.BrokerAccess, "canary_eligible": result.CanaryEligible,
		"cycle": map[string]any{"cycle_id": result.Cycle.CycleID, "session": result.Cycle.Session, "state": result.Cycle.State, "events": events},
		"lease": map[string]any{"lease_id": result.Lease.LeaseID, "lease_version": result.Lease.LeaseVersion, "sha256": result.Lease.SHA256},
		"at":    result.At, "outcome": result.Outcome, "target": result.Target, "governance_pending": result.GovernancePending,
	}
	if result.Market != nil {
		value["market"] = map[string]any{"frame_id": result.Market.FrameID, "session": result.Market.Session}
	}
	if result.Signals != nil {
		signals := make([]any, 0, len(result.Signals))
		for _, signal := range result.Signals {
			signals = append(signals, map[string]any{"strategy_id": signal.StrategyID, "strategy_version": signal.StrategyVersion, "direction": signal.Direction})
		}
		value["signals"] = signals
	}
	if result.AggregateWeight != nil {
		value["aggregate_weight"] = *result.AggregateWeight
	}
	if result.Risk != nil {
		risk := map[string]any{"allowed": result.Risk.Allowed, "reason_code": result.Risk.ReasonCode}
		if len(result.Risk.Evidence) > 0 {
			evidenceItems := make([]any, 0, len(result.Risk.Evidence))
			for _, item := range result.Risk.Evidence {
				evidenceItems = append(evidenceItems, map[string]any{"type": item.Type, "path": item.Path, "sha256": item.SHA256})
			}
			risk["evidence"] = evidenceItems
		}
		value["risk"] = risk
	}
	if result.Receipt != nil {
		value["receipt"] = map[string]any{"order_id": result.Receipt.OrderID, "target": result.Receipt.Target, "filled_contracts": result.Receipt.FilledContracts, "reason_code": result.Receipt.ReasonCode}
	}
	if result.Reconciliation != nil {
		value["reconciliation"] = map[string]any{"actual_position": result.Reconciliation.ActualPosition, "reconciled": result.Reconciliation.Reconciled, "reason_code": result.Reconciliation.ReasonCode}
	}
	return map[string]any{"result": value}
}
