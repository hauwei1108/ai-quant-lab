package dashboard

import (
	"encoding/json"
	"io"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"
)

func TestAppRequiresGoogleConfigurationAndKeepsHealthPublic(t *testing.T) {
	if _, err := NewApp(&fakeQuery{}, AppConfig{Mode: ModePaper, PublicURL: "https://paper.example.test"}); err == nil {
		t.Fatal("NewApp accepted missing Google owner-only configuration")
	}
	insecure := testAppConfig(ModePaper, "http://paper.example.test")
	insecure.CookieSecure = true
	if _, err := NewApp(&fakeQuery{}, insecure); err == nil {
		t.Fatal("NewApp accepted secure cookies over an HTTP public URL")
	}
	app, err := NewApp(&fakeQuery{}, testAppConfig(ModePaper, "http://paper.example.test"))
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
	app, err := NewApp(&fakeQuery{}, testAppConfig(ModeLive, "http://live.example.test"))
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

func TestGoogleLoginCreatesOwnerSessionAndServesFixedModePage(t *testing.T) {
	oauth := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		switch request.URL.Path {
		case "/token":
			if err := request.ParseForm(); err != nil || request.Form.Get("client_id") != "client-id" || request.Form.Get("client_secret") != "client-secret" {
				http.Error(writer, "bad token request", http.StatusBadRequest)
				return
			}
			writer.Header().Set("Content-Type", "application/json")
			_, _ = io.WriteString(writer, `{"access_token":"access-token","token_type":"Bearer"}`)
		case "/userinfo":
			if request.Header.Get("Authorization") != "Bearer access-token" {
				http.Error(writer, "bad authorization", http.StatusUnauthorized)
				return
			}
			writer.Header().Set("Content-Type", "application/json")
			_, _ = io.WriteString(writer, `{"email":"owner@example.com","email_verified":true}`)
		default:
			http.NotFound(writer, request)
		}
	}))
	defer oauth.Close()

	config := testAppConfig(ModePaper, "http://paper.example.test")
	config.GoogleAuthURL = oauth.URL + "/authorize"
	config.GoogleTokenURL = oauth.URL + "/token"
	config.GoogleUserInfoURL = oauth.URL + "/userinfo"
	app, err := NewApp(&fakeQuery{}, config)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(app)
	defer server.Close()
	client := &http.Client{CheckRedirect: func(_ *http.Request, _ []*http.Request) error { return http.ErrUseLastResponse }}

	response, err := client.Get(server.URL + "/auth/google")
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusFound {
		response.Body.Close()
		t.Fatalf("login status=%d", response.StatusCode)
	}
	location, err := url.Parse(response.Header.Get("Location"))
	if err != nil || location.Query().Get("client_id") != "client-id" || location.Query().Get("redirect_uri") != "http://paper.example.test/auth/google/callback" {
		response.Body.Close()
		t.Fatalf("login location=%s err=%v", response.Header.Get("Location"), err)
	}
	stateCookies := response.Cookies()
	response.Body.Close()
	if len(stateCookies) != 1 || stateCookies[0].Name != dashboardStateCookie {
		t.Fatalf("state cookie=%v", stateCookies)
	}
	callback := server.URL + "/auth/google/callback?code=code&state=" + url.QueryEscape(location.Query().Get("state"))
	request, err := http.NewRequest(http.MethodGet, callback, nil)
	if err != nil {
		t.Fatal(err)
	}
	request.AddCookie(stateCookies[0])
	response, err = client.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	if response.StatusCode != http.StatusFound || response.Header.Get("Location") != "/" {
		response.Body.Close()
		t.Fatalf("callback status=%d location=%q", response.StatusCode, response.Header.Get("Location"))
	}
	sessionCookies := response.Cookies()
	response.Body.Close()
	if len(sessionCookies) != 1 || sessionCookies[0].Name != dashboardSessionCookie {
		t.Fatalf("session cookie=%v", sessionCookies)
	}

	request, err = http.NewRequest(http.MethodGet, server.URL+"/", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.AddCookie(sessionCookies[0])
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	page, _ := io.ReadAll(response.Body)
	pageText := string(page)
	if response.StatusCode != http.StatusOK || !strings.Contains(pageText, "AI Quant Lab") || !strings.Contains(pageText, "PAPER") || !strings.Contains(pageText, "立即重新整理") || !strings.Contains(pageText, `id="root"`) || strings.Contains(pageText, "{{.Mode}}") {
		t.Fatalf("page status=%d has_title=%t has_mode=%t has_refresh=%t", response.StatusCode, strings.Contains(pageText, "AI Quant Lab"), strings.Contains(pageText, "PAPER"), strings.Contains(pageText, "立即重新整理"))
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
	cssResponse, err := http.Get(server.URL + "/dashboard.css")
	if err != nil {
		t.Fatal(err)
	}
	css, _ := io.ReadAll(cssResponse.Body)
	cssResponse.Body.Close()
	if cssResponse.StatusCode != http.StatusOK || len(css) == 0 || !strings.Contains(cssResponse.Header.Get("Content-Type"), "text/css") {
		t.Fatalf("stylesheet status=%d", cssResponse.StatusCode)
	}
	jsResponse, err := http.Get(server.URL + "/dashboard.js")
	if err != nil {
		t.Fatal(err)
	}
	js, _ := io.ReadAll(jsResponse.Body)
	jsResponse.Body.Close()
	if jsResponse.StatusCode != http.StatusOK || len(js) == 0 || !strings.Contains(jsResponse.Header.Get("Content-Type"), "text/javascript") {
		t.Fatalf("script status=%d", jsResponse.StatusCode)
	}

	request, err = http.NewRequest(http.MethodGet, server.URL+"/api/history/day?trading_date=2026-08-26", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.AddCookie(sessionCookies[0])
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		t.Fatalf("authenticated API status=%d", response.StatusCode)
	}
	var day HistoricalDayResponse
	if err = json.NewDecoder(response.Body).Decode(&day); err != nil || day.Mode != ModePaper || day.Today.Mode != ModePaper {
		t.Fatalf("authenticated API response=%+v err=%v", day, err)
	}

	request, err = http.NewRequest(http.MethodPost, server.URL+"/api/history/day", strings.NewReader("{}"))
	if err != nil {
		t.Fatal(err)
	}
	request.AddCookie(sessionCookies[0])
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusMethodNotAllowed {
		t.Fatalf("dashboard accepted non-GET data method: %d", response.StatusCode)
	}

	request, err = http.NewRequest(http.MethodGet, server.URL+"/api/activate", nil)
	if err != nil {
		t.Fatal(err)
	}
	request.AddCookie(sessionCookies[0])
	response, err = http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	response.Body.Close()
	if response.StatusCode != http.StatusNotFound {
		t.Fatalf("dashboard exposed a control route: %d", response.StatusCode)
	}
}

func TestGoogleLoginRejectsUnapprovedEmail(t *testing.T) {
	oauth := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if request.URL.Path == "/token" {
			writer.Header().Set("Content-Type", "application/json")
			_, _ = io.WriteString(writer, `{"access_token":"access-token","token_type":"Bearer"}`)
			return
		}
		writer.Header().Set("Content-Type", "application/json")
		_, _ = io.WriteString(writer, `{"email":"not-owner@example.com","email_verified":true}`)
	}))
	defer oauth.Close()
	config := testAppConfig(ModePaper, "http://paper.example.test")
	config.GoogleAuthURL = oauth.URL + "/authorize"
	config.GoogleTokenURL = oauth.URL + "/token"
	config.GoogleUserInfoURL = oauth.URL + "/userinfo"
	app, err := NewApp(&fakeQuery{}, config)
	if err != nil {
		t.Fatal(err)
	}
	server := httptest.NewServer(app)
	defer server.Close()
	client := &http.Client{CheckRedirect: func(_ *http.Request, _ []*http.Request) error { return http.ErrUseLastResponse }}
	response, err := client.Get(server.URL + "/auth/google")
	if err != nil {
		t.Fatal(err)
	}
	location, _ := url.Parse(response.Header.Get("Location"))
	stateCookie := response.Cookies()[0]
	response.Body.Close()
	request, err := http.NewRequest(http.MethodGet, server.URL+"/auth/google/callback?code=code&state="+url.QueryEscape(location.Query().Get("state")), nil)
	if err != nil {
		t.Fatal(err)
	}
	request.AddCookie(stateCookie)
	response, err = client.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusForbidden {
		t.Fatalf("unapproved status=%d", response.StatusCode)
	}
}

func testAppConfig(mode Mode, publicURL string) AppConfig {
	return AppConfig{
		Mode:               mode,
		PublicURL:          publicURL,
		GoogleClientID:     "client-id",
		GoogleClientSecret: "client-secret",
		AllowedEmail:       "owner@example.com",
		CookieSecure:       false,
		HTTPClient:         &http.Client{Timeout: 2 * time.Second},
	}
}
