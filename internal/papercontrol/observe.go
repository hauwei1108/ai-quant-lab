package papercontrol

import (
	"context"
	"encoding/json"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Status joins a fresh, read-only Host sample with the same SQLite projection
// used by the Dashboard. No receipt is written and no service is started.
func (c *Controller) Status(ctx context.Context) (RecoveryResult, error) {
	state, err := c.recovery.Observe(ctx)
	if err != nil {
		return state, err
	}
	state["code_fixed"] = "UNKNOWN" // source deployment alone cannot prove a fix
	state["control_plane_verified"], state["runtime_started"], state["full_cycle_completed"] = false, false, false
	if state["status"] != "observed" {
		return state, nil
	}
	timers, _ := state["timers"].(recoveryUnits)
	services, _ := state["services"].(recoveryUnits)
	host := paperday.PortfolioHostObservation{CapturedAt: c.now(), ReleaseID: recoveryString(recoveryObject(state), "release_id"), ProgramSHA256: recoveryString(recoveryObject(state), "program_sha256"), RequiredTimers: append([]string{}, recoveryPortfolioTimers...), Timers: map[string]bool{}, Services: map[string]paperday.PortfolioServiceObservation{}, RecoveryGate: state["gate_present"] == true, LiveStopped: true, OrdersVerified: state["orders_verified"] == true}
	for _, name := range recoveryPortfolioTimers {
		unit := timers[name]
		if unit["LoadState"] == "loaded" {
			host.Timers[name] = unit["UnitFileState"] == "enabled" && unit["ActiveState"] == "active"
		}
	}
	state["control_plane_verified"] = !host.RecoveryGate && len(host.Timers) == len(host.RequiredTimers) && host.Timers["aiql-portfolio-paper-tick.timer"]
	position, positionOK := recoveryInt(state["current_total_contracts"])
	active, activeOK := recoveryInt(state["active_order_count"])
	unknown, unknownOK := recoveryInt(state["unknown_order_count"])
	host.PositionContracts, host.ActiveOrders, host.UnknownOrders = int(position), int(active), int(unknown)
	host.PositionObservedAt, _ = time.Parse(time.RFC3339Nano, recoveryString(recoveryObject(state), "as_of"))
	host.PositionVerified = positionOK && activeOK && unknownOK && host.OrdersVerified
	observations := map[string]paperday.PortfolioSessionObservation{}
	for _, session := range []string{"day", "night"} {
		date, err := c.recovery.exchangeDate(ctx, session)
		day := recoveryString(date, "trading_date")
		if err != nil || !recoveryDate.MatchString(day) {
			continue
		}
		sample := host
		sample.RequiredServices = []string{"aiql-portfolio-paper-tick.service"}
		if session == "day" {
			sample.RequiredServices = append(sample.RequiredServices, "aiql-agent-paper-decision-premarket.service", "aiql-agent-paper-decision-intraday.service")
		}
		sample.Services = map[string]paperday.PortfolioServiceObservation{}
		for _, name := range sample.RequiredServices {
			unit := services[name]
			if !controlInvocation(unit["InvocationID"]) {
				continue
			}
			command := Command{Name: "systemctl", Args: []string{"show", name, "--property=InvocationID,ExecMainStartTimestamp,ExecMainExitTimestamp"}, Timeout: 2 * time.Second}
			result, err := c.cfg.Runner.Run(ctx, command)
			if err != nil || result.ExitCode != 0 {
				continue
			}
			fields := map[string]string{}
			for _, line := range strings.Split(strings.TrimSpace(string(result.Stdout)), "\n") {
				key, value, ok := strings.Cut(line, "=")
				if ok {
					fields[key] = value
				}
			}
			if fields["InvocationID"] != unit["InvocationID"] {
				continue
			}
			exit, err := strconv.Atoi(unit["ExecMainStatus"])
			if err != nil {
				continue
			}
			started := systemdTime(fields["ExecMainStartTimestamp"])
			finished := systemdTime(fields["ExecMainExitTimestamp"])
			// Never attach another session's last successful invocation to this
			// one; the shared projection verifies the actual session window.
			sample.Services[name] = paperday.PortfolioServiceObservation{ActiveState: unit["ActiveState"], Result: unit["Result"], ExitStatus: exit, InvocationID: unit["InvocationID"], TradingDate: day, Session: session, ObservedAt: host.CapturedAt, StartedAt: started, FinishedAt: finished}
		}
		raw, _ := json.Marshal(sample)
		result, err := c.control(ctx, "observe-session", raw, "--trading-date", day, "--session", session)
		if err != nil {
			state[session+"_observation_error"] = safeReason(err, "session_observation_failed")
			continue
		}
		var observed paperday.PortfolioSessionObservation
		if DecodeLastObject(result.Stdout, &observed) != nil || observed.LiveEffect != "none" || observed.TransactionAuthority {
			return state, fail("session_observation_invalid")
		}
		observations[session] = observed
		if observed.FullCycleCompleted {
			state["full_cycle_completed"] = true
		}
		for _, service := range sample.Services {
			if !service.StartedAt.IsZero() && !service.StartedAt.Before(observed.Evidence.OpenAt.Add(-time.Hour)) && !service.StartedAt.After(c.now()) {
				state["runtime_started"] = true
			}
		}
	}
	state["sessions"] = observations
	return state, nil
}

func systemdTime(value string) time.Time {
	if value == "" || value == "n/a" {
		return time.Time{}
	}
	for _, layout := range []string{time.RFC3339Nano, "Mon 2006-01-02 15:04:05.999999 MST", "Mon 2006-01-02 15:04:05 MST"} {
		if at, err := time.ParseInLocation(layout, value, paperday.Taipei()); err == nil {
			return at
		}
	}
	return time.Time{}
}
