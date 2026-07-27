# AI成本治理 Workflow

## 目的

讓Agent與Automation在品質、證據及安全邊界不變的前提下，控制模型、Token、重試、CLI與外部能力成本。成本紀錄只提供營運治理，不得改變投資、Risk或Execution權限。

## 開始前

1. 讀取`rules/active-ai-cost-policy.yaml`並驗證其Policy SHA-256。
2. 讀取`rules/active-model-routing-policy.yaml`並驗證其Policy SHA-256。
3. 確認本次Agent或複合Automation的模型及推理強度符合活動路由。
4. 先定義成功、品質與安全閘門，再考慮成本；不得只以Token或價格決定路由。

## 執行中

1. 能由既有CLI確定性完成的步驟，不使用額外模型推測。
2. 已有不可變Artifact時優先引用，不重建相同分析。
3. `flat`、`no_exposure`、失敗Tool Gate或重複假設觸發時立即短路。
4. 每個失敗命令最多一次無計畫重試；仍失敗則停止、記錄Tool Gap或依既定異常流程升級。
5. Research不得為填滿配額而產生Idea或Candidate。
6. Portfolio、Validation、Risk、重大Review與Live Evidence不得為節省成本降低活動Model Routing Policy指定路由。

## 收尾

1. 依`workspace/templates/ai-cost-observation.yaml`記錄可驗證代理指標。
2. 呼叫`report ai-cost --observation <observation.yaml>`。
3. Codex未提供Provider Usage Evidence時：
   - `provider_usage_status`必須是`unavailable`。
   - Input Token、Output Token、金額與幣別必須是`null`。
   - 不得用字數、檔案大小或模型猜測冒充實際Token或帳單。
4. 若日後有供應商Usage Evidence，必須保存Repository內去識別化證據及SHA-256，才能標記`measured`。

## 停止與例外

- 路由不一致時，研究停止；涉及新風險時停止並依異常流程通知。
- 超過營運硬上限時停止新增成本，保存既有核心Run。
- 成本紀錄失敗不得阻止停損、取消委託、降低部位或Kill Switch。
- 成本紀錄不得授予策略升級、Risk批准、券商執行或Live權限。
