package agentpaperexecution

import (
	"context"
	"errors"
	"io"
	"net"
	"syscall"
	"time"
)

// SnapshotReadObserver receives failed reads and the result of a single retry.
// It observes only; it cannot grant an authorization or request another attempt.
type SnapshotReadObserver func(attempt int, failure error)

func readSnapshot(ctx context.Context, read func(context.Context) (AccountSnapshot, error), observe SnapshotReadObserver) (AccountSnapshot, error) {
	if err := ctx.Err(); err != nil {
		return AccountSnapshot{}, err
	}
	first, cancel := context.WithTimeout(ctx, 30*time.Second)
	snapshot, err := read(first)
	if err == nil && first.Err() != nil {
		err = first.Err()
	}
	cancel()
	if err == nil {
		return snapshot, nil
	}
	if observe != nil {
		observe(1, err)
	}
	if ctx.Err() != nil || !snapshotReadRetryable(err) {
		return AccountSnapshot{}, err
	}
	// Reuse the existing three-second read recovery budget. No order command,
	// malformed evidence, credentials, generic SDK exception or ledger conflict
	// is ever retried. A second failure is terminal for this invocation.
	retry, stop := context.WithTimeout(ctx, 3*time.Second)
	defer stop()
	snapshot, err = read(retry)
	if err == nil && retry.Err() != nil {
		err = retry.Err()
	}
	if observe != nil {
		observe(2, err)
	}
	return snapshot, err
}

// brokerSnapshotReadError marks a sync failure that came from the Broker
// snapshot read itself, before any ledger or account check ran.
type brokerSnapshotReadError struct{ err error }

func (e *brokerSnapshotReadError) Error() string { return e.err.Error() }
func (e *brokerSnapshotReadError) Unwrap() error { return e.err }

func snapshotReadRetryable(err error) bool {
	if errors.Is(err, context.Canceled) || errors.Is(err, context.DeadlineExceeded) || errors.Is(err, ErrBrokerStateUnknown) {
		return false
	}
	var failure *brokerToolFailure
	if errors.As(err, &failure) {
		if failure.Tool != "broker" || failure.Command != "simulation-snapshot" || (failure.Code != "internal_error" && failure.Code != "broker_timeout" && failure.Code != "broker_unreachable") {
			return false
		}
		details := SnapshotFailureDetails(err)
		switch details["failure_stage"] {
		case "session_login", "orders_refresh", "orders_read", "margin", "positions_read":
		default:
			return false
		}
		kind, _ := details["failure_kind"].(string)
		exception, _ := details["exception_type"].(string)
		return kind == "timeout" && (exception == "TimeoutError" || exception == "ShioajiTimeoutError" || exception == "ConnectTimeout" || exception == "ReadTimeout") || kind == "connection" && (exception == "ConnectionError" || exception == "ShioajiConnectionError")
	}
	return snapshotTransportFailure(err)
}

func snapshotTransportFailure(err error) bool {
	var networkError net.Error
	return errors.As(err, &networkError) && networkError.Timeout() || errors.Is(err, io.EOF) || errors.Is(err, io.ErrUnexpectedEOF) || errors.Is(err, syscall.ECONNRESET) || errors.Is(err, syscall.ECONNREFUSED) || errors.Is(err, syscall.EPIPE)
}
