import { Panel } from "../../components";
import { formatClock } from "../../format";
import { themeChoices, timeZoneChoices, updateSettings, useSettings } from "../../settings";
import { PageFrame } from "../page-primitives";

// FreqUI's settings card, reached from the AQ ▾ menu: centred over 6 columns, with
// bordered groups of fields, each with a short hint under it. Only this browser's
// display preferences live here; nothing is sent to the server.
export function SettingsPage() {
  const settings = useSettings();
  return (
    <PageFrame page="settings" title="設定">
      <div className="grid">
        <Panel title="Dashboard 設定" span={6} pad section="settings" className="settings-panel" info="顯示偏好只存在這個瀏覽器，不會送到伺服器，也不會改變任何交易資料。">
          <p className="settings-version">版本：UI —／Runtime —<span className="field-hint">/api/status 已提供，Phase 2b 顯示</span></p>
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
      </div>
    </PageFrame>
  );
}
