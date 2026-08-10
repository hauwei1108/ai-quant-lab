package gmailalert

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"strings"
)

const googleTokenEndpoint = "https://oauth2.googleapis.com/token"

// OAuthTokenRefresher obtains a short-lived access token for each delivery.
// Access tokens are deliberately never written to Windows Credential Manager.
type OAuthTokenRefresher struct{ client *http.Client }

func NewOAuthTokenRefresher(client *http.Client) (*OAuthTokenRefresher, error) {
	if client == nil {
		return nil, errors.New("OAuth HTTP client is required")
	}
	return &OAuthTokenRefresher{client: client}, nil
}

func (r *OAuthTokenRefresher) AccessToken(ctx context.Context, credential Credential) (string, error) {
	if r == nil || r.client == nil || credential.ClientID == "" || credential.RefreshToken == "" {
		return "", ErrCredentialMissing
	}
	form := url.Values{
		"client_id":     {credential.ClientID},
		"refresh_token": {credential.RefreshToken},
		"grant_type":    {"refresh_token"},
	}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, googleTokenEndpoint, strings.NewReader(form.Encode()))
	if err != nil {
		return "", err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	response, err := r.client.Do(req)
	if err != nil {
		return "", err
	}
	defer response.Body.Close()
	if response.StatusCode < http.StatusOK || response.StatusCode >= http.StatusMultipleChoices {
		return "", HTTPStatusError{Code: response.StatusCode}
	}
	var token struct {
		AccessToken string `json:"access_token"`
	}
	decoder := json.NewDecoder(io.LimitReader(response.Body, 64<<10))
	if err = decoder.Decode(&token); err != nil || token.AccessToken == "" {
		return "", errors.New("OAuth refresh response is invalid")
	}
	return token.AccessToken, nil
}

// HTTPAuthorizationCodeExchanger completes the installed-app PKCE exchange and
// resolves the verified Google account address through OpenID userinfo.
type HTTPAuthorizationCodeExchanger struct{ client *http.Client }

func NewHTTPAuthorizationCodeExchanger(client *http.Client) (*HTTPAuthorizationCodeExchanger, error) {
	if client == nil {
		return nil, errors.New("OAuth HTTP client is required")
	}
	return &HTTPAuthorizationCodeExchanger{client: client}, nil
}

func (e *HTTPAuthorizationCodeExchanger) Exchange(ctx context.Context, config BootstrapConfig, code, verifier string) (TokenResult, error) {
	if e == nil || e.client == nil || config.ClientID == "" || config.RedirectURL == "" || code == "" || len(verifier) < 43 || len(verifier) > 128 {
		return TokenResult{}, errors.New("OAuth code exchange input is incomplete")
	}
	form := url.Values{"client_id": {config.ClientID}, "redirect_uri": {config.RedirectURL}, "grant_type": {"authorization_code"}, "code": {code}, "code_verifier": {verifier}}
	req, err := http.NewRequestWithContext(ctx, http.MethodPost, googleTokenEndpoint, strings.NewReader(form.Encode()))
	if err != nil {
		return TokenResult{}, err
	}
	req.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	response, err := e.client.Do(req)
	if err != nil {
		return TokenResult{}, err
	}
	defer response.Body.Close()
	if response.StatusCode < http.StatusOK || response.StatusCode >= http.StatusMultipleChoices {
		return TokenResult{}, fmt.Errorf("OAuth token endpoint: %w", oauthHTTPStatusError(response))
	}
	var wire struct {
		AccessToken  string `json:"access_token"`
		RefreshToken string `json:"refresh_token"`
		Scope        string `json:"scope"`
	}
	if err = json.NewDecoder(io.LimitReader(response.Body, 64<<10)).Decode(&wire); err != nil || wire.AccessToken == "" || wire.RefreshToken == "" {
		return TokenResult{}, errors.New("OAuth code exchange response is invalid")
	}
	userinfo, err := http.NewRequestWithContext(ctx, http.MethodGet, "https://openidconnect.googleapis.com/v1/userinfo", bytes.NewReader(nil))
	if err != nil {
		return TokenResult{}, err
	}
	userinfo.Header.Set("Authorization", "Bearer "+wire.AccessToken)
	identityResponse, err := e.client.Do(userinfo)
	if err != nil {
		return TokenResult{}, err
	}
	defer identityResponse.Body.Close()
	if identityResponse.StatusCode < http.StatusOK || identityResponse.StatusCode >= http.StatusMultipleChoices {
		return TokenResult{}, fmt.Errorf("OAuth userinfo endpoint: %w", oauthHTTPStatusError(identityResponse))
	}
	var identity struct {
		Email         string `json:"email"`
		EmailVerified bool   `json:"email_verified"`
	}
	if err = json.NewDecoder(io.LimitReader(identityResponse.Body, 64<<10)).Decode(&identity); err != nil || identity.Email == "" || !identity.EmailVerified || strings.ContainsAny(identity.Email, "\r\n") {
		return TokenResult{}, ErrRecipientMismatch
	}
	return TokenResult{AccessToken: wire.AccessToken, RefreshToken: wire.RefreshToken, Email: identity.Email, GrantedScopes: strings.Fields(wire.Scope)}, nil
}

func oauthHTTPStatusError(response *http.Response) HTTPStatusError {
	result := HTTPStatusError{}
	if response == nil {
		return result
	}
	result.Code = response.StatusCode
	var wire struct {
		Error string `json:"error"`
	}
	if err := json.NewDecoder(io.LimitReader(response.Body, 64<<10)).Decode(&wire); err != nil {
		return result
	}
	allowed := map[string]bool{
		"access_denied":         true,
		"insufficient_scope":    true,
		"invalid_client":        true,
		"invalid_grant":         true,
		"invalid_request":       true,
		"invalid_token":         true,
		"redirect_uri_mismatch": true,
		"unauthorized_client":   true,
	}
	if allowed[wire.Error] {
		result.ProviderClass = wire.Error
	}
	return result
}
