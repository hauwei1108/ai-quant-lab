// Package alertdelivery 提供 Go Runtime 與 Gmail Adapter 之間的最小告警投遞 seam。
package alertdelivery

import (
	"context"
	"errors"
)

var ErrDeliveryOutcomeUnknown = errors.New("alert delivery outcome is unknown")

type Alert struct {
	ID                 string
	Payload            []byte
	ReportGateVerified bool
}

// ProviderReceipt only crosses the delivery seam. The Runtime converts these
// identifiers to hashes before append-only persistence in alertstore.
type ProviderReceipt struct {
	MessageID string
	ThreadID  string
}

type Transport interface {
	Send(context.Context, Alert) (ProviderReceipt, error)
}
