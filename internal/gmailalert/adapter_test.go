package gmailalert

import (
	"context"
	"errors"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

func TestVerifiedDeidentifiedAlertSendsThroughGmailAdapter(t *testing.T) {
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
	receipt, err := adapter.Send(context.Background(), alertdelivery.Alert{ID: "service-smoke-failed", Payload: []byte("deidentified major anomaly"), ReportGateVerified: true})
	if err != nil {
		t.Fatalf("receipt=%+v err=%v", receipt, err)
	}
	if sender.request.RecipientAddress != "fund.manager@example.test" || sender.request.AccessToken != "test-access-token" {
		t.Fatal("adapter did not resolve credentials for the provider request")
	}
	if receipt.MessageID != "gmail-message-1" || receipt.ThreadID != "gmail-thread-1" {
		t.Fatalf("provider identifiers were not returned through the adapter seam: %+v", receipt)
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

func TestGmail4xxAndTimeoutRemainProviderErrorsForRuntimeClassification(t *testing.T) {
	credential := Credential{ClientID: "client", RefreshToken: "refresh", RecipientAlias: RecipientAliasFundManager, RecipientAddress: "fund.manager@example.test", GrantedScopes: RequiredScopes()}
	for _, tc := range []struct {
		name      string
		senderErr error
		unknown   bool
	}{
		{name: "Gmail 4xx", senderErr: HTTPStatusError{Code: 400}},
		{name: "timeout", senderErr: context.DeadlineExceeded, unknown: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sender := &recordingSender{err: tc.senderErr}
			adapter, err := NewAdapter(NewMemoryCredentialStore(credential), staticTokenRefresher("access"), sender)
			if err != nil {
				t.Fatal(err)
			}
			alert := alertdelivery.Alert{ID: "anomaly", Payload: []byte("deidentified"), ReportGateVerified: true}
			_, err = adapter.Send(context.Background(), alert)
			if err == nil || sender.calls != 1 {
				t.Fatalf("err=%v calls=%d", err, sender.calls)
			}
			if tc.unknown && !errors.Is(err, alertdelivery.ErrDeliveryOutcomeUnknown) {
				t.Fatalf("timeout error=%v", err)
			}
		})
	}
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

type staticTokenRefresher string

func (r staticTokenRefresher) AccessToken(context.Context, Credential) (string, error) {
	return string(r), nil
}
