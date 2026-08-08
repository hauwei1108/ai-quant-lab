// Package evidence 管理位元組層級 SHA-256 與不可變發布機制。
package evidence

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"math"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strconv"
	"strings"
)

// ErrorKind 識別確定性 Artifact 失敗，且不授予任何權限。
type ErrorKind string

const (
	NotFound      ErrorKind = "not_found"
	ReadFailed    ErrorKind = "read_failed"
	PublishFailed ErrorKind = "publish_failed"
	Conflict      ErrorKind = "conflict"
)

// ArtifactError 描述確定性 Artifact 操作失敗。
type ArtifactError struct {
	Kind ErrorKind
	Path string
	Err  error
}

func (e *ArtifactError) Error() string {
	return fmt.Sprintf("Artifact %s 於 %s 失敗：%v", e.Kind, e.Path, e.Err)
}

func (e *ArtifactError) Unwrap() error { return e.Err }

// ByteSnapshot 是一次觀測到的不可變位元組序列及其雜湊。
type ByteSnapshot struct {
	Path    string
	content []byte
	SHA256  string
}

// Content 回傳快照內容的複本，避免呼叫端破壞 SHA-256 綁定。
func (s ByteSnapshot) Content() []byte {
	return append([]byte(nil), s.content...)
}

// PublishResult 記錄不可變發布或相同內容的重播。
type PublishResult struct {
	Path     string
	SHA256   string
	Replayed bool
}

// DigestBytes 回傳 value 的小寫 SHA-256 雜湊。
func DigestBytes(value []byte) string {
	digest := sha256.Sum256(value)
	return hex.EncodeToString(digest[:])
}

// DigestPath 讀取並雜湊一個 Artifact。
func DigestPath(path string) (string, error) {
	snapshot, err := ReadSnapshot(path)
	if err != nil {
		return "", err
	}
	return snapshot.SHA256, nil
}

// ReadSnapshot 讀取一個 Artifact，並將觀測到的位元組綁定至其雜湊。
func ReadSnapshot(path string) (ByteSnapshot, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		kind := ReadFailed
		if errors.Is(err, os.ErrNotExist) {
			kind = NotFound
		}
		return ByteSnapshot{}, &ArtifactError{Kind: kind, Path: path, Err: err}
	}
	return ByteSnapshot{Path: path, content: append([]byte(nil), content...), SHA256: DigestBytes(content)}, nil
}

// CanonicalJSON 使用標準函式庫產生可供雜湊綁定的 canonical JSON 位元組。
func CanonicalJSON(value any) ([]byte, error) {
	var output bytes.Buffer
	if err := writeCanonicalJSON(&output, reflect.ValueOf(value)); err != nil {
		return nil, err
	}
	return output.Bytes(), nil
}

func writeCanonicalJSON(output *bytes.Buffer, value reflect.Value) error {
	if !value.IsValid() {
		output.WriteString("null")
		return nil
	}
	for value.Kind() == reflect.Interface || value.Kind() == reflect.Pointer {
		if value.IsNil() {
			output.WriteString("null")
			return nil
		}
		value = value.Elem()
	}

	switch value.Kind() {
	case reflect.Bool:
		output.WriteString(strconv.FormatBool(value.Bool()))
		return nil
	case reflect.String:
		return writeJSONString(output, value.String())
	case reflect.Int, reflect.Int8, reflect.Int16, reflect.Int32, reflect.Int64:
		output.WriteString(strconv.FormatInt(value.Int(), 10))
		return nil
	case reflect.Uint, reflect.Uint8, reflect.Uint16, reflect.Uint32, reflect.Uint64:
		output.WriteString(strconv.FormatUint(value.Uint(), 10))
		return nil
	case reflect.Float32, reflect.Float64:
		encoded, err := formatPythonFloat(value.Float(), value.Type().Bits())
		if err != nil {
			return err
		}
		output.WriteString(encoded)
		return nil
	case reflect.Slice, reflect.Array:
		if value.Kind() == reflect.Slice && value.IsNil() {
			output.WriteString("null")
			return nil
		}
		if value.Type().Elem().Kind() == reflect.Uint8 {
			return errors.New("CanonicalJSON 不支援位元組序列")
		}
		output.WriteByte('[')
		for index := 0; index < value.Len(); index++ {
			if index > 0 {
				output.WriteByte(',')
			}
			if err := writeCanonicalJSON(output, value.Index(index)); err != nil {
				return err
			}
		}
		output.WriteByte(']')
		return nil
	case reflect.Map:
		if value.IsNil() {
			output.WriteString("null")
			return nil
		}
		if value.Type().Key().Kind() != reflect.String {
			return errors.New("CanonicalJSON 的 map 鍵必須是字串")
		}
		keys := value.MapKeys()
		sort.Slice(keys, func(left, right int) bool {
			return keys[left].String() < keys[right].String()
		})
		output.WriteByte('{')
		for index, key := range keys {
			if index > 0 {
				output.WriteByte(',')
			}
			if err := writeJSONString(output, key.String()); err != nil {
				return err
			}
			output.WriteByte(':')
			if err := writeCanonicalJSON(output, value.MapIndex(key)); err != nil {
				return err
			}
		}
		output.WriteByte('}')
		return nil
	default:
		return fmt.Errorf("CanonicalJSON 不支援型別 %s", value.Type())
	}
}

func writeJSONString(output *bytes.Buffer, value string) error {
	start := output.Len()
	encoder := json.NewEncoder(output)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return err
	}
	output.Truncate(output.Len() - 1)
	if output.Len() <= start {
		return errors.New("CanonicalJSON 字串編碼失敗")
	}
	return nil
}

func formatPythonFloat(value float64, bitSize int) (string, error) {
	if math.IsNaN(value) || math.IsInf(value, 0) {
		return "", errors.New("CanonicalJSON 不接受 NaN 或無限大")
	}
	abs := math.Abs(value)
	format := byte('g')
	if abs >= 1e-4 && abs < 1e16 {
		format = 'f'
	}
	encoded := strconv.FormatFloat(value, format, -1, bitSize)
	if !strings.ContainsAny(encoded, ".eE") {
		encoded += ".0"
	}
	return encoded, nil
}

// PublishImmutable 以 append-only 語意發布完整位元組，絕不覆寫既有 Artifact。
func PublishImmutable(path string, content []byte) (PublishResult, error) {
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return PublishResult{}, &ArtifactError{Kind: PublishFailed, Path: path, Err: err}
	}

	temporary, err := os.CreateTemp(filepath.Dir(path), "."+filepath.Base(path)+".*.tmp")
	if err != nil {
		return PublishResult{}, &ArtifactError{Kind: PublishFailed, Path: path, Err: err}
	}
	temporaryPath := temporary.Name()
	defer os.Remove(temporaryPath)
	if err := temporary.Chmod(0o600); err != nil {
		return PublishResult{}, &ArtifactError{Kind: PublishFailed, Path: path, Err: err}
	}
	_, err = temporary.Write(content)
	if err == nil {
		err = temporary.Sync()
	}
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return PublishResult{}, &ArtifactError{Kind: PublishFailed, Path: path, Err: err}
	}

	checksum := DigestBytes(content)
	if err := os.Link(temporaryPath, path); err == nil {
		return PublishResult{Path: path, SHA256: checksum, Replayed: false}, nil
	} else if !errors.Is(err, os.ErrExist) {
		return PublishResult{}, &ArtifactError{Kind: PublishFailed, Path: path, Err: err}
	}

	existing, err := os.ReadFile(path)
	if err != nil {
		return PublishResult{}, &ArtifactError{Kind: PublishFailed, Path: path, Err: err}
	}
	if bytes.Equal(existing, content) {
		return PublishResult{Path: path, SHA256: checksum, Replayed: true}, nil
	}
	return PublishResult{}, &ArtifactError{Kind: Conflict, Path: path, Err: errors.New("不可變 Artifact 已存在不同位元組內容")}
}
