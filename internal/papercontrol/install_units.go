package papercontrol

import (
	"fmt"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

const InstalledDailyPlan = "/usr/local/lib/aiql/paper-control/paper-day-plan-3.0.0.yaml"
const InstalledTrialPlan = "/usr/local/lib/aiql/paper-control/qualified-single-day-paper-trial-day-plan-1.0.0.yaml"

var retiredRecoveryUnits = []string{"aiql-agent-paper-recovery-activate.timer", "aiql-agent-paper-recovery-premarket.timer", "aiql-agent-paper-recovery-session.timer", "aiql-agent-paper-normal-schedule-restore.timer", "aiql-agent-paper-recovery-activate.service", "aiql-agent-paper-recovery-premarket.service", "aiql-agent-paper-recovery-session.service", "aiql-agent-paper-normal-schedule-restore.service"}

// RenderUnits derives every clock from the same versioned Plan bytes consumed
// by the Runtime. No normal decision timer survives this renderer.
func RenderUnits(dailyRaw, trialRaw []byte) (map[string]UnitReplacement, error) {
	daily, dailySHA, err := paperday.DecodePlan(dailyRaw, false)
	if err != nil {
		return nil, err
	}
	if daily.ID != "paper-day-plan" || daily.Version != "3.0.0" || daily.SchemaVersion != 2 {
		return nil, paperday.ErrPlanInvalid
	}
	trial, trialSHA, err := paperday.DecodePlan(trialRaw, true)
	if err != nil {
		return nil, err
	}
	result := map[string]UnitReplacement{}
	service := func(name, action, timeout, safety, sha string) {
		onFailure := ""
		if safety != "" {
			onFailure = "OnFailure=" + safety + ".service\n"
		}
		cleanup := ""
		if action != "regime-shadow" {
			cleanup = "ExecStopPost=/usr/local/bin/aiql-agent-paper finish-service " + action + " ${INVOCATION_ID}\nTimeoutStopSec=15s\n"
		}
		// An empty timeout keeps systemd's unbounded oneshot start, so a
		// flatten/reconcile safety action is never killed mid-way.
		timeoutLine := ""
		if timeout != "" {
			timeoutLine = "TimeoutStartSec=" + timeout + "\n"
		}
		raw := fmt.Sprintf("# Canonical-Plan-SHA256=%s\n[Unit]\nDescription=AI Quant Lab Go Paper %s\nAfter=docker.service network-online.target\nWants=network-online.target\n%s[Service]\nType=oneshot\nExecStart=/usr/local/bin/aiql-agent-paper %s\n%s%sNoNewPrivileges=true\nPrivateTmp=true\nProtectHome=true\n", sha, action, onFailure, action, timeoutLine, cleanup)
		result[name+".service"] = UnitReplacement{Content: []byte(raw), Mode: 0644}
	}
	timer := func(spec paperday.TimerSpec, sha string) {
		var clocks strings.Builder
		for _, clock := range strings.Split(spec.Calendar, "\n") {
			fmt.Fprintf(&clocks, "OnCalendar=%s\n", clock)
		}
		raw := fmt.Sprintf("# Canonical-Plan-SHA256=%s\n[Unit]\nDescription=Wake AI Quant Lab Go Paper %s\n[Timer]\n%sPersistent=%t\nAccuracySec=1s\nUnit=%s.service\n[Install]\nWantedBy=timers.target\n", sha, spec.Action, clocks.String(), spec.Persistent, spec.Unit)
		result[spec.Unit+".timer"] = UnitReplacement{Content: []byte(raw), Mode: 0644}
	}
	timers, err := daily.PortfolioTimers()
	if err != nil {
		return nil, err
	}
	for _, spec := range timers {
		timer(spec, dailySHA)
		service(spec.Unit, "portfolio-tick", fmt.Sprintf("%ds", spec.TimeoutSeconds), "aiql-portfolio-paper-failure-safety", dailySHA)
	}
	service("aiql-agent-paper-decision-premarket", "decide-premarket", "20m", "", dailySHA)
	service("aiql-agent-paper-decision-intraday", "decide-intraday", "20m", "", dailySHA)
	service("aiql-portfolio-paper-failure-safety", "portfolio-safety", "5m", "", dailySHA)
	service("aiql-agent-paper-regime-shadow", "regime-shadow", "5m", "", dailySHA)
	trialTimers, err := trial.Timers()
	if err != nil {
		return nil, err
	}
	for _, spec := range trialTimers {
		timer(spec, trialSHA)
		action, timeout, safety := "", "20m", ""
		switch spec.Action {
		case paperday.ActionPremarketDecision:
			action = "trial-decide-premarket"
		case paperday.ActionIntradayDecision:
			action = "trial-decide-intraday"
		case paperday.ActionSession:
			action = "trial-run-session"
			timeout = fmt.Sprintf("%ds", spec.TimeoutSeconds)
			safety = "aiql-qualified-paper-trial-failure-safety"
		case paperday.ActionEODSafety:
			// The EOD flatten keeps its failure-safety fallback and is
			// never killed by a start timeout, as the retired unit was.
			action = "trial-eod-safety"
			timeout = ""
			safety = "aiql-qualified-paper-trial-failure-safety"
		}
		service(spec.Unit, action, timeout, safety, trialSHA)
	}
	service("aiql-qualified-paper-trial-failure-safety", "trial-failure-safety", "5m", "", trialSHA)
	for _, name := range []string{"aiql-agent-paper-decision-premarket.timer", "aiql-agent-paper-decision-intraday.timer", "aiql-agent-paper-session.timer", "aiql-agent-paper-session.service", "aiql-agent-paper-eod.timer", "aiql-agent-paper-eod.service", "aiql-agent-paper-failure-safety.service"} {
		result[name] = UnitReplacement{Remove: true}
	}
	for _, name := range retiredRecoveryUnits {
		result[name] = UnitReplacement{Remove: true}
	}
	// These generated infrastructure units are read-only workers. They do not
	// join the trading timer set and never hold the safety mutex.
	result["aiql-agent-paper-log-uploader.service"] = UnitReplacement{Mode: 0644, Content: []byte("[Unit]\nDescription=Upload sanitized AI Quant Lab Paper logs\nAfter=network-online.target\nWants=network-online.target\nStartLimitIntervalSec=0\n[Service]\nType=oneshot\nExecStart=/usr/local/bin/aiql-agent-paper upload-logs\nRestart=on-failure\nRestartSec=60s\nTimeoutStartSec=30s\nNoNewPrivileges=true\nPrivateTmp=true\nProtectHome=true\nUMask=0077\n")}
	result["aiql-agent-paper-log-uploader.path"] = UnitReplacement{Mode: 0644, Content: []byte("[Unit]\nDescription=Watch sanitized AI Quant Lab Paper log spool\n[Path]\nPathChanged=/var/lib/aiql-host/agent-paper-log-spool\nPathExistsGlob=/var/lib/aiql-host/agent-paper-log-spool/*.json\nPathExistsGlob=/var/lib/aiql-host/agent-paper-diagnostic-spool/*.json\nPathExistsGlob=/var/lib/aiql-host/agent-paper-diagnostic-spool/*.pending\nUnit=aiql-agent-paper-log-uploader.service\n[Install]\nWantedBy=multi-user.target\n")}
	return result, nil
}
