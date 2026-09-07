package paperday

import "testing"

func TestUsageOnlyAcceptsMeasuredCompleteEventsAcrossChunks(t *testing.T) {
	var observed []ProviderUsage
	w := &usageWriter{observe: func(value ProviderUsage) { observed = append(observed, value) }}
	chunks := []string{
		`{"type":"item.completed","item":{"text":"estimated tokens 500"}}` + "\n",
		`{"type":"turn.completed","usage":{"input_tokens":123,`,
		`"output_tokens":45,"cached_input_tokens":100}}` + "\n",
		`{"type":"turn.completed","usage":{"input_tokens":123}}` + "\n",
		`{"type":"turn.completed","usage":{"input_tokens":-1,"output_tokens":3}}` + "\n",
	}
	for _, chunk := range chunks {
		if _, err := w.Write([]byte(chunk)); err != nil {
			t.Fatal(err)
		}
	}
	if len(observed) != 1 || observed[0].InputTokens != 123 || observed[0].OutputTokens != 45 || observed[0].CachedInputTokens == nil || *observed[0].CachedInputTokens != 100 {
		t.Fatalf("usage=%+v", observed)
	}
}
