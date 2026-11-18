package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"math"
	"net"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"
)

// One strategy, one bot (workspace/decisions/2026-11-13-one-bot-per-strategy-dry-run.md,
// workspace/decisions/2026-11-13-bot-host-actions-and-market-service.md).
// A bot is its own container from the host's current Runtime image, running
// the `bot` CLI for one strategy with locally simulated fills. Its prices come
// from the read-only market data service (aiql-bot-market.service), never from
// the Host Broker gateway: a bot container has no network, no secret and no
// gateway socket, and the `bot` CLI has no order path. Its root filesystem is
// read only; it writes its book (the one host directory it is given) and two
// in-memory directories, and reads Paper's market data and the service's socket.
//
// These actions never take a Paper lock and never write the Recovery Gate, the
// Paper Context, the deployment pointers, the Paper container or a trading
// timer. A failing bot is nobody's Gate: it is that bot's own stopped container.
// What a bot still shares with Paper is the host (processor, memory, disk) and,
// through the market service, the broker's per-person connection and query
// limits: the container is bounded and gives way first, and the service keeps
// its own limits and logs in only when its Context records the Owner's count
// of other connections.

const (
	botContainerPrefix = "aiql-bot-"
	botStateMount      = "/var/lib/aiql-bot"
	botPython          = "/opt/venv/bin/python"
	botScript          = containerRepository + "/tools/bot/bin/bot.py"
	// Loads the bot's config with the image's own loader: a missing file, a
	// mode other than simulation or more than one contract fails here.
	botConfigCheck = "import sys; sys.path.insert(0, '" + containerRepository + "'); from tools.bot.lib.config import load_config; load_config(sys.argv[1])"

	// The market data service: its unit ships in the host control bundle, its
	// launcher in the Runtime image's host-broker payload. The bots mount the
	// socket's directory at the same path.
	botMarketUnit      = "aiql-bot-market.service"
	botMarketLauncher  = "market_service.py"
	botMarketMount     = "/run/aiql-market"
	botMarketStatus    = `{"schema_version":1,"command":"status"}` + "\n"
	botMarketAnswerMax = 64 * 1024

	// The bot's own copy of the day's opening window lives in memory, at the
	// path the Signal Runtime accepts. It is never a directory on the host: a
	// container can replace what is inside its own writable mount with a link,
	// and docker resolves a bind mount's source again on every (re)start.
	botRealtimeTmpfs = containerWorkspace + "/data/market/realtime:rw,nosuid,nodev,noexec,uid=10001,gid=10001,mode=0700,size=16m"
	botScratchTmpfs  = "/tmp:rw,nosuid,nodev,size=64m"

	// What `bot status` may hand back through the host: one line of this size
	// at most, a small tree of code-like words, numbers and truth values.
	botSummaryMax   = 8 * 1024
	botSummaryDepth = 3
	botSummaryItems = 8
	botSummaryKeys  = 24
)

var (
	botName = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{1,40}$`)
	// What the service may report about itself: one error code, nothing free-form.
	botMarketCode = regexp.MustCompile(`^[a-z][a-z0-9_]{0,63}$`)
	// And of its last failure: which request it was and, when the Tool named
	// them, the step it stopped at and the exception class. One word each.
	botMarketWord = regexp.MustCompile(`^[A-Za-z_][A-Za-z0-9_-]{0,63}$`)
	// A bot's own summary is written by code in the bot's container. The Agent
	// reads the result, so no free text and nothing long is passed on: names,
	// reason codes, timestamps and contract codes fit these shapes.
	botSummaryWord = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_:.+-]{0,95}$`)
	botSummaryKey  = regexp.MustCompile(`^[a-z][a-z0-9_]{0,40}$`)
	// A switch or a control install that is not finished can still put the
	// previous files and image back; a bot is not started on top of that.
	botBlockingOperations = []string{"host-control-install.pending.json", "paper-switch.pending.json"}
	// Test seams: the socket the service's launcher binds
	// (deploy/host-broker/market_service.py), and the question asked over it.
	botMarketSocket = "/run/aiql-market/market.sock"
	botMarketAsk    = askBotMarket
)

func botRoot(cfg Config) string { return filepath.Join(cfg.Root, "bots") }

func botSafety(out map[string]any) map[string]any {
	out["simulated"], out["transaction_authority"], out["live_effect"] = true, false, "none"
	return out
}

func botLock(ctx context.Context, cfg Config) (Unlock, error) {
	return cfg.Locks.Lock(ctx, filepath.Join(cfg.StateDir, "bots.lock"), 30*time.Second)
}

func realDirectory(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.IsDir()
}

func regularFile(path string) bool {
	info, err := os.Lstat(path)
	return err == nil && info.Mode().IsRegular()
}

// botMarketInstalled is true when the host control bundle installed the
// service's unit and the Host Broker release in service is this image's own
// copy carrying the launcher, so the service and the bots run one image's code.
func botMarketInstalled(cfg Config, image string) bool {
	systemd := cfg.Configuration["systemd_dir"]
	if systemd == "" {
		systemd = "/etc/systemd/system"
	}
	b := newHostBroker(cfg)
	release := filepath.Join(b.releases, strings.TrimPrefix(image, "sha256:"))
	target, err := os.Readlink(b.current)
	return err == nil && target == release && regularFile(filepath.Join(systemd, botMarketUnit)) && regularFile(filepath.Join(release, botMarketLauncher))
}

// botMarketStart enables and starts the service and waits until its socket
// listens. A service already running is left as it is.
func botMarketStart(ctx context.Context, cfg Config) error {
	for _, verb := range []string{"enable", "start"} {
		if _, err := hostRun(ctx, cfg, "bot_market_service_failed", 60*time.Second, "systemctl", verb, botMarketUnit); err != nil {
			return err
		}
	}
	for attempt := 0; attempt < 30; attempt++ {
		if hostBrokerListening(botMarketSocket) {
			return nil
		}
		if err := hostSleep(ctx, time.Second); err != nil {
			return fail("bot_market_service_unavailable")
		}
	}
	if hostBrokerListening(botMarketSocket) {
		return nil
	}
	return fail("bot_market_service_unavailable")
}

// botMarketRelease stops and disables the service once no bot container is
// left, so it holds no broker connection for nobody, and with it the timer of
// the bots' data job. A listing or a stop that fails is reported, never
// guessed.
func botMarketRelease(ctx context.Context, cfg Config) string {
	names, err := hostRun(ctx, cfg, "bot_container_unknown", 30*time.Second, "docker", "ps", "-a", "--filter", "label=aiql.component=bot", "--format", "{{.Names}}")
	if err != nil {
		return "unknown"
	}
	if len(names) != 0 {
		return "kept"
	}
	// Nobody is left to read what the data job fetches (bot_data.go). A run in
	// progress ends by itself; the timer just does not come back.
	_, _ = hostRun(ctx, cfg, "bot_data_timer_failed", 30*time.Second, "systemctl", "disable", "--now", botDataTimer)
	if _, err := hostRun(ctx, cfg, "bot_market_service_failed", 90*time.Second, "systemctl", "disable", "--now", botMarketUnit); err != nil {
		return "unknown"
	}
	return "stopped"
}

// BotStart starts (or replaces) the bot `<name>` from the host's current
// Runtime image, which must carry strategies/bots/<name>.yaml, and makes sure
// the market data service it asks for prices is running.
func BotStart(ctx context.Context, cfg Config, name string) (map[string]any, error) {
	if !botName.MatchString(name) {
		return nil, fail("control_arguments_invalid")
	}
	for _, marker := range botBlockingOperations {
		if recoveryExists(filepath.Join(cfg.StateDir, marker)) {
			return nil, fail("bot_host_operation_pending")
		}
	}
	unlock, err := botLock(ctx, cfg)
	if err != nil {
		return nil, err
	}
	defer unlock()
	image, err := deploymentPointer(cfg, "paper")
	if err != nil {
		return nil, err
	}
	if image == "" {
		return nil, fail("bot_image_unknown")
	}
	if err := requireLocalImage(ctx, cfg, image, "runtime"); err != nil {
		return nil, err
	}
	if !botMarketInstalled(cfg, image) {
		return nil, fail("bot_market_service_not_installed")
	}
	// Presence only: nothing here reads a key. Without them the service
	// cannot log in and every bot would only record that it has no price.
	if err := requireShioajiCopies(cfg); err != nil {
		return nil, err
	}
	config := containerRepository + "/strategies/bots/" + name + ".yaml"
	// The image must know this bot; a typo never becomes a restart loop.
	if _, err := hostRun(ctx, cfg, "bot_config_missing", 60*time.Second, "docker", "run", "--rm", "--pull", "never", "--network", "none", "--read-only",
		"--memory", "256m", "--pids-limit", "64", "--security-opt", "no-new-privileges:true", "--cap-drop", "ALL", "--user", "10001:10001",
		"--entrypoint", botPython, image, "-B", "-c", botConfigCheck, config); err != nil {
		return nil, err
	}
	// The bot's book: its only directory on the host. No other mount's source
	// lies inside it (see botRealtimeTmpfs).
	state := filepath.Join(botRoot(cfg), name)
	if err := ownedDirectory(cfg.Root, state, 0o750, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("bot_storage_unavailable")
	}
	// Paper's market data is mounted read only, and the bot's own realtime
	// directory is mounted over Paper's inside it: that mount point must
	// already be there, as real directories.
	market := filepath.Join(cfg.Root, "paper", "workspace", "data", "market")
	for _, directory := range []string{filepath.Dir(market), market, filepath.Join(market, "realtime")} {
		if !realDirectory(directory) {
			return nil, fail("bot_market_data_unavailable")
		}
	}
	container := botContainerPrefix + name
	if err := botMarketStart(ctx, cfg); err != nil {
		botMarketRelease(ctx, cfg)
		return nil, err
	}
	// The service logs in only when its Context records how many broker
	// connections the Owner's other programs hold. Until then a bot would run
	// without a single price, so none is started.
	if answer, err := botMarketAsk(ctx, botMarketSocket); err != nil || answer["login_approved"] != true {
		botMarketRelease(ctx, cfg)
		if err != nil {
			return nil, fail("bot_market_service_unavailable")
		}
		return nil, fail("bot_market_login_not_approved")
	}
	_, _ = hostRun(ctx, cfg, "bot_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", container)
	_, _ = hostRun(ctx, cfg, "bot_container_remove_failed", 60*time.Second, "docker", "rm", "-f", container)
	args := []string{"run", "--detach", "--pull", "never", "--name", container, "--restart", "unless-stopped",
		// The image's HEALTHCHECK is the Paper Runtime's, not a bot's.
		"--no-healthcheck",
		// A dry run beside Paper: bounded, and when the host is short of
		// processor or memory the bot gives way first. No --memory-swap: set
		// equal to --memory it keeps the bot's memory out of swap, and the host
		// would then take the memory it is short of from Paper instead.
		"--memory", "512m", "--cpus", "1", "--cpu-shares", "256", "--oom-score-adj", "500", "--pids-limit", "128",
		"--security-opt", "no-new-privileges:true", "--cap-drop", "ALL", "--user", "10001:10001", "--network", "none",
		// The image's code and the bot's config stay exactly as the image has them.
		"--read-only", "--tmpfs", botScratchTmpfs,
		"--log-driver", "journald", "--log-opt", "tag=" + container,
		"--label", "aiql.component=bot", "--label", "aiql.bot=" + name,
		"--env", "AIQL_TRANSACTION_AUTHORITY=false", "--env", "AIQL_LIVE_EFFECT=none",
		"--mount", "type=bind,source=" + state + ",target=" + botStateMount,
		"--mount", "type=bind,source=" + market + ",target=" + containerWorkspace + "/data/market,readonly",
		"--tmpfs", botRealtimeTmpfs,
		"--mount", "type=bind,source=" + filepath.Dir(botMarketSocket) + ",target=" + botMarketMount + ",readonly",
		"--entrypoint", botPython, image, "-B", botScript, "run", "--config", config, "--state-dir", botStateMount}
	if _, err := hostRun(ctx, cfg, "bot_container_start_failed", 2*time.Minute, "docker", args...); err != nil {
		// What docker created but could not start is not a bot: remove it, so
		// the market service is not kept running for it.
		_, _ = hostRun(ctx, cfg, "bot_container_remove_failed", 60*time.Second, "docker", "rm", "-f", container)
		botMarketRelease(ctx, cfg)
		return nil, err
	}
	// While a bot exists the data job fetches what the bots read (bot_data.go).
	// Enabled again on every start, so a release that changed the timer takes
	// effect. The job carries no trading duty: a timer that cannot be turned
	// on is reported in the result and `bot-status`, and the bot runs.
	job := "scheduled"
	for _, verb := range []string{"enable", "restart"} {
		if _, err := hostRun(ctx, cfg, "bot_data_timer_failed", 30*time.Second, "systemctl", verb, botDataTimer); err != nil {
			job = "unavailable"
			break
		}
	}
	return botSafety(map[string]any{"status": "bot_started", "bot": name, "container": container, "image_digest": image, "market_service": "running", "data_job": job}), nil
}

// BotStop stops and removes one bot's container; its book stays on disk. The
// market data service stops with the last bot.
func BotStop(ctx context.Context, cfg Config, name string) (map[string]any, error) {
	if !botName.MatchString(name) {
		return nil, fail("control_arguments_invalid")
	}
	unlock, err := botLock(ctx, cfg)
	if err != nil {
		return nil, err
	}
	defer unlock()
	container := botContainerPrefix + name
	_, _ = hostRun(ctx, cfg, "bot_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", container)
	if _, err := hostRun(ctx, cfg, "bot_container_remove_failed", 60*time.Second, "docker", "rm", "-f", container); err != nil {
		return nil, err
	}
	return botSafety(map[string]any{"status": "bot_stopped", "bot": name, "container": container, "market_service": botMarketRelease(ctx, cfg)}), nil
}

// BotStatus lists every bot that has a state directory (its container state,
// whether it runs the host's current image and, when it is running, the bot's
// own summary of its book), the market data service they share, what the data
// job fetched today and on the trading day before, and the host's memory.
func BotStatus(ctx context.Context, cfg Config) (map[string]any, error) {
	entries, err := os.ReadDir(botRoot(cfg))
	if err != nil && !os.IsNotExist(err) {
		return nil, fail("bot_storage_unavailable")
	}
	names := []string{}
	for _, entry := range entries {
		if entry.IsDir() && botName.MatchString(entry.Name()) {
			names = append(names, entry.Name())
		}
	}
	sort.Strings(names)
	// A pointer that is absent or cannot be read is "", which no image equals.
	current, _ := deploymentPointer(cfg, "paper")
	bots := []map[string]any{}
	for _, name := range names {
		container := botContainerPrefix + name
		item := map[string]any{"bot": name, "container": container, "state": "absent"}
		if raw, err := hostRun(ctx, cfg, "bot_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.State.Status}} {{.Image}} {{.RestartCount}}", container); err == nil {
			fields := strings.Fields(string(raw))
			if len(fields) == 3 {
				item["state"], item["image_digest"], item["restart_count"] = fields[0], fields[1], fields[2]
				// After a release a bot keeps its old image until bot-start replaces it.
				item["image_current"] = fields[1] == current
			}
		}
		if item["state"] == "running" {
			result, err := cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"exec", container, botPython, "-B", botScript, "status", "--state-dir", botStateMount}, Timeout: 30 * time.Second, ExtraFiles: []*os.File{}})
			var envelope struct {
				Status string         `json:"status"`
				Data   map[string]any `json:"data"`
			}
			item["book"] = "unavailable"
			if line := lastLine(result.Stdout); err == nil && result.ExitCode == 0 && len(line) <= botSummaryMax && json.Unmarshal(line, &envelope) == nil && envelope.Status == "ok" {
				if book, ok := botSummary(envelope.Data, botSummaryDepth); ok {
					// A bot names itself after its state directory, which is the
					// same mount point in every container; the host knows the name.
					if summary, isMap := book.(map[string]any); isMap {
						delete(summary, "name")
					}
					item["book"] = book
				}
			}
		}
		bots = append(bots, item)
	}
	units := hostUnits(ctx, cfg, []string{botMarketUnit, botDataTimer, botDataService})
	market := map[string]any{"unit": units[botMarketUnit], "listening": hostBrokerListening(botMarketSocket), "service": "unavailable"}
	if market["listening"] == true {
		if answer, err := botMarketAsk(ctx, botMarketSocket); err == nil {
			market["service"] = answer
		}
	}
	job := botDataReport(cfg)
	job["timer"], job["unit"] = units[botDataTimer], units[botDataService]
	return botSafety(map[string]any{"status": "observed", "bots": bots, "market_service": market, "data_job": job, "host_memory": hostMemory()}), nil
}

// askBotMarket sends the service its one status request and returns only the
// fields it is known to report, as plain values: one line out, one bounded
// line back, within a few seconds. The request never reaches the broker.
func askBotMarket(ctx context.Context, socket string) (map[string]any, error) {
	dialer := net.Dialer{Timeout: 3 * time.Second}
	connection, err := dialer.DialContext(ctx, "unix", socket)
	if err != nil {
		return nil, err
	}
	defer connection.Close()
	if err := connection.SetDeadline(time.Now().Add(5 * time.Second)); err != nil {
		return nil, err
	}
	if _, err := connection.Write([]byte(botMarketStatus)); err != nil {
		return nil, err
	}
	raw, err := io.ReadAll(io.LimitReader(connection, botMarketAnswerMax+1))
	if err != nil || len(raw) > botMarketAnswerMax {
		return nil, errors.New("market service answer unreadable")
	}
	var envelope struct {
		Tool    string         `json:"tool"`
		Command string         `json:"command"`
		Status  string         `json:"status"`
		Data    map[string]any `json:"data"`
	}
	if json.Unmarshal(bytes.TrimSpace(raw), &envelope) != nil || envelope.Tool != "market" || envelope.Command != "serve-status" || envelope.Status != "ok" {
		return nil, errors.New("market service answer invalid")
	}
	answer := map[string]any{}
	// The opening_window_* fields say whether today's opening window was
	// collected from trades and whether it agreed with the broker's own bars
	// after the close: fixed words and a count, never a price.
	for _, key := range []string{"session_open", "login_approved", "logins_today", "daily_login_limit", "uptime_seconds", "requests_served", "requests_failed", "last_error"} {
		switch value := envelope.Data[key].(type) {
		case bool, float64:
			answer[key] = value
		case string:
			if botMarketCode.MatchString(value) {
				answer[key] = value
			}
		}
	}
	// Each of these is kept only in its own shape: three fixed words, and a
	// count of bars that is a whole number no larger than a window has bars.
	for _, key := range []string{"opening_window_watch", "opening_window_check", "opening_window_check_signal_prices"} {
		if value, ok := envelope.Data[key].(string); ok && botMarketCode.MatchString(value) {
			answer[key] = value
		}
	}
	if value, ok := envelope.Data["opening_window_check_differing_bars"].(float64); ok && value >= 0 && value <= 30 && value == math.Trunc(value) {
		answer["opening_window_check_differing_bars"] = value
	}
	for _, key := range []string{"last_error_command", "last_error_stage", "last_error_exception"} {
		if value, ok := envelope.Data[key].(string); ok && botMarketWord.MatchString(value) {
			answer[key] = value
		}
	}
	return answer, nil
}

// botSummary keeps of a bot's own summary what is safe to hand to the reader
// of a host action: truth values, numbers, empty or code-like words, and
// small maps and lists of those. Anything else is left out, never rewritten.
func botSummary(value any, depth int) (any, bool) {
	switch typed := value.(type) {
	case nil:
		return nil, true
	case bool, float64:
		return typed, true
	case string:
		return typed, typed == "" || botSummaryWord.MatchString(typed)
	case []any:
		if depth == 0 {
			return nil, false
		}
		kept := []any{}
		for _, item := range typed {
			if len(kept) == botSummaryItems {
				break
			}
			if safe, ok := botSummary(item, depth-1); ok {
				kept = append(kept, safe)
			}
		}
		return kept, true
	case map[string]any:
		if depth == 0 {
			return nil, false
		}
		keys := make([]string, 0, len(typed))
		for key := range typed {
			if botSummaryKey.MatchString(key) {
				keys = append(keys, key)
			}
		}
		sort.Strings(keys)
		kept := map[string]any{}
		for _, key := range keys {
			if len(kept) == botSummaryKeys {
				break
			}
			if safe, ok := botSummary(typed[key], depth-1); ok {
				kept[key] = safe
			}
		}
		return kept, true
	}
	return nil, false
}

func lastLine(raw []byte) []byte {
	lines := strings.Split(strings.TrimSpace(string(raw)), "\n")
	return []byte(lines[len(lines)-1])
}
