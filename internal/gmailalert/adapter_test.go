package gmailalert

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

func TestVerifiedDeidentifiedAlertDeliversThroughGmailAndHashesProviderIdentifiers(t *testing.T) {
	store := NewMemoryCredentialStore(Credential{
		ClientID:         "desktop-client",
		RefreshToken:     "test-refresh-token",
		RecipientAlias:   "fund_manager",
		RecipientAddress: "fund.manager@example.test",
		GrantedScopes:    RequiredScopes(),
	})
	sender := &recordingSender{result: SendResult{MessageID: "gmail-message-1", ThreadID: "gmail-thread-1"}}
	adapter, err := NewAdapter(store, staticTokenRefresher("test-access-token"), sender)
	if err != nil {
		t.Fatal(err)
	}
	delivery, err := alertdelivery.New(adapter, alertdelivery.NewMemoryDeduplicator(), fixedClock{at: time.Date(2026, 8, 10, 3, 0, 0, 0, time.UTC)})
	if err != nil {
		t.Fatal(err)
	}
	receipt, err := delivery.Deliver(context.Background(), alertdelivery.Alert{ID: "service-smoke-failed", Payload: []byte("deidentified major anomaly"), ReportGateVerified: true})
	if err != nil || receipt.Status != alertdelivery.StatusDelivered {
		t.Fatalf("receipt=%+v err=%v", receipt, err)
	}
	if sender.request.RecipientAddress != "fund.manager@example.test" || sender.request.AccessToken != "test-access-token" {
		t.Fatal("adapter did not resolve credentials for the provider request")
	}
	if receipt.ProviderMessageIDSHA256 != hash("gmail-message-1") || receipt.ProviderThreadIDSHA256 != hash("gmail-thread-1") {
		t.Fatalf("provider identifiers were not hashed: %+v", receipt)
	}
	serialized := receipt.String()
	for _, secret := range []string{"gmail-message-1", "gmail-thread-1", "fund.manager@example.test", "test-access-token", "test-refresh-token"} {
		if strings.Contains(serialized, secret) {
			t.Fatalf("receipt exposes secret or identity %q: %s", secret, serialized)
		}
	}
}

func TestAdapterFailsClosedForCredentialScopeAndRecipientDrift(t *testing.T) {
	cases := []struct {
		name       string
		credential Credential
		want       error
	}{
		{name: "missing credential", credential: Credential{}, want: ErrCredentialMissing},
		{name: "scope drift", credential: Credential{ClientID: "client", RefreshToken: "refresh", RecipientAlias: RecipientAliasFundManager, RecipientAddress: "fund.manager@example.test", GrantedScopes: []string{"openid", "email"}}, want: ErrScopeDrift},
		{name: "recipient mismatch", credential: Credential{ClientID: "client", RefreshToken: "refresh", RecipientAlias: "other", RecipientAddress: "fund.manager@example.test", GrantedScopes: RequiredScopes()}, want: ErrRecipientMismatch},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			adapter, err := NewAdapter(NewMemoryCredentialStore(tc.credential), staticTokenRefresher("access"), &recordingSender{})
			if err != nil {
				t.Fatal(err)
			}
			_, err = adapter.Send(context.Background(), alertdelivery.Alert{ID: "anomaly", Payload: []byte("deidentified"), ReportGateVerified: true})
			if !errors.Is(err, tc.want) {
				t.Fatalf("error=%v want=%v", err, tc.want)
			}
		})
	}
}

func TestGmail4xxFailsWithoutRetryAndTimeoutIsUnknownDeduplicated(t *testing.T) {
	credential := Credential{ClientID: "client", RefreshToken: "refresh", RecipientAlias: RecipientAliasFundManager, RecipientAddress: "fund.manager@example.test", GrantedScopes: RequiredScopes()}
	for _, tc := range []struct {
		name      string
		senderErr error
		status    alertdelivery.Status
	}{
		{name: "Gmail 4xx", senderErr: HTTPStatusError{Code: 400}, status: alertdelivery.StatusFailed},
		{name: "timeout", senderErr: context.DeadlineExceeded, status: alertdelivery.StatusUnknown},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sender := &recordingSender{err: tc.senderErr}
			adapter, err := NewAdapter(NewMemoryCredentialStore(credential), staticTokenRefresher("access"), sender)
			if err != nil {
				t.Fatal(err)
			}
			delivery, err := alertdelivery.New(adapter, alertdelivery.NewMemoryDeduplicator(), fixedClock{at: time.Now()})
			if err != nil {
				t.Fatal(err)
			}
			alert := alertdelivery.Alert{ID: "anomaly", Payload: []byte("deidentified"), ReportGateVerified: true}
			receipt, err := delivery.Deliver(context.Background(), alert)
			if err == nil || receipt.Status != tc.status || sender.calls != 1 {
				t.Fatalf("receipt=%+v err=%v calls=%d", receipt, err, sender.calls)
			}
			if tc.status == alertdelivery.StatusUnknown {
				repeat, repeatErr := delivery.Deliver(context.Background(), alert)
				if repeatErr != nil || repeat.Status != alertdelivery.StatusDeduplicated || sender.calls != 1 {
					t.Fatalf("repeat=%+v err=%v calls=%d", repeat, repeatErr, sender.calls)
				}
			}
		})
	}
}

func hash(value string) string {
	sum := sha256.Sum256([]byte(value))
	return hex.EncodeToString(sum[:])
}

type recordingSender struct {
	request SendRequest
	result  SendResult
	err     error
	calls   int
}

func (s *recordingSender) Send(_ context.Context, request SendRequest) (SendResult, error) {
	s.request = request
	s.calls++
	return s.result, s.err
}

type fixedClock struct{ at time.Time }

func (c fixedClock) Now() time.Time { return c.at }

type staticTokenRefresher string

func (r staticTokenRefresher) AccessToken(context.Context, Credential) (string, error) {
	return string(r), nil
}
