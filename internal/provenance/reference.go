// Package provenance validates hash-bound references from untrusted evidence data.
package provenance

import (
	"errors"
	"regexp"
	"strings"
)

var sha256Pattern = regexp.MustCompile(`^[0-9a-f]{64}$`)

// ArtifactReference identifies untrusted artifact bytes by path and expected digest.
type ArtifactReference struct {
	Path   string
	SHA256 string
}

// ParseArtifactReference validates a decoded evidence reference and fails closed.
func ParseArtifactReference(value any) (ArtifactReference, error) {
	reference, ok := value.(map[string]any)
	if !ok {
		return ArtifactReference{}, errors.New("reference must be an object")
	}
	path, pathOK := reference["path"].(string)
	digest, digestOK := reference["sha256"].(string)
	if !pathOK || strings.TrimSpace(path) == "" || !digestOK || !sha256Pattern.MatchString(digest) {
		return ArtifactReference{}, errors.New("reference path or sha256 is invalid")
	}
	return ArtifactReference{Path: path, SHA256: digest}, nil
}

// DigestMatches reports whether actual is exactly the reference's expected digest.
func DigestMatches(reference ArtifactReference, actual string) bool {
	return reference.SHA256 == actual
}
