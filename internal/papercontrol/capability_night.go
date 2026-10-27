package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"
)

// The night signal is the data-only producer of the Portfolio night entry: the
// current near/next TMF contracts and the completed day session evidence
// through the Host Broker gateway (read-only market data, no account query,
// no order effect), then the frozen strategy's signal from the backtest CLI
// inside the Paper container. Every failure is reduced to a fixed stage for
// the diagnostics recorder; no Tool output leaves this package.

const (
	nightStrategyID      = "tmf-day-price-shock-night-reversal"
	nightStrategyVersion = "0.2.0"
	nightConfig          = containerWorkspace + "/research/cycles/research-20260815-tmf-night-price-shock-recovery/configs/baseline.yaml"
	nightBrokerContext   = containerWorkspace + "/automation/agent-paper-broker-context.json"
	nightMarketContext   = containerWorkspace + "/automation/agent-paper-market-context.json"
)

var nightEvidenceRefreshCodes = []string{"operational_session_evidence_invalid", "operational_session_evidence_incomplete", "operational_session_evidence_hash_mismatch", "operational_session_evidence_aggregate_mismatch"}

// nightFailure is a failed night stage: the stage name the recorder and the
// night work classify by, and the public error.
type nightFailure struct {
	stage string
	err   error
}

func (f *nightFailure) envelope() []byte {
	stage := f.stage
	if stage == "" {
		stage = "night_signal"
	}
	return recoveryCanonical(recoveryObject{"status": "error", "error": recoveryObject{"stage": stage, "code": "tool_failed"}})
}

// recordNightStage hands one night stage result to the passive recorder: a
// failed stage of the current Paper day reaches the Runtime operation log
// through the container, every stage goes to the journal. It never stops the
// producer.
func (c *Controller) recordNightStage(ctx context.Context, stage, status, tradingDate string, payload []byte, exit int, sourceMode string) {
	args := []string{"stage", stage, status, tradingDate, "", sourceMode}
	if status == "failed" && exit > 0 {
		args[4] = strconv.Itoa(exit)
	}
	c.record(ctx, 10*time.Second, payload, args...)
}

func (c *Controller) nightFail(ctx context.Context, stage, tradingDate string, payload []byte, exit int, sourceMode string, err error) *nightFailure {
	c.recordNightStage(ctx, stage, "failed", tradingDate, payload, exit, sourceMode)
	return &nightFailure{stage: stage, err: err}
}

// releaseFromContext reads the operational release id of the active daily
// Context; the session evidence cache is bound to it.
func (c *Controller) releaseFromContext() (string, error) {
	raw, err := readBounded(filepath.Join(c.paperRoot(), "runtime", deploymentContexts[0]), 1024*1024)
	if err != nil {
		return "", fail("paper_context_unavailable")
	}
	value, err := recoveryJSON(raw)
	release := recoveryString(value, "operational_release_id")
	if err != nil || !nightReleaseID.MatchString(release) {
		return "", fail("paper_context_release_invalid")
	}
	return release, nil
}

func nightContractsValid(value recoveryObject) ([]recoveryObject, bool) {
	data := recoveryMap(value["data"])
	items, ok := data["contracts"].([]any)
	if value["status"] != "ok" || data["source"] != "sinopac_shioaji" || data["source_environment"] != "production_market_data" || data["product"] != "TMF" || data["read_only"] != true || data["account_queries"] != false || data["order_effect"] != "none" || !ok || len(items) <= 1 {
		return nil, false
	}
	contracts := []recoveryObject{}
	for _, item := range items {
		contract := recoveryMap(item)
		delivery, code := recoveryString(contract, "delivery_month"), recoveryString(contract, "code")
		if !nightDelivery.MatchString(delivery) || !nightContractCode.MatchString(code) || contract["canonical_contract"] != "TMF"+delivery {
			return nil, false
		}
		contracts = append(contracts, contract)
	}
	return contracts, true
}

// nightEvidenceCached says whether the cached session evidence is a completed
// current-mode artifact for the signal date. A failed CLI request also writes
// its output file, so existence alone is never evidence; a historical
// rehearsal artifact never enters a current entry.
func nightEvidenceCached(path, signalDate, evidenceMode string) bool {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() == 0 {
		return false
	}
	raw, err := readBounded(path, 16*1024*1024)
	if err != nil {
		return false
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		return false
	}
	data := recoveryMap(value["data"])
	contracts, ok := data["contracts"].([]any)
	historical, isBool := data["historical_rehearsal"].(bool)
	return value["tool"] == "market" && value["command"] == "session-evidence" && value["status"] == "ok" && data["date"] == signalDate && data["product"] == "TMF" && data["session"] == "day" && data["source"] == "sinopac_shioaji" && data["source_environment"] == "production_market_data" && data["session_complete"] == true && data["read_only"] == true && data["account_queries"] == false && data["subscribe_trade"] == false && data["order_effect"] == "none" && isBool && (evidenceMode == "historical-rehearsal" || !historical) && ok && len(contracts) == 2
}

func nightSignalValid(value recoveryObject, signalDate, delivery string) bool {
	data := recoveryMap(value["data"])
	signal := recoveryMap(data["signal"])
	raw := recoveryString(signal, "raw_signal")
	regime := recoveryString(signal, "regime_direction_evidence")
	if value["status"] != "ok" || data["strategy_id"] != nightStrategyID || data["strategy_version"] != nightStrategyVersion || signal["as_of"] != signalDate || !recoveryHas([]string{"long", "short", "flat"}, raw) || !recoveryHas([]string{"Bull", "Bear", "Sideway", "uncertain"}, regime) || signal["execution_contract_rule"] != "same_explicit_near_contract_if_still_near_and_expiry_safe" || signal["future_execution_prices_read"] != false || data["risk_approved"] != false || data["execution_authorized"] != false {
		return false
	}
	return raw == "flat" || regime == "Bull" && signal["regime_applicable_evidence"] == true && signal["signal_near_contract"] == delivery
}

// collectNightSignal returns the frozen strategy's raw signal envelope for the
// signal date, or the failed stage. evidenceMode is "current" for the entry
// and "historical-rehearsal" for a replay; diagnosticMode marks the recorder's
// events as replay so a rehearsal never becomes a formal incident.
func (c *Controller) collectNightSignal(ctx context.Context, signalDate, tradingDate, evidenceMode, diagnosticMode string) ([]byte, *nightFailure) {
	if !recoveryDate.MatchString(signalDate) || !recoveryDate.MatchString(tradingDate) || !recoveryHas([]string{"current", "historical-rehearsal"}, evidenceMode) || !recoveryHas([]string{"current", "historical-rehearsal"}, diagnosticMode) {
		return nil, &nightFailure{err: fail("night_signal_arguments_invalid")}
	}
	release, err := c.releaseFromContext()
	if err != nil {
		return nil, &nightFailure{err: err}
	}
	paper := c.paperRoot()
	payload, instrument, exit, err := c.paperHostTool(ctx, "broker", "simulation-instrument", "--context", nightBrokerContext, "--contract", "TMFR1", "--format", "json")
	if err != nil {
		return nil, c.nightFail(ctx, "night_instrument", tradingDate, payload, exit, diagnosticMode, fail("night_instrument_failed"))
	}
	delivery := recoveryString(recoveryMap(recoveryMap(instrument["data"])["instrument"]), "delivery_month")
	if !nightDelivery.MatchString(delivery) {
		return nil, c.nightFail(ctx, "night_instrument", tradingDate, nil, 0, diagnosticMode, fail("night_instrument_invalid"))
	}
	contractsHost := filepath.Join(paper, "workspace", "data", "market", "realtime", "tmf-contracts-"+signalDate+".json")
	contractsContainer := containerWorkspace + "/data/market/realtime/tmf-contracts-" + signalDate + ".json"
	var contracts recoveryObject
	if info, err := os.Lstat(contractsHost); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		result, err := c.paperExec(ctx, 30*time.Second, nil, "cat", contractsContainer)
		if err != nil || result.ExitCode != 0 {
			return nil, &nightFailure{stage: "night_contracts", err: fail("night_contracts_unavailable")}
		}
		// The cached file is the Tool's whole output document, not a stream.
		if contracts, err = recoveryJSON(result.Stdout); err != nil {
			return nil, c.nightFail(ctx, "night_contracts", tradingDate, nil, 0, diagnosticMode, fail("night_contracts_invalid"))
		}
	} else {
		payload, value, exit, err := c.paperHostTool(ctx, "market", "contracts", "--product", "TMF", "--context", nightMarketContext, "--format", "json", "--output", contractsContainer)
		if err != nil {
			return nil, c.nightFail(ctx, "night_contracts", tradingDate, payload, exit, diagnosticMode, fail("night_contracts_failed"))
		}
		contracts = value
	}
	listed, ok := nightContractsValid(contracts)
	if !ok {
		return nil, c.nightFail(ctx, "night_contracts", tradingDate, nil, 0, diagnosticMode, fail("night_contracts_invalid"))
	}
	near := []string{}
	var later []recoveryObject
	for _, contract := range listed {
		month := recoveryString(contract, "delivery_month")
		if month == delivery && !recoveryHas(near, recoveryString(contract, "code")) {
			near = append(near, recoveryString(contract, "code"))
		}
		if month > delivery {
			later = append(later, contract)
		}
	}
	if len(near) != 1 {
		return nil, &nightFailure{stage: "night_contracts", err: fail("night_near_contract_invalid")}
	}
	if len(later) == 0 {
		return nil, c.nightFail(ctx, "night_contracts", tradingDate, nil, 0, diagnosticMode, fail("night_next_contract_invalid"))
	}
	sort.Slice(later, func(i, j int) bool {
		a, b := later[i], later[j]
		if a["delivery_month"] != b["delivery_month"] {
			return recoveryString(a, "delivery_month") < recoveryString(b, "delivery_month")
		}
		return recoveryString(a, "code") < recoveryString(b, "code")
	})
	nearContract, nextContract := near[0], recoveryString(later[0], "code")
	evidenceHost := filepath.Join(paper, "workspace", "data", "market", "session-evidence", "tmf-"+signalDate+"-"+release+".json")
	evidenceContainer := containerWorkspace + "/data/market/session-evidence/tmf-" + signalDate + "-" + release + ".json"
	cached := nightEvidenceCached(evidenceHost, signalDate, evidenceMode)
	if !cached {
		if info, err := os.Lstat(evidenceHost); err == nil && info.Mode()&os.ModeSymlink != 0 {
			return nil, &nightFailure{stage: "night_session_evidence", err: fail("night_evidence_path_invalid")}
		}
		if err := os.Remove(evidenceHost); err != nil && !os.IsNotExist(err) {
			return nil, &nightFailure{stage: "night_session_evidence", err: fail("night_evidence_unavailable")}
		}
	}
	for refresh := 0; ; refresh++ {
		if !cached {
			args := []string{"market", "session-evidence", "--product", "TMF", "--near-contract", nearContract, "--next-contract", nextContract, "--date", signalDate, "--context", nightMarketContext, "--output", evidenceContainer}
			if evidenceMode == "historical-rehearsal" {
				args = append(args, "--allow-historical-rehearsal")
			}
			payload, _, exit, err := c.paperHostTool(ctx, args...)
			if err != nil {
				// Only this request owns the newly written failure/partial artifact.
				failure := c.nightFail(ctx, "night_session_evidence", tradingDate, payload, exit, diagnosticMode, fail("night_session_evidence_failed"))
				_ = os.Remove(evidenceHost)
				return nil, failure
			}
		}
		result, runErr := c.paperExec(ctx, 170*time.Second, nil, runtimeEntrypoint, "/opt/venv/bin/python", containerRepository+"/tools/backtest/bin/backtest.py", "signal", "--strategy", nightStrategyID, "--version", nightStrategyVersion, "--data", "TMF", "--config", nightConfig, "--as-of", signalDate, "--allow-prospective-as-of", "--session-evidence", evidenceContainer)
		if runErr == nil && result.ExitCode == 0 {
			raw, value, err := toolEnvelope(result)
			if err != nil || !nightSignalValid(value, signalDate, delivery) {
				return nil, c.nightFail(ctx, "night_validation", tradingDate, nil, 0, diagnosticMode, fail("night_signal_invalid"))
			}
			return append(raw, '\n'), nil
		}
		exit := result.ExitCode
		if exit == 0 {
			exit = 1
		}
		payload, value, _ := toolEnvelope(result)
		c.recordNightStage(ctx, "night_signal", "failed", tradingDate, payload, exit, diagnosticMode)
		if cached && refresh == 0 && value != nil && value["status"] == "error" && recoveryHas(nightEvidenceRefreshCodes, recoveryString(recoveryMap(value["error"]), "code")) {
			if err := os.Remove(evidenceHost); err != nil && !os.IsNotExist(err) {
				return nil, &nightFailure{stage: "night_signal", err: fail("night_evidence_unavailable")}
			}
			cached = false
			continue
		}
		return nil, &nightFailure{stage: "night_signal", err: fail("night_signal_failed")}
	}
}

// historicalNightExchangeDate resolves the first TAIFEX trading date after the
// signal date from the versioned calendars inside the Paper container, the
// same way the retired adapter did, so a rehearsal uses the Runtime's calendar
// and never the host's clock.
func (c *Controller) historicalNightExchangeDate(ctx context.Context, signalDate string) (string, error) {
	result, err := c.paperExec(ctx, 30*time.Second, []byte(historicalExchangeDateScript), "/opt/venv/bin/python", "-B", "-", signalDate, containerRepository+"/rules/calendars")
	if err != nil || result.ExitCode != 0 {
		return "", fail("night_exchange_date_unavailable")
	}
	day := strings.TrimSpace(string(result.Stdout))
	if !recoveryDate.MatchString(day) || day <= signalDate {
		return "", fail("night_exchange_date_invalid")
	}
	return day, nil
}

const historicalExchangeDateScript = `import datetime
import json
import pathlib
import sys

signal_date = datetime.date.fromisoformat(sys.argv[1])
calendar_root = pathlib.Path(sys.argv[2])
for offset in range(1, 11):
    candidate = signal_date + datetime.timedelta(days=offset)
    path = calendar_root / f"taifex-{candidate.year}.json"
    document = json.loads(path.read_text(encoding="utf-8"))
    if (
        document.get("calendar_id") != "taifex-futures-market-calendar"
        or document.get("year") != candidate.year
        or document.get("runtime_policy", {}).get("weekends_are_non_trading") is not True
    ):
        raise SystemExit(1)
    holidays = set(document.get("scheduled_non_trading_dates", []))
    holidays.update(
        item.get("date")
        for item in document.get("extraordinary_non_trading_dates", [])
        if isinstance(item, dict)
    )
    if candidate.weekday() < 5 and candidate.isoformat() not in holidays:
        print(candidate.isoformat())
        raise SystemExit(0)
raise SystemExit(1)
`

// nightInputRehearsal runs the night data producer for one signal date without
// reconciling, opening or recording a canonical decision. It needs the tick
// lock free (all readers and writers of the shared night cache use it, and a
// rehearsal never waits on a tick) and a paused, healthy Paper. Current data
// is acquired for today's signal date; every recorder event is a replay.
func (c *Controller) nightInputRehearsal(ctx context.Context, signalDate string) (recoveryObject, error) {
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "portfolio-runtime.lock"), 0)
	if err != nil {
		return nil, fail("night_rehearsal_tick_busy")
	}
	defer func() { _ = unlock() }()
	if !recoveryDate.MatchString(signalDate) {
		return nil, fail("rehearsal_date_invalid")
	}
	if _, err := c.validationPaused(ctx); err != nil {
		return nil, err
	}
	tradingDate, err := c.historicalNightExchangeDate(ctx, signalDate)
	if err != nil {
		return nil, err
	}
	evidenceMode := "historical-rehearsal"
	if signalDate == c.now().Format(time.DateOnly) {
		evidenceMode = "current"
	}
	// Current data acquisition must not turn a rehearsal into a formal incident.
	raw, failure := c.collectNightSignal(ctx, signalDate, tradingDate, evidenceMode, "historical-rehearsal")
	if failure != nil {
		return nil, &Failure{Code: "night_input_rehearsal_failed", Details: map[string]any{"night_stage": failure.stage}}
	}
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil || image == "" {
		return nil, fail("paper_image_unavailable")
	}
	c.recordNightStage(ctx, "night_input_rehearsal", "succeeded", tradingDate, nil, 0, "historical-rehearsal")
	value, err := recoveryJSON(lastObject(raw))
	if err != nil {
		return nil, fail("night_signal_invalid")
	}
	data := recoveryMap(value["data"])
	signal := recoveryMap(data["signal"])
	return recoveryObject{"status": "night_input_rehearsal_passed", "image_digest": image, "trading_date": tradingDate, "signal_date": signal["as_of"], "evidence_mode": evidenceMode, "strategy_id": data["strategy_id"], "strategy_version": data["strategy_version"], "signal": signal["raw_signal"], "regime_direction": signal["regime_direction_evidence"], "orders_submitted": 0, "canonical_decision_changed": false, "simulation": true, "live_effect": "none"}, nil
}
