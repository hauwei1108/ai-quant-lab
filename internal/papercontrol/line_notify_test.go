package papercontrol

import (
	"context"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"reflect"
	"regexp"
	"runtime"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

const (
	// Fixture values only: no real LINE channel or user has them.
	lineTestToken     = "FIXTURE-CHANNEL-TOKEN-0123456789abcdef"
	lineTestRecipient = "Ufixture0123456789abcdef0123456789"
	lineTestDay       = "2026-11-13" // a Friday
	lineTestGreeting  = "【台指期】LINE 通知接上了。之後會收到三種訊息：出事當下一則、每個交易日 08:35 一則、收盤後一則。這裡只發通知，不收指令。"
	lineTestRecovered = "【台指期】通知的計數紀錄讀不到，已經重新開始。為了不超過每月則數，這個月不再發 08:35 與收盤報告，出事的通知照發。"
	lineTestLocked    = "安全鎖鎖上了，Paper 暫停，解鎖後才會恢復。"
	// lineTestHangUp is an answer of the fake LINE server: it takes the
	// request and closes the connection without a word.
	lineTestHangUp = -1

	lineTestUnits    = "systemctl show aiql-watchdog.service aiql-watchdog.timer aiql-portfolio-paper-tick.timer --property=Id,LoadState,UnitFileState,ActiveState,Result,ExecMainStatus,ActiveEnterTimestamp,InactiveEnterTimestamp"
	lineTestCalendar = "docker exec aiql-operational /opt/aiql/bin/entrypoint quant-cloud-runtime paper-portfolio exchange-date --repository-root /opt/aiql --session day"

	// The watchdog is a oneshot service: it is never "active", and systemd
	// dates its return to inactive only once it has run.
	lineUnitWatchdogOK      = "Id=aiql-watchdog.service\nLoadState=loaded\nUnitFileState=static\nActiveState=inactive\nResult=success\nExecMainStatus=0\nActiveEnterTimestamp=\nInactiveEnterTimestamp=Fri 2026-11-13 08:30:05 CST"
	lineUnitWatchdogFailed  = "Id=aiql-watchdog.service\nLoadState=loaded\nUnitFileState=static\nActiveState=failed\nResult=exit-code\nExecMainStatus=1\nActiveEnterTimestamp=\nInactiveEnterTimestamp=Fri 2026-11-13 08:30:05 CST"
	lineUnitWatchdogRunning = "Id=aiql-watchdog.service\nLoadState=loaded\nUnitFileState=static\nActiveState=activating\nResult=success\nExecMainStatus=0\nActiveEnterTimestamp=\nInactiveEnterTimestamp=Fri 2026-11-13 08:30:05 CST"
	// lineUnitWatchdogNever is the watchdog systemd has not started since the
	// host came up.
	lineUnitWatchdogNever = "Id=aiql-watchdog.service\nLoadState=loaded\nUnitFileState=static\nActiveState=inactive\nResult=success\nExecMainStatus=0\nActiveEnterTimestamp=\nInactiveEnterTimestamp="
	lineUnitPatrolOn      = "Id=aiql-watchdog.timer\nLoadState=loaded\nUnitFileState=enabled\nActiveState=active\nResult=success\nActiveEnterTimestamp=Fri 2026-11-13 07:00:03 CST\nInactiveEnterTimestamp="
	lineUnitPatrolOff     = "Id=aiql-watchdog.timer\nLoadState=loaded\nUnitFileState=enabled\nActiveState=inactive\nResult=success\nActiveEnterTimestamp=Fri 2026-11-13 07:00:03 CST\nInactiveEnterTimestamp=Fri 2026-11-13 08:31:00 CST"
	lineUnitTickOn        = "Id=aiql-portfolio-paper-tick.timer\nLoadState=loaded\nUnitFileState=enabled\nActiveState=active\nResult=success"
	lineUnitTickOff       = "Id=aiql-portfolio-paper-tick.timer\nLoadState=loaded\nUnitFileState=disabled\nActiveState=inactive\nResult=success"

	lineCalendarOpen    = `{"status":"resolved","session":"day","trading_date":"2026-11-13","simulation":true,"live_effect":"none","calendar_version":"2026.3","calendar_known_through":"2026-12-31"}`
	lineCalendarClosed  = `{"status":"closed_session","session":"day","simulation":true,"live_effect":"none","calendar_version":"2026.3","calendar_known_through":"2026-12-31"}`
	lineCalendarExpired = `{"status":"closed_session","session":"day","simulation":true,"live_effect":"none","calendar_version":"2025.1","calendar_known_through":"2025-12-31"}`

	linePositionsFlat = `{"status":"flat","positions":[],"account":{"unrealized_pnl_twd":null}}`
	lineBooksQuiet    = `{"daily":[{"trading_date":"2026-11-13","net_realized_pnl_twd":0,"verified_trades":0}]}`
	lineBooksOpen     = `{"daily":[{"trading_date":"2026-11-13","net_realized_pnl_twd":null,"verified_trades":null}]}`
)

// lineTestLocks records every lock the notifier asks for and can play another
// run that holds it.
type lineTestLocks struct {
	paths []string
	waits []time.Duration
	// refuse is the failure the next locks answer with; empty grants them.
	refuse string
}

func (l *lineTestLocks) Lock(_ context.Context, path string, wait time.Duration) (Unlock, error) {
	l.paths, l.waits = append(l.paths, path), append(l.waits, wait)
	if l.refuse != "" {
		return nil, fail(l.refuse)
	}
	return func() error { return nil }, nil
}

type lineTestRequest struct {
	retryKey, text string
	status         int
}

// lineFixture is a host as the notifier sees it: the Owner's two LINE files,
// the alert spool, the Gate file, systemd's answer for the watchdog and the
// tick timer, the Runtime's calendar, the read API socket and a fake LINE
// server. Any other command fails the test.
type lineFixture struct {
	t                    *testing.T
	c                    *Controller
	state, secrets, gate string
	day                  string
	now                  time.Time
	locks                *lineTestLocks
	serial               int

	// endpoint is the fake LINE server's push URL.
	endpoint string

	mu       sync.Mutex
	commands []string
	// watchdog and patrol are systemd's answers for the watchdog's service
	// and the timer that runs it; tick is the trading schedule's timer.
	watchdog, patrol, tick string
	unitsDown              bool
	calendar               string
	calendarAsked          int
	// calendarDelay is how far the clock moves while the Runtime answers.
	calendarDelay          time.Duration
	positions, performance string
	reads                  []string
	requests               []lineTestRequest
	taken                  int
	answers                []int
	malformed              int
	// keep makes the fake LINE copy the state file as each request arrives,
	// into stash: what a run stopped at that moment would leave behind.
	keep  bool
	stash []byte
}

func newLineFixture(t *testing.T) *lineFixture {
	t.Helper()
	if runtime.GOOS != "linux" {
		t.Skip("the read API socket and the secrets directory checks are Linux-only")
	}
	// A short root keeps the read API socket path within the unix limit.
	root, err := os.MkdirTemp("", "ln")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { _ = os.RemoveAll(root) })
	f := &lineFixture{t: t, state: filepath.Join(root, "state"), secrets: filepath.Join(root, "secrets"), day: lineTestDay, locks: &lineTestLocks{}, watchdog: lineUnitWatchdogOK, patrol: lineUnitPatrolOn, tick: lineUnitTickOn, calendar: lineCalendarOpen, positions: linePositionsFlat, performance: lineBooksQuiet}
	f.gate = filepath.Join(f.state, "RECOVERY_REQUIRES_RECONCILIATION")
	for _, dir := range []string{f.state, f.secrets, filepath.Join(root, "paper", paperReadAPIDirectory)} {
		if err := os.MkdirAll(dir, 0o700); err != nil {
			t.Fatal(err)
		}
	}
	listener, err := net.Listen("unix", filepath.Join(root, "paper", paperReadAPIDirectory, paperReadAPISocket))
	if err != nil {
		t.Fatal(err)
	}
	read := &http.Server{Handler: http.HandlerFunc(f.serveRead)}
	go func() { _ = read.Serve(listener) }()
	t.Cleanup(func() { _ = read.Close() })
	line := httptest.NewServer(http.HandlerFunc(f.serveLine))
	t.Cleanup(line.Close)
	f.endpoint = line.URL + "/v2/bot/message/push"
	cfg := Config{Root: root, StateDir: f.state, Locks: f.locks, Runner: recoveryTestRunner(f.command), Now: func() time.Time { return f.now }, Configuration: map[string]string{"SECRETS_DIR": f.secrets, "line_push_endpoint": f.endpoint}}
	if f.c, err = NewController(cfg); err != nil {
		t.Fatal(err)
	}
	f.at("08:00")
	return f
}

func (f *lineFixture) command(ctx context.Context, command Command) (CommandResult, error) {
	f.mu.Lock()
	defer f.mu.Unlock()
	line := command.Name + " " + strings.Join(command.Args, " ")
	f.commands = append(f.commands, line)
	if deadline, ok := ctx.Deadline(); !ok || time.Until(deadline) > lineNotifyRunTimeout {
		f.t.Errorf("a run must end within %s: %s", lineNotifyRunTimeout, line)
	}
	if command.ExtraFiles == nil || len(command.ExtraFiles) != 0 || len(command.Input) != 0 || len(command.Env) != 0 {
		f.t.Errorf("the notifier's command must inherit no lock and carry no input: %s", line)
	}
	switch line {
	case lineTestUnits:
		if f.unitsDown {
			return CommandResult{ExitCode: 1}, nil
		}
		return CommandResult{Stdout: []byte(f.watchdog + "\n\n" + f.patrol + "\n\n" + f.tick + "\n")}, nil
	case lineTestCalendar:
		f.calendarAsked++
		f.now = f.now.Add(f.calendarDelay)
		if f.calendar == "" {
			return CommandResult{ExitCode: 1, Stderr: []byte("portfolio exchange-date failed")}, nil
		}
		return CommandResult{Stdout: []byte(f.calendar + "\n")}, nil
	}
	f.t.Errorf("the notifier ran a command outside its two reads: %s", line)
	return CommandResult{ExitCode: 1}, nil
}

func (f *lineFixture) serveRead(writer http.ResponseWriter, request *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.reads = append(f.reads, request.Method+" "+request.URL.RequestURI())
	body := ""
	switch request.URL.Path {
	case "/portfolio/positions":
		body = f.positions
	case "/history/performance":
		body = f.performance
	}
	if body == "" {
		writer.WriteHeader(http.StatusServiceUnavailable)
		_, _ = writer.Write([]byte(`{"error":"unavailable"}`))
		return
	}
	_, _ = writer.Write([]byte(body))
}

// serveLine is the fake LINE push endpoint. It takes only the request the
// Messaging API documents: a POST with the bearer token, a JSON body naming
// the recipient and exactly one text message.
func (f *lineFixture) serveLine(writer http.ResponseWriter, request *http.Request) {
	f.mu.Lock()
	defer f.mu.Unlock()
	raw, _ := io.ReadAll(request.Body)
	var body struct {
		To       string `json:"to"`
		Messages []struct {
			Type string `json:"type"`
			Text string `json:"text"`
		} `json:"messages"`
	}
	if request.Method != http.MethodPost || request.URL.Path != "/v2/bot/message/push" || request.Header.Get("Authorization") != "Bearer "+lineTestToken || request.Header.Get("Content-Type") != "application/json" || json.Unmarshal(raw, &body) != nil || body.To != lineTestRecipient || len(body.Messages) != 1 || body.Messages[0].Type != "text" || body.Messages[0].Text == "" {
		f.malformed++
		writer.WriteHeader(http.StatusBadRequest)
		return
	}
	status := http.StatusOK
	if len(f.answers) > 0 {
		status, f.answers = f.answers[0], f.answers[1:]
	}
	f.requests = append(f.requests, lineTestRequest{retryKey: request.Header.Get("X-Line-Retry-Key"), text: body.Messages[0].Text, status: status})
	if f.keep {
		f.stash, _ = os.ReadFile(lineNotifyStatePath(f.c.cfg))
	}
	if status == lineTestHangUp {
		if hijacker, ok := writer.(http.Hijacker); ok {
			if connection, _, err := hijacker.Hijack(); err == nil {
				_ = connection.Close()
				return
			}
		}
		f.t.Error("the fake LINE server could not hang up")
		return
	}
	writer.WriteHeader(status)
	_, _ = writer.Write([]byte(`{}`))
}

// reach puts LINE out of the host's reach, or back: with it off every push
// fails before a byte is sent.
func (f *lineFixture) reach(on bool) {
	f.c.cfg.Configuration["line_push_endpoint"] = "http://127.0.0.1:1/v2/bot/message/push"
	if on {
		f.c.cfg.Configuration["line_push_endpoint"] = f.endpoint
	}
}

// when is a Taipei time on the fixture's day: "15:04" or "15:04:05".
func (f *lineFixture) when(clock string) time.Time {
	f.t.Helper()
	layout := "2006-01-02 15:04"
	if len(clock) == 8 {
		layout += ":05"
	}
	at, err := time.ParseInLocation(layout, f.day+" "+clock, paperday.Taipei())
	if err != nil {
		f.t.Fatal(err)
	}
	return at
}

// at moves the clock to that minute's second 40, when the timer fires.
func (f *lineFixture) at(clock string) { f.now = f.when(clock).Add(40 * time.Second) }

func (f *lineFixture) run(clock string) map[string]any {
	f.t.Helper()
	f.at(clock)
	result, err := f.c.LineNotify(context.Background(), "run")
	if err != nil {
		f.t.Fatalf("run at %s: %v", clock, err)
	}
	return result
}

// want compares the messages LINE delivered since the last call.
func (f *lineFixture) want(texts ...string) {
	f.t.Helper()
	f.mu.Lock()
	got := []string{}
	for _, request := range f.requests[f.taken:] {
		if request.status == http.StatusOK {
			got = append(got, request.text)
		}
	}
	f.taken = len(f.requests)
	malformed := f.malformed
	f.mu.Unlock()
	if malformed != 0 {
		f.t.Fatalf("LINE refused %d malformed requests", malformed)
	}
	if len(got) != len(texts) {
		f.t.Fatalf("delivered %d messages %q, want %d %q", len(got), got, len(texts), texts)
	}
	for i := range texts {
		if got[i] != texts[i] {
			f.t.Fatalf("message %d:\n got %q\nwant %q", i, got[i], texts[i])
		}
	}
}

func (f *lineFixture) asked() []lineTestRequest {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]lineTestRequest{}, f.requests...)
}

// The fake servers answer on their own goroutines, so a test reads and changes
// what they share with it under the fixture's lock.

// answer sets what LINE answers to the next pushes, in order. After them it
// answers 200.
func (f *lineFixture) answer(codes ...int) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.answers = codes
}

// dying marks the next run as one that will be stopped while LINE answers,
// and die stops it: the state file goes back to what it was when the run's
// last request left, so nothing the run learned afterwards was recorded.
func (f *lineFixture) dying() {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.keep, f.stash = true, nil
}

func (f *lineFixture) die() {
	f.t.Helper()
	f.mu.Lock()
	stash := f.stash
	f.keep, f.stash = false, nil
	f.mu.Unlock()
	if stash == nil {
		f.t.Fatal("the run sent nothing to be stopped at")
	}
	if err := os.WriteFile(lineNotifyStatePath(f.c.cfg), stash, 0o600); err != nil {
		f.t.Fatal(err)
	}
}

// rejected is how many requests the fake LINE refused as malformed.
func (f *lineFixture) rejected() int {
	f.mu.Lock()
	defer f.mu.Unlock()
	return f.malformed
}

// book sets what the read API answers for the positions, and results for the
// day's performance. An empty body makes that read fail.
func (f *lineFixture) book(positions string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.positions = positions
}

func (f *lineFixture) results(performance string) {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.performance = performance
}

// read lists the read API requests since the last forgetReads.
func (f *lineFixture) read() []string {
	f.mu.Lock()
	defer f.mu.Unlock()
	return append([]string{}, f.reads...)
}

func (f *lineFixture) forgetReads() {
	f.mu.Lock()
	defer f.mu.Unlock()
	f.reads = nil
}

func (f *lineFixture) secret(name, value string) {
	f.t.Helper()
	writeRootOnlyFile(f.t, filepath.Join(f.secrets, name), value)
}

// connect places the Owner's two files and takes the greeting.
func (f *lineFixture) connect(clock string) {
	f.t.Helper()
	f.secret(lineTokenFile, lineTestToken+"\n")
	f.secret(lineRecipientFile, lineTestRecipient+"\n")
	f.run(clock)
	f.want(lineTestGreeting)
}

func (f *lineFixture) alert(clock, component, status string, extra map[string]any) {
	f.t.Helper()
	message := map[string]any{"service": "AI Quant Lab Paper", "component": component, "status": status, "observed_at": f.when(clock).Format(time.RFC3339Nano), "transaction_authority": false, "live_effect": "none"}
	for key, value := range extra {
		message[key] = value
	}
	raw, err := json.Marshal(message)
	if err != nil {
		f.t.Fatal(err)
	}
	dir := filepath.Join(f.state, alertsDirectory)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		f.t.Fatal(err)
	}
	f.serial++
	if err := os.WriteFile(filepath.Join(dir, alertFileName(message, fmt.Sprintf("%08x", f.serial))), raw, 0o600); err != nil {
		f.t.Fatal(err)
	}
}

func lineFailure(category string) map[string]any {
	return map[string]any{"severity": "failure", "category": category}
}

func (f *lineFixture) lock(on bool) {
	f.t.Helper()
	if !on {
		if err := os.Remove(f.gate); err != nil {
			f.t.Fatal(err)
		}
		return
	}
	if err := os.WriteFile(f.gate, []byte("{}\n"), 0o600); err != nil {
		f.t.Fatal(err)
	}
}

func (f *lineFixture) saved() lineNotifyState {
	f.t.Helper()
	raw, err := os.ReadFile(lineNotifyStatePath(f.c.cfg))
	if err != nil {
		f.t.Fatal(err)
	}
	var state lineNotifyState
	if err := json.Unmarshal(raw, &state); err != nil {
		f.t.Fatal(err)
	}
	return state
}

func (f *lineFixture) seed(change func(*lineNotifyState)) {
	f.t.Helper()
	state, reset := lineLoadState(f.c.cfg)
	if reset {
		f.t.Fatal("state file unreadable")
	}
	change(&state)
	if err := lineSaveState(f.c.cfg, state); err != nil {
		f.t.Fatal(err)
	}
}

func TestLineNotifyStaysSilentWithoutUsableOwnerFiles(t *testing.T) {
	both := func(token, recipient string) func(*lineFixture) {
		return func(f *lineFixture) {
			f.secret(lineTokenFile, token)
			f.secret(lineRecipientFile, recipient)
		}
	}
	cases := []struct {
		name             string
		prepare          func(*lineFixture)
		token, recipient string
	}{
		{"no files", func(*lineFixture) {}, "missing", "missing"},
		{"token only", func(f *lineFixture) { f.secret(lineTokenFile, lineTestToken+"\n") }, "present", "missing"},
		{"recipient only", func(f *lineFixture) { f.secret(lineRecipientFile, lineTestRecipient) }, "missing", "present"},
		{"token with a space", both("two words\n", lineTestRecipient), "invalid", "present"},
		{"token that is not ASCII", both("權杖\n", lineTestRecipient), "invalid", "present"},
		{"blank recipient", both(lineTestToken, " \n"), "present", "invalid"},
		{"directory others can read", func(f *lineFixture) {
			both(lineTestToken, lineTestRecipient)(f)
			if err := os.Chmod(f.secrets, 0o755); err != nil {
				f.t.Fatal(err)
			}
		}, "invalid", "invalid"},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			f := newLineFixture(t)
			c.prepare(f)
			f.lock(true)
			f.alert("09:50", "session", "failed", lineFailure("program"))
			files := map[string]string{lineTokenFile: c.token, lineRecipientFile: c.recipient}
			result := f.run("10:00")
			if result["status"] != "not_configured" || !reflect.DeepEqual(result["files"], files) || result["sent"] != nil {
				t.Fatalf("result=%v", result)
			}
			if requests := f.asked(); len(requests) != 0 || f.rejected() != 0 || len(f.commands) != 0 {
				t.Fatalf("something left the host: requests=%v malformed=%d commands=%v", requests, f.rejected(), f.commands)
			}
			if state := f.saved(); state.Configured || state.Since != "" || state.Greeted || state.DaySent != 0 || state.Unready != 1 {
				t.Fatalf("state=%+v", state)
			}
			status, err := f.c.LineNotify(context.Background(), "status")
			if err != nil || status["status"] != "observed" || status["ready"] != false || !reflect.DeepEqual(status["files"], files) {
				t.Fatalf("status=%v err=%v", status, err)
			}
		})
	}
}

func TestLineNotifyGreetsANewConnectionAndNeverReplaysWhatCameBefore(t *testing.T) {
	f := newLineFixture(t)
	f.lock(true)
	f.alert("09:50", "session", "failed", lineFailure("program"))
	if result := f.run("09:55"); result["status"] != "not_configured" {
		t.Fatalf("result=%v", result)
	}
	f.secret(lineTokenFile, lineTestToken+"\n")
	f.secret(lineRecipientFile, lineTestRecipient+"\n")
	result := f.run("10:00")
	f.want(lineTestGreeting)
	if result["status"] != "ran" || result["sent"] != 1 || result["dropped"] != 0 || result["configured"] != true || result["day_sent"] != 1 || result["month_sent"] != 1 || result["send_error"] != nil {
		t.Fatalf("result=%v", result)
	}
	// The alert and the Gate were there before LINE was connected: they are
	// where things stand, not news.
	f.run("10:01")
	f.run("10:02")
	f.want()
	f.lock(false)
	f.run("10:03")
	f.want("【台指期】10:03 安全鎖解開了，排程開著。")
	// A LINE file that is away for a few checks stops the pushes and loses
	// nothing: what happened meanwhile is told once it is back, and there is
	// no second greeting.
	token := filepath.Join(f.secrets, lineTokenFile)
	if err := os.Remove(token); err != nil {
		t.Fatal(err)
	}
	f.alert("10:04", "eod", "failed", lineFailure("external"))
	if result := f.run("10:05"); result["status"] != "not_configured" {
		t.Fatalf("result=%v", result)
	}
	f.want()
	f.secret(lineTokenFile, lineTestToken)
	f.run("10:06")
	f.want("【台指期】10:04 安全收盤沒有完成，需要處理（券商或資料來源的問題）。")
	// Files that stay away are a disconnection. The next connection starts
	// over: it replays nothing, not even a message LINE had not confirmed,
	// takes what stands as the baseline, and does not greet a second time on
	// the same day.
	f.alert("10:07", "premarket", "failed", lineFailure("data"))
	f.answer(lineTestHangUp)
	f.run("10:08")
	if state := f.saved(); len(state.Batch) != 1 || state.BatchText == "" || len(state.Unsure) != 1 || state.DaySent != 4 {
		t.Fatalf("state=%+v", state)
	}
	if err := os.Remove(token); err != nil {
		t.Fatal(err)
	}
	f.alert("10:12", "session", "failed", lineFailure("program"))
	for minute := 10; minute < 10+lineNotifyDisconnectRuns; minute++ {
		if result := f.run(fmt.Sprintf("10:%02d", minute)); result["status"] != "not_configured" {
			t.Fatalf("result=%v", result)
		}
	}
	if state := f.saved(); state.Since != "" || state.Greeted || state.Unready != lineNotifyDisconnectRuns || len(state.Batch) != 0 || state.BatchText != "" || state.BatchAt != "" || len(state.Attempts) != 0 || len(state.Unsure) != 0 {
		t.Fatalf("state=%+v", state)
	}
	f.lock(true)
	f.secret(lineTokenFile, lineTestToken)
	for _, clock := range []string{"10:20", "10:21", "10:22"} {
		f.run(clock)
	}
	f.want()
	if state := f.saved(); state.Since == "" || !state.Greeted || state.Unready != 0 || state.Gate != "present" || state.DaySent != 4 {
		t.Fatalf("state=%+v", state)
	}
	// On another day a new connection greets again, under its own retry key.
	f.day = "2026-11-16"
	if err := os.Remove(token); err != nil {
		t.Fatal(err)
	}
	for minute := 0; minute < lineNotifyDisconnectRuns; minute++ {
		f.run(fmt.Sprintf("10:%02d", minute))
	}
	f.secret(lineTokenFile, lineTestToken)
	f.run("10:10")
	f.want(lineTestGreeting)
	f.run("10:11")
	f.want()
	if requests := f.asked(); len(requests) != 5 || requests[0].retryKey == requests[4].retryKey {
		t.Fatalf("a later connection must not reuse the first greeting's retry key: %+v", requests)
	}
}

func TestLineNotifyTellsAnEventOnceAndPutsOneChecksEventsInOneMessage(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.alert("10:04:30", "session", "failed", lineFailure("external"))
	f.run("10:05")
	f.want("【台指期】10:04 盤中檢查失敗（券商或資料來源的問題）。")
	f.run("10:06")
	// The same kind again on the same day is the same thing.
	f.alert("10:10:00", "session", "failed", lineFailure("external"))
	f.run("10:10")
	f.want()
	// What is fine, and what only needs a look, waits for the evening report.
	f.alert("10:11:00", "premarket", "ready", map[string]any{"severity": "info", "category": "none"})
	f.alert("10:11:10", "review", "attention", map[string]any{"severity": "attention", "category": "none"})
	f.alert("10:11:20", "broker", "flat-poll", map[string]any{"severity": "attention", "category": "external", "error_code": "broker_unavailable_flat"})
	f.run("10:12")
	f.want()
	// A safety close that verified the account, a failed release and a kind
	// this program has no words for, all recorded since the last check.
	f.alert("10:20:10", "eod", "safe", map[string]any{"severity": "info", "category": "none"})
	f.alert("10:20:20", "release", "failed", map[string]any{"action": "migrate-daily", "error_code": "rehearsal_failed", "outcome": map[string]any{"original_restored": true, "recovery_required": false}})
	f.alert("10:20:30", "night", "broken", nil)
	result := f.run("10:20")
	f.want("【台指期】狀態通知（3 件）\n・10:20 提早收盤（已確認帳戶安全）\n・10:20 換版失敗，已回到原來的版本（代碼 rehearsal_failed）\n・10:20 警示 night／broken")
	if result["sent"] != 1 || result["day_sent"] != 3 {
		t.Fatalf("three events are one message: %v", result)
	}
	// A switch left unfinished is worse news than one that went back to the
	// old version: it is told although that one was told today. A second one
	// of either kind is the same thing again.
	unfinished := map[string]any{"action": "migrate-daily", "error_code": "release_switch_unknown", "outcome": map[string]any{"original_restored": false, "recovery_required": true}}
	f.alert("10:30:00", "release", "failed", unfinished)
	f.alert("10:30:30", "release", "failed", map[string]any{"action": "migrate-daily", "error_code": "rehearsal_failed", "outcome": map[string]any{"original_restored": true, "recovery_required": false}})
	f.run("10:31")
	f.want("【台指期】10:30 換版失敗，還沒收尾，需要處理（代碼 release_switch_unknown）。")
	f.alert("10:40:00", "release", "failed", unfinished)
	f.run("10:41")
	f.want()
	if state := f.saved(); state.Done["alert:2026-11-13:release-failed"] != "sent" || state.Done["alert:2026-11-13:release-failed-recovery"] != "sent" {
		t.Fatalf("state=%+v", state)
	}
	// The next trading day the same kind is news again; an alert that states
	// no severity is judged by its status.
	f.day = "2026-11-16"
	f.alert("10:00:00", "session", "failed", nil)
	f.run("10:01")
	f.want("【台指期】10:00 盤中檢查失敗。")
}

func TestLineNotifyBoundsTheEventsOfOneMessageAndSkipsStaleOnes(t *testing.T) {
	f := newLineFixture(t)
	f.connect("08:00")
	f.alert("08:16:00", "premarket", "ready", map[string]any{"severity": "info", "category": "none"})
	f.run("08:35")
	for i := 1; i <= lineNotifyEventLimit+2; i++ {
		f.alert(fmt.Sprintf("10:%02d:00", i), fmt.Sprintf("kind%02d", i), "failed", nil)
	}
	f.run("10:30")
	f.run("10:31")
	requests := f.asked()
	if len(requests) != 4 || strings.Count(requests[2].text, "\n・") != lineNotifyEventLimit || !strings.HasPrefix(requests[2].text, "【台指期】狀態通知（10 件）\n・10:01 警示 kind01／failed\n") || requests[3].text != "【台指期】狀態通知（2 件）\n・10:11 警示 kind11／failed\n・10:12 警示 kind12／failed" {
		t.Fatalf("requests=%+v", requests)
	}
	// An alert the notifier could not tell for hours (LINE was down, the
	// host was off) is old news: it is left to the evening report.
	f.alert("11:00:00", "session", "failed", nil)
	f.run("17:01")
	f.run("17:02")
	if got := f.asked(); len(got) != 5 || !strings.HasPrefix(got[4].text, "【台指期】11/13 收盤報告\n") || !strings.Contains(got[4].text, "、盤中檢查失敗。\n") {
		t.Fatalf("a stale alert must appear only in the evening report: %+v", got[4:])
	}
}

func TestLineNotifyAnnouncesAGateOnlyWhenItStays(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	// A safety close creates the Gate and removes it once the account is
	// verified: a Gate seen by one check only was never a lock to act on.
	f.lock(true)
	f.run("10:01")
	f.lock(false)
	f.run("10:02")
	f.want()
	f.lock(true)
	f.run("10:03")
	f.want()
	f.run("10:04")
	f.want("【台指期】10:04 安全鎖鎖上了，Paper 暫停，解鎖後才會恢復。")
	f.run("10:05")
	f.want()
	// The unlock is told at once, with whether the schedule is back.
	f.tick = lineUnitTickOff
	f.lock(false)
	f.run("10:10")
	f.want("【台指期】10:10 安全鎖解開了，排程還沒重開。")
	if state := f.saved(); state.Gate != "absent" || state.GateCount != 2 || state.Done["gate:2026-11-13:locked-1"] != "sent" || state.Done["gate:2026-11-13:unlocked-2"] != "sent" {
		t.Fatalf("state=%+v", state)
	}
	// A Gate that keeps coming and going is told a bounded number of times.
	f.tick = lineUnitTickOn
	clock := func(minute int) string { return fmt.Sprintf("11:%02d", minute) }
	minute := 0
	for cycle := 0; cycle < 2; cycle++ {
		f.lock(true)
		f.run(clock(minute))
		f.run(clock(minute + 1))
		f.lock(false)
		f.run(clock(minute + 2))
		minute += 3
	}
	f.want("【台指期】11:01 安全鎖鎖上了，Paper 暫停，解鎖後才會恢復。", "【台指期】11:02 安全鎖解開了，排程開著。", "【台指期】11:04 安全鎖鎖上了，Paper 暫停，解鎖後才會恢復。", "【台指期】11:05 安全鎖解開了，排程開著。")
	f.lock(true)
	f.run("11:10")
	f.run("11:11")
	f.lock(false)
	f.run("11:12")
	f.want()
	if state := f.saved(); state.Gate != "absent" || state.GateCount != 8 || state.Done["gate:2026-11-13:locked-7"] != "dropped_gate_limit" || state.Done["gate:2026-11-13:unlocked-8"] != "dropped_gate_limit" {
		t.Fatalf("state=%+v", state)
	}
}

func TestLineNotifyTellsTheWatchdogsTurnsOnceADay(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.watchdog = lineUnitWatchdogFailed
	f.run("10:05")
	f.want("【台指期】10:05 主機健康檢查沒過（Paper 容器、券商連線、Live 保持關閉，有一項不正常），主機每 5 分鐘會再檢查並試著修復。")
	// A check in progress says nothing new.
	f.watchdog = lineUnitWatchdogRunning
	f.run("10:10")
	f.want()
	f.watchdog = lineUnitWatchdogOK
	f.run("10:11")
	f.want("【台指期】10:11 主機健康檢查恢復正常。")
	f.watchdog = lineUnitWatchdogFailed
	f.run("10:15")
	f.watchdog = lineUnitWatchdogOK
	f.run("10:20")
	f.want()
	if state := f.saved(); state.Host != "ok" {
		t.Fatalf("the watchdog's last result must still be followed: %+v", state)
	}
	// systemd not answering is not a failure of the host.
	f.unitsDown = true
	f.run("10:25")
	f.want()
}

// systemd shows a unit it never started as inactive with the result success.
// Only a watchdog that is on its timer and has finished a run says the host
// is fine.
func TestLineNotifyReadsNoResultFromAWatchdogThatIsNotChecking(t *testing.T) {
	ready := map[string]any{"severity": "info", "category": "none"}
	const unread = "【台指期】11/13 今天要注意：主機健康檢查讀不到結果。安全鎖沒有、排程開著、盤前判斷完成。目前空手。"
	t.Run("it has not run since the host started", func(t *testing.T) {
		f := newLineFixture(t)
		f.watchdog = lineUnitWatchdogNever
		f.connect("08:00")
		if state := f.saved(); state.Host != "" {
			t.Fatalf("a watchdog that never ran gives no result to start from: %+v", state)
		}
		f.alert("08:16:00", "premarket", "ready", ready)
		f.run("08:35")
		f.want(unread)
		// Its first result is where following it starts, not news.
		f.watchdog = lineUnitWatchdogOK
		f.run("08:40")
		f.want()
		if state := f.saved(); state.Host != "ok" {
			t.Fatalf("state=%+v", state)
		}
	})
	t.Run("its timer is stopped", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		// The Owner was last told the host is fine; nothing checks it now.
		f.patrol = lineUnitPatrolOff
		f.alert("08:16:00", "premarket", "ready", ready)
		f.run("08:35")
		f.want(unread)
		if state := f.saved(); state.Host != "ok" {
			t.Fatalf("what the Owner was last told is kept: %+v", state)
		}
		// Back on its timer with the same result, there is nothing to tell.
		f.patrol = lineUnitPatrolOn
		f.run("08:40")
		f.want()
	})
	t.Run("a check in progress keeps what was last told", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.watchdog = lineUnitWatchdogRunning
		f.alert("08:16:00", "premarket", "ready", ready)
		f.run("08:35")
		f.want("【台指期】11/13 今天可以交易。安全鎖沒有、排程開著、主機檢查正常、盤前判斷完成。目前空手。")
	})
	t.Run("a check in progress with its timer stopped does not", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.watchdog, f.patrol = lineUnitWatchdogRunning, lineUnitPatrolOff
		f.alert("08:16:00", "premarket", "ready", ready)
		f.run("08:35")
		f.want(unread)
	})
}

func TestLineNotifyMorningMessageSaysWhetherPaperCanTrade(t *testing.T) {
	ready := map[string]any{"severity": "info", "category": "none"}
	t.Run("a normal day", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.alert("08:16:00", "premarket", "ready", ready)
		f.run("08:34")
		f.want()
		f.run("08:35")
		f.want("【台指期】11/13 今天可以交易。安全鎖沒有、排程開著、主機檢查正常、盤前判斷完成。目前空手。")
		f.run("08:36")
		f.want()
		if f.calendarAsked != 0 || !reflect.DeepEqual(f.read(), []string{"GET /portfolio/positions"}) {
			t.Fatalf("an accepted decision proves the trading day: calendar=%d reads=%v", f.calendarAsked, f.read())
		}
		if state := f.saved(); state.Done["morning:2026-11-13"] != "sent" || state.TradingDay["2026-11-13"] != "open" {
			t.Fatalf("state=%+v", state)
		}
	})
	t.Run("locked, paused and holding", func(t *testing.T) {
		f := newLineFixture(t)
		f.lock(true)
		f.tick = lineUnitTickOff
		f.book(`{"status":"holding","positions":[{"contracts":1,"entry_trading_date":"2026-11-10"}],"account":{"unrealized_pnl_twd":350}}`)
		f.connect("08:00")
		f.alert("08:16:00", "premarket", "fallback", map[string]any{"severity": "failure", "category": "data"})
		f.run("08:20")
		f.want("【台指期】08:16 盤前判斷改用備援結果（市場資料缺少或不能用）。")
		f.run("08:35")
		f.want("【台指期】11/13 今天不能交易：安全鎖鎖著、排程關著、盤前判斷改用備援結果。主機檢查正常。目前留倉 1 口。")
	})
	t.Run("no decision yet", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.run("08:35")
		f.run("08:44")
		f.want()
		f.run("08:45")
		f.want("【台指期】11/13 今天要注意：盤前判斷還沒有結果。安全鎖沒有、排程開著、主機檢查正常。目前空手。")
		if f.calendarAsked != 1 {
			t.Fatalf("the calendar's answer is kept for the day: asked %d times", f.calendarAsked)
		}
	})
	t.Run("the decision failed", func(t *testing.T) {
		f := newLineFixture(t)
		f.watchdog = lineUnitWatchdogRunning
		f.book("")
		f.connect("08:00")
		f.alert("08:16:00", "premarket", "failed", lineFailure("program"))
		f.run("08:20")
		f.want("【台指期】08:16 盤前判斷失敗（程式自己的問題）。")
		f.run("08:35")
		f.want("【台指期】11/13 今天要注意：主機健康檢查讀不到結果、盤前判斷失敗。安全鎖沒有、排程開著。目前部位讀不到。")
		if f.calendarAsked != 1 {
			t.Fatalf("a failed decision does not prove a trading day: asked %d times", f.calendarAsked)
		}
	})
	t.Run("the Evidence chain is invalid", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.alert("08:16:00", "premarket", "ready", ready)
		// The Runtime's record that refuses every entry until the Owner
		// repairs the data: the decision is accepted and the schedule is on,
		// yet nothing will be entered.
		invalid := f.c.recovery.evidenceInvalidPath()
		if err := os.MkdirAll(filepath.Dir(invalid), 0o700); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(invalid, []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		f.run("08:35")
		f.want("【台指期】11/13 今天不能交易：紀錄鏈無效（不會進場）。安全鎖沒有、排程開著、主機檢查正常、盤前判斷完成。目前空手。")
		f.run("14:35")
		f.want("【台指期】11/13 收盤報告\n今天沒有交易。目前空手。\n今天沒有警示。\n安全鎖沒有、排程開著。紀錄鏈無效，之後不會進場。")
	})
	t.Run("a tick's market-closed note does not close the day", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.alert("08:20:00", "market-closed", "closed", map[string]any{"severity": "info", "category": "none"})
		f.run("08:45")
		f.want("【台指期】11/13 今天要注意：盤前判斷還沒有結果。安全鎖沒有、排程開著、主機檢查正常。目前空手。")
		if state := f.saved(); f.calendarAsked != 1 || state.TradingDay[lineTestDay] != "open" {
			t.Fatalf("only the calendar says whether the exchange is open: asked=%d state=%+v", f.calendarAsked, state)
		}
	})
	t.Run("a closed answer is kept only when it came back within the day session", func(t *testing.T) {
		for name, c := range map[string]struct {
			delay time.Duration
			kept  string
		}{"in time": {0, "closed"}, "after 15:00": {30 * time.Second, ""}} {
			t.Run(name, func(t *testing.T) {
				f := newLineFixture(t)
				f.calendar = lineCalendarClosed
				f.connect("10:00")
				// The calendar resolves the day session until 14:59 only; a
				// slow answer to the last check may already be the next
				// session's "closed".
				f.calendarDelay = c.delay
				f.run("14:59")
				f.want()
				if state := f.saved(); f.calendarAsked != 1 || state.TradingDay[lineTestDay] != c.kept {
					t.Fatalf("asked=%d state=%+v", f.calendarAsked, state)
				}
			})
		}
	})
	t.Run("a holiday", func(t *testing.T) {
		f := newLineFixture(t)
		f.calendar = lineCalendarClosed
		f.connect("08:00")
		f.run("08:35")
		f.run("08:50")
		f.run("14:40")
		f.run("16:10")
		f.want()
		if state := f.saved(); f.calendarAsked != 1 || state.TradingDay["2026-11-13"] != "closed" {
			t.Fatalf("asked=%d state=%+v", f.calendarAsked, state)
		}
	})
	t.Run("the calendar cannot be read on a weekday", func(t *testing.T) {
		for name, calendar := range map[string]string{"command failed": "", "calendar ended before today": lineCalendarExpired, "not an answer": "starting up"} {
			t.Run(name, func(t *testing.T) {
				f := newLineFixture(t)
				f.calendar = calendar
				f.connect("08:00")
				f.run("08:35")
				f.want()
				f.run("08:45")
				f.want("【台指期】11/13 今天要注意：盤前判斷還沒有結果、行事曆讀不到，不確定今天是不是交易日。安全鎖沒有、排程開著、主機檢查正常。目前空手。")
				f.run("08:46")
				f.run("09:00")
				if f.calendarAsked != 2 {
					t.Fatalf("the calendar is asked only while a message waits for it: %d", f.calendarAsked)
				}
				// Without a proven trading day there is no closing report.
				f.run("14:36")
				f.run("16:10")
				f.want()
			})
		}
	})
	t.Run("a weekend", func(t *testing.T) {
		for name, calendar := range map[string]string{"closed": lineCalendarClosed, "unreadable": ""} {
			t.Run(name, func(t *testing.T) {
				f := newLineFixture(t)
				f.day = "2026-11-14"
				f.calendar = calendar
				f.connect("08:00")
				f.run("08:35")
				f.run("08:45")
				f.run("14:36")
				f.want()
			})
		}
	})
}

func TestLineNotifyEveningReportTellsTheDaysResult(t *testing.T) {
	ready := map[string]any{"severity": "info", "category": "none"}
	morning := func(f *lineFixture) {
		f.t.Helper()
		f.connect("08:00")
		f.alert("08:16:00", "premarket", "ready", ready)
		f.run("08:35")
		f.want("【台指期】11/13 今天可以交易。安全鎖沒有、排程開著、主機檢查正常、盤前判斷完成。目前空手。")
		f.forgetReads()
	}
	t.Run("a day without trades", func(t *testing.T) {
		f := newLineFixture(t)
		morning(f)
		f.run("14:34")
		f.want()
		f.run("14:35")
		f.want("【台指期】11/13 收盤報告\n今天沒有交易。目前空手。\n今天沒有警示。\n安全鎖沒有、排程開著。")
		f.run("14:36")
		f.run("22:59")
		f.want()
		if !reflect.DeepEqual(f.read(), []string{"GET /history/performance?range=custom&from=2026-11-13&to=2026-11-13", "GET /portfolio/positions"}) {
			t.Fatalf("reads=%v", f.read())
		}
	})
	t.Run("trades, a lot carried and what went wrong", func(t *testing.T) {
		f := newLineFixture(t)
		morning(f)
		f.alert("09:01:38", "session", "failed", lineFailure("program"))
		f.run("09:40")
		f.alert("10:15:00", "broker", "flat-poll", map[string]any{"severity": "attention", "category": "external"})
		f.alert("11:15:00", "broker", "flat-open", map[string]any{"severity": "attention", "category": "external"})
		f.watchdog = lineUnitWatchdogFailed
		f.run("11:20")
		f.lock(true)
		f.run("13:20")
		f.run("13:21")
		f.tick = lineUnitTickOff
		f.want("【台指期】09:01 盤中檢查失敗（程式自己的問題）。", "【台指期】11:20 主機健康檢查沒過（Paper 容器、券商連線、Live 保持關閉，有一項不正常），主機每 5 分鐘會再檢查並試著修復。", "【台指期】13:21 安全鎖鎖上了，Paper 暫停，解鎖後才會恢復。")
		f.results(`{"daily":[{"trading_date":"2026-11-13","net_realized_pnl_twd":-1234.4,"verified_trades":2}]}`)
		f.book(`{"status":"holding","positions":[{"contracts":1,"entry_trading_date":"2026-11-13"},{"contracts":1,"entry_trading_date":"2026-11-10"}],"account":{"unrealized_pnl_twd":1500}}`)
		f.run("14:35")
		f.want("【台指期】11/13 收盤報告\n今天平倉 2 筆，淨損益 -1,234 元。今天新進場 1 口。目前留倉 2 口（未實現 +1,500 元）。\n今天的警示：盤中檢查失敗、連不上永豐（空手，略過） ×2、安全鎖鎖上過、主機健康檢查沒過。\n安全鎖鎖著、排程關著。主機健康檢查現在沒過。")
	})
	t.Run("the books are not closed yet", func(t *testing.T) {
		f := newLineFixture(t)
		morning(f)
		f.results(lineBooksOpen)
		f.run("14:35")
		f.run("15:04")
		f.want()
		f.run("15:05")
		f.want("【台指期】11/13 收盤報告\n今天的損益帳還沒結出來。目前空手。\n今天沒有警示。\n安全鎖沒有、排程開著。")
	})
	t.Run("the books close while it waits", func(t *testing.T) {
		f := newLineFixture(t)
		morning(f)
		f.results("")
		f.run("14:35")
		f.want()
		f.results(`{"daily":[{"trading_date":"2026-11-13","net_realized_pnl_twd":2350,"verified_trades":1}]}`)
		f.run("14:47")
		f.want("【台指期】11/13 收盤報告\n今天平倉 1 筆，淨損益 +2,350 元。目前空手。\n今天沒有警示。\n安全鎖沒有、排程開著。")
	})
	t.Run("a release switch is under way", func(t *testing.T) {
		for _, pending := range []string{"paper-switch.pending.json", "host-control-install.pending.json"} {
			t.Run(pending, func(t *testing.T) {
				f := newLineFixture(t)
				morning(f)
				if err := os.WriteFile(filepath.Join(f.state, pending), []byte("{}\n"), 0o600); err != nil {
					t.Fatal(err)
				}
				f.run("14:40")
				f.run("15:59")
				f.want()
				f.run("16:00")
				f.want("【台指期】11/13 收盤報告\n今天沒有交易。目前空手。\n今天沒有警示。\n安全鎖沒有、排程開著。換版還在進行中。")
			})
		}
	})
	t.Run("the switch finishes first", func(t *testing.T) {
		f := newLineFixture(t)
		morning(f)
		pending := filepath.Join(f.state, "paper-switch.pending.json")
		if err := os.WriteFile(pending, []byte("{}\n"), 0o600); err != nil {
			t.Fatal(err)
		}
		f.run("14:40")
		f.want()
		if err := os.Remove(pending); err != nil {
			t.Fatal(err)
		}
		f.run("14:52")
		f.want("【台指期】11/13 收盤報告\n今天沒有交易。目前空手。\n今天沒有警示。\n安全鎖沒有、排程開著。")
	})
}

func TestLineNotifyKeepsTheDailyAndMonthlyLimits(t *testing.T) {
	ready := map[string]any{"severity": "info", "category": "none"}
	t.Run("twenty a day", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.seed(func(state *lineNotifyState) { state.DaySent = lineNotifyDailyLimit })
		f.alert("10:04:30", "session", "failed", nil)
		result := f.run("10:05")
		f.run("10:06")
		f.want()
		if state := f.saved(); result["sent"] != 0 || result["dropped"] != 1 || result["day_limit"] != 20 || state.Done["alert:2026-11-13:session-failed"] != "dropped_day_limit" {
			t.Fatalf("result=%v state=%+v", result, state)
		}
		// A new day starts a new count.
		f.day = "2026-11-16"
		f.alert("10:00:00", "session", "failed", nil)
		f.run("10:01")
		f.want("【台指期】10:00 盤中檢查失敗。")
		if state := f.saved(); state.DaySent != 1 || state.Day != "2026-11-16" || state.Done["alert:2026-11-13:session-failed"] != "" {
			t.Fatalf("state=%+v", state)
		}
	})
	// A message LINE may already have taken used its place in the count then:
	// its retry is not stopped by the limit it filled, and it is not counted
	// a second time.
	t.Run("an unconfirmed message keeps its place in the count", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.seed(func(state *lineNotifyState) { state.DaySent = lineNotifyDailyLimit - 1 })
		f.alert("10:04:30", "session", "failed", nil)
		f.answer(lineTestHangUp)
		f.run("10:05")
		if state := f.saved(); state.DaySent != lineNotifyDailyLimit || !state.Unsure[lineBatchKey([]string{"alert:2026-11-13:session-failed"})] {
			t.Fatalf("state=%+v", state)
		}
		f.run("10:06")
		f.want("【台指期】10:04 盤中檢查失敗。")
		if state := f.saved(); state.DaySent != lineNotifyDailyLimit || state.Done["alert:2026-11-13:session-failed"] != "sent" || len(state.Unsure) != 0 {
			t.Fatalf("state=%+v", state)
		}
		// The day is full for anything new.
		f.alert("10:06:30", "eod", "failed", nil)
		f.run("10:07")
		f.want()
		if state := f.saved(); state.Done["alert:2026-11-13:eod-failed"] != "dropped_day_limit" {
			t.Fatalf("state=%+v", state)
		}
	})
	t.Run("the two daily messages stop first", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.seed(func(state *lineNotifyState) { state.MonthSent = lineNotifyMonthlyRoutineLimit })
		f.alert("08:16:00", "premarket", "ready", ready)
		f.alert("08:30:00", "eod", "failed", lineFailure("external"))
		result := f.run("08:35")
		f.want("【台指期】08:30 安全收盤沒有完成，需要處理（券商或資料來源的問題）。")
		if state := f.saved(); result["sent"] != 1 || result["dropped"] != 1 || state.MonthSent != lineNotifyMonthlyRoutineLimit+1 || state.Done["morning:2026-11-13"] != "dropped_month_routine_limit" {
			t.Fatalf("result=%v state=%+v", result, state)
		}
		f.run("08:36")
		f.run("14:35")
		f.want()
		if state := f.saved(); state.Done["evening:2026-11-13"] != "dropped_month_routine_limit" {
			t.Fatalf("state=%+v", state)
		}
	})
	t.Run("everything stops at the month's limit", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.seed(func(state *lineNotifyState) { state.MonthSent = lineNotifyMonthlyTotalLimit })
		f.alert("10:04:30", "eod", "failed", nil)
		result := f.run("10:05")
		f.want()
		if state := f.saved(); result["dropped"] != 1 || result["month_limit"] != 80 || result["month_routine_limit"] != 60 || state.Done["alert:2026-11-13:eod-failed"] != "dropped_month_limit" {
			t.Fatalf("result=%v state=%+v", result, state)
		}
		// The Owner's own test is a message like any other.
		f.at("10:06")
		if result, err := f.c.LineNotify(context.Background(), "test"); err != nil || result["sent"] != 0 || result["dropped"] != 1 {
			t.Fatalf("result=%v err=%v", result, err)
		}
		f.want()
	})
	t.Run("a new month starts a new count", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.seed(func(state *lineNotifyState) { state.Month, state.MonthSent = "2026-10", lineNotifyMonthlyTotalLimit })
		f.alert("10:04:30", "eod", "failed", nil)
		f.run("10:05")
		f.want("【台指期】10:04 安全收盤沒有完成，需要處理。")
		if state := f.saved(); state.Month != "2026-11" || state.MonthSent != 1 {
			t.Fatalf("state=%+v", state)
		}
	})
}

func TestLineNotifySendFailureIsRetriedThenGivenUpAndNeverAnError(t *testing.T) {
	for _, c := range []struct {
		name    string
		answers []int
		// codes are what each of the three runs reports.
		codes   []string
		outcome string
		// counted is what the given-up message adds to the day's and the
		// month's count: one when LINE may have taken it all the same.
		counted int
	}{
		{"LINE's server fails", []int{500, 502, 503}, []string{"line_server_error", "line_server_error", "line_server_error"}, "dropped_send_unknown", 1},
		{"LINE takes the request and never answers", []int{lineTestHangUp, lineTestHangUp, lineTestHangUp}, []string{"line_no_answer", "line_no_answer", "line_no_answer"}, "dropped_send_unknown", 1},
		{"no answer once, then refused", []int{lineTestHangUp, 401, 400}, []string{"line_no_answer", "line_unauthorized", "line_request_rejected"}, "dropped_send_unknown", 1},
		{"LINE refuses the token", []int{401, 403, 401}, []string{"line_unauthorized", "line_unauthorized", "line_unauthorized"}, "dropped_send_failed", 0},
		{"LINE says the allowance is used up", []int{429, 429, 429}, []string{"line_limit_reached", "line_limit_reached", "line_limit_reached"}, "dropped_send_failed", 0},
	} {
		t.Run(c.name, func(t *testing.T) {
			f := newLineFixture(t)
			f.connect("09:40")
			f.alert("10:04:30", "session", "failed", nil)
			f.answer(c.answers...)
			for i, clock := range []string{"10:05", "10:06", "10:07"} {
				result := f.run(clock)
				dropped := 0
				if i == 2 {
					dropped = 1
				}
				if result["status"] != "ran" || result["sent"] != 0 || result["dropped"] != dropped || result["send_error"] != c.codes[i] || result["last_send_error"] != c.codes[i] || result["day_sent"] != 1+c.counted {
					t.Fatalf("%s: result=%v", clock, result)
				}
			}
			f.run("10:08")
			f.want()
			requests := f.asked()
			if len(requests) != 4 || requests[1].retryKey != requests[2].retryKey || requests[2].retryKey != requests[3].retryKey || requests[1].text != requests[2].text || requests[1].text != requests[3].text || requests[1].retryKey == requests[0].retryKey {
				t.Fatalf("every retry must carry the same message under the same retry key: %+v", requests)
			}
			if !regexp.MustCompile(`^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$`).MatchString(requests[1].retryKey) {
				t.Fatalf("retry key %q is not a UUID", requests[1].retryKey)
			}
			if state := f.saved(); state.Done["alert:2026-11-13:session-failed"] != c.outcome || len(state.Attempts) != 0 || len(state.Unsure) != 0 || len(state.Batch) != 0 || state.BatchText != "" || state.BatchAt != "" || state.DaySent != 1+c.counted || state.MonthSent != 1+c.counted {
				t.Fatalf("state=%+v", state)
			}
			// The next success clears the recorded failure.
			f.alert("10:20:00", "eod", "failed", nil)
			if result := f.run("10:20"); result["sent"] != 1 || result["last_send_error"] != nil {
				t.Fatalf("result=%v", result)
			}
			f.want("【台指期】10:20 安全收盤沒有完成，需要處理。")
		})
	}
}

func TestLineNotifyRetriesTheSameEventsUnderTheSameKeyAndAddsLaterOnesAfter(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.alert("10:04:30", "session", "failed", nil)
	f.answer(500)
	f.run("10:05")
	key := "alert:2026-11-13:session-failed"
	name := lineBatchKey([]string{key})
	// What the message carries and says is kept until LINE confirms it. LINE
	// may have taken it, so it is counted now and not again when it goes out.
	if state := f.saved(); !reflect.DeepEqual(state.Batch, []string{key}) || state.BatchText != "【台指期】10:04 盤中檢查失敗。" || state.BatchAt != "2026-11-13T10:05:40+08:00" || state.Attempts[name] != 1 || !state.Unsure[name] || state.Done[key] != "" || state.DaySent != 2 {
		t.Fatalf("state=%+v", state)
	}
	f.alert("10:05:50", "eod", "safe", nil)
	result := f.run("10:06")
	f.want("【台指期】10:04 盤中檢查失敗。", "【台指期】10:05 提早收盤（已確認帳戶安全）。")
	requests := f.asked()
	if result["sent"] != 2 || result["day_sent"] != 3 || len(requests) != 4 || requests[1].retryKey != requests[2].retryKey || requests[1].text != requests[2].text || requests[2].retryKey == requests[3].retryKey {
		t.Fatalf("result=%v requests=%+v", result, requests)
	}
	if state := f.saved(); len(state.Batch) != 0 || state.BatchText != "" || len(state.Attempts) != 0 || len(state.Unsure) != 0 || state.Done[key] != "sent" || state.Done["alert:2026-11-13:eod-safe"] != "sent" || state.DaySent != 3 || state.MonthSent != 3 {
		t.Fatalf("state=%+v", state)
	}
}

func TestLineNotifyTakesLinesAnswerToARepeatedRequestAsDelivered(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.alert("10:04:30", "session", "failed", nil)
	// The first attempt reached LINE but the run died before recording it:
	// the events it carried and its text are still frozen.
	key := "alert:2026-11-13:session-failed"
	name, at := lineBatchKey([]string{key}), f.when("10:04:40").Format(time.RFC3339)
	f.seed(func(state *lineNotifyState) {
		state.Batch, state.BatchText, state.BatchAt, state.Sending = []string{key}, "【台指期】10:04 盤中檢查失敗。", at, name
	})
	f.answer(http.StatusConflict)
	result := f.run("10:05")
	f.run("10:06")
	f.want()
	requests := f.asked()
	if state := f.saved(); result["sent"] != 1 || result["send_error"] != nil || result["day_sent"] != 2 || len(requests) != 2 || requests[1].text != "【台指期】10:04 盤中檢查失敗。" || requests[1].retryKey != lineRetryKey(state.Salt, name+"@"+at) || state.Done[key] != "sent" || len(state.Batch) != 0 || state.Sending != "" {
		t.Fatalf("result=%v requests=%+v state=%+v", result, requests, state)
	}
}

// A run that is stopped after its request left cannot record LINE's answer.
// The state saved just before the request names the message, so the next run
// takes it like a send without an answer: counted once, sent again as it was
// under the same retry key, and told once it is given up.
func TestLineNotifyTakesARunStoppedMidSendAsUnconfirmed(t *testing.T) {
	const key = "gate:2026-11-13:locked-1"
	name, locked := lineBatchKey([]string{key}), "【台指期】10:01 "+lineTestLocked
	stopped := func(t *testing.T) *lineFixture {
		f := newLineFixture(t)
		f.connect("09:40")
		f.lock(true)
		f.run("10:00")
		f.dying()
		f.run("10:01")
		f.die()
		f.want(locked)
		if state := f.saved(); state.Sending != name || !reflect.DeepEqual(state.Batch, []string{key}) || state.BatchText != locked || len(state.Unsure) != 0 || len(state.Attempts) != 0 || state.DaySent != 1 || state.Gate != "absent" {
			t.Fatalf("what the stopped run left: %+v", state)
		}
		return f
	}
	t.Run("a notice of what happened", func(t *testing.T) {
		f := stopped(t)
		f.reach(false)
		result := f.run("10:02")
		if state := f.saved(); result["day_sent"] != 2 || state.Sending != "" || !state.Unsure[name] || state.Attempts[name] != 1 || state.MonthSent != 2 || state.Gate != "absent" {
			t.Fatalf("result=%v state=%+v", result, state)
		}
		f.reach(true)
		f.answer(http.StatusConflict)
		result = f.run("10:03")
		f.run("10:04")
		f.want()
		requests := f.asked()
		if state := f.saved(); result["sent"] != 1 || len(requests) != 3 || requests[1].retryKey != requests[2].retryKey || requests[2].text != locked || state.Done[key] != "sent" || state.Gate != "present" || state.GateCount != 1 || state.DaySent != 2 || len(state.Unsure) != 0 || len(state.Attempts) != 0 || state.Sending != "" {
			t.Fatalf("result=%v requests=%+v state=%+v", result, requests, state)
		}
	})
	t.Run("too old to send, it counts as told", func(t *testing.T) {
		f := stopped(t)
		f.reach(false)
		f.run("10:02")
		f.run("16:02")
		f.reach(true)
		f.run("16:03")
		f.want()
		if state := f.saved(); state.Done[key] != "dropped_stale" || state.Gate != "present" || state.GateCount != 1 || len(state.Batch) != 0 || len(state.Unsure) != 0 || len(state.Attempts) != 0 || state.DaySent != 2 {
			t.Fatalf("state=%+v", state)
		}
	})
	t.Run("a message that is not a notice", func(t *testing.T) {
		f := newLineFixture(t)
		f.secret(lineTokenFile, lineTestToken+"\n")
		f.secret(lineRecipientFile, lineTestRecipient+"\n")
		f.dying()
		f.run("09:40")
		f.die()
		f.want(lineTestGreeting)
		if state := f.saved(); state.Sending != "greeting:2026-11-13" || state.Greeted || state.DaySent != 0 || state.Since == "" {
			t.Fatalf("what the stopped run left: %+v", state)
		}
		f.answer(http.StatusConflict)
		result := f.run("09:41")
		f.run("09:42")
		f.want()
		requests := f.asked()
		if state := f.saved(); result["sent"] != 1 || result["day_sent"] != 1 || len(requests) != 2 || requests[0].retryKey != requests[1].retryKey || !state.Greeted || state.Done["greeting:2026-11-13"] != "sent" || state.MonthSent != 1 || len(state.Unsure) != 0 || len(state.Attempts) != 0 || state.Sending != "" {
			t.Fatalf("result=%v requests=%+v state=%+v", result, requests, state)
		}
	})
}

// A notice that waits past midnight is still the same notice: the Gate and the
// watchdog's turn it carries are not told a second time under the new day.
func TestLineNotifyTellsAStandingEventOnceAcrossMidnight(t *testing.T) {
	f := newLineFixture(t)
	f.connect("23:40")
	f.lock(true)
	f.run("23:57")
	f.watchdog = lineUnitWatchdogFailed
	f.reach(false)
	f.run("23:58")
	f.day = "2026-11-14"
	f.run("00:00")
	carried := []string{"gate:2026-11-13:locked-1", "host:2026-11-13:failed"}
	if state := f.saved(); !reflect.DeepEqual(state.Batch, carried) || state.Day != "2026-11-14" || state.Gate != "absent" || state.Host != "ok" || state.DaySent != 0 {
		t.Fatalf("state=%+v", state)
	}
	f.reach(true)
	result := f.run("00:01")
	f.want("【台指期】狀態通知（2 件）\n・23:58 " + strings.TrimSuffix(lineTestLocked, "。") + "\n・23:58 主機健康檢查沒過（Paper 容器、券商連線、Live 保持關閉，有一項不正常），主機每 5 分鐘會再檢查並試著修復")
	if state := f.saved(); result["sent"] != 1 || state.Gate != "present" || state.Host != "failed" || state.GateCount != 1 || state.DaySent != 1 || state.Done[carried[0]] != "sent" || state.Done[carried[1]] != "sent" || len(state.Batch) != 0 {
		t.Fatalf("result=%v state=%+v", result, state)
	}
	f.run("00:02")
	f.run("00:03")
	f.want()
	// What changes after it is news again, under the new day.
	f.lock(false)
	f.watchdog = lineUnitWatchdogOK
	f.run("00:04")
	f.want("【台指期】狀態通知（2 件）\n・00:04 安全鎖解開了，排程開著\n・00:04 主機健康檢查恢復正常")
	if state := f.saved(); state.Done["gate:2026-11-14:unlocked-2"] != "sent" || state.Done["host:2026-11-14:ok"] != "sent" || state.DaySent != 2 {
		t.Fatalf("state=%+v", state)
	}
}

// One retry key carries one text. A notice that a disconnection drops after
// LINE may have taken it leaves its key behind at LINE; the same turn told
// later is another message, and under the old key LINE would answer that it
// already has it and deliver nothing.
func TestLineNotifyGivesALaterNoticeOfTheSameTurnItsOwnRetryKey(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.lock(true)
	f.run("10:00")
	f.answer(lineTestHangUp)
	f.run("10:01")
	if err := os.Remove(filepath.Join(f.secrets, lineTokenFile)); err != nil {
		t.Fatal(err)
	}
	for minute := 2; minute < 2+lineNotifyDisconnectRuns; minute++ {
		f.run(fmt.Sprintf("10:%02d", minute))
	}
	f.lock(false)
	f.secret(lineTokenFile, lineTestToken)
	f.run("10:12")
	f.lock(true)
	f.run("10:13")
	f.run("10:14")
	f.want("【台指期】10:14 " + lineTestLocked)
	requests := f.asked()
	if state := f.saved(); len(requests) != 3 || requests[1].text != "【台指期】10:01 "+lineTestLocked || requests[1].retryKey == requests[2].retryKey || state.Done["gate:2026-11-13:locked-1"] != "sent" || state.GateCount != 1 {
		t.Fatalf("requests=%+v state=%+v", requests, state)
	}
}

// LINE may have delivered a message whose answer was lost. It goes again as it
// was, even when what it says no longer stands, and what follows is told from
// there: an Owner who read "locked" must also read "unlocked".
func TestLineNotifySendsAnUnconfirmedMessageAgainAsItWasAndFollowsItUp(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.lock(true)
	f.run("10:01")
	f.answer(lineTestHangUp)
	f.run("10:02")
	locked := "【台指期】10:02 " + lineTestLocked
	if state := f.saved(); !reflect.DeepEqual(state.Batch, []string{"gate:2026-11-13:locked-1"}) || state.BatchText != locked || state.Gate != "absent" {
		t.Fatalf("state=%+v", state)
	}
	// While it waits the state file holds that one text, and still neither
	// the token nor the recipient.
	kept, err := os.ReadFile(lineNotifyStatePath(f.c.cfg))
	if err != nil || !strings.Contains(string(kept), lineTestLocked) || strings.Contains(string(kept), lineTestToken) || strings.Contains(string(kept), lineTestRecipient) || strings.Contains(string(kept), "Bearer") {
		t.Fatalf("state file: %s %v", kept, err)
	}
	// The Gate went away before LINE answered.
	f.lock(false)
	f.run("10:03")
	f.want(locked)
	if state := f.saved(); len(state.Batch) != 0 || state.BatchText != "" || state.BatchAt != "" || len(state.Attempts) != 0 || state.Gate != "present" || state.GateCount != 1 || state.Done["gate:2026-11-13:locked-1"] != "sent" {
		t.Fatalf("state=%+v", state)
	}
	f.run("10:04")
	f.want("【台指期】10:04 安全鎖解開了，排程開著。")
	f.run("10:05")
	f.want()
	requests := f.asked()
	if state := f.saved(); len(requests) != 4 || requests[1].retryKey != requests[2].retryKey || requests[1].text != requests[2].text || state.Gate != "absent" || state.GateCount != 2 || state.DaySent != 3 {
		t.Fatalf("requests=%+v state=%+v", requests, state)
	}
	if kept, err = os.ReadFile(lineNotifyStatePath(f.c.cfg)); err != nil || strings.Contains(string(kept), "安全鎖") {
		t.Fatalf("a confirmed message's text must leave the state file: %s %v", kept, err)
	}
}

// A push that fails before a byte is sent reached nobody. It uses up nothing
// and is not given up after three tries: the host's network being down is when
// a lock is most likely, and the Owner is told once LINE can be reached again.
func TestLineNotifyWaitsWhileLineCannotBeReached(t *testing.T) {
	t.Run("a lock is told when LINE is back", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.lock(true)
		f.run("10:01")
		f.reach(false)
		for _, clock := range []string{"10:02", "10:03", "10:04", "10:05", "10:06"} {
			if result := f.run(clock); result["status"] != "ran" || result["sent"] != 0 || result["dropped"] != 0 || result["send_error"] != "line_unreachable" || result["last_send_error"] != "line_unreachable" || result["day_sent"] != 1 {
				t.Fatalf("%s: result=%v", clock, result)
			}
		}
		locked := "【台指期】10:02 " + lineTestLocked
		if state := f.saved(); !reflect.DeepEqual(state.Batch, []string{"gate:2026-11-13:locked-1"}) || state.BatchText != locked || len(state.Attempts) != 0 || len(state.Unsure) != 0 || len(state.Done) != 1 || state.Gate != "absent" || state.MonthSent != 1 {
			t.Fatalf("state=%+v", state)
		}
		f.reach(true)
		result := f.run("10:07")
		f.want(locked)
		if state := f.saved(); result["sent"] != 1 || result["send_error"] != nil || result["last_send_error"] != nil || state.Gate != "present" || len(state.Batch) != 0 || state.DaySent != 2 {
			t.Fatalf("result=%v state=%+v", result, state)
		}
	})
	t.Run("the morning message waits within its hours", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("08:00")
		f.alert("08:16:00", "premarket", "ready", map[string]any{"severity": "info", "category": "none"})
		f.reach(false)
		for _, clock := range []string{"08:35", "08:36", "08:37", "08:38"} {
			f.run(clock)
		}
		if state := f.saved(); state.Done["morning:2026-11-13"] != "" || len(state.Attempts) != 0 || state.DaySent != 1 {
			t.Fatalf("state=%+v", state)
		}
		f.reach(true)
		f.run("08:39")
		f.want("【台指期】11/13 今天可以交易。安全鎖沒有、排程開著、主機檢查正常、盤前判斷完成。目前空手。")
	})
	t.Run("after six hours an alert is old news and a Gate that stands is told afresh", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.lock(true)
		f.run("10:01")
		f.alert("10:01:50", "session", "failed", nil)
		f.reach(false)
		f.run("10:02")
		if state := f.saved(); !reflect.DeepEqual(state.Batch, []string{"alert:2026-11-13:session-failed", "gate:2026-11-13:locked-1"}) || state.BatchText != "【台指期】狀態通知（2 件）\n・10:01 盤中檢查失敗\n・10:02 "+strings.TrimSuffix(lineTestLocked, "。") {
			t.Fatalf("state=%+v", state)
		}
		f.run("16:02")
		if state := f.saved(); state.BatchAt != "2026-11-13T10:02:40+08:00" || len(state.Done) != 1 {
			t.Fatalf("six hours exactly is still news: %+v", state)
		}
		f.run("16:03")
		later := "【台指期】16:03 " + lineTestLocked
		if state := f.saved(); state.Done["alert:2026-11-13:session-failed"] != "dropped_stale" || state.Done["gate:2026-11-13:locked-1"] != "" || !reflect.DeepEqual(state.Batch, []string{"gate:2026-11-13:locked-1"}) || state.BatchText != later || state.Gate != "absent" || state.GateCount != 0 {
			t.Fatalf("state=%+v", state)
		}
		f.reach(true)
		f.run("16:04")
		f.want(later)
		f.run("16:05")
		f.want()
		if state := f.saved(); state.Gate != "present" || state.GateCount != 1 || state.Done["gate:2026-11-13:locked-1"] != "sent" || state.DaySent != 2 {
			t.Fatalf("state=%+v", state)
		}
	})
	t.Run("what LINE may have taken counts as told once it is too old to send", func(t *testing.T) {
		f := newLineFixture(t)
		f.connect("09:40")
		f.lock(true)
		f.run("10:01")
		f.answer(lineTestHangUp)
		f.run("10:02")
		f.reach(false)
		f.run("10:03")
		f.run("16:03")
		f.reach(true)
		f.run("16:04")
		f.want()
		if state := f.saved(); state.Done["gate:2026-11-13:locked-1"] != "dropped_stale" || state.Gate != "present" || state.GateCount != 1 || len(state.Batch) != 0 || len(state.Attempts) != 0 || len(state.Unsure) != 0 || state.DaySent != 2 {
			t.Fatalf("state=%+v", state)
		}
		// The unlock is news from there.
		f.lock(false)
		f.run("16:05")
		f.want("【台指期】16:05 安全鎖解開了，排程開著。")
	})
}

func TestLinePushClassifiesEveryAnswerWithoutFollowingARedirect(t *testing.T) {
	f := newLineFixture(t)
	credentials := lineCredentials{token: lineTestToken, recipient: lineTestRecipient}
	for status, want := range map[int]string{200: "", 409: "", 400: "line_request_rejected", 401: "line_unauthorized", 403: "line_unauthorized", 429: "line_limit_reached", 500: "line_server_error", 503: "line_server_error", 302: "line_unexpected_status", 404: "line_unexpected_status", lineTestHangUp: "line_no_answer"} {
		f.answer(status)
		if got := linePush(context.Background(), f.c.cfg, credentials, "retry-key", "【台指期】測試"); got != want {
			t.Fatalf("HTTP %d = %q, want %q", status, got, want)
		}
	}
	if requests := f.asked(); len(requests) != 11 || f.rejected() != 0 {
		t.Fatalf("requests=%d malformed=%d", len(requests), f.rejected())
	}
	// Only a failure that says nothing about delivery leaves it open.
	for code, unknown := range map[string]bool{"line_no_answer": true, "line_server_error": true, "line_unreachable": false, "line_unauthorized": false, "line_limit_reached": false, "line_request_rejected": false, "line_unexpected_status": false} {
		if lineUnknownResult(code) != unknown {
			t.Fatalf("lineUnknownResult(%s) = %v", code, !unknown)
		}
	}
	// A wrong token or recipient is refused by the fixture like LINE would.
	if got := linePush(context.Background(), f.c.cfg, lineCredentials{token: "other", recipient: lineTestRecipient}, "retry-key", "x"); got != "line_request_rejected" || f.rejected() != 1 {
		t.Fatalf("got %q malformed=%d", got, f.rejected())
	}
	// A redirect is an answer, never somewhere else to carry the token to.
	elsewhere := 0
	other := httptest.NewServer(http.HandlerFunc(func(http.ResponseWriter, *http.Request) { elsewhere++ }))
	defer other.Close()
	redirect := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		http.Redirect(writer, request, other.URL+"/v2/bot/message/push", http.StatusTemporaryRedirect)
	}))
	defer redirect.Close()
	cfg := f.c.cfg
	cfg.Configuration = map[string]string{"line_push_endpoint": redirect.URL + "/v2/bot/message/push"}
	if got := linePush(context.Background(), cfg, credentials, "retry-key", "x"); got != "line_unexpected_status" || elsewhere != 0 {
		t.Fatalf("got %q, %d requests followed the redirect", got, elsewhere)
	}
	cfg.Configuration = map[string]string{"line_push_endpoint": "http://127.0.0.1:1/v2/bot/message/push"}
	if got := linePush(context.Background(), cfg, credentials, "retry-key", "x"); got != "line_unreachable" {
		t.Fatalf("got %q", got)
	}
	cancelled, cancel := context.WithCancel(context.Background())
	cancel()
	if got := linePush(cancelled, f.c.cfg, credentials, "retry-key", "x"); got != "line_unreachable" {
		t.Fatalf("got %q", got)
	}
	// The client itself: no proxy from the environment (a loopback fixture
	// cannot show that, the environment's proxy never applies to it), a new
	// connection for every push, and a redirect left unfollowed.
	client := lineClient()
	transport, ok := client.Transport.(*http.Transport)
	if !ok || transport.Proxy != nil || !transport.DisableKeepAlives || transport.ResponseHeaderTimeout != lineNotifySendTimeout || client.CheckRedirect == nil || client.CheckRedirect(nil, nil) != http.ErrUseLastResponse {
		t.Fatalf("client=%+v transport=%+v", client, transport)
	}
}

func TestLineNotifySendsNothingItCannotRecord(t *testing.T) {
	f := newLineFixture(t)
	f.secret(lineTokenFile, lineTestToken)
	f.secret(lineRecipientFile, lineTestRecipient)
	// The state directory's place is taken by a file: nothing can be saved.
	if err := os.WriteFile(filepath.Join(f.state, lineNotifyDirectory), []byte("x"), 0o600); err != nil {
		t.Fatal(err)
	}
	f.alert("09:50", "session", "failed", nil)
	for _, clock := range []string{"10:00", "10:01"} {
		f.at(clock)
		result, err := f.c.LineNotify(context.Background(), "run")
		if !isFailure(err, "line_notify_state_write_failed") || result["state_reset"] != true {
			t.Fatalf("result=%v err=%v", result, err)
		}
	}
	if requests := f.asked(); len(requests) != 0 {
		t.Fatalf("a greeting that cannot be recorded would be sent every minute: %+v", requests)
	}
	if status := lineNotifyStatus(f.c.cfg); status["status"] != "state_unreadable" {
		t.Fatalf("status=%v", status)
	}
}

func TestLineNotifyTouchesNothingOfTradingAndKeepsTheLineValuesToItself(t *testing.T) {
	f := newLineFixture(t)
	f.lock(true)
	results := []map[string]any{f.run("07:59")}
	f.secret(lineTokenFile, lineTestToken+"\n")
	f.secret(lineRecipientFile, lineTestRecipient+"\n")
	f.alert("08:16:00", "premarket", "ready", map[string]any{"severity": "info", "category": "none"})
	f.alert("09:01:38", "session", "failed", lineFailure("program"))
	f.answer(200, 500, 401)
	for _, clock := range []string{"08:00", "08:35", "09:02", "09:03", "09:04", "14:35"} {
		results = append(results, f.run(clock))
	}
	f.at("14:36")
	for _, mode := range []string{"test", "status"} {
		result, err := f.c.LineNotify(context.Background(), mode)
		if err != nil {
			t.Fatal(err)
		}
		results = append(results, result)
	}
	results = append(results, lineNotifyStatus(f.c.cfg))
	if delivered := len(f.asked()); delivered != 7 {
		t.Fatalf("the day's messages did not go out: %d requests", delivered)
	}
	// Only its own lock, and only the two reads: no trading lock, no Broker,
	// no Status, nothing that could delay or change a trading terminal.
	for i, path := range f.locks.paths {
		if path != filepath.Join(f.state, lineNotifyLockName) {
			t.Fatalf("lock %d is %s", i, path)
		}
	}
	for _, command := range f.commands {
		if command != lineTestUnits && command != lineTestCalendar {
			t.Fatalf("command %q", command)
		}
	}
	if !recoveryExists(f.gate) {
		t.Fatal("the Gate is the Owner's and the Runtime's, never the notifier's")
	}
	if names, err := alertFiles(filepath.Join(f.state, alertsDirectory)); err != nil || len(names) != 2 {
		t.Fatalf("the alert spool must stay as recorded: %v %v", names, err)
	}
	// Nothing the notifier keeps or prints holds the token, the recipient or
	// a message.
	printed, err := json.Marshal(results)
	if err != nil {
		t.Fatal(err)
	}
	kept, err := os.ReadFile(lineNotifyStatePath(f.c.cfg))
	if err != nil {
		t.Fatal(err)
	}
	for _, private := range []string{lineTestToken, lineTestRecipient, lineTestToken[:12], lineTestRecipient[:12], "台指期", "安全鎖", "Bearer"} {
		if strings.Contains(string(printed), private) || strings.Contains(string(kept), private) {
			t.Fatalf("%q reached the notifier's output or state:\n%s\n%s", private, printed, kept)
		}
	}
	info, err := os.Stat(lineNotifyStatePath(f.c.cfg))
	if err != nil || info.Mode().Perm() != 0o600 {
		t.Fatalf("state file mode %v %v", info, err)
	}
	// The host's quiet check refuses any state entry named like a pending
	// operation; the notifier leaves only its directory behind.
	entries, err := os.ReadDir(f.state)
	if err != nil {
		t.Fatal(err)
	}
	names := []string{}
	for _, entry := range entries {
		names = append(names, entry.Name())
	}
	if !reflect.DeepEqual(names, []string{"RECOVERY_REQUIRES_RECONCILIATION", alertsDirectory, lineNotifyDirectory}) {
		t.Fatalf("state directory: %v", names)
	}
	if left, err := os.ReadDir(filepath.Join(f.state, lineNotifyDirectory)); err != nil || len(left) != 1 || left[0].Name() != lineNotifyStateName {
		t.Fatalf("notifier directory: %v %v", left, err)
	}
}

func TestLineNotifyStatusTestAndBusyModes(t *testing.T) {
	f := newLineFixture(t)
	if status := lineNotifyStatus(f.c.cfg); !reflect.DeepEqual(status, map[string]any{"status": "never_ran"}) {
		t.Fatalf("status=%v", status)
	}
	// Status only looks: no lock, no command, no message, no state file.
	result, err := f.c.LineNotify(context.Background(), "status")
	if err != nil || result["status"] != "observed" || result["ready"] != false || result["configured"] != false || result["transaction_authority"] != false || result["live_effect"] != "none" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if len(f.locks.paths) != 0 || len(f.commands) != 0 || len(f.asked()) != 0 || recoveryExists(lineNotifyStatePath(f.c.cfg)) {
		t.Fatal("status must not change or send anything")
	}
	// The Owner's test without the files says so; with them it sends one
	// message and waits for a check in progress instead of skipping.
	if result, err = f.c.LineNotify(context.Background(), "test"); err != nil || result["status"] != "not_configured" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	f.secret(lineTokenFile, lineTestToken)
	f.secret(lineRecipientFile, lineTestRecipient)
	f.at("10:00")
	if result, err = f.c.LineNotify(context.Background(), "test"); err != nil || result["status"] != "ran" || result["sent"] != 1 || result["mode"] != "test" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	f.want("【台指期】測試訊息：台指期主機可以發 LINE 通知。")
	if len(f.commands) != 0 || !reflect.DeepEqual(f.locks.waits, []time.Duration{30 * time.Second, 30 * time.Second}) {
		t.Fatalf("commands=%v waits=%v", f.commands, f.locks.waits)
	}
	// The test did not use up the connection's greeting.
	f.run("10:01")
	f.want(lineTestGreeting)
	if f.locks.waits[2] != 0 {
		t.Fatalf("the minute check never waits for another run: %v", f.locks.waits)
	}
	result, err = f.c.LineNotify(context.Background(), "status")
	if err != nil || result["ready"] != true || result["configured"] != true || result["day_sent"] != 2 || result["month_sent"] != 2 || result["day"] != lineTestDay || result["month"] != "2026-11" || result["last_run"] != "2026-11-13T10:01:40+08:00" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if status := lineNotifyStatus(f.c.cfg); status["status"] != "observed" || status["configured"] != true || status["day_sent"] != 2 || status["files"] != nil {
		t.Fatalf("status=%v", status)
	}
	// Another run holds the lock, or the lock cannot be used at all: this run
	// leaves without a trace and says which of the two it was.
	before := f.saved()
	f.alert("10:02:00", "session", "failed", nil)
	for refusal, status := range map[string]string{"control_lock_busy": "busy", "control_lock_unavailable": "lock_unavailable", "control_lock_invalid": "lock_unavailable"} {
		f.locks.refuse = refusal
		if result = f.run("10:03"); result["status"] != status {
			t.Fatalf("%s: result=%v", refusal, result)
		}
		f.want()
		if after := f.saved(); !reflect.DeepEqual(before, after) {
			t.Fatalf("%s: a run without the lock changed the state: %+v", refusal, after)
		}
	}
	f.locks.refuse = ""
	// The command line takes exactly one of the three modes.
	for _, arguments := range [][]string{{"line-notify"}, {"line-notify", "run", "now"}} {
		if _, err := f.c.Execute(context.Background(), arguments); !isFailure(err, "control_arguments_invalid") {
			t.Fatalf("%v: %v", arguments, err)
		}
	}
	for _, mode := range []string{"", "send", "RUN", "status "} {
		if _, err := f.c.Execute(context.Background(), []string{"line-notify", mode}); !isFailure(err, "line_notify_arguments_invalid") {
			t.Fatalf("%q: %v", mode, err)
		}
	}
	value, err := f.c.Execute(context.Background(), []string{"line-notify", "status"})
	if executed, ok := value.(map[string]any); err != nil || !ok || executed["action"] != "line-notify" || executed["status"] != "observed" {
		t.Fatalf("value=%v err=%v", value, err)
	}
}

func TestLineNotifyStartsOverFromADamagedStateFile(t *testing.T) {
	f := newLineFixture(t)
	f.connect("09:40")
	f.alert("09:50:00", "session", "failed", nil)
	f.run("09:51")
	f.want("【台指期】09:50 盤中檢查失敗。")
	for _, damaged := range []string{"{not json", `{"line_notify_schema_version":2}`, strings.Repeat("x", lineNotifyStateBytes+1)} {
		if err := os.WriteFile(lineNotifyStatePath(f.c.cfg), []byte(damaged), 0o600); err != nil {
			t.Fatal(err)
		}
		if status := lineNotifyStatus(f.c.cfg); status["status"] != "state_unreadable" {
			t.Fatalf("status=%v", status)
		}
		// A fresh state replays nothing and says what happened in place of a
		// greeting. The month's count went with the old state, so the two
		// daily messages are over for this month.
		result := f.run("10:00")
		f.want(lineTestRecovered)
		if result["state_reset"] != true || result["month_sent"] != lineNotifyMonthlyRoutineLimit+1 || result["day_sent"] != 1 {
			t.Fatalf("result=%v", result)
		}
		if result = f.run("10:01"); result["state_reset"] != nil || result["sent"] != 0 {
			t.Fatalf("result=%v", result)
		}
		f.want()
		if state := f.saved(); state.Recovered || !state.Greeted || state.Done["greeting:2026-11-13"] != "sent" {
			t.Fatalf("state=%+v", state)
		}
	}
	// What happens from here is still told; the closing report is not sent.
	f.alert("10:05:00", "eod", "failed", nil)
	f.run("10:06")
	f.want("【台指期】10:05 安全收盤沒有完成，需要處理。")
	result := f.run("14:35")
	f.want()
	if state := f.saved(); result["dropped"] != 1 || state.Done["evening:2026-11-13"] != "dropped_month_routine_limit" || state.MonthSent != lineNotifyMonthlyRoutineLimit+2 {
		t.Fatalf("result=%v state=%+v", result, state)
	}
	// A state file that was never there is a first run: it greets, and the
	// month starts at nothing.
	fresh := newLineFixture(t)
	fresh.connect("09:40")
	if state := fresh.saved(); state.Recovered || state.MonthSent != 1 {
		t.Fatalf("state=%+v", state)
	}
}

func TestLineStateRollForgetsOldDaysAndKeepsYesterday(t *testing.T) {
	state := lineNotifyState{Month: "2026-10", MonthSent: 7, Day: "2026-10-31", DaySent: 5, GateCount: 3,
		Done:       map[string]string{"alert:2026-10-30:session-failed": "sent", "alert:2026-10-31:session-failed": "sent", "morning:2026-11-02": "sent", "not a key": "sent"},
		Attempts:   map[string]int{"events:2026-10-30:0123456789abcdef": 2, "events:2026-11-01:0123456789abcdef": 1},
		Unsure:     map[string]bool{"events:2026-10-30:0123456789abcdef": true, "morning:2026-11-01": true},
		TradingDay: map[string]string{"2026-10-31": "open", "2026-11-02": "open"}}
	now := time.Date(2026, 11, 2, 8, 0, 0, 0, paperday.Taipei())
	state.roll(now)
	want := lineNotifyState{Month: "2026-11", MonthSent: 0, Day: "2026-11-02", DaySent: 0, GateCount: 0,
		Done:       map[string]string{"morning:2026-11-02": "sent"},
		Attempts:   map[string]int{"events:2026-11-01:0123456789abcdef": 1},
		Unsure:     map[string]bool{"morning:2026-11-01": true},
		TradingDay: map[string]string{"2026-11-02": "open"}}
	if !reflect.DeepEqual(state, want) {
		t.Fatalf("state=%+v", state)
	}
	// The same day again changes nothing.
	state.DaySent, state.MonthSent = 4, 9
	state.roll(now.Add(6 * time.Hour))
	if state.DaySent != 4 || state.MonthSent != 9 {
		t.Fatalf("state=%+v", state)
	}
}

func TestLineTextsForAlertsMoneyAndUnits(t *testing.T) {
	for value, want := range map[float64]string{0: "0", 0.4: "0", -0.4: "0", 12: "+12", -999: "-999", 1000: "+1,000", -1234.5: "-1,235", 1234567.2: "+1,234,567"} {
		if got := lineMoney(value); got != want {
			t.Fatalf("lineMoney(%v) = %q, want %q", value, got, want)
		}
	}
	for _, c := range []struct {
		alert lineAlert
		want  string
	}{
		{lineAlert{component: "release", status: "failed", severity: "failure", code: "release_switch_unknown", recovery: true, restored: true}, "換版失敗，還沒收尾，需要處理（代碼 release_switch_unknown）"},
		{lineAlert{component: "release", status: "failed", severity: "failure", category: "program"}, "換版失敗"},
		{lineAlert{component: "release", status: "committed_cleanup_pending", severity: "failure", code: "deployment_cleanup_pending"}, "換版後的清理還沒做完"},
		{lineAlert{component: "eod", status: "failed", severity: "failure", category: "program"}, "安全收盤沒有完成，需要處理（程式自己的問題）"},
		{lineAlert{component: "premarket", status: "failed", severity: "failure", category: "data"}, "盤前判斷失敗（市場資料缺少或不能用）"},
		{lineAlert{component: "session", status: "failed", severity: "failure", category: "none"}, "盤中檢查失敗"},
		{lineAlert{component: "broker", status: "flat-night-open", severity: "attention", category: "external"}, "連不上永豐（空手，略過）"},
		{lineAlert{component: "review", status: "attention", severity: "attention"}, "收盤後檢視待確認"},
	} {
		if got := lineAlertLine(c.alert); got != c.want {
			t.Fatalf("%+v = %q, want %q", c.alert, got, c.want)
		}
	}
	unit := func(fields ...string) any {
		value := map[string]any{}
		for i := 0; i+1 < len(fields); i += 2 {
			value[fields[i]] = fields[i+1]
		}
		return value
	}
	ran := []string{"LoadState", "loaded", "Result", "success", "InactiveEnterTimestamp", "Fri 2026-11-13 08:30:05 CST"}
	service := func(fields ...string) any { return unit(append(append([]string{}, ran...), fields...)...) }
	on, off := unit("LoadState", "loaded", "ActiveState", "active"), unit("LoadState", "loaded", "ActiveState", "inactive")
	for _, c := range []struct {
		service, timer any
		want           string
		checking       bool
	}{
		{service("ActiveState", "inactive"), on, "ok", false},
		// A failed result is one whatever the timer does.
		{service("ActiveState", "failed", "Result", "exit-code"), on, "failed", false},
		{service("ActiveState", "failed", "Result", "exit-code"), off, "failed", false},
		{service("ActiveState", "inactive", "Result", "timeout"), on, "failed", false},
		{service("ActiveState", "inactive", "Result", "timeout"), nil, "failed", false},
		// A run in progress is one only on a timer that is running.
		{service("ActiveState", "activating"), on, "", true},
		{service("ActiveState", "deactivating"), on, "", true},
		{service("ActiveState", "activating"), off, "", false},
		// Never run since the host started: systemd calls that success too.
		{service("ActiveState", "inactive", "InactiveEnterTimestamp", ""), on, "", false},
		{service("ActiveState", "inactive", "InactiveEnterTimestamp", "n/a"), on, "", false},
		{unit("LoadState", "loaded", "ActiveState", "inactive", "Result", "success"), on, "", false},
		// The timer is stopped, missing or unreadable: nothing checks the host.
		{service("ActiveState", "inactive"), off, "", false},
		{service("ActiveState", "inactive"), unit("LoadState", "not-found", "ActiveState", "inactive"), "", false},
		{service("ActiveState", "inactive"), unit("LoadState", "unknown"), "", false},
		{service("ActiveState", "inactive"), nil, "", false},
		// A state the watchdog is never in, and a unit that cannot be read.
		{service("ActiveState", "active"), on, "", false},
		{unit("LoadState", "not-found", "ActiveState", "inactive"), on, "", false},
		{unit("LoadState", "unknown"), on, "", false},
		{nil, on, "", false},
	} {
		if got, checking := lineHostHealth(c.service, c.timer); got != c.want || checking != c.checking {
			t.Fatalf("lineHostHealth(%v, %v) = %q, %v, want %q, %v", c.service, c.timer, got, checking, c.want, c.checking)
		}
	}
	for want, units := range map[string][]any{
		"on":  {unit("LoadState", "loaded", "UnitFileState", "enabled", "ActiveState", "active")},
		"off": {unit("LoadState", "loaded", "UnitFileState", "disabled", "ActiveState", "inactive"), unit("LoadState", "loaded", "UnitFileState", "enabled", "ActiveState", "inactive"), unit("LoadState", "loaded", "UnitFileState", "disabled", "ActiveState", "active")},
		"":    {unit("LoadState", "not-found"), unit("LoadState", "unknown"), nil},
	} {
		for _, value := range units {
			if got := lineScheduleOn(value); got != want {
				t.Fatalf("lineScheduleOn(%v) = %q, want %q", value, got, want)
			}
		}
	}
	for value, want := range map[string]bool{"": false, "a": true, "a b": false, "tab\t": false, "é": false, strings.Repeat("a", 2048): true, strings.Repeat("a", 2049): false} {
		if got := lineSecretUsable(value); got != want {
			t.Fatalf("lineSecretUsable(%d bytes) = %v", len(value), got)
		}
	}
	if first, again, other := lineRetryKey("salt", "morning:2026-11-13"), lineRetryKey("salt", "morning:2026-11-13"), lineRetryKey("pepper", "morning:2026-11-13"); first != again || first == other || first == lineRetryKey("salt", "morning:2026-11-14") {
		t.Fatalf("retry keys: %s %s %s", first, again, other)
	}
	if key := lineBatchKey([]string{"alert:2026-11-13:eod-safe", "gate:2026-11-13:locked-1"}); !lineNotifyKey.MatchString(key) || !strings.HasPrefix(key, "events:2026-11-13:") || key == lineBatchKey([]string{"alert:2026-11-13:eod-safe"}) {
		t.Fatalf("batch key %q", key)
	}
}

func TestLineEveningTextReadsABookThatContradictsItselfAsUnknown(t *testing.T) {
	now := time.Date(2026, 11, 13, 14, 35, 40, 0, paperday.Taipei())
	decode := func(raw string) *linePositionsView {
		var view linePositionsView
		if err := json.Unmarshal([]byte(raw), &view); err != nil {
			t.Fatal(err)
		}
		return &view
	}
	var books linePerformanceView
	if err := json.Unmarshal([]byte(lineBooksQuiet), &books); err != nil {
		t.Fatal(err)
	}
	for _, c := range []struct {
		name      string
		positions *linePositionsView
		want      string
	}{
		{"the read failed", nil, "今天沒有平倉。目前部位讀不到。"},
		{"status unknown", decode(`{"status":"unknown","positions":[]}`), "今天沒有平倉。目前部位讀不到。"},
		{"flat with a lot", decode(`{"status":"flat","positions":[{"contracts":1}]}`), "今天沒有平倉。目前部位讀不到。"},
		{"holding without a lot", decode(`{"status":"holding","positions":[]}`), "今天沒有平倉。目前部位讀不到。"},
		{"entered today, nothing closed", decode(`{"status":"holding","positions":[{"contracts":1,"entry_trading_date":"2026-11-13"}],"account":{"unrealized_pnl_twd":null}}`), "今天沒有平倉。今天新進場 1 口。目前留倉 1 口。"},
		{"carried, nothing closed", decode(`{"status":"holding","positions":[{"contracts":1,"entry_trading_date":"2026-11-12"}],"account":{"unrealized_pnl_twd":-250}}`), "今天沒有交易。目前留倉 1 口（未實現 -250 元）。"},
	} {
		got := strings.Split(lineEveningText(now, "absent", "", "ok", false, false, nil, &books, c.positions), "\n")
		if len(got) != 4 || got[0] != "【台指期】11/13 收盤報告" || got[1] != c.want || got[2] != "今天沒有警示。" || got[3] != "安全鎖沒有、排程狀態讀不到。" {
			t.Fatalf("%s: %q", c.name, got)
		}
	}
	// Another day's row never stands in for today's.
	var other linePerformanceView
	if err := json.Unmarshal([]byte(`{"daily":[{"trading_date":"2026-11-12","net_realized_pnl_twd":900,"verified_trades":1}]}`), &other); err != nil {
		t.Fatal(err)
	}
	if got := lineEveningText(now, "absent", "on", "ok", false, false, nil, &other, decode(linePositionsFlat)); !strings.Contains(got, "今天的損益帳還沒結出來。目前空手。") {
		t.Fatalf("%q", got)
	}
}

// The notifier reads a few fields of two Dashboard responses. The frontend
// contract fixture is what internal/dashboard is tested against, so decoding
// it here fails when one of those fields is renamed or changes its type.
func TestLineViewsReadTheDashboardContractFixture(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join("..", "..", "frontend", "contract", "dashboard-read-model-v2.json"))
	if err != nil {
		t.Fatal(err)
	}
	var fixture struct {
		Positions   json.RawMessage `json:"portfolio_positions"`
		Performance json.RawMessage `json:"historical_performance"`
	}
	if err := json.Unmarshal(raw, &fixture); err != nil {
		t.Fatal(err)
	}
	for name, section := range map[string]json.RawMessage{"portfolio_positions": fixture.Positions, "historical_performance": fixture.Performance} {
		if len(section) == 0 {
			t.Fatalf("the contract fixture has no %s", name)
		}
	}
	var positions linePositionsView
	if err := json.Unmarshal(fixture.Positions, &positions); err != nil {
		t.Fatal(err)
	}
	if held, entered, known := lineHeld(&positions, "2026-09-14"); !known || held != 1 || entered != 1 || positions.Status != "holding" || positions.Account.UnrealizedPNLTWD == nil || *positions.Account.UnrealizedPNLTWD != 350 {
		t.Fatalf("positions=%+v held=%d entered=%d known=%v", positions, held, entered, known)
	}
	var performance linePerformanceView
	if err := json.Unmarshal(fixture.Performance, &performance); err != nil {
		t.Fatal(err)
	}
	if trades, net, closed := lineDayResult(&performance, "2026-08-17"); !closed || trades != 1 || net != 2350 {
		t.Fatalf("closed day: trades=%d net=%v closed=%v", trades, net, closed)
	}
	// A day the ledger has not proved carries no numbers.
	if _, _, closed := lineDayResult(&performance, "2026-08-13"); closed {
		t.Fatal("an empty day must not read as a closed day without trades")
	}
	// The same field names, spelled out, so a rename in either place shows.
	var shape struct {
		Positions struct {
			Status    *string `json:"status"`
			Positions []struct {
				Contracts        *int    `json:"contracts"`
				EntryTradingDate *string `json:"entry_trading_date"`
			} `json:"positions"`
			Account map[string]json.RawMessage `json:"account"`
		} `json:"portfolio_positions"`
		Performance struct {
			Daily []map[string]json.RawMessage `json:"daily"`
		} `json:"historical_performance"`
	}
	if err := json.Unmarshal(raw, &shape); err != nil {
		t.Fatal(err)
	}
	if shape.Positions.Status == nil || len(shape.Positions.Positions) == 0 || shape.Positions.Positions[0].Contracts == nil || shape.Positions.Positions[0].EntryTradingDate == nil {
		t.Fatalf("positions shape: %+v", shape.Positions)
	}
	if _, ok := shape.Positions.Account["unrealized_pnl_twd"]; !ok {
		t.Fatal("account.unrealized_pnl_twd is gone from the contract")
	}
	if len(shape.Performance.Daily) == 0 {
		t.Fatal("historical_performance.daily is gone from the contract")
	}
	for _, key := range []string{"trading_date", "net_realized_pnl_twd", "verified_trades"} {
		if _, ok := shape.Performance.Daily[0][key]; !ok {
			t.Fatalf("daily[].%s is gone from the contract", key)
		}
	}
}

// The bundle install starts the LINE timer once the install is committed, and
// the timer never decides whether the install succeeded.
func TestInstallStartsTheLineTimerAfterCommitAndNeverFailsOnIt(t *testing.T) {
	p := newInstallFixture(t)
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err != nil || result.Status != "host_control_installed" {
		t.Fatal(result, err)
	}
	for _, unit := range []string{lineNotifyTimer, lineNotifyService} {
		if path, _ := p.i.target("/etc/systemd/system/" + unit); !recoveryExists(path) {
			t.Fatalf("%s was not installed", unit)
		}
	}
	if calls := strings.Join(p.systemctlCalls(lineNotifyTimer), ","); calls != "enable,restart" || p.states[lineNotifyTimer]["UnitFileState"] != "enabled" || p.states[lineNotifyTimer]["ActiveState"] != "active" {
		t.Fatalf("timer calls=%q state=%v", calls, p.states[lineNotifyTimer])
	}
	if calls := p.systemctlCalls(lineNotifyService); len(calls) != 0 {
		t.Fatalf("the service is only ever started by its timer: %v", calls)
	}
	// The timer is started after the commit: by then the binary that owns
	// `line-notify` is in place and the install can no longer roll back.
	started := false
	for _, call := range p.calls {
		if call.Name == "systemctl" && call.Args[len(call.Args)-1] == lineNotifyTimer {
			started = true
			if call.ExtraFiles == nil || len(call.ExtraFiles) != 0 {
				t.Fatal("starting the LINE timer must not inherit a control lock")
			}
		}
		if started && call.Name == "systemctl" && call.Args[0] == "daemon-reload" {
			t.Fatal("the LINE timer was started before the install's last reload")
		}
	}

	refused := newInstallFixture(t)
	refused.refused = lineNotifyTimer
	result, err = refused.i.InstallBundle(context.Background(), refused.bundle, refused.config)
	if err != nil || result.Status != "host_control_installed" || recoveryExists(refused.i.pending) {
		t.Fatalf("a LINE timer systemd refuses must not fail the install: %+v %v", result, err)
	}
	if calls := strings.Join(refused.systemctlCalls(lineNotifyTimer), ","); calls != "enable,restart" {
		t.Fatalf("timer calls=%q", calls)
	}

	// Installing a release's Paper units is not a bundle install: it leaves a
	// LINE timer that was switched off as it is.
	p.states[lineNotifyTimer] = map[string]string{"UnitFileState": "disabled", "ActiveState": "inactive"}
	tick, _ := p.i.target("/etc/systemd/system/aiql-portfolio-paper-tick.timer")
	p.write(tick, []byte("[Unit]\nDescription=an earlier release's timer\n"))
	p.calls = nil
	if result, err = p.i.InstallUnits(context.Background(), installerPlan(t)); err != nil || result.Status != "paper_units_installed" || len(p.systemctlCalls(lineNotifyTimer)) != 0 || p.states[lineNotifyTimer]["UnitFileState"] != "disabled" {
		t.Fatalf("%+v %v %v", result, err, p.systemctlCalls(lineNotifyTimer))
	}

	// The same bundle again changes nothing, so a timer that was switched off
	// stays off. The next bundle that differs turns it on again, which is
	// also what makes up for a start systemd refused.
	p.states[lineNotifyTimer] = map[string]string{"UnitFileState": "disabled", "ActiveState": "inactive"}
	p.calls = nil
	if result, err = p.i.InstallBundle(context.Background(), p.bundle, p.config); err != nil || result.Status != "host_control_unchanged" || len(p.systemctlCalls(lineNotifyTimer)) != 0 {
		t.Fatalf("%+v %v %v", result, err, p.systemctlCalls(lineNotifyTimer))
	}
	p.write(filepath.Join(p.bundle, "aiql-watchdog"), []byte("#!/bin/bash\nexit 1\n"))
	p.manifest()
	if result, err = p.i.InstallBundle(context.Background(), p.bundle, p.config); err != nil || result.Status != "host_control_installed" {
		t.Fatal(result, err)
	}
	if calls := strings.Join(p.systemctlCalls(lineNotifyTimer), ","); calls != "enable,restart" || p.states[lineNotifyTimer]["UnitFileState"] != "enabled" || p.states[lineNotifyTimer]["ActiveState"] != "active" {
		t.Fatalf("timer calls=%q state=%v", calls, p.states[lineNotifyTimer])
	}
}

// A paired upgrade is final only when the migration that follows the install
// has committed and the upgrade has dropped its own recovery record. So the
// installer never starts the LINE timer for a paired upgrade, not at the
// install and not when the install is finished or rolled back: the upgrade
// starts it as its own last step (startLineNotify). A rollback never finds the
// check running and never has an enable to undo.
func TestInstallPairedLeavesTheLineTimerToTheUpgrade(t *testing.T) {
	for _, outcome := range []string{"finished", "rolled back"} {
		t.Run(outcome, func(t *testing.T) {
			p := newInstallFixture(t)
			before := p.snapshot()
			sha := strings.Repeat("e", 64)
			p.i.pairedRequest = sha
			unlock, err := p.i.cfg.Locks.Lock(context.Background(), filepath.Join(p.i.state, "control.lock"), 0)
			if err != nil {
				t.Fatal(err)
			}
			defer unlock()
			if _, err = p.i.InstallBundle(context.Background(), p.bundle, p.config); err != nil {
				t.Fatal(err)
			}
			if outcome == "rolled back" {
				if err = p.i.rollbackPaired(context.Background(), sha); err != nil {
					t.Fatal(err)
				}
				p.assertRestored(before)
				for _, unit := range []string{lineNotifyTimer, lineNotifyService} {
					path, _ := p.i.target("/etc/systemd/system/" + unit)
					if calls := strings.Join(p.systemctlCalls(unit), ","); recoveryExists(path) || calls != "disable,stop" {
						t.Fatalf("%s: exists=%v calls=%q", unit, recoveryExists(path), calls)
					}
				}
				// With the unit gone there is nothing to start.
				p.calls = nil
				p.i.startLineNotify(context.Background())
				if calls := p.systemctlCalls(lineNotifyTimer); len(calls) != 0 {
					t.Fatalf("a timer that is not installed was started: %v", calls)
				}
				return
			}
			if err = p.i.finishPaired(sha); err != nil || recoveryExists(p.i.pending) {
				t.Fatal(err)
			}
			if calls := p.systemctlCalls(lineNotifyTimer); len(calls) != 0 || p.states[lineNotifyTimer]["ActiveState"] == "active" {
				t.Fatalf("the installer touched the LINE timer of a paired upgrade: %v %v", calls, p.states[lineNotifyTimer])
			}
			// What the upgrade calls once nothing of it can fail any more. A
			// timer systemd refuses stays as it was and fails nothing.
			p.refused = lineNotifyTimer
			p.i.startLineNotify(context.Background())
			if calls := strings.Join(p.systemctlCalls(lineNotifyTimer), ","); calls != "enable,restart" || p.states[lineNotifyTimer]["UnitFileState"] == "enabled" || p.states[lineNotifyTimer]["ActiveState"] == "active" {
				t.Fatalf("timer calls=%q state=%v", calls, p.states[lineNotifyTimer])
			}
			p.refused, p.calls = "", nil
			p.i.startLineNotify(context.Background())
			if calls := strings.Join(p.systemctlCalls(lineNotifyTimer), ","); calls != "enable,restart" || p.states[lineNotifyTimer]["UnitFileState"] != "enabled" || p.states[lineNotifyTimer]["ActiveState"] != "active" {
				t.Fatalf("timer calls=%q state=%v", calls, p.states[lineNotifyTimer])
			}
			for _, call := range p.calls {
				if call.ExtraFiles == nil || len(call.ExtraFiles) != 0 {
					t.Fatal("starting the LINE timer must not inherit a control lock")
				}
			}
		})
	}
}

// Through the whole paired upgrade: the LINE timer is the last thing a
// successful upgrade touches, and a failed one leaves it exactly as it was,
// whether the units are new to the host or the timer had been switched off.
func TestPairedUpgradeStartsTheLineTimerLastAndAFailedOneLeavesItAlone(t *testing.T) {
	mutation := func(c Command) bool {
		return c.Name == "systemctl" && recoveryHas([]string{"enable", "disable", "start", "stop", "restart", "daemon-reload"}, c.Args[0])
	}
	t.Run("applied", func(t *testing.T) {
		p, host, raw := newUpgradeFixture(t)
		result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
		if err != nil || result["status"] != "paper_upgrade_applied" {
			t.Fatal(result, err)
		}
		if calls := strings.Join(p.f.lineUnit, ","); calls != "enable "+lineNotifyTimer+",restart "+lineNotifyTimer {
			t.Fatalf("LINE unit calls: %q", calls)
		}
		first, last := -1, -1
		for index, c := range p.f.calls {
			switch {
			case !mutation(c):
			case c.Args[len(c.Args)-1] == lineNotifyTimer:
				if first < 0 {
					first = index
				}
			default:
				last = index
			}
		}
		if first < 0 || first < last {
			t.Fatalf("the LINE timer was started at call %d, before the upgrade's last change to systemd at %d", first, last)
		}
		if recoveryExists(p.d.pendingPath) || recoveryExists(filepath.Join(p.d.cfg.StateDir, "host-control-install.pending.json")) {
			t.Fatal("pending remains")
		}
	})
	// An upgrade that committed but had to be finished by the cleanup path
	// changes no scheduler, the Owner's later pause included, so the timer is
	// installed and left as it was: the next bundle turns it on, or the Owner
	// by hand.
	t.Run("committed, finished later by the cleanup", func(t *testing.T) {
		p, host, raw := newUpgradeFixture(t)
		fault := true
		p.d.installerFactory = func(cfg Config) (*Installer, error) {
			i, err := NewInstaller(cfg)
			if err != nil {
				return nil, err
			}
			remove := i.removeFile
			i.removeFile = func(path string) error {
				if fault && strings.HasPrefix(filepath.Base(path), "before-") {
					fault = false
					return errors.New("isolated cleanup disk failure")
				}
				return remove(path)
			}
			return i, nil
		}
		result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
		if err == nil || result["committed"] != true || result["cleanup_required"] != true {
			t.Fatal(result, err)
		}
		p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
		result, err = p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
		if err != nil || result["status"] != "paper_commit_cleanup_completed" {
			t.Fatal(result, err)
		}
		installer, _ := NewInstaller(p.d.cfg)
		path, _ := installer.target("/etc/systemd/system/" + lineNotifyTimer)
		if len(p.f.lineUnit) != 0 || !recoveryExists(path) || host.states[lineNotifyTimer]["UnitFileState"] == "enabled" || host.states[lineNotifyTimer]["ActiveState"] == "active" {
			t.Fatalf("calls=%v installed=%v state=%v", p.f.lineUnit, recoveryExists(path), host.states[lineNotifyTimer])
		}
	})
	for name, existed := range map[string]bool{"failed, the units are new to the host": false, "failed, the timer had been switched off": true} {
		t.Run(name, func(t *testing.T) {
			p, host, raw := newUpgradeFixture(t)
			installer, _ := NewInstaller(p.d.cfg)
			paths := map[string]string{}
			for _, unit := range []string{lineNotifyTimer, lineNotifyService} {
				paths[unit], _ = installer.target("/etc/systemd/system/" + unit)
				if existed {
					host.write(paths[unit], []byte("[Unit]\nDescription=earlier "+unit+"\n"))
				}
			}
			if existed {
				host.states[lineNotifyTimer] = map[string]string{"UnitFileState": "disabled", "ActiveState": "inactive"}
			}
			p.failure = "rehearse-selector"
			result, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw)
			if err == nil || result["original_restored"] != true {
				t.Fatal(result, err)
			}
			if !existed {
				// The rollback removes the units it brought, switching them
				// off first as it does for any new unit.
				if calls := strings.Join(p.f.lineUnit, ","); calls != "disable "+lineNotifyService+",stop "+lineNotifyService+",disable "+lineNotifyTimer+",stop "+lineNotifyTimer || recoveryExists(paths[lineNotifyTimer]) || recoveryExists(paths[lineNotifyService]) {
					t.Fatalf("LINE unit calls: %q", calls)
				}
				return
			}
			raw, readErr := os.ReadFile(paths[lineNotifyTimer])
			if len(p.f.lineUnit) != 0 || host.states[lineNotifyTimer]["UnitFileState"] != "disabled" || host.states[lineNotifyTimer]["ActiveState"] != "inactive" || readErr != nil || string(raw) != "[Unit]\nDescription=earlier "+lineNotifyTimer+"\n" {
				t.Fatalf("a failed upgrade changed the LINE check: calls=%v state=%v file=%q %v", p.f.lineUnit, host.states[lineNotifyTimer], raw, readErr)
			}
		})
	}
}

// An upgrade interrupted before it committed is finished by the recovery,
// paused, with the target kept or the original restored. Neither way out
// starts the LINE timer, not even where the recovery installs the bundle again
// itself: all that happens to the LINE units is that the ones the upgrade
// brought are switched off and removed with it. (The recovery that only
// confirms a rollback the upgrade had already finished is not run here.)
func TestPairedRecoveryOfAnInterruptedUpgradeNeverStartsTheLineTimer(t *testing.T) {
	lose := func(field string) func(*deploymentFixture) {
		return func(p *deploymentFixture) {
			fault := true
			p.d.pendingWrite = func(path string, raw []byte) error {
				if err := p.d.write(path, raw); err != nil {
					return err
				}
				if value, _ := recoveryJSON(raw); fault && value[field] != nil {
					fault = false
					panic("process loss after the " + field + " record")
				}
				return nil
			}
		}
	}
	for _, c := range []struct {
		name      string
		interrupt func(*deploymentFixture)
		retained  bool
	}{
		{"the process was lost before the install", lose("host_upgrade"), false},
		{"the release's answer was lost", func(p *deploymentFixture) { loseUpgradeResponse(p, "release create") }, false},
		{"the activation's answer was lost", func(p *deploymentFixture) { loseUpgradeResponse(p, "paper-day activate") }, true},
		{"the process was lost before the Gate was removed", lose("commit_proof"), true},
	} {
		t.Run(c.name, func(t *testing.T) {
			p, host, raw := newUpgradeFixture(t)
			c.interrupt(p)
			func() {
				defer func() { _ = recover() }()
				if _, err := p.d.Upgrade(context.Background(), host.bundle, host.config, raw); err == nil {
					t.Fatal("the upgrade was not interrupted")
				}
			}()
			if pending, err := p.d.pending(); err != nil || p.d.committed(pending) {
				t.Fatalf("the upgrade must be interrupted before its commit: %v", err)
			}
			reinstalled := !recoveryExists(filepath.Join(p.d.cfg.StateDir, "host-control-install.pending.json"))
			if reinstalled != (c.name == "the process was lost before the install") {
				t.Fatalf("the recovery installs the bundle itself only when the upgrade never did: %v", reinstalled)
			}
			p.d.processStopped = func(recoveryObject) (bool, error) { return true, nil }
			result, err := p.d.RecoverUpgrade(context.Background(), host.bundle, host.config, raw)
			if err != nil || result["status"] != "paper_upgrade_recovered_paused" || result["target_retained"] != c.retained {
				t.Fatal(result, err)
			}
			installer, _ := NewInstaller(p.d.cfg)
			path, _ := installer.target("/etc/systemd/system/" + lineNotifyTimer)
			if recoveryExists(path) != c.retained {
				t.Fatalf("the LINE timer's unit file: installed=%v, target retained=%v", recoveryExists(path), c.retained)
			}
			want := ""
			if !c.retained {
				// The units were new to the host, so putting the Host files
				// back removes them, switched off first like any new unit.
				want = "disable " + lineNotifyService + ",stop " + lineNotifyService + ",disable " + lineNotifyTimer + ",stop " + lineNotifyTimer
			}
			if calls := strings.Join(p.f.lineUnit, ","); calls != want {
				t.Fatalf("LINE unit calls: %q, want %q", calls, want)
			}
			if state := host.states[lineNotifyTimer]; state["UnitFileState"] == "enabled" || state["ActiveState"] == "active" {
				t.Fatalf("the LINE timer was started: %v", state)
			}
		})
	}
}

// The LINE units belong to no set of Paper units: pausing, resuming, the idle
// proof and the release switch work on fixed lists, and the check is in none.
func TestLineUnitsAreInNoPaperUnitSet(t *testing.T) {
	timers, services := paperIdleUnits()
	for name, set := range map[string][]string{"portfolio timers": recoveryPortfolioTimers, "legacy timers": recoveryLegacyTimers, "all timers": recoveryAllTimers(), "services": recoveryServices, "retired": retiredRecoveryUnits, "deployment unit files": deploymentUnitFiles(), "idle timers": timers, "idle services": services} {
		if len(set) == 0 {
			t.Fatalf("%s is empty", name)
		}
		for _, unit := range set {
			if strings.Contains(unit, "line-notify") {
				t.Fatalf("%s holds %s", name, unit)
			}
		}
	}
}

func TestInstallRollbackRemovesTheLineUnitsItStaged(t *testing.T) {
	p := newInstallFixture(t)
	before := p.snapshot()
	p.reloadFailure = true
	result, err := p.i.InstallBundle(context.Background(), p.bundle, p.config)
	if err == nil || result.Status != "install_failed" {
		t.Fatal(result, err)
	}
	p.assertRestored(before)
	for _, unit := range []string{lineNotifyTimer, lineNotifyService} {
		path, _ := p.i.target("/etc/systemd/system/" + unit)
		if calls := strings.Join(p.systemctlCalls(unit), ","); recoveryExists(path) || calls != "disable,stop" {
			t.Fatalf("%s: exists=%v calls=%q", unit, recoveryExists(path), calls)
		}
	}
}
