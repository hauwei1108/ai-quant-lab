package papercontrol

import (
	"context"
	"errors"
	"reflect"
	"time"
)

// Observe obtains a fresh account observation without changing active Paper.
// A busy tick wins immediately: a status query never queues ahead of risk work.
func (r *Recovery) Observe(ctx context.Context) (RecoveryResult, error) {
	unknown := func(reason string) (RecoveryResult, error) {
		result := RecoveryResult{"status": "unknown", "reason": reason, "simulation": true, "live_effect": "none", "safe_for_resume": false}
		r.projectRuntimeTerminal(result)
		return result, nil
	}
	before, busy, err := r.observationSample(ctx)
	if busy {
		return unknown("recovery_control_busy")
	}
	if err != nil {
		if errors.Is(err, context.DeadlineExceeded) || errors.Is(err, context.Canceled) {
			return unknown("portfolio_observation_timeout")
		}
		return nil, err
	}
	// Broker latency must not hold the normal tick's mutex. The two short
	// samples detect work that overlaps this non-authoritative account read.
	snapshot, err := r.snapshot(ctx)
	if err != nil {
		return nil, err
	}
	after, busy, err := r.observationSample(ctx)
	if busy {
		return unknown("recovery_control_busy")
	}
	if err != nil {
		return unknown("portfolio_observation_changed")
	}
	if !reflect.DeepEqual(before.binding, after.binding) || !reflect.DeepEqual(before.timers, after.timers) || !reflect.DeepEqual(before.services, after.services) || !recoveryGateEqual(before.gate, after.gate) {
		return unknown("portfolio_observation_changed")
	}
	for _, key := range []string{"revision", "ledger_revision", "pending_order", "day_lane_flat", "multi_day_held"} {
		if !recoveryEqual(before.status[key], after.status[key]) {
			return unknown("portfolio_observation_changed")
		}
	}
	if err = recoveryFresh(snapshot, r.now()); err != nil {
		return unknown("broker_snapshot_not_fresh")
	}
	result := RecoveryResult{"status": "observed", "simulation": true, "production_accessed": false, "live_effect": "none", "gate_present": after.gate != nil, "timers": after.timers, "services": after.services}
	for _, key := range []string{"release_id", "context_sha256", "program_sha256", "image_digest", "context_not_before", "context_expires_at"} {
		result[key] = after.binding[key]
	}
	for key, value := range snapshot {
		result[key] = value
	}
	result["safe_for_resume"] = snapshot["safe_for_resume"] == true && after.gate == nil && recoveryFlat(after.status) == nil
	for _, key := range []string{"revision", "ledger_revision", "pending_order", "day_lane_flat", "multi_day_held"} {
		if value, ok := after.status[key]; ok {
			result[key] = value
		}
	}
	r.projectRuntimeTerminal(result)
	return result, nil
}

type recoveryObservationSample struct {
	binding, status  recoveryObject
	timers, services recoveryUnits
	gate             *recoveryGateStamp
}

func (r *Recovery) observationSample(ctx context.Context) (recoveryObservationSample, bool, error) {
	var sample recoveryObservationSample
	sampleCtx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	ctx = sampleCtx
	unlock, err := r.lock(ctx, "portfolio-runtime.lock")
	if err != nil {
		return sample, true, nil
	}
	defer unlock()
	sample.binding, sample.status, err = r.bindings(ctx)
	if err != nil {
		if ctx.Err() != nil {
			return sample, false, ctx.Err()
		}
		return sample, false, err
	}
	sample.gate, err = r.gateObservation()
	if err != nil {
		return sample, false, err
	}
	sample.timers, err = r.units(ctx, recoveryAllTimers())
	if err != nil {
		if ctx.Err() != nil {
			return sample, false, ctx.Err()
		}
		return sample, false, err
	}
	sample.services, err = r.units(ctx, recoveryServices)
	if err != nil && ctx.Err() != nil {
		return sample, false, ctx.Err()
	}
	return sample, false, err
}

func (r *Recovery) waitResumeServices(ctx context.Context, binding recoveryObject, before recoveryUnits) (recoveryUnits, error) {
	waitCtx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	for {
		if !r.gateMatches(r.ownedGate) {
			return nil, fail("safety_gate_changed")
		}
		current, err := r.units(waitCtx, recoveryServices)
		if err != nil {
			return nil, err
		}
		if reflect.DeepEqual(current, before) {
			return current, nil
		}
		for name, prior := range before {
			if name != "aiql-portfolio-paper-tick.service" && !reflect.DeepEqual(current[name], prior) {
				return nil, fail("portfolio_service_changed")
			}
		}
		tick := current["aiql-portfolio-paper-tick.service"]
		if tick["LoadState"] != "loaded" || !recoveryHas([]string{"active", "activating", "inactive"}, tick["ActiveState"]) {
			return nil, fail("portfolio_service_not_idle")
		}
		if tick["ActiveState"] == "inactive" && (tick["Job"] == "" || tick["Job"] == "0") {
			invocation := tick["InvocationID"]
			if len(invocation) != 32 || !recoverySHA.MatchString(invocation+invocation) || invocation == before["aiql-portfolio-paper-tick.service"]["InvocationID"] || tick["Result"] != "success" || tick["ExecMainStatus"] != "0" {
				return nil, fail("portfolio_service_changed")
			}
			receipt, err := r.objectCommand(waitCtx, []string{"docker", "exec", r.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-control", "deferred-wake", "--db", "/var/lib/aiql/runtime.sqlite3", "--gate-nonce", recoveryString(r.ownedGate, "nonce"), "--invocation-id", invocation}, "portfolio_deferred_wake_unverified", 2*time.Second)
			if err != nil {
				return nil, err
			}
			if err = r.validateDeferredWake(receipt, binding, invocation); err != nil {
				return nil, err
			}
			if !r.gateMatches(r.ownedGate) {
				return nil, fail("safety_gate_changed")
			}
			// Re-read after the receipt; a second invocation cannot borrow its proof.
			terminal, err := r.units(waitCtx, recoveryServices)
			if err != nil {
				return nil, err
			}
			if !reflect.DeepEqual(current, terminal) {
				return nil, fail("portfolio_service_changed")
			}
			return terminal, nil
		}
		timer := time.NewTimer(25 * time.Millisecond)
		select {
		case <-waitCtx.Done():
			timer.Stop()
			return nil, fail("portfolio_deferred_wake_timeout")
		case <-timer.C:
		}
	}
}

func (r *Recovery) validateDeferredWake(receipt, binding recoveryObject, invocation string) error {
	if receipt["status"] != "deferred_control" || receipt["gate_nonce"] != r.ownedGate["nonce"] || receipt["invocation_id"] != invocation || receipt["transaction_authority"] != false || receipt["work_started"] != false || receipt["live_effect"] != "none" {
		return fail("portfolio_deferred_wake_unverified")
	}
	stamp, ok := recoveryInt(receipt["gate_stamp_ns"])
	owned, good := recoveryInt(r.ownedGate["owned_stamp_ns"])
	if !ok || !good || stamp != owned {
		return fail("portfolio_deferred_wake_unverified")
	}
	bound := recoveryMap(receipt["binding"])
	if len(bound) != 4 {
		return fail("portfolio_deferred_wake_unverified")
	}
	for _, key := range repairBindingKeys {
		if !recoveryEqual(bound[key], binding[key]) {
			return fail("portfolio_deferred_wake_unverified")
		}
	}
	at, err := time.Parse(time.RFC3339Nano, recoveryString(receipt, "observed_at"))
	age := r.now().Sub(at)
	if err != nil || age < -2*time.Second || age > 90*time.Second {
		return fail("portfolio_deferred_wake_unverified")
	}
	return nil
}
