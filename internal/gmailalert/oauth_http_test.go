package gmailalert

import (
	"context"
	"io"
	"net/http"
	"net/url"
	"strings"
	"testing"
)

func TestOAuthTokenRefresherUsesRefreshTokenWithoutPersistingAccessToken(t *testing.T) {
	refresher, err := NewOAuthTokenRefresher(&http.Client{Transport: roundTripFunc(func(request *http.Request) (*http.Response, error) {
		body, readErr := io.ReadAll(request.Body)
		if readErr != nil {
			t.Fatal(readErr)
		}
		form, parseErr := url.ParseQuery(string(body))
		if parseErr != nil {
			t.Fatal(parseErr)
		}
		if request.URL.String() != googleTokenEndpoint || form.Get("grant_type") != "refresh_token" || form.Get("refresh_token") != "refresh" || form.Get("client_id") != "desktop-client" {
			t.Fatalf("request=%s form=%v", request.URL, form)
		}
		return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(`{"access_token":"short-lived-access"}`))}, nil
	})})
	if err != nil {
		t.Fatal(err)
	}
	token, err := refresher.AccessToken(context.Background(), Credential{ClientID: "desktop-client", RefreshToken: "refresh"})
	if err != nil || token != "short-lived-access" {
		t.Fatalf("token=%q err=%v", token, err)
	}
}

func TestHTTPAuthorizationCodeExchangerRequiresVerifiedIdentity(t *testing.T) {
	calls := 0
	exchanger, err := NewHTTPAuthorizationCodeExchanger(&http.Client{Transport: roundTripFunc(func(request *http.Request) (*http.Response, error) {
		calls++
		if calls == 1 {
			return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(`{"access_token":"access","refresh_token":"refresh","scope":"https://www.googleapis.com/auth/gmail.send openid email"}`))}, nil
		}
		if request.Header.Get("Authorization") != "Bearer access" {
			t.Fatalf("authorization=%q", request.Header.Get("Authorization"))
		}
		return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(`{"email":"fund.manager@example.test","email_verified":true}`))}, nil
	})})
	if err != nil {
		t.Fatal(err)
	}
	result, err := exchanger.Exchange(context.Background(), BootstrapConfig{ClientID: "desktop-client", RedirectURL: "http://127.0.0.1:41831/oauth/callback"}, "code", strings.Repeat("v", 43))
	if err != nil || result.RefreshToken != "refresh" || result.Email != "fund.manager@example.test" || !hasExactScopes(result.GrantedScopes) {
		t.Fatalf("result=%+v err=%v", result, err)
	}
}

func TestHTTPAuthorizationCodeExchangerClassifiesProviderStatusByStage(t *testing.T) {
	for _, tc := range []struct {
		name       string
		responses  []int
		wantMarker string
	}{
		{name: "token endpoint", responses: []int{http.StatusUnauthorized}, wantMarker: "OAuth token endpoint"},
		{name: "userinfo endpoint", responses: []int{http.StatusOK, http.StatusForbidden}, wantMarker: "OAuth userinfo endpoint"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			calls := 0
			exchanger, err := NewHTTPAuthorizationCodeExchanger(&http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
				status := tc.responses[calls]
				calls++
				body := `{"error":"invalid_client","error_description":"must not escape"}`
				if status == http.StatusOK {
					body = `{"access_token":"access","refresh_token":"refresh","scope":"https://www.googleapis.com/auth/gmail.send openid email"}`
				}
				return &http.Response{StatusCode: status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(body))}, nil
			})})
			if err != nil {
				t.Fatal(err)
			}
			_, err = exchanger.Exchange(context.Background(), BootstrapConfig{ClientID: "desktop-client", RedirectURL: "http://127.0.0.1:41831/oauth/callback"}, "code", strings.Repeat("v", 43))
			if err == nil || !strings.Contains(err.Error(), tc.wantMarker) || !strings.Contains(err.Error(), "invalid_client") || strings.Contains(err.Error(), "must not escape") {
				t.Fatalf("error=%v", err)
			}
		})
	}
}
