package contract_test

import (
	"bytes"
	"encoding/json"
	"errors"
	"math"
	"os"
	"path/filepath"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/cli"
	"github.com/hauwei1108/ai-quant-lab/internal/contract"
	"github.com/hauwei1108/ai-quant-lab/internal/evidence"
	"github.com/hauwei1108/ai-quant-lab/internal/provenance"
)

func TestEnvelopeKeepsTheExistingJSONContract(t *testing.T) {
	envelope := contract.NewEnvelope(contract.EnvelopeInput{
		Tool:      "report",
		Command:   "audit",
		Timestamp: "2026-08-08T00:00:00+08:00",
		RunID:     "run-1",
		Status:    "error",
		Data:      map[string]any{},
		Evidence:  []map[string]any{},
		Warnings:  []any{},
		Error:     map[string]any{"code": "missing_command"},
	})

	var stdout bytes.Buffer
	if err := cli.WriteJSON(&stdout, cli.Success(envelope)); err != nil {
		t.Fatalf("WriteJSON() 回傳錯誤：%v", err)
	}
	var payload map[string]any
	if err := json.Unmarshal(stdout.Bytes(), &payload); err != nil {
		t.Fatalf("CLI 輸出的 JSON 無效：%v", err)
	}
	if payload["schema_version"] != "1" || payload["tool"] != "report" || payload["status"] != "error" {
		t.Fatalf("Envelope 身分已改變：%#v", payload)
	}
	for _, key := range []string{"command", "run_id", "timestamp", "data", "evidence", "warnings", "error"} {
		if _, ok := payload[key]; !ok {
			t.Fatalf("缺少契約欄位 %q", key)
		}
	}
	if _, ok := payload["tool_version"]; ok {
		t.Fatal("ToolVersion 為 nil 時必須省略")
	}
}

func TestEnvelopeKeepsExplicitEmptyToolVersion(t *testing.T) {
	emptyVersion := ""
	envelope := contract.NewEnvelope(contract.EnvelopeInput{
		Tool:        "report",
		Command:     "audit",
		Timestamp:   "2026-08-08T00:00:00+08:00",
		RunID:       "run-2",
		Status:      "ok",
		Data:        map[string]any{},
		Evidence:    []map[string]any{},
		Warnings:    []any{},
		ToolVersion: &emptyVersion,
	})
	var stdout bytes.Buffer
	if err := cli.WriteJSON(&stdout, cli.Success(envelope)); err != nil {
		t.Fatalf("WriteJSON() 回傳錯誤：%v", err)
	}
	var payload map[string]any
	if err := json.Unmarshal(stdout.Bytes(), &payload); err != nil {
		t.Fatalf("CLI 輸出的 JSON 無效：%v", err)
	}
	if value, ok := payload["tool_version"]; !ok || value != "" {
		t.Fatalf("明確空字串的 tool_version 必須保留，實際為 %#v", payload)
	}
}

func TestCLIResultCarriesExitCodeAndOnlyWritesCompactJSONToStdout(t *testing.T) {
	for _, testCase := range []struct {
		name     string
		result   cli.Result
		code     int
		expected string
	}{
		{name: "成功", result: cli.Success(map[string]any{"status": "ok"}), code: 0, expected: `{"status":"ok"}`},
		{name: "缺少命令", result: cli.UsageError(map[string]any{"status": "error"}), code: 2, expected: `{"status":"error"}`},
		{name: "執行期失敗", result: cli.RuntimeFailure(map[string]any{"status": "error"}), code: 6, expected: `{"status":"error"}`},
	} {
		t.Run(testCase.name, func(t *testing.T) {
			var stdout bytes.Buffer
			if err := cli.WriteJSON(&stdout, testCase.result); err != nil {
				t.Fatalf("WriteJSON() 回傳錯誤：%v", err)
			}
			if testCase.result.ExitCode != testCase.code {
				t.Fatalf("ExitCode = %d，預期 %d", testCase.result.ExitCode, testCase.code)
			}
			if stdout.String() != testCase.expected {
				t.Fatalf("stdout 必須只含 compact JSON，實際為 %q", stdout.String())
			}
		})
	}
}

func TestImmutablePublicationReplaysIdenticalBytesAndRejectsConflicts(t *testing.T) {
	path := filepath.Join(t.TempDir(), "artifact.json")
	first, err := evidence.PublishImmutable(path, []byte("same"))
	if err != nil {
		t.Fatalf("第一次 PublishImmutable() 回傳錯誤：%v", err)
	}
	if first.Replayed {
		t.Fatal("第一次不可變發布不得是重播")
	}
	replay, err := evidence.PublishImmutable(path, []byte("same"))
	if err != nil {
		t.Fatalf("重播 PublishImmutable() 回傳錯誤：%v", err)
	}
	if !replay.Replayed || replay.SHA256 != first.SHA256 {
		t.Fatalf("重播結果不符合預期：%#v", replay)
	}
	_, err = evidence.PublishImmutable(path, []byte("different"))
	var artifactErr *evidence.ArtifactError
	if !errors.As(err, &artifactErr) || artifactErr.Kind != evidence.Conflict {
		t.Fatalf("衝突發布錯誤 = %v，預期為 conflict ArtifactError", err)
	}
	content, err := os.ReadFile(path)
	if err != nil || !bytes.Equal(content, []byte("same")) {
		t.Fatalf("既有不可變位元組已變更：%q，%v", content, err)
	}
}

func TestByteSnapshotDoesNotExposeMutableContent(t *testing.T) {
	path := filepath.Join(t.TempDir(), "snapshot.json")
	original := []byte(`{"stable":true}`)
	if err := os.WriteFile(path, original, 0o600); err != nil {
		t.Fatalf("WriteFile() 回傳錯誤：%v", err)
	}
	snapshot, err := evidence.ReadSnapshot(path)
	if err != nil {
		t.Fatalf("ReadSnapshot() 回傳錯誤：%v", err)
	}
	callerCopy := snapshot.Content()
	callerCopy[0] = 'X'
	if got := snapshot.Content(); !bytes.Equal(got, original) {
		t.Fatalf("Snapshot 內容遭呼叫端修改：%q", got)
	}
	if snapshot.SHA256 != evidence.DigestBytes(original) {
		t.Fatalf("Snapshot SHA-256 被破壞：%s", snapshot.SHA256)
	}
}

func TestCanonicalJSONMatchesPythonContract(t *testing.T) {
	value := map[string]any{
		"中文":             "臺灣",
		"html":           "<>&",
		"separators":     "  ",
		"control":        "\b\t\n\f\r\x00\x1f",
		"one":            1.0,
		"negative_zero":  math.Copysign(0, -1),
		"small_positive": 1e-7,
		"small_negative": -1e-7,
		"large_positive": 1e16,
		"large_negative": -1e16,
		"a":              1,
	}
	first, err := evidence.CanonicalJSON(value)
	if err != nil {
		t.Fatalf("第一次 CanonicalJSON() 回傳錯誤：%v", err)
	}
	second, err := evidence.CanonicalJSON(map[string]any{"a": 1, "large_negative": -1e16, "large_positive": 1e16, "small_negative": -1e-7, "small_positive": 1e-7, "negative_zero": math.Copysign(0, -1), "one": 1.0, "control": "\b\t\n\f\r\x00\x1f", "separators": "  ", "html": "<>&", "中文": "臺灣"})
	if err != nil {
		t.Fatalf("第二次 CanonicalJSON() 回傳錯誤：%v", err)
	}
	expected := []byte(`{"a":1,"control":"\b\t\n\f\r\u0000\u001f","html":"<>&","large_negative":-1e+16,"large_positive":1e+16,"negative_zero":-0.0,"one":1.0,"separators":"  ","small_negative":-1e-07,"small_positive":1e-07,"中文":"臺灣"}`)
	if !bytes.Equal(first, second) || !bytes.Equal(first, expected) {
		t.Fatalf("正規 JSON 不符合 Python 位元組契約：%q / %q", first, second)
	}
	if evidence.DigestBytes(first) != evidence.DigestBytes(second) {
		t.Fatal("正規 JSON 的 SHA-256 必須一致")
	}
}

func TestCanonicalJSONRejectsInvalidUTF8(t *testing.T) {
	if _, err := evidence.CanonicalJSON(string([]byte{0xff})); err == nil {
		t.Fatal("無效 UTF-8 必須失敗即拒絕")
	}
}

func TestCanonicalJSONRejectsNonStandardFloats(t *testing.T) {
	for _, value := range []float64{math.NaN(), math.Inf(1), math.Inf(-1)} {
		if _, err := evidence.CanonicalJSON(value); err == nil {
			t.Fatal("NaN 與正負無限大必須失敗即拒絕")
		}
	}
}

func TestArtifactReferenceFailsClosedOnMalformedInput(t *testing.T) {
	valid := map[string]any{"path": "workspace/evidence.json", "sha256": "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef"}
	reference, err := provenance.ParseArtifactReference(valid)
	if err != nil {
		t.Fatalf("ParseArtifactReference(valid) 回傳錯誤：%v", err)
	}
	if !provenance.DigestMatches(reference, valid["sha256"].(string)) {
		t.Fatal("DigestMatches() 拒絕精確相符的雜湊")
	}
	if _, err := provenance.ParseArtifactReference(map[string]any{"path": "workspace/evidence.json", "sha256": "bad"}); err == nil {
		t.Fatal("格式錯誤的參照必須 fail closed")
	}
}
