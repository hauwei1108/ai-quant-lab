package dashboard

import (
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

// The browser tests serve the production bundle under frontend/contract/content-security-policy.txt.
// If the server policy changes, the file must change with it so CSP regressions (for example
// an ECharts tooltip that needs inline styles) are caught before release.
func TestContentSecurityPolicyContractMatchesServerHeader(t *testing.T) {
	contract, err := os.ReadFile(filepath.Join("..", "..", "frontend", "contract", "content-security-policy.txt"))
	if err != nil {
		t.Fatal(err)
	}
	recorder := httptest.NewRecorder()
	setSecurityHeaders(recorder)
	served := recorder.Header().Get("Content-Security-Policy")
	if served == "" {
		t.Fatal("server sends no Content-Security-Policy")
	}
	// A trailing line break from an editor is tolerated; any other difference is drift.
	if got := strings.TrimRight(string(contract), "\r\n"); got != served {
		t.Fatalf("frontend/contract/content-security-policy.txt drifted from setSecurityHeaders:\ncontract: %q\nserver:   %q", got, served)
	}
	if strings.Contains(served, "unsafe-inline") || strings.Contains(served, "unsafe-eval") {
		t.Fatalf("policy must not allow unsafe inline or eval: %q", served)
	}
}
