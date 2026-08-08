// Package cli 提供確定性 CLI 輸出輔助功能。
package cli

import (
	"encoding/json"
	"io"
)

const (
	SuccessExitCode        = 0
	UsageErrorExitCode     = 2
	RuntimeFailureExitCode = 6
)

// Result 將已授權的 JSON payload 與明確 exit code 一起承載。
type Result struct {
	Payload  any
	ExitCode int
}

// Success 建立成功結果。
func Success(payload any) Result {
	return Result{Payload: payload, ExitCode: SuccessExitCode}
}

// UsageError 建立 usage 或缺少命令結果。
func UsageError(payload any) Result {
	return Result{Payload: payload, ExitCode: UsageErrorExitCode}
}

// RuntimeFailure 建立執行期失敗結果。
func RuntimeFailure(payload any) Result {
	return Result{Payload: payload, ExitCode: RuntimeFailureExitCode}
}

// EncodeJSON 將已授權的回應 envelope 序列化為 compact JSON。
func EncodeJSON(value any) ([]byte, error) {
	return json.Marshal(value)
}

// WriteJSON 只會將 compact JSON 寫入指定的 stdout writer。
func WriteJSON(stdout io.Writer, result Result) error {
	encoded, err := EncodeJSON(result.Payload)
	if err != nil {
		return err
	}
	_, err = stdout.Write(encoded)
	return err
}
