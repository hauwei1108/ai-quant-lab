package papercontrol

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"net/http"
	"net/http/httptrace"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"sync/atomic"
	"time"
)

// LINE notification is the outbound half of the Owner's alert record
// (workspace/decisions/2026-11-13-line-notification.md): a push to the Owner's
// LINE chat through the LINE Messaging API, checked by its own timer once a
// minute. It only reads what the host already keeps (the alert spool, whether
// the Recovery Gate file exists, the watchdog's last result, the read-only
// Dashboard projection and the exchange calendar) and writes nothing but its
// own state file. It takes no trading lock, never calls the Broker and never
// runs Status. A message that cannot be sent waits while LINE cannot be
// reached and is given up after a bounded number of tries LINE answered; it is
// never turned into a Paper failure.
//
// Three kinds of message, each starting with lineNotifyTag because the chat is
// shared with another program of the Owner's:
//   - what just happened, the events of one check in one message: the Gate
//     staying or going away, the watchdog failing or recovering, and every
//     failure-severity alert (plus the safety close that verified the account)
//     once per Taipei day and kind;
//   - on a trading day from 08:35, whether Paper can trade today;
//   - on a trading day after the close, the day's trades, P&L and alerts.
//
// The LINE channel token and the recipient id are the Owner's files in
// SECRETS_DIR. Every check reads them (that is what makes removing the token
// stop the pushes within a minute); the values stay in that run's memory, go
// only into the one request to the LINE push URL, and are never copied,
// logged, stored in the state file or passed to a child process.
const (
	lineNotifyDirectory = "line-notify"
	lineNotifyStateName = "state.json"
	lineNotifyLockName  = "line-notify.lock"
	lineNotifyTimer     = "aiql-line-notify.timer"
	lineNotifyService   = "aiql-line-notify.service"
	lineNotifyEndpoint  = "https://api.line.me/v2/bot/message/push"
	lineNotifyTag       = "【台指期】"
	lineTokenFile       = "LINE_CHANNEL_TOKEN"
	lineRecipientFile   = "LINE_OWNER_ID"

	// The same event is pushed once; a day carries at most lineNotifyDailyLimit
	// messages. The chat's monthly quota is shared with the Owner's grid
	// program, whose messages come first: at lineNotifyMonthlyRoutineLimit the
	// two daily messages stop and only events go out, and at
	// lineNotifyMonthlyTotalLimit nothing more is sent until the next month.
	lineNotifyDailyLimit          = 20
	lineNotifyMonthlyRoutineLimit = 60
	lineNotifyMonthlyTotalLimit   = 80
	lineNotifyGateDailyLimit      = 6
	lineNotifyAttemptLimit        = 3
	lineNotifyRunLimit            = 5
	lineNotifyEventLimit          = 10
	lineNotifySendTimeout         = 10 * time.Second
	lineNotifyRunTimeout          = 50 * time.Second
	lineNotifyAlertWindow         = 36 * time.Hour
	lineNotifyAlertFresh          = 6 * time.Hour
	lineNotifyStateBytes          = 256 * 1024
	// The LINE files missing or unusable for this many checks in a row is a
	// disconnection: the next connection starts over. Fewer is a file being
	// rewritten, which loses nothing.
	lineNotifyDisconnectRuns = 10

	lineMorningFrom = "08:35"
	// Without the 08:15 decision's alert the morning message waits until here.
	lineMorningAnyway = "08:45"
	lineMorningTo     = "09:30"
	lineEveningFrom   = "14:35"
	// The calendar only tells a trading day apart before the day session ends.
	lineEveningAsk = "15:00"
	// The day's books are closed by the finalize wake, which repeats until
	// 14:59; a day still open after it is reported as not closed yet.
	lineEveningBooks = "15:05"
	// A release switch still pending at this hour is reported as pending.
	lineEveningAnyway = "16:00"
	lineEveningTo     = "23:00"
)

// lineSecretUsable reports whether a LINE credential, once the surrounding
// whitespace is trimmed, can travel in a header and a JSON string: printable
// ASCII without spaces, of a bounded size. Nothing about its prefix or length
// is reported.
func lineSecretUsable(value string) bool {
	if len(value) == 0 || len(value) > 2048 {
		return false
	}
	for i := 0; i < len(value); i++ {
		if value[i] < 0x21 || value[i] > 0x7e {
			return false
		}
	}
	return true
}

// lineNotifyKey is the shape of a deduplication key: kind, Taipei date and an
// optional detail.
var lineNotifyKey = regexp.MustCompile(`^[a-z]+:[0-9]{4}-[0-9]{2}-[0-9]{2}(:[a-z0-9:_-]{1,96})?$`)

type lineNotifyState struct {
	Version int `json:"line_notify_schema_version"`
	// Salt only derives the LINE retry keys; it is not a secret.
	Salt string `json:"salt"`
	// Configured is what the last run found: whether both LINE files were
	// present and usable. Status repeats it without reading the files.
	Configured bool `json:"configured"`
	// Since is when the LINE files were first usable. Alerts recorded before
	// it are never pushed, so connecting LINE does not replay the backlog.
	Since     string `json:"since,omitempty"`
	Greeted   bool   `json:"greeted"`
	Month     string `json:"month"`
	MonthSent int    `json:"month_sent"`
	Day       string `json:"day"`
	DaySent   int    `json:"day_sent"`
	// Done maps a key to "sent" or "dropped_<reason>". Attempts counts the
	// sends of a message that is not done which reached LINE and failed, and
	// Unsure marks the ones LINE may have taken all the same (no answer, or a
	// failing server): such a message is counted against the limits once and
	// what it tells counts as told. All three keep two Taipei days.
	Done     map[string]string `json:"done"`
	Attempts map[string]int    `json:"attempts"`
	Unsure   map[string]bool   `json:"unsure,omitempty"`
	// Batch holds the event keys of a combined message whose send has not
	// been confirmed, BatchText its text and BatchAt when it was first sent.
	// A retry carries the same text under the same LINE retry key, so an
	// answer that was lost cannot deliver it twice, and what the Owner may
	// already have read is recorded as told whatever has changed since.
	Batch     []string `json:"batch,omitempty"`
	BatchText string   `json:"batch_text,omitempty"`
	BatchAt   string   `json:"batch_at,omitempty"`
	// Sending names the message whose request was about to leave when the
	// state was last saved. A run that finds it set follows one that ended
	// before it could record LINE's answer, so that message is one LINE may
	// have taken.
	Sending string `json:"sending,omitempty"`
	// Unready counts the checks in a row that found the LINE files unusable.
	Unready int `json:"unready,omitempty"`
	// Recovered marks a state that replaced one that could not be read; the
	// first message after it says so instead of greeting.
	Recovered bool `json:"recovered,omitempty"`
	// Gate and Host are the last states the Owner was told: "present" or
	// "absent", "ok" or "failed"; empty before the first observation.
	// GateSeen counts the checks that saw a Gate not told yet: the Gate of a
	// safety close that verifies within the minute is never announced.
	Gate      string `json:"gate"`
	GateSeen  int    `json:"gate_seen"`
	GateCount int    `json:"gate_count"`
	Host      string `json:"host"`
	// TradingDay caches today's calendar answer: "open" or "closed".
	TradingDay map[string]string `json:"trading_day"`
	LastRun    string            `json:"last_run,omitempty"`
	// LastCode is the last send failure; empty after a success.
	LastCode string `json:"last_code,omitempty"`
}

type lineCredentials struct{ token, recipient string }

// lineMessage is one message that may be sent in this run.
type lineMessage struct {
	// key names the message for the retry count and LINE's retry key.
	key string
	// stamp is when the text of a combined message was fixed. It is part of
	// LINE's retry key, so a later message about the same events is never
	// taken for a repeat of this one.
	stamp   string
	routine bool
	// text builds the message when it is about to be sent; an empty text
	// means it cannot be said yet and is left for a later run.
	text func() string
	// freeze records, before the first attempt, what a combined message
	// carries.
	freeze func(*lineNotifyState)
	// settle records the outcome, "sent" or "dropped_<reason>", once the
	// message is delivered or given up.
	settle func(*lineNotifyState, string)
}

func lineNotifyStatePath(cfg Config) string {
	return filepath.Join(cfg.StateDir, lineNotifyDirectory, lineNotifyStateName)
}

// lineLoadState reads the state file. A missing file is a first run; a file
// that cannot be read or decoded is replaced by a fresh state and reported, so
// a damaged file never replays old alerts (the fresh state starts a new Since).
// What the damaged file knew about the counters is gone, so the caller treats
// the month's routine allowance as used (LineNotify).
func lineLoadState(cfg Config) (lineNotifyState, bool) {
	fresh := lineNotifyState{Version: 1, Done: map[string]string{}, Attempts: map[string]int{}, Unsure: map[string]bool{}, TradingDay: map[string]string{}}
	path := lineNotifyStatePath(cfg)
	if _, err := os.Lstat(path); os.IsNotExist(err) {
		return fresh, false
	}
	fresh.Recovered = true
	raw, err := readBounded(path, lineNotifyStateBytes)
	if err != nil {
		return fresh, true
	}
	var state lineNotifyState
	if json.Unmarshal(raw, &state) != nil || state.Version != 1 {
		return fresh, true
	}
	if state.Done == nil {
		state.Done = map[string]string{}
	}
	if state.Attempts == nil {
		state.Attempts = map[string]int{}
	}
	if state.Unsure == nil {
		state.Unsure = map[string]bool{}
	}
	if state.TradingDay == nil {
		state.TradingDay = map[string]string{}
	}
	return state, false
}

func lineSaveState(cfg Config, state lineNotifyState) error {
	dir := filepath.Join(cfg.StateDir, lineNotifyDirectory)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return fail("line_notify_state_write_failed")
	}
	raw, err := json.Marshal(state)
	if err != nil {
		return fail("line_notify_state_write_failed")
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return fail("line_notify_state_write_failed")
	}
	// Written whole, synced and renamed, then the directory is synced: a host
	// that loses power finds the old state or the new one, never a torn file
	// that would restart the counters.
	temporary := filepath.Join(dir, ".state-"+nonce)
	write := func() error {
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
		if err = os.Rename(temporary, filepath.Join(dir, lineNotifyStateName)); err != nil {
			return err
		}
		directory, err := os.Open(dir)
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
		return fail("line_notify_state_write_failed")
	}
	return nil
}

// roll starts a new Taipei day or month: the counters restart and keys older
// than yesterday are forgotten.
func (s *lineNotifyState) roll(now time.Time) {
	day, month := now.Format(time.DateOnly), now.Format("2006-01")
	if s.Month != month {
		s.Month, s.MonthSent = month, 0
	}
	if s.Day == day {
		return
	}
	s.Day, s.DaySent, s.GateCount = day, 0, 0
	oldest := now.AddDate(0, 0, -1).Format(time.DateOnly)
	keep := func(key string) bool {
		return lineNotifyKey.MatchString(key) && strings.SplitN(key, ":", 3)[1] >= oldest
	}
	for key := range s.Done {
		if !keep(key) {
			delete(s.Done, key)
		}
	}
	for key := range s.Attempts {
		if !keep(key) {
			delete(s.Attempts, key)
		}
	}
	for key := range s.Unsure {
		if !keep(key) {
			delete(s.Unsure, key)
		}
	}
	for date := range s.TradingDay {
		if date != day {
			delete(s.TradingDay, date)
		}
	}
}

// lineReadCredentials reads the two LINE files from the Owner's secrets
// directory with the same checks as every other secret file. It reports each
// file as present, missing or invalid by name only.
func lineReadCredentials(cfg Config) (lineCredentials, map[string]string, bool) {
	source := cfg.Configuration["SECRETS_DIR"]
	if source == "" {
		source = secretsDefaultDir
	}
	files := map[string]string{lineTokenFile: "invalid", lineRecipientFile: "invalid"}
	if secretsDirectorySecure(source) != nil {
		return lineCredentials{}, files, false
	}
	values := map[string]string{}
	for name := range files {
		raw, state := readSecretFile(filepath.Join(source, name))
		switch {
		case state == secretAbsent:
			files[name] = "missing"
		case state == secretPresent && lineSecretUsable(strings.TrimSpace(string(raw))):
			files[name], values[name] = "present", strings.TrimSpace(string(raw))
		}
	}
	if files[lineTokenFile] != "present" || files[lineRecipientFile] != "present" {
		return lineCredentials{}, files, false
	}
	return lineCredentials{token: values[lineTokenFile], recipient: values[lineRecipientFile]}, files, true
}

// lineRetryKey is the UUID LINE uses to recognise a repeated request: a second
// push with the same key is answered 409 instead of being delivered twice.
func lineRetryKey(salt, key string) string {
	sum := sha256.Sum256([]byte(salt + "\x00" + key))
	raw := sum[:16]
	raw[6] = raw[6]&0x0f | 0x40
	raw[8] = raw[8]&0x3f | 0x80
	text := hex.EncodeToString(raw)
	return text[0:8] + "-" + text[8:12] + "-" + text[12:16] + "-" + text[16:20] + "-" + text[20:32]
}

// lineClient reaches LINE directly: no proxy setting of the environment is
// honoured and no redirect is followed with the Authorization header.
func lineClient() *http.Client {
	return &http.Client{
		Transport:     &http.Transport{Proxy: nil, DisableKeepAlives: true, TLSHandshakeTimeout: 5 * time.Second, ResponseHeaderTimeout: lineNotifySendTimeout},
		CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse },
	}
}

// lineUnknownResult reports a failure that does not say whether LINE took the
// message: the request left this host and no answer came back, or the answer
// came from a failing server.
func lineUnknownResult(code string) bool {
	return code == "line_no_answer" || code == "line_server_error"
}

// linePush sends one text message and returns "" when LINE accepted it, or a
// fixed code. The response body, the token and the recipient never reach the
// result: only the class of the failure does.
func linePush(ctx context.Context, cfg Config, credentials lineCredentials, retryKey, text string) string {
	endpoint := cfg.Configuration["line_push_endpoint"]
	if endpoint == "" {
		endpoint = lineNotifyEndpoint
	}
	body, err := json.Marshal(map[string]any{"to": credentials.recipient, "messages": []map[string]string{{"type": "text", "text": text}}})
	if err != nil {
		return "line_message_invalid"
	}
	ctx, cancel := context.WithTimeout(ctx, lineNotifySendTimeout)
	defer cancel()
	// Whether the whole request was written tells a LINE that was never
	// reached (nothing can have been delivered) from one that did not answer.
	var written atomic.Bool
	trace := &httptrace.ClientTrace{WroteRequest: func(info httptrace.WroteRequestInfo) {
		if info.Err == nil {
			written.Store(true)
		}
	}}
	request, err := http.NewRequestWithContext(httptrace.WithClientTrace(ctx, trace), http.MethodPost, endpoint, bytes.NewReader(body))
	if err != nil {
		return "line_message_invalid"
	}
	request.Header.Set("Content-Type", "application/json")
	request.Header.Set("Authorization", "Bearer "+credentials.token)
	request.Header.Set("X-Line-Retry-Key", retryKey)
	response, err := lineClient().Do(request)
	if err != nil {
		if written.Load() {
			return "line_no_answer"
		}
		return "line_unreachable"
	}
	_ = response.Body.Close()
	switch {
	case response.StatusCode == http.StatusOK, response.StatusCode == http.StatusConflict:
		// 409 answers a retry key LINE has already accepted.
		return ""
	case response.StatusCode == http.StatusUnauthorized, response.StatusCode == http.StatusForbidden:
		return "line_unauthorized"
	case response.StatusCode == http.StatusTooManyRequests:
		// LINE answers 429 both for the month's quota and for its rate limit.
		return "line_limit_reached"
	case response.StatusCode == http.StatusBadRequest:
		return "line_request_rejected"
	case response.StatusCode >= 500:
		return "line_server_error"
	}
	return "line_unexpected_status"
}

// LineNotify is the `line-notify` command. "run" is the timer's minute check,
// "status" reports whether LINE is set up and the counters, and "test" sends
// one test message for the Owner. No mode returns a secret, a recipient or a
// message text, and a message LINE did not take is a result, not an error:
// only a bad argument or a state file that cannot be written fails the run.
func (c *Controller) LineNotify(ctx context.Context, mode string) (map[string]any, error) {
	if !recoveryHas([]string{"run", "status", "test"}, mode) {
		return nil, fail("line_notify_arguments_invalid")
	}
	if c.cfg.StateDir == "" {
		return nil, fail("line_notify_state_unavailable")
	}
	result := map[string]any{"action": "line-notify", "mode": mode, "transaction_authority": false, "live_effect": "none"}
	if mode == "status" {
		state, reset := lineLoadState(c.cfg)
		_, files, ready := lineReadCredentials(c.cfg)
		result["status"], result["files"], result["ready"], result["state_reset"] = "observed", files, ready, reset
		lineStateSummary(result, state)
		return result, nil
	}
	// The minute check never waits for another run, which has nothing to add
	// to it; the Owner's test waits for a check in progress to finish.
	wait := time.Duration(0)
	if mode == "test" {
		wait = 30 * time.Second
	}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, lineNotifyLockName), wait)
	if err != nil {
		// Another run holds the lock, or the lock file itself cannot be used:
		// either way nothing is read, sent or written.
		result["status"] = "lock_unavailable"
		var failure *Failure
		if errors.As(err, &failure) && failure.Code == "control_lock_busy" {
			result["status"] = "busy"
		}
		return result, nil
	}
	defer unlock()
	// One run ends before the timer's next minute, whatever is slow; the
	// unit's TimeoutStartSec only backstops a run that hangs anyway.
	ctx, cancel := context.WithTimeout(ctx, lineNotifyRunTimeout)
	defer cancel()
	now := c.now()
	state, reset := lineLoadState(c.cfg)
	if reset {
		result["state_reset"] = true
	}
	if state.Salt == "" {
		state.Salt = recoveryNonce()
	}
	if key := state.Sending; key != "" {
		// The last run ended between sending this message and recording the
		// answer (the process was stopped, or the state could not be saved):
		// like a send without an answer, LINE may have taken it.
		state.Sending = ""
		if !state.Unsure[key] {
			state.Unsure[key] = true
			state.DaySent++
			state.MonthSent++
		}
		state.Attempts[key]++
	}
	state.roll(now)
	if reset && state.MonthSent < lineNotifyMonthlyRoutineLimit {
		// The month's count went with the old state. The chat's allowance is
		// shared, so the cautious reading stands: the two daily messages are
		// over for this month and only events still go out.
		state.MonthSent = lineNotifyMonthlyRoutineLimit
	}
	state.LastRun = now.Format(time.RFC3339)
	credentials, files, ready := lineReadCredentials(c.cfg)
	state.Configured = ready
	result["files"] = files
	if !ready {
		// Without the LINE files nothing is sent. A file being rewritten is
		// back by the next check and nothing is lost; files that stay away
		// are a disconnection: what happens meanwhile is not replayed once
		// LINE is connected again, and that connection starts over.
		if state.Unready++; state.Unready >= lineNotifyDisconnectRuns {
			state.Since, state.Greeted, state.Attempts, state.Unsure = "", false, map[string]int{}, map[string]bool{}
			state.Batch, state.BatchText, state.BatchAt = nil, "", ""
		}
		result["status"] = "not_configured"
		return result, lineSaveState(c.cfg, state)
	}
	state.Unready = 0
	var messages []lineMessage
	if mode == "test" {
		key := "test:" + now.Format(time.DateOnly) + ":" + now.Format("150405")
		messages = []lineMessage{{key: key, text: func() string { return lineNotifyTag + "測試訊息：台指期主機可以發 LINE 通知。" }, settle: func(s *lineNotifyState, outcome string) { s.Done[key] = outcome }}}
	} else {
		messages = c.lineMessages(ctx, &state, now)
	}
	sent, dropped, failed := 0, 0, ""
	for _, message := range messages {
		if sent >= lineNotifyRunLimit {
			break
		}
		outcome := ""
		// A message LINE may already have taken was counted then, and the
		// limits were checked before its first attempt.
		counted := state.Unsure[message.key]
		if reason := lineDropReason(state, message); reason != "" && !counted {
			outcome = "dropped_" + reason
		} else {
			text := message.text()
			if text == "" {
				continue
			}
			if message.freeze != nil {
				message.freeze(&state)
			}
			// Saved before the request leaves. Nothing is sent that cannot be
			// recorded: a state file that cannot be written would forget the
			// counters and what was already told. And a run that ends before
			// the answer is recorded leaves this mark for the next one.
			state.Sending = message.key
			if err := lineSaveState(c.cfg, state); err != nil {
				return result, err
			}
			retry := message.key
			if message.stamp != "" {
				retry += "@" + message.stamp
			}
			failed = linePush(ctx, c.cfg, credentials, lineRetryKey(state.Salt, retry), text)
			state.Sending = ""
			if failed == "" {
				outcome = "sent"
				sent++
				if !counted {
					state.DaySent++
					state.MonthSent++
				}
				state.LastCode = ""
			} else {
				state.LastCode = failed
				if failed == "line_unreachable" {
					// Nothing reached LINE, so nothing is used up: this and
					// the later messages wait for the next run.
					break
				}
				if lineUnknownResult(failed) && !counted {
					// LINE may have taken a message whose answer never came,
					// so it counts against the limits like a sent one, once.
					state.Unsure[message.key] = true
					state.DaySent++
					state.MonthSent++
				}
				state.Attempts[message.key]++
				if state.Attempts[message.key] < lineNotifyAttemptLimit {
					// This and the later messages wait for the next run.
					break
				}
				outcome = "dropped_send_failed"
				if state.Unsure[message.key] {
					outcome = "dropped_send_unknown"
				}
			}
		}
		if outcome != "sent" {
			dropped++
		}
		delete(state.Attempts, message.key)
		delete(state.Unsure, message.key)
		message.settle(&state, outcome)
		// Saved after every message, so a run that dies cannot send it twice.
		if err := lineSaveState(c.cfg, state); err != nil {
			return result, err
		}
		if failed != "" {
			// Given up after the last attempt: the later messages wait too.
			break
		}
	}
	result["status"], result["sent"], result["dropped"] = "ran", sent, dropped
	if failed != "" {
		result["send_error"] = failed
	}
	lineStateSummary(result, state)
	return result, lineSaveState(c.cfg, state)
}

// lineDropReason says why a message is not sent at all: the limits, with the
// two daily messages cut first.
func lineDropReason(state lineNotifyState, message lineMessage) string {
	switch {
	case state.MonthSent >= lineNotifyMonthlyTotalLimit:
		return "month_limit"
	case message.routine && state.MonthSent >= lineNotifyMonthlyRoutineLimit:
		return "month_routine_limit"
	case state.DaySent >= lineNotifyDailyLimit:
		return "day_limit"
	}
	return ""
}

func lineStateSummary(result map[string]any, state lineNotifyState) {
	result["configured"] = state.Configured
	result["day"], result["day_sent"], result["day_limit"] = state.Day, state.DaySent, lineNotifyDailyLimit
	result["month"], result["month_sent"] = state.Month, state.MonthSent
	result["month_routine_limit"], result["month_limit"] = lineNotifyMonthlyRoutineLimit, lineNotifyMonthlyTotalLimit
	if state.LastRun != "" {
		result["last_run"] = state.LastRun
	}
	if publicCodePattern.MatchString(state.LastCode) {
		result["last_send_error"] = state.LastCode
	}
}

// lineNotifyStatus is the part of `status` about LINE: what the timer's last
// run recorded in the state file. It never opens the Owner's LINE files.
func lineNotifyStatus(cfg Config) map[string]any {
	result := map[string]any{"status": "never_ran"}
	if cfg.StateDir == "" {
		return result
	}
	if _, err := os.Lstat(lineNotifyStatePath(cfg)); os.IsNotExist(err) {
		return result
	}
	state, reset := lineLoadState(cfg)
	if reset {
		result["status"] = "state_unreadable"
		return result
	}
	result["status"] = "observed"
	lineStateSummary(result, state)
	return result
}
