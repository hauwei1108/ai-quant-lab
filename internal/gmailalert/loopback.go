package gmailalert

import (
	"context"
	"errors"
	"fmt"
	"net"
	"net/http"
	"sync"
)

// LoopbackReceiver binds before the authorization URL is shown, eliminating a
// callback race. It accepts exactly one callback on 127.0.0.1.
type LoopbackReceiver struct {
	listener net.Listener
	path     string
	once     sync.Once
}

func NewLoopbackReceiver() (*LoopbackReceiver, string, error) {
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		return nil, "", err
	}
	receiver := &LoopbackReceiver{listener: listener, path: "/oauth/callback"}
	return receiver, fmt.Sprintf("http://127.0.0.1:%d%s", listener.Addr().(*net.TCPAddr).Port, receiver.path), nil
}

func (r *LoopbackReceiver) Receive(ctx context.Context, expectedState string) (string, error) {
	if r == nil || r.listener == nil || expectedState == "" {
		return "", ErrCallbackStateMismatch
	}
	type result struct {
		code string
		err  error
	}
	resultChannel := make(chan result, 1)
	server := &http.Server{Handler: http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if request.URL.Path != r.path || request.URL.Query().Get("state") != expectedState || request.URL.Query().Get("code") == "" {
			http.Error(writer, "OAuth callback rejected", http.StatusBadRequest)
			select {
			case resultChannel <- result{err: ErrCallbackStateMismatch}:
			default:
			}
			return
		}
		writer.Header().Set("Content-Type", "text/plain; charset=utf-8")
		_, _ = writer.Write([]byte("AI Quant Lab Gmail authorization completed. You may close this window."))
		select {
		case resultChannel <- result{code: request.URL.Query().Get("code")}:
		default:
		}
	})}
	serveError := make(chan error, 1)
	r.once.Do(func() {
		go func() {
			if err := server.Serve(r.listener); err != nil && !errors.Is(err, http.ErrServerClosed) {
				serveError <- err
			}
		}()
	})
	defer server.Close()
	select {
	case <-ctx.Done():
		return "", ctx.Err()
	case err := <-serveError:
		return "", err
	case value := <-resultChannel:
		return value.code, value.err
	}
}
