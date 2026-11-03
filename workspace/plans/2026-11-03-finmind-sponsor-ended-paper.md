# 方案：FinMind sponsor 停訂後的 Paper 收尾（拿掉兩個策略、B1 改用永豐分鐘價）

日期：2026-11-03（台北）
Owner 指示：2026-11-03 15:01「那不用 成本太高了」（不續訂 FinMind sponsor）；15:15 決策卡選「B1 改用永豐分鐘資料」。
本檔不授予任何 Paper 權限；換版前另外問 Owner。

## 目標

Paper 換到新 Release：公股銀行、借券費率兩個策略下架，B1 的 TX 13:30 價改由永豐（Shioaji）取得。完成條件：`status` 顯示 5 個策略（E1、T1、B1、類股相對強弱、夜盤價格衝擊）、0 部位、計時器正常；換版後約 6 個交易日起 08:47 B1 跑完訊號，理由不是「資料缺」（`basis_input_missing`／`previous_completed_session_missing`）。

## 現況（已查證）

- 11/3 14:43 Development `run-tool`：FinMind 公股銀行回 `finmind_http_error` HTTP 400；免費的加權指數（`taiex-price-index`）同一把金鑰抓得到。15:03 FinMind 逐筆（`futures-kbars-from-tick`）也回 HTTP 400。金鑰有效，付費等級資料被擋。
- Paper 盤前判斷：10/30 三個日盤策略資料齊；11/2 借券費率 `market_data_unavailable`；11/3 公股銀行也缺。
- B1 每日盤前由主機抓 TX 前一交易日 FinMind 逐筆分鐘棒（`internal/papercontrol/capability_market.go` `marketRootTXTick`），歷史由 Development 種子（到 10/30）。11/2 那天已經沒抓到，B1 從 11/4 起會判資料缺。
- 永豐分鐘價：Paper 容器已能用 `market session-evidence`（Shioaji 正式行情、唯讀、不查帳戶）取完整日盤一分鐘 K 棒，夜盤策略每天在用（TMF，`capability_night.go`），已實際觀察。指令支援 TX，但營運模式只接受當天日期（收盤後）；最近 7 天內的日期只能用演練旗標。
- FinMind 逐筆分鐘棒與永豐分鐘棒在 TX 2026-10-01～10-28 的 OHLC 逐筆相同（`workspace/research/cycles/research-20261030-bull-bear-day-candidates/data/finmind-tick-minute-bars-validation.yaml`）。

## 做法

1. **下架兩個策略**：從 Paper roster（`workspace/context/paper-aws-host-20261027-roster.json` 與新 Release 的 Context）移除 `tmf-government-bank-support-sideway-rebound-provisional`、`tmf-securities-lending-fee-sideway-rebound-provisional`；策略狀態改成退出 Paper（理由：資料來源停訂，不是績效）；主機不再同步這兩個 FinMind 資料根。上限照「隨策略數放大」的決定（`workspace/decisions/2026-11-01-paper-caps-scale-with-strategy-count.md`）各減 1 口與 4,000。
2. **B1 改用永豐 13:30 價**：
   - 每個交易日 14:00（收盤後 15 分鐘，排在日盤 finalize 之前），主機用 `market session-evidence --product TX` 取當天完整日盤近月與次月 K 棒，存成 `workspace/data/market/session-evidence/tx-basis-<日期>.json`；近月到期日不抓（規則本來就跳過）。抓失敗只讓那天缺價差，不影響其他工作。
   - B1 訊號讀價差歷史時：10/30（含）以前沿用已凍結的 FinMind 逐筆歷史，之後讀永豐。證據裡兩段來源都列出來。
   - 停用每日盤前的 FinMind 逐筆同步。加權指數收盤（免費）照舊。
3. **11/2 到換版日的缺口不補**（實作時查證更正）：B1 的規則只看前 5 個同合約交易日的價差，缺的日子只讓之後 5 個交易日判資料缺；換版後第一次抓到資料起約 6 個交易日 B1 就恢復，不需要補資料，也沒有換版期限。
4. **Release PR**：程式、Context、上限一起走一個 PR（交易／Paper 路徑），合併後在盤外換版（`upgrade-paired`），換版前問 Owner。

## 不做

- 不改 B1 的凍結參數或回測結論（價格來源換成逐筆相同的永豐資料）。
- 研究用的 FinMind 分鐘棒（日盤到 10/30、夜盤到 10/29）不再更新；之後研究要分鐘棒時改用永豐歷史 K 棒，另開 issue。
- 其他仍用 FinMind 的資料（期貨日線、加權指數）實作時逐一確認是免費等級；若有付費資料另外回報。

## 驗證

- Go：`go test ./internal/papercontrol/...`；Python：B1 訊號在「FinMind 到 10/30＋永豐之後」的混合歷史下，與純 FinMind 在 10/28 以前的結果相同（同一批 29 筆 TMF 交易）。
- 改到 Paper 控制，回報前跑 `safety-reviewer`。
- 換版後：`status` 5 個策略；第一個交易日 14:00 有 `tx-basis-<日期>.json`；約 6 個交易日後 08:47 B1 有訊號理由且不是資料缺；兩個下架策略不再出現在盤前候選。

## 估工

程式與測試約 1 天；建置、換版約半天。沒有換版期限。

## 回退

換版失敗由 `upgrade-paired` 自動還原原 Release；新版有問題時換回 `paper-aws-20261102-probe-4025cb5d`（B1 會回到資料缺、空手）。
