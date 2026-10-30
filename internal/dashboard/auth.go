package dashboard

import (
	"context"
	"crypto"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"errors"
	"io"
	"math/big"
	"net/http"
	"regexp"
	"strings"
	"sync"
	"time"
)

// Sign-in is Cloudflare Access in front of the tunnel
// (workspace/decisions/2026-10-30-dashboard-cloudflare-access.md). Access signs
// every request it lets through with a JWT in this header; the Dashboard
// checks it again, so a request that did not come through Access, or came for
// another application or person, gets no page and no data.
const accessJWTHeader = "Cf-Access-Jwt-Assertion"

const (
	maxAccessBodyBytes = 64 * 1024
	// A token the certificates do not know triggers at most one refetch in this
	// interval, so forged key IDs cannot make the Dashboard hammer Cloudflare.
	accessRefetchInterval = 30 * time.Second
	accessClockSkew       = time.Minute
)

var (
	errAuthConfig = errors.New("dashboard authentication configuration is invalid")
	errAuth       = errors.New("dashboard authentication failed")

	accessTeamDomain = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,62}\.cloudflareaccess\.com$`)
	accessAudience   = regexp.MustCompile(`^[a-f0-9]{64}$`)
)

// AppConfig contains the fixed identity and mode configuration for one
// Dashboard process. Paper and Live processes must each use their own config
// and their own Cloudflare Access application.
type AppConfig struct {
	Mode Mode
	// AccessTeamDomain is the Zero Trust team domain, "<team>.cloudflareaccess.com".
	AccessTeamDomain string
	// AccessAudience is the Access application's AUD tag.
	AccessAudience string
	AllowedEmail   string
	HTTPClient     *http.Client
	// Configuration is ConfigurationAvailable (the default) or ConfigurationUnavailable.
	Configuration string

	// Test seams. Production derives the certificate URL from the team domain
	// and uses the wall clock.
	AccessCertsURL string
	Now            func() time.Time
}

type accessVerifier struct {
	issuer, audience, email, certsURL string
	client                            *http.Client
	now                               func() time.Time

	mu        sync.Mutex
	keys      map[string]*rsa.PublicKey
	fetchedAt time.Time
}

func newAccessVerifier(config AppConfig) (*accessVerifier, error) {
	team := strings.ToLower(strings.TrimSpace(config.AccessTeamDomain))
	audience := strings.ToLower(strings.TrimSpace(config.AccessAudience))
	email := strings.ToLower(strings.TrimSpace(config.AllowedEmail))
	if config.Mode != ModePaper && config.Mode != ModeLive || !accessTeamDomain.MatchString(team) || !accessAudience.MatchString(audience) || !strings.Contains(email, "@") {
		return nil, errAuthConfig
	}
	issuer := "https://" + team
	certsURL := config.AccessCertsURL
	if certsURL == "" {
		certsURL = issuer + "/cdn-cgi/access/certs"
	}
	client := config.HTTPClient
	if client == nil {
		client = &http.Client{
			Timeout: 10 * time.Second,
			CheckRedirect: func(_ *http.Request, _ []*http.Request) error {
				return http.ErrUseLastResponse
			},
		}
	}
	now := config.Now
	if now == nil {
		now = time.Now
	}
	return &accessVerifier{issuer: issuer, audience: audience, email: email, certsURL: certsURL, client: client, now: now, keys: map[string]*rsa.PublicKey{}}, nil
}

func (v *accessVerifier) authenticated(request *http.Request) bool {
	token := request.Header.Get(accessJWTHeader)
	return token != "" && len(token) <= 16*1024 && v.verify(request.Context(), token) == nil
}

func (v *accessVerifier) verify(ctx context.Context, token string) error {
	parts := strings.Split(token, ".")
	if len(parts) != 3 {
		return errAuth
	}
	var header struct {
		Algorithm string `json:"alg"`
		KeyID     string `json:"kid"`
	}
	if decodeSegment(parts[0], &header) != nil || header.Algorithm != "RS256" || header.KeyID == "" {
		return errAuth
	}
	signature, err := base64.RawURLEncoding.DecodeString(parts[2])
	if err != nil {
		return errAuth
	}
	key := v.key(ctx, header.KeyID)
	digest := sha256.Sum256([]byte(parts[0] + "." + parts[1]))
	if key == nil || rsa.VerifyPKCS1v15(key, crypto.SHA256, digest[:], signature) != nil {
		return errAuth
	}
	var claims struct {
		Issuer    string          `json:"iss"`
		Audience  json.RawMessage `json:"aud"`
		Email     string          `json:"email"`
		Expires   int64           `json:"exp"`
		NotBefore int64           `json:"nbf"`
	}
	if decodeSegment(parts[1], &claims) != nil || claims.Issuer != v.issuer || !audienceIncludes(claims.Audience, v.audience) {
		return errAuth
	}
	now := v.now()
	if claims.Expires == 0 || !now.Before(time.Unix(claims.Expires, 0).Add(accessClockSkew)) || now.Add(accessClockSkew).Before(time.Unix(claims.NotBefore, 0)) {
		return errAuth
	}
	if !strings.EqualFold(strings.TrimSpace(claims.Email), v.email) {
		return errAuth
	}
	return nil
}

func decodeSegment(segment string, target any) error {
	raw, err := base64.RawURLEncoding.DecodeString(segment)
	if err != nil {
		return err
	}
	return json.Unmarshal(raw, target)
}

// aud is a string or a list of strings.
func audienceIncludes(raw json.RawMessage, audience string) bool {
	var list []string
	if json.Unmarshal(raw, &list) != nil {
		var single string
		if json.Unmarshal(raw, &single) != nil {
			return false
		}
		list = []string{single}
	}
	for _, item := range list {
		if strings.EqualFold(item, audience) {
			return true
		}
	}
	return false
}

func (v *accessVerifier) key(ctx context.Context, keyID string) *rsa.PublicKey {
	v.mu.Lock()
	defer v.mu.Unlock()
	if key := v.keys[keyID]; key != nil {
		return key
	}
	if !v.fetchedAt.IsZero() && v.now().Sub(v.fetchedAt) < accessRefetchInterval {
		return nil
	}
	v.fetchedAt = v.now()
	if keys, err := v.fetchKeys(ctx); err == nil {
		v.keys = keys
	}
	return v.keys[keyID]
}

func (v *accessVerifier) fetchKeys(ctx context.Context) (map[string]*rsa.PublicKey, error) {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, v.certsURL, nil)
	if err != nil {
		return nil, errAuth
	}
	response, err := v.client.Do(request)
	if err != nil {
		return nil, errAuth
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, maxAccessBodyBytes+1))
	if err != nil || len(body) > maxAccessBodyBytes || response.StatusCode != http.StatusOK {
		return nil, errAuth
	}
	var document struct {
		Keys []struct {
			KeyID    string `json:"kid"`
			KeyType  string `json:"kty"`
			Modulus  string `json:"n"`
			Exponent string `json:"e"`
		} `json:"keys"`
	}
	if json.Unmarshal(body, &document) != nil {
		return nil, errAuth
	}
	keys := map[string]*rsa.PublicKey{}
	for _, item := range document.Keys {
		modulus, modulusErr := base64.RawURLEncoding.DecodeString(item.Modulus)
		exponent, exponentErr := base64.RawURLEncoding.DecodeString(item.Exponent)
		if item.KeyType != "RSA" || item.KeyID == "" || modulusErr != nil || exponentErr != nil || len(modulus) < 256 || len(exponent) == 0 || len(exponent) > 4 {
			continue
		}
		keys[item.KeyID] = &rsa.PublicKey{N: new(big.Int).SetBytes(modulus), E: int(new(big.Int).SetBytes(exponent).Int64())}
	}
	if len(keys) == 0 {
		return nil, errAuth
	}
	return keys, nil
}
