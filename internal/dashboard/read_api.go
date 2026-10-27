package dashboard

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"os"
	"time"
)

// The Runtime store has one owner, the Paper container
// (workspace/plans/2026-10-27-storage-single-owner.md). The read model below
// runs there and answers the same GET-only routes over a Unix socket; the
// Dashboard container only authenticates, serves the page and forwards /api/*.

// readAPIConcurrency bounds the requests the owner serves at once; more are
// refused with 503 instead of queuing inside the trading container.
const readAPIConcurrency = 4

// readAPIResponseLimit bounds one forwarded response body.
const readAPIResponseLimit = 32 << 20

// NewReadAPI is the owner-side handler: /healthz reports whether the store is
// readable, every other path is the Dashboard API (Handler) without its /api
// prefix.
func NewReadAPI(query DashboardReadModel) http.Handler {
	api := Handler(query)
	slots := make(chan struct{}, readAPIConcurrency)
	return http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodGet {
			writer.Header().Set("Allow", http.MethodGet)
			writeError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		select {
		case slots <- struct{}{}:
			defer func() { <-slots }()
		default:
			writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
			return
		}
		if request.URL.Path == "/healthz" {
			dataSource := "available"
			if status, ok := query.(DataSourceStatus); ok && !status.DataSourceAvailable(request.Context()) {
				dataSource = "unavailable"
			}
			writeJSON(writer, http.StatusOK, map[string]any{"data_source": dataSource})
			return
		}
		api.ServeHTTP(writer, request)
	})
}

// ServeReadAPI serves handler on a Unix socket until ctx ends. A stale socket
// left by a previous process is replaced; any other file at the path is not.
func ServeReadAPI(ctx context.Context, socketPath string, handler http.Handler) error {
	if info, err := os.Lstat(socketPath); err == nil {
		if info.Mode()&os.ModeSocket == 0 {
			return fmt.Errorf("read API path is not a socket")
		}
		if err = os.Remove(socketPath); err != nil {
			return err
		}
	} else if !errors.Is(err, os.ErrNotExist) {
		return err
	}
	listener, err := net.Listen("unix", socketPath)
	if err != nil {
		return err
	}
	defer os.Remove(socketPath)
	if err = os.Chmod(socketPath, 0o660); err != nil {
		listener.Close()
		return err
	}
	server := &http.Server{Handler: handler, ReadHeaderTimeout: 5 * time.Second, ReadTimeout: 10 * time.Second, WriteTimeout: 15 * time.Second, IdleTimeout: 60 * time.Second}
	go func() {
		<-ctx.Done()
		shutdown, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = server.Shutdown(shutdown)
	}()
	if err = server.Serve(listener); err != nil && !errors.Is(err, http.ErrServerClosed) {
		return err
	}
	return nil
}

// RemoteReadAPI is the Dashboard-side adapter: it forwards each API request to
// the owner's socket and returns the owner's status and body unchanged. The one
// exception is the Development research summary, which the owner does not
// read (Research and Paper do not mix): it is filled in here from the
// Dashboard's own read-only research mount.
type RemoteReadAPI struct {
	client       *http.Client
	mode         Mode
	researchPath string
}

func NewRemoteReadAPI(socketPath string, mode Mode, researchPath string) (*RemoteReadAPI, error) {
	if socketPath == "" || mode != ModePaper && mode != ModeLive {
		return nil, ErrInvalidConfig
	}
	transport := &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			var dialer net.Dialer
			return dialer.DialContext(ctx, "unix", socketPath)
		},
		MaxIdleConns:          4,
		IdleConnTimeout:       30 * time.Second,
		ResponseHeaderTimeout: 12 * time.Second,
	}
	return &RemoteReadAPI{client: &http.Client{Transport: transport, Timeout: 14 * time.Second}, mode: mode, researchPath: researchPath}, nil
}

func (r *RemoteReadAPI) ServeHTTP(writer http.ResponseWriter, request *http.Request) {
	if request.Method != http.MethodGet {
		writer.Header().Set("Allow", http.MethodGet)
		writeError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
		return
	}
	if request.URL.Path == "/healthz" {
		writeError(writer, http.StatusNotFound, "not_found")
		return
	}
	status, body, err := r.get(request.Context(), request.URL.RequestURI())
	if err != nil {
		code, value := http.StatusServiceUnavailable, "dashboard_unavailable"
		if errors.Is(err, context.DeadlineExceeded) {
			code, value = http.StatusGatewayTimeout, "request_timeout"
		}
		writeError(writer, code, value)
		return
	}
	if request.URL.Path == "/history/strategies" && status == http.StatusOK {
		if body, err = r.withResearch(request.Context(), body); err != nil {
			writeError(writer, http.StatusServiceUnavailable, "dashboard_unavailable")
			return
		}
	}
	writer.Header().Set("Content-Type", "application/json; charset=utf-8")
	writer.Header().Set("Cache-Control", "no-store")
	writer.WriteHeader(status)
	_, _ = writer.Write(body)
}

// DataSourceAvailable is true when the owner answers and can read its store.
func (r *RemoteReadAPI) DataSourceAvailable(ctx context.Context) bool {
	ctx, cancel := context.WithTimeout(ctx, 3*time.Second)
	defer cancel()
	status, body, err := r.get(ctx, "/healthz")
	if err != nil || status != http.StatusOK {
		return false
	}
	var value struct {
		DataSource string `json:"data_source"`
	}
	return json.Unmarshal(body, &value) == nil && value.DataSource == "available"
}

func (r *RemoteReadAPI) get(ctx context.Context, uri string) (int, []byte, error) {
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://read-api"+uri, nil)
	if err != nil {
		return 0, nil, err
	}
	response, err := r.client.Do(request)
	if err != nil {
		return 0, nil, err
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, readAPIResponseLimit+1))
	if err != nil {
		return 0, nil, err
	}
	if len(body) > readAPIResponseLimit || !json.Valid(body) {
		return 0, nil, ErrDatabaseUnavailable
	}
	return response.StatusCode, body, nil
}

func (r *RemoteReadAPI) withResearch(ctx context.Context, body []byte) ([]byte, error) {
	var value map[string]json.RawMessage
	decoder := json.NewDecoder(bytes.NewReader(body))
	decoder.UseNumber()
	if err := decoder.Decode(&value); err != nil {
		return nil, err
	}
	research, err := json.Marshal(readResearchTrials(ctx, r.mode, r.researchPath))
	if err != nil {
		return nil, err
	}
	value["research"] = research
	var out bytes.Buffer
	if err = json.NewEncoder(&out).Encode(value); err != nil {
		return nil, err
	}
	return out.Bytes(), nil
}
