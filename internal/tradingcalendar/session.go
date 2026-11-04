package tradingcalendar

import (
	"errors"
	"time"
)

// SessionWindow keeps the exchange trading date separate from the calendar
// date on which a night session starts. Friday night belongs to Monday unless
// the versioned exchange calendar declares a different next trading date.
type SessionWindow struct {
	TradingDate string
	Session     string
	OpenAt      time.Time
	CloseAt     time.Time
}

func (c Calendar) NextTradingDate(value time.Time) (time.Time, error) {
	local, err := inTaipei(value)
	if err != nil {
		return time.Time{}, err
	}
	for local = local.AddDate(0, 0, 1); ; local = local.AddDate(0, 0, 1) {
		open, err := c.IsTradingDate(local)
		if err != nil {
			return time.Time{}, err
		}
		if open {
			return local, nil
		}
	}
}

// ExchangeTradingDateAt resolves a wall-clock instant to the exchange trading
// date used by session evidence and order identity. A Friday night therefore
// resolves to Monday, including its Saturday-morning continuation.
func (c Calendar) ExchangeTradingDateAt(value time.Time, session string) (time.Time, error) {
	local := value.In(taipeiLocation)
	switch session {
	case "day":
		day, err := inTaipei(local)
		if err != nil {
			return time.Time{}, err
		}
		open, err := c.IsTradingDate(day)
		if err != nil || !open || local.Hour() < 8 || local.Hour() > 14 {
			return time.Time{}, errors.New("day session trading date is unavailable")
		}
		return day, nil
	case "night":
		physical, err := inTaipei(local)
		if err != nil {
			return time.Time{}, err
		}
		if local.Hour() < 5 {
			physical = physical.AddDate(0, 0, -1)
		} else if local.Hour() < 15 {
			return time.Time{}, errors.New("night session is closed")
		}
		tradingDate, err := c.NextTradingDate(physical)
		if err != nil {
			return time.Time{}, err
		}
		window, err := c.Window(tradingDate, "night")
		if err != nil || !window.Contains(local) {
			return time.Time{}, errors.New("night session is closed")
		}
		return tradingDate, nil
	default:
		return time.Time{}, errors.New("unsupported trading session")
	}
}

// Window accepts an exchange trading date, never an inferred wall-clock date.
func (c Calendar) Window(tradingDate time.Time, session string) (SessionWindow, error) {
	day, err := inTaipei(tradingDate)
	if err != nil || day.IsZero() {
		return SessionWindow{}, errors.New("session trading date is invalid")
	}
	open, err := c.IsTradingDate(day)
	if err != nil || !open {
		return SessionWindow{}, errors.New("session trading date is unavailable")
	}
	window := SessionWindow{TradingDate: day.Format(time.DateOnly), Session: session}
	switch session {
	case "day":
		window.OpenAt, window.CloseAt = day.Add(8*time.Hour+45*time.Minute), day.Add(13*time.Hour+45*time.Minute)
	case "night":
		previous, err := c.PreviousTradingDate(day)
		if err != nil {
			return SessionWindow{}, err
		}
		window.OpenAt, window.CloseAt = previous.Add(15*time.Hour), previous.AddDate(0, 0, 1).Add(5*time.Hour)
	default:
		return SessionWindow{}, errors.New("unsupported trading session")
	}
	return window, nil
}

func (w SessionWindow) Contains(at time.Time) bool {
	return !w.OpenAt.IsZero() && w.OpenAt.Before(w.CloseAt) && !at.Before(w.OpenAt) && at.Before(w.CloseAt)
}

// IsLastTradingDateOfMonth reports whether no later trading date exists in
// the same calendar month. Only dates inside the month are consulted, so the
// last trading date of December needs no next-year calendar.
func (c Calendar) IsLastTradingDateOfMonth(value time.Time) (bool, error) {
	local, err := inTaipei(value)
	if err != nil {
		return false, err
	}
	open, err := c.IsTradingDate(local)
	if err != nil || !open {
		return false, err
	}
	for next := local.AddDate(0, 0, 1); next.Month() == local.Month(); next = next.AddDate(0, 0, 1) {
		open, err := c.IsTradingDate(next)
		if err != nil {
			return false, err
		}
		if open {
			return false, nil
		}
	}
	return true, nil
}

// IsMonthlySettlementDate reports whether the date is the monthly futures
// final settlement date: the first trading date on or after the month's
// third Wednesday (TAIFEX moves a closed third Wednesday to the next trading
// date). Only dates in the same month are consulted.
func (c Calendar) IsMonthlySettlementDate(value time.Time) (bool, error) {
	local, err := inTaipei(value)
	if err != nil {
		return false, err
	}
	first := time.Date(local.Year(), local.Month(), 1, 0, 0, 0, 0, taipeiLocation)
	third := first.AddDate(0, 0, (int(time.Wednesday)-int(first.Weekday())+7)%7+14)
	for day := third; day.Month() == local.Month(); day = day.AddDate(0, 0, 1) {
		open, err := c.IsTradingDate(day)
		if err != nil {
			return false, err
		}
		if open {
			return day.Equal(local), nil
		}
	}
	return false, errors.New("monthly settlement date is unavailable")
}
