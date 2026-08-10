// Package gmailalert adapts Report-gated, deidentified alerts to Gmail without
// persisting OAuth tokens or recipient addresses outside a credential store.
package gmailalert

import (
	"context"
	"errors"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

const RecipientAliasFundManager = "fund_manager"

var (
	ErrCredentialMissing = errors.New("Gmail credential is unavailable")
	ErrScopeDrift        = errors.New("Gmail OAuth scope drift")
	ErrRecipientMismatch = errors.New("Gmail recipient alias mismatch")
)

func RequiredScopes() []string {
	return []string{"https://www.googleapis.com/auth/gmail.send", "openid", "email"}
}

type Credential struct {
	ClientID         string
	RefreshToken     string
	RecipientAlias   string
	RecipientAddress string
	GrantedScopes    []string
}

type CredentialStore interface {
	Load(context.Context) (Credential, error)
}
type Sender interface {
	Send(context.Context, SendRequest) (SendResult, error)
}
type TokenRefresher interface {
	AccessToken(context.Context, Credential) (string, error)
}
type SendRequest struct {
	AccessToken      string
	RecipientAddress string
	AlertID          string
	Payload          []byte
}
type SendResult struct{ MessageID, ThreadID string }

type Adapter struct {
	store  CredentialStore
	tokens TokenRefresher
	sender Sender
}

func NewAdapter(store CredentialStore, tokens TokenRefresher, sender Sender) (*Adapter, error) {
	if store == nil || tokens == nil || sender == nil {
		return nil, errors.New("Gmail alert dependencies are required")
	}
	return &Adapter{store: store, tokens: tokens, sender: sender}, nil
}
func (a *Adapter) Send(ctx context.Context, alert alertdelivery.Alert) (alertdelivery.ProviderReceipt, error) {
	if a == nil || a.store == nil || a.tokens == nil || a.sender == nil || !alert.ReportGateVerified {
		return alertdelivery.ProviderReceipt{}, ErrCredentialMissing
	}
	credential, err := a.store.Load(ctx)
	if err != nil {
		return alertdelivery.ProviderReceipt{}, err
	}
	if credential.ClientID == "" || credential.RefreshToken == "" {
		return alertdelivery.ProviderReceipt{}, ErrCredentialMissing
	}
	if credential.RecipientAlias != RecipientAliasFundManager || credential.RecipientAddress == "" {
		return alertdelivery.ProviderReceipt{}, ErrRecipientMismatch
	}
	if !hasExactScopes(credential.GrantedScopes) {
		return alertdelivery.ProviderReceipt{}, ErrScopeDrift
	}
	accessToken, err := a.tokens.AccessToken(ctx, credential)
	if err != nil {
		// Refresh happens before Gmail receives a send request, so this is a
		// definite failure and must not be classified as an ambiguous send.
		return alertdelivery.ProviderReceipt{}, err
	}
	if accessToken == "" {
		return alertdelivery.ProviderReceipt{}, ErrCredentialMissing
	}
	result, err := a.sender.Send(ctx, SendRequest{AccessToken: accessToken, RecipientAddress: credential.RecipientAddress, AlertID: alert.ID, Payload: append([]byte(nil), alert.Payload...)})
	if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
		return alertdelivery.ProviderReceipt{}, alertdelivery.ErrDeliveryOutcomeUnknown
	}
	if err != nil {
		return alertdelivery.ProviderReceipt{}, err
	}
	return alertdelivery.ProviderReceipt{MessageID: result.MessageID, ThreadID: result.ThreadID}, nil
}
func hasExactScopes(granted []string) bool {
	required := make(map[string]struct{}, len(RequiredScopes()))
	for _, scope := range RequiredScopes() {
		required[canonicalScope(scope)] = struct{}{}
	}
	canonicalGranted := make(map[string]struct{}, len(granted))
	for _, scope := range granted {
		scope = canonicalScope(scope)
		if _, permitted := required[scope]; !permitted {
			return false
		}
		canonicalGranted[scope] = struct{}{}
	}
	return len(canonicalGranted) == len(required)
}

func canonicalScope(scope string) string {
	if scope == "https://www.googleapis.com/auth/userinfo.email" {
		return "email"
	}
	return scope
}

type memoryCredentialStore struct{ credential Credential }

func NewMemoryCredentialStore(credential Credential) CredentialStore {
	return memoryCredentialStore{credential: credential}
}
func (s memoryCredentialStore) Load(context.Context) (Credential, error) { return s.credential, nil }
