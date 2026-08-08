// Package cli provides deterministic CLI presentation helpers.
package cli

import "encoding/json"

// EncodeJSON serializes one already-authorized response envelope.
func EncodeJSON(value any) ([]byte, error) {
	return json.Marshal(value)
}
