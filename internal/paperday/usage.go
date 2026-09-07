package paperday

import (
	"bytes"
	"encoding/json"
)

// ProviderUsage is measured by the official Codex process, never estimated
// from prompt length or inferred from a model's answer. No billing is implied.
type ProviderUsage struct {
	InputTokens       int64  `json:"input_tokens"`
	OutputTokens      int64  `json:"output_tokens"`
	CachedInputTokens *int64 `json:"cached_input_tokens,omitempty"`
}

type usageWriter struct {
	line    []byte
	discard bool
	observe func(ProviderUsage)
}

func (w *usageWriter) Write(chunk []byte) (int, error) {
	for _, value := range chunk {
		if value == '\n' {
			if !w.discard {
				w.finishLine()
			}
			w.line, w.discard = nil, false
			continue
		}
		if w.discard {
			continue
		}
		if len(w.line) >= 32*1024 {
			w.line, w.discard = nil, true
			continue
		}
		w.line = append(w.line, value)
	}
	return len(chunk), nil
}

func (w *usageWriter) finishLine() {
	var event struct {
		Type  string `json:"type"`
		Usage *struct {
			Input  *int64 `json:"input_tokens"`
			Output *int64 `json:"output_tokens"`
			Cached *int64 `json:"cached_input_tokens"`
		} `json:"usage"`
	}
	if json.Unmarshal(bytes.TrimSpace(w.line), &event) != nil || event.Type != "turn.completed" || event.Usage == nil || event.Usage.Input == nil || event.Usage.Output == nil {
		return
	}
	u := event.Usage
	if *u.Input < 0 || *u.Output < 0 || *u.Input > 1_000_000_000 || *u.Output > 1_000_000_000 || u.Cached != nil && (*u.Cached < 0 || *u.Cached > *u.Input) {
		return
	}
	if w.observe != nil {
		w.observe(ProviderUsage{InputTokens: *u.Input, OutputTokens: *u.Output, CachedInputTokens: u.Cached})
	}
}
