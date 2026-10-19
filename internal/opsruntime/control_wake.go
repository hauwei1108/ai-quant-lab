package opsruntime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

const deferredControlWakeEvent = "paper.control_wake_deferred"

var controlInvocationPattern = regexp.MustCompile(`^[a-f0-9]{32}$`)

// DeferredControlWake proves a specific Go tick stopped at the control gate
// before starting any worker or trading operation. It never authorizes work.
type DeferredControlWake struct {
	Status               string                       `json:"status"`
	Binding              papercontract.RuntimeBinding `json:"binding"`
	GateNonce            string                       `json:"gate_nonce"`
	GateStampNS          int64                        `json:"gate_stamp_ns"`
	InvocationID         string                       `json:"invocation_id"`
	ObservedAt           time.Time                    `json:"observed_at"`
	TransactionAuthority bool                         `json:"transaction_authority"`
	WorkStarted          bool                         `json:"work_started"`
	LiveEffect           string                       `json:"live_effect"`
}

func validControlWake(v DeferredControlWake) bool {
	image := strings.Split(v.Binding.ImageDigest, "@sha256:")
	return v.Status == "deferred_control" && validIdentifier(v.Binding.ReleaseID) && sha256Pattern.MatchString(v.Binding.ContextSHA256) && sha256Pattern.MatchString(v.Binding.ProgramSHA256) && len(image) == 2 && image[0] != "" && sha256Pattern.MatchString(image[1]) && controlInvocationPattern.MatchString(v.GateNonce) && controlInvocationPattern.MatchString(v.InvocationID) && v.GateStampNS > 0 && !v.ObservedAt.IsZero() && v.ObservedAt.UnixNano() >= v.GateStampNS-int64(2*time.Second) && v.ObservedAt.UnixNano() <= v.GateStampNS+int64(10*time.Minute) && !v.TransactionAuthority && !v.WorkStarted && v.LiveEffect == "none"
}

func controlWakeKey(nonce, invocation string) (string, error) {
	if !controlInvocationPattern.MatchString(nonce) || !controlInvocationPattern.MatchString(invocation) {
		return "", ErrConflict
	}
	return deferredControlWakeEvent + ":" + nonce + ":" + invocation, nil
}

func readControlWake(ctx context.Context, reader workerReader, key string) (DeferredControlWake, bool, error) {
	var raw string
	err := reader.QueryRowContext(ctx, "SELECT payload_json FROM runtime_events WHERE event_type=? AND schedule_id=? ORDER BY event_sequence LIMIT 1", deferredControlWakeEvent, key).Scan(&raw)
	if errors.Is(err, sql.ErrNoRows) {
		return DeferredControlWake{}, false, nil
	}
	if err != nil {
		return DeferredControlWake{}, false, err
	}
	var envelope struct {
		Receipt DeferredControlWake `json:"receipt"`
	}
	if json.Unmarshal([]byte(raw), &envelope) != nil || !validControlWake(envelope.Receipt) {
		return DeferredControlWake{}, false, ErrConflict
	}
	return envelope.Receipt, true, nil
}

func (s *Store) RecordDeferredControlWake(ctx context.Context, v DeferredControlWake) error {
	if s == nil || s.db == nil || !validControlWake(v) {
		return ErrConflict
	}
	if err := s.VerifyPortfolioRelease(ctx, v.Binding.ReleaseID); err != nil {
		return err
	}
	key, _ := controlWakeKey(v.GateNonce, v.InvocationID)
	tx, err := s.begin(ctx)
	if err != nil {
		return err
	}
	defer rollback(tx)
	prior, found, err := readControlWake(ctx, tx, key)
	if err != nil {
		return err
	}
	if found {
		if prior.Binding != v.Binding || prior.GateStampNS != v.GateStampNS || !prior.ObservedAt.Equal(v.ObservedAt) {
			return ErrConflict
		}
		return tx.Commit()
	}
	if err = s.recordEvent(ctx, tx, deferredControlWakeEvent, v.Binding.ReleaseID, "", key, map[string]any{"receipt": v}, v.ObservedAt); err != nil {
		return err
	}
	return tx.Commit()
}

func (s *Store) DeferredControlWake(ctx context.Context, nonce, invocation string) (DeferredControlWake, bool, error) {
	key, err := controlWakeKey(nonce, invocation)
	if s == nil || s.db == nil || err != nil {
		return DeferredControlWake{}, false, ErrConflict
	}
	return readControlWake(ctx, s.db, key)
}
