package papercontrol

import (
	"context"
	"errors"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/paperday"
)

// Outside a weekday night between 20:00 and 04:30 the probe refuses before it
// takes a lock or reaches the Broker.
func TestNightProbeRefusesOutsideTheWeekdayNightWindow(t *testing.T) {
	for _, at := range []time.Time{
		time.Date(2026, 11, 2, 19, 59, 0, 0, paperday.Taipei()),
		time.Date(2026, 11, 3, 4, 30, 0, 0, paperday.Taipei()),
		time.Date(2026, 11, 7, 21, 0, 0, 0, paperday.Taipei()),
		time.Date(2026, 11, 2, 2, 0, 0, 0, paperday.Taipei()),
		time.Date(2026, 11, 3, 10, 0, 0, 0, paperday.Taipei()),
	} {
		c := &Controller{cfg: Config{Now: func() time.Time { return at }}}
		_, err := c.NightProbe(context.Background())
		var failure *Failure
		if !errors.As(err, &failure) || failure.Code != "night_probe_window_closed" {
			t.Fatalf("%s: want window closed, got %v", at, err)
		}
	}
}
