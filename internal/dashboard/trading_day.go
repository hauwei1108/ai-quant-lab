package dashboard

import (
	"errors"
	"fmt"
	"path/filepath"
	"regexp"
	"sort"
	"strconv"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/tradingcalendar"
)

// The Dashboard dates Paper evidence by the exchange trading day of its cycle
// (the "cycle trading day"), never by the civil date of a timestamp. The
// calendar is versioned per year (rules/calendars/taifex-YYYY.json) and a
// tradingcalendar.Calendar holds one year, so calendarSet composes the loaded
// years: stepping to the next or previous trading day and the night session
// window cross a year boundary through the exported per-year methods, with
// the same session constants as tradingcalendar/session.go. A year without a
// calendar file is unavailable (errCalendarUnavailable), never guessed.

var errCalendarUnavailable = errors.New("dashboard trading calendar is unavailable")

// calendarFilePattern names the yearly TAIFEX calendar files.
var calendarFilePattern = regexp.MustCompile(`^taifex-([0-9]{4})\.json$`)

// calendarStepLimit bounds a walk to the next or previous trading day; no
// exchange calendar closes for this long.
const calendarStepLimit = 60

// finalizeGrace is how long after the day session close the Runtime keeps
// finalizing a trading date (internal/paperday/portfolio_plan.go plans the
// day finalize from 13:45 while the hour is below 15).
const finalizeGrace = 75 * time.Minute

type calendarSet struct {
	years map[int]tradingcalendar.Calendar
	// loadErr records a calendar file that failed to load; its year stays
	// unavailable.
	loadErr error
}

// loadCalendarSet loads every rules/calendars/taifex-YYYY.json under root.
// A file whose year differs from its name, or that fails the strict
// tradingcalendar decoding, leaves its year unavailable.
func loadCalendarSet(root string) calendarSet {
	set := calendarSet{years: map[int]tradingcalendar.Calendar{}}
	if root == "" {
		return set
	}
	paths, err := filepath.Glob(filepath.Join(root, "rules", "calendars", "taifex-*.json"))
	if err != nil {
		set.loadErr = err
		return set
	}
	sort.Strings(paths)
	for _, path := range paths {
		match := calendarFilePattern.FindStringSubmatch(filepath.Base(path))
		if match == nil {
			continue
		}
		year, _ := strconv.Atoi(match[1])
		calendar, err := tradingcalendar.Load(path)
		if err != nil || calendar.Year() != year {
			set.loadErr = errors.Join(set.loadErr, fmt.Errorf("calendar %d: %w", year, errors.Join(err, errCalendarUnavailable)))
			continue
		}
		set.years[year] = calendar
	}
	return set
}

// civilDay is the Taipei midnight of value's Taipei date.
func civilDay(value time.Time) time.Time {
	local := value.In(taipei)
	return time.Date(local.Year(), local.Month(), local.Day(), 0, 0, 0, 0, taipei)
}

func (c calendarSet) calendar(year int) (tradingcalendar.Calendar, bool) {
	calendar, found := c.years[year]
	return calendar, found
}

// isTradingDay reports whether day (a Taipei date) is an exchange trading day.
func (c calendarSet) isTradingDay(day time.Time) (bool, error) {
	day = civilDay(day)
	calendar, found := c.calendar(day.Year())
	if !found {
		return false, errCalendarUnavailable
	}
	return calendar.IsTradingDate(day)
}

// isTradingDate is isTradingDay for a YYYY-MM-DD date.
func (c calendarSet) isTradingDate(date string) (bool, error) {
	day, err := parseHistoryDate(date)
	if err != nil {
		return false, err
	}
	return c.isTradingDay(day)
}

func (c calendarSet) step(day time.Time, direction int) (time.Time, error) {
	current := civilDay(day)
	for range calendarStepLimit {
		current = current.AddDate(0, 0, direction)
		open, err := c.isTradingDay(current)
		if err != nil {
			return time.Time{}, err
		}
		if open {
			return current, nil
		}
	}
	return time.Time{}, errCalendarUnavailable
}

// next is the first trading day after day.
func (c calendarSet) next(day time.Time) (time.Time, error) { return c.step(day, 1) }

// previous is the last trading day before day.
func (c calendarSet) previous(day time.Time) (time.Time, error) { return c.step(day, -1) }

// window is the session window of a trading day: the day session 08:45 to
// 13:45, the night session from the previous trading day's 15:00 to 05:00 on
// the calendar day after it (tradingcalendar.Calendar.Window).
func (c calendarSet) window(tradingDay time.Time, session string) (tradingcalendar.SessionWindow, error) {
	day := civilDay(tradingDay)
	open, err := c.isTradingDay(day)
	if err != nil {
		return tradingcalendar.SessionWindow{}, err
	}
	if !open {
		return tradingcalendar.SessionWindow{}, errors.New("session trading date is unavailable")
	}
	window := tradingcalendar.SessionWindow{TradingDate: day.Format(time.DateOnly), Session: session}
	switch session {
	case "day":
		window.OpenAt, window.CloseAt = day.Add(8*time.Hour+45*time.Minute), day.Add(13*time.Hour+45*time.Minute)
	case "night":
		previous, err := c.previous(day)
		if err != nil {
			return tradingcalendar.SessionWindow{}, err
		}
		window.OpenAt, window.CloseAt = previous.Add(15*time.Hour), previous.AddDate(0, 0, 1).Add(5*time.Hour)
	default:
		return tradingcalendar.SessionWindow{}, errors.New("unsupported trading session")
	}
	return window, nil
}

// exchangeTradingDateAt is tradingcalendar.Calendar.ExchangeTradingDateAt
// across the loaded years: the trading day a wall-clock instant belongs to in
// the given session. A Friday night resolves to the next trading day.
func (c calendarSet) exchangeTradingDateAt(value time.Time, session string) (time.Time, error) {
	local := value.In(taipei)
	switch session {
	case "day":
		day := civilDay(local)
		open, err := c.isTradingDay(day)
		if err != nil {
			return time.Time{}, err
		}
		if !open || local.Hour() < 8 || local.Hour() > 14 {
			return time.Time{}, errors.New("day session trading date is unavailable")
		}
		return day, nil
	case "night":
		physical := civilDay(local)
		if local.Hour() < 5 {
			physical = physical.AddDate(0, 0, -1)
		} else if local.Hour() < 15 {
			return time.Time{}, errors.New("night session is closed")
		}
		tradingDay, err := c.next(physical)
		if err != nil {
			return time.Time{}, err
		}
		window, err := c.window(tradingDay, "night")
		if err != nil {
			return time.Time{}, err
		}
		if !window.Contains(local) {
			return time.Time{}, errors.New("night session is closed")
		}
		return tradingDay, nil
	}
	return time.Time{}, errors.New("unsupported trading session")
}

// currentCycleDay is the trading day whose cycle is current at now: with T
// the latest trading day on or before now's Taipei date, the next trading day
// once T's night session has opened (T 15:00), T otherwise.
func (c calendarSet) currentCycleDay(now time.Time) (string, error) {
	if now.IsZero() {
		return "", errCalendarUnavailable
	}
	today := civilDay(now)
	latest := today
	open, err := c.isTradingDay(today)
	if err != nil {
		return "", err
	}
	if !open {
		if latest, err = c.previous(today); err != nil {
			return "", err
		}
	}
	if !now.Before(latest.Add(15 * time.Hour)) {
		next, err := c.next(latest)
		if err != nil {
			return "", err
		}
		return next.Format(time.DateOnly), nil
	}
	return latest.Format(time.DateOnly), nil
}

// finalizeDeadline is when the Runtime stops finalizing a trading day: its
// day session close plus finalizeGrace.
func (c calendarSet) finalizeDeadline(date string) (time.Time, error) {
	day, err := parseHistoryDate(date)
	if err != nil {
		return time.Time{}, err
	}
	window, err := c.window(day, "day")
	if err != nil {
		return time.Time{}, err
	}
	return window.CloseAt.Add(finalizeGrace), nil
}

// calendarDay is one listed day of a range: an exchange trading day, or a
// weekday of a year without a calendar file (calendarUnavailable).
type calendarDay struct {
	date                string
	calendarUnavailable bool
}

// tradingDays lists the trading days from from to to (YYYY-MM-DD,
// inclusive), at most maxHistoryDates calendar days. For a year without a
// calendar every Monday to Friday is listed as calendarUnavailable.
func (c calendarSet) tradingDays(from, to string) []calendarDay {
	start, err := parseHistoryDate(from)
	if err != nil {
		return []calendarDay{}
	}
	end, err := parseHistoryDate(to)
	if err != nil || start.After(end) {
		return []calendarDay{}
	}
	result := []calendarDay{}
	scanned := 0
	for current := start; !current.After(end) && scanned < maxHistoryDates; current = current.AddDate(0, 0, 1) {
		scanned++
		open, err := c.isTradingDay(current)
		if err != nil {
			if current.Weekday() != time.Saturday && current.Weekday() != time.Sunday {
				result = append(result, calendarDay{date: current.Format(time.DateOnly), calendarUnavailable: true})
			}
			continue
		}
		if open {
			result = append(result, calendarDay{date: current.Format(time.DateOnly)})
		}
	}
	return result
}

// sessionAt reports the session a wall-clock instant falls in ("day",
// "night"), "" outside every session, and the session's trading day.
func (c calendarSet) sessionAt(value time.Time) (string, time.Time, error) {
	local := value.In(taipei)
	if day, err := c.exchangeTradingDateAt(local, "day"); err == nil {
		window, err := c.window(day, "day")
		if err != nil {
			return "", time.Time{}, err
		}
		if window.Contains(local) {
			return "day", day, nil
		}
	} else if errors.Is(err, errCalendarUnavailable) {
		return "", time.Time{}, err
	}
	if day, err := c.exchangeTradingDateAt(local, "night"); err == nil {
		return "night", day, nil
	} else if errors.Is(err, errCalendarUnavailable) {
		return "", time.Time{}, err
	}
	return "", time.Time{}, nil
}
