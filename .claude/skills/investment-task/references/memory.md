# 組織記憶

組織記憶是 `memory` CLI 建立的歷史證據索引，具備來源雜湊、知識截止時間與適用範圍，但不是投資決策權。Repository 內原始的不可變 artifact 才是事實來源；索引、召回與教訓都不得覆寫原始紀錄。產物寫在 `workspace/memory/`（已 gitignore，只存在本機），不提交。Claude Code 的自動記憶與過去對話不是組織記憶，不能當作來源或證據。

## 優先順序

衝突時固定依下列順序，低優先的資料不得覆寫高優先的資料：

1. Risk Tool、Broker 實際狀態與最新可驗證的市場證據
2. 活動的 Rules、Context、Policy、Mandate 與已批准的 Decision
3. 正式 Validation、不可變的 Tool Evidence 與已核對的檢討
4. 可驗證的歷史 Memory Recall
5. `proposed` 教訓

## 時間與資料洩漏

- Index、Recall 與 Lesson 都要聲明含時區的知識截止時間；沒有截止時間就不建立索引，也不召回。
- 晚於截止時間，或無法確認知識時間的來源，不得被索引或召回。
- Backtest、Walk Forward、Shadow、Prospective 與 Paper 評估只可使用事前已存在的記憶。
- Recall artifact 必須保存實際取得的來源清單，供 Validation 與 Audit 檢查選擇偏誤。

## 召回

1. 以 `memory index --as-of <含時區時間>` 建立不可變索引，不得用自己的對話記憶替代。
2. 以 `memory recall` 依角色、商品、策略、Regime、來源類型與任務查詢，並保存 Recall artifact。
3. 只讀 Recall 列出的來源；先確認活動版本、`supersedes` 關係、來源雜湊與適用範圍。
4. 交給下一個角色時分開列出：已確認的事實、歷史推論、與目前任務的適用性，以及矛盾、過期與未知事項。
5. 常見用途：研究選題前去重（相似假設、拒絕原因、資料重用、Tool Gap）；Market 與 Portfolio 判斷前作歷史比較。Market 仍獨立判斷 Regime；Portfolio 仍依當日 Signal、策略資格、持倉、資金與 Risk 邊界決策。

## 教訓

流程：observation → `proposed` 教訓 → Review 或 Validation 檢查 → 需要時由 Owner 依 `rules/decision-change-control.md` 決定 → 成為新版的 Rule、Skill 或 Strategy。

- 只有在完整週期已對帳、檢討已核對且當次證據驗證完成後，才可提出教訓；只對有多項來源、跨週期重複且已核對的現象建立。
- 單日盈虧、未完成的交易日、資料異常或未經核對的意見，不得升格為跨週期教訓。
- 依 `workspace/templates/memory-lesson.yaml` 撰寫，以 `memory propose` 驗證來源、截止時間與「沒有權限效果」後封存。Memory Tool 只建立 `proposed` 教訓，沒有自動批准或發布功能。
- 會改變 Policy、Context、策略生命週期、Risk、資金、Broker 或排程的教訓，都必須另建 Decision，由 Owner 決定。
- 以 `memory audit` 驗證當次索引；只核對本週期的來源，不掃描全部歷史 artifact。
- 策略或 Regime 問題交給 `strategy-research`；營運問題交給交易日檢討；治理上的矛盾交給 Owner。

## 權限邊界

- 記憶不判斷當日 Regime、不選策略、不配置資金、不批准風控，也不下單。
- Recall 不能讓 `rejected`、`needs_revision` 或 Regime 不符的策略取得資格。Recall 與 `proposed` 教訓都不是策略資格、Market Regime、Portfolio 決定、Risk 核准或 Execution Authorization。
- 不得推斷 Live、入金、提高風險上限或重大異常後重啟已獲批准。
- 不得修改既有的不可變 artifact、Policy、Strategy State、Context、Risk Limit、Broker 狀態或排程。
- 不得保存秘密、環境變數值、帳號、Email 地址或券商的個人識別資料。

## 停止條件

- 索引或來源的 SHA-256 不符、來源遺失，或版本互相矛盾。
- 來源時間不明、晚於知識截止時間，或 Recall 混入未來資料。
- 查詢可能造成資料洩漏。
- 教訓要求改變 Policy、策略生命週期、Portfolio、Risk、Execution 或 Broker 權限。
- 週期未完成、對帳失敗、檢討未核對，或當次必要證據驗證失敗（只停止提出教訓）。
