---
decision_id: overnight-gap-risk-boundary-2026-07-25
created_at: 2026-07-25T02:24:32+08:00
owner: AI Hedge Fund Manager
status: resolved_by_mandate_1.2
decision_type: mandate_or_research_direction
---

# 隔夜策略與每日損失界線決策

## 決策問題

TX Directional Carry 以一口 TMF 執行時，保護停損仍無法阻止隔夜跳空使單日損失超過 10,000 元。是否維持既有硬界線，或修改投資授權？

## A：維持界線並轉向日內研究（Agent 建議）

- 不修改每日 5%、單筆預定 2%、最大回撤 20% 與保證金 40% 界線。
- 現有策略維持 `validated_candidate` 與 Shadow Observation，不進 Paper。
- Agent 自主建立日內平倉研究線；先補齊可稽核的期貨 Tick／分 K 資料能力，再提出新 Candidate。
- 好處：保存資本優先，不用合理化已知風險違規。
- 代價：第一次 Paper Trading 會延後，且需要新的資料與 Backtest 能力。

## B：放寬每日損失界線

- 至少要把每日損失硬界線提高到可容納歷史最差 -14,780 元，並保留更大的未知跳空緩衝。
- 必須改版 Investment Mandate，重新做壓力測試、Readiness 與 Validation。
- 好處：現有策略較可能通過帳戶風險閘門。
- 代價：20 萬元帳戶單日可能損失超過 7.4%，且歷史最差不代表未來上限；與「保存資本、避免追繳」的首要目標衝突。

## C：擴大至結構性有限損失商品

- 研究買方選擇權或其他最大損失事前封頂的部位。
- 必須由人類批准新商品範圍，之後補齊 Product Spec、資料、Backtest、Risk 與 Broker Tool。
- 好處：可從商品結構限制尾端風險。
- 代價：波動率、時間價值、流動性與到期管理更複雜，不適合作為無驗證的快速替代。

## Agent 建議

選 A。風險界線是先於策略存在的治理條件；策略不符合，就換研究方向，不應為了保留策略而放寬硬界線。

## 已確認不授權

本 Decision 在狀態變成 `approved` 且建立後續治理文件前，不批准 Paper、Simulation、Live、資金、Risk Authorization 或 Broker 委託。

## 後續決議

AI Hedge Fund Manager 採用積極型分層風險版本，詳見 `aggressive-risk-profile-1.2-2026-07-25`。原 A／B／C 單選題由 Mandate 1.2.0 的混合方案取代，本文件不再待決。
