package papercontrol

import (
	"context"
	"encoding/json"
	"math"
	"regexp"

	"github.com/hauwei1108/ai-quant-lab/internal/multidaypaper"
)

// carriedContractCode is the only position code a carried lot may have: the
// Runtime ledger keys every lot by product and delivery month.
var carriedContractCode = regexp.MustCompile(`^TMF[0-9]{6}$`)

// carriedMultiDayOnly reports whether a verified Broker snapshot that is not
// flat holds exactly the Runtime ledger's multi-day lots and nothing else
// (Owner plan workspace/plans/2026-11-12-batch1-stop-self-locking.md, step 1):
// no active or unknown order, every position row a whole TMF lot of one side,
// the day lane empty, no pending order intent, and the net per delivery month
// equal to the multi-day lane's (count and side). One lot more, one lot fewer,
// the opposite side, an unreadable row or an unreadable ledger is false, so the
// caller keeps the refusal it always gave a non-flat account.
//
// The ledger is read from its owner, the Paper container, with the same
// Program-free command a repair uses; nothing is written.
func (r *Recovery) carriedMultiDayOnly(ctx context.Context, snapshot recoveryObject) bool {
	_, carried := r.carriedMultiDayLots(ctx, snapshot)
	return carried
}

// carriedMultiDayLots is carriedMultiDayOnly with the carried lots themselves.
func (r *Recovery) carriedMultiDayLots(ctx context.Context, snapshot recoveryObject) ([]multidaypaper.Position, bool) {
	if snapshot == nil || snapshot["orders_verified"] != true {
		return nil, false
	}
	for _, key := range []string{"active_order_count", "unknown_order_count"} {
		if count, ok := recoveryInt(snapshot[key]); !ok || count != 0 {
			return nil, false
		}
	}
	total, ok := recoveryInt(snapshot["current_total_contracts"])
	rows, listed := snapshot["position_observation"].([]any)
	if !ok || total <= 0 || !listed || len(rows) == 0 {
		return nil, false
	}
	net := map[string]int{}
	var gross int64
	for _, row := range rows {
		item, ok := row.(map[string]any)
		if !ok {
			return nil, false
		}
		code, _ := item["code"].(string)
		quantity, counted := item["quantity"].(float64)
		if !carriedContractCode.MatchString(code) || !counted || quantity < 1 || quantity != math.Trunc(quantity) || quantity > multidaypaper.MaximumObservedContracts {
			return nil, false
		}
		switch item["direction"] {
		case "Buy":
			net[code] += int(quantity)
		case "Sell":
			net[code] -= int(quantity)
		default:
			return nil, false
		}
		gross += int64(quantity)
	}
	// A month listed on both sides is not a holding the ledger can describe;
	// the Runtime reconcile refuses it too, so refuse before anything is paused.
	var netted int64
	for _, quantity := range net {
		if quantity < 0 {
			quantity = -quantity
		}
		netted += int64(quantity)
	}
	if gross != total || netted != total {
		return nil, false
	}
	ledger, err := r.repairLedger(ctx)
	if err != nil || ledger["pending_order_intent"] != nil {
		return nil, false
	}
	raw, err := json.Marshal(ledger["state"])
	if err != nil {
		return nil, false
	}
	var state multidaypaper.Ledger
	if json.Unmarshal(raw, &state) != nil || state.Validate() != nil {
		return nil, false
	}
	book := state.Book()
	if len(book.MultiDay) == 0 || !book.CarriesOnlyMultiDay(net) {
		return nil, false
	}
	return book.MultiDay, true
}

// recoveryLanes is recoveryFlat for an account whose Broker snapshot was
// already classified: a flat account needs a wholly flat ledger; an account
// carrying only multi-day lots needs the day lane flat, no pending order and
// the ledger reporting that it holds the multi-day lane.
func recoveryLanes(status recoveryObject, carried bool) error {
	if !carried {
		return recoveryFlat(status)
	}
	if status["pending_order"] != false || status["day_lane_flat"] != true || status["multi_day_held"] != true {
		return fail("portfolio_ledger_not_flat")
	}
	return nil
}
