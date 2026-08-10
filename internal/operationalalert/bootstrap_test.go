package operationalalert

import (
	"context"
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
)

func TestGmailBootstrapWritesOnlyAuthorizationRequestBeforeCompleting(t *testing.T) {
	artifactPath := filepath.Join(t.TempDir(), "gmail-oauth-request.json")
	flow := &recordingBootstrapFlow{request: gmailalert.BootstrapRequest{AuthorizationURL: validAuthorizationURL("desktop-client")}}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	err := runGmailBootstrap(ctx, GmailBootstrapRequest{ClientID: "desktop-client", RequestArtifactPath: artifactPath}, func(string) (bootstrapFlow, error) { return flow, nil })
	if err != nil {
		t.Fatal(err)
	}
	data, err := os.ReadFile(artifactPath)
	if err != nil {
		t.Fatal(err)
	}
	content := string(data)
	if !flow.completed || !strings.Contains(content, "authorization_url") || !strings.Contains(content, "opaque-state") {
		t.Fatalf("completed=%v artifact=%s", flow.completed, content)
	}
	resultData, err := os.ReadFile(gmailBootstrapResultPath(artifactPath))
	if err != nil || string(resultData) != "{\"schema_version\":1,\"status\":\"completed\"}\n" {
		t.Fatalf("result=%s error=%v", resultData, err)
	}
	for _, forbidden := range []string{"refresh-token", "access-token", "fund.manager@example.test", "client-secret"} {
		if strings.Contains(content, forbidden) {
			t.Fatalf("artifact leaked %q: %s", forbidden, content)
		}
	}
}

func TestGmailBootstrapWritesOnlyDeidentifiedFailureClass(t *testing.T) {
	artifactPath := filepath.Join(t.TempDir(), "gmail-oauth-request.json")
	flow := &recordingBootstrapFlow{request: gmailalert.BootstrapRequest{AuthorizationURL: validAuthorizationURL("desktop-client")}, completeErr: gmailalert.ErrCredentialStore}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	err := runGmailBootstrap(ctx, GmailBootstrapRequest{ClientID: "desktop-client", RequestArtifactPath: artifactPath}, func(string) (bootstrapFlow, error) { return flow, nil })
	if err == nil {
		t.Fatal("bootstrap failure was accepted")
	}
	resultData, readErr := os.ReadFile(gmailBootstrapResultPath(artifactPath))
	if readErr != nil || string(resultData) != "{\"schema_version\":1,\"status\":\"failed\",\"failure_class\":\"credential_store\"}\n" {
		t.Fatalf("result=%s error=%v", resultData, readErr)
	}
	for _, forbidden := range []string{"refresh-token", "access-token", "fund.manager@example.test", "client-secret"} {
		if strings.Contains(string(resultData), forbidden) {
			t.Fatalf("result leaked %q", forbidden)
		}
	}
}

func TestGmailBootstrapFailsClosedBeforeOAuthWhenArtifactExistsOrContextHasNoDeadline(t *testing.T) {
	artifactPath := filepath.Join(t.TempDir(), "gmail-oauth-request.json")
	if err := os.WriteFile(artifactPath, []byte("existing"), 0o600); err != nil {
		t.Fatal(err)
	}
	flow := &recordingBootstrapFlow{}
	factory := func(string) (bootstrapFlow, error) { return flow, nil }
	if err := runGmailBootstrap(context.Background(), GmailBootstrapRequest{ClientID: "desktop-client", RequestArtifactPath: artifactPath}, factory); err == nil || flow.began {
		t.Fatalf("error=%v began=%v", err, flow.began)
	}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	if err := runGmailBootstrap(ctx, GmailBootstrapRequest{ClientID: "desktop-client", RequestArtifactPath: artifactPath}, factory); !errors.Is(err, os.ErrExist) || flow.began {
		t.Fatalf("error=%v began=%v", err, flow.began)
	}
}

func TestGmailBootstrapFailsClosedBeforeOAuthWhenArtifactDirectoryIsUnavailable(t *testing.T) {
	flow := &recordingBootstrapFlow{}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	err := runGmailBootstrap(ctx, GmailBootstrapRequest{ClientID: "desktop-client", RequestArtifactPath: filepath.Join(t.TempDir(), "missing", "gmail-oauth-request.json")}, func(string) (bootstrapFlow, error) { return flow, nil })
	if err == nil || flow.began {
		t.Fatalf("error=%v began=%v", err, flow.began)
	}
}

func TestGmailBootstrapRejectsAuthorizationURLWithUnexpectedData(t *testing.T) {
	artifactPath := filepath.Join(t.TempDir(), "gmail-oauth-request.json")
	flow := &recordingBootstrapFlow{request: gmailalert.BootstrapRequest{AuthorizationURL: validAuthorizationURL("desktop-client") + "&login_hint=fund.manager%40example.test"}}
	ctx, cancel := context.WithTimeout(context.Background(), time.Second)
	defer cancel()
	err := runGmailBootstrap(ctx, GmailBootstrapRequest{ClientID: "desktop-client", RequestArtifactPath: artifactPath}, func(string) (bootstrapFlow, error) { return flow, nil })
	if err == nil || flow.completed {
		t.Fatalf("error=%v completed=%v", err, flow.completed)
	}
	if _, statErr := os.Stat(artifactPath); !errors.Is(statErr, os.ErrNotExist) {
		t.Fatalf("artifact error=%v", statErr)
	}
}

func validAuthorizationURL(clientID string) string {
	return "https://accounts.google.com/o/oauth2/v2/auth?client_id=" + clientID + "&redirect_uri=http%3A%2F%2F127.0.0.1%3A41831%2Foauth%2Fcallback&response_type=code&scope=https%3A%2F%2Fwww.googleapis.com%2Fauth%2Fgmail.send+openid+email&state=opaque-state&code_challenge=opaque-challenge&code_challenge_method=S256&access_type=offline&prompt=consent"
}

type recordingBootstrapFlow struct {
	request     gmailalert.BootstrapRequest
	began       bool
	completed   bool
	completeErr error
}

func (f *recordingBootstrapFlow) Begin(context.Context) (gmailalert.BootstrapRequest, error) {
	f.began = true
	return f.request, nil
}

func (f *recordingBootstrapFlow) Complete(context.Context) error {
	f.completed = true
	return f.completeErr
}
