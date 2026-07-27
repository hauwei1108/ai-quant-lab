---
decision_id: tmf-cross-session-candidate-rejection-20260727
created_at: 2026-07-27T23:48:04+08:00
owner: Validation Agent
status: rejected
decision_type: exploratory_candidate_qualification
impact_scan_status: completed
unresolved_items: 0
---

# TMF價格衝擊跨Session Candidate拒絕

## 決定

`tmf-day-price-shock-cross-session-reversal 0.1.0`拒絕進入帳戶風險與Experimental Paper資格評估。

## 理由

Baseline整體為正，但相較同訊號在05:00平倉的基準少賺`3,637`點。跨Session是本Candidate唯一新增的經濟假設；該假設未帶來正向增量，且引入不可交易閉市區間與跳空停損滑價。

## 後續

本版本保持`backtested`證據狀態，不取得Validation、Portfolio、Risk、Broker、Paper或Live權限。若未來提出不同的跨Session經濟機制，必須建立新Candidate版本與新的事前Plan，不得覆寫本結果。

## 決策影響掃描

初次掃描與固定點重掃均確認：只有研究證據、生命週期、報告與記憶需同步；既有策略、活動Context、Risk、Broker及Automation不變，未處理項目為0。
