package operationalalert

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
	"github.com/hauwei1108/ai-quant-lab/internal/windowscredential"
)

const GmailBootstrapTimeout = 10 * time.Minute

type GmailBootstrapRequest struct {
	ClientID            string
	RequestArtifactPath string
}

type gmailBootstrapRequestArtifact struct {
	SchemaVersion    int    `json:"schema_version"`
	AuthorizationURL string `json:"authorization_url"`
}

type gmailBootstrapResultArtifact struct {
	SchemaVersion int    `json:"schema_version"`
	Status        string `json:"status"`
	FailureClass  string `json:"failure_class,omitempty"`
}

type bootstrapFlow interface {
	Begin(context.Context) (gmailalert.BootstrapRequest, error)
	Complete(context.Context) error
}

func BootstrapGmail(ctx context.Context, request GmailBootstrapRequest) error {
	return runGmailBootstrap(ctx, request, newGmailBootstrap)
}

func newGmailBootstrap(clientID string) (bootstrapFlow, error) {
	receiver, redirectURL, err := gmailalert.NewLoopbackReceiver()
	if err != nil {
		return nil, errors.New("OAuth loopback receiver is unavailable")
	}
	exchanger, err := gmailalert.NewHTTPAuthorizationCodeExchanger(DefaultHTTPClient())
	if err != nil {
		return nil, errors.New("OAuth code exchanger is unavailable")
	}
	bootstrap, err := gmailalert.NewBootstrap(
		gmailalert.BootstrapConfig{ClientID: clientID, RedirectURL: redirectURL},
		windowscredential.NewStore(CredentialTarget),
		receiver,
		exchanger,
		gmailalert.NewSecureGenerator(),
		gmailalert.NewSecureGenerator(),
	)
	if err != nil {
		return nil, errors.New("OAuth bootstrap is unavailable")
	}
	return bootstrap, nil
}

func runGmailBootstrap(ctx context.Context, request GmailBootstrapRequest, factory func(string) (bootstrapFlow, error)) error {
	if ctx == nil || factory == nil || request.ClientID == "" || request.RequestArtifactPath == "" || !filepath.IsAbs(request.RequestArtifactPath) {
		return errors.New("Gmail OAuth bootstrap request is incomplete")
	}
	if _, hasDeadline := ctx.Deadline(); !hasDeadline {
		return errors.New("Gmail OAuth bootstrap requires a context deadline")
	}
	if directory, err := os.Stat(filepath.Dir(request.RequestArtifactPath)); err != nil || !directory.IsDir() {
		return errors.New("Gmail OAuth request artifact directory is unavailable")
	}
	if _, err := os.Lstat(request.RequestArtifactPath); err == nil {
		return os.ErrExist
	} else if !errors.Is(err, os.ErrNotExist) {
		return errors.New("Gmail OAuth request artifact is unavailable")
	}
	resultPath := gmailBootstrapResultPath(request.RequestArtifactPath)
	if _, err := os.Lstat(resultPath); err == nil {
		return os.ErrExist
	} else if !errors.Is(err, os.ErrNotExist) {
		return errors.New("Gmail OAuth result artifact is unavailable")
	}
	flow, err := factory(request.ClientID)
	if err != nil || flow == nil {
		return errors.New("Gmail OAuth bootstrap is unavailable")
	}
	authorization, err := flow.Begin(ctx)
	if err != nil || !safeAuthorizationURL(authorization.AuthorizationURL, request.ClientID) {
		return errors.New("Gmail OAuth authorization request is unavailable")
	}
	if err = writeGmailBootstrapArtifact(request.RequestArtifactPath, authorization.AuthorizationURL); err != nil {
		return err
	}
	if err = flow.Complete(ctx); err != nil {
		_ = writeGmailBootstrapResultArtifact(resultPath, "failed", classifyGmailBootstrapFailure(err))
		return errors.New("Gmail OAuth bootstrap did not complete")
	}
	if err = writeGmailBootstrapResultArtifact(resultPath, "completed", ""); err != nil {
		return err
	}
	return nil
}

func gmailBootstrapResultPath(requestPath string) string {
	extension := filepath.Ext(requestPath)
	return strings.TrimSuffix(requestPath, extension) + ".result.json"
}

func classifyGmailBootstrapFailure(err error) string {
	var statusError gmailalert.HTTPStatusError
	switch {
	case errors.Is(err, context.DeadlineExceeded), errors.Is(err, context.Canceled):
		return "callback_timeout_or_canceled"
	case errors.Is(err, gmailalert.ErrScopeDrift):
		return "scope_drift"
	case errors.Is(err, gmailalert.ErrCredentialMissing):
		return "credential_missing"
	case errors.Is(err, gmailalert.ErrRecipientMismatch):
		return "identity_mismatch"
	case errors.Is(err, gmailalert.ErrCredentialStore):
		return "credential_store"
	case errors.As(err, &statusError):
		suffix := ""
		if statusError.ProviderClass != "" {
			suffix = "_" + statusError.ProviderClass
		}
		if strings.Contains(err.Error(), "OAuth token endpoint") {
			return fmt.Sprintf("token_endpoint_http_%d%s", statusError.Code, suffix)
		}
		if strings.Contains(err.Error(), "OAuth userinfo endpoint") {
			return fmt.Sprintf("userinfo_endpoint_http_%d%s", statusError.Code, suffix)
		}
		return fmt.Sprintf("oauth_http_%d%s", statusError.Code, suffix)
	default:
		return "oauth_exchange_or_callback"
	}
}

func safeAuthorizationURL(raw, clientID string) bool {
	parsed, err := url.Parse(raw)
	if err != nil || parsed.Scheme != "https" || parsed.Host != "accounts.google.com" || parsed.Path != "/o/oauth2/v2/auth" {
		return false
	}
	query, err := url.ParseQuery(parsed.RawQuery)
	if err != nil {
		return false
	}
	allowed := map[string]bool{"client_id": true, "redirect_uri": true, "response_type": true, "scope": true, "state": true, "code_challenge": true, "code_challenge_method": true, "access_type": true, "prompt": true}
	if len(query) != len(allowed) {
		return false
	}
	for key, values := range query {
		if !allowed[key] || len(values) != 1 {
			return false
		}
	}
	redirect, err := url.Parse(query.Get("redirect_uri"))
	if err != nil || redirect.Scheme != "http" || redirect.Hostname() != "127.0.0.1" || redirect.Path != "/oauth/callback" || redirect.RawQuery != "" || redirect.Fragment != "" {
		return false
	}
	return query.Get("client_id") == clientID && query.Get("response_type") == "code" && query.Get("scope") == strings.Join(gmailalert.RequiredScopes(), " ") && query.Get("state") != "" && query.Get("code_challenge") != "" && query.Get("code_challenge_method") == "S256" && query.Get("access_type") == "offline" && query.Get("prompt") == "consent"
}

func writeGmailBootstrapArtifact(path, authorizationURL string) error {
	data, err := json.Marshal(gmailBootstrapRequestArtifact{SchemaVersion: 1, AuthorizationURL: authorizationURL})
	if err != nil {
		return errors.New("Gmail OAuth request artifact is unavailable")
	}
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, writeErr := file.Write(append(data, '\n'))
	closeErr := file.Close()
	if writeErr != nil || closeErr != nil {
		return errors.New("Gmail OAuth request artifact is unavailable")
	}
	return nil
}

func writeGmailBootstrapResultArtifact(path, status, failureClass string) error {
	data, err := json.Marshal(gmailBootstrapResultArtifact{SchemaVersion: 1, Status: status, FailureClass: failureClass})
	if err != nil {
		return errors.New("Gmail OAuth result artifact is unavailable")
	}
	file, err := os.OpenFile(path, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return err
	}
	_, writeErr := file.Write(append(data, '\n'))
	closeErr := file.Close()
	if writeErr != nil || closeErr != nil {
		return errors.New("Gmail OAuth result artifact is unavailable")
	}
	return nil
}
