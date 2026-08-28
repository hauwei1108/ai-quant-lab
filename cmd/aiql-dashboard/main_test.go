package main

import (
	"strings"
	"testing"
)

func TestLoadGoogleOAuthSecretFromStdin(t *testing.T) {
	t.Setenv("AIQL_DASHBOARD_GOOGLE_OAUTH_FROM_STDIN", "true")
	secret, err := loadGoogleOAuthSecret(strings.NewReader(`{"google_client_id":"client-id","google_client_secret":"client-secret","allowed_email":"owner@example.com"}`))
	if err != nil {
		t.Fatal(err)
	}
	if secret.GoogleClientID != "client-id" || secret.GoogleClientSecret != "client-secret" || secret.AllowedEmail != "owner@example.com" {
		t.Fatalf("secret metadata=%+v", secret)
	}
}

func TestLoadGoogleOAuthSecretRejectsMalformedStdin(t *testing.T) {
	t.Setenv("AIQL_DASHBOARD_GOOGLE_OAUTH_FROM_STDIN", "true")
	if _, err := loadGoogleOAuthSecret(strings.NewReader(`{"google_client_id":"only-id"}`)); err == nil {
		t.Fatal("malformed OAuth secret was accepted")
	}
}

func TestLoadGoogleOAuthSecretUsesEnvironmentOnlyWhenStdinModeDisabled(t *testing.T) {
	t.Setenv("AIQL_DASHBOARD_GOOGLE_OAUTH_FROM_STDIN", "false")
	t.Setenv("AIQL_DASHBOARD_GOOGLE_CLIENT_ID", "env-id")
	t.Setenv("AIQL_DASHBOARD_GOOGLE_CLIENT_SECRET", "env-secret")
	t.Setenv("AIQL_DASHBOARD_ALLOWED_EMAIL", "env@example.com")
	secret, err := loadGoogleOAuthSecret(strings.NewReader("not-json"))
	if err != nil || secret.GoogleClientID != "env-id" || secret.GoogleClientSecret != "env-secret" || secret.AllowedEmail != "env@example.com" {
		t.Fatalf("environment OAuth secret=%+v err=%v", secret, err)
	}
}
