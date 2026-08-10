package gmailalert

import (
	"bytes"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"net/http"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

const gmailSendEndpoint = "https://gmail.googleapis.com/gmail/v1/users/me/messages/send"

// HTTPStatusError classifies provider failures without retaining Gmail bodies.
// The adapter never retries; callers receive the error exactly once.
type HTTPStatusError struct {
	Code          int
	ProviderClass string
}

// GmailAPISender is the production Provider Adapter. It accepts only the
// already-authorized request from Adapter; it owns no credentials or recipients.
type GmailAPISender struct{ client *http.Client }

func NewGmailAPISender(client *http.Client) (*GmailAPISender, error) {
	if client == nil {
		return nil, errors.New("Gmail HTTP client is required")
	}
	return &GmailAPISender{client: client}, nil
}
func (s *GmailAPISender) Send(ctx context.Context, request SendRequest) (SendResult, error) {
	if s == nil || s.client == nil || request.AccessToken == "" || request.RecipientAddress == "" || strings.ContainsAny(request.RecipientAddress, "\r\n") || request.AlertID == "" || len(request.Payload) == 0 {
		return SendResult{}, errors.New("Gmail send request is incomplete")
	}
	mime := "To: " + request.RecipientAddress + "\r\nSubject: AI Quant Lab 異常告警\r\nContent-Type: text/plain; charset=utf-8\r\n\r\n" + string(request.Payload)
	body, err := json.Marshal(map[string]string{"raw": base64.RawURLEncoding.EncodeToString([]byte(mime))})
	if err != nil {
		return SendResult{}, err
	}
	httpRequest, err := http.NewRequestWithContext(ctx, http.MethodPost, gmailSendEndpoint, bytes.NewReader(body))
	if err != nil {
		return SendResult{}, err
	}
	httpRequest.Header.Set("Authorization", "Bearer "+request.AccessToken)
	httpRequest.Header.Set("Content-Type", "application/json")
	response, err := s.client.Do(httpRequest)
	if err != nil {
		return SendResult{}, err
	}
	defer response.Body.Close()
	if response.StatusCode < http.StatusOK || response.StatusCode >= http.StatusMultipleChoices {
		if response.StatusCode == http.StatusTooManyRequests || response.StatusCode >= http.StatusInternalServerError {
			return SendResult{}, alertdelivery.ErrDeliveryOutcomeUnknown
		}
		return SendResult{}, HTTPStatusError{Code: response.StatusCode}
	}
	var result struct {
		ID       string `json:"id"`
		ThreadID string `json:"threadId"`
	}
	if err = json.NewDecoder(response.Body).Decode(&result); err != nil {
		return SendResult{}, alertdelivery.ErrDeliveryOutcomeUnknown
	}
	if result.ID == "" || result.ThreadID == "" {
		return SendResult{}, alertdelivery.ErrDeliveryOutcomeUnknown
	}
	return SendResult{MessageID: result.ID, ThreadID: result.ThreadID}, nil
}

// Error deliberately omits request/response content, preventing token, recipient
// and provider-body disclosure through logs or receipts.
func (e HTTPStatusError) Error() string {
	if e.ProviderClass != "" {
		return fmt.Sprintf("Gmail HTTP status %d (%s)", e.Code, e.ProviderClass)
	}
	return fmt.Sprintf("Gmail HTTP status %d", e.Code)
}
func (e HTTPStatusError) Is(target error) bool {
	value, ok := target.(HTTPStatusError)
	return ok && value.Code == e.Code
}
