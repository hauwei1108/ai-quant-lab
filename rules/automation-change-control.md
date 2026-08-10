# Codex Automation變更控制

## 優先順序

1. 正式Codex Automation Tool可用時，必須優先透過Tool讀取與更新。
2. Tool回傳`No handler registered`、Handler不可用或無法完成既有Automation必要同步時，可依AI Hedge Fund Manager於2026-07-28授予的持續授權，直接修改既有`automation.toml`。
3. 直接修改是受控備援，不是一般捷徑。

## 持續授權範圍

無須再次詢問即可直接修改：

- 既有Automation Prompt內已批准的Context、Protocol、Policy、Fingerprint、Workflow、Skill、Agent或SHA-256綁定；
- 依既有Workflow及已驗證曝險狀態切換既有Automation的`ACTIVE／PAUSED`；
- 同步本次實際變更的`updated_at`。

下列事項仍須人類另行明確授權：

- 建立或刪除Automation；
- 改變排程時間、頻率或交易時段；
- 改變模型、推理強度、執行環境、通知政策或Project；
- 擴張商品、Session、資金、Risk、Broker、Paper或Live權限；
- 以直接修改繞過Risk拒絕、Kill Switch或停止新風險狀態。

## 直接修改必要程序

1. 唯讀解析目標TOML，確認精確Automation ID、目前狀態與原始SHA-256。
2. 只修改必要欄位，保留未授權欄位。
3. 更新`updated_at`，不得竄改`created_at`。
4. 重新以TOML解析器讀取，確認ID、排程、模型、推理強度、執行環境與通知政策符合預期。
5. 重新計算實際檔案SHA-256並同步`tools/REGISTRY.yaml`。
6. 掃描活動Automation不得殘留被取代的Context、Protocol、Policy或雜湊。
7. 執行直接相關測試與機密掃描；只有可能產生交易副作用或正式部署時才進Operational Release。
8. 確認實際變更沒有擴張未授權排程、Risk、Broker、Paper或Live權限。

## 暫停與恢復的營運驗證

- 全域或關鍵Automation暫停後，恢復前必須依
  `workflows/governance/automation-validation.md`檢查暫停期間已錯過的固定時段。
- 已錯過的盤前、進場、強制歸零或收盤時段不得補造Run、訊號或交易；必須留下
  `operational_not_ready`／cash證據，並阻止依該輪建立的新風險。
- 恢復`ACTIVE`只恢復未來排程，不得被說成過去時段已成功執行。下一次實際Run
  必須重新建立Run Ledger與Canary證據。

## 安全規則

- 降低風險的PAUSED、取消、停損、Risk Exit與強制歸零優先，不得因Tool Handler失效而阻止。
- ACTIVE若可能建立新風險，必須先由既有Workflow證明submitted委託或非零部位，或完成Context、Portfolio、Risk與Broker全部安全閘門。
- 直接修改失敗、TOML無法解析、雜湊不一致或實際狀態不明時，Automation與投資流程必須fail-closed。
- Repository不得保存Automation內可能存在的秘密；Registry只保存必要的非機密契約與SHA-256。
