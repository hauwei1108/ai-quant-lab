package agentpaperexecution

import (
	"encoding/json"
	"strings"
	"testing"
)

func TestBrokerFillEvidenceReachesJournalWithoutUsingOrderPrice(t *testing.T) {
	for _, external := range []string{`{"fill_price":47550,"filled_quantity":1,"deal_quantity":1}`, `{"deal_quantity":1}`} {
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
		} else if price != float64(47550) || evidence["filled_quantity"] != 1 {
			t.Fatalf("fill evidence missing: %v", evidence)
		}
	}
}
