package paperday

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
)

const SelectorDefaultPath = "workspace/automation/selector/paper-selector-2.0.0.json"

// SelectorConfig is independently published data for the isolated decision
// process. It contains no execution settings, strategy definitions or secrets.
type SelectorConfig struct {
	SchemaVersion   int    `json:"paper_selector_schema_version"`
	Version         string `json:"version"`
	Model           string `json:"model"`
	Reasoning       string `json:"reasoning"`
	PremarketPrompt string `json:"premarket_prompt"`
	IntradayPrompt  string `json:"intraday_prompt"`
}

func LoadSelectorConfig(root string) (SelectorConfig, string, error) {
	path := filepath.Join(root, filepath.FromSlash(SelectorDefaultPath))
	external := filepath.Join(root, ".paper-selector", "current.json")
	if info, err := os.Lstat(external); err == nil {
		if !info.Mode().IsRegular() {
			return SelectorConfig{}, "", ErrPlanInvalid
		}
		path = external
	} else if !os.IsNotExist(err) {
		return SelectorConfig{}, "", err
	}
	raw, err := os.ReadFile(path)
	if err != nil {
		return SelectorConfig{}, "", err
	}
	return DecodeSelectorConfig(raw)
}

func DecodeSelectorConfig(raw []byte) (SelectorConfig, string, error) {
	if len(raw) == 0 || len(raw) > 32768 {
		return SelectorConfig{}, "", ErrPlanInvalid
	}
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var value SelectorConfig
	var trailing any
	if decoder.Decode(&value) != nil || decoder.Decode(&trailing) != io.EOF {
		return SelectorConfig{}, "", ErrPlanInvalid
	}
	validReasoning := map[string]bool{"low": true, "medium": true, "high": true, "xhigh": true, "max": true, "ultra": true}
	if value.SchemaVersion != 1 || !regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`).MatchString(value.Version) || !regexp.MustCompile(`^gpt-[A-Za-z0-9._-]{1,64}$`).MatchString(value.Model) || !validReasoning[value.Reasoning] || len(value.PremarketPrompt) == 0 || len(value.IntradayPrompt) == 0 {
		return SelectorConfig{}, "", fmt.Errorf("%w: selector configuration", ErrPlanInvalid)
	}
	digest := sha256.Sum256(raw)
	return value, hex.EncodeToString(digest[:]), nil
}
