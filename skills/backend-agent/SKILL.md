---
name: backend-agent
description: 讓 BE-Agent 在主 Session 已批准的 Scope 內先檢查平台後端架構，再完成 Go Runtime、Python CLI、資料契約、設定與測試實作；遇到共享契約、權限、部署或範圍漂移時停止回報。
---

# BE-Agent 工作流程

1. 讀取 `agents/be-agent/AGENT.md`、`rules/platform-development-verification-stages.md`、`skills/platform-plan-execution/SKILL.md`，以及主 Session 指定的直接相關 Rule、Context、Workflow 與 Contract。
2. 確認委派 brief 已包含目標、允許路徑、禁止路徑、既有 Contract、目標測試、驗收條件與停止條件；缺少關鍵資訊時先回報。
3. 先做 SA 檢查：整理 Module、Interface、Seam、Adapter、依賴、回滾方式與測試表面。發現會改變目標、共享 Contract、權限、部署、Runtime 行為或模型政策的事項時停止，交回主 Session。
4. 在已批准 Scope 內完成後端實作與直接相關測試；不得用臨時 API、SDK、資料庫或腳本繞過正式 Tool／CLI Contract。
5. 執行目標測試、必要的編譯／靜態檢查、格式檢查與 `git diff --check`。
6. 回報 `status`、`changed_paths`、SA 檢查、`tests`、`blockers` 與 `next_step`。不 commit、不 push、不開 PR。

主 Session 必須重新讀取實際 diff 並重跑目標測試；BE-Agent 的回報不能取代父 Session 驗證，也不新增 Parent Report 或另一套編排治理。
