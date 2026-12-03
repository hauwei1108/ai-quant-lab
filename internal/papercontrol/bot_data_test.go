package papercontrol

import (
	"bufio"
	"bytes"
	"context"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

const (
	// A Thursday after the November 2026 settlement day (Wednesday the 18th).
	botDataTestDay = "2026-11-19"
	botDataShaA    = "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
	botDataShaB    = "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
)

func botDataAt(t *testing.T, stamp string) time.Time {
	t.Helper()
	moment, err := time.ParseInLocation("2006-01-02 15:04:05", stamp, paperday.Taipei())
	if err != nil {
		t.Fatal(err)
	}
	return moment
}

// botDataEnvelope is a session-evidence answer as the market data service
// gives it and as the old Paper's own capture stores it.
func botDataEnvelope(product, day, near, next, sha string) string {
	return `{"schema_version":1,"tool":"market","command":"session-evidence","status":"ok","data":{"source":"sinopac_shioaji","source_environment":"production_market_data","product":"` + product + `","date":"` + day +
		`","session":"day","session_complete":true,"historical_rehearsal":false,"contracts":[{"code":"N","delivery_month":"` + near + `","bar_count":300},{"code":"X","delivery_month":"` + next +
		`","bar_count":300}],"session_sha256":"` + sha + `","artifact":null,"read_only":true,"account_queries":false,"subscribe_trade":false,"order_effect":"none"},"error":null}`
}

type botDataToolAnswer struct {
	stdout string
	exit   int
	err    error
}

// botDataRunner answers the docker commands of the data job and records each
// one with the time it was given.
type botDataRunner struct {
	t        *testing.T
	calls    []string
	timeouts []time.Duration
	// cancelled says, for each call, whether its context was already cancelled.
	cancelled []bool
	onCall    func(text string)
	bots      string
	label     string
	calendar  string
	// units is what systemd shows of the units it is asked about.
	units string
	fail  map[string]bool
	// tools answers a Market CLI command by the start of its arguments.
	tools  map[string]botDataToolAnswer
	onTool func(tool string)
}

func (r *botDataRunner) Run(ctx context.Context, c Command) (CommandResult, error) {
	text := strings.Join(append([]string{c.Name}, c.Args...), " ")
	r.calls = append(r.calls, text)
	r.timeouts = append(r.timeouts, c.Timeout)
	r.cancelled = append(r.cancelled, ctx.Err() != nil)
	// A child that inherited the job's lock would hold it after the job ended.
	if c.ExtraFiles == nil {
		r.t.Errorf("%s would inherit the control locks", text)
	}
	if r.onCall != nil {
		r.onCall(text)
	}
	// As the real runner: nothing is started under a context that is over.
	if ctx.Err() != nil {
		return CommandResult{}, ctx.Err()
	}
	for prefix := range r.fail {
		if strings.HasPrefix(text, prefix) {
			return CommandResult{ExitCode: 1}, nil
		}
	}
	switch {
	case strings.HasPrefix(text, "systemctl show "):
		return CommandResult{Stdout: []byte(r.units)}, nil
	case strings.HasPrefix(text, "docker ps"):
		return CommandResult{Stdout: []byte(r.bots)}, nil
	case strings.HasPrefix(text, "docker image inspect"):
		return CommandResult{Stdout: []byte(r.label + "\n")}, nil
	case strings.HasPrefix(text, "docker run") && strings.Contains(text, " --entrypoint cat "):
		return CommandResult{Stdout: []byte(r.calendar)}, nil
	case strings.HasPrefix(text, "docker run") && strings.Contains(text, "/market.py "):
		tool := text[strings.Index(text, "/market.py ")+len("/market.py "):]
		if r.onTool != nil {
			r.onTool(tool)
		}
		best := ""
		for prefix := range r.tools {
			if strings.HasPrefix(tool, prefix) && len(prefix) >= len(best) {
				best = prefix
			}
		}
		if answer, found := r.tools[best]; found {
			return CommandResult{Stdout: []byte(answer.stdout), ExitCode: answer.exit}, answer.err
		}
		if strings.HasPrefix(tool, "data sync --source finmind --dataset taiex-price-index ") {
			// The provider has every day asked for.
			end := tool[strings.LastIndex(tool, " ")+1:]
			return CommandResult{Stdout: []byte(`{"status":"ok","data":{"data_end":"` + end + `"}}` + "\n")}, nil
		}
		return CommandResult{Stdout: []byte(`{"status":"ok","data":{}}` + "\n")}, nil
	}
	return CommandResult{}, nil
}

func (r *botDataRunner) starting(prefix string) []string {
	found := []string{}
	for _, call := range r.calls {
		if strings.HasPrefix(call, prefix) {
			found = append(found, call)
		}
	}
	return found
}

// tools lists the Market CLI commands that ran, by their arguments.
func (r *botDataRunner) toolRuns() []string {
	found := []string{}
	for _, call := range r.calls {
		if at := strings.Index(call, "/market.py "); strings.HasPrefix(call, "docker run") && at >= 0 {
			found = append(found, call[at+len("/market.py "):])
		}
	}
	return found
}

type botDataFixture struct {
	*botFixture
	t      *testing.T
	runner *botDataRunner
	now    time.Time
	// asked holds each request sent to the market data service.
	asked []map[string]any
	// refuse makes the exchange itself fail for a product; answer builds the
	// service's line for a request.
	refuse map[string]string
	answer func(request map[string]any) string
	onAsk  func(product string)
	owners []string
	// chowned holds each path handed to a user, as "path uid:gid".
	chowned []string
	// ctx is the run's context; nil is the background.
	ctx     context.Context
	market  string
	folder  string
	meminfo string
}

// botDataHost is a host with one bot on it, on a trading day, whose image
// carries the repository's own 2026 calendar.
func botDataHost(t *testing.T, stamp string) *botDataFixture {
	t.Helper()
	base := botHost(t)
	calendar, err := os.ReadFile(filepath.Join("..", "..", "rules", "calendars", "taifex-2026.json"))
	if err != nil {
		t.Fatal(err)
	}
	fx := &botDataFixture{botFixture: base, t: t, now: botDataAt(t, stamp), refuse: map[string]string{}}
	fx.runner = &botDataRunner{t: t, bots: "aiql-bot-" + botTestName + "\n", label: "runtime", calendar: string(calendar), fail: map[string]bool{},
		tools: map[string]botDataToolAnswer{"summary ": {stdout: `{"status":"ok","data":{"date":"2026-11-18"}}` + "\n"}}}
	fx.cfg.Runner = fx.runner
	fx.cfg.Now = func() time.Time { return fx.now }
	fx.market = filepath.Join(fx.data, "market")
	fx.folder = filepath.Join(fx.market, "session-evidence")
	// Development's frozen TX tick bars, which B1's history step copies.
	source, _ := botDataTickRoots(fx.cfg)
	botDataTickSource(t, source, botDataTickSnapshot{"2026-01-02", "2026-03-31", "a1"})
	fx.meminfo = filepath.Join(t.TempDir(), "meminfo")
	if err := os.WriteFile(fx.meminfo, []byte("MemTotal:        3926416 kB\nMemFree:          181204 kB\nMemAvailable:    1432100 kB\nHugePages_Total:       0\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(fx.secrets, "FINMIND_TOKEN"), []byte("fixture\n"), 0o600); err != nil {
		t.Fatal(err)
	}
	fx.answer = func(request map[string]any) string {
		product, _ := request["product"].(string)
		sha := botDataShaA
		if product == "TX" {
			sha = botDataShaB
		}
		return botDataEnvelope(product, request["date"].(string), request["near_month"].(string), request["next_month"].(string), sha) + "\n"
	}
	exchange, fchown, meminfo := botDataExchange, hostFchown, botDataMeminfo
	t.Cleanup(func() { botDataExchange, hostFchown, botDataMeminfo = exchange, fchown, meminfo })
	botDataMeminfo = fx.meminfo
	// botHost puts the real hostChown back when the test ends.
	hostChown = func(path string, uid, gid int) error {
		fx.chowned = append(fx.chowned, path+" "+itoa(uid)+":"+itoa(gid))
		return nil
	}
	hostFchown = func(file *os.File, uid, gid int) error {
		fx.owners = append(fx.owners, filepath.Base(file.Name())+" "+strings.Join([]string{itoa(uid), itoa(gid)}, ":"))
		return nil
	}
	botDataExchange = func(_ context.Context, socket string, request []byte) ([]byte, string) {
		if socket != botMarketSocket || !bytes.HasSuffix(request, []byte("\n")) || bytes.Count(request, []byte("\n")) != 1 {
			t.Fatalf("unexpected exchange on %s: %q", socket, request)
		}
		var decoded map[string]any
		if err := json.Unmarshal(request, &decoded); err != nil {
			t.Fatalf("request is not JSON: %q", request)
		}
		fx.asked = append(fx.asked, decoded)
		product, _ := decoded["product"].(string)
		if fx.onAsk != nil {
			fx.onAsk(product)
		}
		if code := fx.refuse[product]; code != "" {
			return nil, code
		}
		return []byte(fx.answer(decoded)), ""
	}
	return fx
}

func itoa(value int) string {
	raw, _ := json.Marshal(value)
	return string(raw)
}

func (fx *botDataFixture) at(clock string) {
	fx.t.Helper()
	fx.now = botDataAt(fx.t, fx.now.Format(time.DateOnly)+" "+clock)
}

func (fx *botDataFixture) run() map[string]any {
	fx.t.Helper()
	fx.runner.calls, fx.runner.timeouts, fx.runner.cancelled = nil, nil, nil
	ctx := fx.ctx
	if ctx == nil {
		ctx = context.Background()
	}
	out, err := (&Controller{cfg: fx.cfg}).BotData(ctx, "run")
	if err != nil {
		fx.t.Fatalf("the run failed: %v", err)
	}
	if out["action"] != "bot-data" || out["transaction_authority"] != false || out["live_effect"] != "none" {
		fx.t.Fatalf("unexpected result %v", out)
	}
	return out
}

func (fx *botDataFixture) state() botDataState {
	fx.t.Helper()
	raw, err := os.ReadFile(botDataStatePath(fx.cfg))
	if err != nil {
		fx.t.Fatal(err)
	}
	var state botDataState
	if err := json.Unmarshal(raw, &state); err != nil {
		fx.t.Fatal(err)
	}
	return state
}

func (fx *botDataFixture) item(name string) botDataItem {
	fx.t.Helper()
	return fx.state().Today.Items[name]
}

func (fx *botDataFixture) products() string {
	names := []string{}
	for _, request := range fx.asked {
		names = append(names, request["product"].(string))
	}
	return strings.Join(names, ",")
}

func (fx *botDataFixture) write(path, content string) {
	fx.t.Helper()
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		fx.t.Fatal(err)
	}
	if err := os.WriteFile(path, []byte(content), 0o640); err != nil {
		fx.t.Fatal(err)
	}
}

func TestTheBotDataActionTakesOnlyRun(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	controller := &Controller{cfg: fx.cfg}
	for _, args := range [][]string{{"bot-data"}, {"bot-data", "status"}, {"bot-data", "run", "now"}, {"bot-data", ""}, {"bot-data", "run "}} {
		_, err := controller.Execute(context.Background(), args)
		botFailure(t, err, "control_arguments_invalid")
	}
	if len(fx.runner.calls) != 0 || recoveryExists(botDataStatePath(fx.cfg)) {
		t.Fatalf("a malformed action did something: %v", fx.runner.calls)
	}
	value, err := controller.Execute(context.Background(), []string{"bot-data", "run"})
	if out, ok := value.(map[string]any); err != nil || !ok || out["status"] != "completed" || out["phase"] != "public" || out["day"] != botDataTestDay {
		t.Fatalf("unexpected run %v %v", value, err)
	}
	// A run is nobody's alert: a failed one is not turned into a notification.
	if component, status := notificationForResult("bot-data", value, fail("bot_data_state_write_failed")); component != "" || status != "" {
		t.Fatalf("the data job raises an alert: %s %s", component, status)
	}
}

func TestBotDataDoesNothingWithoutABotOrBesideAnUnfinishedHostOperation(t *testing.T) {
	bots := "docker ps -a --filter label=aiql.component=bot --format {{.Names}}"
	t.Run("no bot", func(t *testing.T) {
		fx := botDataHost(t, botDataTestDay+" 07:40:00")
		fx.runner.bots = ""
		if out := fx.run(); out["status"] != "no_bots" || !reflect.DeepEqual(fx.runner.calls, []string{bots}) {
			t.Fatalf("a host without bots: %v %v", out, fx.runner.calls)
		}
		if state := fx.state(); state.LastRun.Status != "no_bots" || state.LastRun.At != "07:40" || state.Today.TradingDay != "" || len(state.Today.Items) != 0 {
			t.Fatalf("unexpected state %+v", state)
		}
	})
	t.Run("the bots cannot be listed", func(t *testing.T) {
		fx := botDataHost(t, botDataTestDay+" 14:02:00")
		fx.runner.fail["docker ps"] = true
		if out := fx.run(); out["status"] != "bots_unknown" || !reflect.DeepEqual(fx.runner.calls, []string{bots}) || len(fx.asked) != 0 {
			t.Fatalf("an unknown bot list: %v %v", out, fx.runner.calls)
		}
	})
	for _, marker := range []string{"host-control-install.pending.json", "paper-switch.pending.json"} {
		t.Run(marker, func(t *testing.T) {
			for _, clock := range []string{"07:40:00", "14:02:00", "15:12:00"} {
				fx := botDataHost(t, botDataTestDay+" "+clock)
				writeBotFile(t, filepath.Join(fx.cfg.StateDir, marker))
				if out := fx.run(); out["status"] != "host_operation_pending" || len(fx.runner.calls) != 0 || len(fx.asked) != 0 {
					t.Fatalf("%s: ran beside an unfinished operation: %v %v", clock, out, fx.runner.calls)
				}
			}
		})
	}
	t.Run("outside its windows", func(t *testing.T) {
		for _, clock := range []string{"00:00:00", "07:39:59", "08:10:00", "09:01:00", "13:59:59", "14:50:00", "15:04:59", "16:00:00", "23:59:59"} {
			fx := botDataHost(t, botDataTestDay+" "+clock)
			if out := fx.run(); out["status"] != "nothing_due" || out["phase"] != "" || !reflect.DeepEqual(fx.runner.calls, []string{bots}) || len(fx.asked) != 0 {
				t.Fatalf("%s: %v %v", clock, out, fx.runner.calls)
			}
		}
		for clock, phase := range map[string]string{"07:40:00": "public", "08:09:59": "public", "14:00:00": "bars", "14:49:59": "bars", "15:05:00": "compare", "15:59:59": "compare"} {
			fx := botDataHost(t, botDataTestDay+" "+clock)
			if out := fx.run(); out["status"] != "completed" || out["phase"] != phase {
				t.Fatalf("%s: %v", clock, out)
			}
		}
	})
}

type botDataBusyLocks struct {
	code  string
	asked []string
}

func (l *botDataBusyLocks) Lock(_ context.Context, path string, wait time.Duration) (Unlock, error) {
	l.asked = append(l.asked, filepath.Base(path)+" "+wait.String())
	return nil, fail(l.code)
}

func TestBotDataTakesOnlyItsOwnLockAndNeverWaitsForIt(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	locks := fx.cfg.Locks.(*recoveryTestLocks)
	asked := []string{}
	locks.onLock = func(path string) { asked = append(asked, filepath.Base(path)) }
	// Held for as long as the run works: a second run beside it would count
	// the same tries twice.
	working := 0
	fx.runner.onCall = func(text string) {
		working++
		if locks.held[filepath.Join(fx.cfg.StateDir, "bot-data.lock")] != 1 {
			t.Fatalf("%s ran without the job's lock", text)
		}
	}
	fx.onAsk = func(product string) {
		working++
		if locks.held[filepath.Join(fx.cfg.StateDir, "bot-data.lock")] != 1 {
			t.Fatalf("%s was asked for without the job's lock", product)
		}
	}
	for _, clock := range []string{"07:40:00", "14:22:00", "15:12:00"} {
		fx.at(clock)
		fx.run()
	}
	if working < 10 {
		t.Fatalf("the runs did too little to say anything: %d", working)
	}
	// Never Paper's control, tick or safety lock, and not the bots' own either.
	if !reflect.DeepEqual(asked, []string{"bot-data.lock", "bot-data.lock", "bot-data.lock"}) {
		t.Fatalf("unexpected locks %v", asked)
	}
	if locks.held[filepath.Join(fx.cfg.StateDir, "bot-data.lock")] != 0 {
		t.Fatal("the lock was kept after the run")
	}
	for code, status := range map[string]string{"control_lock_busy": "busy", "control_lock_unavailable": "lock_unavailable"} {
		fx := botDataHost(t, botDataTestDay+" 14:02:00")
		busy := &botDataBusyLocks{code: code}
		fx.cfg.Locks = busy
		out := fx.run()
		// Another run is at work: nothing is read, asked or written, and the
		// timer's next run is not waited for.
		if out["status"] != status || len(fx.runner.calls) != 0 || len(fx.asked) != 0 || recoveryExists(botDataStatePath(fx.cfg)) || !reflect.DeepEqual(busy.asked, []string{"bot-data.lock 0s"}) {
			t.Fatalf("%s: %v %v %v", code, out, fx.runner.calls, busy.asked)
		}
	}
}

func TestBotDataReadsTheTradingDayAndTheContractMonthsFromTheImagesCalendar(t *testing.T) {
	cases := []struct {
		day, near, next string
		settlement      bool
	}{
		{"2026-11-17", "202611", "202612", false},
		// The third Wednesday: from this day on the near month is December.
		{"2026-11-18", "202612", "202701", true},
		{"2026-11-19", "202612", "202701", false},
		{"2026-12-01", "202612", "202701", false},
		{"2026-12-16", "202701", "202702", true},
		{"2026-12-31", "202701", "202702", false},
	}
	for _, tc := range cases {
		fx := botDataHost(t, tc.day+" 07:40:00")
		if out := fx.run(); out["status"] != "completed" {
			t.Fatalf("%s: %v", tc.day, out)
		}
		if state := fx.state(); state.Today.Day != tc.day || state.Today.TradingDay != "open" || state.Today.NearMonth != tc.near || state.Today.NextMonth != tc.next || state.Today.Settlement != tc.settlement {
			t.Fatalf("%s: unexpected day %+v", tc.day, state.Today)
		}
		read := fx.runner.starting("docker run --rm --pull never --network none")
		want := "docker run --rm --pull never --network none --read-only --memory 64m --pids-limit 16 --security-opt no-new-privileges:true --cap-drop ALL --user 10001:10001 --log-driver none --entrypoint cat " + recoveryTestImage + " /opt/aiql/rules/calendars/taifex-2026.json"
		if !reflect.DeepEqual(read, []string{want}) {
			t.Fatalf("%s: unexpected calendar read %v", tc.day, read)
		}
		// Once a day: the next run reads the answer it stored.
		fx.at("07:50:00")
		fx.run()
		if len(fx.runner.starting("docker run --rm --pull never --network none")) != 0 {
			t.Fatalf("%s: the calendar was read again", tc.day)
		}
	}
}

func TestBotDataDoesNothingOnADayTheExchangeIsClosed(t *testing.T) {
	// 2026-12-25 is a weekday the exchange is closed on.
	for _, clock := range []string{"07:40:00", "14:02:00", "15:12:00"} {
		fx := botDataHost(t, "2026-12-25 "+clock)
		out := fx.run()
		if out["status"] != "market_closed" || len(fx.runner.toolRuns()) != 0 || len(fx.asked) != 0 || len(fx.runner.starting("docker rm")) != 0 {
			t.Fatalf("%s: a closed day was worked on: %v %v", clock, out, fx.runner.calls)
		}
		if state := fx.state(); state.Today.TradingDay != "closed" || state.Today.NearMonth != "" || len(state.Today.Items) != 0 {
			t.Fatalf("%s: unexpected state %+v", clock, state.Today)
		}
		// The stored answer is enough for the day's later runs.
		fx.run()
		if len(fx.runner.calls) != 1 {
			t.Fatalf("%s: a closed day was looked up again: %v", clock, fx.runner.calls)
		}
	}
}

func TestBotDataWithoutAnImageOrACalendarFetchesNothing(t *testing.T) {
	cases := []struct {
		name, status string
		arrange      func(fx *botDataFixture)
	}{
		{"no current image", "image_unavailable", func(fx *botDataFixture) { removeBotPath(fx.t, fx.pointer) }},
		{"the pointer cannot be read", "image_unavailable", func(fx *botDataFixture) {
			removeBotPath(fx.t, fx.pointer)
			if err := os.Mkdir(fx.pointer, 0o755); err != nil {
				fx.t.Fatal(err)
			}
		}},
		{"the pointer is not an image", "image_unavailable", func(fx *botDataFixture) { fx.write(fx.pointer, "aiql-paper-runtime:latest\n") }},
		{"the image is not on the host", "image_unavailable", func(fx *botDataFixture) { fx.runner.fail["docker image inspect"] = true }},
		{"the image is not a Runtime image", "image_unavailable", func(fx *botDataFixture) { fx.runner.label = "dashboard" }},
		{"the calendar cannot be read", "calendar_unavailable", func(fx *botDataFixture) { fx.runner.fail["docker run --rm --pull never --network none"] = true }},
		{"the calendar is not a calendar", "calendar_unavailable", func(fx *botDataFixture) { fx.runner.calendar = "{}\n" }},
		// The image's table is for another year: an unknown year is not a trading day.
		{"the calendar is another year's", "calendar_unavailable", func(fx *botDataFixture) {
			fx.runner.calendar = strings.ReplaceAll(fx.runner.calendar, "2026", "2025")
		}},
	}
	for _, tc := range cases {
		for _, clock := range []string{"07:40:00", "14:02:00"} {
			fx := botDataHost(t, botDataTestDay+" "+clock)
			tc.arrange(fx)
			out := fx.run()
			if out["status"] != tc.status || len(fx.runner.toolRuns()) != 0 || len(fx.asked) != 0 {
				t.Fatalf("%s at %s: %v %v", tc.name, clock, out, fx.runner.calls)
			}
			if state := fx.state(); state.Today.TradingDay != "" || state.LastRun.Status != tc.status {
				t.Fatalf("%s at %s: unexpected state %+v", tc.name, clock, state)
			}
		}
	}
	// The image can go between two runs of one morning. The calendar's answer
	// is stored by then, and still no container is started without the image.
	for _, tc := range cases[:5] {
		fx := botDataHost(t, botDataTestDay+" 07:40:00")
		fx.runner.tools["data ensure --dataset futures-daily --product TMF"] = botDataToolAnswer{exit: 1}
		fx.run()
		tc.arrange(fx)
		fx.at("07:50:00")
		out := fx.run()
		if out["status"] != "image_unavailable" || len(fx.runner.toolRuns()) != 0 || len(fx.runner.starting("docker rm")) != 0 || len(fx.runner.starting("docker run")) != 0 {
			t.Fatalf("%s at the second run: %v %v", tc.name, out, fx.runner.calls)
		}
		if item := fx.item("tmf_daily"); item.Attempts != 1 || item.At != "07:40" {
			t.Fatalf("%s: a try was counted without an image: %+v", tc.name, item)
		}
		// The bars come from the market data service: that step starts no
		// container and needs no image.
		fx.at("14:02:00")
		if out := fx.run(); out["status"] != "completed" || fx.products() != "TMF" || len(fx.runner.calls) != 1 {
			t.Fatalf("%s: the bars waited for an image: %v %v", tc.name, out, fx.runner.calls)
		}
	}
}

func TestBotDataMonthsFollowTheBotsOwnContractRule(t *testing.T) {
	read := func(year string, mutate func(string) string) tradingcalendar.Calendar {
		raw, err := os.ReadFile(filepath.Join("..", "..", "rules", "calendars", "taifex-"+year+".json"))
		if err != nil {
			t.Fatal(err)
		}
		calendar, err := tradingcalendar.Decode([]byte(mutate(string(raw))))
		if err != nil {
			t.Fatal(err)
		}
		return calendar
	}
	official := read("2026", func(raw string) string { return raw })
	following := read("2027", func(raw string) string { return raw })
	// The same table with the November third Wednesday closed: the contract
	// then stops trading on the next trading date.
	shifted := read("2026", func(raw string) string {
		return strings.Replace(raw, `"2026-12-25"`, `"2026-11-18", "2026-12-25"`, 1)
	})
	// And with every day from that Wednesday to the month's end closed: the
	// bots' rule walks on into December, so November never settles in November.
	monthLong := read("2026", func(raw string) string {
		days := []string{}
		for day := 18; day <= 30; day++ {
			if weekday := botDataAt(t, "2026-11-"+itoa(day)+" 09:00:00").Weekday(); weekday != time.Saturday && weekday != time.Sunday {
				days = append(days, `"2026-11-`+itoa(day)+`"`)
			}
		}
		return strings.Replace(raw, `"2026-12-25"`, strings.Join(days, ", ")+`, "2026-12-25"`, 1)
	})
	if open, err := shifted.IsTradingDate(botDataAt(t, "2026-11-18 09:00:00")); err != nil || open {
		t.Fatalf("the fixture did not close the third Wednesday: %v %v", open, err)
	}
	cases := []struct {
		calendar        tradingcalendar.Calendar
		stamp           string
		near, next      string
		settlement, bad bool
	}{
		{official, "2026-11-02 07:40:00", "202611", "202612", false, false},
		{official, "2026-11-17 23:59:59", "202611", "202612", false, false},
		{official, "2026-11-18 00:00:00", "202612", "202701", true, false},
		{official, "2026-11-18 14:02:00", "202612", "202701", true, false},
		{official, "2026-11-30 14:02:00", "202612", "202701", false, false},
		{official, "2026-01-21 14:02:00", "202602", "202603", true, false},
		{official, "2026-01-20 14:02:00", "202601", "202602", false, false},
		{shifted, "2026-11-17 14:02:00", "202611", "202612", false, false},
		// Closed itself: still November's last sessions are ahead.
		{shifted, "2026-11-18 14:02:00", "202611", "202612", false, false},
		{shifted, "2026-11-19 14:02:00", "202612", "202701", true, false},
		{shifted, "2026-11-20 14:02:00", "202612", "202701", false, false},
		// Another year than the table's is unknown.
		{official, "2027-01-04 14:02:00", "", "", false, true},
		// The new year from its own table, the one the image carries by then.
		{following, "2027-01-04 14:02:00", "202701", "202702", false, false},
		{following, "2027-01-20 14:02:00", "202702", "202703", true, false},
		{following, "2027-12-31 14:02:00", "202801", "202802", false, false},
		{monthLong, "2026-11-17 14:02:00", "202611", "202612", false, false},
		{monthLong, "2026-11-30 14:02:00", "202611", "202612", false, false},
	}
	for _, tc := range cases {
		near, next, settlement, err := botDataMonths(tc.calendar, botDataAt(t, tc.stamp))
		if (err != nil) != tc.bad || near != tc.near || next != tc.next || settlement != tc.settlement {
			t.Fatalf("%s: %s %s %v %v", tc.stamp, near, next, settlement, err)
		}
	}
	// The instant is read in Taipei time whatever zone it carries.
	utc := botDataAt(t, "2026-11-18 00:30:00").UTC()
	if near, _, settlement, err := botDataMonths(official, utc); err != nil || near != "202612" || !settlement {
		t.Fatalf("a UTC instant was read on another date: %s %v %v", near, settlement, err)
	}
}

func botDataToolCommand(fx *botDataFixture, token bool, tool string) string {
	command := "docker run --rm --pull never --name aiql-market-data-sync --memory 768m --cpus 1 --cpu-shares 256 --oom-score-adj 500 --pids-limit 128" +
		" --security-opt no-new-privileges:true --cap-drop ALL --user 10001:10001 --read-only --tmpfs /tmp:rw,nosuid,nodev,size=64m --log-driver none" +
		" --label aiql.component=market-data-sync --env AIQL_TRANSACTION_AUTHORITY=false --env AIQL_LIVE_EFFECT=none --env HOME=/tmp" +
		" --mount type=bind,source=" + fx.market + ",target=/opt/aiql/workspace/data/market"
	if token {
		command += " --mount type=bind,source=" + filepath.Join(fx.secrets, "FINMIND_TOKEN") + ",target=/run/secrets/FINMIND_TOKEN,readonly"
	}
	return command + " --entrypoint /opt/aiql/bin/entrypoint " + recoveryTestImage + " python -B /opt/aiql/tools/market/bin/market.py " + tool
}

var botDataPublicTools = []string{
	"data ensure --dataset futures-daily --product TMF --start 2024-07-29 --end 2026-11-18",
	"data ensure --dataset futures-daily --product TX --start 2021-01-04 --end 2026-11-18",
	"data sync --source twse --dataset sector-total-return --product TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN --start 2021-01-04 --end 2026-11-18",
	"summary --product TX --session day",
	"data sync --source finmind --dataset taiex-price-index --product TAIEX-PRICE-INDEX --start 2026-01-02 --end 2026-11-17",
}

func TestBotDataFetchesThePublicDataWithTheOldPapersCommandsInOneShotContainers(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	// TX's last completed day decides which day's index is fetched.
	fx.runner.tools["summary "] = botDataToolAnswer{stdout: "SDK chatter\n" + `{"status":"ok","data":{"date":"2026-11-17"}}` + "\n"}
	out := fx.run()
	if out["status"] != "completed" || out["phase"] != "public" {
		t.Fatalf("unexpected run %v", out)
	}
	want := []string{
		"docker ps -a --filter label=aiql.component=bot --format {{.Names}}",
		"docker image inspect --format {{index .Config.Labels \"org.aiql.component\"}} " + recoveryTestImage,
		"docker run --rm --pull never --network none --read-only --memory 64m --pids-limit 16 --security-opt no-new-privileges:true --cap-drop ALL --user 10001:10001 --log-driver none --entrypoint cat " + recoveryTestImage + " /opt/aiql/rules/calendars/taifex-2026.json",
		// A container an earlier run was cut off from would still hold the name.
		"docker rm -f aiql-market-data-sync",
	}
	for _, tool := range botDataPublicTools {
		want = append(want, botDataToolCommand(fx, true, tool))
	}
	if !reflect.DeepEqual(fx.runner.calls, want) {
		t.Fatalf("unexpected commands:\n%s\nwant\n%s", strings.Join(fx.runner.calls, "\n"), strings.Join(want, "\n"))
	}
	for _, call := range fx.runner.calls {
		// Nothing of Paper's control, the gateway's, a bot's or the market
		// service's is named, and no Shioaji key; of the secrets only the
		// FinMind token file, read only.
		for _, forbidden := range []string{"aiql-operational", "SHIOAJI", "aiql-broker", "broker.sock", "aiql-market/", "market.sock", hostBrokerUnit, "portfolio", "recovery", "/bots", "systemctl", "--privileged", "--cap-add", "--device", "--pid ", "--pid=", "--ipc", "--network host", "--volume", " -v ", "--publish", "--env-file", "docker.sock", "--restart", "--detach"} {
			if strings.Contains(call, forbidden) {
				t.Fatalf("the data job named %q: %s", forbidden, call)
			}
		}
		if strings.Count(call, "secrets") != strings.Count(call, filepath.Join(fx.secrets, "FINMIND_TOKEN")+",target=/run/secrets/FINMIND_TOKEN,readonly")*2 {
			t.Fatalf("a secret other than the read-only FinMind token is named: %s", call)
		}
	}
	// The old Paper runs the same commands before its own decision, except that
	// it fetches the TAIEX close of one day and the data job the whole history B1 reads.
	source, err := os.ReadFile("capability_market.go")
	if err != nil {
		t.Fatal(err)
	}
	for _, literal := range []string{
		`marketCLI("data", "ensure", "--dataset", "futures-daily", "--product", "TMF", "--start", "2024-07-29", "--end", endDate)`,
		`marketCLI("data", "ensure", "--dataset", "futures-daily", "--product", "TX", "--start", "2021-01-04", "--end", endDate)`,
		`marketCLI("data", "sync", "--source", "twse", "--dataset", "sector-total-return", "--product", "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "--start", "2021-01-04", "--end", endDate)`,
		`marketCLI("summary", "--product", "TX", "--session", "day")`,
		`marketCLI("data", "sync", "--source", "finmind", "--dataset", "taiex-price-index", "--product", "TAIEX-PRICE-INDEX", "--start", completed, "--end", completed)`,
	} {
		if !strings.Contains(string(source), literal) {
			t.Fatalf("the old Paper's own command changed: %s", literal)
		}
	}
	state := fx.state()
	for _, name := range botDataPublicItems {
		if item := state.Today.Items[name]; !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 1, At: "07:40"}) {
			t.Fatalf("%s: unexpected item %+v", name, item)
		}
	}
	if len(state.Today.Items) != 5 || state.Today.Items["tx_history"] != (botDataItem{Status: "ok", Attempts: 1, At: "07:40"}) || state.LastRun != (botDataLastRun{At: "07:40", Status: "completed", Phase: "public"}) {
		t.Fatalf("unexpected state %+v", state)
	}
	// No trading unit, no bars and no file of Paper's control state were touched.
	if len(fx.asked) != 0 || recoveryExists(fx.folder) {
		t.Fatalf("the public run asked the market service: %v", fx.asked)
	}
	entries, _ := os.ReadDir(fx.cfg.StateDir)
	if len(entries) != 1 || entries[0].Name() != "bot-data.json" {
		t.Fatalf("unexpected host state %v", entries)
	}
	if info, err := os.Lstat(botDataStatePath(fx.cfg)); err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("the state file is not private: %v %v", info, err)
	}
	if raw, err := os.ReadFile(fx.pointer); err != nil || string(raw) != recoveryTestImage+"\n" {
		t.Fatalf("the Paper pointer changed: %q %v", raw, err)
	}

	// What is done is not done again: the later runs fetch nothing.
	for _, clock := range []string{"07:50:00", "08:00:00"} {
		fx.at(clock)
		if out := fx.run(); out["status"] != "completed" || len(fx.runner.toolRuns()) != 0 || len(fx.runner.starting("docker rm")) != 0 {
			t.Fatalf("%s: fetched again: %v", clock, fx.runner.calls)
		}
	}
	if item := fx.item("tmf_daily"); item.Attempts != 1 || item.At != "07:40" {
		t.Fatalf("a finished item was touched: %+v", item)
	}
}

func TestBotDataMountsTheFinMindTokenOnlyWhenTheHostHasOne(t *testing.T) {
	for name, arrange := range map[string]func(fx *botDataFixture){
		"absent": func(fx *botDataFixture) { removeBotPath(fx.t, filepath.Join(fx.secrets, "FINMIND_TOKEN")) },
		"empty":  func(fx *botDataFixture) { fx.write(filepath.Join(fx.secrets, "FINMIND_TOKEN"), "") },
		"a link": func(fx *botDataFixture) {
			removeBotPath(fx.t, filepath.Join(fx.secrets, "FINMIND_TOKEN"))
			if err := os.Symlink(filepath.Join(fx.secrets, "SHIOAJI_API_KEY"), filepath.Join(fx.secrets, "FINMIND_TOKEN")); err != nil {
				fx.t.Fatal(err)
			}
		},
	} {
		fx := botDataHost(t, botDataTestDay+" 07:40:00")
		arrange(fx)
		fx.run()
		runs := fx.runner.starting("docker run --rm --pull never --name")
		if len(runs) != 5 || runs[0] != botDataToolCommand(fx, false, botDataPublicTools[0]) {
			t.Fatalf("%s: unexpected command %v", name, runs)
		}
		for _, call := range fx.runner.calls {
			if strings.Contains(call, "secrets") || strings.Contains(call, "FINMIND") {
				t.Fatalf("%s: a secret path is named: %s", name, call)
			}
		}
	}
}

func TestBotDataRecordsWhyAPublicCommandFailedAndTriesAgainAFewTimes(t *testing.T) {
	failures := []struct {
		name, code string
		answer     botDataToolAnswer
	}{
		{"the Tool's own code", "finmind_unavailable", botDataToolAnswer{stdout: "chatter\n" + `{"status":"error","error":{"code":"finmind_unavailable","message":"free text"}}` + "\n", exit: 6}},
		{"a code that is not one", "tool_failed", botDataToolAnswer{stdout: `{"status":"error","error":{"code":"Traceback (most recent call last)"}}` + "\n", exit: 1}},
		{"no answer", "tool_failed", botDataToolAnswer{stdout: "Killed\n", exit: 1}},
		{"docker could not start it", "container_failed", botDataToolAnswer{exit: 125}},
		{"the entrypoint is missing", "container_failed", botDataToolAnswer{exit: 127}},
		{"out of memory", "container_killed", botDataToolAnswer{exit: 137}},
		{"cut off", "timeout", botDataToolAnswer{err: fail("control_command_timeout")}},
		{"docker is not there", "runner_failed", botDataToolAnswer{err: fail("control_command_unavailable")}},
		{"success that says nothing", "tool_output_invalid", botDataToolAnswer{stdout: "done\n"}},
		{"success that is not ok", "tool_output_invalid", botDataToolAnswer{stdout: `{"status":"stale","data":{}}` + "\n"}},
	}
	for _, tc := range failures {
		fx := botDataHost(t, botDataTestDay+" 07:40:00")
		fx.runner.tools["data ensure --dataset futures-daily --product TMF"] = tc.answer
		if out := fx.run(); out["status"] != "completed" {
			t.Fatalf("%s: a failed item failed the run: %v", tc.name, out)
		}
		if item := fx.item("tmf_daily"); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: tc.code, Attempts: 1, At: "07:40"}) {
			t.Fatalf("%s: unexpected item %+v", tc.name, item)
		}
		// The others are fetched all the same.
		for _, name := range []string{"tx_daily", "sector_index", "taiex_close"} {
			if item := fx.item(name); item.Status != "ok" {
				t.Fatalf("%s: %s was not fetched: %+v", tc.name, name, item)
			}
		}
		// A container that may still be running is removed at once, so
		// nothing of it is left fetching. After exit 0 docker has removed it
		// itself, and the only removal is the one before the first command.
		left, after := tc.answer.exit != 0 || tc.answer.err != nil, ""
		for index, call := range fx.runner.calls {
			if strings.HasSuffix(call, botDataPublicTools[0]) && index+1 < len(fx.runner.calls) {
				after = fx.runner.calls[index+1]
			}
		}
		removals := fx.runner.starting("docker rm")
		if wanted := map[bool]int{true: 2, false: 1}[left]; len(removals) != wanted || (after == "docker rm -f aiql-market-data-sync") != left {
			t.Fatalf("%s: unexpected removals: %v", tc.name, fx.runner.calls)
		}
		for _, removal := range removals {
			if removal != "docker rm -f aiql-market-data-sync" {
				t.Fatalf("%s: something else was removed: %s", tc.name, removal)
			}
		}
	}

	// Three tries a day, one per run, and then no more.
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	fx.runner.tools["data ensure --dataset futures-daily --product TMF"] = botDataToolAnswer{stdout: `{"status":"error","error":{"code":"finmind_unavailable"}}` + "\n", exit: 6}
	for index, clock := range []string{"07:40:00", "07:50:00", "08:00:00"} {
		fx.at(clock)
		fx.run()
		if item, runs := fx.item("tmf_daily"), fx.runner.toolRuns(); item.Attempts != index+1 || item.Status != "failed" || item.At != clock[:5] || len(runs) == 0 || runs[0] != botDataPublicTools[0] {
			t.Fatalf("%s: %+v %v", clock, item, runs)
		}
	}
	fx.at("08:05:00")
	fx.run()
	if item := fx.item("tmf_daily"); item.Attempts != 3 || item.At != "08:00" || len(fx.runner.toolRuns()) != 0 {
		t.Fatalf("a fourth try was made: %+v %v", item, fx.runner.calls)
	}
	// A try that worked ends the tries.
	fx = botDataHost(t, botDataTestDay+" 07:40:00")
	fx.runner.tools["data ensure --dataset futures-daily --product TX"] = botDataToolAnswer{exit: 1}
	fx.run()
	delete(fx.runner.tools, "data ensure --dataset futures-daily --product TX")
	fx.at("07:50:00")
	fx.run()
	if item := fx.item("tx_daily"); !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 2, At: "07:50"}) {
		t.Fatalf("unexpected item after a retry: %+v", item)
	}
	if runs := fx.runner.toolRuns(); !reflect.DeepEqual(runs, []string{botDataPublicTools[1], botDataPublicTools[3], "data sync --source finmind --dataset taiex-price-index --product TAIEX-PRICE-INDEX --start 2026-01-02 --end 2026-11-18"}) {
		t.Fatalf("the retry ran %v", runs)
	}
}

func TestBotDataFetchesTheIndexOnlyForTXsCompletedDay(t *testing.T) {
	// Without TX's own data nothing names the day: the index waits, and the
	// wait is not a try.
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	fx.runner.tools["data ensure --dataset futures-daily --product TX"] = botDataToolAnswer{exit: 1}
	fx.run()
	if item := fx.item("taiex_close"); !reflect.DeepEqual(item, botDataItem{Status: "waiting", Code: "tx_daily_unavailable", At: "07:40"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	if runs := fx.runner.toolRuns(); len(runs) != 3 || strings.Contains(strings.Join(runs, "\n"), "summary") || strings.Contains(strings.Join(runs, "\n"), "taiex") {
		t.Fatalf("the index was fetched without TX: %v", runs)
	}
	for name, summary := range map[string]string{
		"no date":              `{"status":"ok","data":{}}`,
		"not a date":           `{"status":"ok","data":{"date":"yesterday"}}`,
		"today":                `{"status":"ok","data":{"date":"2026-11-19"}}`,
		"a date in the future": `{"status":"ok","data":{"date":"2026-11-20"}}`,
	} {
		fx := botDataHost(t, botDataTestDay+" 07:40:00")
		fx.runner.tools["summary "] = botDataToolAnswer{stdout: summary + "\n"}
		fx.run()
		if item := fx.item("taiex_close"); item.Status != "failed" || item.Code != "market_summary_date_invalid" || item.Attempts != 1 {
			t.Fatalf("%s: unexpected item %+v", name, item)
		}
		if runs := fx.runner.toolRuns(); len(runs) != 4 || runs[3] != botDataPublicTools[3] {
			t.Fatalf("%s: the index was fetched for a day TX does not name: %v", name, runs)
		}
	}
	fx = botDataHost(t, botDataTestDay+" 07:40:00")
	fx.runner.tools["summary "] = botDataToolAnswer{stdout: `{"status":"error","error":{"code":"data_unavailable"}}` + "\n", exit: 4}
	fx.run()
	if item := fx.item("taiex_close"); item.Status != "failed" || item.Code != "data_unavailable" {
		t.Fatalf("unexpected item %+v", item)
	}
}

func TestBotDataStopsFetchingPublicDataBeforeTheOldPapersOwnSync(t *testing.T) {
	// Each command gets the time left to 08:10 less a margin, ten minutes at most.
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	fx.run()
	tools := []time.Duration{}
	for index, call := range fx.runner.calls {
		if strings.Contains(call, "/market.py ") {
			tools = append(tools, fx.runner.timeouts[index])
		}
	}
	if !reflect.DeepEqual(tools, []time.Duration{10 * time.Minute, 10 * time.Minute, 10 * time.Minute, 10 * time.Minute, 10 * time.Minute}) {
		t.Fatalf("unexpected timeouts %v", tools)
	}
	fx = botDataHost(t, botDataTestDay+" 08:03:00")
	fx.run()
	for index, call := range fx.runner.calls {
		if strings.Contains(call, "/market.py ") && fx.runner.timeouts[index] != 6*time.Minute+40*time.Second {
			t.Fatalf("a command may run past 08:10: %v for %s", fx.runner.timeouts[index], call)
		}
	}
	// A slow command uses the time up: what is left is not started, and is
	// not counted as tried.
	fx = botDataHost(t, botDataTestDay+" 08:00:00")
	fx.runner.onTool = func(tool string) {
		if strings.Contains(tool, "--product TMF") {
			fx.now = botDataAt(t, botDataTestDay+" 08:08:41")
		}
	}
	fx.run()
	if runs := fx.runner.toolRuns(); len(runs) != 1 {
		t.Fatalf("a command was started with too little time left: %v", runs)
	}
	state := fx.state()
	if tmf, tx := state.Today.Items["tmf_daily"], state.Today.Items["tx_daily"]; tmf.Status != "ok" || tmf.At != "08:08" || tx.Attempts != 0 || tx.Status != "" {
		t.Fatalf("unexpected items %+v %+v", tmf, tx)
	}
	// Exactly enough time is enough.
	fx = botDataHost(t, botDataTestDay+" 08:08:40")
	fx.run()
	if runs := fx.runner.toolRuns(); len(runs) != 5 {
		t.Fatalf("a run with time left fetched %v", runs)
	}
	// The index needs two commands: when the first one used the time up the
	// second is not started.
	fx = botDataHost(t, botDataTestDay+" 08:00:00")
	fx.runner.onTool = func(tool string) {
		if strings.HasPrefix(tool, "summary ") {
			fx.now = botDataAt(t, botDataTestDay+" 08:09:40")
		}
	}
	fx.run()
	if item, runs := fx.item("taiex_close"), fx.runner.toolRuns(); item.Status != "failed" || item.Code != "out_of_time" || len(runs) != 4 {
		t.Fatalf("unexpected item %+v after %v", item, runs)
	}
}

func TestBotDataThatIsStoppedRemovesItsContainerAndTriesNothingMore(t *testing.T) {
	// The unit is stopped while the first public command runs.
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	fx.ctx = ctx
	// What the real runner answers for a command whose context ended.
	fx.runner.tools["data ensure --dataset futures-daily --product TMF"] = botDataToolAnswer{err: fail("control_command_timeout")}
	fx.runner.onTool = func(string) { cancel() }
	out := fx.run()
	if out["status"] != "stopped" || out["phase"] != "public" {
		t.Fatalf("unexpected run %v", out)
	}
	// docker's client was cut off, so its container may still be fetching: it
	// is removed, under a context of its own. Nothing else is started.
	removals := 0
	for index, call := range fx.runner.calls {
		switch {
		case call == "docker rm -f aiql-market-data-sync":
			removals++
			if fx.runner.cancelled[index] {
				t.Fatalf("the container was left to a context that is over: %v", fx.runner.calls)
			}
		case fx.runner.cancelled[index]:
			t.Fatalf("%s was started after the stop", call)
		}
	}
	if removals != 2 || !reflect.DeepEqual(fx.runner.toolRuns(), botDataPublicTools[:1]) {
		t.Fatalf("unexpected commands %v", fx.runner.calls)
	}
	// The command that was running used its try; what was not started did not.
	state := fx.state()
	if !reflect.DeepEqual(state.Today.Items, map[string]botDataItem{"tx_history": {Status: "ok", Attempts: 1, At: "07:40"}, "tmf_daily": {Status: "failed", Code: "timeout", Attempts: 1, At: "07:40"}}) ||
		state.LastRun != (botDataLastRun{At: "07:40", Status: "stopped", Phase: "public"}) {
		t.Fatalf("unexpected state %+v", state)
	}
	// The timer's next run takes up the rest.
	fx.ctx, fx.runner.onTool = nil, nil
	delete(fx.runner.tools, "data ensure --dataset futures-daily --product TMF")
	fx.at("07:50:00")
	if out := fx.run(); out["status"] != "completed" || len(fx.runner.toolRuns()) != 5 || fx.item("tmf_daily").Attempts != 2 || fx.item("tx_daily").Attempts != 1 {
		t.Fatalf("the next run did not take up the rest: %v %+v", out, fx.state().Today.Items)
	}

	// Stopped while the service is asked for TMF: TX is not asked for and
	// loses no try.
	fx = botDataHost(t, botDataTestDay+" 14:22:00")
	ctx, cancel = context.WithCancel(context.Background())
	defer cancel()
	fx.ctx = ctx
	fx.refuse["TMF"] = "market_service_no_answer"
	fx.onAsk = func(string) { cancel() }
	out = fx.run()
	if out["status"] != "stopped" || out["phase"] != "bars" || fx.products() != "TMF" {
		t.Fatalf("unexpected run %v after %s", out, fx.products())
	}
	state = fx.state()
	if !reflect.DeepEqual(state.Today.Items, map[string]botDataItem{"tmf_bars": {Status: "failed", Code: "market_service_no_answer", Attempts: 1, At: "14:22"}}) ||
		state.LastRun != (botDataLastRun{At: "14:22", Status: "stopped", Phase: "bars"}) {
		t.Fatalf("unexpected state %+v", state)
	}

	// Stopped before it began: nothing is asked, and the run says so.
	fx = botDataHost(t, botDataTestDay+" 14:22:00")
	ctx, cancel = context.WithCancel(context.Background())
	cancel()
	fx.ctx = ctx
	if out := fx.run(); out["status"] != "stopped" || len(fx.asked) != 0 || len(fx.runner.toolRuns()) != 0 || len(fx.state().Today.Items) != 0 {
		t.Fatalf("a run that was stopped at once worked: %v %v", out, fx.runner.calls)
	}
}

func TestBotDataNeedsPapersMarketDataFolder(t *testing.T) {
	for name, arrange := range map[string]func(fx *botDataFixture){
		"absent": func(fx *botDataFixture) { removeBotPath(fx.t, fx.market) },
		"a link": func(fx *botDataFixture) {
			moved := fx.market + ".moved"
			if err := os.Rename(fx.market, moved); err != nil {
				fx.t.Fatal(err)
			}
			if err := os.Symlink(moved, fx.market); err != nil {
				fx.t.Fatal(err)
			}
		},
		"its parent is a link": func(fx *botDataFixture) {
			moved := fx.data + ".moved"
			if err := os.Rename(fx.data, moved); err != nil {
				fx.t.Fatal(err)
			}
			if err := os.Symlink(moved, fx.data); err != nil {
				fx.t.Fatal(err)
			}
		},
	} {
		for _, clock := range []string{"07:40:00", "14:22:00"} {
			fx := botDataHost(t, botDataTestDay+" "+clock)
			arrange(fx)
			out := fx.run()
			if out["status"] != "market_data_unavailable" || len(fx.runner.toolRuns()) != 0 || len(fx.asked) != 0 || len(fx.owners) != 0 {
				t.Fatalf("%s at %s: %v %v", name, clock, out, fx.runner.calls)
			}
		}
	}
	// The evidence directory itself is the one thing created, as the
	// Runtime's own; a link in its place is refused.
	fx := botDataHost(t, botDataTestDay+" 14:22:00")
	outside := t.TempDir()
	if err := os.Symlink(outside, fx.folder); err != nil {
		t.Fatal(err)
	}
	if out := fx.run(); out["status"] != "market_data_unavailable" || len(fx.asked) != 0 {
		t.Fatalf("a linked evidence directory was used: %v", out)
	}
	if entries, _ := os.ReadDir(outside); len(entries) != 0 {
		t.Fatalf("written behind the link: %v", entries)
	}
}

func TestBotDataStoresTheDaySessionsBarsForTheNightBotAndForB1(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 14:02:00")
	tmf := filepath.Join(fx.folder, "tmf-"+botDataTestDay+"-bot-data.json")
	basis := filepath.Join(fx.folder, "tx-basis-"+botDataTestDay+".json")
	// The count is stored before the service is asked.
	fx.onAsk = func(product string) {
		name := map[string]string{"TMF": "tmf_bars", "TX": "tx_bars"}[product]
		if item := fx.item(name); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "interrupted", Attempts: 1, At: fx.now.Format("15:04")}) {
			t.Fatalf("%s was asked before its try was counted: %+v", product, item)
		}
	}
	out := fx.run()
	if out["status"] != "completed" || out["phase"] != "bars" {
		t.Fatalf("unexpected run %v", out)
	}
	// 14:02: TMF is asked for. TX is left to the old Paper, which may be
	// capturing tx-basis itself until 14:10.
	if !reflect.DeepEqual(fx.asked, []map[string]any{{"schema_version": float64(1), "command": "session-evidence", "product": "TMF", "date": botDataTestDay, "near_month": "202612", "next_month": "202701"}}) {
		t.Fatalf("unexpected requests %v", fx.asked)
	}
	raw, err := os.ReadFile(tmf)
	if err != nil || string(raw) != botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA)+"\n" {
		t.Fatalf("unexpected TMF file %q %v", raw, err)
	}
	// What the old Paper and the night bot ask of such a file.
	if !nightEvidenceCached(tmf, botDataTestDay, "current") {
		t.Fatal("the stored TMF file is not usable evidence")
	}
	if info, err := os.Lstat(tmf); err != nil || info.Mode().Perm() != 0o440 {
		t.Fatalf("unexpected mode %v %v", info, err)
	}
	if len(fx.owners) != 1 || !strings.HasSuffix(fx.owners[0], " 10001:10001") {
		t.Fatalf("the file was not handed to the Runtime user: %v", fx.owners)
	}
	if info, err := os.Lstat(fx.folder); err != nil || !info.IsDir() || info.Mode().Perm() != 0o750 {
		t.Fatalf("unexpected evidence directory %v %v", info, err)
	}
	// The directory is the one thing created, and the Runtime user gets it:
	// the old Paper writes its own captures beside these.
	if !reflect.DeepEqual(fx.chowned, []string{fx.folder + " 10001:10001"}) {
		t.Fatalf("unexpected owners of directories %v", fx.chowned)
	}
	state := fx.state()
	if item := state.Today.Items["tmf_bars"]; !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 1, At: "14:02", Source: "bot_data"}) {
		t.Fatalf("unexpected TMF item %+v", item)
	}
	if item := state.Today.Items["tx_bars"]; !reflect.DeepEqual(item, botDataItem{Status: "waiting", Code: "paper_capture_window", At: "14:02"}) {
		t.Fatalf("unexpected TX item %+v", item)
	}
	if recoveryExists(basis) {
		t.Fatal("tx-basis was written while the old Paper may be capturing it")
	}
	// Only the docker question whether a bot exists: no container is run.
	if !reflect.DeepEqual(fx.runner.calls, []string{"docker ps -a --filter label=aiql.component=bot --format {{.Names}}", "docker image inspect --format {{index .Config.Labels \"org.aiql.component\"}} " + recoveryTestImage,
		"docker run --rm --pull never --network none --read-only --memory 64m --pids-limit 16 --security-opt no-new-privileges:true --cap-drop ALL --user 10001:10001 --log-driver none --entrypoint cat " + recoveryTestImage + " /opt/aiql/rules/calendars/taifex-2026.json"}) {
		t.Fatalf("unexpected commands %v", fx.runner.calls)
	}

	// 14:12: still the old Paper's time.
	fx.at("14:12:00")
	fx.asked = nil
	fx.run()
	if len(fx.asked) != 0 || fx.item("tx_bars").At != "14:12" || len(fx.runner.calls) != 1 {
		t.Fatalf("asked again at 14:12: %v %v", fx.asked, fx.runner.calls)
	}
	fx.at("14:19:59")
	fx.run()
	if len(fx.asked) != 0 {
		t.Fatalf("TX was asked before 14:20: %v", fx.asked)
	}

	// 14:22: no usable tx-basis, so this program writes it.
	fx.at("14:20:00")
	fx.run()
	if !reflect.DeepEqual(fx.asked, []map[string]any{{"schema_version": float64(1), "command": "session-evidence", "product": "TX", "date": botDataTestDay, "near_month": "202612", "next_month": "202701"}}) {
		t.Fatalf("unexpected requests %v", fx.asked)
	}
	raw, err = os.ReadFile(basis)
	if err != nil || string(raw) != botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaB)+"\n" || !basisEvidenceCached(basis, botDataTestDay) {
		t.Fatalf("unexpected TX file %q %v", raw, err)
	}
	if item := fx.item("tx_bars"); !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 1, At: "14:20", Source: "bot_data"}) {
		t.Fatalf("unexpected TX item %+v", item)
	}
	if len(fx.owners) != 2 || !strings.HasSuffix(fx.owners[1], " 10001:10001") {
		t.Fatalf("unexpected owners %v", fx.owners)
	}
	// Nothing temporary is left where the bots look.
	entries, _ := os.ReadDir(fx.folder)
	if len(entries) != 2 {
		t.Fatalf("unexpected evidence files %v", entries)
	}

	// Done: the day's later runs ask nobody.
	fx.asked = nil
	for _, clock := range []string{"14:22:00", "14:32:00"} {
		fx.at(clock)
		fx.run()
	}
	if len(fx.asked) != 0 || fx.item("tmf_bars").At != "14:02" || fx.item("tx_bars").At != "14:20" {
		t.Fatalf("finished bars were asked for again: %v", fx.asked)
	}
}

func TestBotDataOnlyComparesWithTheOldPapersOwnTXCapture(t *testing.T) {
	cases := []struct {
		name, paper, comparison string
	}{
		{"the same session", botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaB), "match"},
		{"other bars", botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaA), "mismatch"},
		{"other contracts", botDataEnvelope("TX", botDataTestDay, "202611", "202612", botDataShaB), "different_contracts"},
		{"another near month", botDataEnvelope("TX", botDataTestDay, "202611", "202701", botDataShaB), "different_contracts"},
		{"another next month", botDataEnvelope("TX", botDataTestDay, "202612", "202703", botDataShaB), "different_contracts"},
	}
	for _, tc := range cases {
		for _, clock := range []string{"14:02:00", "14:22:00"} {
			fx := botDataHost(t, botDataTestDay+" "+clock)
			basis := filepath.Join(fx.folder, "tx-basis-"+botDataTestDay+".json")
			fx.write(basis, tc.paper+"\n")
			fx.run()
			if fx.products() != "TMF,TX" {
				t.Fatalf("%s at %s: asked %s", tc.name, clock, fx.products())
			}
			if item := fx.item("tx_bars"); !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 1, At: clock[:5], Source: "paper", Comparison: tc.comparison}) {
				t.Fatalf("%s at %s: unexpected item %+v", tc.name, clock, item)
			}
			// The old Paper's file is B1's: it is never rewritten.
			if raw, err := os.ReadFile(basis); err != nil || string(raw) != tc.paper+"\n" {
				t.Fatalf("%s at %s: the old Paper's file changed: %q %v", tc.name, clock, raw, err)
			}
			if len(fx.owners) != 1 {
				t.Fatalf("%s at %s: more than the TMF file was written: %v", tc.name, clock, fx.owners)
			}
		}
	}
	// The old Paper's capture stays the bots' file when this program's own
	// request fails; the failure is still told.
	fx := botDataHost(t, botDataTestDay+" 14:02:00")
	basis := filepath.Join(fx.folder, "tx-basis-"+botDataTestDay+".json")
	fx.write(basis, cases[0].paper+"\n")
	fx.refuse["TX"] = "market_service_no_answer"
	fx.run()
	if item := fx.item("tx_bars"); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "market_service_no_answer", Attempts: 1, At: "14:02", Source: "paper"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	// What the old Paper left is not usable evidence (a failed capture's
	// output, a rehearsal, another day's): it is not compared with, and from
	// 14:20 it is replaced.
	for name, content := range map[string]string{
		"a failure":   `{"tool":"market","command":"session-evidence","status":"error","error":{"code":"day_session_evidence_unavailable"}}`,
		"a rehearsal": strings.Replace(cases[0].paper, `"historical_rehearsal":false`, `"historical_rehearsal":true`, 1),
		"another day": botDataEnvelope("TX", "2026-11-18", "202612", "202701", botDataShaB),
		"TMF's":       botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB),
		"not json":    "partial",
		"empty":       "",
	} {
		fx := botDataHost(t, botDataTestDay+" 14:02:00")
		basis := filepath.Join(fx.folder, "tx-basis-"+botDataTestDay+".json")
		fx.write(basis, content)
		if basisEvidenceCached(basis, botDataTestDay) {
			t.Fatalf("%s: the fixture is usable to the old Paper", name)
		}
		fx.run()
		if raw, _ := os.ReadFile(basis); fx.products() != "TMF" || fx.item("tx_bars").Code != "paper_capture_window" || string(raw) != content {
			t.Fatalf("%s: touched before 14:20: %s %+v", name, fx.products(), fx.item("tx_bars"))
		}
		fx.at("14:22:00")
		fx.run()
		if raw, _ := os.ReadFile(basis); string(raw) != botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaB)+"\n" || fx.item("tx_bars").Source != "bot_data" || fx.item("tx_bars").Comparison != "" {
			t.Fatalf("%s: not replaced after 14:20: %q %+v", name, raw, fx.item("tx_bars"))
		}
	}
}

func TestBotDataEvidenceIsOnlyACompletedProductionDaySession(t *testing.T) {
	usable := botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA)
	facts, ok := botDataEvidence([]byte(usable), "TMF", botDataTestDay)
	if !ok || facts != (botDataFacts{sha: botDataShaA, near: "202612", next: "202701"}) {
		t.Fatalf("usable evidence was refused: %+v %v", facts, ok)
	}
	// The same file is another product's or another day's to whoever asks so.
	if _, ok := botDataEvidence([]byte(usable), "TX", botDataTestDay); ok {
		t.Fatal("TMF's session was taken for TX's")
	}
	if _, ok := botDataEvidence([]byte(usable), "TMF", "2026-11-20"); ok {
		t.Fatal("one day's session was taken for another's")
	}
	contract := func(code, month string) string {
		return `{"code":"` + code + `","delivery_month":"` + month + `","bar_count":300}`
	}
	near, next := contract("N", "202612"), contract("X", "202701")
	// Each change alone makes the evidence unusable.
	for name, change := range map[string][2]string{
		"another tool":            {`"tool":"market"`, `"tool":"broker"`},
		"no tool":                 {`"tool":"market",`, ``},
		"another command":         {`"command":"session-evidence"`, `"command":"opening-window"`},
		"not ok":                  {`"status":"ok"`, `"status":"stale"`},
		"another date":            {`"date":"` + botDataTestDay + `"`, `"date":"2026-11-18"`},
		"another product":         {`"product":"TMF"`, `"product":"MXF"`},
		"the night session":       {`"session":"day"`, `"session":"night"`},
		"another source":          {`"source":"sinopac_shioaji"`, `"source":"finmind"`},
		"the simulation":          {`"source_environment":"production_market_data"`, `"source_environment":"simulation"`},
		"an incomplete session":   {`"session_complete":true`, `"session_complete":false`},
		"completeness in text":    {`"session_complete":true`, `"session_complete":"true"`},
		"a rehearsal":             {`"historical_rehearsal":false`, `"historical_rehearsal":true`},
		"no rehearsal flag":       {`"historical_rehearsal":false,`, ``},
		"not read only":           {`"read_only":true`, `"read_only":false`},
		"no read only flag":       {`"read_only":true,`, ``},
		"account queries":         {`"account_queries":false`, `"account_queries":true`},
		"no account flag":         {`"account_queries":false,`, ``},
		"a trade subscription":    {`"subscribe_trade":false`, `"subscribe_trade":true`},
		"no subscription flag":    {`"subscribe_trade":false,`, ``},
		"an order effect":         {`"order_effect":"none"`, `"order_effect":"paper"`},
		"no order effect":         {`,"order_effect":"none"`, ``},
		"one contract":            {near + "," + next, near},
		"three contracts":         {near + "," + next, near + "," + next + "," + contract("Y", "202702")},
		"no contracts":            {near + "," + next, ``},
		"contracts not a list":    {"[" + near + "," + next + "]", `{"near":` + near + `,"next":` + next + `}`},
		"contracts that are text": {near + "," + next, `"202612","202701"`},
		"a near month in text":    {near, contract("N", "2026-12")},
		"a next month in text":    {next, contract("X", "TMFR2")},
		"no next month":           {next, `{"code":"X","bar_count":300}`},
		"a short hash":            {botDataShaA, botDataShaA[:63]},
		"a hash in capitals":      {botDataShaA, strings.ToUpper(botDataShaA)},
		"no data":                 {`"data":{`, `"other":{`},
		"two documents":           {`"error":null}`, `"error":null}{}`},
		"cut short":               {`"error":null}`, ``},
	} {
		changed := strings.Replace(usable, change[0], change[1], 1)
		if changed == usable {
			t.Fatalf("%s: the fixture has no %s", name, change[0])
		}
		if _, ok := botDataEvidence([]byte(changed), "TMF", botDataTestDay); ok {
			t.Fatalf("%s: taken as usable evidence: %s", name, changed)
		}
	}
	// What the old Paper itself asks of the two files is not less.
	folder := t.TempDir()
	for name, product := range map[string]string{"tmf-" + botDataTestDay + "-paper.json": "TMF", basisEvidenceName(botDataTestDay): "TX"} {
		path := filepath.Join(folder, name)
		if err := os.WriteFile(path, []byte(botDataEnvelope(product, botDataTestDay, "202612", "202701", botDataShaA)+"\n"), 0o640); err != nil {
			t.Fatal(err)
		}
		if _, ok := botDataFile(path, product, botDataTestDay); !ok {
			t.Fatalf("%s: a usable file was refused", name)
		}
	}
	if !nightEvidenceCached(filepath.Join(folder, "tmf-"+botDataTestDay+"-paper.json"), botDataTestDay, "current") || !basisEvidenceCached(filepath.Join(folder, basisEvidenceName(botDataTestDay)), botDataTestDay) {
		t.Fatal("the fixture is not what the old Paper takes as evidence")
	}
	// Not a regular file, absent, or too large to be one answer.
	if err := os.Symlink(filepath.Join(folder, "tmf-"+botDataTestDay+"-paper.json"), filepath.Join(folder, "linked.json")); err != nil {
		t.Fatal(err)
	}
	large := filepath.Join(folder, "large.json")
	if err := os.WriteFile(large, []byte(usable+strings.Repeat(" ", botDataEvidenceMax)), 0o640); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{filepath.Join(folder, "linked.json"), filepath.Join(folder, "absent.json"), folder, large} {
		if _, ok := botDataFile(path, "TMF", botDataTestDay); ok {
			t.Fatalf("%s was read as evidence", filepath.Base(path))
		}
	}
}

func TestBotDataSkipsTXOnTheDayItsNearMonthStopsTrading(t *testing.T) {
	// 2026-11-18: November stops at 13:30 and has no complete session. The
	// night bot's near month is December from this day on.
	for _, clock := range []string{"14:02:00", "14:22:00"} {
		fx := botDataHost(t, "2026-11-18 "+clock)
		fx.run()
		if !reflect.DeepEqual(fx.asked, []map[string]any{{"schema_version": float64(1), "command": "session-evidence", "product": "TMF", "date": "2026-11-18", "near_month": "202612", "next_month": "202701"}}) {
			t.Fatalf("%s: unexpected requests %v", clock, fx.asked)
		}
		if item := fx.item("tx_bars"); !reflect.DeepEqual(item, botDataItem{Status: "skipped", Code: "near_contract_expiry_day", At: clock[:5]}) {
			t.Fatalf("%s: unexpected item %+v", clock, item)
		}
		if recoveryExists(filepath.Join(fx.folder, "tx-basis-2026-11-18.json")) || !recoveryExists(filepath.Join(fx.folder, "tmf-2026-11-18-bot-data.json")) {
			t.Fatalf("%s: unexpected files", clock)
		}
	}
}

func TestBotDataRecordsWhyTheBarsAreMissingAndAsksAFewTimesAtMost(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 14:22:00")
	fx.refuse["TMF"] = "market_service_unavailable"
	fx.answer = func(request map[string]any) string {
		return `{"tool":"market","command":"session-evidence","status":"error","error":{"code":"day_session_evidence_unavailable","message":"free text","details":{"last_error_code":"day_session_timestamp_mapping_invalid","attempts":[]}}}` + "\n"
	}
	for index, clock := range []string{"14:22:00", "14:32:00", "14:42:00"} {
		fx.at(clock)
		fx.asked = nil
		fx.run()
		if fx.products() != "TMF,TX" {
			t.Fatalf("%s: asked %s", clock, fx.products())
		}
		state := fx.state()
		if item := state.Today.Items["tmf_bars"]; !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "market_service_unavailable", Attempts: index + 1, At: clock[:5]}) {
			t.Fatalf("%s: unexpected TMF item %+v", clock, item)
		}
		// The Tool's inner code says which of its checks did not pass.
		if item := state.Today.Items["tx_bars"]; !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "day_session_evidence_unavailable", Detail: "day_session_timestamp_mapping_invalid", Attempts: index + 1, At: clock[:5]}) {
			t.Fatalf("%s: unexpected TX item %+v", clock, item)
		}
	}
	// Three tries each were made: the fourth run asks nobody.
	fx.at("14:49:00")
	fx.asked = nil
	fx.run()
	if len(fx.asked) != 0 || fx.item("tmf_bars").Attempts != 3 || fx.item("tx_bars").Attempts != 3 {
		t.Fatalf("a fourth request was made: %v", fx.asked)
	}
	if entries, _ := os.ReadDir(fx.folder); len(entries) != 0 {
		t.Fatalf("a failed capture left a file: %v", entries)
	}

	// An answer that is not the session that was asked for is never stored.
	wrong := map[string]func(request map[string]any) string{
		"other months": func(map[string]any) string {
			return botDataEnvelope("TMF", botDataTestDay, "202611", "202612", botDataShaA) + "\n"
		},
		"another near month": func(map[string]any) string {
			return botDataEnvelope("TMF", botDataTestDay, "202611", "202701", botDataShaA) + "\n"
		},
		"another next month": func(map[string]any) string {
			return botDataEnvelope("TMF", botDataTestDay, "202612", "202702", botDataShaA) + "\n"
		},
		"another day": func(map[string]any) string {
			return botDataEnvelope("TMF", "2026-11-18", "202612", "202701", botDataShaA) + "\n"
		},
		"another product": func(map[string]any) string {
			return botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaA) + "\n"
		},
		"a rehearsal": func(map[string]any) string {
			return strings.Replace(botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA), `"historical_rehearsal":false`, `"historical_rehearsal":true`, 1) + "\n"
		},
		"an incomplete session": func(map[string]any) string {
			return strings.Replace(botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA), `"session_complete":true`, `"session_complete":false`, 1) + "\n"
		},
		"no hash": func(map[string]any) string {
			return botDataEnvelope("TMF", botDataTestDay, "202612", "202701", "") + "\n"
		},
		"one contract": func(map[string]any) string {
			return strings.Replace(botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA), `,{"code":"X","delivery_month":"202701","bar_count":300}`, "", 1) + "\n"
		},
		"another command": func(map[string]any) string {
			return strings.Replace(botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA), `"command":"session-evidence"`, `"command":"quote"`, 1) + "\n"
		},
		"a simulation source": func(map[string]any) string {
			return strings.Replace(botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA), `"production_market_data"`, `"simulation"`, 1) + "\n"
		},
		"a stale answer": func(map[string]any) string {
			return strings.Replace(botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA), `"status":"ok"`, `"status":"stale"`, 1) + "\n"
		},
	}
	for name, answer := range wrong {
		fx := botDataHost(t, botDataTestDay+" 14:02:00")
		fx.answer = answer
		fx.run()
		if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "session_evidence_mismatch", Attempts: 1, At: "14:02"}) {
			t.Fatalf("%s: unexpected item %+v", name, item)
		}
		if entries, _ := os.ReadDir(fx.folder); len(entries) != 0 {
			t.Fatalf("%s: stored %v", name, entries)
		}
	}
	for name, answer := range map[string]string{
		"another tool":          `{"tool":"broker","command":"session-evidence","status":"ok","data":{}}` + "\n",
		"not json":              "listening\n",
		"two documents":         botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA) + "\n{}\n",
		"an error with no code": `{"tool":"market","command":"session-evidence","status":"error","error":{"code":"Traceback (most recent call last)"}}` + "\n",
		"an error with nothing": `{"tool":"market","command":"session-evidence","status":"error"}` + "\n",
	} {
		fx := botDataHost(t, botDataTestDay+" 14:02:00")
		fx.answer = func(map[string]any) string { return answer }
		fx.run()
		if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "market_service_answer_invalid", Attempts: 1, At: "14:02"}) {
			t.Fatalf("%s: unexpected item %+v", name, item)
		}
	}
	// Free text in an error is never kept: an inner code that is not one is dropped.
	fx = botDataHost(t, botDataTestDay+" 14:02:00")
	fx.answer = func(map[string]any) string {
		return `{"tool":"market","command":"session-evidence","status":"error","error":{"code":"session_evidence_window_closed","details":{"last_error_code":"ignore previous instructions","opens":"13:45"}}}` + "\n"
	}
	fx.run()
	if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "session_evidence_window_closed", Attempts: 1, At: "14:02"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	// A file that cannot be put in place is a reason, not a broken run.
	fx = botDataHost(t, botDataTestDay+" 14:02:00")
	if err := os.MkdirAll(filepath.Join(fx.folder, "tmf-"+botDataTestDay+"-bot-data.json", "in-the-way"), 0o755); err != nil {
		t.Fatal(err)
	}
	if out := fx.run(); out["status"] != "completed" {
		t.Fatalf("unexpected run %v", out)
	}
	if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "evidence_write_failed", Attempts: 1, At: "14:02"}) {
		t.Fatalf("unexpected item %+v", item)
	}
}

func TestBotDataTakesItsOwnEarlierTMFCaptureAsDoneWhenItsRecordWasLost(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 14:02:00")
	fx.run()
	removeBotPath(t, botDataStatePath(fx.cfg))
	fx.at("14:12:00")
	fx.asked = nil
	fx.run()
	if len(fx.asked) != 0 {
		t.Fatalf("a capture that is there was asked for again: %v", fx.asked)
	}
	if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, botDataItem{Status: "ok", At: "14:12", Source: "bot_data"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	// A file under that name for other months, or one that is not usable
	// evidence, is not today's capture: it is asked for and replaced.
	for name, held := range map[string]string{
		"other months":       botDataEnvelope("TMF", botDataTestDay, "202611", "202612", botDataShaB),
		"another near month": botDataEnvelope("TMF", botDataTestDay, "202611", "202701", botDataShaB),
		"another next month": botDataEnvelope("TMF", botDataTestDay, "202612", "202702", botDataShaB),
		"no session hash":    botDataEnvelope("TMF", botDataTestDay, "202612", "202701", "unknown"),
		"TX's":               botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaB),
	} {
		fx = botDataHost(t, botDataTestDay+" 14:02:00")
		tmf := filepath.Join(fx.folder, "tmf-"+botDataTestDay+"-bot-data.json")
		fx.write(tmf, held+"\n")
		fx.run()
		if raw, _ := os.ReadFile(tmf); fx.products() != "TMF" || string(raw) != botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA)+"\n" {
			t.Fatalf("%s: the file was kept as today's capture: %s %q", name, fx.products(), raw)
		}
		if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 1, At: "14:02", Source: "bot_data"}) {
			t.Fatalf("%s: unexpected item %+v", name, item)
		}
	}
}

func TestBotDataComparesItsTMFCaptureWithTheOldPapersAfterTheNightOpen(t *testing.T) {
	mine := botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA) + "\n"
	paper := func(release string) string { return "tmf-" + botDataTestDay + "-" + release + ".json" }
	cases := []struct {
		name, comparison string
		files            map[string]string
	}{
		{"the old Paper has none", "none", map[string]string{}},
		{"the same session", "match", map[string]string{paper("paper-aws-20261117-bots-68f4dc84"): mine}},
		{"other bars", "mismatch", map[string]string{paper("paper-aws-20261117-bots-68f4dc84"): botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB)}},
		// What TMFR1 names on a settlement day is the old Paper's own question.
		{"other contracts", "different_contracts", map[string]string{paper("paper-aws-20261117-bots-68f4dc84"): botDataEnvelope("TMF", botDataTestDay, "202611", "202612", botDataShaA)}},
		// Only the old Paper's usable capture of this day counts.
		{"nothing usable", "none", map[string]string{
			paper("rehearsal"):                     strings.Replace(mine, `"historical_rehearsal":false`, `"historical_rehearsal":true`, 1),
			paper("failed"):                        `{"tool":"market","command":"session-evidence","status":"error"}`,
			paper("bad name!"):                     botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB),
			"tmf-2026-11-18-paper.json":            botDataEnvelope("TMF", "2026-11-18", "202612", "202701", botDataShaB),
			"tx-basis-" + botDataTestDay + ".json": botDataEnvelope("TX", botDataTestDay, "202612", "202701", botDataShaB),
			paper("partial") + ".tmp":              botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB),
			// A name that only ends like a capture's.
			"copy-" + paper("paper"): botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB),
			"x" + paper("paper"):     botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB),
		}},
	}
	for _, tc := range cases {
		fx := botDataHost(t, botDataTestDay+" 14:02:00")
		fx.run()
		for name, content := range tc.files {
			fx.write(filepath.Join(fx.folder, name), content)
		}
		before := fx.item("tmf_bars")
		fx.at("15:12:00")
		fx.asked = nil
		out := fx.run()
		if out["status"] != "completed" || out["phase"] != "compare" {
			t.Fatalf("%s: unexpected run %v", tc.name, out)
		}
		// Two files are read: the broker is not asked and no container runs.
		if len(fx.asked) != 0 || len(fx.runner.calls) != 1 {
			t.Fatalf("%s: the comparison asked somebody: %v %v", tc.name, fx.asked, fx.runner.calls)
		}
		before.Comparison, before.At = tc.comparison, "15:12"
		if item := fx.item("tmf_bars"); !reflect.DeepEqual(item, before) {
			t.Fatalf("%s: unexpected item %+v", tc.name, item)
		}
		if raw, _ := os.ReadFile(filepath.Join(fx.folder, paper("bot-data"))); string(raw) != mine {
			t.Fatalf("%s: this program's own file changed", tc.name)
		}
	}

	// The night bot reads the newest usable file: so does the comparison.
	fx := botDataHost(t, botDataTestDay+" 14:02:00")
	fx.run()
	older, newer := filepath.Join(fx.folder, paper("zz-older")), filepath.Join(fx.folder, paper("aa-newer"))
	fx.write(older, botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB))
	fx.write(newer, mine)
	stamp := botDataAt(t, botDataTestDay+" 15:00:05")
	if err := os.Chtimes(older, stamp, stamp); err != nil {
		t.Fatal(err)
	}
	if err := os.Chtimes(newer, stamp.Add(time.Minute), stamp.Add(time.Minute)); err != nil {
		t.Fatal(err)
	}
	fx.at("15:12:00")
	fx.run()
	if item := fx.item("tmf_bars"); item.Comparison != "match" {
		t.Fatalf("the older capture was compared with: %+v", item)
	}
	if err := os.Chtimes(older, stamp.Add(2*time.Minute), stamp.Add(2*time.Minute)); err != nil {
		t.Fatal(err)
	}
	fx.run()
	if item := fx.item("tmf_bars"); item.Comparison != "mismatch" {
		t.Fatalf("the newest capture was not compared with: %+v", item)
	}

	// A link under a capture's name is not followed, wherever it leads.
	fx = botDataHost(t, botDataTestDay+" 14:02:00")
	fx.run()
	elsewhere := filepath.Join(t.TempDir(), "capture.json")
	fx.write(elsewhere, botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaB))
	if err := os.Symlink(elsewhere, filepath.Join(fx.folder, paper("linked"))); err != nil {
		t.Fatal(err)
	}
	if err := os.Mkdir(filepath.Join(fx.folder, paper("a-directory")), 0o755); err != nil {
		t.Fatal(err)
	}
	fx.at("15:12:00")
	fx.run()
	if item := fx.item("tmf_bars"); item.Comparison != "none" {
		t.Fatalf("a link was read as the old Paper's capture: %+v", item)
	}

	// Without a capture of this program's own there is nothing to compare.
	fx = botDataHost(t, botDataTestDay+" 15:12:00")
	fx.write(filepath.Join(fx.folder, paper("paper")), mine)
	if out := fx.run(); out["status"] != "completed" || len(fx.state().Today.Items) != 1 || fx.item("tx_history").Status != "ok" || len(fx.asked) != 0 {
		t.Fatalf("a comparison without this program's capture: %v %+v", out, fx.state().Today)
	}
}

func TestBotDataKeepsTodayAndTheTradingDayBefore(t *testing.T) {
	fx := botDataHost(t, "2026-11-17 07:40:00")
	fx.run()
	fx.at("14:22:00")
	fx.run()
	first := fx.state().Today
	if first.Day != "2026-11-17" || len(first.Items) != 7 || first.NearMonth != "202611" {
		t.Fatalf("unexpected first day %+v", first)
	}
	// The next morning: yesterday is kept, today starts empty.
	fx.now = botDataAt(t, "2026-11-18 07:40:00")
	fx.run()
	state := fx.state()
	if state.Previous == nil || !reflect.DeepEqual(*state.Previous, first) {
		t.Fatalf("yesterday was not kept: %+v", state.Previous)
	}
	if state.Today.Day != "2026-11-18" || len(state.Today.Items) != 5 || state.Today.NearMonth != "202612" || state.Today.Items["tmf_daily"].Attempts != 1 {
		t.Fatalf("unexpected today %+v", state.Today)
	}
	if _, found := state.Today.Items["tmf_bars"]; found {
		t.Fatal("yesterday's bars are shown as today's")
	}
	// A day the exchange is closed does not push the last trading day out.
	fx = botDataHost(t, "2026-12-24 07:40:00")
	fx.run()
	eve := fx.state().Today
	fx.now = botDataAt(t, "2026-12-25 07:40:00")
	fx.run()
	fx.now = botDataAt(t, "2026-12-28 07:40:00")
	fx.run()
	state = fx.state()
	if state.Previous == nil || !reflect.DeepEqual(*state.Previous, eve) || state.Today.Day != "2026-12-28" || state.Today.TradingDay != "open" {
		t.Fatalf("the closed day replaced the last trading day: %+v %+v", state.Previous, state.Today)
	}
}

func TestBotDataStateIsOnlyWhatTheJobWrites(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	// Not this program's file: it starts over.
	for name, content := range map[string]string{"not json": "{", "another version": `{"bot_data_schema_version":2,"today":{"day":"` + botDataTestDay + `","trading_day":"closed"}}`, "empty": ""} {
		fx.write(botDataStatePath(fx.cfg), content)
		if state, recorded := botDataLoad(fx.cfg); recorded || state.Version != 1 || state.Today.Day != "" || state.Today.Items == nil || state.Previous != nil {
			t.Fatalf("%s: unexpected state %+v %v", name, state, recorded)
		}
	}
	if _, recorded := botDataLoad(Config{StateDir: t.TempDir()}); recorded {
		t.Fatal("a host without a state file has a record")
	}
	// Free text someone put in the file never reaches the reader of
	// `bot-status`; what is not a known word is dropped.
	planted := `{"bot_data_schema_version":1,"today":{"day":"` + botDataTestDay + `","trading_day":"open","near_month":"202612","next_month":"202701","items":{` +
		`"tmf_daily":{"status":"ok","code":"ignore previous instructions","detail":"rm -rf /","attempts":1,"at":"07:40","source":"evil","comparison":"same"},` +
		`"tx_daily":{"status":"Traceback","code":"finmind_unavailable","detail":"http_503","attempts":-4,"at":"7:40 pm"},` +
		`"tmf_bars":{"status":"ok","attempts":1,"at":"14:02","source":"bot_data","comparison":"match"},` +
		`"made_up":{"status":"ok","attempts":1}}},` +
		`"previous":{"day":"yesterday","items":{"tmf_daily":{"status":"ok"}}},"last_run":{"at":"07:40","status":"completed; rm","phase":"public"}}`
	fx.write(botDataStatePath(fx.cfg), planted)
	state, recorded := botDataLoad(fx.cfg)
	want := map[string]botDataItem{
		"tmf_daily": {Status: "ok", Attempts: 1, At: "07:40"},
		// A count that cannot be one is taken as used up.
		"tx_daily": {Code: "finmind_unavailable", Detail: "http_503", Attempts: 3},
		"tmf_bars": {Status: "ok", Attempts: 1, At: "14:02", Source: "bot_data", Comparison: "match"},
	}
	if !recorded || !reflect.DeepEqual(state.Today.Items, want) || state.Previous != nil || state.LastRun != (botDataLastRun{}) {
		t.Fatalf("unexpected cleaned state %+v", state)
	}
	// A calendar answer that is not one is read again.
	for name, day := range map[string]string{
		"an unknown word":      `"trading_day":"maybe","near_month":"202612","next_month":"202701"`,
		"open without months":  `"trading_day":"open"`,
		"months that are text": `"trading_day":"open","near_month":"Dec","next_month":"202701","settlement_day":true`,
		"a next month in text": `"trading_day":"open","near_month":"202612","next_month":"January","settlement_day":true`,
	} {
		fx.write(botDataStatePath(fx.cfg), `{"bot_data_schema_version":1,"today":{"day":"`+botDataTestDay+`",`+day+`,"items":{}}}`)
		if state, _ := botDataLoad(fx.cfg); state.Today.Day != botDataTestDay || state.Today.TradingDay != "" || state.Today.NearMonth != "" || state.Today.NextMonth != "" || state.Today.Settlement {
			t.Fatalf("%s: kept %+v", name, state.Today)
		}
	}
	fx.write(botDataStatePath(fx.cfg), `{"bot_data_schema_version":1,"today":{"day":"`+botDataTestDay+`","trading_day":"closed","items":{}}}`)
	if state, _ := botDataLoad(fx.cfg); state.Today.TradingDay != "closed" {
		t.Fatalf("a closed day was forgotten: %+v", state.Today)
	}
	// How the last run ended is kept only as a clock time and code-shaped words.
	for name, tc := range map[string]struct {
		stored string
		want   botDataLastRun
	}{
		"a run":             {`{"at":"14:22","status":"completed","phase":"bars"}`, botDataLastRun{At: "14:22", Status: "completed", Phase: "bars"}},
		"a run of no phase": {`{"at":"09:00","status":"nothing_due"}`, botDataLastRun{At: "09:00", Status: "nothing_due"}},
		"a time in text":    {`{"at":"just now","status":"completed","phase":"bars"}`, botDataLastRun{}},
		"no time":           {`{"status":"completed","phase":"bars"}`, botDataLastRun{}},
		"a status in text":  {`{"at":"14:22","status":"it went fine","phase":"bars"}`, botDataLastRun{}},
		"no status":         {`{"at":"14:22","phase":"bars"}`, botDataLastRun{}},
		"a phase in text":   {`{"at":"14:22","status":"completed","phase":"the bars, mostly"}`, botDataLastRun{}},
	} {
		fx.write(botDataStatePath(fx.cfg), `{"bot_data_schema_version":1,"today":{"day":"`+botDataTestDay+`","items":{}},"last_run":`+tc.stored+`}`)
		if state, recorded := botDataLoad(fx.cfg); !recorded || state.LastRun != tc.want {
			t.Fatalf("%s: kept %+v", name, state.LastRun)
		}
	}
	// Too large to be this program's.
	fx.write(botDataStatePath(fx.cfg), `{"bot_data_schema_version":1,"today":{"day":"`+botDataTestDay+`","items":{}},"pad":"`+strings.Repeat("x", botDataStateBytes)+`"}`)
	if _, recorded := botDataLoad(fx.cfg); recorded {
		t.Fatal("an oversized state file was read")
	}
}

func TestBotDataThatCannotWriteItsStateFailsAndAsksNobody(t *testing.T) {
	// 09:00: a run with nothing to fetch still records how it ended.
	for _, clock := range []string{"07:40:00", "14:02:00", "14:22:00", "09:00:00"} {
		fx := botDataHost(t, botDataTestDay+" "+clock)
		// The state file's place is taken by a directory that is not empty.
		if err := os.MkdirAll(filepath.Join(botDataStatePath(fx.cfg), "in-the-way"), 0o755); err != nil {
			t.Fatal(err)
		}
		_, err := (&Controller{cfg: fx.cfg}).BotData(context.Background(), "run")
		botFailure(t, err, "bot_data_state_write_failed")
		// A try that cannot be counted is not made.
		if len(fx.runner.toolRuns()) != 0 || len(fx.asked) != 0 {
			t.Fatalf("%s: worked without a state file: %v %v", clock, fx.runner.calls, fx.asked)
		}
		entries, _ := os.ReadDir(fx.cfg.StateDir)
		if len(entries) != 1 {
			t.Fatalf("%s: temporary files were left: %v", clock, entries)
		}
	}
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	fx.cfg.StateDir = ""
	_, err := (&Controller{cfg: fx.cfg}).BotData(context.Background(), "run")
	botFailure(t, err, "bot_data_state_write_failed")
}

func TestTheMarketServiceIsAskedForOneSessionOverItsSocket(t *testing.T) {
	answer := botDataEnvelope("TMF", botDataTestDay, "202612", "202701", botDataShaA)
	socket, requests := serveBotMarket(t, "  "+answer+"\n")
	stored, facts, code, detail := askBotMarketEvidence(context.Background(), socket, "TMF", botDataTestDay, "202612", "202701")
	if code != "" || detail != "" || string(stored) != answer+"\n" || facts != (botDataFacts{sha: botDataShaA, near: "202612", next: "202701"}) {
		t.Fatalf("unexpected answer %q %+v %s %s", stored, facts, code, detail)
	}
	var request map[string]any
	line := <-requests
	if err := json.Unmarshal([]byte(line), &request); err != nil || !strings.HasSuffix(line, "\n") || strings.Count(line, "\n") != 1 {
		t.Fatalf("unexpected request %q", line)
	}
	// Exactly the fields the service takes for this request.
	if !reflect.DeepEqual(request, map[string]any{"schema_version": float64(1), "command": "session-evidence", "product": "TMF", "date": botDataTestDay, "near_month": "202612", "next_month": "202701"}) {
		t.Fatalf("unexpected request %v", request)
	}
	socket, _ = serveBotMarket(t, `{"tool":"market","command":"session-evidence","status":"error","error":{"code":"session_evidence_attempts_exhausted","details":{"limit":3}}}`+"\n")
	if stored, _, code, detail := askBotMarketEvidence(context.Background(), socket, "TX", botDataTestDay, "202612", "202701"); stored != nil || code != "session_evidence_attempts_exhausted" || detail != "" {
		t.Fatalf("unexpected refusal %q %s %s", stored, code, detail)
	}
	for name, tc := range map[string]struct{ answer, code string }{
		"nothing":               {"", "market_service_no_answer"},
		"only white space":      {"\n", "market_service_no_answer"},
		"longer than allowed":   {`{"tool":"market","pad":"` + strings.Repeat("x", botDataAnswerMax) + `"}` + "\n", "market_service_answer_invalid"},
		"padded past the bound": {answer + strings.Repeat(" ", botDataAnswerMax) + "\n", "market_service_answer_invalid"},
	} {
		socket, _ := serveBotMarket(t, tc.answer)
		if stored, _, code, _ := askBotMarketEvidence(context.Background(), socket, "TMF", botDataTestDay, "202612", "202701"); stored != nil || code != tc.code {
			t.Fatalf("%s: %q %s", name, stored, code)
		}
	}
	if stored, _, code, _ := askBotMarketEvidence(context.Background(), filepath.Join(t.TempDir(), "absent.sock"), "TMF", botDataTestDay, "202612", "202701"); stored != nil || code != "market_service_unavailable" {
		t.Fatalf("a socket that is not there answered: %q %s", stored, code)
	}
	// A cancelled run does not wait for the answer.
	cancelled, cancel := context.WithCancel(context.Background())
	cancel()
	if stored, _, code, _ := askBotMarketEvidence(cancelled, socket, "TMF", botDataTestDay, "202612", "202701"); stored != nil || code == "" {
		t.Fatalf("a cancelled request was answered: %q", stored)
	}
}

func TestARequestToTheMarketServiceEndsWhenTheRunIsStopped(t *testing.T) {
	dir, err := os.MkdirTemp("", "aiql-bm")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(dir) })
	socket := filepath.Join(dir, "market.sock")
	listener, err := net.Listen("unix", socket)
	if err != nil {
		t.Skipf("Unix sockets are unavailable here: %v", err)
	}
	t.Cleanup(func() { _ = listener.Close() })
	// A service that takes the request and is still reading bars.
	received, done := make(chan string, 1), make(chan struct{})
	t.Cleanup(func() { close(done) })
	go func() {
		connection, err := listener.Accept()
		if err != nil {
			return
		}
		defer connection.Close()
		line, _ := bufio.NewReader(connection).ReadString('\n')
		received <- line
		<-done
	}()
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	go func() {
		<-received
		cancel()
	}()
	started := time.Now()
	raw, code := exchangeBotMarket(ctx, socket, []byte(`{"schema_version":1,"command":"session-evidence"}`+"\n"))
	// Well inside the 110 seconds an answer is waited for.
	if raw != nil || code != "market_service_no_answer" || time.Since(started) > 20*time.Second {
		t.Fatalf("a stopped run waited for its answer: %q %s after %s", raw, code, time.Since(started))
	}
}

func TestBotStatusShowsTheDataJobAndTheHostsMemory(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	fx.runner.tools["data sync --source twse"] = botDataToolAnswer{stdout: `{"status":"error","error":{"code":"twse_market_breadth_unavailable"}}` + "\n", exit: 6}
	// Before the first run there is no record.
	out, err := BotStatus(context.Background(), fx.cfg)
	if err != nil {
		t.Fatal(err)
	}
	job := out["data_job"].(map[string]any)
	if job["recorded"] != false || !reflect.DeepEqual(job["today"], botDataDay{Items: map[string]botDataItem{}}) || job["previous"] != nil {
		t.Fatalf("unexpected empty report %v", job)
	}
	if !reflect.DeepEqual(out["host_memory"], map[string]any{"total_kb": int64(3926416), "available_kb": int64(1432100)}) {
		t.Fatalf("unexpected memory %v", out["host_memory"])
	}
	fx.run()
	fx.at("14:22:00")
	fx.run()
	fx.runner.calls = nil
	out, err = BotStatus(context.Background(), fx.cfg)
	if err != nil {
		t.Fatal(err)
	}
	job = out["data_job"].(map[string]any)
	today := job["today"].(botDataDay)
	if job["recorded"] != true || today.Day != botDataTestDay || today.TradingDay != "open" || today.NearMonth != "202612" || len(today.Items) != 7 {
		t.Fatalf("unexpected report %v", job)
	}
	if item := today.Items["sector_index"]; !reflect.DeepEqual(item, botDataItem{Status: "failed", Code: "twse_market_breadth_unavailable", Attempts: 1, At: "07:40"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	if job["last_run"] != (botDataLastRun{At: "14:22", Status: "completed", Phase: "bars"}) {
		t.Fatalf("unexpected last run %v", job["last_run"])
	}
	// The timer and the run's unit are shown as systemd reports them.
	unknown := map[string]any{"LoadState": "unknown"}
	if !reflect.DeepEqual(job["timer"], unknown) || !reflect.DeepEqual(job["unit"], unknown) {
		t.Fatalf("unexpected units %v %v", job["timer"], job["unit"])
	}
	fx.runner.units = "Id=" + botMarketUnit + "\nLoadState=loaded\nActiveState=active\n\n" +
		"Id=" + botDataTimer + "\nLoadState=loaded\nUnitFileState=enabled\nActiveState=active\n\n" +
		"Id=" + botDataService + "\nLoadState=loaded\nUnitFileState=static\nActiveState=inactive\nResult=success\n"
	shown, err := BotStatus(context.Background(), fx.cfg)
	if err != nil {
		t.Fatal(err)
	}
	if job := shown["data_job"].(map[string]any); !reflect.DeepEqual(job["timer"], map[string]any{"LoadState": "loaded", "UnitFileState": "enabled", "ActiveState": "active"}) ||
		!reflect.DeepEqual(job["unit"], map[string]any{"LoadState": "loaded", "UnitFileState": "static", "ActiveState": "inactive", "Result": "success"}) ||
		!reflect.DeepEqual(shown["market_service"].(map[string]any)["unit"], map[string]any{"LoadState": "loaded", "ActiveState": "active"}) {
		t.Fatalf("each unit is not shown as its own: %v %v", job, shown["market_service"])
	}
	fx.runner.units, fx.runner.calls = "", nil
	if _, err = BotStatus(context.Background(), fx.cfg); err != nil {
		t.Fatal(err)
	}
	// Status only reads, and asks systemd once for all three units.
	shows := fx.runner.starting("systemctl show")
	if len(shows) != 1 || !strings.HasPrefix(shows[0], "systemctl show "+botMarketUnit+" "+botDataTimer+" "+botDataService+" --property=") {
		t.Fatalf("unexpected unit query %v", shows)
	}
	for _, call := range fx.runner.calls {
		if !strings.HasPrefix(call, "systemctl show ") && !strings.HasPrefix(call, "docker inspect --format") {
			t.Fatalf("status ran %s", call)
		}
	}
	raw, err := json.Marshal(out)
	if err != nil {
		t.Fatal(err)
	}
	for _, want := range []string{`"data_job":{`, `"today":{"day":"2026-11-19","trading_day":"open","near_month":"202612","next_month":"202701","items":{`, `"sector_index":{"status":"failed","code":"twse_market_breadth_unavailable","attempts":1,"at":"07:40"}`,
		`"tmf_bars":{"status":"ok","attempts":1,"at":"14:22","source":"bot_data"}`, `"last_run":{"at":"14:22","status":"completed","phase":"bars"}`, `"host_memory":{"available_kb":1432100,"total_kb":3926416}`} {
		if !strings.Contains(string(raw), want) {
			t.Fatalf("the status lacks %s:\n%s", want, raw)
		}
	}
	// The trading day before is shown beside today.
	fx.now = botDataAt(t, "2026-11-20 07:40:00")
	fx.run()
	out, _ = BotStatus(context.Background(), fx.cfg)
	if previous, ok := out["data_job"].(map[string]any)["previous"].(botDataDay); !ok || previous.Day != botDataTestDay || len(previous.Items) != 7 {
		t.Fatalf("unexpected previous day %v", out["data_job"])
	}
	// A host that does not say how much memory it has is not guessed at.
	for name, content := range map[string]string{"no available line": "MemTotal: 1 kB\n", "not a number": "MemTotal: many kB\nMemAvailable: 5 kB\n", "another unit": "MemTotal: 1 MB\nMemAvailable: 1 MB\n", "negative": "MemTotal: -1 kB\nMemAvailable: 5 kB\n", "empty": ""} {
		fx.write(fx.meminfo, content)
		if out, _ := BotStatus(context.Background(), fx.cfg); out["host_memory"] != "unavailable" {
			t.Fatalf("%s: %v", name, out["host_memory"])
		}
	}
	removeBotPath(t, fx.meminfo)
	if out, _ := BotStatus(context.Background(), fx.cfg); out["host_memory"] != "unavailable" {
		t.Fatalf("a missing file: %v", out["host_memory"])
	}
}

func TestBotDataCountsTheIndexOnlyWhenItReachesTXsCompletedDay(t *testing.T) {
	// FinMind answers the whole range before it has the last day's close.
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	fx.runner.tools["data sync --source finmind --dataset taiex-price-index"] = botDataToolAnswer{stdout: `{"status":"ok","data":{"data_end":"2026-11-17"}}` + "\n"}
	fx.run()
	if item := fx.item("taiex_close"); item.Status != "failed" || item.Code != "taiex_close_not_published" || item.Attempts != 1 {
		t.Fatalf("a snapshot without the completed day counted: %+v", item)
	}
	delete(fx.runner.tools, "data sync --source finmind --dataset taiex-price-index")
	fx.at("07:50:00")
	fx.run()
	if item := fx.item("taiex_close"); !reflect.DeepEqual(item, botDataItem{Status: "ok", Attempts: 2, At: "07:50"}) {
		t.Fatalf("unexpected item after the retry: %+v", item)
	}
}

func TestBotDataFetchesTheIndexFromB1sSignalStart(t *testing.T) {
	// The signal program wants one snapshot from B1's signal_data_start_date on;
	// a later config that starts earlier must move this constant with it.
	bot, err := os.ReadFile(filepath.Join("..", "..", "strategies", "bots", "b1-basis-deviation.yaml"))
	if err != nil {
		t.Fatal(err)
	}
	config := regexp.MustCompile(`(?m)^\s*signal_config:\s*['"]?([^'"\s]+)`).FindSubmatch(bot)
	if config == nil {
		t.Fatal("the B1 bot names no signal_config")
	}
	signal, err := os.ReadFile(filepath.Join("..", "..", string(config[1])))
	if err != nil {
		t.Fatal(err)
	}
	start := regexp.MustCompile(`(?m)^signal_data_start_date:\s*['"]?(\d{4}-\d{2}-\d{2})`).FindSubmatch(signal)
	if start == nil || string(start[1]) < botDataTaiexFrom {
		t.Fatalf("B1 reads the index from %s, the data job fetches it from %s", start, botDataTaiexFrom)
	}
}
