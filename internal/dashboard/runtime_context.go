package dashboard

import (
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"sync"
	"time"
)

// The active Paper runtime context (agent-paper-runtime-context.json, beside
// the Runtime store) binds the current Operational Release and its exact
// image. /paper/session falls back to it when the store has no review binding
// for the day, and /api/status reports it as the bound release. It is read
// with Lstat (a symbolic link or other non-regular file is refused), at most
// runtimeContextLimit bytes, and only a mode=paper context with a valid
// release identifier is bound. The decoded result is cached by the file's
// identity, size and modification time, so a request that finds the file
// unchanged does not read it again.

// runtimeContextName is the active Paper runtime context file.
const runtimeContextName = "agent-paper-runtime-context.json"

// runtimeContextLimit bounds a runtime context file read.
const runtimeContextLimit = 128 * 1024

// imageIDPattern is the Runtime image identity: the local Docker image ID,
// sha256:<hex>, never a registry reference (the Paper host builds its image;
// workspace/decisions/2026-10-22-aws-decommission-and-local-paper.md).
var imageIDPattern = regexp.MustCompile(`^sha256:[0-9a-f]{64}$`)

// runtimeContextState is what the context file says. reason names why it is
// not bound: missing, unreadable (not a regular file, too large or a read
// error), invalid (undecodable or a bad release id) or not_paper.
type runtimeContextState struct {
	bound     bool
	reason    string
	releaseID string
	// image is the exact image the context names (the Program check needs it);
	// digest is the same image ID, empty when it is not one.
	image  string
	digest string
}

type runtimeContextKey struct {
	info    os.FileInfo
	size    int64
	modTime time.Time
}

func (k runtimeContextKey) same(other runtimeContextKey) bool {
	return k.info != nil && other.info != nil && os.SameFile(k.info, other.info) && k.size == other.size && k.modTime.Equal(other.modTime)
}

// runtimeContextCache keeps the last decoded context file by its stat.
type runtimeContextCache struct {
	mu    sync.Mutex
	key   runtimeContextKey
	value runtimeContextState
	ok    bool
}

// read returns the context next to runtimeDBPath, reading the file only when
// its stat changed. A nil cache reads every time.
func (c *runtimeContextCache) read(runtimeDBPath string) runtimeContextState {
	if runtimeDBPath == "" {
		return runtimeContextState{reason: "missing"}
	}
	path := filepath.Join(filepath.Dir(runtimeDBPath), runtimeContextName)
	info, err := os.Lstat(path)
	if err != nil {
		if os.IsNotExist(err) {
			return runtimeContextState{reason: "missing"}
		}
		return runtimeContextState{reason: "unreadable"}
	}
	if !info.Mode().IsRegular() || info.Size() > runtimeContextLimit {
		return runtimeContextState{reason: "unreadable"}
	}
	key := runtimeContextKey{info: info, size: info.Size(), modTime: info.ModTime()}
	if c != nil {
		c.mu.Lock()
		if c.ok && c.key.same(key) {
			value := c.value
			c.mu.Unlock()
			return value
		}
		c.mu.Unlock()
	}
	value := decodeRuntimeContext(path)
	if c != nil {
		// The file may have changed while it was read; the next request
		// sees the new stat and reads it again.
		if after, err := os.Lstat(path); err == nil && (runtimeContextKey{info: after, size: after.Size(), modTime: after.ModTime()}).same(key) {
			c.mu.Lock()
			c.key, c.value, c.ok = key, value, true
			c.mu.Unlock()
		}
	}
	return value
}

func decodeRuntimeContext(path string) runtimeContextState {
	file, err := os.Open(path)
	if err != nil {
		return runtimeContextState{reason: "unreadable"}
	}
	raw, err := io.ReadAll(io.LimitReader(file, runtimeContextLimit+1))
	_ = file.Close()
	if err != nil || len(raw) > runtimeContextLimit {
		return runtimeContextState{reason: "unreadable"}
	}
	var current struct {
		Release string `json:"operational_release_id"`
		Image   string `json:"exact_image_digest"`
		Mode    string `json:"mode"`
	}
	if json.Unmarshal(raw, &current) != nil || !releaseIdentifier(current.Release) {
		return runtimeContextState{reason: "invalid"}
	}
	if current.Mode != "paper" {
		return runtimeContextState{reason: "not_paper"}
	}
	state := runtimeContextState{bound: true, releaseID: current.Release, image: current.Image}
	state.digest = imageDigest(current.Image)
	return state
}

// imageDigest is the image ID when reference is one, or "" when it is not
// (a registry reference included).
func imageDigest(reference string) string {
	if !imageIDPattern.MatchString(reference) {
		return ""
	}
	return reference
}
