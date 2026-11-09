package paperday

import (
	"errors"
	"regexp"
)

// SelectionFailure names the step of a daily selection that rejected a
// proposal. It carries only fixed stage tokens and the strategy identity, so
// it can enter the operation log without the wrapped error's free text.
type SelectionFailure struct {
	Stage      string
	StrategyID string
	Err        error
}

func (f *SelectionFailure) Error() string {
	if f.StrategyID != "" {
		return f.Stage + " (" + f.StrategyID + "): " + f.Err.Error()
	}
	return f.Stage + ": " + f.Err.Error()
}

func (f *SelectionFailure) Unwrap() error { return f.Err }

func selectionFailure(stage, strategyID string, err error) error {
	if err == nil {
		return nil
	}
	var existing *SelectionFailure
	if errors.As(err, &existing) {
		return err
	}
	return &SelectionFailure{Stage: stage, StrategyID: strategyID, Err: err}
}

// WrapSelectionFailure tags err with stage unless it already carries one.
func WrapSelectionFailure(stage string, err error) error {
	return selectionFailure(stage, "", err)
}

var selectionToken = regexp.MustCompile(`^[a-z0-9][a-z0-9._:-]{0,127}$`)

// SelectionCause maps a sentinel error to a fixed cause token; the first
// match wins.
type SelectionCause struct {
	Err   error
	Cause string
}

// SelectionFailureDetails returns the operation-log details of a rejected
// daily selection: the stage, the strategy when one leg failed, and a coarse
// cause. Anything that is not a fixed token is left out.
func SelectionFailureDetails(err error, causes []SelectionCause) map[string]any {
	var failure *SelectionFailure
	if !errors.As(err, &failure) || !selectionToken.MatchString(failure.Stage) {
		return nil
	}
	details := map[string]any{"rejection_stage": failure.Stage, "rejection_cause": "other"}
	if selectionToken.MatchString(failure.StrategyID) {
		details["rejection_strategy_id"] = failure.StrategyID
	}
	for _, cause := range causes {
		if errors.Is(err, cause.Err) && selectionToken.MatchString(cause.Cause) {
			details["rejection_cause"] = cause.Cause
			break
		}
	}
	return details
}
