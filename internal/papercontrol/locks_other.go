//go:build !linux

package papercontrol

import (
	"context"
	"os"
	"time"
)

type FileLocker struct{}

func NewFileLocker() *FileLocker { return &FileLocker{} }
func (*FileLocker) Lock(context.Context, string, time.Duration) (Unlock, error) {
	return nil, fail("host_linux_required")
}
func (*FileLocker) Owned(string) bool { return false }
func (*FileLocker) Files() []*os.File { return nil }
func (*FileLocker) Close() error      { return nil }
