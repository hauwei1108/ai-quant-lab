package papercontrol

import (
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestParseDashboardReadAcceptsOnlyFixedRoutesAndKeys(t *testing.T) {
	for argument, want := range map[string]string{
		"/status":                                            "/status",
		"/history/trades:range=all:limit=50":                 "/history/trades?limit=50&range=all",
		"/history/day:trading_date=2026-10-30":               "/history/day?trading_date=2026-10-30",
		"/paper/session:trading_date=2026-10-30:session=day": "/paper/session?session=day&trading_date=2026-10-30",
	} {
		got, part, err := parseDashboardRead(argument)
		if err != nil || got != want || part != -1 {
			t.Fatalf("%s = %q, %v; want %q", argument, got, err, want)
		}
	}
	for _, argument := range []string{
		"", "/", "status", "/auth/google", "/healthz", "/history", "/history/trades/../status",
		"/status:range=all", "/history/trades:range", "/history/trades:range=all:range=week",
		"/history/trades:secret=x", "/history/day:part=-1", "/history/day:part=01", "/history/day:part=1:part=2", "/history/day:part=99999", "/history/trades:range=" + strings.Repeat("a", 65), "/history/trades:range=a/b",
	} {
		if _, _, err := parseDashboardRead(argument); !isFailure(err, "argument_invalid") {
			t.Fatalf("%q accepted: %v", argument, err)
		}
	}
}

func TestParseDashboardReadTakesThePartOutOfTheQuery(t *testing.T) {
	target, part, err := parseDashboardRead("/history/day:trading_date=2026-10-30:part=2")
	if err != nil || target != "/history/day?trading_date=2026-10-30" || part != 2 {
		t.Fatalf("= %q, %d, %v", target, part, err)
	}
}

func TestDashboardReadSendsOneGetAndSplitsALargeBodyIntoParts(t *testing.T) {
	directory, err := os.MkdirTemp("", "dr")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(directory)
	socket := filepath.Join(directory, "s.sock")
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	var methods []string
	large := []byte(`{"trades":"` + strings.Repeat("中", dashboardReadMaxBody/2) + `"}`)
	server := &http.Server{Handler: http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		methods = append(methods, request.Method+" "+request.URL.RequestURI())
		if request.URL.Path == "/history/trades" {
			_, _ = writer.Write(large)
			return
		}
		_, _ = writer.Write([]byte(`{"schema_version":2}`))
	})}
	go server.Serve(listener)
	defer server.Close()

	result, err := dashboardReadSocket(context.Background(), socket, "/status", -1)
	if err != nil {
		t.Fatal(err)
	}
	encoded, _ := json.Marshal(result)
	if string(encoded) != `{"body":{"schema_version":2},"http_status":200,"path":"/status","status":"ok"}` {
		t.Fatalf("result = %s", encoded)
	}
	// A large body: its size and parts first, then each part; the parts join to the body.
	result, err = dashboardReadSocket(context.Background(), socket, "/history/trades?range=all", -1)
	summary, _ := result.(map[string]any)
	if err != nil || summary["status"] != "parts" || summary["parts"] != 3 || summary["bytes"] != len(large) || summary["base64"] != nil {
		t.Fatalf("large body = %v, %v", result, err)
	}
	var joined []byte
	for part := 0; part < 3; part++ {
		result, err = dashboardReadSocket(context.Background(), socket, "/history/trades?range=all", part)
		piece, _ := result.(map[string]any)
		decoded, decodeErr := base64.StdEncoding.DecodeString(fmt.Sprint(piece["base64"]))
		if err != nil || decodeErr != nil || piece["part"] != part || piece["sha256"] != summary["sha256"] {
			t.Fatalf("part %d = %v, %v", part, result, err)
		}
		if encoded, _ := json.Marshal(piece); len(encoded) > 24_000 {
			t.Fatalf("part %d is %d bytes, over the Run Command output", part, len(encoded))
		}
		joined = append(joined, decoded...)
	}
	if string(joined) != string(large) {
		t.Fatal("the parts do not join to the body")
	}
	if _, err = dashboardReadSocket(context.Background(), socket, "/history/trades?range=all", 3); !isFailure(err, "argument_invalid") {
		t.Fatalf("part past the end: %v", err)
	}
	if !strings.HasPrefix(strings.Join(methods, ","), "GET /status,GET /history/trades?range=all") {
		t.Fatalf("requests = %v", methods)
	}
	if _, err = dashboardReadSocket(context.Background(), filepath.Join(directory, "missing.sock"), "/status", -1); !isFailure(err, "dashboard_read_unavailable") {
		t.Fatalf("missing socket: %v", err)
	}
	// The socket directory is writable from the Paper container: a symlink in
	// the socket's place is never followed, and a file is never dialed.
	link := filepath.Join(directory, "link.sock")
	if err := os.Symlink(socket, link); err != nil {
		t.Fatal(err)
	}
	plain := filepath.Join(directory, "plain.sock")
	if err := os.WriteFile(plain, nil, 0o600); err != nil {
		t.Fatal(err)
	}
	before := len(methods)
	for _, path := range []string{link, plain} {
		if _, err = dashboardReadSocket(context.Background(), path, "/status", -1); !isFailure(err, "dashboard_read_unavailable") {
			t.Fatalf("%s: %v", path, err)
		}
	}
	if len(methods) != before {
		t.Fatalf("followed a symlink: %v", methods[before:])
	}
}

func TestDashboardReadRejectsBeforeConnecting(t *testing.T) {
	directory, err := os.MkdirTemp("", "dr")
	if err != nil {
		t.Fatal(err)
	}
	defer os.RemoveAll(directory)
	socket := filepath.Join(directory, "paper", paperReadAPIDirectory, paperReadAPISocket)
	if err := os.MkdirAll(filepath.Dir(socket), 0o700); err != nil {
		t.Fatal(err)
	}
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Fatal(err)
	}
	requests := 0
	server := &http.Server{Handler: http.HandlerFunc(func(writer http.ResponseWriter, _ *http.Request) {
		requests++
		_, _ = writer.Write([]byte(`{}`))
	})}
	go server.Serve(listener)
	defer server.Close()
	controller := &Controller{cfg: Config{Root: directory}}
	for _, argument := range []string{"/auth/google", "/history/trades:secret=x", "/status:part=x"} {
		if _, err := controller.dashboardRead(context.Background(), argument); !isFailure(err, "argument_invalid") {
			t.Fatalf("%q: %v", argument, err)
		}
	}
	if _, err := controller.dashboardRead(context.Background(), "/status"); err != nil {
		t.Fatal(err)
	}
	if requests != 1 {
		t.Fatalf("requests = %d, want only the allowed one", requests)
	}
}

func isFailure(err error, code string) bool {
	var failure *Failure
	return errors.As(err, &failure) && failure.Code == code
}
