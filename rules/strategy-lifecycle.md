# 策略生命週期

```text
idea
→ backtested
→ provisional_paper（可選的模擬觀察階段）
→ experimental_paper
→ validated_candidate
→ live_eligible
→ live
→ suspended／retired
```

規則：

- Research Agent 只能建立 `idea`。
- Candidate 必須聲明適用與禁止的 Market Regime、Regime 改變時的退出規則、無合格狀態時的現金退路，以及實際決策所需的最低信心。
- Regime 規格、策略規則或適用狀態改變，必須建立新版本並重新走完整生命週期。
- 持倉跨越日盤、夜盤、休市時段或週末屬於策略規則的一部分；從Session內歸零改為跨Session持有時，必須建立新策略版本，並補齊對應Session資料、跳空、流動性、成本、保證金、停損可執行性、持倉監控及Broker資格。
- Backtest Agent 只能產生回測證據。
- `provisional_paper`：`idea`／`backtested` Candidate 以凍結證據（Paper 主機 Development 環境的凍結重跑，證據種類 `development`；2026-10-22 前在 AWS Development 環境凍結的 `aws_development` 證據照舊有效）通過 `rules/provisional-paper-admission-1.1.0.yaml` 的歷史准入後，由 `strategy admit-provisional` 進入。只允許 TMF 模擬資本與 Paper Broker、1 口、TWD 4,000 絕對計畫損失上限；候選宣告 `lane`：`day`（日盤進出、13:43 歸零）或 `multi_day`（日盤進場、最多持有 20 個交易日、事前宣告跨夜與週末壓力、Regime 門檻 0.60～0.85）；roster 最多 7 個，滿額依 FIFO 排隊，不以短期績效淘汰；完成一次含 Risk 退出、歸零、對帳與 trace 的完整模擬回合後，取得與 `experimental_paper` 相同的選擇資格。它不是 Validation 結果，不產生 Live 資格，Qualification 權限為否。
- Validation Agent 決定歷史 Validation 結果是否為 `rejected`、`needs_revision` 或 `validated_candidate`，並與 Portfolio Agent 共同判斷 `experimental_paper` Qualification 與 Live Evidence Sufficiency。
- Validation 必須驗證不同 Regime 的證據及禁止 Regime 的零曝險，不得只看全期間總績效。
- 新策略使用 `rules/active-validation-policy.yaml` 選取的活動版本；目前為 2.1.0，不要求每個時間窗都獲利，分開判定完整性、整體優勢、Walk Forward、參數穩定性與成本韌性。
- `return_seeking` 與 `regime_specialist` 必須有正向整體樣本外優勢；`hedge` 必須以 Portfolio 邊際風險貢獻驗證，目前 CLI 未支援時不得升級。
- 已完成的 Validation Decision 不得因政策更新而追溯覆寫；如需重新研究，必須使用未受污染的新資料或新策略版本。
- `backtested`或`validated_candidate`在成功Backtest、完整性、現實成本、實際商品帳戶風險、Signal Runtime及Paper Broker能力通過後，可由Agent自主進入`experimental_paper`；已`rejected`或`needs_revision`不得進入。
- `experimental_paper`只允許模擬資本與Paper Broker，不需要固定前瞻天數或交易數，也不產生Live資格。
- Agent可自主啟用、暫停、替換及淘汰`experimental_paper`策略，必須保存Qualification與理由。
- 活動Mandate允許時，Validation Agent與Portfolio Agent可在上述跨Session資格及Risk Tool全部通過後，自主決定該策略是否在Paper使用隔夜或週末持倉；不得把這項自主權套用到仍要求Session結束歸零的舊策略版本。
- `live_eligible`由Validation Agent與Portfolio Agent依`workspace/decisions/2026-10-31-paper-to-live-admission.md`的門檻（Paper已平倉筆數、交易日、淨損益、訊號一致、回撤、營運異常、帳戶）逐策略建議；全部擋人條件通過前不得建議。
- 第一次`live`、實際入金及提高絕對風險限額必須由人類批准。
- 任一階段的資料、假設或風控失效時，可立即降級或停止。
- 策略版本、資料版本與驗證結果必須一起保存。
- Portfolio Agent在Paper可選擇與當前Market Regime相符且通過Experimental Paper Qualification的策略；Live只能選擇`live_eligible`或`live`。沒有合格策略時必須持有現金或不交易。
