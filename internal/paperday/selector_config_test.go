package paperday

import (
	"os"
	"path/filepath"
	"testing"
)

func TestSelectorConfigFallsBackOnlyWhenExternalFileIsAbsent(t *testing.T) {
	root := t.TempDir()
	defaultRaw, err := os.ReadFile(filepath.Join(repositoryRoot(t), filepath.FromSlash(SelectorDefaultPath)))
	if err != nil {
		t.Fatal(err)
	}
	defaultPath := filepath.Join(root, filepath.FromSlash(SelectorDefaultPath))
	if err = os.MkdirAll(filepath.Dir(defaultPath), 0o750); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(defaultPath, defaultRaw, 0o640); err != nil {
		t.Fatal(err)
	}
	if err = os.MkdirAll(filepath.Join(root, ".paper-selector"), 0o750); err != nil {
		t.Fatal(err)
	}
	config, defaultSHA, err := LoadSelectorConfig(root)
	if err != nil || config.Version != "2.0.0" || defaultSHA == "" {
		t.Fatalf("empty override directory blocked the image default: %+v %s %v", config, defaultSHA, err)
	}
	external := filepath.Join(root, ".paper-selector", "current.json")
	if err = os.WriteFile(external, defaultRaw, 0o640); err != nil {
		t.Fatal(err)
	}
	_, externalSHA, err := LoadSelectorConfig(root)
	if err != nil || externalSHA != defaultSHA {
		t.Fatalf("exact external selector was not loaded: %s %v", externalSHA, err)
	}
}
