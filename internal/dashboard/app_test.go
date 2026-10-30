package dashboard

import (
	"context"
	"crypto"
	"crypto/rand"
	"crypto/rsa"
	"crypto/sha256"
	"encoding/base64"
	"encoding/json"
	"io"
	"math/big"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"
)

func TestAppRequiresAccessConfigurationAndKeepsHealthPublic(t *testing.T) {
	for _, broken := range []func(*AppConfig){
		func(config *AppConfig) { config.AccessTeamDomain = "" },
		func(config *AppConfig) { config.AccessTeamDomain = "evil.example.com" },
		func(config *AppConfig) { config.AccessAudience = "short" },
		func(config *AppConfig) { config.AllowedEmail = "" },
	} {
		config := testAppConfig(ModePaper)
		broken(&config)
		if _, err := NewApp(&fakeQuery{}, config); err == nil {
			t.Fatalf("NewApp accepted %+v", config)
		}
	}
	app, err := NewApp(&fakeQuery{}, testAppConfig(ModePaper))
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(app)
	defer server.Close()

	response, err := http.Get(server.URL + "/healthz")
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("health status=%d", response.StatusCode)
	}
	var health map[string]any
	if err = json.NewDecoder(response.Body).Decode(&health); err != nil || health["mode"] != string(ModePaper) || health["read_only"] != true {
		t.Fatalf("health=%v err=%v", health, err)
	}

	response, err = http.Get(server.URL + "/api/history/day")
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusUnauthorized {
		t.Fatalf("unauthenticated API status=%d", response.StatusCode)
	}
}

func TestAppKeepsLiveModeFixedAndSeparateFromPaper(t *testing.T) {
	app, err := NewApp(&fakeQuery{}, testAppConfig(ModeLive))
	if err != nil {
		t.Fatal(err)
	}
	request := httptest.NewRequest(http.MethodGet, "/healthz?mode=paper", nil)
	recorder := httptest.NewRecorder()
	app.ServeHTTP(recorder, request)
	if recorder.Code != http.StatusOK || !strings.Contains(recorder.Body.String(), `"mode":"live"`) || strings.Contains(recorder.Body.String(), `"mode":"paper"`) {
		t.Fatalf("live health=%s", recorder.Body.String())
	}
}

func TestAccessTokenServesThePageAndTheReadOnlyAPI(t *testing.T) {
	config := testAppConfig(ModePaper)
	app, err := NewApp(&fakeQuery{}, config)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(app)
	defer server.Close()
	token := testAccessToken(t, nil)
	get := func(method, path string, header string) *http.Response {
		request, err := http.NewRequest(method, server.URL+path, strings.NewReader(""))
		if err != nil {
			t.Fatal(err)
		}
		if header != "" {
			request.Header.Set(accessJWTHeader, header)
		}
		response, err := http.DefaultClient.Do(request)
		if err != nil {
			t.Fatal(err)
		}
		return response
	}

	response := get(http.MethodGet, "/", "")
	response.Body.Close()
	if response.StatusCode != http.StatusForbidden {
		t.Fatalf("page without an Access token status=%d", response.StatusCode)
	}
	response = get(http.MethodGet, "/", token)
	page, _ := io.ReadAll(response.Body)
	response.Body.Close()
	pageText := string(page)
	if response.StatusCode != http.StatusOK || !strings.Contains(pageText, "AI Quant Lab") || !strings.Contains(pageText, "PAPER") || !strings.Contains(pageText, "立即重新整理") || !strings.Contains(pageText, `id="root"`) || strings.Contains(pageText, "{{.Mode}}") {
		t.Fatalf("page status=%d has_title=%t has_mode=%t", response.StatusCode, strings.Contains(pageText, "AI Quant Lab"), strings.Contains(pageText, "PAPER"))
	}
	if !strings.Contains(response.Header.Get("Content-Security-Policy"), "style-src 'self'") || strings.Contains(response.Header.Get("Content-Security-Policy"), "unsafe-inline") {
		t.Fatalf("page CSP permits unsafe inline content: %q", response.Header.Get("Content-Security-Policy"))
	}
	// The browser CSP test serves the built page under this file, so the page the server really
	// sends (not only the header helper) must match it.
	contractPolicy, err := os.ReadFile(filepath.Join("..", "..", "frontend", "contract", "content-security-policy.txt"))
	if err != nil {
		t.Fatal(err)
	}
	if got := response.Header.Get("Content-Security-Policy"); got != strings.TrimRight(string(contractPolicy), "\r\n") {
		t.Fatalf("served page CSP differs from frontend/contract/content-security-policy.txt: %q", got)
	}
	for _, asset := range []struct{ path, contentType string }{{"/dashboard.css", "text/css"}, {"/dashboard.js", "text/javascript"}} {
		response = get(http.MethodGet, asset.path, "")
		body, _ := io.ReadAll(response.Body)
		response.Body.Close()
		if response.StatusCode != http.StatusOK || len(body) == 0 || !strings.Contains(response.Header.Get("Content-Type"), asset.contentType) {
			t.Fatalf("%s status=%d", asset.path, response.StatusCode)
		}
	}

	response = get(http.MethodGet, "/api/history/day?trading_date=2026-08-26", token)
	if response.StatusCode != http.StatusOK {
		t.Fatalf("authenticated API status=%d", response.StatusCode)
	}
	var day HistoricalDayResponse
	if err = json.NewDecoder(response.Body).Decode(&day); err != nil || day.Mode != ModePaper || day.Today.Mode != ModePaper {
		t.Fatalf("authenticated API response=%+v err=%v", day, err)
	}
	response.Body.Close()
	response = get(http.MethodPost, "/api/history/day", token)
	response.Body.Close()
	if response.StatusCode != http.StatusMethodNotAllowed {
		t.Fatalf("dashboard accepted non-GET data method: %d", response.StatusCode)
	}
	response = get(http.MethodGet, "/api/activate", token)
	response.Body.Close()
	if response.StatusCode != http.StatusNotFound {
		t.Fatalf("dashboard exposed a control route: %d", response.StatusCode)
	}
	for _, path := range []string{"/auth/google", "/auth/google/callback", "/auth/logout"} {
		response = get(http.MethodGet, path, token)
		response.Body.Close()
		if response.StatusCode != http.StatusNotFound {
			t.Fatalf("%s is still served: %d", path, response.StatusCode)
		}
	}
}

// Only a token Access signed for this application and the Owner opens the API.
func TestAccessTokenIsRejectedUnlessSignedForThisApplicationAndOwner(t *testing.T) {
	app, err := NewApp(&fakeQuery{}, testAppConfig(ModePaper))
	if err != nil {
		t.Fatal(err)
	}
	other, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	valid := testAccessToken(t, nil)
	parts := strings.Split(valid, ".")
	cases := map[string]string{
		"missing":         "",
		"garbage":         "not-a-token",
		"other email":     testAccessToken(t, map[string]any{"email": "someone@example.com"}),
		"other audience":  testAccessToken(t, map[string]any{"aud": []string{strings.Repeat("b", 64)}}),
		"other issuer":    testAccessToken(t, map[string]any{"iss": "https://other.cloudflareaccess.com"}),
		"expired":         testAccessToken(t, map[string]any{"exp": testAccessNow.Add(-2 * time.Minute).Unix()}),
		"not yet valid":   testAccessToken(t, map[string]any{"nbf": testAccessNow.Add(5 * time.Minute).Unix()}),
		"tampered claims": parts[0] + "." + base64.RawURLEncoding.EncodeToString([]byte(`{"email":"owner@example.com"}`)) + "." + parts[2],
		"unknown key":     signAccessToken(t, other, "other-key", testAccessClaims(nil)),
		"wrong key":       signAccessToken(t, other, testAccessKeyID, testAccessClaims(nil)),
	}
	for name, token := range cases {
		request := httptest.NewRequest(http.MethodGet, "/api/history/day", nil)
		if token != "" {
			request.Header.Set(accessJWTHeader, token)
		}
		recorder := httptest.NewRecorder()
		app.ServeHTTP(recorder, request)
		if recorder.Code != http.StatusUnauthorized {
			t.Fatalf("%s: status=%d", name, recorder.Code)
		}
	}
	// A single audience string, as Access may also send it, is accepted.
	request := httptest.NewRequest(http.MethodGet, "/api/history/day", nil)
	request.Header.Set(accessJWTHeader, testAccessToken(t, map[string]any{"aud": testAccessAudience}))
	recorder := httptest.NewRecorder()
	app.ServeHTTP(recorder, request)
	if recorder.Code != http.StatusOK {
		t.Fatalf("string audience: status=%d", recorder.Code)
	}
}

// Unknown key IDs refetch the certificates at most once per interval.
func TestAccessCertificatesAreRefetchedOnlyOncePerInterval(t *testing.T) {
	fetches := 0
	certs := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, _ *http.Request) {
		fetches++
		writeTestJWKS(writer)
	}))
	defer certs.Close()
	config := testAppConfig(ModePaper)
	config.AccessCertsURL = certs.URL
	verifier, err := newAccessVerifier(config)
	if err != nil {
		t.Fatal(err)
	}
	other, err := rsa.GenerateKey(rand.Reader, 2048)
	if err != nil {
		t.Fatal(err)
	}
	for range 5 {
		if verifier.verify(context.Background(), signAccessToken(t, other, "forged", testAccessClaims(nil))) == nil {
			t.Fatal("forged key accepted")
		}
	}
	if verifier.verify(context.Background(), testAccessToken(t, nil)) != nil || fetches != 1 {
		t.Fatalf("fetches=%d", fetches)
	}
}

const testAccessKeyID = "test-key"

var (
	testAccessAudience = strings.Repeat("a", 64)
	testAccessNow      = time.Date(2026, 10, 30, 10, 0, 0, 0, time.UTC)
	testAccessKeyOnce  sync.Once
	testAccessKey      *rsa.PrivateKey
	testAccessCerts    *httptest.Server
)

func accessTestKey() *rsa.PrivateKey {
	testAccessKeyOnce.Do(func() {
		key, err := rsa.GenerateKey(rand.Reader, 2048)
		if err != nil {
			panic(err)
		}
		testAccessKey = key
		testAccessCerts = httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, _ *http.Request) { writeTestJWKS(writer) }))
	})
	return testAccessKey
}

func writeTestJWKS(writer http.ResponseWriter) {
	key := testAccessKey.PublicKey
	writer.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(writer).Encode(map[string]any{"keys": []map[string]string{{
		"kid": testAccessKeyID, "kty": "RSA", "alg": "RS256",
		"n": base64.RawURLEncoding.EncodeToString(key.N.Bytes()),
		"e": base64.RawURLEncoding.EncodeToString(big.NewInt(int64(key.E)).Bytes()),
	}}})
}

func testAccessClaims(overrides map[string]any) map[string]any {
	claims := map[string]any{
		"iss": "https://team.cloudflareaccess.com", "aud": []string{testAccessAudience}, "email": "Owner@example.com",
		"iat": testAccessNow.Unix(), "nbf": testAccessNow.Unix(), "exp": testAccessNow.Add(time.Hour).Unix(),
	}
	for key, value := range overrides {
		claims[key] = value
	}
	return claims
}

func testAccessToken(t *testing.T, overrides map[string]any) string {
	t.Helper()
	return signAccessToken(t, accessTestKey(), testAccessKeyID, testAccessClaims(overrides))
}

func signAccessToken(t *testing.T, key *rsa.PrivateKey, keyID string, claims map[string]any) string {
	t.Helper()
	header, _ := json.Marshal(map[string]string{"alg": "RS256", "kid": keyID, "typ": "JWT"})
	payload, _ := json.Marshal(claims)
	signed := base64.RawURLEncoding.EncodeToString(header) + "." + base64.RawURLEncoding.EncodeToString(payload)
	digest := sha256.Sum256([]byte(signed))
	signature, err := rsa.SignPKCS1v15(rand.Reader, key, crypto.SHA256, digest[:])
	if err != nil {
		t.Fatal(err)
	}
	return signed + "." + base64.RawURLEncoding.EncodeToString(signature)
}

func testAppConfig(mode Mode) AppConfig {
	accessTestKey()
	return AppConfig{
		Mode:             mode,
		AccessTeamDomain: "team.cloudflareaccess.com",
		AccessAudience:   testAccessAudience,
		AllowedEmail:     "owner@example.com",
		HTTPClient:       &http.Client{Timeout: 2 * time.Second},
		AccessCertsURL:   testAccessCerts.URL,
		Now:              func() time.Time { return testAccessNow },
	}
}
