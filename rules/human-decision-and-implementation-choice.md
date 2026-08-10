# 人類決定與實作選擇

## 目的

防止Agent把現況或偏好冒充使用者已批准的重大方向，同時避免把可回復的局部實作全部升級成人類決策。

## 必須由人類決定

- 市場、商品、券商、資產類別與資金／Risk硬上限。
- Paper／Live權限、第一次入金與重大異常後恢復。
- 新語言或Runtime的適用範圍、正式部署方式、資料庫、外部CLI Contract。
- 不可逆Migration、破壞相容性的切換或重大架構方向。
- 會擴張Agent自主權、Broker能力或外部資料／通知權限的選擇。

Agent必須說明Fact、選項、代價、建議、適用範圍與Rollback；沉默或既有實作不能冒充批准。

## Agent可自主決定

在已批准Scope與外部Contract內，且不改變權限、Runtime副作用、可靠性或部署方向時，Agent可自主決定：

- Module內部Interface、Seam與Adapter安排。
- Framework內的局部用法、資料結構、Concurrency細節。
- 測試結構、函式拆分、命名、錯誤封裝與可回復重構。

這些implementation detail只需在diff與測試中可驗證，不建立額外Decision、Scope或全域掃描。

## 停止條件

若實作需要未批准的重大方向，停止受影響部分並向使用者提出真正需要選擇的項目。可以繼續無關研究、診斷與可回復工作。

取消、停損、降低部位、強制歸零與Kill Switch不等待架構決定。
