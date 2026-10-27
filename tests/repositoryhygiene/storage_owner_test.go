package repositoryhygiene_test

import (
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// The canonical Runtime store has one owner, the Paper container
// (workspace/decisions/2026-10-27-storage-single-owner.md). The Host reads it
// only through a VACUUM INTO snapshot, and the QA rehearsal opens its own
// copy of that snapshot; nothing else on the Host links a SQLite driver.
var hostSQLiteOpeners = map[string]struct{}{
	"internal/papercontrol/capability_rehearsal.go": {},
	"internal/papercontrol/sqlite_snapshot.go":      {},
}

var sqliteDriver = regexp.MustCompile(`"(modernc\.org/sqlite|database/sql)"`)

func TestHostOpensTheRuntimeStoreOnlyThroughASnapshot(t *testing.T) {
	root := repositoryRoot(t)
	var found []string
	for _, directory := range []string{"internal/papercontrol", "cmd/quant-paper-control"} {
		entries, err := os.ReadDir(filepath.Join(root, directory))
		if err != nil {
			t.Fatal(err)
		}
		for _, entry := range entries {
			name := entry.Name()
			if entry.IsDir() || !strings.HasSuffix(name, ".go") || strings.HasSuffix(name, "_test.go") {
				continue
			}
			raw, err := os.ReadFile(filepath.Join(root, directory, name))
			if err != nil {
				t.Fatal(err)
			}
			if sqliteDriver.Match(raw) {
				found = append(found, directory+"/"+name)
			}
		}
	}
	sort.Strings(found)
	for _, name := range found {
		if _, allowed := hostSQLiteOpeners[name]; !allowed {
			t.Errorf("%s opens SQLite on the Host; read the Runtime store through a snapshot or the read API", name)
		}
	}
}

// No Host unit or script mounts the Paper runtime directory into another
// container; the Dashboard reads it through the owner's read API socket.
func TestNoHostScriptMountsThePaperRuntimeDirectory(t *testing.T) {
	root := repositoryRoot(t)
	entries, err := os.ReadDir(filepath.Join(root, "deploy", "host"))
	if err != nil {
		t.Fatal(err)
	}
	paperRuntime := regexp.MustCompile(`source=[^,\s]*/paper/runtime\b`)
	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}
		raw, err := os.ReadFile(filepath.Join(root, "deploy", "host", entry.Name()))
		if err != nil {
			t.Fatal(err)
		}
		if paperRuntime.Match(raw) {
			t.Errorf("deploy/host/%s mounts the Paper runtime directory", entry.Name())
		}
	}
}
