package hosttool

import (
	"bufio"
	"context"
	"encoding/base64"
	"errors"
	"io"
	"net"
	"strings"
	"testing"
)

func TestClientUsesFixedJSONProtocol(t *testing.T) {
	client, err := New("test.sock")
	if err != nil {
		t.Fatal(err)
	}
	server, peer := net.Pipe()
	client.dial = func(context.Context, string, string) (net.Conn, error) { return peer, nil }
	done := make(chan error, 1)
	go func() {
		defer server.Close()
		request, readErr := bufio.NewReader(io.LimitReader(server, MaxRequestBytes)).ReadBytes('\n')
		if readErr != nil {
			done <- readErr
			return
		}
		if !strings.Contains(string(request), `"tool":"broker"`) || !strings.Contains(string(request), `"capabilities"`) {
			done <- ErrProtocol
			return
		}
		_, writeErr := io.WriteString(server, `{"schema_version":1,"exit_code":0,"stdout":"{\"status\":\"ok\"}\n","stderr":""}`)
		done <- writeErr
	}()

	result, err := client.Run(context.Background(), "broker", "capabilities", "--format", "json")
	if err != nil {
		t.Fatal(err)
	}
	if result.ExitCode != 0 || string(result.Stdout) != "{\"status\":\"ok\"}\n" {
		t.Fatalf("result=%+v", result)
	}
	if err = <-done; err != nil {
		t.Fatal(err)
	}
}

func TestClientRejectsUnknownToolAndNUL(t *testing.T) {
	client, err := New("test.sock")
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		tool string
		args []string
	}{{"shell", []string{"whoami"}}, {"broker", []string{"bad\x00argument"}}} {
		if _, runErr := client.Run(context.Background(), test.tool, test.args...); runErr == nil {
			t.Fatalf("accepted tool=%q args=%q", test.tool, test.args)
		}
	}
}

func TestDecodeAcceptsOnlyHostToolsAndOneEnvelope(t *testing.T) {
	valid := base64.RawURLEncoding.EncodeToString([]byte(`{"schema_version":1,"tool":"market","arguments":["contracts"]}`))
	request, err := Decode(valid)
	if err != nil || request.Tool != "market" {
		t.Fatalf("request=%+v err=%v", request, err)
	}
	for _, payload := range []string{
		`{"schema_version":1,"tool":"risk","arguments":["health"]}`,
		`{"schema_version":1,"tool":"broker","arguments":["health"],"shell":true}`,
		`{"schema_version":1,"tool":"broker","arguments":["health"]}{}`,
	} {
		encoded := base64.RawURLEncoding.EncodeToString([]byte(payload))
		if _, decodeErr := Decode(encoded); decodeErr == nil {
			t.Fatalf("accepted payload=%s", payload)
		}
	}
}

func TestClientRejectsMalformedResponse(t *testing.T) {
	client, err := New("test.sock")
	if err != nil {
		t.Fatal(err)
	}
	server, peer := net.Pipe()
	client.dial = func(context.Context, string, string) (net.Conn, error) { return peer, nil }
	go func() {
		defer server.Close()
		buffer := make([]byte, MaxRequestBytes)
		_, _ = server.Read(buffer)
		_, _ = io.WriteString(server, `{"schema_version":2,"exit_code":0,"stdout":"","stderr":""}`)
	}()
	if _, err = client.Run(context.Background(), "market", "contracts"); !errors.Is(err, ErrProtocol) {
		t.Fatalf("err=%v", err)
	}
}
