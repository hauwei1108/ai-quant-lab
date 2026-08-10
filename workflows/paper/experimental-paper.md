# Experimental Paper Workflow

## 目的

讓通過Backtest、完整性、現實成本、實際商品帳戶風險及Paper營運能力的策略，直接以零真實資金累積前瞻證據，不等待固定交易日或交易數。

## 盤前

1. 讀取Mandate 2.0、Paper Context、Strategy State及目前Broker Paper Snapshot。
2. Memory Agent以決策前截止時間建立Index與Recall，提供相關歷史及矛盾；Recall不授予任何策略、風控或交易資格。
3. Market Agent用Market CLI確認最新完整資料並建立同日Regime判斷。
4. Strategy Agent只對`experimental_paper`且`portfolio_eligible=true`策略產生Paper Signal。
5. Portfolio Agent依Regime、Signal、現有持倉與動態風險目標決定交易、持有或現金。
   - Market Regime、Portfolio cash／order、Risk處置、Review及Live Evidence結論寫入各自domain artifact，不建立全域治理掃描。
6. Portfolio CLI封存決策；Risk Tool依Policy 1.3評估。
7. 開倉委託必須符合活動 Context 的價格類型。現行 TMF Context 使用 LMT；限價是可接受成交邊界，未觸及即不成交，不得改用 MKT 追求成交。
8. 只有Risk核准與短效Execution Authorization完全一致時，Execution Agent才可呼叫Broker Paper Tool。

## 盤後

1. 用完整日盤Market Evidence結算Paper委託。
2. 先執行`paper-monitor-stops`，再對要求日內歸零的策略執行`paper-close-eod`；順序不可顛倒。
3. 建立Paper Snapshot、Risk Monitor與Execution Reconciliation，確認收盤後部位為零。
4. 步驟1至3構成交易安全關鍵路徑。確認委託、部位、取消、停損、歸零及Reconcile後立即封存
   不可變交易終態；Memory、AI Cost、Research及Live Review不得延遲、阻止或回寫此終態。
   AI Cost超標只通知；交易安全或當次必要證據失敗才依既有Gate阻止下一輪新風險。
5. Review Agent區分策略、執行、風險、資料與流程結果。
6. 正常作業只建立Codex報告，不寄Email。發生異常時先以`report alert`建立去識別Outbox；只有Outbox處於活動Context所批准Gmail Delivery Adapter的pending狀態且尚無同Alert送達回執時，正式Adapter才可寄給`recipient_alias: fund_manager`，成功後立即以`report alert-receipt`保存去識別不可變回執。Go Runtime Release使用原生Gmail API Adapter；既有Context使用Connector時仍遵守Connector正式Schema。Adapter已接受但結果不明時禁止重寄，保留Outbox並不得宣稱Email已送達。
7. Validation Agent與Portfolio Agent每次更新Live Evidence Sufficiency，不設固定月份或交易數。
8. Review與對帳完成後，Memory Agent建立當日Index並以`memory audit`驗證；只有跨週期且來源可驗證的現象才可成為`proposed` Lesson。全Repository Audit不屬每日Paper流程。

## Agent權限

- Agent可自主啟用、暫停、替換及退役Experimental Paper策略。
- Agent可自主選擇Tool已支援且符合20萬元絕對上限的商品、隔夜與週末政策。
- 第一次Live、實際入金、提高硬上限、新資產類別及重大異常恢復仍需人類批准。

## 停止條件

資料、Regime、Signal、Snapshot、Risk、Authorization、Broker Event、對帳或通知證據任一無法驗證時，當步停止；不得繞過或補造。
