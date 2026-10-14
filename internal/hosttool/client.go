// Package hosttool provides the narrow Unix-socket client used by the
// Paper container to invoke the host-native Shioaji Tool gateway.
package hosttool

import (
	"bufio"
	"context"
	"encoding/base64"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"strings"
)

const (
	SchemaVersion    = 1
	MaxRequestBytes  = 64 << 10
	MaxResponseBytes = 2 << 20
)

var (
	ErrConfiguration = errors.New("host tool client configuration is invalid")
	ErrProtocol      = errors.New("host tool protocol is invalid")
)

type Request struct {
	SchemaVersion int      `json:"schema_version"`
	Tool          string   `json:"tool"`
	Arguments     []string `json:"arguments"`
}

type Response struct {
	SchemaVersion int    `json:"schema_version"`
	ExitCode      int    `json:"exit_code"`
	Stdout        string `json:"stdout"`
	Stderr        string `json:"stderr"`
}

type Result struct {
	ExitCode int
	Stdout   []byte
	Stderr   []byte
}

type dialContext func(context.Context, string, string) (net.Conn, error)

type Client struct {
	socket string
	dial   dialContext
}

func New(socket string) (*Client, error) {
	if strings.TrimSpace(socket) == "" || strings.ContainsRune(socket, '\x00') {
		return nil, ErrConfiguration
	}
	dialer := &net.Dialer{}
	return &Client{socket: socket, dial: dialer.DialContext}, nil
}

func Decode(encoded string) (Request, error) {
	if encoded == "" || len(encoded) > base64.RawURLEncoding.EncodedLen(MaxRequestBytes) {
		return Request{}, ErrProtocol
	}
	payload, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil || len(payload) > MaxRequestBytes {
		return Request{}, ErrProtocol
	}
	decoder := json.NewDecoder(strings.NewReader(string(payload)))
	decoder.DisallowUnknownFields()
	var request Request
	if err = decoder.Decode(&request); err != nil {
		return Request{}, ErrProtocol
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Request{}, ErrProtocol
	}
	if err = validateRequest(request); err != nil {
		return Request{}, err
	}
	return request, nil
}

func (c *Client) Run(ctx context.Context, tool string, arguments ...string) (Result, error) {
	request := Request{SchemaVersion: SchemaVersion, Tool: tool, Arguments: arguments}
	if err := validateRequest(request); err != nil {
		return Result{}, err
	}
	payload, err := json.Marshal(request)
	if err != nil || len(payload)+1 > MaxRequestBytes {
		return Result{}, ErrProtocol
	}

	connection, err := c.dial(ctx, "unix", c.socket)
	if err != nil {
		return Result{}, fmt.Errorf("connect host tool gateway: %w", err)
	}
	defer connection.Close()
	stopCancellation := context.AfterFunc(ctx, func() { _ = connection.Close() })
	defer stopCancellation()
	if err = ctx.Err(); err != nil {
		return Result{}, err
	}
	if deadline, ok := ctx.Deadline(); ok {
		_ = connection.SetDeadline(deadline)
	}
	if _, err = connection.Write(append(payload, '\n')); err != nil {
		if ctx.Err() != nil {
			return Result{}, ctx.Err()
		}
		return Result{}, fmt.Errorf("write host tool request: %w", err)
	}

	reader := bufio.NewReader(io.LimitReader(connection, MaxResponseBytes+1))
	responsePayload, err := io.ReadAll(reader)
	if ctx.Err() != nil {
		return Result{}, ctx.Err()
	}
	if err != nil {
		return Result{}, fmt.Errorf("read host tool response: %w", err)
	}
	if len(responsePayload) == 0 || len(responsePayload) > MaxResponseBytes {
		return Result{}, ErrProtocol
	}
	decoder := json.NewDecoder(strings.NewReader(string(responsePayload)))
	decoder.DisallowUnknownFields()
	var response Response
	if err = decoder.Decode(&response); err != nil {
		return Result{}, ErrProtocol
	}
	var trailing any
	if err = decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Result{}, ErrProtocol
	}
	if response.SchemaVersion != SchemaVersion || response.ExitCode < 0 || response.ExitCode > 255 {
		return Result{}, ErrProtocol
	}
	return Result{ExitCode: response.ExitCode, Stdout: []byte(response.Stdout), Stderr: []byte(response.Stderr)}, nil
}

func validateRequest(request Request) error {
	if request.SchemaVersion != SchemaVersion || (request.Tool != "broker" && request.Tool != "market") {
		return ErrProtocol
	}
	if len(request.Arguments) == 0 || len(request.Arguments) > 64 {
		return ErrProtocol
	}
	for _, argument := range request.Arguments {
		if len(argument) > 4096 || strings.ContainsRune(argument, '\x00') {
			return ErrProtocol
		}
	}
	return nil
}
