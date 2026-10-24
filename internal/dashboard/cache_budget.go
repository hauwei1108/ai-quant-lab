package dashboard

import (
	"errors"
	"fmt"
	"time"
	"unsafe"

	"github.com/hauwei1108/ai-quant-lab/internal/opsruntime"
)

// The Evidence cache keeps memory proportional to trading days (plus 16 bytes
// per Runtime row for the index) and refuses to grow past fixed budgets: the
// Paper Dashboard container has 256 MiB and the Runtime store grows by about
// 1,300 Portfolio ledger events and 3,700 Operation Log rows a trading day.
//
// Each generation accounts the bytes it retains as rows arrive, from struct
// sizes, string and slice lengths and a constant per map entry. The load test
// compares the accounting with the live heap of a warm cache (gated, see
// home_load_test.go). A build that would pass its budget is not published:
// the Evidence routes answer dashboard_unavailable, the journal records
// "dashboard evidence cache over budget", and no build of that kind starts
// again until the file or its schema changes (buildBlock; a restart clears
// it), since the Evidence only grows. /healthz and /paper/session are not
// affected.
//
// The budgets are per part, not one ceiling. The accounted worst case is two
// Runtime lineages (a discarded generation still held by requests in flight
// while its replacement is built; appends share their lineage's arrays, and
// a private generation exists only while none is kept), two Operation Log
// lineages and two day loads (one per route slot), and each Runtime
// generation's equity series (its own 8 MiB budget, equity_series.go):
// 2x40 + 2x8 + 2x16 + 2x8 = 144 MiB, about 159 MiB of heap at the measured
// 1.1 ratio, under GOMEMLIMIT (192 MiB) but leaving about 35 MiB for
// per-request work and the /paper/session observation, which opsruntime does
// not bound (issue #114).
// The go180 fixture retains 12.4 MiB.
//
// That worst case assumes at most two live Runtime lineages, and nothing
// counts them. A third is possible only briefly: a request still projecting
// from a discarded generation while its replacement is discarded too and
// another cold build runs. The 10-second request deadline (handler.go) bounds
// how long a request keeps a discarded generation, and GOMEMLIMIT is soft (the
// collector works harder above it; the cgroup's 256 MiB is the hard limit), so
// the overlap costs up to one more Runtime budget and its equity series (192
// MiB accounted, about 211 MiB of heap) for at most that deadline.
const (
	runtimeGenerationBudget   = 40 << 20
	operationGenerationBudget = 8 << 20
	// dayDetailBudget bounds the rows one on-demand day load holds.
	dayDetailBudget = 16 << 20
	// evidenceRouteSlots is how many Evidence routes project at once. A warm
	// projection is a small fraction of a second; two let a history request
	// proceed beside another, while builds, revalidation and /paper/session
	// still take the single Evidence slot. A /history/day request allocates
	// about 37 MiB, so this stays at two until /paper/session is bounded.
	evidenceRouteSlots = 2
)

var errOverBudget = errors.New("dashboard evidence cache over budget")

// overBudgetError names the part that went over and its accounted bytes.
type overBudgetError struct {
	part  string
	bytes int64
}

func (e overBudgetError) Error() string {
	return fmt.Sprintf("dashboard evidence cache over budget: %s %d", e.part, e.bytes)
}

func (e overBudgetError) Unwrap() error { return errOverBudget }

// Accounted sizes. A map entry costs about its key and value plus bucket
// overhead (mapEntryBytes); a string costs its header plus its bytes.
const (
	mapEntryBytes      = 48
	stringHeaderBytes  = int64(unsafe.Sizeof(""))
	timeBytes          = int64(unsafe.Sizeof(time.Time{}))
	indexEntryBytes    = int64(unsafe.Sizeof(indexEntry{}))
	positionBytes      = 4
	observedDateBytes  = mapEntryBytes + stringHeaderBytes + 10
	ledgerCycleBytes   = mapEntryBytes + stringHeaderBytes + 8
	cycleDateBytes     = mapEntryBytes + 2*stringHeaderBytes + 10
	failureEntryBytes  = mapEntryBytes + int64(unsafe.Sizeof(operationEvent{})) + 96
	portfolioSeedBytes = mapEntryBytes + 16 + int64(unsafe.Sizeof(portfolioDaySeed{}))
	tradeViewBytes     = int64(unsafe.Sizeof(TradeView{})) + 256

	runtimeGenerationBaseBytes   = int64(unsafe.Sizeof(runtimeGeneration{})) + 4096
	operationGenerationBaseBytes = int64(unsafe.Sizeof(operationGeneration{})) + 4096
	runtimeDayBytes              = mapEntryBytes + stringHeaderBytes + int64(unsafe.Sizeof(runtimeDay{}))
	operationGroupBytes          = mapEntryBytes + stringHeaderBytes + int64(unsafe.Sizeof(operationGroup{}))
	operationDayBytes            = mapEntryBytes + stringHeaderBytes + int64(unsafe.Sizeof(operationDay{}))
	straySessionBytes            = int64(unsafe.Sizeof(straySession{})) + 10
	strategyContributionBytes    = int64(unsafe.Sizeof(strategyContribution{}))
	strategyIdentityBytes        = mapEntryBytes + stringHeaderBytes + int64(unsafe.Sizeof(strategyIdentity{})) + 2*(stringHeaderBytes+32) + timeBytes
)

func runtimeRecordBytes(event *runtimeEvent) int64 {
	size := int64(unsafe.Sizeof(runtimeEvent{})) + int64(len(event.eventID)+len(event.eventType)+len(event.releaseID)+len(event.cycleID)+len(event.scheduleID)+len(event.payload))
	if projection := event.projection; projection != nil {
		size += int64(unsafe.Sizeof(eventProjection{})) + int64(len(projection.belongsDate)+len(projection.selectionDate))
		for _, date := range projection.historyDates {
			size += stringHeaderBytes + int64(len(date))
		}
		if projection.profitLoss != nil {
			size += brokerReportBytes(projection.profitLoss)
		}
	}
	return size
}

func brokerReportBytes(observation *brokerProfitLossObservation) int64 {
	size := int64(unsafe.Sizeof(brokerProfitLossObservation{})) + mapEntryBytes + int64(len(observation.tradingDate))
	for _, raw := range observation.fills {
		size += 24 + int64(len(raw))
	}
	for _, raw := range observation.records {
		size += 24 + int64(len(raw))
	}
	if observation.roundTrip != nil {
		size += 4 * 16
	}
	return size
}

// operationEventBytes estimates a kept Operation Log row with its decoded
// details from the length of their JSON.
func operationEventBytes(event *operationEvent, detailsJSON int) int64 {
	return int64(unsafe.Sizeof(operationEvent{})) + int64(len(event.eventID)+len(event.cycleID)+len(event.tradingDate)+len(event.stage)+len(event.status)+len(event.errorCode)) + 64 + 4*int64(detailsJSON)
}

func portfolioLedgerBytes(ledger opsruntime.PortfolioLedger) int64 {
	size := int64(unsafe.Sizeof(ledger)) + int64(len(ledger.State.Positions))*1024
	if ledger.Pending != nil {
		size += 512
	}
	return size
}

func portfolioRecordBytes(before portfolioCumulative) int64 {
	size := int64(unsafe.Sizeof(portfolioRecord{})) + 3*16 + portfolioLedgerBytes(before.latest) + portfolioLedgerBytes(before.previous)
	if before.latestAccount != nil {
		size += 256
	}
	return size
}

// portfolioLateBytes estimates a late entry, which keeps its decoded payload,
// from the payload length.
func portfolioLateBytes(event *runtimeEvent) int64 {
	return int64(unsafe.Sizeof(portfolioLateEntry{})) + int64(unsafe.Sizeof(runtimeEvent{})) + 3*int64(len(event.payload))
}

// detailBudget accounts the rows of one on-demand day load.
type detailBudget struct {
	limit, used int64
}

func (b *detailBudget) add(bytes int64) error {
	b.used += bytes
	if b.limit > 0 && b.used > b.limit {
		return overBudgetError{part: "day detail", bytes: b.used}
	}
	return nil
}
