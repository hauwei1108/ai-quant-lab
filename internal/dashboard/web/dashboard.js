(() => {
  "use strict";

  const mode = document.querySelector(".mode")?.textContent || "unknown";
  const $ = (id) => document.getElementById(id);
  const labels = { cash:"現金", long:"偏多", short:"偏空", flat:"空手", holding:"持倉", completed:"已完成", normal:"正常", warning:"注意", started:"進行中", succeeded:"成功", failed:"失敗", skipped:"略過", observed:"已觀察", runtime_evidence:"Runtime 紀錄", operation_log:"操作紀錄", decision:"決策紀錄" };
  const text = (value) => value === null || value === undefined || value === "" ? "UNKNOWN" : String(value);
  const label = (value) => labels[String(value).toLowerCase()] || text(value);
  const number = (value) => value === null || value === undefined ? "UNKNOWN" : Number(value).toLocaleString("zh-TW");
  const safe = (value) => text(value).replace(/[&<>"']/g, (character) => ({"&":"&amp;","<":"&lt;",">":"&gt;","\"":"&quot;","'":"&#39;"}[character]));
  const taipeiDate = () => new Intl.DateTimeFormat("en-CA", { timeZone:"Asia/Taipei", year:"numeric", month:"2-digit", day:"2-digit" }).format(new Date());
  const date = () => $("trading-date").value;
  const statusClass = (value) => {
    const normalized = String(value).toLowerCase();
    if (["completed", "cash", "normal", "succeeded", "filled", "holding", "long", "short"].includes(normalized)) return "ok";
    if (normalized === "warning") return "warn";
    if (["failed", "error"].includes(normalized)) return "bad";
    return "unknown";
  };
  const time = (value) => value ? new Date(value).toLocaleString("zh-TW", { timeZone:"Asia/Taipei", hour12:false }) : "UNKNOWN";
  const fetchData = (path) => fetch(`/api${path}${path.includes("?") ? "&" : "?"}trading_date=${encodeURIComponent(date())}`, { credentials:"same-origin", cache:"no-store" }).then(async (response) => {
    if (response.status === 401) { window.location.href = "/auth/google"; throw new Error("authentication_required"); }
    if (!response.ok) throw new Error(`request_${response.status}`);
    return response.json();
  });
  const setValue = (node, value) => { node.textContent = label(value); node.className = `value ${statusClass(value)}`; };
  const renderToday = (data, pnl, trades) => {
    setValue($("today-status"), data.status);
    $("today-context").textContent = `${label(data.status_source)} · ${text(data.trading_date)}`;
    const position = data.position || {};
    setValue($("position"), position.contracts === null || position.contracts === undefined ? null : `${number(position.contracts)} 口`);
    $("position-context").textContent = `${label(position.direction)} · ${label(position.source)}`;
    $("position-card").hidden = position.contracts === 0;
    const system = data.system_status || {};
    setValue($("system-status"), system.status);
    const reasons = system.reasons || [];
    $("system-context").textContent = reasons.length ? "有需要注意的項目" : "沒有額外警告";
    $("system-detail").hidden = reasons.length === 0;
    $("system-reasons").textContent = reasons.join("、");
    setValue($("today-pnl"), pnl.today_net_pnl_twd === null || pnl.today_net_pnl_twd === undefined ? null : `${number(pnl.today_net_pnl_twd)} TWD`);
    $("trade-count").textContent = `交易次數：${trades.total_trades === undefined ? "UNKNOWN" : trades.total_trades}`;
    const decision = data.decision || {};
    $("decision").innerHTML = [["動作", label(decision.action)], ["策略", decision.strategy_id ? `${decision.strategy_id} ${decision.strategy_version || ""}` : null], ["理由", decision.rationale], ["時間", time(decision.at)], ["來源", label(decision.source)]].map(([name,value]) => `<dt>${name}</dt><dd>${safe(value)}</dd>`).join("");
    const detail = [["商品", position.product], ["合約", position.contract], ["方向", label(position.direction)], ["進場價", position.entry_price_twd === null || position.entry_price_twd === undefined ? null : number(position.entry_price_twd)], ["Mark", position.current_price_twd === null || position.current_price_twd === undefined ? null : number(position.current_price_twd)], ["未實現損益", position.unrealized_pnl_twd === null || position.unrealized_pnl_twd === undefined ? null : `${number(position.unrealized_pnl_twd)} TWD`], ["停損價", position.stop_price_twd === null || position.stop_price_twd === undefined ? null : number(position.stop_price_twd)], ["驗證", position.verified ? "已驗證" : "UNKNOWN"]]; $("position-detail").innerHTML = detail.map(([name,value]) => `<dt>${name}</dt><dd>${safe(value)}</dd>`).join("");
  };
  const renderPNL = (data, trades) => { $("pnl").innerHTML = [["累計淨損益", data.cumulative_pnl_twd === null || data.cumulative_pnl_twd === undefined ? null : `${number(data.cumulative_pnl_twd)} TWD`], ["勝率", null], ["最大回撤", null], ["總交易次數", trades.total_trades === undefined ? null : trades.total_trades]].map(([label,value]) => `<dt>${label}</dt><dd>${safe(value)}</dd>`).join(""); };
  const renderTimeline = (data) => { $("timeline-missing").textContent = data.missing_stages && data.missing_stages.length ? `尚未出現：${data.missing_stages.map(label).join("、")}` : "預期階段都有紀錄"; const rows = data.events || []; $("timeline").innerHTML = rows.length ? rows.map((event) => `<tr><td>${safe(time(event.at))}</td><td>${safe(event.stage)}</td><td class="${statusClass(event.status)}">${safe(label(event.status))}</td><td>${safe(event.error_code)}</td></tr>`).join("") : `<tr><td colspan="4" class="empty">沒有時間線資料</td></tr>`; };
  const renderTrades = (data) => { const rows = data.trades || []; $("trades").innerHTML = rows.length ? rows.map((trade) => `<tr><td>${safe(time(trade.at))}</td><td>UNKNOWN</td><td>${safe(trade.product)}</td><td>${safe(trade.direction || trade.side)}</td><td>${trade.realized_pnl_twd === null || trade.realized_pnl_twd === undefined ? "UNKNOWN" : `${safe(number(trade.realized_pnl_twd))} TWD`}</td></tr>`).join("") : `<tr><td colspan="5" class="empty">沒有成交資料</td></tr>`; };
  const refresh = async () => { $("notice").className = "notice"; $("notice").textContent = `更新中 · ${mode} · ${date()}`; try { const [today,pnl,timeline,trades] = await Promise.all([fetchData("/today"),fetchData("/pnl"),fetchData("/timeline"),fetchData("/trades?limit=20")]); renderToday(today,pnl,trades); renderPNL(pnl,trades); renderTimeline(timeline); renderTrades(trades); $("notice").textContent = `最後更新：${new Date().toLocaleString("zh-TW", { timeZone:"Asia/Taipei", hour12:false })} · 每分鐘自動更新`; } catch (error) { $("notice").className = "notice error"; $("notice").textContent = `讀取失敗：${error.message}`; } };
  $("simulation-label").textContent = mode.toLowerCase() === "paper" ? "Simulation" : "Live read-only";
  $("trading-date").value = taipeiDate();
  $("refresh").addEventListener("click", refresh);
  $("trading-date").addEventListener("change", refresh);
  document.querySelectorAll("[data-range]").forEach((button) => button.addEventListener("click", () => { document.querySelectorAll("[data-range]").forEach((item) => item.setAttribute("aria-pressed", String(item === button))); $("curve").textContent = button.dataset.range === "Today" ? "目前沒有可靠的 Equity 曲線資料，不填假資料。" : `${button.dataset.range} 曲線：目前沒有可靠的歷史序列資料。`; }));
  refresh();
  window.setInterval(refresh, 60000);
})();
