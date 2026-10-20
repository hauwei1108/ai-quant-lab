package dashboard

import (
	"context"
	"crypto/rand"
	"crypto/subtle"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/url"
	"strings"
	"sync"
	"time"
)

const (
	dashboardStateCookie   = "aiql_dashboard_oauth_state"
	dashboardSessionCookie = "aiql_dashboard_session"
	maxOAuthBodyBytes      = 64 * 1024
	stateLifetime          = 10 * time.Minute
	sessionLifetime        = 8 * time.Hour
)

var (
	errAuthConfig = errors.New("dashboard authentication configuration is invalid")
	errAuth       = errors.New("dashboard authentication failed")

	defaultGoogleAuthURL     = "https://accounts.google.com/o/oauth2/v2/auth"
	defaultGoogleTokenURL    = "https://oauth2.googleapis.com/token"
	defaultGoogleUserInfoURL = "https://openidconnect.googleapis.com/v1/userinfo"
)

// AppConfig contains the fixed identity and mode configuration for one
// Dashboard process. Paper and Live processes must each use their own config,
// database paths, public URL, and Google client registration.
type AppConfig struct {
	Mode               Mode
	PublicURL          string
	GoogleClientID     string
	GoogleClientSecret string
	AllowedEmail       string
	CookieSecure       bool
	HTTPClient         *http.Client
	// Configuration is ConfigurationAvailable (the default) or ConfigurationUnavailable.
	Configuration string

	// Endpoint overrides are test seams. Production uses Google's official
	// endpoints and does not need to set them.
	GoogleAuthURL     string
	GoogleTokenURL    string
	GoogleUserInfoURL string
}

type dashboardAuthenticator struct {
	config AppConfig
	mu     sync.Mutex
	states map[string]time.Time
	sess   map[string]time.Time
}

func newDashboardAuthenticator(config AppConfig) (*dashboardAuthenticator, error) {
	if config.Mode != ModePaper && config.Mode != ModeLive || strings.TrimSpace(config.PublicURL) == "" || strings.TrimSpace(config.GoogleClientID) == "" || strings.TrimSpace(config.GoogleClientSecret) == "" || strings.TrimSpace(config.AllowedEmail) == "" {
		return nil, errAuthConfig
	}
	publicURL, err := url.Parse(config.PublicURL)
	if err != nil || publicURL.Scheme == "" || publicURL.Host == "" || publicURL.Path != "" && publicURL.Path != "/" || publicURL.RawQuery != "" || publicURL.Fragment != "" {
		return nil, errAuthConfig
	}
	if config.CookieSecure && publicURL.Scheme != "https" {
		return nil, errAuthConfig
	}
	config.AllowedEmail = strings.ToLower(strings.TrimSpace(config.AllowedEmail))
	config.PublicURL = strings.TrimRight(config.PublicURL, "/")
	if config.HTTPClient == nil {
		config.HTTPClient = &http.Client{
			Timeout: 10 * time.Second,
			CheckRedirect: func(_ *http.Request, _ []*http.Request) error {
				return http.ErrUseLastResponse
			},
		}
	}
	if config.GoogleAuthURL == "" {
		config.GoogleAuthURL = defaultGoogleAuthURL
	}
	if config.GoogleTokenURL == "" {
		config.GoogleTokenURL = defaultGoogleTokenURL
	}
	if config.GoogleUserInfoURL == "" {
		config.GoogleUserInfoURL = defaultGoogleUserInfoURL
	}
	for _, endpoint := range []string{config.GoogleAuthURL, config.GoogleTokenURL, config.GoogleUserInfoURL} {
		parsed, parseErr := url.Parse(endpoint)
		if parseErr != nil || parsed.Host == "" || parsed.Scheme != "https" && !strings.HasPrefix(endpoint, "http://127.0.0.1:") && !strings.HasPrefix(endpoint, "http://localhost:") {
			return nil, errAuthConfig
		}
	}
	return &dashboardAuthenticator{config: config, states: map[string]time.Time{}, sess: map[string]time.Time{}}, nil
}

func (a *dashboardAuthenticator) loginURL() (string, string, error) {
	state, err := randomToken(32)
	if err != nil {
		return "", "", errAuth
	}
	now := time.Now()
	a.mu.Lock()
	for key, expiry := range a.states {
		if !expiry.After(now) {
			delete(a.states, key)
		}
	}
	a.states[state] = now.Add(stateLifetime)
	a.mu.Unlock()
	values := url.Values{}
	values.Set("client_id", a.config.GoogleClientID)
	values.Set("redirect_uri", a.config.PublicURL+"/auth/google/callback")
	values.Set("response_type", "code")
	values.Set("scope", "openid email")
	values.Set("state", state)
	values.Set("access_type", "online")
	return a.config.GoogleAuthURL + "?" + values.Encode(), state, nil
}

func (a *dashboardAuthenticator) consumeState(state string) bool {
	a.mu.Lock()
	defer a.mu.Unlock()
	expiry, ok := a.states[state]
	delete(a.states, state)
	return ok && expiry.After(time.Now())
}

func (a *dashboardAuthenticator) createSession() (string, error) {
	token, err := randomToken(32)
	if err != nil {
		return "", errAuth
	}
	now := time.Now()
	a.mu.Lock()
	for key, expiry := range a.sess {
		if !expiry.After(now) {
			delete(a.sess, key)
		}
	}
	a.sess[token] = now.Add(sessionLifetime)
	a.mu.Unlock()
	return token, nil
}

func (a *dashboardAuthenticator) revokeSession(token string) {
	a.mu.Lock()
	delete(a.sess, token)
	a.mu.Unlock()
}

func (a *dashboardAuthenticator) validSession(token string) bool {
	if token == "" {
		return false
	}
	a.mu.Lock()
	defer a.mu.Unlock()
	expiry, ok := a.sess[token]
	if !ok || !expiry.After(time.Now()) {
		delete(a.sess, token)
		return false
	}
	return true
}

func (a *dashboardAuthenticator) exchangeCode(ctx context.Context, code string) (string, error) {
	values := url.Values{}
	values.Set("client_id", a.config.GoogleClientID)
	values.Set("client_secret", a.config.GoogleClientSecret)
	values.Set("code", code)
	values.Set("grant_type", "authorization_code")
	values.Set("redirect_uri", a.config.PublicURL+"/auth/google/callback")
	request, err := http.NewRequestWithContext(ctx, http.MethodPost, a.config.GoogleTokenURL, strings.NewReader(values.Encode()))
	if err != nil {
		return "", errAuth
	}
	request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	response, err := a.config.HTTPClient.Do(request)
	if err != nil {
		return "", errAuth
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, maxOAuthBodyBytes+1))
	if err != nil || len(body) > maxOAuthBodyBytes || response.StatusCode < 200 || response.StatusCode >= 300 {
		return "", errAuth
	}
	var token struct {
		AccessToken string `json:"access_token"`
		TokenType   string `json:"token_type"`
	}
	if json.Unmarshal(body, &token) != nil || token.AccessToken == "" || !strings.EqualFold(token.TokenType, "Bearer") {
		return "", errAuth
	}
	return token.AccessToken, nil
}

func (a *dashboardAuthenticator) verifyGoogleUser(ctx context.Context, accessToken string) error {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, a.config.GoogleUserInfoURL, nil)
	if err != nil {
		return errAuth
	}
	request.Header.Set("Authorization", "Bearer "+accessToken)
	response, err := a.config.HTTPClient.Do(request)
	if err != nil {
		return errAuth
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, maxOAuthBodyBytes+1))
	if err != nil || len(body) > maxOAuthBodyBytes || response.StatusCode < 200 || response.StatusCode >= 300 {
		return errAuth
	}
	var user struct {
		Email         string `json:"email"`
		EmailVerified bool   `json:"email_verified"`
	}
	if json.Unmarshal(body, &user) != nil || !user.EmailVerified || !strings.EqualFold(strings.TrimSpace(user.Email), a.config.AllowedEmail) {
		return errAuth
	}
	return nil
}

func randomToken(size int) (string, error) {
	bytes := make([]byte, size)
	if _, err := rand.Read(bytes); err != nil {
		return "", err
	}
	return base64.RawURLEncoding.EncodeToString(bytes), nil
}

func constantTimeEqual(left, right string) bool {
	return subtle.ConstantTimeCompare([]byte(left), []byte(right)) == 1
}

func (a *dashboardAuthenticator) setCookie(writer http.ResponseWriter, cookie *http.Cookie) {
	cookie.Secure = a.config.CookieSecure
	cookie.HttpOnly = true
	cookie.SameSite = http.SameSiteLaxMode
	http.SetCookie(writer, cookie)
}

func (a *dashboardAuthenticator) sessionCookie(writer http.ResponseWriter, token string) {
	a.setCookie(writer, &http.Cookie{Name: dashboardSessionCookie, Value: token, Path: "/", MaxAge: int(sessionLifetime.Seconds())})
}

func (a *dashboardAuthenticator) clearSessionCookie(writer http.ResponseWriter) {
	a.setCookie(writer, &http.Cookie{Name: dashboardSessionCookie, Value: "", Path: "/", MaxAge: -1})
}

func (a *dashboardAuthenticator) stateCookie(writer http.ResponseWriter, state string) {
	a.setCookie(writer, &http.Cookie{Name: dashboardStateCookie, Value: state, Path: "/auth/google", MaxAge: int(stateLifetime.Seconds())})
}

func (a *dashboardAuthenticator) callbackState(request *http.Request) error {
	cookie, err := request.Cookie(dashboardStateCookie)
	if err != nil || cookie.Value == "" || !constantTimeEqual(cookie.Value, request.URL.Query().Get("state")) || !a.consumeState(cookie.Value) {
		return errAuth
	}
	return nil
}
