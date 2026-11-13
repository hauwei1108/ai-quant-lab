package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"math"
	"net/http"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// lineEvent is one thing that just happened, told once. What telling it
// changes in the state is read from its key (lineTold).
type lineEvent struct {
	key string
	// line is what happened, starting with its time, without the tag.
	line string
}

// lineAlert is one recorded alert as the notifier reads it.
type lineAlert struct {
	at                time.Time
	component, status string
	// severity is the alert's own when it states one, else the status's.
	severity, category string
	// code and the two outcome flags come from a release alert.
	code               string
	restored, recovery bool
}

// pushed reports an alert the Owner is told about when it happens: a failure,
// or the safety close that ended the day early with the account verified.
func (a lineAlert) pushed() bool {
	return a.severity == "failure" || a.component == "eod" && a.status == "safe"
}

// lineMessages collects what this run could send: the greeting of a new
// connection, what just happened, then the two daily messages. It changes the
// state only for what needs no message (the baseline of a new connection, a
// Gate first seen, an event beyond its daily bound, an unconfirmed message
// too old to send, the calendar's answer); everything a message tells is
// recorded by that message's settle.
func (c *Controller) lineMessages(ctx context.Context, state *lineNotifyState, now time.Time) []lineMessage {
	day, clock := now.Format(time.DateOnly), now.Format("15:04")
	gate := "absent"
	if recoveryExists(c.recovery.gate) {
		gate = "present"
	}
	units := hostUnits(ctx, c.cfg, []string{"aiql-watchdog.service", "aiql-watchdog.timer", "aiql-portfolio-paper-tick.timer"})
	host, checking := lineHostHealth(units["aiql-watchdog.service"], units["aiql-watchdog.timer"])
	schedule := lineScheduleOn(units["aiql-portfolio-paper-tick.timer"])
	alerts := lineAlerts(c.cfg, now)
	done := func(key string) bool { _, ok := state.Done[key]; return ok }
	single := func(key string) func(*lineNotifyState, string) {
		return func(s *lineNotifyState, outcome string) { s.Done[key] = outcome }
	}
	since, err := time.Parse(time.RFC3339Nano, state.Since)
	if err != nil {
		// First run with usable LINE files: what stands now is the baseline,
		// not news.
		since, state.Since = now, now.Format(time.RFC3339Nano)
		state.Gate, state.GateSeen, state.Host = gate, 0, host
	}
	messages := []lineMessage{}
	if key := "greeting:" + day; !state.Greeted && done(key) {
		// One greeting a day, however often the LINE files go and come back.
		state.Greeted = true
	} else if !state.Greeted {
		text := lineNotifyTag + "LINE 通知接上了。之後會收到三種訊息：出事當下一則、每個交易日 08:35 一則、收盤後一則。這裡只發通知，不收指令。"
		if state.Recovered {
			text = lineNotifyTag + "通知的計數紀錄讀不到，已經重新開始。為了不超過每月則數，這個月不再發 08:35 與收盤報告，出事的通知照發。"
		}
		messages = append(messages, lineMessage{key: key, text: func() string { return text }, settle: func(s *lineNotifyState, outcome string) {
			s.Done[key], s.Greeted, s.Recovered = outcome, true, false
		}})
	}
	frozen := state.Batch
	if len(frozen) > 0 {
		// A combined message whose send was not confirmed goes again exactly
		// as it was, under the same LINE retry key: LINE may already have
		// delivered it, so its events count as told even if they no longer
		// stand.
		if at, err := time.Parse(time.RFC3339, state.BatchAt); err == nil && state.BatchText != "" && now.Sub(at) <= lineNotifyAlertFresh {
			messages = append(messages, lineEventMessage(frozen, state.BatchText, state.BatchAt))
		} else {
			// It has waited too long to be news. What LINE may have taken
			// counts as told; a Gate or a watchdog result LINE was never
			// reached with is left untold, so it is told afresh below if it
			// still stands.
			name := lineBatchKey(frozen)
			for _, key := range frozen {
				if state.Unsure[name] || !lineStanding(key) {
					state.Done[key] = "dropped_stale"
					lineTold(state, key)
				}
			}
			delete(state.Attempts, name)
			delete(state.Unsure, name)
			state.Batch, state.BatchText, state.BatchAt = nil, "", ""
			frozen = nil
		}
	}
	// What the unconfirmed message already carries is not told a second time.
	// A Gate or a watchdog turn it carries is the same news under the key of
	// another day (the message has waited past midnight), so those are
	// compared by what they say.
	carried := map[string]bool{}
	for _, key := range frozen {
		carried[key] = true
		if says := lineSays(key); says != "" {
			carried[says] = true
		}
	}
	events := []lineEvent{}
	for _, event := range lineEvents(state, now, since, gate, host, schedule, alerts) {
		if !carried[event.key] && !carried[lineSays(event.key)] {
			events = append(events, event)
		}
	}
	if len(events) > lineNotifyEventLimit {
		events = events[:lineNotifyEventLimit]
	}
	if len(events) > 0 {
		keys := make([]string, len(events))
		for i, event := range events {
			keys[i] = event.key
		}
		messages = append(messages, lineEventMessage(keys, lineEventText(events), now.Format(time.RFC3339)))
	}
	morning, evening := "morning:"+day, "evening:"+day
	morningDue := clock >= lineMorningFrom && clock < lineMorningTo && !done(morning)
	eveningDue := clock >= lineEveningFrom && clock < lineEveningTo && !done(evening)
	// The calendar is asked only while a daily message still waits for it, and
	// for the evening only while the day session's hours can still answer.
	trading := c.lineTradingDay(ctx, state, alerts, now, morningDue || eveningDue && clock < lineEveningAsk)
	premarket := linePremarket(alerts, day)
	weekday := now.Weekday() != time.Saturday && now.Weekday() != time.Sunday
	// While the watchdog is mid-run the last result the Owner was told stands.
	// A watchdog with no result to read is said to have none.
	health := host
	if checking {
		health = state.Host
	}
	// An Evidence chain the Runtime marked invalid refuses every entry.
	chain := recoveryExists(c.recovery.evidenceInvalidPath())
	if morningDue && (trading == "open" || trading == "unknown" && weekday) && (premarket != "" || clock >= lineMorningAnyway) {
		messages = append(messages, lineMessage{key: morning, routine: true, text: func() string {
			return lineMorningText(now, trading, gate, schedule, health, premarket, chain, c.linePositions(ctx))
		}, settle: single(morning)})
	}
	if eveningDue && trading == "open" {
		switching := recoveryExists(filepath.Join(c.cfg.StateDir, "paper-switch.pending.json")) || recoveryExists(filepath.Join(c.cfg.StateDir, "host-control-install.pending.json"))
		// A release switch runs after the close; the report waits for it.
		if !switching || clock >= lineEveningAnyway {
			messages = append(messages, lineMessage{key: evening, routine: true, text: func() string {
				performance := c.linePerformance(ctx, day)
				if _, _, closed := lineDayResult(performance, day); !closed && clock < lineEveningBooks {
					return ""
				}
				return lineEveningText(now, gate, schedule, health, chain, switching, lineDayNotes(alerts, day, state.Done), performance, c.linePositions(ctx))
			}, settle: single(evening)})
		}
	}
	return messages
}

// lineEvents lists what happened and was not told yet: the alerts in the
// order they were recorded, then the Gate and the watchdog as they stand.
func lineEvents(state *lineNotifyState, now, since time.Time, gate, host, schedule string, alerts []lineAlert) []lineEvent {
	day, clock := now.Format(time.DateOnly), now.Format("15:04")
	events, queued := []lineEvent{}, map[string]bool{}
	for _, alert := range alerts {
		if !alert.pushed() || alert.at.Before(since) || now.Sub(alert.at) > lineNotifyAlertFresh {
			continue
		}
		key := "alert:" + alert.at.Format(time.DateOnly) + ":" + alert.component + "-" + alert.status
		if alert.component == "release" && alert.status == "failed" && alert.recovery {
			// A switch left unfinished is told even after a failed switch that
			// went back to the old version was told the same day.
			key += "-recovery"
		}
		if _, told := state.Done[key]; told || queued[key] {
			continue
		}
		queued[key] = true
		events = append(events, lineEvent{key: key, line: alert.at.Format("15:04") + " " + lineAlertLine(alert)})
	}
	switch {
	case state.Gate == "":
		state.Gate = gate
	case state.Gate == gate:
		state.GateSeen = 0
	case gate == "present" && state.GateSeen == 0:
		// A Gate seen for the first time may be a safety close still at work;
		// it is told when the next check still finds it.
		state.GateSeen = 1
	default:
		kind := map[string]string{"present": "locked", "absent": "unlocked"}[gate]
		key := fmt.Sprintf("gate:%s:%s-%d", day, kind, state.GateCount+1)
		if state.GateCount >= lineNotifyGateDailyLimit {
			// A Gate that keeps coming and going is told a bounded number of
			// times a day.
			state.Done[key] = "dropped_gate_limit"
			lineTold(state, key)
		} else {
			events = append(events, lineEvent{key: key, line: clock + " " + lineGateLine(kind, schedule)})
		}
	}
	switch {
	case host == "":
	case state.Host == "":
		state.Host = host
	case state.Host != host:
		key := "host:" + day + ":" + host
		if _, told := state.Done[key]; told {
			// The same turn was already told today.
			lineTold(state, key)
		} else {
			events = append(events, lineEvent{key: key, line: clock + " " + lineHostLine(host)})
		}
	}
	return events
}

// lineTold records what telling an event (or giving it up) changes in what
// the Owner was last told about the Gate and the watchdog. The key alone says
// it, so a message retried from the state file settles like a fresh one.
func lineTold(s *lineNotifyState, key string) {
	parts := strings.SplitN(key, ":", 3)
	if len(parts) != 3 {
		return
	}
	switch parts[0] {
	case "gate":
		switch {
		case strings.HasPrefix(parts[2], "locked-"):
			s.Gate = "present"
		case strings.HasPrefix(parts[2], "unlocked-"):
			s.Gate = "absent"
		default:
			return
		}
		s.GateSeen, s.GateCount = 0, s.GateCount+1
	case "host":
		if parts[2] == "ok" || parts[2] == "failed" {
			s.Host = parts[2]
		}
	}
}

// lineStanding reports an event about a state that lasts, the Gate or the
// watchdog's result, as opposed to an alert recorded at one moment.
func lineStanding(key string) bool {
	return strings.HasPrefix(key, "gate:") || strings.HasPrefix(key, "host:")
}

// lineSays is what an event about the Gate or the watchdog tells, without the
// day and the count of its key: "gate:locked", "host:failed". It is empty for
// an alert, which is one recorded moment and keeps its key.
func lineSays(key string) string {
	parts := strings.SplitN(key, ":", 3)
	if len(parts) != 3 || !lineStanding(key) {
		return ""
	}
	turn, _, _ := strings.Cut(parts[2], "-")
	return parts[0] + ":" + turn
}

// lineBatchKey names a combined message by the events it carries.
func lineBatchKey(keys []string) string {
	date := "0000-00-00"
	if len(keys) > 0 {
		if parts := strings.SplitN(keys[0], ":", 3); len(parts) >= 2 {
			date = parts[1]
		}
	}
	sum := sha256.Sum256([]byte(strings.Join(keys, "\n")))
	return "events:" + date + ":" + hex.EncodeToString(sum[:8])
}

// lineEventMessage is the one message that tells events: the keys it carries
// name it across retries, and its text is fixed at the time it is first sent
// (at, an RFC 3339 time). A retry is that same text under that same time.
func lineEventMessage(keys []string, text, at string) lineMessage {
	return lineMessage{
		key:   lineBatchKey(keys),
		stamp: at,
		text:  func() string { return text },
		freeze: func(s *lineNotifyState) {
			s.Batch, s.BatchText, s.BatchAt = keys, text, at
		},
		settle: func(s *lineNotifyState, outcome string) {
			for _, key := range keys {
				s.Done[key] = outcome
				lineTold(s, key)
			}
			s.Batch, s.BatchText, s.BatchAt = nil, "", ""
		},
	}
}

func lineUnitField(unit any, key string) string {
	fields, _ := unit.(map[string]any)
	value, _ := fields[key].(string)
	return value
}

// lineHostHealth reads the watchdog's last result: "ok", "failed", or "" when
// there is none to read. Only a watchdog whose timer is running and that has
// finished a run since the host started can say "ok": systemd shows a unit it
// never ran as inactive with the result success. checking reports a run in
// progress, during which the last result the Owner was told still stands.
func lineHostHealth(service, timer any) (result string, checking bool) {
	if lineUnitField(service, "LoadState") != "loaded" {
		return "", false
	}
	active := lineUnitField(service, "ActiveState")
	if active == "failed" || active == "inactive" && lineUnitField(service, "Result") != "success" {
		return "failed", false
	}
	if lineUnitField(timer, "LoadState") != "loaded" || lineUnitField(timer, "ActiveState") != "active" {
		return "", false
	}
	switch active {
	case "activating", "deactivating":
		return "", true
	case "inactive":
		if ran := lineUnitField(service, "InactiveEnterTimestamp"); ran != "" && ran != "n/a" {
			return "ok", false
		}
	}
	return "", false
}

// lineScheduleOn reports the trading schedule: "on" when the tick timer is
// enabled and active, "off" when it is loaded but not, "" when unknown.
func lineScheduleOn(unit any) string {
	if lineUnitField(unit, "LoadState") != "loaded" {
		return ""
	}
	if lineUnitField(unit, "UnitFileState") == "enabled" && lineUnitField(unit, "ActiveState") == "active" {
		return "on"
	}
	return "off"
}

// lineAlerts reads the alerts of the last lineNotifyAlertWindow, pending and
// acknowledged alike, oldest first. An alert that cannot be read is skipped:
// it cannot be described.
func lineAlerts(cfg Config, now time.Time) []lineAlert {
	alerts := []lineAlert{}
	pending := filepath.Join(cfg.StateDir, alertsDirectory)
	for _, dir := range []string{pending, filepath.Join(pending, alertsAcknowledged)} {
		names, err := alertFiles(dir)
		if err != nil {
			continue
		}
		for _, name := range names {
			if !alertFile.MatchString(name) {
				continue
			}
			at, err := time.Parse("20060102T150405Z", name[:16])
			if err != nil || now.Sub(at) > lineNotifyAlertWindow || at.Sub(now) > time.Minute {
				continue
			}
			raw, err := readBounded(filepath.Join(dir, name), alertMaximumBytes)
			if err != nil {
				continue
			}
			var message recoveryObject
			if json.Unmarshal(raw, &message) != nil {
				continue
			}
			alert := lineAlert{at: at.In(paperday.Taipei()), component: recoveryString(message, "component"), status: recoveryString(message, "status"), severity: recoveryString(message, "severity"), category: recoveryString(message, "category")}
			if !alertToken.MatchString(alert.component) || !alertToken.MatchString(alert.status) {
				continue
			}
			if !recoveryHas([]string{"info", "attention", "failure"}, alert.severity) {
				alert.severity = alertSeverity(alert.status)
			}
			if code := recoveryString(message, "error_code"); publicCodePattern.MatchString(code) {
				alert.code = code
			}
			outcome := recoveryMap(message["outcome"])
			alert.restored = outcome["original_restored"] == true
			alert.recovery = outcome["recovery_required"] == true || outcome["requires_recovery"] == true
			alerts = append(alerts, alert)
		}
	}
	sort.SliceStable(alerts, func(i, j int) bool { return alerts[i].at.Before(alerts[j].at) })
	return alerts
}

// linePremarket is the status of the day's latest 08:15 decision alert, ""
// when there is none.
func linePremarket(alerts []lineAlert, day string) string {
	status := ""
	for _, alert := range alerts {
		if alert.component == "premarket" && alert.at.Format(time.DateOnly) == day {
			status = alert.status
		}
	}
	return status
}

// lineTradingDay answers whether today is an exchange trading day: "open",
// "closed" or "unknown". An accepted 08:15 decision proves an open day; else,
// when ask is set, the Runtime's calendar is asked. The calendar resolves the
// day session from 08:00 to 14:59 only, so its "closed" counts only when the
// answer came back within those hours.
func (c *Controller) lineTradingDay(ctx context.Context, state *lineNotifyState, alerts []lineAlert, now time.Time, ask bool) string {
	day := now.Format(time.DateOnly)
	if value := state.TradingDay[day]; value == "open" || value == "closed" {
		return value
	}
	answer := "unknown"
	for _, alert := range alerts {
		if alert.at.Format(time.DateOnly) != day {
			continue
		}
		if alert.component == "premarket" && alert.status != "failed" {
			answer = "open"
			break
		}
	}
	if answer == "unknown" && ask {
		raw, err := hostRun(ctx, c.cfg, "line_calendar_unavailable", 20*time.Second, "docker", "exec", c.cfg.Paper, "/opt/aiql/bin/entrypoint", "quant-cloud-runtime", "paper-portfolio", "exchange-date", "--repository-root", "/opt/aiql", "--session", "day")
		if err == nil {
			var value recoveryObject
			if DecodeLastObject(raw, &value) == nil {
				switch recoveryString(value, "status") {
				case "resolved":
					if recoveryString(value, "trading_date") == day {
						answer = "open"
					}
				case "closed_session":
					// A calendar that ends before today cannot say closed, and
					// neither can an answer that may have been worked out after
					// the day session's hours (a slow run at 14:59).
					after := c.now()
					if through := recoveryString(value, "calendar_known_through"); recoveryDate.MatchString(through) && through >= day && after.Format(time.DateOnly) == day && after.Hour() >= 8 && after.Hour() <= 14 {
						answer = "closed"
					}
				}
			}
		}
	}
	if answer != "unknown" {
		state.TradingDay[day] = answer
	}
	return answer
}

// linePositionsView and linePerformanceView are the few fields the two daily
// messages read from the Dashboard's read API (internal/dashboard's
// PortfolioPositionsResponse and HistoricalPerformanceResponse).
type linePositionsView struct {
	Status    string `json:"status"`
	Positions []struct {
		Contracts        int     `json:"contracts"`
		EntryTradingDate *string `json:"entry_trading_date"`
	} `json:"positions"`
	Account struct {
		UnrealizedPNLTWD *float64 `json:"unrealized_pnl_twd"`
	} `json:"account"`
}

type linePerformanceView struct {
	Daily []struct {
		TradingDate       string   `json:"trading_date"`
		NetRealizedPNLTWD *float64 `json:"net_realized_pnl_twd"`
		VerifiedTrades    *int     `json:"verified_trades"`
	} `json:"daily"`
}

// lineRead is one GET to the Paper container's read API socket, the same
// read-only projection the Dashboard shows.
func (c *Controller) lineRead(ctx context.Context, target string, value any) bool {
	body, status, err := dashboardReadBody(ctx, filepath.Join(c.cfg.Root, "paper", paperReadAPIDirectory, paperReadAPISocket), target)
	return err == nil && status == http.StatusOK && json.Unmarshal(body, value) == nil
}

// linePositions and linePerformance return nil when the projection cannot be
// read; the message then says so instead of guessing.
func (c *Controller) linePositions(ctx context.Context) *linePositionsView {
	var view linePositionsView
	if !c.lineRead(ctx, "/portfolio/positions", &view) {
		return nil
	}
	return &view
}

func (c *Controller) linePerformance(ctx context.Context, day string) *linePerformanceView {
	var view linePerformanceView
	if !c.lineRead(ctx, "/history/performance?range=custom&from="+day+"&to="+day, &view) {
		return nil
	}
	return &view
}

// lineDayResult returns the day's closed round trips and their net realized
// P&L once the ledger proves the day; before that the day is not closed.
func lineDayResult(view *linePerformanceView, day string) (int, float64, bool) {
	if view == nil {
		return 0, 0, false
	}
	for _, point := range view.Daily {
		if point.TradingDate == day && point.NetRealizedPNLTWD != nil && point.VerifiedTrades != nil {
			return *point.VerifiedTrades, *point.NetRealizedPNLTWD, true
		}
	}
	return 0, 0, false
}

// lineHeld returns the contracts held and how many of them were entered on
// day; false when the book cannot be read or contradicts its own status.
func lineHeld(view *linePositionsView, day string) (int, int, bool) {
	if view == nil || view.Status != "flat" && view.Status != "holding" {
		return 0, 0, false
	}
	held, entered := 0, 0
	for _, lot := range view.Positions {
		held += lot.Contracts
		if lot.EntryTradingDate != nil && *lot.EntryTradingDate == day {
			entered += lot.Contracts
		}
	}
	if (view.Status == "flat") != (held == 0) {
		return 0, 0, false
	}
	return held, entered, true
}

// lineMoney writes a TWD amount as a signed whole number with separators.
func lineMoney(value float64) string {
	amount := int64(math.Round(value))
	sign := ""
	switch {
	case amount > 0:
		sign = "+"
	case amount < 0:
		sign, amount = "-", -amount
	}
	digits := strconv.FormatInt(amount, 10)
	for i := len(digits) - 3; i > 0; i -= 3 {
		digits = digits[:i] + "," + digits[i:]
	}
	return sign + digits
}

// lineAlertLabel names an alert the way the Owner talks about it.
func lineAlertLabel(alert lineAlert) string {
	switch alert.component + "/" + alert.status {
	case "premarket/failed":
		return "盤前判斷失敗"
	case "premarket/fallback":
		return "盤前判斷改用備援結果"
	case "session/failed":
		return "盤中檢查失敗"
	case "eod/safe":
		return "提早收盤（已確認帳戶安全）"
	case "eod/failed":
		return "安全收盤沒有完成"
	case "review/attention":
		return "收盤後檢視待確認"
	case "release/failed":
		return "換版失敗"
	case "release/committed_cleanup_pending":
		return "換版後的清理還沒做完"
	}
	if alert.component == "broker" && strings.HasPrefix(alert.status, "flat-") {
		return "連不上永豐（空手，略過）"
	}
	return "警示 " + alert.component + "／" + alert.status
}

// lineAlertLine adds what the alert itself says about the cause or the
// outcome: the failure's category, or how a failed release ended.
func lineAlertLine(alert lineAlert) string {
	line := lineAlertLabel(alert)
	switch {
	case alert.component == "release" && alert.status == "failed":
		switch {
		case alert.recovery:
			line += "，還沒收尾，需要處理"
		case alert.restored:
			line += "，已回到原來的版本"
		}
		if alert.code != "" {
			line += "（代碼 " + alert.code + "）"
		}
	case alert.component == "eod" && alert.status == "failed":
		line += "，需要處理"
	}
	if word := map[string]string{"external": "券商或資料來源的問題", "data": "市場資料缺少或不能用", "program": "程式自己的問題"}[alert.category]; word != "" && alert.severity == "failure" && alert.component != "release" {
		line += "（" + word + "）"
	}
	return line
}

func lineGateLine(kind, schedule string) string {
	if kind == "locked" {
		return "安全鎖鎖上了，Paper 暫停，解鎖後才會恢復"
	}
	switch schedule {
	case "on":
		return "安全鎖解開了，排程開著"
	case "off":
		return "安全鎖解開了，排程還沒重開"
	}
	return "安全鎖解開了"
}

func lineHostLine(host string) string {
	if host == "failed" {
		return "主機健康檢查沒過（Paper 容器、券商連線、Live 保持關閉，有一項不正常），主機每 5 分鐘會再檢查並試著修復"
	}
	return "主機健康檢查恢復正常"
}

// lineEventText is the message for what just happened: one sentence for one
// event, a short list for several.
func lineEventText(events []lineEvent) string {
	if len(events) == 1 {
		return lineNotifyTag + events[0].line + "。"
	}
	lines := []string{lineNotifyTag + fmt.Sprintf("狀態通知（%d 件）", len(events))}
	for _, event := range events {
		lines = append(lines, "・"+event.line)
	}
	return strings.Join(lines, "\n")
}

// lineMorningText answers whether Paper can trade today. What stops trading
// (a Gate, a schedule that is off) and what only needs a look are named in
// the verdict; the rest is listed as fine.
func lineMorningText(now time.Time, trading, gate, schedule, host, premarket string, chain bool, positions *linePositionsView) string {
	stops, concerns, fine := []string{}, []string{}, []string{}
	if gate == "present" {
		stops = append(stops, "安全鎖鎖著")
	} else {
		fine = append(fine, "安全鎖沒有")
	}
	if chain {
		stops = append(stops, "紀錄鏈無效（不會進場）")
	}
	switch schedule {
	case "on":
		fine = append(fine, "排程開著")
	case "off":
		stops = append(stops, "排程關著")
	default:
		concerns = append(concerns, "排程狀態讀不到")
	}
	switch host {
	case "ok":
		fine = append(fine, "主機檢查正常")
	case "failed":
		concerns = append(concerns, "主機健康檢查沒過")
	default:
		concerns = append(concerns, "主機健康檢查讀不到結果")
	}
	switch premarket {
	case "ready", "runtime":
		fine = append(fine, "盤前判斷完成")
	case "fallback":
		concerns = append(concerns, "盤前判斷改用備援結果")
	case "failed":
		concerns = append(concerns, "盤前判斷失敗")
	default:
		concerns = append(concerns, "盤前判斷還沒有結果")
	}
	if trading != "open" {
		concerns = append(concerns, "行事曆讀不到，不確定今天是不是交易日")
	}
	verdict := "今天可以交易"
	switch {
	case len(stops) > 0:
		verdict = "今天不能交易：" + strings.Join(append(stops, concerns...), "、")
	case len(concerns) > 0:
		verdict = "今天要注意：" + strings.Join(concerns, "、")
	}
	text := lineNotifyTag + now.Format("01/02") + " " + verdict + "。"
	if len(fine) > 0 {
		text += strings.Join(fine, "、") + "。"
	}
	switch held, _, known := lineHeld(positions, now.Format(time.DateOnly)); {
	case !known:
		text += "目前部位讀不到。"
	case held == 0:
		text += "目前空手。"
	default:
		text += fmt.Sprintf("目前留倉 %d 口。", held)
	}
	return text
}

// lineDayNotes lists what went wrong today for the evening report, each kind
// once with its count: the day's failure and attention alerts, the safety
// close, and the Gate and watchdog events the Owner was told.
func lineDayNotes(alerts []lineAlert, day string, told map[string]string) []string {
	order, count := []string{}, map[string]int{}
	note := func(label string) {
		if count[label] == 0 {
			order = append(order, label)
		}
		count[label]++
	}
	for _, alert := range alerts {
		if alert.at.Format(time.DateOnly) == day && (alert.pushed() || alert.severity == "attention") {
			note(lineAlertLabel(alert))
		}
	}
	locked := 0
	for key := range told {
		if strings.HasPrefix(key, "gate:"+day+":locked-") {
			locked++
		}
	}
	for ; locked > 0; locked-- {
		note("安全鎖鎖上過")
	}
	if _, failed := told["host:"+day+":failed"]; failed {
		note("主機健康檢查沒過")
	}
	notes := []string{}
	for _, label := range order {
		if count[label] > 1 {
			label += " ×" + strconv.Itoa(count[label])
		}
		notes = append(notes, label)
	}
	return notes
}

// lineEveningText is the report after the close: whether anything traded, the
// day's realized P&L once the ledger proves it, what is held, the day's
// alerts, and how the Gate, the schedule and the watchdog stand.
func lineEveningText(now time.Time, gate, schedule, host string, chain, switching bool, notes []string, performance *linePerformanceView, positions *linePositionsView) string {
	day := now.Format(time.DateOnly)
	trades, net, closed := lineDayResult(performance, day)
	held, entered, known := lineHeld(positions, day)
	result := ""
	switch {
	case !closed:
		result = "今天的損益帳還沒結出來。"
	case trades > 0:
		result = fmt.Sprintf("今天平倉 %d 筆，淨損益 %s 元。", trades, lineMoney(net))
	case known && entered == 0:
		result = "今天沒有交易。"
	default:
		result = "今天沒有平倉。"
	}
	if known && entered > 0 {
		result += fmt.Sprintf("今天新進場 %d 口。", entered)
	}
	switch {
	case !known:
		result += "目前部位讀不到。"
	case held == 0:
		result += "目前空手。"
	default:
		result += fmt.Sprintf("目前留倉 %d 口", held)
		if value := positions.Account.UnrealizedPNLTWD; value != nil {
			result += "（未實現 " + lineMoney(*value) + " 元）"
		}
		result += "。"
	}
	lines := []string{lineNotifyTag + now.Format("01/02") + " 收盤報告", result}
	if len(notes) == 0 {
		lines = append(lines, "今天沒有警示。")
	} else {
		lines = append(lines, "今天的警示："+strings.Join(notes, "、")+"。")
	}
	standing := "安全鎖沒有"
	if gate == "present" {
		standing = "安全鎖鎖著"
	}
	switch schedule {
	case "on":
		standing += "、排程開著。"
	case "off":
		standing += "、排程關著。"
	default:
		standing += "、排程狀態讀不到。"
	}
	// The watchdog's turns are told once a day each; a failure that stands at
	// the report is said again here.
	if host == "failed" {
		standing += "主機健康檢查現在沒過。"
	}
	if chain {
		standing += "紀錄鏈無效，之後不會進場。"
	}
	if switching {
		standing += "換版還在進行中。"
	}
	return strings.Join(append(lines, standing), "\n")
}
