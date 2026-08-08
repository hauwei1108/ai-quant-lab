// Package contract owns the stable JSON envelope shared by deterministic CLI tools.
package contract

// Envelope is the external JSON contract. It carries no tool policy or authority.
type Envelope struct {
	SchemaVersion string           `json:"schema_version"`
	Tool          string           `json:"tool"`
	ToolVersion   string           `json:"tool_version,omitempty"`
	Command       string           `json:"command"`
	RunID         string           `json:"run_id"`
	Timestamp     string           `json:"timestamp"`
	Status        string           `json:"status"`
	Data          any              `json:"data"`
	Evidence      []map[string]any `json:"evidence"`
	Warnings      []any            `json:"warnings"`
	Error         any              `json:"error"`
}

// NewEnvelope creates the stable JSON envelope without owning tool policy.
func NewEnvelope(tool, command, timestamp, runID, status string, data any, evidence []map[string]any, warnings []any, failure any, toolVersion string) Envelope {
	return Envelope{
		SchemaVersion: "1",
		Tool:          tool,
		ToolVersion:   toolVersion,
		Command:       command,
		RunID:         runID,
		Timestamp:     timestamp,
		Status:        status,
		Data:          data,
		Evidence:      evidence,
		Warnings:      warnings,
		Error:         failure,
	}
}
