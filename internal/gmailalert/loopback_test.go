package gmailalert

import (
	"context"
	"io"
	"net/http"
	"testing"
	"time"
)

func TestLoopbackReceiverAcceptsOneMatchingState(t *testing.T) {
	receiver, redirectURL, err := NewLoopbackReceiver()
	if err != nil {
		t.Fatal(err)
	}
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	result := make(chan struct {
		code string
		err  error
	}, 1)
	go func() {
		code, receiveErr := receiver.Receive(ctx, "expected-state")
		result <- struct {
			code string
			err  error
		}{code: code, err: receiveErr}
	}()
	response, err := http.Get(redirectURL + "?state=expected-state&code=authorization-code")
	if err != nil {
		t.Fatal(err)
	}
	_, _ = io.Copy(io.Discard, response.Body)
	_ = response.Body.Close()
	got := <-result
	if response.StatusCode != http.StatusOK || got.err != nil || got.code != "authorization-code" {
		t.Fatalf("status=%d code=%q err=%v", response.StatusCode, got.code, got.err)
	}
}
