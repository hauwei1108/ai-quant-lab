package gmailalert

import (
	"context"
	"crypto/rand"
	"crypto/sha256"
	"encoding/base64"
	"errors"
	"fmt"
	"net/url"
	"strings"
)

var (
	ErrCallbackStateMismatch = errors.New("OAuth loopback callback state mismatch")
	ErrBootstrapNotBegun     = errors.New("OAuth bootstrap has not begun")
	ErrCredentialStore       = errors.New("OAuth credential store write failed")
)

// BootstrapConfig contains public installed-app settings only; it never carries
// tokens, recipient addresses, or a client secret.
type BootstrapConfig struct{ ClientID, RedirectURL string }
type BootstrapRequest struct{ AuthorizationURL string }

func (r BootstrapRequest) String() string { return r.AuthorizationURL }

type CredentialWriter interface {
	CredentialStore
	Save(context.Context, Credential) error
}
type CallbackReceiver interface {
	Receive(context.Context, string) (string, error)
}
type AuthorizationCodeExchanger interface {
	Exchange(context.Context, BootstrapConfig, string, string) (TokenResult, error)
}
type TokenResult struct {
	AccessToken, RefreshToken, Email string
	GrantedScopes                    []string
}
type StringGenerator interface{ Generate() (string, error) }

// Bootstrap is the small public interface for the installed-app loopback PKCE
// flow. It retains state and verifier privately until one matching callback.
type Bootstrap struct {
	config            BootstrapConfig
	store             CredentialWriter
	receiver          CallbackReceiver
	exchanger         AuthorizationCodeExchanger
	verifiers, states StringGenerator
	verifier, state   string
}

func NewBootstrap(config BootstrapConfig, store CredentialWriter, receiver CallbackReceiver, exchanger AuthorizationCodeExchanger, verifiers, states StringGenerator) (*Bootstrap, error) {
	redirect, err := url.Parse(config.RedirectURL)
	if err != nil || redirect.Scheme != "http" || redirect.Hostname() != "127.0.0.1" || config.ClientID == "" || store == nil || receiver == nil || exchanger == nil || verifiers == nil || states == nil {
		return nil, errors.New("installed-app OAuth bootstrap dependencies are incomplete")
	}
	return &Bootstrap{config: config, store: store, receiver: receiver, exchanger: exchanger, verifiers: verifiers, states: states}, nil
}
func (b *Bootstrap) Begin(context.Context) (BootstrapRequest, error) {
	if b == nil {
		return BootstrapRequest{}, ErrBootstrapNotBegun
	}
	verifier, err := b.verifiers.Generate()
	if err != nil || len(verifier) < 43 || len(verifier) > 128 {
		return BootstrapRequest{}, errors.New("PKCE verifier is unavailable")
	}
	state, err := b.states.Generate()
	if err != nil || state == "" {
		return BootstrapRequest{}, errors.New("OAuth state is unavailable")
	}
	b.verifier, b.state = verifier, state
	challenge := sha256.Sum256([]byte(verifier))
	query := url.Values{"client_id": {b.config.ClientID}, "redirect_uri": {b.config.RedirectURL}, "response_type": {"code"}, "scope": {strings.Join(RequiredScopes(), " ")}, "state": {state}, "code_challenge": {base64.RawURLEncoding.EncodeToString(challenge[:])}, "code_challenge_method": {"S256"}, "access_type": {"offline"}, "prompt": {"consent"}}
	return BootstrapRequest{AuthorizationURL: "https://accounts.google.com/o/oauth2/v2/auth?" + query.Encode()}, nil
}
func (b *Bootstrap) Complete(ctx context.Context) error {
	if b == nil || b.verifier == "" || b.state == "" {
		return ErrBootstrapNotBegun
	}
	code, err := b.receiver.Receive(ctx, b.state)
	if err != nil {
		return err
	}
	if code == "" {
		return ErrCallbackStateMismatch
	}
	token, err := b.exchanger.Exchange(ctx, b.config, code, b.verifier)
	b.verifier, b.state = "", ""
	if err != nil {
		return err
	}
	if token.AccessToken == "" || token.RefreshToken == "" || token.Email == "" {
		return ErrCredentialMissing
	}
	if !hasExactScopes(token.GrantedScopes) {
		return ErrScopeDrift
	}
	if err = b.store.Save(ctx, Credential{ClientID: b.config.ClientID, RefreshToken: token.RefreshToken, RecipientAlias: RecipientAliasFundManager, RecipientAddress: token.Email, GrantedScopes: append([]string(nil), token.GrantedScopes...)}); err != nil {
		return fmt.Errorf("%w: %v", ErrCredentialStore, err)
	}
	return nil
}

type secureGenerator struct{}

func NewSecureGenerator() StringGenerator { return secureGenerator{} }
func (secureGenerator) Generate() (string, error) {
	data := make([]byte, 32)
	if _, err := rand.Read(data); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(data), nil
}
