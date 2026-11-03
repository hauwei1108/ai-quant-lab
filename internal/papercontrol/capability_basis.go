package papercontrol

import (
	"context"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// B1's basis needs the TX near-month 13:30 price of every completed day
// session. After FinMind's paid tick data ended (2026-11-03) the Paper Host
// captures it itself once the day has closed: the near and next TX contracts
// and the completed session's Shioaji minute bars through the Host Broker
// gateway (read-only market data, no account query, no order effect). The
// backtest signal reads the artifact the next morning. A capture never opens,
// closes or blocks a lot; every failure only leaves that date without a basis.

var basisContractCode = regexp.MustCompile(`^TXF[A-Z0-9]+$`)

func basisEvidenceName(day string) string { return "tx-basis-" + day + ".json" }

// basisEvidenceCached says whether the stored artifact is a completed
// current-mode TX capture for the date. A failed CLI request also writes its
// output file, so existence alone is never evidence.
func basisEvidenceCached(path, day string) bool {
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
	return value["tool"] == "market" && value["command"] == "session-evidence" && value["status"] == "ok" && data["date"] == day && data["product"] == "TX" && data["session"] == "day" && data["source"] == "sinopac_shioaji" && data["source_environment"] == "production_market_data" && data["session_complete"] == true && data["historical_rehearsal"] == false && data["read_only"] == true && data["account_queries"] == false && data["subscribe_trade"] == false && data["order_effect"] == "none" && ok && len(contracts) == 2
}

// basisContracts picks the near and next TX contracts for a trading date:
// the earliest delivery month whose last trading date is not before the day,
// then the following month. expiring says the near contract stops at 13:30
// that day, when its full session cannot exist.
func basisContracts(value recoveryObject, day string) (near, next string, expiring bool, ok bool) {
	data := recoveryMap(value["data"])
	items, listed := data["contracts"].([]any)
	if value["status"] != "ok" || data["source"] != "sinopac_shioaji" || data["source_environment"] != "production_market_data" || data["product"] != "TX" || data["read_only"] != true || data["account_queries"] != false || data["order_effect"] != "none" || !listed || len(items) < 2 {
		return "", "", false, false
	}
	compact := strings.ReplaceAll(day, "-", "")
	type candidate struct{ code, month, last string }
	byMonth := map[string][]candidate{}
	months := []string{}
	for _, item := range items {
		contract := recoveryMap(item)
		code, month := recoveryString(contract, "code"), recoveryString(contract, "delivery_month")
		last := strings.NewReplacer("/", "", "-", "").Replace(recoveryString(contract, "delivery_date"))
		if !basisContractCode.MatchString(code) || !nightDelivery.MatchString(month) || contract["canonical_contract"] != "TXF"+month || !regexp.MustCompile(`^[0-9]{8}$`).MatchString(last) {
			return "", "", false, false
		}
		if _, seen := byMonth[month]; !seen {
			months = append(months, month)
		}
		byMonth[month] = append(byMonth[month], candidate{code, month, last})
	}
	nearMonth := ""
	for _, month := range months {
		if byMonth[month][0].last >= compact && (nearMonth == "" || month < nearMonth) {
			nearMonth = month
		}
	}
	nextMonth := ""
	for _, month := range months {
		if month > nearMonth && (nextMonth == "" || month < nextMonth) {
			nextMonth = month
		}
	}
	if nearMonth == "" || nextMonth == "" || len(byMonth[nearMonth]) != 1 || len(byMonth[nextMonth]) != 1 {
		return "", "", false, false
	}
	return byMonth[nearMonth][0].code, byMonth[nextMonth][0].code, byMonth[nearMonth][0].last == compact, true
}

// captureBasisEvidence stores the completed day session's TX evidence for
// B1. It returns the step's outcome; it never fails the tick.
func (c *Controller) captureBasisEvidence(ctx context.Context, work paperday.PortfolioWork) StepResult {
	step := StepResult{Kind: work.Kind, Session: work.Session, TradingDate: work.TradingDate, Status: "basis_evidence_captured"}
	unavailable := func(code string, exit int) StepResult {
		step.Status, step.Reason = "basis_evidence_unavailable", code
		c.recovery.emit("portfolio.basis_evidence", code, exit, nil)
		return step
	}
	now := c.now()
	day := work.TradingDate
	if work.Session != "day" || !recoveryDate.MatchString(day) || now.In(paperday.Taipei()).Format(time.DateOnly) != day || now.Before(work.ScheduledAt) || !now.Before(work.DeadlineAt) {
		return unavailable("basis_capture_window_invalid", 0)
	}
	evidenceHost := filepath.Join(c.paperRoot(), "workspace", "data", "market", "session-evidence", basisEvidenceName(day))
	evidenceContainer := containerWorkspace + "/data/market/session-evidence/" + basisEvidenceName(day)
	if basisEvidenceCached(evidenceHost, day) {
		step.Reason = "already_captured"
		return step
	}
	if info, err := os.Lstat(evidenceHost); err == nil && !info.Mode().IsRegular() {
		return unavailable("basis_evidence_path_invalid", 0)
	}
	if err := os.Remove(evidenceHost); err != nil && !os.IsNotExist(err) {
		return unavailable("basis_evidence_path_invalid", 0)
	}
	contractsHost := filepath.Join(c.paperRoot(), "workspace", "data", "market", "realtime", "tx-contracts-"+day+".json")
	contractsContainer := containerWorkspace + "/data/market/realtime/tx-contracts-" + day + ".json"
	var contracts recoveryObject
	if info, err := os.Lstat(contractsHost); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		result, err := c.paperExec(ctx, 30*time.Second, nil, "cat", contractsContainer)
		if err != nil || result.ExitCode != 0 {
			return unavailable("basis_contracts_unavailable", 0)
		}
		if contracts, err = recoveryJSON(result.Stdout); err != nil {
			return unavailable("basis_contracts_invalid", 0)
		}
	} else {
		_, value, exit, err := c.paperHostTool(ctx, "market", "contracts", "--product", "TX", "--context", nightMarketContext, "--format", "json", "--output", contractsContainer)
		if err != nil {
			_ = os.Remove(contractsHost)
			return unavailable("basis_contracts_failed", exit)
		}
		contracts = value
	}
	near, next, expiring, ok := basisContracts(contracts, day)
	if !ok {
		return unavailable("basis_contracts_invalid", 0)
	}
	if expiring {
		// The expiring month trades only to 13:30 and has no complete session;
		// the next date's basis is a new contract's and the rule skips it.
		step.Status, step.Reason = "basis_evidence_skipped", "near_contract_expiry_day"
		return step
	}
	_, _, exit, err := c.paperHostTool(ctx, "market", "session-evidence", "--product", "TX", "--near-contract", near, "--next-contract", next, "--date", day, "--context", nightMarketContext, "--output", evidenceContainer)
	if err != nil {
		// Only this request owns the newly written failure/partial artifact.
		_ = os.Remove(evidenceHost)
		return unavailable("basis_session_evidence_failed", exit)
	}
	if !basisEvidenceCached(evidenceHost, day) {
		_ = os.Remove(evidenceHost)
		return unavailable("basis_session_evidence_invalid", 0)
	}
	return step
}
