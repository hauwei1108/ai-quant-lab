package dashboard

import (
	"strings"
	"time"
)

func (d dashboardData) evidenceAsOf() *time.Time {
	var latest time.Time
	for _, event := range d.runtimeEvents {
		if event.createdAt.In(taipei).Format(time.DateOnly) == d.tradingDate && event.createdAt.After(latest) {
			latest = event.createdAt
		}
	}
	for _, event := range d.operationEvents {
		if !event.replay && event.at.After(latest) {
			latest = event.at
		}
	}
	if d.agent.portfolioPNL != nil && d.agent.portfolioPNL.asOf != nil && d.agent.portfolioPNL.asOf.After(latest) {
		latest = *d.agent.portfolioPNL.asOf
	}
	if latest.IsZero() {
		return nil
	}
	return timePtr(latest)
}

// An event succeeding at another stage (notably safety cleanup) cannot erase
// an execution failure. A later result for the same stage can recover it.
func (d dashboardData) executionFailure() *operationEvent {
	latest := map[string]operationEvent{}
	captureSuccess := map[string]time.Time{}
	for _, event := range d.operationEvents {
		if event.replay || event.tradingDate != d.tradingDate {
			continue
		}
		stage := event.stage
		if stage == "agent.decision" && stringValue(event.details, "phase") == "intraday" {
			// A proposal is not execution. Its absence remains visible in the
			// advisory/diagnostic views; the session result determines execution.
			continue
		}
		if stage == "paper-day.capture-input" && event.status == "succeeded" {
			key := captureScope(event.cycleID, event.tradingDate)
			if event.at.After(captureSuccess[key]) {
				captureSuccess[key] = event.at
			}
		}
		if stage != "paper-day.capture-input" && stage != "paper-day.session" && stage != "paper-day.eod-safety" && stage != "agent.decision" && !strings.HasPrefix(stage, "paper-portfolio.") && !strings.HasPrefix(stage, "input.capture.") && !strings.HasPrefix(stage, "broker.") {
			continue
		}
		key := event.cycleID + ":" + stage
		previous, exists := latest[key]
		if !exists || !event.at.Before(previous.at) {
			latest[key] = event
		}
	}
	var failure *operationEvent
	for _, event := range latest {
		if event.status != "failed" {
			continue
		}
		if strings.HasPrefix(event.stage, "input.capture.") || event.stage == "paper-day.capture-input" {
			if at, ok := captureSuccess[captureScope(event.cycleID, event.tradingDate)]; ok && !at.Before(event.at) {
				continue
			}
			if d.agent.advice != nil && d.agent.advice.PositionEffect == "none" && d.agent.advice.At != nil && d.decision != nil && d.decision.At != nil && event.at.After(*d.decision.At) && !event.at.After(*d.agent.advice.At) {
				// The recorded advice-only review follows the Runtime's independent
				// midday risk/data check. It explicitly permits unavailable advice.
				continue
			}
		}
		if failure == nil || event.at.After(failure.at) || event.at.Equal(failure.at) && strings.HasPrefix(event.stage, "input.capture.") {
			copy := event
			failure = &copy
		}
	}
	return failure
}

func captureScope(cycleID, date string) string {
	compact := strings.ReplaceAll(date, "-", "")
	if cycleID == "agent-paper-"+compact || cycleID == "paper-day-"+compact {
		return "daily:" + date
	}
	return cycleID
}

func observedFillPrice(details map[string]any, effect string) *float64 {
	if value, ok := floatValuePtr(details, "fill_price_twd"); ok && *value > 0 {
		return value
	}
	key := ""
	if effect == "entry" {
		key = "entry_price_twd"
	} else if effect == "exit" {
		key = "exit_price_twd"
	}
	if value, ok := floatValuePtr(details, key); key != "" && ok && *value > 0 {
		return value
	}
	return nil
}

func (d dashboardData) executionSummary() ExecutionSummary {
	result := ExecutionSummary{Message: "尚無完整執行結果", AsOf: d.evidenceAsOf()}
	if d.completed() {
		result.Message = "已保存完整日盤結果與安全收尾紀錄"
		return result
	}
	if failure := d.executionFailure(); failure != nil {
		result.FailedStage, result.ErrorCode, result.AsOf = stringPtr(failure.stage), stringPtr(failure.errorCode), timePtr(failure.at)
		switch {
		case failure.stage == "input.capture.premarket_binding":
			result.Message = "缺少有效的同日盤前決策，盤中流程未完成"
		case failure.stage == "input.capture.market_evidence":
			result.Message = "市場資料準備失敗，未能繼續決策"
		case strings.Contains(failure.stage, "capture"):
			result.Message = "交易資料準備失敗，當日流程未完成"
		case strings.HasPrefix(failure.stage, "broker."):
			result.Message = "券商查核或執行出現異常，請查看交易與安全狀態"
		default:
			result.Message = "交易流程執行失敗；安全收尾結果另列於部位資訊"
		}
		return result
	}
	if d.position.known && d.position.contracts != 0 {
		result.Message = "目前有持倉，交易週期尚未完成"
	} else if d.agent.explicitCash || d.decision != nil && d.decision.Action == "cash" {
		result.Message = "策略決定空手，等待當日收尾"
	} else if d.position.known {
		result.Message = "已確認沒有持倉，但尚無完整的當日執行結果"
	}
	return result
}
