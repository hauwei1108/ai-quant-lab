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
