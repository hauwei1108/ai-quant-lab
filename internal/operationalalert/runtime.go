// Package operationalalert is the composition root for the native Go Gmail
// alert path. It persists queue state and outcomes only in Runtime SQLite.
package operationalalert

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"net/http"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
	"github.com/hauwei1108/ai-quant-lab/internal/alertstore"
	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
	"github.com/hauwei1108/ai-quant-lab/internal/windowscredential"
)

const CredentialTarget = "AIQuantLab/GmailAlert/v1"

type Config struct {
	DBPath     string
	HTTPClient *http.Client
}

type Clock interface{ Now() time.Time }

type Runtime struct {
	store     *alertstore.Store
	transport alertdelivery.Transport
	clock     Clock
}

func Build(ctx context.Context, config Config) (*Runtime, error) {
	if ctx == nil || !filepath.IsAbs(config.DBPath) || config.HTTPClient == nil || config.HTTPClient.Timeout <= 0 {
		return nil, errors.New("operational Gmail alert config is incomplete")
	}
	store, err := alertstore.Open(ctx, config.DBPath)
	if err != nil {
		return nil, err
	}
	credentialStore := windowscredential.NewStore(CredentialTarget)
	tokens, err := gmailalert.NewOAuthTokenRefresher(config.HTTPClient)
	if err != nil {
		_ = store.Close()
		return nil, err
	}
	sender, err := gmailalert.NewGmailAPISender(config.HTTPClient)
	if err != nil {
		_ = store.Close()
		return nil, err
	}
	adapter, err := gmailalert.NewAdapter(credentialStore, tokens, sender)
	if err != nil {
		_ = store.Close()
		return nil, err
	}
	return NewRuntime(store, adapter, wallClock{})
}

func NewRuntime(store *alertstore.Store, transport alertdelivery.Transport, clock Clock) (*Runtime, error) {
	if store == nil || transport == nil || clock == nil {
		return nil, errors.New("operational alert runtime dependencies are required")
	}
	return &Runtime{store: store, transport: transport, clock: clock}, nil
}

func (r *Runtime) Dispatch(ctx context.Context, alertID string) (alertstore.Record, error) {
	if r == nil || r.store == nil || r.transport == nil || r.clock == nil {
		return alertstore.Record{}, errors.New("operational alert runtime is unavailable")
	}
	claim, err := r.store.ClaimDelivery(ctx, alertID, r.clock.Now())
	if err != nil {
		return alertstore.Record{}, err
	}
	provider, sendErr := r.transport.Send(ctx, alertdelivery.Alert{ID: claim.AlertID, Payload: claim.Payload, ReportGateVerified: true})
	outcome := alertstore.DeliveryOutcome{AlertID: claim.AlertID, Attempt: claim.Attempt, OccurredAt: r.clock.Now()}
	switch {
	case sendErr == nil && provider.MessageID != "" && provider.ThreadID != "":
		outcome.Status = alertstore.StatusDelivered
		outcome.ProviderMessageIDSHA256 = digest(provider.MessageID)
		outcome.ProviderThreadIDSHA256 = digest(provider.ThreadID)
		outcome.ProviderAcceptedAt = r.clock.Now()
	case sendErr == nil:
		sendErr = alertdelivery.ErrDeliveryOutcomeUnknown
		outcome.Status = alertstore.StatusUnknown
		outcome.FailureClass = "provider_result_incomplete"
	case errors.Is(sendErr, alertdelivery.ErrDeliveryOutcomeUnknown), errors.Is(sendErr, context.DeadlineExceeded), errors.Is(sendErr, context.Canceled):
		outcome.Status = alertstore.StatusUnknown
		outcome.FailureClass = "provider_outcome_unknown"
	default:
		outcome.Status = alertstore.StatusFailed
		outcome.FailureClass = "provider_rejected_before_acceptance"
	}
	record, _, recordErr := r.store.RecordDelivery(ctx, outcome)
	if recordErr != nil {
		return alertstore.Record{}, recordErr
	}
	if sendErr != nil {
		return record, fmt.Errorf("alert delivery: %w", sendErr)
	}
	return record, nil
}

func (r *Runtime) Close() error {
	if r == nil || r.store == nil {
		return nil
	}
	return r.store.Close()
}

func DefaultHTTPClient() *http.Client { return &http.Client{Timeout: 30 * time.Second} }

type wallClock struct{}

func (wallClock) Now() time.Time { return time.Now() }

func digest(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}
