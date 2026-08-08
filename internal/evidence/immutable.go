// Package evidence owns byte-level SHA-256 and immutable publication mechanics.
package evidence

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"path/filepath"
)

// ErrorKind identifies a deterministic artifact failure without conferring authority.
type ErrorKind string

const (
	NotFound      ErrorKind = "not_found"
	ReadFailed    ErrorKind = "read_failed"
	PublishFailed ErrorKind = "publish_failed"
	Conflict      ErrorKind = "conflict"
)

// ArtifactError describes a deterministic artifact operation failure.
type ArtifactError struct {
	Kind ErrorKind
	Path string
	Err  error
}

func (e *ArtifactError) Error() string {
	return fmt.Sprintf("artifact %s at %s: %v", e.Kind, e.Path, e.Err)
}

func (e *ArtifactError) Unwrap() error { return e.Err }

// ByteSnapshot is one observed immutable byte sequence and its digest.
type ByteSnapshot struct {
	Path    string
	Content []byte
	SHA256  string
}

// PublishResult records an immutable publication or an identical replay.
type PublishResult struct {
	Path     string
	SHA256   string
	Replayed bool
}

// DigestBytes returns the lowercase SHA-256 digest of value.
func DigestBytes(value []byte) string {
	digest := sha256.Sum256(value)
	return hex.EncodeToString(digest[:])
}

// DigestPath reads and hashes one artifact.
func DigestPath(path string) (string, error) {
	snapshot, err := ReadSnapshot(path)
	if err != nil {
		return "", err
	}
	return snapshot.SHA256, nil
}

// ReadSnapshot reads one artifact and binds the observed bytes to its digest.
func ReadSnapshot(path string) (ByteSnapshot, error) {
	content, err := os.ReadFile(path)
	if err != nil {
		kind := ReadFailed
		if errors.Is(err, os.ErrNotExist) {
			kind = NotFound
		}
		return ByteSnapshot{}, &ArtifactError{Kind: kind, Path: path, Err: err}
	}
	return ByteSnapshot{Path: path, Content: content, SHA256: DigestBytes(content)}, nil
}

// PublishImmutable publishes complete bytes without replacing an existing artifact.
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
	return PublishResult{}, &ArtifactError{Kind: Conflict, Path: path, Err: errors.New("immutable artifact already exists with different bytes")}
}
