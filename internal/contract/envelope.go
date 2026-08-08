// Package contract 管理確定性 CLI 共用的穩定 JSON envelope。
package contract

// Envelope 是外部 JSON 契約，不持有任何工具決策或權限。
type Envelope struct {
	SchemaVersion string           `json:"schema_version"`
	Tool          string           `json:"tool"`
	ToolVersion   *string          `json:"tool_version,omitempty"`
	Command       string           `json:"command"`
	RunID         string           `json:"run_id"`
	Timestamp     string           `json:"timestamp"`
	Status        string           `json:"status"`
	Data          any              `json:"data"`
	Evidence      []map[string]any `json:"evidence"`
	Warnings      []any            `json:"warnings"`
	Error         any              `json:"error"`
}

// EnvelopeInput 是建立穩定 JSON envelope 的具名輸入。
type EnvelopeInput struct {
	Tool        string
	ToolVersion *string
	Command     string
	RunID       string
	Timestamp   string
	Status      string
	Data        any
	Evidence    []map[string]any
	Warnings    []any
	Error       any
}

// NewEnvelope 建立穩定 JSON envelope，不持有工具決策或權限。
func NewEnvelope(input EnvelopeInput) Envelope {
	return Envelope{
		SchemaVersion: "1",
		Tool:          input.Tool,
		ToolVersion:   input.ToolVersion,
		Command:       input.Command,
		RunID:         input.RunID,
		Timestamp:     input.Timestamp,
		Status:        input.Status,
		Data:          input.Data,
		Evidence:      input.Evidence,
		Warnings:      input.Warnings,
		Error:         input.Error,
	}
}
