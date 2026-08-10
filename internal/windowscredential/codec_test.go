package windowscredential

import (
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
)

func TestCredentialCodecRoundTripContainsNoAccessTokenField(t *testing.T) {
	want := gmailalert.Credential{ClientID: "desktop-client", RefreshToken: "refresh-token", RecipientAlias: gmailalert.RecipientAliasFundManager, RecipientAddress: "fund.manager@example.test", GrantedScopes: gmailalert.RequiredScopes()}
	blob, err := encodeCredential(want)
	if err != nil {
		t.Fatal(err)
	}
	if strings.Contains(string(blob), "AccessToken") || strings.Contains(string(blob), "access_token") {
		t.Fatalf("credential blob persisted an access-token field: %s", blob)
	}
	got, err := decodeCredential(blob)
	if err != nil || got.ClientID != want.ClientID || got.RefreshToken != want.RefreshToken || got.RecipientAddress != want.RecipientAddress {
		t.Fatalf("credential=%+v err=%v", got, err)
	}
}

func TestCredentialCodecRejectsMalformedOversizedAndHeaderInjection(t *testing.T) {
	for _, credential := range []gmailalert.Credential{
		{},
		{ClientID: "client", RefreshToken: strings.Repeat("r", maxCredentialBlobSize), RecipientAlias: gmailalert.RecipientAliasFundManager, RecipientAddress: "fund.manager@example.test", GrantedScopes: gmailalert.RequiredScopes()},
		{ClientID: "client", RefreshToken: "refresh", RecipientAlias: gmailalert.RecipientAliasFundManager, RecipientAddress: "victim@example.test\r\nBcc:other@example.test", GrantedScopes: gmailalert.RequiredScopes()},
	} {
		if _, err := encodeCredential(credential); err == nil {
			t.Fatalf("credential unexpectedly accepted: %+v", credential)
		}
	}
}
