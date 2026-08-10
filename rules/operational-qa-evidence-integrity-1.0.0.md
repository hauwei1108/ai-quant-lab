# Operational QA Evidence Integrity 1.0.0

## 目的

本規則適用於任何可能進入 Automation、Paper Canary 或 Live 的 Operational QA。
它定義「可作為放行依據的證據」，不改變投資、風控、券商或 Live 權限。

## 原生證據

1. 合格 Evidence 必須由 `ops`、`report` 或正式 Automation 控制面直接建立。
2. Repository 內的 JSON／YAML／Markdown Evidence 必須是 UTF-8；不得使用
   PowerShell `Tee-Object`、shell redirect、剪貼簿、聊天內容或人工轉錄建立
   合格 Receipt。
3. 每份合格 Evidence 必須有不可變路徑、SHA-256、含時區時間、Release、Scenario、
   Actor、Run／Thread 關聯、結果與權限效果。
4. CLI stdout 只用於即時控制；沒有原生 Artifact path 與 SHA-256 時不得視為
   Release Evidence。

## Capability Material

1. Claim Token、Session Token、OAuth、API Key、Secret 與其他 capability material
   只能短暫存在程序記憶體。
2. Repository、Log、Report、Outbox、Handoff、Automation memory 與可提交 Evidence
   不得保存原始 capability material；需要關聯時只保存單向 SHA-256。
3. 發現可能含原始 capability material 的 Artifact 時，立即標記
   `non_qualifying`、停止提交與放行；不得為了美化結果而刪除、改寫或揭露其內容。

## Claim 與重複 Trigger

1. 每個 `release_id + cycle_id + schedule_id + attempt` 只有一個 Claim 勝者。
2. 第二個相同或競爭 Trigger 必須安全拒絕為 `schedule_claim_conflict`，不得取得
   原 Claim Token、建立第二條流程或增加 Risk／Broker 權限。
3. 「冪等」是指沒有第二個風險流程與狀態漂移；不要求重播秘密 Token 或把拒絕
   改成成功。

## Automation 執行身分

1. Automation 必須在執行前完成 Registry、設定快照、Definition SHA-256 與正式
   Run／Thread 關聯。
2. 若正式控制面沒有提供 provider 的 actual model／reasoning 欄位，禁止補造。
   可用凍結的 Automation 設定、Definition SHA-256、Project／Host／cwd 與官方
   Run／Thread 關聯證明路由；平台可觀測性限制必須列為 observation。
3. 設定或 Run 關聯任一漂移、缺失或不明，結論為 `unknown / failed_closed`。

## 故障探針

1. SQLite readonly、Report／Audit unavailable、Artifact sink unavailable 只能在
   全新隔離 Rehearsal Runtime 注入。
2. 故障探針必須由原生 CLI 建立 UTF-8 不可變 Artifact，並證明：
   - 交易安全 Terminal 在故障前已成立且故障後雜湊不變；
   - 治理狀態為 `async_failed` 或等同的 fail-closed 狀態；
   - 不開 Cycle、不補造 Terminal、不呼叫 Risk／Broker、不新增風險；
   - SQLite／Report／Outbox 同時不可用時，才使用活動Release已批准且與主要Runtime失效域分離的 Gmail Delivery Adapter；Go Runtime Release不得以Connector冒充正式獨立投遞證據。
3. 測試時鐘、隔離 Cycle 與故障探針不得計入真實 Canary。

## 放行標準

1. QA Plan 必須在任何 Required Scenario 執行前凍結。
2. 日盤、夜盤、跨午夜分別具備實際交集 Evidence；不得互相代替。
3. Required Scenario 任一 `failed` 或 `unknown`，整體 Decision 即為
   `failed_closed`，不得拼裝部分通過結果。
4. 只有同一 Frozen Release、同一 Frozen Plan 的獨立 `passed` Decision 才能進入
   Canary；Live 一律仍需獨立的人類批准與既有全部安全閘門。
