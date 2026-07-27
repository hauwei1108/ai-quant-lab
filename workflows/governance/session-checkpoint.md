# Session Checkpoint Workflow

## 觸發條件

- 使用者說「這裡告一段落」。
- 使用者明確要求建立Checkpoint或準備切換Session。

## 步驟

1. 讀取並驗證`workspace/checkpoints/latest.yaml`；不存在時視為首次Checkpoint。
2. 以最新Checkpoint的`created_at`為界，檢查新的Decision、影響掃描、Context／Policy／Protocol／Strategy State、Handoff、重大Evidence、Tool Gap、Audit及Automation變化。
3. 若沒有實質變化，不建立新Artifact，也不修改Selector。
4. 若有實質變化，依`workspace/templates/session-checkpoint.md`建立新的不可變Checkpoint：
   - 目前階段
   - 活動事實來源及SHA-256
   - 本階段已完成
   - 未完成、阻塞與待人類決策
   - 下一個自動或人工步驟
   - 不變的安全邊界
5. 計算Checkpoint SHA-256並更新`workspace/checkpoints/latest.yaml`。
6. 若收尾本身形成新決定或修改治理、Context、Tool、Workflow或Automation，依決策變更鐵律完成雙重影響掃描；純摘要不創造新決策。
7. 建議使用者在需要釋放聊天Context時輸入`/compact`；Agent不宣稱已代為執行。

## 停止條件

- 最新Selector雜湊不符。
- Checkpoint來源無法驗證或彼此矛盾。
- 摘要需要猜測投資狀態、權限、持倉或排程結果。
- 內容可能包含秘密或個人識別資料。

