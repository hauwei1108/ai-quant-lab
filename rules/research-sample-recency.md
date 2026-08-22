# 研究樣本新舊分工

本規則適用於 2026-08-22 之後建立的新研究週期。既有研究結果與 Validation Decision 保持不變，
不得以本規則回頭救援已淘汰策略。

## 目的

舊資料用來檢查機制、完整性與壓力情境；近期資料用來判斷 Edge 是否仍適合現在的市場。
近期資料仍須保留未看樣本，避免看過答案後調整策略，但不得把一整段近期資料永久封存而不驗證。

## 事前固定

在讀取本週期任何新績效結果前，Research Agent 必須固定並保存：

- 研究 `as_of`、最新完整資料日與資料版本。
- 策略聲明的市場結構、Regime、Signal、Execution、Holding 與 Exit Exposure。
- 舊資料的機制／壓力測試用途。
- 依時間先後且不重疊的近期 OOS 窗口。
- 最後一段未看歷史資料，或明確的前瞻 Shadow／Experimental Paper 證據要求。
- 同家族資料曾被看過的範圍及其 `historical_validation_allowed`、`exploratory_only` 或
  `prospective_required` 用途。

看過任何結果後，不得改日期、Regime、方向、公式、事件門檻或資料用途來讓策略過關。

## 舊資料

- 可用於資料完整性、公式合理性、極端行情、成本壓力、方向翻轉與結構失效檢查。
- 若策略事前聲明為跨年代的長期機制，舊資料可以是正式歷史 Edge 證據。
- 若策略事前聲明為近期市場結構或特定 Regime 專家，舊年代的事件數或獲利不得單獨成為
  「現在沒有 Edge」的結論；舊資料仍須揭露為壓力與失效證據。

## 近期驗證

- 至少一個用來支持「目前仍有 Edge」的歷史 OOS 窗口，其結束日不得早於研究 `as_of` 前
  24 個完整月。
- 有至少四年可用且未受同家族污染的近期資料時，至少使用兩段不重疊、依時間前進的 OOS 窗口。
- 最新至少 12 個完整月原則上保留為最後一次未看歷史檢驗；只有前一階段的原規則不變且達標時
  才能開啟一次。
- 可用近期資料不足四年，或同家族已看過近期結果時，不得用舊資料冒充近期獨立 OOS；證據用途
  必須降為 `exploratory_only` 或 `prospective_required`，由後續 Shadow／Experimental Paper 補足。
- 不要求每個窗口都獲利。`regime_specialist` 的核心判定只計算事前聲明 Regime，但必須揭露其他
  Regime 的零曝險、近期窗口間的 Edge 變化及樣本集中程度。

## Coverage 與淘汰語意

- Coverage 門檻必須在查詢事件數前固定，且只計算策略實際 Exposure 與適用 Regime 的可執行觀察。
- 近期市場結構策略的 Coverage 必須包含近期窗口，不得只以很久以前的事件數決定是否可研究。
- `coverage_insufficient` 只代表「依事前證據設計無法可靠檢驗」，不代表已證明近期沒有 Edge。
- 已失敗策略不得事後降低門檻。若因新市場結構提出不同的近期假設，必須建立新 Hypothesis
  Fingerprint、揭露與舊家族的關係，並依資料污染狀態要求新的獨立或前瞻證據。

## 升級邊界

本機歷史資料只供探索與淘汰。任何準備進入正式 Strategy Library 或 Experimental Paper 的候選，
仍須依 Repository 規則，以完全相同的凍結資料契約、參數、成本與樣本切分在 AWS Development 重跑。
