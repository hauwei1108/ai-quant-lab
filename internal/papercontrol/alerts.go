package papercontrol

import (
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// The Owner's alert record is local. Every alert is one de-identified JSON file
// under <StateDir>/alerts until `acknowledge-alerts` moves it to
// alerts/acknowledged, and the same JSON reaches the journal at err priority
// through systemd-cat (`journalctl -t aiql-alert -p err`). Nothing here sends
// anything out: the LINE push (line_notify.go) is a separate reader of these
// files, on its own timer. Nothing here holds trading locks or changes a
// result: a sink failure is reported, never retried into trading.
const (
	alertsDirectory          = "alerts"
	alertsAcknowledged       = "acknowledged"
	alertMaximumPending      = 512
	alertMaximumAcknowledged = 256
	alertMaximumBytes        = 16 * 1024
	alertJournalTag          = "aiql-alert"
	alertSummaryLimit        = 20
)

var (
	alertToken = regexp.MustCompile(`^[a-z][a-z0-9_-]{0,31}$`)
	// alertFile is the shape of a recorded alert's name: UTC stamp, component,
	// status and the first eight hex digits of the nonce.
	alertFile = regexp.MustCompile(`^[0-9]{8}T[0-9]{6}Z-[a-z][a-z0-9_-]{0,31}-[a-z][a-z0-9_-]{0,31}-[a-f0-9]{8}\.json$`)
)

type alertRecord struct {
	File       string `json:"file"`
	Component  string `json:"component"`
	Status     string `json:"status"`
	Severity   string `json:"severity"`
	Category   string `json:"category,omitempty"`
	ObservedAt string `json:"observed_at"`
}

// recordAlert writes the message to the alert directory and the journal. The
// file is the record; the journal line is best effort and reported in the
// second result. The error names only a failed or refused file write.
func recordAlert(ctx context.Context, cfg Config, message map[string]any) (string, bool, error) {
	raw, err := json.Marshal(message)
	if err != nil || len(raw) > alertMaximumBytes {
		return "", false, fail("alert_message_invalid")
	}
	journal := alertJournal(ctx, cfg, raw)
	if cfg.StateDir == "" {
		return "", journal, fail("alert_record_failed")
	}
	dir := filepath.Join(cfg.StateDir, alertsDirectory)
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return "", journal, fail("alert_record_failed")
	}
	pending, err := alertFiles(dir)
	if err != nil {
		return "", journal, fail("alert_record_failed")
	}
	if len(pending) >= alertMaximumPending {
		return "", journal, fail("alert_spool_full")
	}
	nonce := recoveryNonce()
	if nonce == "" {
		return "", journal, fail("alert_record_failed")
	}
	name := alertFileName(message, nonce)
	temporary := filepath.Join(dir, ".alert-"+nonce)
	if err := os.WriteFile(temporary, append(raw, '\n'), 0o600); err != nil {
		return "", journal, fail("alert_record_failed")
	}
	if err := os.Rename(temporary, filepath.Join(dir, name)); err != nil {
		_ = os.Remove(temporary)
		return "", journal, fail("alert_record_failed")
	}
	return name, journal, nil
}

func alertJournal(ctx context.Context, cfg Config, raw []byte) bool {
	if cfg.Runner == nil {
		return false
	}
	ctx, cancel := context.WithTimeout(ctx, 2*time.Second)
	defer cancel()
	// An explicit empty ExtraFiles keeps the owned trading locks out of the child.
	result, err := cfg.Runner.Run(ctx, Command{Name: "systemd-cat", Args: []string{"-t", alertJournalTag, "-p", "err"}, Input: append(raw, '\n'), ExtraFiles: []*os.File{}, Timeout: 2 * time.Second})
	return err == nil && result.ExitCode == 0
}

// alertFileName sorts by time and names the alert without any private field.
func alertFileName(message map[string]any, nonce string) string {
	stamp := "00000000T000000Z"
	if at, err := time.Parse(time.RFC3339Nano, recoveryString(recoveryObject(message), "observed_at")); err == nil {
		stamp = at.UTC().Format("20060102T150405Z")
	}
	component, status := recoveryString(recoveryObject(message), "component"), recoveryString(recoveryObject(message), "status")
	if !alertToken.MatchString(component) {
		component = "alert"
	}
	if !alertToken.MatchString(status) {
		status = "unknown"
	}
	return stamp + "-" + component + "-" + status + "-" + nonce[:8] + ".json"
}

// alertFiles lists the alert files of one directory, oldest first (names start
// with the UTC timestamp). Symlinks and other entries are ignored.
func alertFiles(dir string) ([]string, error) {
	entries, err := os.ReadDir(dir)
	if err != nil {
		if os.IsNotExist(err) {
			return nil, nil
		}
		return nil, err
	}
	names := []string{}
	for _, entry := range entries {
		if entry.Type().IsRegular() && strings.HasSuffix(entry.Name(), ".json") {
			names = append(names, entry.Name())
		}
	}
	sort.Strings(names)
	return names, nil
}

// alertSummary is the status projection: how many alerts wait for the Owner
// and the newest few, read back from the files themselves. A directory that
// cannot be read is reported as "unknown" with a code, never as no alerts.
func alertSummary(cfg Config) (any, []alertRecord, string) {
	latest := []alertRecord{}
	if cfg.StateDir == "" {
		return "unknown", latest, "alerts_unreadable"
	}
	dir := filepath.Join(cfg.StateDir, alertsDirectory)
	names, err := alertFiles(dir)
	if err != nil {
		return "unknown", latest, "alerts_unreadable"
	}
	for i := len(names) - 1; i >= 0 && len(latest) < alertSummaryLimit; i-- {
		record := alertRecord{File: names[i], Component: "invalid", Status: "invalid"}
		if raw, err := readBounded(filepath.Join(dir, names[i]), alertMaximumBytes); err == nil {
			var message recoveryObject
			if json.Unmarshal(raw, &message) == nil {
				record.Component, record.Status, record.ObservedAt = recoveryString(message, "component"), recoveryString(message, "status"), recoveryString(message, "observed_at")
				record.Severity, record.Category = alertSeverity(record.Status), recoveryString(message, "category")
			}
		}
		latest = append(latest, record)
	}
	return len(names), latest, ""
}

// alertPendingToday reports whether a pending alert of the same component and
// status was already recorded on the current Taipei trading day. It is the
// only deduplication while the Runtime receipt cannot answer.
func alertPendingToday(cfg Config, component, status string, now time.Time) bool {
	if cfg.StateDir == "" {
		return false
	}
	names, err := alertFiles(filepath.Join(cfg.StateDir, alertsDirectory))
	if err != nil {
		return false
	}
	day := now.In(paperday.Taipei()).Format(time.DateOnly)
	for _, name := range names {
		if !alertFile.MatchString(name) || !strings.Contains(name, "-"+component+"-"+status+"-") {
			continue
		}
		at, err := time.Parse("20060102T150405Z", name[:16])
		if err == nil && at.In(paperday.Taipei()).Format(time.DateOnly) == day {
			return true
		}
	}
	return false
}

// AcknowledgeAlerts moves the pending alerts into alerts/acknowledged and keeps
// the newest alertMaximumAcknowledged there. With a file name (the newest one
// the Owner saw in status) only alerts up to that name move, so an alert that
// arrived since is never counted as seen. It is the Owner's receipt: it
// changes no trading state and takes only the notification lock.
func (c *Controller) AcknowledgeAlerts(ctx context.Context, through string) (map[string]any, error) {
	if through != "" && !alertFile.MatchString(through) {
		return nil, fail("alert_name_invalid")
	}
	unlock, err := c.cfg.Locks.Lock(ctx, filepath.Join(c.cfg.StateDir, "agent-paper-notification.lock"), time.Second)
	if err != nil {
		return nil, err
	}
	defer unlock()
	dir := filepath.Join(c.cfg.StateDir, alertsDirectory)
	pending, err := alertFiles(dir)
	if err != nil {
		return nil, fail("alert_record_failed")
	}
	archive := filepath.Join(dir, alertsAcknowledged)
	if len(pending) > 0 && (through == "" || pending[0] <= through) {
		if err := os.MkdirAll(archive, 0o700); err != nil {
			return nil, fail("alert_record_failed")
		}
	}
	moved, left := 0, 0
	for _, name := range pending {
		if through != "" && name > through {
			left++
			continue
		}
		if err := os.Rename(filepath.Join(dir, name), filepath.Join(archive, name)); err != nil {
			return nil, fail("alert_record_failed")
		}
		moved++
	}
	kept, err := alertFiles(archive)
	if err != nil {
		return nil, fail("alert_record_failed")
	}
	for len(kept) > alertMaximumAcknowledged {
		if err := os.Remove(filepath.Join(archive, kept[0])); err != nil {
			return nil, fail("alert_record_failed")
		}
		kept = kept[1:]
	}
	return map[string]any{"status": "alerts_acknowledged", "acknowledged": moved, "pending": left, "retained": len(kept), "transaction_authority": false, "live_effect": "none"}, nil
}
