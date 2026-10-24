import { CodeLabel, Facts, Panel, StatusBadge } from "../../components";
import { formatClock, formatDigest, formatEventTime, stageLabel } from "../../format";
import { themeChoices, timeZoneChoices, updateSettings, useSettings } from "../../settings";
import type { StatusAlert, StatusCommand, StatusResponse } from "../../types";
import { dataTone, PageFrame, type PageStatusInput } from "../page-primitives";
import { alertSeverityLabel, commandOutcomeLabel, corroborationText, ledgerText, runtimeDatabaseSentence, useRuntimeStatus } from "../runtime-status";

// FreqUI's settings: two cards over 6 columns each. Dashboard 設定 holds only this
// browser's display preferences (nothing is sent to the server); Runtime 狀態 is the
// shell's /api/status read, shared with the navbar, so this page reads nothing itself
// and ↻ reads /api/status again.
export function SettingsPage() {
  const settings = useSettings();
  const state = useRuntimeStatus();
  const status: PageStatusInput = { tone: state.data ? dataTone(state.data.data_status) : "unknown", label: state.data ? "伺服器狀態讀取成功" : "伺服器狀態讀取中", errorLabel: "伺服器狀態讀取失敗" };
  return (
    <PageFrame page="settings" title="設定" state={state} status={status}>
      <div className="grid">
        <Panel title="Dashboard 設定" span={6} pad section="settings" info="顯示偏好只存在這個瀏覽器，不會送到伺服器，也不會改變任何交易資料。">
          <section className="settings-group" aria-label="顯示">
            <h4 className="settings-subtitle">顯示</h4>
            <fieldset className="choice-group">
              <legend>介面主題</legend>
              <div className="choice-row">
                {themeChoices.map(([value, label]) => (
                  <label className="choice" key={value}>
                    <input type="radio" name="theme" value={value} checked={settings.theme === value} onChange={() => updateSettings({ theme: value })} />
                    {label}
                  </label>
                ))}
              </div>
              <p className="field-hint">目前使用：{settings.resolvedTheme === "dark" ? "深色" : "亮色"}。圖表顏色跟著主題切換；導覽列的主題按鈕也能切換。</p>
            </fieldset>
            <fieldset className="choice-group">
              <legend>時間顯示時區</legend>
              <div className="choice-row">
                {timeZoneChoices.map(([value, label]) => (
                  <label className="choice" key={value}>
                    <input type="radio" name="time-zone" value={value} checked={settings.timeZone === value} onChange={() => updateSettings({ timeZone: value })} />
                    {label}
                  </label>
                ))}
              </div>
              <p className="field-hint" data-testid="zone-sample">目前 {settings.displayTimeZone} · {formatClock(Date.now())}</p>
              <p className="field-hint">只影響時間點（成交、決策、事件時間）。交易日期永遠使用交易所（台北）日期，不隨時區改變。</p>
            </fieldset>
          </section>
          <section className="settings-group" aria-label="損益顏色">
            <h4 className="settings-subtitle">損益顏色</h4>
            <p className="field-hint">台股慣例：獲利是紅色 <span className="pnl-tag pnl-up">+1,000 TWD</span>，虧損是綠色 <span className="pnl-tag pnl-down">-1,000 TWD</span>，一律附上正負號；沒有證據時顯示中性的 <span className="pnl-tag pnl-flat">—</span>。狀態燈不用綠色：正常 teal、注意琥珀、錯誤橘色、未知灰色。</p>
          </section>
        </Panel>
        <Panel title="Runtime 狀態" span={6} pad section="runtime-status"
          info="來自 /api/status，每分鐘隨導覽列一起讀取，↻ 也會重新讀取。Dashboard 看不到主機、執行中 image 與 Dashboard image，這些固定是 UNKNOWN；指令紀錄可能不完整。">
          <p className="runtime-read" data-testid="runtime-read">伺服器狀態讀取 {formatClock(state.fetchedAt)} · 每分鐘隨導覽列讀取</p>
          {state.data ? <RuntimeFacts status={state.data} />
            : <p className="panel-line"><strong>{state.error ? "伺服器狀態讀取失敗" : "讀取中…"}</strong>{state.error && <span>Release、image、帳本、指令與告警都未知，不是沒有。</span>}</p>}
        </Panel>
      </div>
    </PageFrame>
  );
}

const sessionLabels = { day: "日盤", night: "夜盤", closed: "休市" } as const;
const recordedSourceLabels = { decision_worker_receipt: "決策 Worker 回報", control_wake: "控制喚醒" } as const;
const sourceText = (value: "available" | "unavailable" | "not_configured") => (value === "available" ? "可讀取" : value === "unavailable" ? "無法讀取" : "未設定");
const megabytes = (bytes: number) => (bytes / 1_048_576).toFixed(1);

function RuntimeFacts({ status }: { status: StatusResponse }) {
  const now = Date.now();
  const { paper_release: release, paper_image: image } = status.identity;
  const ledger = ledgerText(status.ledger, now);
  const sources = status.data_sources;
  const databaseDown = sources.runtime_db === "unavailable";
  const same = image.bound_digest !== null && image.recorded_digest !== null ? (image.bound_digest === image.recorded_digest ? "一致" : "不一致") : "—";
  return <>
    <Facts className="runtime-facts" rows={[
      { name: "Paper Release", value: release.release_id ?? "—",
        note: release.status === "unavailable" ? <CodeLabel code={release.reason} /> : (release.release_state ?? "狀態未知") + " · " + corroborationText(release.corroborated) },
      { name: "Paper image（綁定）", value: formatDigest(image.bound_digest) },
      { name: "Paper image（Worker 回報）", value: formatDigest(image.recorded_digest),
        note: (image.recorded_source ? recordedSourceLabels[image.recorded_source] : "來源未知") + " · " + formatEventTime(image.recorded_at, now) },
      { name: "Image 一致", value: same, note: same === "—" ? "缺少綁定或回報的 digest，無法比對" : undefined },
      { name: "看不到的項目", value: "主機狀態、執行中 Paper image 與 Dashboard image：Dashboard 看不到（UNKNOWN）" },
      { name: "時段", value: (status.clock.session ? sessionLabels[status.clock.session] : "—") + " · 日曆 " + (status.clock.calendar === "available" ? "可用" : "無法使用") },
      { name: "帳本", value: ledger.value, note: ledger.note },
      { name: "資料來源", value: "Runtime DB " + sourceText(sources.runtime_db) + " · Operation Log " + sourceText(sources.operation_log) + " · 缺少資料表 " + (sources.missing_tables.length ? sources.missing_tables.join("、") : "無"),
        note: databaseDown ? runtimeDatabaseSentence + (status.commands.status === "available" ? "；指令紀錄來自快取，可能不是最新" : "") : undefined },
      { name: "快取", value: status.cache.state + " · " + megabytes(status.cache.retained_bytes) + "/" + megabytes(status.cache.budget_bytes) + " MB",
        note: "最近重驗 " + formatEventTime(status.cache.last_revalidation_at, now) },
    ]} />
    <section className="runtime-section" aria-label="指令紀錄">
      <h4 className="settings-subtitle">指令紀錄</h4>
      <CommandTable commands={status.commands} now={now} />
    </section>
    <section className="runtime-section" aria-label="告警">
      <h4 className="settings-subtitle">告警</h4>
      <AlertList alerts={status.alerts} now={now} />
    </section>
  </>;
}

const processLabels = { exit_ok: "完成", exit_failed: "失敗", started_without_terminal: "已開始" } as const;

// Every stage the Operation Log holds, by its raw code (only here and on the Logs page).
// A run without its end shows no end time and no error code: the previous run's are not this run's.
function CommandTable({ commands, now }: { commands: StatusResponse["commands"]; now: number }) {
  if (commands.status !== "available") return <p className="field-hint">{commands.status === "unavailable" ? "指令紀錄無法讀取" : "未設定指令紀錄"}</p>;
  if (!commands.items.length) return <p className="field-hint">沒有指令紀錄</p>;
  return <>
    <table className="data-table command-table" aria-label="指令紀錄">
      <thead><tr><th>指令</th><th>交易日</th><th>結果</th><th>結果內容</th><th>開始</th><th>結束</th><th>錯誤碼</th></tr></thead>
      <tbody>
        {commands.items.map((item: StatusCommand) => {
          const label = stageLabel(item.stage);
          const unfinished = item.last_process_result === "started_without_terminal";
          return <tr key={item.stage}>
            <td data-label="指令"><code className="technical-code">{item.stage}</code>{label && <span className="fact-note">{label}</span>}</td>
            <td data-label="交易日">{item.trading_date ?? "—"}</td>
            <td data-label="結果">{item.last_process_result ? processLabels[item.last_process_result] : "結果未知"}</td>
            <td data-label="結果內容">{commandOutcomeLabel(item.last_outcome)}</td>
            <td data-label="開始">{formatEventTime(item.last_started_at, now)}</td>
            <td data-label="結束">{unfinished ? "—（未見結束）" : formatEventTime(item.last_terminal_at, now)}</td>
            <td data-label="錯誤碼">{!unfinished && item.error_code ? <code className="technical-code">{item.error_code}</code> : "—"}</td>
          </tr>;
        })}
      </tbody>
    </table>
    <p className="field-hint">指令紀錄可能不完整（寫入端佇列滿時會丟棄）。</p>
  </>;
}

const severityTones: Record<string, "negative" | "warning"> = { critical: "negative", major_anomaly: "negative", warning: "warning" };
const deliveryLabels: Record<StatusAlert["delivery_status"], string> = {
  awaiting_authorization: "等待授權", pending: "等待中", attempting: "傳送中", delivered: "已送達", failed: "失敗", unknown: "未知",
};

function AlertList({ alerts, now }: { alerts: StatusResponse["alerts"]; now: number }) {
  if (alerts.status === "unavailable") return <p className="field-hint">告警無法讀取</p>;
  return <>
    {alerts.latest.length > 0 && <ul className="alert-list" aria-label="最近告警">
      {alerts.latest.map((alert, index) => <li key={alert.alert_id ?? index}>
        <StatusBadge tone={alert.severity ? severityTones[alert.severity] ?? "neutral" : "neutral"}>{alertSeverityLabel(alert.severity)}</StatusBadge>
        <CodeLabel code={alert.code} />
        <span>{formatEventTime(alert.created_at, now)}</span>
        <span>通知 {deliveryLabels[alert.delivery_status]}</span>
      </li>)}
    </ul>}
    <p className="field-hint">共 {alerts.recorded_total ?? "—"} 筆</p>
    <p className="field-hint">告警是否已處理：UNKNOWN（Dashboard 看不到處理紀錄）</p>
  </>;
}
