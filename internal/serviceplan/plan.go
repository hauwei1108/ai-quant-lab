// Package serviceplan 將已 hash-bind 的 Contract JSON projection、Registry 與 TAIFEX
// 年度日曆一次載入，展開單一交易日的有限 Go Job 計畫。
package serviceplan

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

type Template struct {
	ScheduleID     string
	Session        string
	ScheduledTime  string
	CycleDayOffset int
}
type Job struct {
	ScheduleID    string
	Session       string
	ScheduledAt   time.Time
	WindowEnd     time.Time
	Cadence       time.Duration
	TradingDate   string
	Attempt       int
	TriggerKind   string
	CrossMidnight bool
}
type Occurrence struct {
	ID string
	At time.Time
}
type Plan struct {
	TradingDate string
	Jobs        []Job
}
type Loaded struct {
	calendar  tradingcalendar.Calendar
	templates []Template
	startDate time.Time
	endDate   time.Time
}
type rawConfig struct {
	SchemaVersion *int           `json:"schema_version"`
	RuntimeID     *string        `json:"runtime_id"`
	Timezone      *string        `json:"timezone"`
	Service       *rawService    `json:"service"`
	Contract      *rawContract   `json:"contract"`
	Calendar      *rawCalendar   `json:"calendar"`
	Registry      *rawSource     `json:"registry"`
	Plan          *rawPlan       `json:"plan"`
	Schedules     *[]rawSchedule `json:"schedules"`
}
type rawPlan struct {
	StartDate *string `json:"start_date"`
	EndDate   *string `json:"end_date"`
}
type rawService struct {
	Name          *string `json:"name"`
	Account       *string `json:"account"`
	StartType     *string `json:"start_type"`
	RequiredState *string `json:"required_state"`
	BinaryPath    *string `json:"binary_path"`
}
type rawContract struct {
	Path       *string `json:"path"`
	SHA256     *string `json:"sha256"`
	ContractID *string `json:"contract_id"`
	Version    *string `json:"version"`
}
type rawCalendar struct {
	Path       *string `json:"path"`
	SHA256     *string `json:"sha256"`
	CalendarID *string `json:"calendar_id"`
	Year       *int    `json:"year"`
	Market     *string `json:"market"`
}
type rawSource struct {
	Path   *string `json:"path"`
	SHA256 *string `json:"sha256"`
}
type rawSchedule struct {
	ScheduleID     *string `json:"schedule_id"`
	Session        *string `json:"session"`
	ScheduledTime  *string `json:"scheduled_time"`
	CycleDayOffset *int    `json:"cycle_day_offset"`
}

func Load(path string) (Loaded, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		return Loaded{}, fmt.Errorf("read runtime config: %w", err)
	}
	return Decode(filepath.Dir(path), content)
}
func Decode(base string, content []byte) (Loaded, error) {
	var raw rawConfig
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return Loaded{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Loaded{}, errors.New("runtime config has trailing JSON")
	}
	if raw.SchemaVersion == nil || raw.RuntimeID == nil || raw.Timezone == nil || raw.Service == nil || raw.Contract == nil || raw.Calendar == nil || raw.Registry == nil || raw.Plan == nil || raw.Schedules == nil {
		return Loaded{}, errors.New("runtime config missing required field")
	}
	if *raw.SchemaVersion != 1 || *raw.RuntimeID != "AIQuantLabRuntime" || *raw.Timezone != "Asia/Taipei" || !validService(*raw.Service) || !validContract(*raw.Contract) || !validCalendar(*raw.Calendar) || !validSource(*raw.Registry) {
		return Loaded{}, errors.New("runtime config is invalid")
	}
	contractPath := resolve(base, *raw.Contract.Path)
	calendarPath := resolve(base, *raw.Calendar.Path)
	registryPath := resolve(base, *raw.Registry.Path)
	if err := verifyHash(contractPath, *raw.Contract.SHA256); err != nil {
		return Loaded{}, fmt.Errorf("contract hash binding: %w", err)
	}
	if err := verifyHash(calendarPath, *raw.Calendar.SHA256); err != nil {
		return Loaded{}, fmt.Errorf("calendar hash binding: %w", err)
	}
	if err := verifyHash(registryPath, *raw.Registry.SHA256); err != nil {
		return Loaded{}, fmt.Errorf("registry hash binding: %w", err)
	}
	if err := verifyRegistryProjection(registryPath); err != nil {
		return Loaded{}, err
	}
	calendar, err := tradingcalendar.Load(calendarPath)
	if err != nil {
		return Loaded{}, err
	}
	if calendar.ID() != *raw.Calendar.CalendarID || calendar.Year() != *raw.Calendar.Year || calendar.Market() != *raw.Calendar.Market {
		return Loaded{}, errors.New("calendar projection does not match calendar")
	}
	templates, err := decodeTemplates(*raw.Schedules)
	if err != nil {
		return Loaded{}, err
	}
	startDate, endDate, err := decodePlan(*raw.Plan, calendar.Year())
	if err != nil {
		return Loaded{}, err
	}
	return Loaded{calendar: calendar, templates: templates, startDate: startDate, endDate: endDate}, nil
}
func (l Loaded) Templates() []Template { return append([]Template(nil), l.templates...) }
func (l Loaded) ExpandRange() ([]Plan, error) {
	if l.startDate.IsZero() || l.endDate.IsZero() {
		return nil, errors.New("schedule plan range is unavailable")
	}
	plans := make([]Plan, 0, int(l.endDate.Sub(l.startDate).Hours()/24)+1)
	for date := l.startDate; !date.After(l.endDate); date = date.AddDate(0, 0, 1) {
		plan, err := l.Expand(date)
		if err != nil {
			return nil, err
		}
		if len(plan.Jobs) != 0 {
			plans = append(plans, plan)
		}
	}
	return plans, nil
}
func (l Loaded) Expand(date time.Time) (Plan, error) {
	open, err := l.calendar.IsTradingDate(date)
	if err != nil {
		return Plan{}, err
	}
	local := date.In(mustTaipei())
	tradingDate := local.Format("2006-01-02")
	if !open {
		return Plan{TradingDate: tradingDate, Jobs: []Job{}}, nil
	}
	jobs := make([]Job, 0, 21)
	for _, template := range l.templates {
		if template.ScheduleID == "day-exposure-monitor" {
			jobs = append(jobs, windowJob(template, tradingDate, local, 8, 45, local, 13, 45))
			continue
		}
		if template.ScheduleID == "night-exposure-monitor" {
			end := local.AddDate(0, 0, 1)
			jobs = append(jobs, windowJob(template, tradingDate, local, 15, 0, end, 4, 45))
			continue
		}
		if template.ScheduledTime == "" {
			continue
		}
		at := scheduledAt(local, template.ScheduledTime, template.CycleDayOffset)
		jobs = append(jobs, Job{ScheduleID: template.ScheduleID, Session: template.Session, ScheduledAt: at, TradingDate: tradingDate, Attempt: 1, TriggerKind: "primary", CrossMidnight: template.CycleDayOffset == 1})
		if retry, ok := retryAt(template.ScheduleID, local); ok {
			jobs = append(jobs, Job{ScheduleID: template.ScheduleID, Session: template.Session, ScheduledAt: retry, TradingDate: tradingDate, Attempt: 1, TriggerKind: "missing_start_retry", CrossMidnight: template.CycleDayOffset == 1})
		}
	}
	sort.SliceStable(jobs, func(i, j int) bool {
		if jobs[i].ScheduledAt.Equal(jobs[j].ScheduledAt) {
			if jobs[i].ScheduleID == jobs[j].ScheduleID {
				return jobs[i].Attempt < jobs[j].Attempt
			}
			return jobs[i].ScheduleID < jobs[j].ScheduleID
		}
		return jobs[i].ScheduledAt.Before(jobs[j].ScheduledAt)
	})
	return Plan{TradingDate: tradingDate, Jobs: jobs}, nil
}

// ResolveAttempt 將 retry trigger 轉成 Ops Claim attempt。缺 Start 時仍使用
// attempt 1；先前 lease expired 時才使用 attempt 2；其他狀態一律短路。
func (j Job) ResolveAttempt(state string, priorAttempt int) (int, bool) {
	if j.TriggerKind != "missing_start_retry" {
		return j.Attempt, j.Attempt >= 1
	}
	switch state {
	case "missing":
		return 1, true
	case "expired":
		if priorAttempt == 1 {
			return 2, true
		}
	}
	return 0, false
}

// Occurrences 為 monitor window 產生程序內唯一 wake identity；整個 window
// 仍只取得一筆 Ops Claim，避免重複 schedule_id 撞上 SQLite 唯一鍵。
func (j Job) Occurrences() []Occurrence {
	if j.TriggerKind != "monitor_window" {
		return []Occurrence{{ID: occurrenceID(j.ScheduleID, j.ScheduledAt), At: j.ScheduledAt}}
	}
	if j.Cadence <= 0 || j.WindowEnd.Before(j.ScheduledAt) {
		return nil
	}
	items := make([]Occurrence, 0, int(j.WindowEnd.Sub(j.ScheduledAt)/j.Cadence)+1)
	for at := j.ScheduledAt; !at.After(j.WindowEnd); at = at.Add(j.Cadence) {
		items = append(items, Occurrence{ID: occurrenceID(j.ScheduleID, at), At: at})
	}
	return items
}

func occurrenceID(scheduleID string, at time.Time) string {
	return scheduleID + "@" + at.Format(time.RFC3339)
}
func (p Plan) Runnable(primaryTerminal func(string) bool) []Job {
	jobs := make([]Job, 0, len(p.Jobs))
	for _, job := range p.Jobs {
		if job.TriggerKind == "missing_start_retry" && primaryTerminal != nil && primaryTerminal(job.ScheduleID) {
			continue
		}
		jobs = append(jobs, job)
	}
	return jobs
}
func decodeTemplates(raw []rawSchedule) ([]Template, error) {
	expected := map[string]Template{"day-pre-market": {"day-pre-market", "day", "08:15", 0}, "day-open-state-gate": {"day-open-state-gate", "day", "08:45", 0}, "day-close-state-gate": {"day-close-state-gate", "day", "13:45", 0}, "day-exposure-monitor": {"day-exposure-monitor", "day", "", 0}, "day-post-market": {"day-post-market", "day", "18:45", 0}, "night-pre-session": {"night-pre-session", "night", "14:15", 0}, "night-entry-state-gate": {"night-entry-state-gate", "night", "15:00", 0}, "night-exposure-monitor": {"night-exposure-monitor", "night", "", 0}, "night-force-flat-precheck": {"night-force-flat-precheck", "night", "04:45", 1}, "night-force-flat-primary": {"night-force-flat-primary", "night", "04:50", 1}, "night-force-flat-safety": {"night-force-flat-safety", "night", "04:55", 1}, "night-zero-exposure-verification": {"night-zero-exposure-verification", "night", "05:00", 1}, "night-post-session": {"night-post-session", "night", "05:10", 1}}
	if len(raw) != len(expected) {
		return nil, errors.New("schedule projection count is invalid")
	}
	out := make([]Template, 0, len(raw))
	for _, item := range raw {
		if item.ScheduleID == nil || item.Session == nil || item.CycleDayOffset == nil {
			return nil, errors.New("schedule projection missing required field")
		}
		timeValue := ""
		if item.ScheduledTime != nil {
			timeValue = *item.ScheduledTime
		}
		got := Template{*item.ScheduleID, *item.Session, timeValue, *item.CycleDayOffset}
		want, ok := expected[got.ScheduleID]
		if !ok || got != want {
			return nil, fmt.Errorf("schedule projection is invalid: %s", got.ScheduleID)
		}
		out = append(out, got)
	}
	return out, nil
}
func windowJob(template Template, tradingDate string, startDay time.Time, startHour, startMinute int, endDay time.Time, endHour, endMinute int) Job {
	start := time.Date(startDay.Year(), startDay.Month(), startDay.Day(), startHour, startMinute, 0, 0, mustTaipei())
	end := time.Date(endDay.Year(), endDay.Month(), endDay.Day(), endHour, endMinute, 0, 0, mustTaipei())
	return Job{ScheduleID: template.ScheduleID, Session: template.Session, ScheduledAt: start, WindowEnd: end, Cadence: 5 * time.Minute, TradingDate: tradingDate, Attempt: 1, TriggerKind: "monitor_window", CrossMidnight: end.Day() != start.Day()}
}

func decodePlan(value rawPlan, year int) (time.Time, time.Time, error) {
	if value.StartDate == nil || value.EndDate == nil {
		return time.Time{}, time.Time{}, errors.New("schedule plan range is incomplete")
	}
	start, err := time.ParseInLocation("2006-01-02", *value.StartDate, mustTaipei())
	if err != nil {
		return time.Time{}, time.Time{}, errors.New("schedule plan start date is invalid")
	}
	end, err := time.ParseInLocation("2006-01-02", *value.EndDate, mustTaipei())
	if err != nil || start.Year() != year || end.Year() != year || end.Before(start) {
		return time.Time{}, time.Time{}, errors.New("schedule plan range is invalid")
	}
	return start, end, nil
}
func retryAt(id string, date time.Time) (time.Time, bool) {
	values := map[string]string{"day-pre-market": "08:18", "day-open-state-gate": "08:48", "day-close-state-gate": "13:48", "day-post-market": "18:50", "night-pre-session": "14:18", "night-entry-state-gate": "15:03", "night-force-flat-primary": "04:52", "night-post-session": "05:14"}
	value, ok := values[id]
	if !ok {
		return time.Time{}, false
	}
	offset := 0
	if strings.HasPrefix(id, "night-force-flat") || id == "night-post-session" {
		offset = 1
	}
	return scheduledAt(date, value, offset), true
}
func scheduledAt(date time.Time, hhmm string, offset int) time.Time {
	var hour, minute int
	_, _ = fmt.Sscanf(hhmm, "%d:%d", &hour, &minute)
	return time.Date(date.Year(), date.Month(), date.Day()+offset, hour, minute, 0, 0, mustTaipei())
}
func validService(v rawService) bool {
	return v.Name != nil && v.Account != nil && v.StartType != nil && v.RequiredState != nil && v.BinaryPath != nil && *v.Name == "AIQuantLabRuntime" && *v.Account == "NT AUTHORITY\\LocalService" && *v.StartType == "Manual" && *v.RequiredState == "Stopped" && required(*v.BinaryPath)
}
func validContract(v rawContract) bool {
	return v.Path != nil && v.SHA256 != nil && v.ContractID != nil && v.Version != nil && required(*v.Path) && validSHA(*v.SHA256) && *v.ContractID == "tmf-experimental-paper-automation-validation" && *v.Version == "2.13.3"
}
func validCalendar(v rawCalendar) bool {
	return v.Path != nil && v.SHA256 != nil && v.CalendarID != nil && v.Year != nil && v.Market != nil && required(*v.Path) && validSHA(*v.SHA256) && *v.CalendarID == "taifex-futures-market-calendar" && *v.Year == 2026 && *v.Market == "TAIFEX"
}
func validSource(v rawSource) bool {
	return v.Path != nil && v.SHA256 != nil && required(*v.Path) && validSHA(*v.SHA256)
}
func verifyHash(path, want string) error {
	content, err := os.ReadFile(path)
	if err != nil {
		return err
	}
	sum := sha256.Sum256(content)
	if hex.EncodeToString(sum[:]) != want {
		return errors.New("sha256 drift")
	}
	return nil
}
func verifyRegistryProjection(path string) error {
	content, err := os.ReadFile(path)
	if err != nil {
		return fmt.Errorf("read registry projection: %w", err)
	}
	requiredSections := map[string][]string{
		"tmf_experimental_paper_intraday_exposure_monitor": {
			"exposure_wake_interval_minutes: 5",
			"schedule_rule: FREQ=WEEKLY;BYDAY=MO,TU,WE,TH,FR;BYHOUR=8,9,10,11,12,13;BYMINUTE=0,5,10,15,20,25,30,35,40,45,50,55",
			"external_market_window: 台北時間有交易工作日08:45–13:45",
		},
		"tmf_night_experimental_paper_exposure_monitor": {
			"exposure_wake_interval_minutes: 5",
			"schedule_window: 有效夜盤15:00至次日04:45，04:45後由分層歸零接管",
		},
	}
	for key, expected := range requiredSections {
		section := registrySection(string(content), key)
		if section == nil {
			return fmt.Errorf("registry schedule section is missing: %s", key)
		}
		for _, line := range expected {
			if _, ok := section[line]; !ok {
				return fmt.Errorf("registry schedule projection drift: %s", key)
			}
		}
	}
	return nil
}
func registrySection(content, key string) map[string]struct{} {
	lines := strings.Split(strings.ReplaceAll(content, "\r\n", "\n"), "\n")
	start := -1
	for index, line := range lines {
		if line == "  "+key+":" {
			start = index + 1
			break
		}
	}
	if start < 0 {
		return nil
	}
	section := map[string]struct{}{}
	for _, line := range lines[start:] {
		if strings.HasPrefix(line, "  ") && !strings.HasPrefix(line, "    ") && strings.HasSuffix(strings.TrimSpace(line), ":") {
			break
		}
		if trimmed := strings.TrimSpace(line); trimmed != "" {
			section[trimmed] = struct{}{}
		}
	}
	return section
}
func resolve(base, path string) string {
	if filepath.IsAbs(path) {
		return filepath.Clean(path)
	}
	return filepath.Clean(filepath.Join(base, path))
}
func required(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && !strings.ContainsRune(value, '\x00')
}
func validSHA(value string) bool {
	if len(value) != 64 {
		return false
	}
	for _, r := range value {
		if !(r >= '0' && r <= '9' || r >= 'a' && r <= 'f') {
			return false
		}
	}
	return true
}
func mustTaipei() *time.Location {
	location, err := time.LoadLocation("Asia/Taipei")
	if err != nil {
		panic(err)
	}
	return location
}
