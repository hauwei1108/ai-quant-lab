package evidence

import (
	"bytes"
	"errors"
	"fmt"
	"math"
	"reflect"
	"sort"
	"strconv"
	"strings"
	"unicode/utf8"
)

// CanonicalJSON 以 Python ensure_ascii=False、sort_keys 與 compact separator 語意產生雜湊綁定位元組。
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
		return writeCanonicalJSONString(output, value.String())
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
		sort.Slice(keys, func(left, right int) bool { return keys[left].String() < keys[right].String() })
		output.WriteByte('{')
		for index, key := range keys {
			if index > 0 {
				output.WriteByte(',')
			}
			if err := writeCanonicalJSONString(output, key.String()); err != nil {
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

func writeCanonicalJSONString(output *bytes.Buffer, value string) error {
	if !utf8.ValidString(value) {
		return errors.New("CanonicalJSON 字串不是有效 UTF-8")
	}
	output.WriteByte('"')
	for _, character := range value {
		switch character {
		case '"':
			output.WriteString(`\"`)
		case '\\':
			output.WriteString(`\\`)
		case '\b':
			output.WriteString(`\b`)
		case '\t':
			output.WriteString(`\t`)
		case '\n':
			output.WriteString(`\n`)
		case '\f':
			output.WriteString(`\f`)
		case '\r':
			output.WriteString(`\r`)
		default:
			if character < 0x20 {
				output.WriteString(`\u00`)
				output.WriteString(fmt.Sprintf("%02x", character))
				continue
			}
			output.WriteRune(character)
		}
	}
	output.WriteByte('"')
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
