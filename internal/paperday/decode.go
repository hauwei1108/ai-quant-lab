package paperday

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"

	"gopkg.in/yaml.v3"
)

// DecodePlan validates the exact versioned bytes installed on the Host. It
// shares the Runtime's policy validation and introduces no copied schedule.
func DecodePlan(raw []byte, trial bool) (Plan, string, error) {
	if len(raw) == 0 || len(raw) > 64*1024 {
		return Plan{}, "", ErrPlanInvalid
	}
	var plan Plan
	decoder := yaml.NewDecoder(bytes.NewReader(raw))
	decoder.KnownFields(true)
	if err := decoder.Decode(&plan); err != nil {
		return Plan{}, "", fmt.Errorf("%w: decode canonical plan", ErrPlanInvalid)
	}
	var extra any
	if err := decoder.Decode(&extra); err != io.EOF {
		return Plan{}, "", ErrPlanInvalid
	}
	plan.trial = trial
	if err := plan.validate(trial); err != nil {
		return Plan{}, "", err
	}
	sum := sha256.Sum256(raw)
	return plan, hex.EncodeToString(sum[:]), nil
}
