package main

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"

	"github.com/hauwei1108/ai-quant-lab/internal/operationlog"
)

// Leave room for the SSM/Workflow envelope and UTF-8 event text. Cursors are
// offsets in an append-only, ordered day, so subsequent pages retain every event.
const timelinePageBytes = 12000

func timelinePage(events []operationlog.Event, offset int) ([]operationlog.Event, *int, error) {
	if offset < 0 || offset > len(events) {
		return nil, nil, fmt.Errorf("timeline page offset is invalid")
	}
	page := []operationlog.Event{}
	size := 0
	for index := offset; index < len(events); index++ {
		event := events[index]
		raw, err := json.Marshal(event)
		if err != nil {
			return nil, nil, err
		}
		if len(raw) > timelinePageBytes {
			digest := sha256.Sum256(raw)
			event.Details = map[string]any{
				"omitted_due_to_size":    true,
				"canonical_event_sha256": hex.EncodeToString(digest[:]),
				"canonical_event_bytes":  len(raw),
				"full_event_source":      "operation-log.sqlite3",
			}
			raw, err = json.Marshal(event)
			if err != nil {
				return nil, nil, err
			}
		}
		if size+len(raw)+1 > timelinePageBytes {
			return page, &index, nil
		}
		page = append(page, event)
		size += len(raw) + 1
	}
	return page, nil, nil
}
