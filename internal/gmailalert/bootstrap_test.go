package gmailalert

import (
	"context"
	"errors"
	"net/url"
	"strings"
	"testing"
)

func TestInstalledAppBootstrapUsesExactScopesPKCEAndStoresOnlyAfterMatchingCallback(t *testing.T) {
	store := &memoryWriter{}
	receiver := &recordingCallbackReceiver{code: "authorization-code"}
	exchanger := &recordingExchanger{result: TokenResult{AccessToken: "access", RefreshToken: "refresh", Email: "fund.manager@example.test", GrantedScopes: RequiredScopes()}}
	verifier := strings.Repeat("v", 43)
	bootstrap, err := NewBootstrap(BootstrapConfig{ClientID: "desktop-client", RedirectURL: "http://127.0.0.1:41831/oauth/callback"}, store, receiver, exchanger, fixedVerifier(verifier), fixedState("state-value"))
	if err != nil {
		t.Fatal(err)
	}
	request, err := bootstrap.Begin(context.Background())
	if err != nil {
		t.Fatal(err)
	}
	parsed, err := url.Parse(request.AuthorizationURL)
	if err != nil {
		t.Fatal(err)
	}
	if parsed.Query().Get("code_challenge_method") != "S256" || parsed.Query().Get("scope") != strings.Join(RequiredScopes(), " ") || parsed.Query().Get("prompt") != "consent" {
		t.Fatalf("authorization request=%s", request.AuthorizationURL)
	}
	if err = bootstrap.Complete(context.Background()); err != nil {
		t.Fatal(err)
	}
	if exchanger.verifier != verifier || receiver.state != "state-value" {
		t.Fatal("PKCE verifier or state left the bootstrap module")
	}
	if store.credential.ClientID != "desktop-client" || store.credential.RecipientAlias != RecipientAliasFundManager || store.credential.RecipientAddress != "fund.manager@example.test" {
		t.Fatalf("stored credential=%+v", store.credential)
	}
	if strings.Contains(request.String(), verifier) || strings.Contains(request.String(), "fund.manager@example.test") {
		t.Fatalf("bootstrap request leaks a secret or email: %s", request.String())
	}
}

func TestInstalledAppBootstrapAcceptsGoogleEmailScopeExpansion(t *testing.T) {
	store := &memoryWriter{}
	bootstrap, err := NewBootstrap(
		BootstrapConfig{ClientID: "desktop-client", RedirectURL: "http://127.0.0.1:41831/oauth/callback"},
		store,
		&recordingCallbackReceiver{code: "authorization-code"},
		&recordingExchanger{result: TokenResult{
			AccessToken:  "access",
			RefreshToken: "refresh",
			Email:        "fund.manager@example.test",
			GrantedScopes: []string{
				"email",
				"https://www.googleapis.com/auth/gmail.send",
				"https://www.googleapis.com/auth/userinfo.email",
				"openid",
			},
		}},
		fixedVerifier(strings.Repeat("v", 43)),
		fixedState("state"),
	)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = bootstrap.Begin(context.Background()); err != nil {
		t.Fatal(err)
	}
	if err = bootstrap.Complete(context.Background()); err != nil || !store.saved {
		t.Fatalf("error=%v saved=%v", err, store.saved)
	}
}

func TestBootstrapFailsClosedForScopeDriftAndCallbackMismatch(t *testing.T) {
	for _, tc := range []struct {
		name        string
		receiverErr error
		result      TokenResult
		want        error
	}{
		{name: "callback mismatch", receiverErr: ErrCallbackStateMismatch, want: ErrCallbackStateMismatch},
		{name: "scope drift", result: TokenResult{AccessToken: "access", RefreshToken: "refresh", Email: "fund.manager@example.test", GrantedScopes: []string{"openid", "email"}}, want: ErrScopeDrift},
	} {
		t.Run(tc.name, func(t *testing.T) {
			store := &memoryWriter{}
			bootstrap, err := NewBootstrap(BootstrapConfig{ClientID: "desktop-client", RedirectURL: "http://127.0.0.1:41831/oauth/callback"}, store, &recordingCallbackReceiver{code: "authorization-code", err: tc.receiverErr}, &recordingExchanger{result: tc.result}, fixedVerifier(strings.Repeat("v", 43)), fixedState("state"))
			if err != nil {
				t.Fatal(err)
			}
			if _, err = bootstrap.Begin(context.Background()); err != nil {
				t.Fatal(err)
			}
			err = bootstrap.Complete(context.Background())
			if !errors.Is(err, tc.want) || store.saved {
				t.Fatalf("error=%v saved=%v", err, store.saved)
			}
		})
	}
}

type memoryWriter struct {
	credential Credential
	saved      bool
}

func (s *memoryWriter) Load(context.Context) (Credential, error) { return s.credential, nil }
func (s *memoryWriter) Save(_ context.Context, credential Credential) error {
	s.credential, s.saved = credential, true
	return nil
}

type recordingCallbackReceiver struct {
	state, code string
	err         error
}

func (r *recordingCallbackReceiver) Receive(_ context.Context, state string) (string, error) {
	r.state = state
	return r.code, r.err
}

type recordingExchanger struct {
	verifier string
	result   TokenResult
}

func (e *recordingExchanger) Exchange(_ context.Context, _ BootstrapConfig, _ string, verifier string) (TokenResult, error) {
	e.verifier = verifier
	return e.result, nil
}

type fixedVerifier string

func (f fixedVerifier) Generate() (string, error) { return string(f), nil }

type fixedState string

func (f fixedState) Generate() (string, error) { return string(f), nil }
