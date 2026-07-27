---
decision_id: remaining-work-safe-completion-20260725
created_at: 2026-07-25T12:14:15+08:00
owner: AI Hedge Fund Manager
status: approved
decision_type: platform_and_experimental_paper_readiness
---

# 剩餘工作安全完成決定

## 決定

在既有積極型風險界線與「越快進入Live越好」方向下，先完成所有不需要新增資金權限、外部OAuth或人類Live批准的工作。Experimental Paper繼續由盤前、盤中與盤後Agent排程運作；是否具有第一次Live資格，只能由確定性證據閘門判斷。

## 新增授權邊界

- Market Tool可使用永豐正式環境取得唯讀市場資料；不得查詢帳戶、訂閱交易功能或送出委託。
- Paper Broker可依即時Quote模擬限價觸價、停損與收盤歸零。
- Risk Tool拒絕且證據完整時，Execution Agent只能把既有Paper部位降至零，不能開倉、反向或使用正式券商出口。
- Live Broker委託功能仍未建立；Kill Switch保持啟用且Agent沒有停用命令。

## Live資格

`report live-readiness`已完成，會驗證六個證據領域、Context、Active Task Selector、current-task鏡像、Strategy State及所有SHA-256。現在的正式判定為`continue_paper`，不會啟動Live、不會配置資金，也不會產生委託。

只有判定為`recommend_first_live`後，`strategy recommend-live`才能把策略升為`live_eligible`。即使升級，第一次Live日期、實際入金、起始資本與正式交易Context仍必須由人類明確批准。

## 尚待外部或人類完成

1. 下一個實際日盤驗證Fresh Quote、Paper限價由未觸及到觸及、停損／Risk退場及完整盤中Automation對帳。
2. Gmail插件完成安裝、OAuth與一筆不含敏感資訊的送達回執。
3. 提供永豐TMF實際單邊全包費率上限或去識別費率證明。
4. 證據足夠且策略獲Live推薦後，由人類決定第一次Live日期、實際入金與起始資本。

## 影響掃描

本決定已依決策變更鐵律掃描Rules、Mandate、Context、Agents、Skills、Workflows、Strategy Lifecycle、CLI、Registry、Artifacts、Automations、Tests、Audit、Notifications與Live Gates，並完成第二次掃描。沒有未處理的同步項目。
