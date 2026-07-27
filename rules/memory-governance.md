# 組織記憶治理

## 定位

Memory 是具來源、知識截止時間及適用範圍的歷史證據索引，不是新的投資決策權。Repository 內原始不可變 Artifact 是事實來源；索引、召回與教訓都不得覆寫原始紀錄。

## 優先順序

衝突時固定採用：

1. Risk Tool、Broker 實際狀態與最新可驗證市場證據
2. 活動 Rules、Context、Policy、Mandate 與已批准 Decision
3. 正式 Validation、不可變 Tool Evidence 與已核對 Review
4. 可驗證的歷史 Memory Recall
5. `proposed` 教訓

Session Checkpoint只可作為導航索引，權限低於上述全部來源；它不能成為投資事實或批准證據。

低優先資料不得覆寫高優先資料。

## 時間與資料洩漏

- Index、Recall 與 Lesson 必須聲明含時區的知識截止時間。
- 晚於截止時間的來源不得被索引或召回。
- 無法確認知識時間的來源不得進入決策召回。
- Backtest、Walk Forward、Shadow、Prospective 與 Paper 評估只可使用事前已存在的記憶。
- Recall Artifact 必須保存 Agent 實際取得的來源清單，供 Validation 與 Audit 檢查選擇偏誤。

## 教訓生命週期

```text
observation
  → proposed lesson
  → Review／Validation／Governance檢查
  → Decision與影響掃描
  → 必要時成為新版Rule／Skill／Workflow／Strategy
```

Memory Tool 第一版只建立 `proposed lesson`，沒有自動批准或發布功能。任何需要改變 Policy、Context、Strategy Lifecycle、Risk、資金、Broker、Workflow 或 Automation 的教訓，都必須另建 Decision。

## 權限邊界

- Memory Agent 不判斷當日 Regime、不選策略、不配置資金、不批准風控、不下單。
- Memory Recall 不能讓 rejected、needs_revision 或不符合 Regime 的策略取得資格。
- Memory 不得推斷 Live、入金、提高風險上限或重大異常後重啟已獲批准。
- Memory可索引雜湊相符的Session Checkpoint以尋找來源，但不得把Checkpoint摘要當成Context、Policy、Decision、Risk核准或Execution Authorization。
- 來源遺失、雜湊改變、版本矛盾、時間不明或可能含未來資訊時必須停止。
- 不得保存秘密、環境變數值、帳號、Email地址或券商個人識別資料。
