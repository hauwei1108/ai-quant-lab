// Package tradingcalendar 提供版本化 TAIFEX 年度交易日曆的離線、嚴格載入。
// 它不會連網更新公告；未知年度與不完整日曆一律 fail closed。
package tradingcalendar

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"strings"
	"time"
)

const taipei = "Asia/Taipei"

var taipeiLocation = time.FixedZone(taipei, 8*60*60)

type Calendar struct {
	id           string
	version      string
	year         int
	market       string
	knownThrough time.Time
	closed       map[string]struct{}
}
type rawCalendar struct {
	CalendarID    *string           `json:"calendar_id"`
	Version       *string           `json:"version"`
	Year          *int              `json:"year"`
	Market        *string           `json:"market"`
	KnownThrough  *string           `json:"known_through"`
	Scheduled     *[]string         `json:"scheduled_non_trading_dates"`
	Extraordinary *[]rawClosure     `json:"extraordinary_non_trading_dates"`
	Sources       *[]rawSource      `json:"sources"`
	RuntimePolicy *rawRuntimePolicy `json:"runtime_policy"`
}
type rawClosure struct {
	Date        *string `json:"date"`
	Reason      *string `json:"reason"`
	AnnouncedAt *string `json:"announced_at"`
}
type rawSource struct {
	Title       *string `json:"title"`
	URL         *string `json:"url"`
	PublishedAt *string `json:"published_at"`
}
type rawRuntimePolicy struct {
	Weekends            *bool   `json:"weekends_are_non_trading"`
	FutureVerified      *bool   `json:"future_scheduled_dates_are_verified_as_of_known_through"`
	EmergencyMonitoring *bool   `json:"emergency_closure_monitoring_still_required"`
	UnknownYear         *string `json:"unknown_year_effect"`
}

func Load(path string) (Calendar, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		return Calendar{}, fmt.Errorf("read calendar: %w", err)
	}
	return Decode(content)
}
func Decode(content []byte) (Calendar, error) {
	var raw rawCalendar
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return Calendar{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Calendar{}, errors.New("calendar has trailing JSON")
	}
	if raw.CalendarID == nil || raw.Version == nil || raw.Year == nil || raw.Market == nil || raw.KnownThrough == nil || raw.Scheduled == nil || raw.Extraordinary == nil || raw.Sources == nil || raw.RuntimePolicy == nil {
		return Calendar{}, errors.New("calendar missing required field")
	}
	if *raw.CalendarID != "taifex-futures-market-calendar" || !required(*raw.Version) || *raw.Year < 2000 || *raw.Year > 2200 || *raw.Market != "TAIFEX" {
		return Calendar{}, errors.New("calendar identity is invalid")
	}
	if raw.RuntimePolicy.Weekends == nil || raw.RuntimePolicy.FutureVerified == nil || raw.RuntimePolicy.EmergencyMonitoring == nil || raw.RuntimePolicy.UnknownYear == nil || !*raw.RuntimePolicy.Weekends || !*raw.RuntimePolicy.FutureVerified || !*raw.RuntimePolicy.EmergencyMonitoring || *raw.RuntimePolicy.UnknownYear != "fail_closed" {
		return Calendar{}, errors.New("calendar runtime policy is invalid")
	}
	known, err := parseDate(*raw.KnownThrough)
	if err != nil || known.Year() != *raw.Year {
		return Calendar{}, errors.New("calendar known_through is invalid")
	}
	closed := make(map[string]struct{}, len(*raw.Scheduled)+len(*raw.Extraordinary))
	for _, value := range *raw.Scheduled {
		if err := addClosed(closed, value, *raw.Year); err != nil {
			return Calendar{}, err
		}
	}
	for _, item := range *raw.Extraordinary {
		if item.Date == nil || item.Reason == nil || item.AnnouncedAt == nil || !required(*item.Reason) {
			return Calendar{}, errors.New("extraordinary closure is invalid")
		}
		if _, err := parseDate(*item.AnnouncedAt); err != nil {
			return Calendar{}, errors.New("closure announced_at is invalid")
		}
		if err := addClosed(closed, *item.Date, *raw.Year); err != nil {
			return Calendar{}, err
		}
	}
	return Calendar{id: *raw.CalendarID, version: *raw.Version, year: *raw.Year, market: *raw.Market, knownThrough: known, closed: closed}, nil
}
func (c Calendar) ID() string              { return c.id }
func (c Calendar) Version() string         { return c.version }
func (c Calendar) Year() int               { return c.year }
func (c Calendar) Market() string          { return c.market }
func (c Calendar) KnownThrough() time.Time { return c.knownThrough }
func (c Calendar) IsTradingDate(date time.Time) (bool, error) {
	local, err := inTaipei(date)
	if err != nil {
		return false, err
	}
	if local.Year() != c.year {
		return false, fmt.Errorf("unknown calendar year: %d", local.Year())
	}
	if local.Weekday() == time.Saturday || local.Weekday() == time.Sunday {
		return false, nil
	}
	_, closed := c.closed[local.Format("2006-01-02")]
	return !closed, nil
}
func (c Calendar) PreviousTradingDate(date time.Time) (time.Time, error) {
	local, err := inTaipei(date)
	if err != nil {
		return time.Time{}, err
	}
	for local = local.AddDate(0, 0, -1); ; local = local.AddDate(0, 0, -1) {
		open, e := c.IsTradingDate(local)
		if e != nil {
			return time.Time{}, e
		}
		if open {
			return local, nil
		}
	}
}
func addClosed(values map[string]struct{}, value string, year int) error {
	date, err := parseDate(value)
	if err != nil || date.Year() != year {
		return errors.New("closed date is invalid")
	}
	if _, exists := values[value]; exists {
		return errors.New("duplicate closed date")
	}
	values[value] = struct{}{}
	return nil
}
func parseDate(value string) (time.Time, error) {
	date, err := time.ParseInLocation("2006-01-02", value, taipeiLocation)
	if err != nil || date.Format("2006-01-02") != value {
		return time.Time{}, errors.New("invalid date")
	}
	return date, nil
}
func inTaipei(value time.Time) (time.Time, error) {
	local := value.In(taipeiLocation)
	return time.Date(local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, taipeiLocation), nil
}
func required(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && !strings.ContainsRune(value, '\x00')
}
