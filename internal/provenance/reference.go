// Package provenance 驗證不受信任 Evidence 資料中的雜湊綁定參照。
package provenance

import (
	"errors"
	"regexp"
	"strings"
)

var sha256Pattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

// ArtifactReference 以路徑與預期雜湊識別不受信任的 Artifact 位元組。
type ArtifactReference struct {
	Path   string
	SHA256 string
}

// ParseArtifactReference 驗證已解碼 Evidence 參照，格式不正確時 fail closed。
func ParseArtifactReference(value any) (ArtifactReference, error) {
	reference, ok := value.(map[string]any)
	if !ok {
		return ArtifactReference{}, errors.New("參照必須是物件")
	}
	path, pathOK := reference["path"].(string)
	digest, digestOK := reference["sha256"].(string)
	if !pathOK || strings.TrimSpace(path) == "" || !digestOK || !sha256Pattern.MatchString(digest) {
		return ArtifactReference{}, errors.New("參照路徑或 SHA-256 無效")
	}
	return ArtifactReference{Path: path, SHA256: digest}, nil
}

// DigestMatches 回報 actual 是否精確符合參照的預期雜湊。
func DigestMatches(reference ArtifactReference, actual string) bool {
	return reference.SHA256 == actual
}
