package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// The bots' own data (workspace/decisions/2026-11-17-bot-data-sync.md). A bot
// reads Paper's market data folder read only, and every new day in that folder
// used to be fetched by the old Paper on the way to its own decisions. This
// job fetches the same data without the Paper container, so the bots keep
// their inputs once the old Paper is closed:
//
//   - before the open, the public daily data: the old Paper's own Market CLI
//     commands, each in a one-shot container from the host's current image;
//   - after the day close, the completed session's minute bars of TMF and TX,
//     asked of the bots' market data service and written by this program.
//
// aiql-bot-data.timer runs it; `bot-start` enables that timer and the last
// `bot-stop` disables it. It writes Paper's market data folder and its own
// state file and nothing else. It takes no Paper lock, reads no Recovery Gate
// and no Context, touches neither the Paper container nor a bot's (it only
// asks docker whether any bot exists), starts no unit, and has no order,
// account or cancel path. A step that fails leaves a reason code in the state
// file and waits for the timer's next run; nothing here raises an alert.

const (
	botDataTimer     = "aiql-bot-data.timer"
	botDataService   = "aiql-bot-data.service"
	botDataStateName = "bot-data.json"
	botDataLockName  = "bot-data.lock"
	// Never aiql-bot-<name>, which is a bot's container, and never the bots'
	// label: the bots are counted by it.
	botDataContainer = "aiql-market-data-sync"
	// The night bot takes the newest usable tmf-<day>-<release>.json. This
	// program's capture stands where the old Paper's file has its release.
	botDataRelease = "bot-data"

	// One item is tried at most this often a day, whatever the timer does.
	botDataAttemptLimit = 3
	botDataStateBytes   = 64 * 1024
	botDataAnswerMax    = 4 * 1024 * 1024
	botDataEvidenceMax  = 16 * 1024 * 1024
	// The service answers one request at a time and gives up on a broker call
	// after 30 seconds, twice for one answer; its own guard is 120 seconds.
	botDataAnswerWait = 110 * time.Second
	// A public command is not started with less time than this left, and is
	// cut off this long before the window ends.
	botDataPublicMinimum = time.Minute
	botDataPublicMargin  = 20 * time.Second

	// Taipei clock; every window includes its start and excludes its end.
	//
	// Public data stops at 08:10 whatever is left: the old Paper syncs the
	// same folder itself at 08:15.
	botDataPublicFrom  = "07:40"
	botDataPublicUntil = "08:10"
	// The service takes the request from 13:45 to 14:55 and the night session
	// opens at 15:00.
	botDataBarsFrom  = "14:00"
	botDataBarsUntil = "14:50"
	// The old Paper captures tx-basis-<day>.json itself at 14:00 and has until
	// 14:10; it removes a file it finds unusable. From here on that capture is
	// over and this program may write the file.
	botDataBasisOwnFrom = "14:20"
	// The old Paper captures its TMF file at the 15:00 night open.
	botDataCompareFrom  = "15:05"
	botDataCompareUntil = "16:00"
)

// botDataTaiexFrom is where the TAIEX close history the bots read starts: the
// signal_data_start_date of B1's frozen signal config
// (workspace/research/cycles/research-20261101-batch-6/b1-paper-signal-0.1.0.yaml).
// The signal program wants one snapshot that covers that day through the last
// completed one; a snapshot of a single day cannot be joined to older ones.
const botDataTaiexFrom = "2026-01-02"

// The public items in the order they are fetched; taiex_close needs tx_daily.
var botDataPublicItems = []string{"tmf_daily", "tx_daily", "sector_index", "taiex_close"}

var (
	botDataItems       = append(append([]string{}, botDataPublicItems...), "tx_history", "tmf_bars", "tx_bars")
	botDataStatuses    = []string{"ok", "failed", "skipped", "waiting"}
	botDataSources     = []string{"paper", "bot_data"}
	botDataComparisons = []string{"match", "mismatch", "different_contracts", "none"}
	botDataClockShape  = regexp.MustCompile(`^[0-9]{2}:[0-9]{2}$`)
	// The release part of an evidence file's name, as the night bot reads it.
	botDataReleaseShape = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$`)
	// Test seams: one request line to the market data service and its answer,
	// and where the host says how much memory it has.
	botDataExchange = exchangeBotMarket
	botDataMeminfo  = "/proc/meminfo"
)

// botDataItem is this program's own fetch of one piece of data on one day.
// Status is "ok" (fetched), "failed" (the last try failed; Code says why and
// Detail is the Tool's own inner code), "skipped" (not fetched on such a day)
// or "waiting" (not tried yet; Code says for what). For the bars, Source says
// whose file stands where the bots read ("paper": the old Paper's own capture,
// "bot_data": this program's) and Comparison how the two captures compared.
type botDataItem struct {
	Status     string `json:"status"`
	Code       string `json:"code,omitempty"`
	Detail     string `json:"detail,omitempty"`
	Attempts   int    `json:"attempts"`
	At         string `json:"at,omitempty"`
	Source     string `json:"source,omitempty"`
	Comparison string `json:"comparison,omitempty"`
}

// botDataDay is what the job knows about one Taipei date: whether the
// exchange trades (empty until the calendar was read), the near and next
// delivery months, whether the near month of the day before stops trading
// today, and each item.
type botDataDay struct {
	Day        string                 `json:"day"`
	TradingDay string                 `json:"trading_day,omitempty"`
	NearMonth  string                 `json:"near_month,omitempty"`
	NextMonth  string                 `json:"next_month,omitempty"`
	Settlement bool                   `json:"settlement_day,omitempty"`
	Items      map[string]botDataItem `json:"items"`
}

type botDataLastRun struct {
	At     string `json:"at,omitempty"`
	Status string `json:"status,omitempty"`
	Phase  string `json:"phase,omitempty"`
}

// botDataState is the job's own file in the host state directory: today, the
// last trading day before it, and how the last run ended.
type botDataState struct {
	Version  int            `json:"bot_data_schema_version"`
	Today    botDataDay     `json:"today"`
	Previous *botDataDay    `json:"previous,omitempty"`
	LastRun  botDataLastRun `json:"last_run"`
}

// botDataFacts is what two captures of one session are compared by.
type botDataFacts struct{ sha, near, next string }

func botDataStatePath(cfg Config) string { return filepath.Join(cfg.StateDir, botDataStateName) }

// botDataClean keeps of a stored day only what this program writes: known
// items, known words, code-shaped codes. `bot-status` hands the file to its
// reader, so nothing free-form may come back out of it.
func botDataClean(day botDataDay) botDataDay {
	if !recoveryDate.MatchString(day.Day) {
		return botDataDay{Items: map[string]botDataItem{}}
	}
	if !recoveryHas([]string{"open", "closed"}, day.TradingDay) || day.TradingDay == "open" && (!nightDelivery.MatchString(day.NearMonth) || !nightDelivery.MatchString(day.NextMonth)) {
		// Not a calendar answer: it is read again.
		day.TradingDay, day.NearMonth, day.NextMonth, day.Settlement = "", "", "", false
	}
	items := map[string]botDataItem{}
	for _, name := range botDataItems {
		item, found := day.Items[name]
		if !found {
			continue
		}
		if !recoveryHas(botDataStatuses, item.Status) {
			item.Status = ""
		}
		if !botMarketCode.MatchString(item.Code) {
			item.Code = ""
		}
		if !botMarketCode.MatchString(item.Detail) {
			item.Detail = ""
		}
		if item.Attempts < 0 || item.Attempts > 99 {
			// Unknown: counted as used up.
			item.Attempts = botDataAttemptLimit
		}
		if !botDataClockShape.MatchString(item.At) {
			item.At = ""
		}
		if !recoveryHas(botDataSources, item.Source) {
			item.Source = ""
		}
		if !recoveryHas(botDataComparisons, item.Comparison) {
			item.Comparison = ""
		}
		items[name] = item
	}
	day.Items = items
	return day
}

// botDataLoad reads the state file. A file that is absent, unreadable or not
// this program's starts over: the counters restart, and what bounds the day
// then is the timer's own few runs and the service's own limits.
func botDataLoad(cfg Config) (botDataState, bool) {
	fresh := botDataState{Version: 1, Today: botDataDay{Items: map[string]botDataItem{}}}
	raw, err := readBounded(botDataStatePath(cfg), botDataStateBytes)
	if err != nil {
		return fresh, false
	}
	var state botDataState
	if json.Unmarshal(raw, &state) != nil || state.Version != 1 {
		return fresh, false
	}
	state.Today = botDataClean(state.Today)
	if state.Previous != nil {
		previous := botDataClean(*state.Previous)
		state.Previous = &previous
		if previous.Day == "" {
			state.Previous = nil
		}
	}
	if !botDataClockShape.MatchString(state.LastRun.At) || !botMarketCode.MatchString(state.LastRun.Status) || state.LastRun.Phase != "" && !botMarketCode.MatchString(state.LastRun.Phase) {
		state.LastRun = botDataLastRun{}
	}
	return state, true
}

// botDataSave writes the state whole, synced and renamed: a host that loses
// power finds the old file or the new one, never half of one.
func botDataSave(cfg Config, state botDataState) error {
	raw, err := json.Marshal(state)
	nonce := recoveryNonce()
	if err != nil || nonce == "" || cfg.StateDir == "" {
		return fail("bot_data_state_write_failed")
	}
	temporary := filepath.Join(cfg.StateDir, "."+botDataStateName+"."+nonce[:12])
	write := func() error {
		if err := os.MkdirAll(cfg.StateDir, 0o700); err != nil {
			return err
		}
		file, err := os.OpenFile(temporary, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
		if err != nil {
			return err
		}
		if _, err = file.Write(append(raw, '\n')); err == nil {
			err = file.Sync()
		}
		if closeErr := file.Close(); err == nil {
			err = closeErr
		}
		if err != nil {
			return err
		}
		if err = os.Rename(temporary, botDataStatePath(cfg)); err != nil {
			return err
		}
		directory, err := os.Open(cfg.StateDir)
		if err != nil {
			return err
		}
		err = directory.Sync()
		if closeErr := directory.Close(); err == nil {
			err = closeErr
		}
		return err
	}
	if write() != nil {
		_ = os.Remove(temporary)
		return fail("bot_data_state_write_failed")
	}
	return nil
}

// roll starts a new Taipei date. The day that ends is kept as the previous
// one when the exchange traded on it.
func (s *botDataState) roll(day string) {
	if s.Today.Day == day {
		return
	}
	if s.Today.TradingDay == "open" {
		previous := s.Today
		s.Previous = &previous
	}
	s.Today = botDataDay{Day: day, Items: map[string]botDataItem{}}
}

func botDataPhase(clock string) string {
	switch {
	case clock >= botDataPublicFrom && clock < botDataPublicUntil:
		return "public"
	case clock >= botDataBarsFrom && clock < botDataBarsUntil:
		return "bars"
	case clock >= botDataCompareFrom && clock < botDataCompareUntil:
		return "compare"
	}
	return ""
}

// botDataMonths is the bots' own contract rule (tools/bot/lib/calendar.py):
// a month's contract stops trading on the month's third Wednesday, or on the
// next trading date when the exchange is closed that day, and from that day
// on the near month is the following one. settlement says the day is that
// last trading date.
func botDataMonths(calendar tradingcalendar.Calendar, now time.Time) (near, next string, settlement bool, err error) {
	zone := paperday.Taipei()
	local := now.In(zone)
	day := time.Date(local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, zone)
	first := time.Date(local.Year(), local.Month(), 1, 0, 0, 0, 0, zone)
	last := first.AddDate(0, 0, (int(time.Wednesday)-int(first.Weekday())+7)%7+14)
	for {
		// A date the table does not cover is an error, which ends the walk.
		open, err := calendar.IsTradingDate(last)
		if err != nil {
			return "", "", false, err
		}
		if open {
			break
		}
		last = last.AddDate(0, 0, 1)
	}
	front := first
	if !day.Before(last) {
		front = first.AddDate(0, 1, 0)
	}
	return front.Format("200601"), front.AddDate(0, 1, 0).Format("200601"), day.Equal(last), nil
}

// botDataRun is one run of the job over the state it loaded.
type botDataRun struct {
	cfg   Config
	state *botDataState
	now   func() time.Time
}

func (r *botDataRun) set(name string, change func(*botDataItem)) {
	item := r.state.Today.Items[name]
	change(&item)
	item.At = r.now().Format("15:04")
	r.state.Today.Items[name] = item
}

// attempt counts one try of an item, and stores the count, before the try is
// made: a run that is cut off in the middle has still used it.
func (r *botDataRun) attempt(name string) bool {
	r.set(name, func(item *botDataItem) {
		item.Attempts++
		item.Status, item.Code, item.Detail = "failed", "interrupted", ""
	})
	return botDataSave(r.cfg, *r.state) == nil
}

// BotData is the `bot-data run` action: one run of the data timer. A piece of
// data that could not be fetched is a result in the state file, not an error;
// only a bad argument or a state file that cannot be written fails the run.
func (c *Controller) BotData(ctx context.Context, mode string) (map[string]any, error) {
	if mode != "run" {
		return nil, fail("control_arguments_invalid")
	}
	if c.cfg.StateDir == "" {
		return nil, fail("bot_data_state_write_failed")
	}
	result := map[string]any{"action": "bot-data", "transaction_authority": false, "live_effect": "none"}
	// A run never waits for another one; the timer comes back.
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, botDataLockName), 0)
	if err != nil {
		result["status"] = "lock_unavailable"
		var failure *Failure
		if errors.As(err, &failure) && failure.Code == "control_lock_busy" {
			result["status"] = "busy"
		}
		return result, nil
	}
	defer unlock()
	started := c.now()
	state, _ := botDataLoad(c.cfg)
	state.roll(started.Format(time.DateOnly))
	run := &botDataRun{cfg: c.cfg, state: &state, now: c.now}
	status, phase := run.work(ctx)
	if ctx.Err() != nil {
		// The unit was stopped or the host is going down: what the run did not
		// get to says nothing about the data.
		status = "stopped"
	}
	state.LastRun = botDataLastRun{At: started.Format("15:04"), Status: status, Phase: phase}
	if botDataSave(c.cfg, state) != nil {
		return nil, fail("bot_data_state_write_failed")
	}
	result["status"], result["phase"], result["day"], result["items"] = status, phase, state.Today.Day, state.Today.Items
	return result, nil
}

func (r *botDataRun) work(ctx context.Context) (status, phase string) {
	cfg, today := r.cfg, &r.state.Today
	// A switch or a control install that is not finished can still put the
	// previous image and files back.
	for _, marker := range botBlockingOperations {
		if recoveryExists(filepath.Join(cfg.StateDir, marker)) {
			return "host_operation_pending", ""
		}
	}
	// The data is for the bots: without one there is nobody to fetch it for.
	// The same question `bot-stop` asks before it stops the market service.
	names, err := hostRun(ctx, cfg, "bot_container_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "label=aiql.component=bot", "--format", "{{.Names}}")
	if err != nil {
		return "bots_unknown", ""
	}
	if len(names) == 0 {
		return "no_bots", ""
	}
	if phase = botDataPhase(r.now().Format("15:04")); phase == "" {
		return "nothing_due", ""
	}
	// Read only: which image the host runs now. The bots run the same one.
	// Asked only by a step that starts a container from it: the day's first
	// look at the calendar, and the public data. A day already known to be
	// closed asks nothing more.
	image := ""
	current := func() bool {
		if image != "" {
			return true
		}
		// A pointer that is absent or cannot be read is "", which is not an
		// image ID.
		pointer, _ := deploymentPointer(cfg, "paper")
		if requireLocalImage(ctx, cfg, pointer, "runtime") != nil {
			return false
		}
		image = pointer
		return true
	}
	if today.TradingDay == "" {
		if !current() {
			return "image_unavailable", phase
		}
		if !r.calendar(ctx, image) {
			return "calendar_unavailable", phase
		}
	}
	if today.TradingDay != "open" {
		return "market_closed", phase
	}
	switch phase {
	case "public":
		if !current() {
			return "image_unavailable", phase
		}
		return r.public(ctx, image), phase
	case "bars":
		return r.bars(ctx), phase
	}
	if !r.history(ctx) {
		return "state_write_failed", phase
	}
	return r.compare(), phase
}

// calendar reads the exchange calendar of the year from the image, the one
// the bots themselves read, and records whether today trades and which months
// are near and next. An unknown year or an unreadable table answers nothing.
func (r *botDataRun) calendar(ctx context.Context, image string) bool {
	now := r.now()
	raw, err := hostRun(ctx, r.cfg, "bot_data_calendar_unavailable", 60*time.Second, "docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
		"--memory", "64m", "--pids-limit", "16", "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL", "--user", "10001:10001", "--log-driver", "none",
		"--entrypoint", "cat", image, containerRepository+"/rules/calendars/taifex-"+strconv.Itoa(now.Year())+".json")
	if err != nil {
		return false
	}
	calendar, err := tradingcalendar.Decode(raw)
	if err != nil {
		return false
	}
	open, err := calendar.IsTradingDate(now)
	if err != nil {
		return false
	}
	today := &r.state.Today
	if !open {
		today.TradingDay = "closed"
		return true
	}
	near, next, settlement, err := botDataMonths(calendar, now)
	if err != nil {
		return false
	}
	today.TradingDay, today.NearMonth, today.NextMonth, today.Settlement = "open", near, next, settlement
	return true
}

// public fetches the daily data the old Paper fetches before its 08:15
// decision, with the same commands (syncMarketRoot in capability_market.go),
// up to the calendar day before today.
func (r *botDataRun) public(ctx context.Context, image string) string {
	market := filepath.Join(r.cfg.Root, "paper", "workspace", "data", "market")
	for _, directory := range []string{filepath.Dir(market), market} {
		if !realDirectory(directory) {
			return "market_data_unavailable"
		}
	}
	started := r.now()
	deadline, err := time.ParseInLocation("2006-01-02 15:04", started.Format(time.DateOnly)+" "+botDataPublicUntil, paperday.Taipei())
	if err != nil {
		return "nothing_due"
	}
	end := started.AddDate(0, 0, -1).Format(time.DateOnly)
	if !r.history(ctx) {
		return "state_write_failed"
	}
	cleared := false
	for _, name := range botDataPublicItems {
		if ctx.Err() != nil {
			// A run that is being stopped starts nothing more and counts no try.
			break
		}
		item := r.state.Today.Items[name]
		if item.Status == "ok" || item.Attempts >= botDataAttemptLimit {
			continue
		}
		if name == "taiex_close" && r.state.Today.Items["tx_daily"].Status != "ok" {
			// The index is fetched for TX's last completed day, and the TX
			// data just fetched is what names that day.
			r.set(name, func(item *botDataItem) { item.Status, item.Code, item.Detail = "waiting", "tx_daily_unavailable", "" })
			continue
		}
		if deadline.Sub(r.now()) < botDataPublicMinimum+botDataPublicMargin {
			break
		}
		if !cleared {
			// A container an earlier run was cut off from still holds the name.
			botDataRemoveContainer(ctx, r.cfg)
			cleared = true
		}
		if !r.attempt(name) {
			return "state_write_failed"
		}
		code := r.fetch(ctx, image, market, name, end, deadline)
		r.set(name, func(item *botDataItem) {
			item.Status, item.Code = "ok", ""
			if code != "" {
				item.Status, item.Code = "failed", code
			}
		})
	}
	return "completed"
}

// history brings B1's frozen 13:30 history into Paper's folder
// (bot_data_history.go): a file copy on the host, no container and no
// provider. It runs with the public data and again after the night open, so a
// release switched in after the close has it before the next morning's
// signal. Once it is in place a run only reads the two indexes. False only
// when the try could not be recorded.
func (r *botDataRun) history(ctx context.Context) bool {
	if item := r.state.Today.Items["tx_history"]; item.Status == "ok" || item.Attempts >= botDataAttemptLimit || ctx.Err() != nil {
		return true
	}
	if !r.attempt("tx_history") {
		return false
	}
	code := botDataTickHistory(botDataTickRoots(r.cfg))
	r.set("tx_history", func(item *botDataItem) {
		item.Status, item.Code = "ok", ""
		if code != "" {
			item.Status, item.Code = "failed", code
		}
	})
	return true
}

func (r *botDataRun) fetch(ctx context.Context, image, market, name, end string, deadline time.Time) string {
	tool := func(args ...string) (recoveryObject, string) {
		timeout := deadline.Sub(r.now()) - botDataPublicMargin
		if timeout > marketCommandTimeout {
			timeout = marketCommandTimeout
		}
		if timeout < time.Second {
			return nil, "out_of_time"
		}
		return botDataTool(ctx, r.cfg, image, market, timeout, args...)
	}
	switch name {
	case "tmf_daily":
		_, code := tool("data", "ensure", "--dataset", "futures-daily", "--product", "TMF", "--start", "2024-07-29", "--end", end)
		return code
	case "tx_daily":
		_, code := tool("data", "ensure", "--dataset", "futures-daily", "--product", "TX", "--start", "2021-01-04", "--end", end)
		return code
	case "sector_index":
		_, code := tool("data", "sync", "--source", "twse", "--dataset", "sector-total-return", "--product", "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "--start", "2021-01-04", "--end", end)
		return code
	case "taiex_close":
		summary, code := tool("summary", "--product", "TX", "--session", "day")
		if code != "" {
			return code
		}
		completed := recoveryString(recoveryMap(summary["data"]), "date")
		if !recoveryDate.MatchString(completed) || completed > end {
			return "market_summary_date_invalid"
		}
		synced, code := tool("data", "sync", "--source", "finmind", "--dataset", "taiex-price-index", "--product", "TAIEX-PRICE-INDEX", "--start", botDataTaiexFrom, "--end", completed)
		if code != "" {
			return code
		}
		// The whole range comes back even before the provider has the last
		// day's close; such a snapshot is kept but does not count, so the next
		// round tries again and its snapshot, written later, is the one read.
		if recoveryString(recoveryMap(synced["data"]), "data_end") != completed {
			return "taiex_close_not_published"
		}
		return ""
	}
	return "item_unknown"
}

func botDataRemoveContainer(ctx context.Context, cfg Config) {
	// Also after a cancelled run: a docker client that is cut off leaves its
	// container running.
	cleanup, cancel := context.WithTimeout(context.WithoutCancel(ctx), 90*time.Second)
	defer cancel()
	_, _ = hostRun(cleanup, cfg, "bot_data_container_remove_failed", 60*time.Second, "docker", "rm", "-f", botDataContainer)
}

// botDataTool runs one Market CLI command in its own container and returns the
// Tool's answer, or the reason it has none: the Tool's own error code, or a
// fixed word for what the container did.
//
// The container is the host's current Runtime image with a network. It is
// given Paper's market data folder (writable) and, when the host has one, the
// FinMind token file (read only, the way the Paper container gets it); the
// image's entrypoint puts that token in the Tool's environment. This program
// only checks that the file is there: it never opens it. The container gets
// no Shioaji key, no gateway or market service socket, no bot's book and no
// other host path; its root filesystem is read only, and it is bounded and
// gives way before Paper when the host is short of processor or memory. The
// Tool's output comes back to this program and is stored nowhere.
func botDataTool(ctx context.Context, cfg Config, image, market string, timeout time.Duration, tool ...string) (recoveryObject, string) {
	args := []string{"run", "--rm", "--pull", "never", "--name", botDataContainer,
		"--memory", "768m", "--cpus", "1", "--cpu-shares", "256", "--oom-score-adj", "500", "--pids-limit", "128",
		"--security-opt", "no-new-privileges:true", "--cap-drop", "ALL", "--user", "10001:10001",
		"--read-only", "--tmpfs", botScratchTmpfs, "--log-driver", "none",
		"--label", "aiql.component=market-data-sync",
		"--env", "AIQL_TRANSACTION_AUTHORITY=false", "--env", "AIQL_LIVE_EFFECT=none",
		// The image's own home directory is read only here.
		"--env", "HOME=/tmp",
		"--mount", "type=bind,source=" + market + ",target=" + containerWorkspace + "/data/market"}
	token := filepath.Join(secretsRuntimeDirectory(cfg), "FINMIND_TOKEN")
	if info, err := os.Lstat(token); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		args = append(args, "--mount", "type=bind,source="+token+",target=/run/secrets/FINMIND_TOKEN,readonly")
	}
	args = append(append(args, "--entrypoint", runtimeEntrypoint, image, "python", "-B", containerRepository+"/tools/market/bin/market.py"), tool...)
	result, err := cfg.Runner.Run(ctx, Command{Name: "docker", Args: args, Timeout: timeout, ExtraFiles: []*os.File{}})
	if err != nil {
		botDataRemoveContainer(ctx, cfg)
		var failure *Failure
		if errors.As(err, &failure) && failure.Code == "control_command_timeout" {
			return nil, "timeout"
		}
		return nil, "runner_failed"
	}
	var envelope recoveryObject
	decoded := DecodeLastObject(result.Stdout, &envelope) == nil
	if result.ExitCode != 0 {
		botDataRemoveContainer(ctx, cfg)
		if code := recoveryString(recoveryMap(envelope["error"]), "code"); decoded && botMarketCode.MatchString(code) {
			return nil, code
		}
		switch result.ExitCode {
		case 125, 126, 127:
			// docker could not create or start it.
			return nil, "container_failed"
		case 137:
			return nil, "container_killed"
		}
		return nil, "tool_failed"
	}
	if !decoded || envelope["status"] != "ok" {
		return nil, "tool_output_invalid"
	}
	return envelope, ""
}

// botDataEvidence reads one session-evidence answer or file: a completed,
// current-mode day session of the product on that date from the production
// market data (what basisEvidenceCached and nightEvidenceCached ask of a
// file), with its two delivery months and its session hash.
func botDataEvidence(raw []byte, product, day string) (botDataFacts, bool) {
	value, err := recoveryJSON(raw)
	if err != nil {
		return botDataFacts{}, false
	}
	data := recoveryMap(value["data"])
	// Anything but a list of two reads as a list of none.
	contracts, _ := data["contracts"].([]any)
	if value["tool"] != "market" || value["command"] != "session-evidence" || value["status"] != "ok" || data["date"] != day || data["product"] != product || data["session"] != "day" ||
		data["source"] != "sinopac_shioaji" || data["source_environment"] != "production_market_data" || data["session_complete"] != true || data["historical_rehearsal"] != false ||
		data["read_only"] != true || data["account_queries"] != false || data["subscribe_trade"] != false || data["order_effect"] != "none" || len(contracts) != 2 {
		return botDataFacts{}, false
	}
	facts := botDataFacts{sha: recoveryString(data, "session_sha256"), near: recoveryString(recoveryMap(contracts[0]), "delivery_month"), next: recoveryString(recoveryMap(contracts[1]), "delivery_month")}
	return facts, recoverySHA.MatchString(facts.sha) && nightDelivery.MatchString(facts.near) && nightDelivery.MatchString(facts.next)
}

func botDataFile(path, product, day string) (botDataFacts, bool) {
	raw, err := readBounded(path, botDataEvidenceMax)
	if err != nil {
		return botDataFacts{}, false
	}
	return botDataEvidence(raw, product, day)
}

func botDataCompare(mine, other botDataFacts) string {
	switch {
	case mine.near != other.near || mine.next != other.next:
		return "different_contracts"
	case mine.sha == other.sha:
		return "match"
	}
	return "mismatch"
}

// exchangeBotMarket sends the market data service one request line and reads
// its one answer, which the service ends by closing the connection. It
// returns the answer, or why there is none.
func exchangeBotMarket(ctx context.Context, socket string, request []byte) ([]byte, string) {
	dialer := net.Dialer{Timeout: 3 * time.Second}
	connection, err := dialer.DialContext(ctx, "unix", socket)
	if err != nil {
		return nil, "market_service_unavailable"
	}
	defer connection.Close()
	// A cancelled run does not sit out the whole wait.
	stop := context.AfterFunc(ctx, func() { _ = connection.Close() })
	defer stop()
	if err := connection.SetDeadline(time.Now().Add(botDataAnswerWait)); err != nil {
		return nil, "market_service_no_answer"
	}
	if _, err := connection.Write(request); err != nil {
		return nil, "market_service_no_answer"
	}
	raw, err := io.ReadAll(io.LimitReader(connection, botDataAnswerMax+1))
	if err != nil || len(bytes.TrimSpace(raw)) == 0 {
		return nil, "market_service_no_answer"
	}
	if len(raw) > botDataAnswerMax {
		return nil, "market_service_answer_invalid"
	}
	return raw, ""
}

// askBotMarketEvidence asks the market data service for one product's
// completed day session. It returns the answer as it will be stored and its
// facts, or a reason code: the service's own (with the Tool's inner code as
// detail when it names one), or this program's for an answer that is not the
// session it asked for.
func askBotMarketEvidence(ctx context.Context, socket, product, day, near, next string) (stored []byte, facts botDataFacts, code, detail string) {
	request, err := json.Marshal(map[string]any{"schema_version": 1, "command": "session-evidence", "product": product, "date": day, "near_month": near, "next_month": next})
	if err != nil {
		return nil, botDataFacts{}, "market_service_unavailable", ""
	}
	raw, code := botDataExchange(ctx, socket, append(request, '\n'))
	if code != "" {
		return nil, botDataFacts{}, code, ""
	}
	line := bytes.TrimSpace(raw)
	value, err := recoveryJSON(line)
	if err != nil || value["tool"] != "market" {
		return nil, botDataFacts{}, "market_service_answer_invalid", ""
	}
	if value["status"] == "error" {
		failure := recoveryMap(value["error"])
		if code = recoveryString(failure, "code"); !botMarketCode.MatchString(code) {
			return nil, botDataFacts{}, "market_service_answer_invalid", ""
		}
		if detail = recoveryString(recoveryMap(failure["details"]), "last_error_code"); !botMarketCode.MatchString(detail) {
			detail = ""
		}
		return nil, botDataFacts{}, code, detail
	}
	facts, ok := botDataEvidence(line, product, day)
	if !ok || facts.near != near || facts.next != next {
		// Not the Tool's own session_evidence_invalid: the answer is well formed
		// and is not the day, product, months or kind of session asked for.
		return nil, botDataFacts{}, "session_evidence_mismatch", ""
	}
	return append(append([]byte{}, line...), '\n'), facts, "", ""
}

func botDataEvidenceDirectory(cfg Config) string {
	return filepath.Join(cfg.Root, "paper", "workspace", "data", "market", "session-evidence")
}

// bars stores the completed day session's minute bars where the bots' signal
// programs read them: TMF for the night bot, which decides at 15:00, then TX
// for B1, which reads it the next morning.
func (r *botDataRun) bars(ctx context.Context) string {
	paper := filepath.Join(r.cfg.Root, "paper")
	market := filepath.Join(paper, "workspace", "data", "market")
	directory := botDataEvidenceDirectory(r.cfg)
	// Paper's folder is never created here, only the evidence directory in it;
	// ownedDirectory refuses a link anywhere on the way down from Paper's root.
	if !realDirectory(market) || ownedDirectory(paper, directory, 0o750, runtimeImageUID, runtimeImageUID) != nil {
		return "market_data_unavailable"
	}
	day := r.state.Today.Day
	if !r.capture(ctx, "tmf_bars", "TMF", filepath.Join(directory, "tmf-"+day+"-"+botDataRelease+".json")) {
		return "state_write_failed"
	}
	if r.state.Today.Settlement {
		// The month that stops trading today has no complete session, and the
		// next day's basis belongs to another contract: the old Paper skips
		// this day too (captureBasisEvidence).
		r.set("tx_bars", func(item *botDataItem) {
			item.Status, item.Code, item.Detail = "skipped", "near_contract_expiry_day", ""
		})
		return "completed"
	}
	if !r.capture(ctx, "tx_bars", "TX", filepath.Join(directory, basisEvidenceName(day))) {
		return "state_write_failed"
	}
	return "completed"
}

// capture asks the service for one product's bars and stores them at path,
// unless they are there already. It returns false only when the state file
// cannot be written.
//
// tmf-<day>-bot-data.json is this program's own name: a usable file there is
// its own earlier capture. tx-basis-<day>.json is the name B1 reads and the
// old Paper writes: while a usable file is there this program's answer is only
// compared with it, and before botDataBasisOwnFrom a missing or unusable one
// is left to the old Paper, which may be capturing it now.
func (r *botDataRun) capture(ctx context.Context, name, product, path string) bool {
	today := &r.state.Today
	item := today.Items[name]
	if item.Status == "ok" {
		return true
	}
	held, usable := botDataFile(path, product, today.Day)
	if product == "TMF" && usable && held.near == today.NearMonth && held.next == today.NextMonth {
		r.set(name, func(item *botDataItem) { item.Status, item.Code, item.Detail, item.Source = "ok", "", "", "bot_data" })
		return true
	}
	if product == "TX" && !usable && r.now().Format("15:04") < botDataBasisOwnFrom {
		r.set(name, func(item *botDataItem) { item.Status, item.Code, item.Detail = "waiting", "paper_capture_window", "" })
		return true
	}
	// No more tries today, or the run is being stopped: a try that cannot be
	// made is not counted.
	if item.Attempts >= botDataAttemptLimit || ctx.Err() != nil {
		return true
	}
	if !r.attempt(name) {
		return false
	}
	// What stands at the bots' path whatever this try brings.
	source := ""
	if product == "TX" && usable {
		source = "paper"
	}
	stored, facts, code, detail := askBotMarketEvidence(ctx, botMarketSocket, product, today.Day, today.NearMonth, today.NextMonth)
	if code != "" {
		r.set(name, func(item *botDataItem) {
			item.Status, item.Code, item.Detail, item.Source = "failed", code, detail, source
		})
		return true
	}
	if source == "paper" {
		r.set(name, func(item *botDataItem) {
			item.Status, item.Code, item.Source, item.Comparison = "ok", "", source, botDataCompare(facts, held)
		})
		return true
	}
	if err := writeOwned(path, stored, 0o440, runtimeImageUID, runtimeImageUID); err != nil {
		r.set(name, func(item *botDataItem) { item.Status, item.Code, item.Source = "failed", "evidence_write_failed", "" })
		return true
	}
	r.set(name, func(item *botDataItem) { item.Status, item.Code, item.Source = "ok", "", "bot_data" })
	return true
}

// compare sets this program's TMF capture beside the old Paper's own, which
// the old Paper writes at the 15:00 night open as tmf-<day>-<its release>.json.
// It reads two files and asks nobody.
func (r *botDataRun) compare() string {
	day := r.state.Today.Day
	directory := botDataEvidenceDirectory(r.cfg)
	mine, usable := botDataFile(filepath.Join(directory, "tmf-"+day+"-"+botDataRelease+".json"), "TMF", day)
	if !usable {
		return "completed"
	}
	comparison := "none"
	prefix := "tmf-" + day + "-"
	entries, _ := os.ReadDir(directory)
	var newest time.Time
	for _, entry := range entries {
		name := entry.Name()
		release := strings.TrimSuffix(strings.TrimPrefix(name, prefix), ".json")
		if !strings.HasPrefix(name, prefix) || !strings.HasSuffix(name, ".json") || release == botDataRelease || !botDataReleaseShape.MatchString(release) {
			continue
		}
		// A link or a directory under such a name is not read (botDataFile).
		info, err := os.Lstat(filepath.Join(directory, name))
		if err != nil || comparison != "none" && !info.ModTime().After(newest) {
			continue
		}
		if other, ok := botDataFile(filepath.Join(directory, name), "TMF", day); ok {
			comparison, newest = botDataCompare(mine, other), info.ModTime()
		}
	}
	r.set("tmf_bars", func(item *botDataItem) { item.Comparison = comparison })
	return "completed"
}

// botDataReport is what `bot-status` shows of the job: its state file as it
// was cleaned on reading.
func botDataReport(cfg Config) map[string]any {
	state, recorded := botDataLoad(cfg)
	report := map[string]any{"recorded": recorded, "today": state.Today, "last_run": state.LastRun}
	if state.Previous != nil {
		report["previous"] = *state.Previous
	}
	return report
}

// hostMemory is the host's own account of its memory, in kilobytes: with
// every bot bounded at 512m beside Paper, what is left is what tells whether
// one more fits.
func hostMemory() any {
	raw, err := readBounded(botDataMeminfo, 64*1024)
	if err != nil {
		return "unavailable"
	}
	memory := map[string]any{}
	for _, line := range strings.Split(string(raw), "\n") {
		fields := strings.Fields(line)
		if len(fields) != 3 || fields[2] != "kB" {
			continue
		}
		key := map[string]string{"MemTotal:": "total_kb", "MemAvailable:": "available_kb"}[fields[0]]
		if value, err := strconv.ParseInt(fields[1], 10, 64); key != "" && err == nil && value >= 0 {
			memory[key] = value
		}
	}
	if len(memory) != 2 {
		return "unavailable"
	}
	return memory
}
