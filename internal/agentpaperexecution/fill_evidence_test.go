package agentpaperexecution

import (
	"encoding/json"
	"errors"
	"strings"
	"testing"
	"time"
)

func TestBrokerCancelledEvidenceRequiresVerifiedZeroFill(t *testing.T) {
	for _, test := range []struct {
		name, external string
		valid          bool
	}{
		{"cancelled", `{"order_quantity":1,"deal_quantity":0,"cancel_quantity":1}`, true},
		{"explicit_zero", `{"order_quantity":1,"deal_quantity":0,"cancel_quantity":1,"filled_quantity":0,"fill_price":0,"filled_at":""}`, true},
		{"missing", `{}`, false},
		{"filled", `{"order_quantity":1,"deal_quantity":1,"cancel_quantity":0}`, false},
		{"remaining", `{"order_quantity":1,"deal_quantity":0,"cancel_quantity":0}`, false},
		{"quantity_conflict", `{"order_quantity":1,"deal_quantity":0,"cancel_quantity":1,"filled_quantity":1}`, false},
		{"price_conflict", `{"order_quantity":1,"deal_quantity":0,"cancel_quantity":1,"fill_price":45000}`, false},
		{"time_conflict", `{"order_quantity":1,"deal_quantity":0,"cancel_quantity":1,"filled_at":"2026-10-13T08:47:00+08:00"}`, false},
		{"boolean", `{"order_quantity":1,"deal_quantity":false,"cancel_quantity":1}`, false},
	} {
		t.Run(test.name, func(t *testing.T) {
			var data map[string]any
			decoder := json.NewDecoder(strings.NewReader(`{"client_order_id":"cycle-exit","state":"cancelled","external_state_verified":true,"external_status":` + test.external + `}`))
			decoder.UseNumber()
			if err := decoder.Decode(&data); err != nil {
				t.Fatal(err)
			}
			status, err := orderStatus(data, "cycle-exit", true)
			if test.valid {
				if err != nil || status.Filled || status.State != "cancelled" || !status.ExternalVerified {
					t.Fatalf("valid zero-fill cancellation rejected: %+v %v", status, err)
				}
			} else if !errors.Is(err, ErrBrokerStateUnknown) {
				t.Fatalf("unproven cancellation accepted: %+v %v", status, err)
			}
		})
	}
}

func TestBrokerFillEvidenceReachesJournalWithoutUsingOrderPrice(t *testing.T) {
	for _, external := range []string{`{"fill_price":47550,"filled_quantity":1,"deal_quantity":1,"filled_at":"2026-09-23T15:01:02+08:00"}`, `{"deal_quantity":1}`} {
		var data map[string]any
		decoder := json.NewDecoder(strings.NewReader(`{"client_order_id":"cycle-exit","state":"filled","external_state_verified":true,"order":{"price":0},"external_status":` + external + `}`))
		decoder.UseNumber()
		if err := decoder.Decode(&data); err != nil {
			t.Fatal(err)
		}
		status, err := orderStatus(data, "cycle-exit", true)
		if err != nil || !status.Filled || !status.ExternalVerified {
			t.Fatalf("status=%+v err=%v", status, err)
		}
		evidence := orderEvidence(status)
		price, present := evidence["fill_price_twd"]
		if external == `{"deal_quantity":1}` {
			if present {
				t.Fatalf("missing deals invented price: %v", evidence)
			}
		} else if price != float64(47550) || evidence["filled_quantity"] != 1 || !status.FilledAt.Equal(time.Date(2026, 9, 23, 15, 1, 2, 0, taipei())) {
			t.Fatalf("fill evidence missing: %v", evidence)
		}
	}
}
