# 研究樣本新舊分工

本規則適用於 2026-08-22 之後建立的新研究週期。既有研究結果與 Validation Decision 保持不變，
不得覆寫成新結論。舊策略可依後來生效的研究方法建立獨立 Reassessment，但只能使用原本已凍結
規則與當時已公開的歷史區間；不得藉此取得正式資格、把相同資料冒充新 OOS，或改寫舊 Decision。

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

## 探索損益與正式 Coverage 分流

Coverage 是正式 Candidate 登錄、Validation、Experimental Paper 與 Live 的證據門檻，不是查看
探索損益的門檻。符合以下條件時，即使正式 Coverage 未達標，仍可對原凍結假說執行一次
`exploratory_performance_screen`：

- 資料契約、時間戳、方向、進出場與成本足以確定性重建完整往返交易。
- 已排除未來資訊、資料洩漏、錯誤商品／契約與不完整退出。
- Hypothesis、Regime、方向、門檻、成本與樣本區間在結果前已凍結。
- 只使用已公開的 Discovery／Pre-holdout 區間；最後未看樣本保持封存。
- 同一凍結 Hypothesis 與資料版本只執行一次，不因結果調參、改方向或更換 Regime 救援。

探索損益至少揭露完整往返數、毛損益、現實成本後損益、勝率、最佳交易占比、移除最佳交易後
損益、各事前窗口與適用 Regime 結果。零筆完整往返只能記為 `not_measurable`，不得暗示有 Edge。

探索結果只可分類為：

- `exploratory_negative`：原規則在可觀察樣本已無值得補證據的跡象。
- `exploratory_weak_or_sparse`：方向可能有資訊，但不足以支持獨立策略，可保留為 Filter／Combination 線索。
- `exploratory_promising_unqualified`：成本後與集中度初步合理，值得優先取得新資料或正式 Coverage。

三種結果都不改變舊 Reject，不得登錄 Strategy、呼叫 Validation、取得 Qualification、進入 Paper
或 Live。只有完全相同的凍結規則另外通過正式 Coverage，並依資料污染狀態取得合格的 AWS
Development 與 OOS／前瞻證據，才可重新進入正式生命週期。

### Promising Reassessment 的一次性最終樣本

`exploratory_promising_unqualified` 不會自動取得 final holdout。只有 Owner 明確批准、原規則完全
不變、開啟前已固定事件數、成本、集中度、方向與完整性標準時，才可把原本封存且已完整結束的
final holdout 開啟一次。結果只能決定是否值得用相同契約進 AWS Development；不能直接補足舊
Coverage、冒充獨立 Qualification、登錄 Strategy 或進 Paper。任一事前標準失敗後不得調參重開。

## 升級邊界

本機歷史資料只供探索與淘汰。任何準備進入正式 Strategy Library 或 Experimental Paper 的候選，
仍須依 Repository 規則，以完全相同的凍結資料契約、參數、成本與樣本切分在 AWS Development 重跑。
