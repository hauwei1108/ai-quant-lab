---
gap_id: home-host-shared-bridge-and-missed-day-bars
created_at: 2026-12-16T15:20:00+08:00
reported_by: Agent（唯讀查證，沒有改主機）
workflow: workspace/plans/2026-12-10-research-batch-13.md 同一份 Owner 核准方案的 D 項
step: read_only_root_cause
status: open_fix_not_proposed_yet
---

# 家用 Paper 主機：資料工作的兩個缺口

兩件事都只讀了主機日誌與 Repository 程式碼，沒有改任何設定、容器或資料。

## 1. 12-07 早上資料抓不到：Docker 的橋接介面被拆掉

**發生了什麼**：2026-12-07 07:40、07:50、08:00 三輪，資料工作要起容器抓 TMF 日線、TX 日線、類股指數，三輪共 9 次都失敗，一天 3 次的額度在 08:00 用完。09:30 再失敗 1 次。

**主機當時的錯誤訊息**（`journalctl -u docker.service`，10 筆都是同一句）：

```
level=error msg="Failed to add veth8680477 to bridge via netlink" error="Device does not exist"
```

**查到的事實**

- 這台筆電的 WSL 有 5 個發行版（`aiql-paper`、`cql-crypto`、`Ubuntu`、`Ubuntu-22.04`、`docker-desktop`），共用同一個核心與同一組網路介面。在 `aiql-paper` 裡看得到 4 個不屬於它自己 Docker 的橋接（`cql0`、`br-3e9397668bcd`、`br-4048dc174958`、`br-7d44e2e655e9`）；它自己的 Docker 只有 `bridge`、`host`、`none` 三個網路。
- `aiql-paper` 有兩個長期掛在 `docker0` 上的容器（`aiql-operational`、`buildx_buildkit_aiql-build0`）；7 個 bot 容器的網路是 `none`，不經過 `docker0`。
- 2026-12-04 09:28:33 另一個發行版開機（journal 的 machine-id 開頭 `941e0e85`，不是 `aiql-paper` 的 `0edf5634`）。53 秒後核心紀錄：

```
2026-12-04T09:29:26 kernel: docker0: port 2(veth8fe5a57) entered disabled state
2026-12-04T09:29:26 kernel: docker0: port 1(vethf586953) entered disabled state
```

  同一時間 `aiql-paper` 的 dockerd 沒有任何紀錄，它也沒有重啟過（同一個 dockerd 從 12-03 14:46 跑到 12-07 11:49）。
- 之後到 12-07 11:25 之間，核心沒有任何 `docker0` 的紀錄。這段期間資料工作第一次需要用到橋接就是 12-07 07:40（12-04 下午的項目早上已經抓完，12-05、12-06 是週末）。
- 2026-12-07 11:25:04 `Ubuntu-22.04` 開機，11:25:29 `docker0` 重新有介面接上。

**推論**（Inference，沒有直接看到「刪除」那一刻，核心不記這件事）：別的發行版自己的 Docker 在開機時重建了共用的 `docker0`，`aiql-paper` 的 dockerd 還拿著舊的那一個，之後要把新容器接上去就失敗；直到 `docker0` 再被重建或 dockerd 重啟才恢復。

**沒看到的**：`941e0e85` 是哪一個發行版；它為什麼在 12-04 09:28 開機。另外三個發行版從 12-03 起每隔約 4 小時 1 分鐘被喚醒十幾秒又停掉，是誰喚醒的沒有查。

**修法還沒提**。可以選的方向有三個，都要 Owner 決定、而且都碰主機或 Paper 控制程式（走 PR、`safety-reviewer`）：
1. 資料工作的容器不用預設橋接（`internal/papercontrol/bot_data.go` 起容器時沒有指定網路）。
2. `aiql-paper` 的 Docker 改用自己名字的橋接，不和別的發行版搶 `docker0`。
3. 其他發行版不裝或不開 Docker。

## 2. 某一天的分鐘棒沒抓到，之後不會補

**發生了什麼**：2026-12-10（VPN 連著、行情登入連敗 18 次的那天）TX 分鐘棒沒抓到：

```
2026-12-10 最後一輪 15:12  tmf_bars=failed(market_data_service_error)  tx_bars=failed(market_login_backoff)
```

資料工作只抓「當天」那一份，程式裡沒有回頭補的路徑：

```go
// internal/papercontrol/bot_data.go
day := r.state.Today.Day
if !r.capture(ctx, "tmf_bars", "TMF", filepath.Join(directory, "tmf-"+day+"-"+botDataRelease+".json")) {
...
if !r.capture(ctx, "tx_bars", "TX", filepath.Join(directory, basisEvidenceName(day))) {
```

**後果**：B1 的訊號要用前一個交易日與再往前 5 個交易日的 TX 13:30 價。只要這 6 天裡有一天沒有，訊號程式就回 `basis_input_missing`：

```python
# tools/backtest/lib/daily_event_multiday.py
window = range(position - baseline, position)
if any(bases[k] is None for k in window):
    record["status"] = "basis_input_missing"
```

2026-12-16 08:47 B1 的判斷就是 `basis_input_missing`（12-10 到 12-15 它先被 `expiry_too_close` 擋下，沒有問到訊號）。推論：缺的是 12-10 那一天；主機上逐日的價差檔沒有直接打開核對。照這條規則，訊號日 12-11 到 12-17 都會碰到 12-10；12-16 是結算日、TX 分鐘棒照設計略過，換月之後還要再等同一個契約滿 5 天。

## 3. 逐日紀錄（方案 A2）

行情登入失敗次數來自 `journalctl -u aiql-bot-market.service`；VPN 連線時間來自 Windows 的網路事件紀錄；資料類判斷來自 `bot-status` 的 `recent_judgments`。

| 交易日 | 登入失敗 | 當天 VPN 連線時段 | 資料工作最後狀態 | bot 的資料類判斷 |
|---|---|---|---|---|
| 12-10 | 18 | 11:21–14:27、16:51–17:20 | `tmf_bars`、`tx_bars` 失敗 | 夜盤 `session_evidence_unavailable` |
| 12-11 | 0 | 沒有 | 全部 ok | 沒有 |
| 12-14 | 7（12:57–13:38） | 12:55–13:55、16:27–17:12 | 全部 ok | 沒有 |
| 12-15 | 0 | 沒有 | 全部 ok | 沒有 |
| 12-16 | 1（14:02） | 12:37–14:03 | 全部 ok（`tx_bars` 結算日略過） | B1 `basis_input_missing` |

到 12-16 為止，連續沒有登入失敗也沒有資料類判斷的交易日是 0 天。

## 停止條件

這份只記現象與查到的證據。修法另提方案，Owner 核准後才動。
