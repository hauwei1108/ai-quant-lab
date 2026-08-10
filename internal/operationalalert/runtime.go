// Package operationalalert is the composition root for the native Go Gmail
// alert path. Windows Service code depends on this package, not provider details.
package operationalalert

import (
	"errors"
	"net/http"
	"path/filepath"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
	"github.com/hauwei1108/ai-quant-lab/internal/alertoutbox"
	"github.com/hauwei1108/ai-quant-lab/internal/gmailalert"
	"github.com/hauwei1108/ai-quant-lab/internal/windowscredential"
)

const CredentialTarget = "AIQuantLab/GmailAlert/v1"

type Config struct {
	OutboxRoot  string
	ReceiptRoot string
	DedupPath   string
	HTTPClient  *http.Client
}

func Build(config Config) (*alertoutbox.Dispatcher, error) {
	if !filepath.IsAbs(config.OutboxRoot) || !filepath.IsAbs(config.ReceiptRoot) || !filepath.IsAbs(config.DedupPath) || config.HTTPClient == nil || config.HTTPClient.Timeout <= 0 {
		return nil, errors.New("operational Gmail alert config is incomplete")
	}
	store := windowscredential.NewStore(CredentialTarget)
	tokens, err := gmailalert.NewOAuthTokenRefresher(config.HTTPClient)
	if err != nil {
		return nil, err
	}
	sender, err := gmailalert.NewGmailAPISender(config.HTTPClient)
	if err != nil {
		return nil, err
	}
	adapter, err := gmailalert.NewAdapter(store, tokens, sender)
	if err != nil {
		return nil, err
	}
	dedup, err := alertdelivery.NewPersistentDeduplicator(config.DedupPath)
	if err != nil {
		return nil, err
	}
	delivery, err := alertdelivery.New(adapter, dedup, wallClock{})
	if err != nil {
		return nil, err
	}
	return alertoutbox.NewDispatcher(delivery, wallClock{}, config.OutboxRoot, config.ReceiptRoot)
}

func DefaultHTTPClient() *http.Client { return &http.Client{Timeout: 30 * time.Second} }

type wallClock struct{}

func (wallClock) Now() time.Time { return time.Now() }
