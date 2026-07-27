---
tool_gap_id: paper-end-of-day-flat-20260725
created_at: 2026-07-25T10:45:00+08:00
owner: Execution Agent
status: resolved
severity: blocking_experimental_paper_orders
workflow: workflows/paper/experimental-paper.md
---

# Paper Broker 缺少日盤收盤強制歸零能力

## 缺口

`tmf-prior-day-carry-intraday 0.1.0` 的不可變規則要求只持有執行日日盤開盤至收盤，收盤後部位必須為零。現有 Broker CLI 可以：

- 以完整日盤證據結算開倉委託。
- 監控並執行保護停損。
- 重建 Paper Snapshot。

但沒有固定以同一份完整 Market Summary 的 `close` 價格，把仍開放的 Paper 部位強制歸零的命令。若只送一般 `MKT` 平倉，現有模型會在下一個日盤開盤成交，造成不允許的隔夜曝險。

## 所需 CLI 契約

```text
broker paper-close-eod --context <paper-context.yaml> --market-evidence <market-summary.json> [--dry-run]
```

規則：

- 只接受 `mode: paper` 且 Context 明定 `strategy.end_of_day_flat_required: true`。
- 只處理同一 task、同一商品、已成交而尚未平倉的 Paper 部位。
- 使用同一份由 Market CLI 保存、完整日盤且商品相符的 Market Summary。
- 以每個明確契約當日 `close` 價格強制平倉並計入 Paper Policy 單邊費用。
- 這是已授權開倉的不可取消保護性退出，不是 Agent 的新投資判斷。
- 必須在停損監控之後執行；已被停損平倉者不得重複平倉。
- 建立不可變 Broker Event 並保持冪等；不得登入永豐或存取正式環境。
- 部位缺少明確契約收盤價、事件鏈損壞或市場證據不完整時 fail-closed。

## 目前效果

Broker CLI 已新增 `paper-close-eod`，以同一完整日盤的明確契約收盤價建立不可變強制平倉 Event；命令會重新檢查停損是否已觸及，未先處理停損時 fail-closed。Broker 測試 38/38 通過，沒有登入永豐或建立實際委託。
