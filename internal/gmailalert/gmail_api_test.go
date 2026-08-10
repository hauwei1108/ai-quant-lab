package gmailalert

import (
	"context"
	"encoding/base64"
	"errors"
	"io"
	"net/http"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/alertdelivery"
)

func TestGmailAPISenderPostsDeidentifiedMessageAndReturnsProviderIDs(t *testing.T) {
	transport := roundTripFunc(func(request *http.Request) (*http.Response, error) {
		if request.Method != http.MethodPost || request.URL.String() != gmailSendEndpoint || request.Header.Get("Authorization") != "Bearer access-token" {
			t.Fatalf("request=%s %s authorization=%q", request.Method, request.URL, request.Header.Get("Authorization"))
		}
		body, err := io.ReadAll(request.Body)
		if err != nil {
			t.Fatal(err)
		}
		if strings.Contains(string(body), "fund.manager@example.test") || strings.Contains(string(body), "deidentified major anomaly") {
			t.Fatal("Gmail JSON must carry only base64 raw MIME")
		}
		decoded, err := base64.RawURLEncoding.DecodeString(rawMessage(t, body))
		if err != nil {
			t.Fatal(err)
		}
		if !strings.Contains(string(decoded), "To: fund.manager@example.test") || !strings.Contains(string(decoded), "deidentified major anomaly") {
			t.Fatalf("MIME=%s", decoded)
		}
		return &http.Response{StatusCode: http.StatusOK, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(`{"id":"message-1","threadId":"thread-1"}`))}, nil
	})
	sender, err := NewGmailAPISender(&http.Client{Transport: transport})
	if err != nil {
		t.Fatal(err)
	}
	result, err := sender.Send(context.Background(), SendRequest{AccessToken: "access-token", RecipientAddress: "fund.manager@example.test", AlertID: "major-anomaly", Payload: []byte("deidentified major anomaly")})
	if err != nil || result != (SendResult{MessageID: "message-1", ThreadID: "thread-1"}) {
		t.Fatalf("result=%+v err=%v", result, err)
	}
}

func TestGmailAPISenderTreatsAmbiguousProviderResultsAsUnknown(t *testing.T) {
	for _, tc := range []struct {
		name   string
		status int
		body   string
	}{
		{name: "rate limited", status: http.StatusTooManyRequests, body: `{}`},
		{name: "server error", status: http.StatusServiceUnavailable, body: `{}`},
		{name: "accepted malformed", status: http.StatusOK, body: `{}`},
	} {
		t.Run(tc.name, func(t *testing.T) {
			sender, err := NewGmailAPISender(&http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
				return &http.Response{StatusCode: tc.status, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(tc.body))}, nil
			})})
			if err != nil {
				t.Fatal(err)
			}
			_, err = sender.Send(context.Background(), SendRequest{AccessToken: "access", RecipientAddress: "fund.manager@example.test", AlertID: "major-anomaly", Payload: []byte("deidentified")})
			if !errors.Is(err, alertdelivery.ErrDeliveryOutcomeUnknown) {
				t.Fatalf("error=%v", err)
			}
		})
	}
}

func TestGmailAPISenderRejectsRecipientHeaderInjectionBeforeHTTP(t *testing.T) {
	calls := 0
	sender, err := NewGmailAPISender(&http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
		calls++
		return nil, errors.New("must not be called")
	})})
	if err != nil {
		t.Fatal(err)
	}
	_, err = sender.Send(context.Background(), SendRequest{AccessToken: "access", RecipientAddress: "victim@example.test\r\nBcc: other@example.test", AlertID: "major-anomaly", Payload: []byte("deidentified")})
	if err == nil || calls != 0 {
		t.Fatalf("error=%v calls=%d", err, calls)
	}
}

func TestGmailAPISenderClassifies4xxWithoutBodyDisclosure(t *testing.T) {
	sender, err := NewGmailAPISender(&http.Client{Transport: roundTripFunc(func(*http.Request) (*http.Response, error) {
		return &http.Response{StatusCode: http.StatusUnauthorized, Header: make(http.Header), Body: io.NopCloser(strings.NewReader(`sensitive provider body`))}, nil
	})})
	if err != nil {
		t.Fatal(err)
	}
	_, err = sender.Send(context.Background(), SendRequest{AccessToken: "access", RecipientAddress: "fund.manager@example.test", AlertID: "major-anomaly", Payload: []byte("deidentified")})
	status, ok := err.(HTTPStatusError)
	if !ok || status.Code != http.StatusUnauthorized || strings.Contains(err.Error(), "sensitive") {
		t.Fatalf("error=%v", err)
	}
}

func rawMessage(t *testing.T, body []byte) string {
	t.Helper()
	const marker = `"raw":"`
	text := string(body)
	start := strings.Index(text, marker)
	if start < 0 {
		t.Fatalf("raw payload not found: %s", text)
	}
	value := text[start+len(marker):]
	end := strings.Index(value, `"`)
	if end < 0 {
		t.Fatalf("raw payload incomplete: %s", text)
	}
	return value[:end]
}

type roundTripFunc func(*http.Request) (*http.Response, error)

func (f roundTripFunc) RoundTrip(request *http.Request) (*http.Response, error) { return f(request) }
