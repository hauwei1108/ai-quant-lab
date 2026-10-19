//go:build linux

package papercontrol

import (
	"os"
	"path/filepath"
	"syscall"
	"testing"
)

func TestRepairWriteCreatesTraversableParentDirectories(t *testing.T) {
	old := syscall.Umask(0022)
	defer syscall.Umask(old)
	root := t.TempDir()
	path := filepath.Join(root, "workspace", "automation", "new", "file.json")
	if err := repairWrite(path, []byte("{}")); err != nil {
		t.Fatal(err)
	}
	for _, dir := range []string{filepath.Join(root, "workspace"), filepath.Join(root, "workspace", "automation"), filepath.Dir(path)} {
		info, err := os.Stat(dir)
		if err != nil {
			t.Fatal(err)
		}
		if info.Mode().Perm() != 0755 {
			t.Fatalf("%s mode=%v", dir, info.Mode().Perm())
		}
	}
}
