# Validation／Portfolio → 每日營運團隊交接

## 執行週期與時間

- 決策與整合日：2026-07-27
- 第一個完整雙策略 Paper 交易日：2026-07-28
- 2026-07-27 過渡：只完成既有單策略週期的結算、對帳與檢討

## 來源與接收角色

- 來源：Validation Agent、Portfolio Agent
- 接收：Memory、Market、Strategy Runtime、Portfolio、Risk、Execution、Review Agent

## 固定輸入

- Context：`workspace/context/experimental-paper-tmf-intraday-1.4.0.yaml`
  - SHA-256：`9cd68c6c843cedaa99d6691af74bcdc0d5e6bfa20396d7082249a1cf76d93cfa`
- Protocol：`workspace/observations/protocols/tmf-multi-strategy-intraday-experimental-paper-v1.yaml`
  - SHA-256：`f252d2b57295bf4d695cf4cb678e232348d43e07bd88b6c48f5bfcc82a1c26f0`
- 組合比較：`workspace/validation/portfolio-comparisons/portfolio-comparison-b9db1c70e9986f992a17.json`
  - SHA-256：`f6251cb3db2cddc1f5b6d69ed973851481decb73b60758bd0c03536a947e70d2`

## 每日選擇

對同日 TMF Regime 分別執行 Carry 與 Price Shock Reversal 的固定 `strategy evaluate`。
Portfolio Agent 不得看事後損益才選擇：

- 唯一非 `flat` 合格訊號：選該策略。
- 兩者同向：選 Carry。
- 兩者反向：現金。
- 兩者 `flat`、資料過期、資格不符或證據無法驗證：現金。

每次先保存 Alignment Decision，使用 `portfolio align --purpose paper_planning` 驗證，
再由唯一入選 Signal 進入 `portfolio record`。全帳戶最多一口、正常預定損失
3,000 元、絕對上限 4,000 元。

## 風險、假設與未完成事項

- 歷史組合結果是探索證據；前瞻 Paper 才能回答真實訊號、成交、未成交、滑價、
  停損、對帳與操作可靠性。
- 任一策略或 Runtime 完整性失效時不得沿用該訊號。
- 反向衝突固定現金，不允許模型臨時裁決。
- Risk Tool 拒絕不可覆寫，Paper 必須日終歸零。
- Live、真實資金與正式券商交易仍全部關閉。

## 人類批准

- 繼續 Experimental Paper：不需要逐策略人工批准。
- 第一次 Live：需要。
- 實際入金：需要。

