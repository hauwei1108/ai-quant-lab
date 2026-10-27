package papercontrol

import (
	"os"
	"path/filepath"
	"testing"
)

// The Paper container owns its workspace. A symlink it plants there must never
// make root create, chown or write anything outside the directory it meant.
func TestOwnedDirectoryAndWriteOwnedRefuseAPlantedSymlink(t *testing.T) {
	f := newHostFixture(t)
	trusted := filepath.Join(f.root, "trusted", "paper")
	outside := filepath.Join(f.root, "outside")
	for _, dir := range []string{filepath.Join(trusted, "workspace", "data"), outside} {
		if err := os.MkdirAll(dir, 0o755); err != nil {
			t.Fatal(err)
		}
	}
	if err := os.Symlink(outside, filepath.Join(trusted, "workspace", "data", "market")); err != nil {
		t.Fatal(err)
	}
	if err := ownedDirectory(trusted, filepath.Join(trusted, "workspace", "data", "market", "realtime"), 0o770, runtimeImageUID, runtimeImageUID); err == nil {
		t.Fatal("symlinked component accepted")
	}
	if entries, _ := os.ReadDir(outside); len(entries) != 0 {
		t.Fatalf("created behind the symlink: %v", entries)
	}
	for _, path := range []string{outside, trusted, filepath.Join(trusted, "..")} {
		if err := ownedDirectory(trusted, path, 0o770, runtimeImageUID, runtimeImageUID); err == nil {
			t.Fatal("path outside the trusted root accepted", path)
		}
	}
	// Missing components are created with the mode and owner; existing ones
	// are left as they are.
	target := filepath.Join(trusted, "runtime", "candidate-validation")
	if err := ownedDirectory(trusted, target, 0o770, runtimeImageUID, runtimeImageUID); err != nil {
		t.Fatal(err)
	}
	for _, path := range []string{filepath.Join(trusted, "runtime"), target} {
		info, err := os.Lstat(path)
		if err != nil || !info.IsDir() || info.Mode().Perm() != 0o770 {
			t.Fatalf("%s: %v %v", path, info, err)
		}
		owned := false
		for _, record := range f.chowns {
			owned = owned || record.path == path && record.uid == runtimeImageUID && record.gid == runtimeImageUID
		}
		if !owned {
			t.Fatalf("%s not owned by the Runtime user: %v", path, f.chowns)
		}
	}
	// A symlink pre-planted at the destination is replaced, never followed.
	victim := filepath.Join(f.root, "victim.conf")
	if err := os.WriteFile(victim, []byte("keep"), 0o600); err != nil {
		t.Fatal(err)
	}
	destination := filepath.Join(target, "context.yaml")
	if err := os.Symlink(victim, destination); err != nil {
		t.Fatal(err)
	}
	if err := writeOwned(destination, []byte("yaml"), 0o640, runtimeImageUID, runtimeImageUID); err != nil {
		t.Fatal(err)
	}
	if raw, _ := os.ReadFile(victim); string(raw) != "keep" {
		t.Fatalf("root wrote through the planted symlink: %q", raw)
	}
	if info, err := os.Lstat(destination); err != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0o640 {
		t.Fatalf("destination %v %v", info, err)
	}
	if raw, _ := os.ReadFile(destination); string(raw) != "yaml" {
		t.Fatalf("destination content %q", raw)
	}
	entries, _ := os.ReadDir(target)
	if len(entries) != 1 {
		t.Fatalf("temporary file left behind: %v", entries)
	}
	// A directory that is itself a symlink is refused before anything is written.
	linked := filepath.Join(trusted, "linked")
	if err := os.Symlink(outside, linked); err != nil {
		t.Fatal(err)
	}
	if err := writeOwned(filepath.Join(linked, "x.yaml"), []byte("x"), 0o640, runtimeImageUID, runtimeImageUID); err == nil {
		t.Fatal("write into a symlinked directory accepted")
	}
	if entries, _ := os.ReadDir(outside); len(entries) != 0 {
		t.Fatalf("written behind the symlinked directory: %v", entries)
	}
}
