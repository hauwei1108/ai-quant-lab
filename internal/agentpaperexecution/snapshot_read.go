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
	outage := err
	// Reuse the existing three-second read recovery budget. No order command,
	// malformed evidence, credentials, generic SDK exception or ledger conflict
	// is ever retried. A second failure is terminal for this invocation.
	retry, stop := context.WithTimeout(ctx, 3*time.Second)
	defer stop()
	snapshot, err = read(retry)
	answered := err
	if err == nil && retry.Err() != nil {
		err = retry.Err()
	}
	if observe != nil {
		observe(2, err)
	}
	if answered != nil && errors.Is(answered, context.DeadlineExceeded) && !errors.Is(answered, ErrBrokerStateUnknown) && retry.Err() != nil && ctx.Err() == nil {
		// The provider's own timeout is longer than the retry budget, so a
		// slow Broker ends the retry here with a bare deadline error. Keep
		// the first attempt's classified failure beside it. A retry that did
		// answer, with a snapshot or with any other failure, is never
		// relabelled, however late the answer was.
		return AccountSnapshot{}, &snapshotRetryExpired{first: outage, retry: err}
	}
	return snapshot, err
}

// snapshotRetryExpired is the result of a read whose first attempt failed as a
// retryable Broker read outage and whose single retry then ran out of its own
// budget while the caller's context was still live. It unwraps to the retry's
// error, so every caller that treats a deadline as terminal still does; only
// snapshotReadOutage looks at the first failure.
type snapshotRetryExpired struct{ first, retry error }

func (e *snapshotRetryExpired) Error() string { return e.retry.Error() }
func (e *snapshotRetryExpired) Unwrap() error { return e.retry }

// snapshotReadOutage reports whether a finished read failed only because the
// Broker did not answer: a retryable failure, or a retryable first failure
// followed by a retry that ran out of its budget. It never requests another
// attempt.
func snapshotReadOutage(err error) bool {
	if snapshotReadRetryable(err) {
		return true
	}
	var expired *snapshotRetryExpired
	return errors.As(err, &expired) && snapshotReadRetryable(expired.first)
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
