package main

import (
	"strings"
	"testing"
)

func TestLoadAccessConfigurationFromStdin(t *testing.T) {
	access, err := loadAccessConfiguration(strings.NewReader(`{"team_domain":"team.cloudflareaccess.com","audience":"aud","allowed_email":"owner@example.com"}`))
	if err != nil {
		t.Fatal(err)
	}
	if access.TeamDomain != "team.cloudflareaccess.com" || access.Audience != "aud" || access.AllowedEmail != "owner@example.com" {
		t.Fatalf("access=%+v", access)
	}
}

func TestLoadAccessConfigurationRejectsMalformedStdin(t *testing.T) {
	for _, input := range []string{`{"team_domain":"team.cloudflareaccess.com"}`, "not-json", ""} {
		if _, err := loadAccessConfiguration(strings.NewReader(input)); err == nil {
			t.Fatalf("malformed access configuration %q was accepted", input)
		}
	}
}
