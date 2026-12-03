package papercontrol

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"
)

// botDataTickSnapshot is one Development snapshot: its requested range and
// the run id in its file names.
type botDataTickSnapshot struct{ start, end, run string }

func (s botDataTickSnapshot) name() string { return s.start + "_" + s.end + "." + s.run }

func botDataTickEntry(t *testing.T, root string, s botDataTickSnapshot) map[string]any {
	t.Helper()
	data := `{"trading_date":"` + s.start + `","contract":"TXFR1"}` + "\n"
	manifest := `{"run":"` + s.run + `"}` + "\n"
	digest := func(content string) string {
		sum := sha256.Sum256([]byte(content))
		return hex.EncodeToString(sum[:])
	}
	for name, content := range map[string]string{s.name() + ".jsonl": data, s.name() + ".manifest.json": manifest} {
		if err := os.WriteFile(filepath.Join(root, name), []byte(content), 0o640); err != nil {
			t.Fatal(err)
		}
	}
	return map[string]any{
		"snapshot_id":     s.run,
		"record_count":    json.Number("12345678901234567890"),
		"requested_start": s.start,
		"requested_end":   s.end,
		// The producer's own absolute path, as Development's container wrote it.
		"manifest_path":   "/opt/aiql/workspace/data/market/finmind/FuturesKbars1mFromTick/TX/" + s.name() + ".manifest.json",
		"manifest_sha256": digest(manifest),
		"data_path":       "/opt/aiql/workspace/data/market/finmind/FuturesKbars1mFromTick/TX/" + s.name() + ".jsonl",
		"data_sha256":     digest(data),
	}
}

func botDataTickWriteIndex(t *testing.T, root string, entries []map[string]any) {
	t.Helper()
	raw, err := json.Marshal(map[string]any{"source": "finmind", "dataset": "FuturesKbars1mFromTick", "product": "TX", "session": "day", "snapshots": entries})
	if err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "latest-index.json"), raw, 0o640); err != nil {
		t.Fatal(err)
	}
}

// botDataTickSource writes Development's TX tick folder with these snapshots.
func botDataTickSource(t *testing.T, root string, snapshots ...botDataTickSnapshot) []map[string]any {
	t.Helper()
	if err := os.MkdirAll(root, 0o755); err != nil {
		t.Fatal(err)
	}
	entries := []map[string]any{}
	for _, snapshot := range snapshots {
		entries = append(entries, botDataTickEntry(t, root, snapshot))
	}
	botDataTickWriteIndex(t, root, entries)
	return entries
}

func botDataTickRead(t *testing.T, root string) []map[string]any {
	t.Helper()
	raw, err := os.ReadFile(filepath.Join(root, "latest-index.json"))
	if err != nil {
		t.Fatal(err)
	}
	var index map[string]any
	decoder := json.NewDecoder(strings.NewReader(string(raw)))
	decoder.UseNumber()
	if err := decoder.Decode(&index); err != nil {
		t.Fatal(err)
	}
	if index["source"] != "finmind" || index["dataset"] != "FuturesKbars1mFromTick" || index["product"] != "TX" || index["session"] != "day" {
		t.Fatalf("the index lost its identity: %v", index)
	}
	entries := []map[string]any{}
	for _, entry := range index["snapshots"].([]any) {
		entries = append(entries, entry.(map[string]any))
	}
	return entries
}

func botDataTickHost(t *testing.T) (source, target string, owners *[]string) {
	t.Helper()
	root := t.TempDir()
	cfg := Config{Root: root}
	source, target = botDataTickRoots(cfg)
	if err := os.MkdirAll(filepath.Dir(filepath.Dir(filepath.Dir(target))), 0o755); err != nil {
		t.Fatal(err)
	}
	chown, fchown := hostChown, hostFchown
	t.Cleanup(func() { hostChown, hostFchown = chown, fchown })
	recorded := []string{}
	hostChown = func(path string, uid, gid int) error {
		recorded = append(recorded, filepath.Base(path)+" "+itoa(uid)+":"+itoa(gid))
		return nil
	}
	hostFchown = func(file *os.File, uid, gid int) error {
		recorded = append(recorded, "file "+itoa(uid)+":"+itoa(gid))
		return nil
	}
	return source, target, &recorded
}

func TestB1sTickHistoryIsCopiedFromDevelopmentFromTheSignalStartOn(t *testing.T) {
	source, target, owners := botDataTickHost(t)
	entries := botDataTickSource(t, source,
		botDataTickSnapshot{"2025-07-01", "2025-12-31", "old"},
		botDataTickSnapshot{"2025-10-01", "2026-01-02", "edge"},
		botDataTickSnapshot{"2026-01-02", "2026-10-30", "main"},
	)
	if code := botDataTickHistory(source, target); code != "" {
		t.Fatalf("unexpected code %s", code)
	}
	// Only what reaches B1's signal start, entries unchanged.
	if got := botDataTickRead(t, target); !reflect.DeepEqual(got, []map[string]any{entries[1], entries[2]}) {
		t.Fatalf("unexpected index %v", got)
	}
	for _, name := range []string{"2025-10-01_2026-01-02.edge.jsonl", "2026-01-02_2026-10-30.main.manifest.json"} {
		copied, err := os.ReadFile(filepath.Join(target, name))
		original, _ := os.ReadFile(filepath.Join(source, name))
		if err != nil || string(copied) != string(original) {
			t.Fatalf("%s was not copied byte for byte", name)
		}
		if info, _ := os.Stat(filepath.Join(target, name)); info.Mode().Perm() != 0o660 {
			t.Fatalf("%s has mode %v", name, info.Mode())
		}
	}
	if recoveryExists(filepath.Join(target, "2025-07-01_2025-12-31.old.jsonl")) {
		t.Fatal("a snapshot before the signal start was copied")
	}
	// The three missing folders, four files and the index, all the bots' user's.
	if strings.Join((*owners)[:3], ",") != "finmind 10001:10001,FuturesKbars1mFromTick 10001:10001,TX 10001:10001" || len(*owners) != 8 || strings.Count(strings.Join(*owners, ","), "10001:10001") != 8 {
		t.Fatalf("unexpected owners %v", *owners)
	}
	// A second run finds nothing missing and writes nothing.
	*owners = nil
	if code := botDataTickHistory(source, target); code != "" || len(*owners) != 0 {
		t.Fatalf("the second run did something: %s %v", code, *owners)
	}
	leftovers, _ := filepath.Glob(filepath.Join(target, ".tick-*"))
	if len(leftovers) != 0 {
		t.Fatalf("staging files were left behind: %v", leftovers)
	}
}

func TestB1sTickHistoryKeepsWhatPaperAlreadyHas(t *testing.T) {
	source, target, _ := botDataTickHost(t)
	entries := botDataTickSource(t, source, botDataTickSnapshot{"2026-01-02", "2026-10-30", "main"})
	// Paper has a later single day of its own and the same main snapshot's
	// files without its index entry.
	if err := os.MkdirAll(target, 0o755); err != nil {
		t.Fatal(err)
	}
	own := botDataTickEntry(t, target, botDataTickSnapshot{"2026-11-03", "2026-11-03", "own"})
	botDataTickEntry(t, target, botDataTickSnapshot{"2026-01-02", "2026-10-30", "main"})
	botDataTickWriteIndex(t, target, []map[string]any{own})
	if code := botDataTickHistory(source, target); code != "" {
		t.Fatalf("unexpected code %s", code)
	}
	// Development's entries come first, so Paper's own capture of a day wins.
	if got := botDataTickRead(t, target); !reflect.DeepEqual(got, []map[string]any{entries[0], own}) {
		t.Fatalf("unexpected index %v", got)
	}
}

func TestB1sTickHistoryReportsAListedSnapshotWhoseFilesAreGoneAndClearsItsOwnLeftovers(t *testing.T) {
	source, target, _ := botDataTickHost(t)
	entries := botDataTickSource(t, source, botDataTickSnapshot{"2026-01-02", "2026-10-30", "main"})
	if err := os.MkdirAll(target, 0o755); err != nil {
		t.Fatal(err)
	}
	botDataTickWriteIndex(t, target, entries)
	staged := filepath.Join(target, ".tick-history-123")
	if err := os.WriteFile(staged, []byte("cut off"), 0o600); err != nil {
		t.Fatal(err)
	}
	if code := botDataTickHistory(source, target); code != "tick_history_files_missing" {
		t.Fatalf("unexpected code %q", code)
	}
	if recoveryExists(staged) {
		t.Fatal("a staged file of an earlier run was left")
	}
}

func TestB1sTickHistoryRefusesWhatItCannotVouchFor(t *testing.T) {
	for _, tc := range []struct {
		name, code string
		change     func(t *testing.T, source, target string)
	}{
		{"no Development folder", "tick_history_unavailable", func(t *testing.T, source, _ string) {
			if err := os.RemoveAll(source); err != nil {
				t.Fatal(err)
			}
		}},
		{"Development's folder is a link", "tick_history_unavailable", func(t *testing.T, source, _ string) {
			moved := source + ".moved"
			if err := os.Rename(source, moved); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(moved, source); err != nil {
				t.Fatal(err)
			}
		}},
		{"an index of another dataset", "tick_history_index_invalid", func(t *testing.T, source, _ string) {
			if err := os.WriteFile(filepath.Join(source, "latest-index.json"), []byte(`{"source":"shioaji","dataset":"FuturesKbars1m","product":"TX","snapshots":[]}`), 0o640); err != nil {
				t.Fatal(err)
			}
		}},
		{"a night index", "tick_history_index_invalid", func(t *testing.T, source, _ string) {
			if err := os.WriteFile(filepath.Join(source, "latest-index.json"), []byte(`{"source":"finmind","dataset":"FuturesKbars1mFromTick","product":"TX","session":"night","snapshots":[]}`), 0o640); err != nil {
				t.Fatal(err)
			}
		}},
		{"a file that does not hash to its entry", "tick_history_source_changed", func(t *testing.T, source, _ string) {
			if err := os.WriteFile(filepath.Join(source, "2026-01-02_2026-10-30.main.jsonl"), []byte("changed\n"), 0o640); err != nil {
				t.Fatal(err)
			}
		}},
		{"a file name that leaves the folder", "tick_history_index_invalid", func(t *testing.T, source, _ string) {
			raw, _ := os.ReadFile(filepath.Join(source, "latest-index.json"))
			raw = []byte(strings.ReplaceAll(string(raw), "2026-01-02_2026-10-30.main.jsonl", "..\\\\..\\\\x.jsonl"))
			if err := os.WriteFile(filepath.Join(source, "latest-index.json"), raw, 0o640); err != nil {
				t.Fatal(err)
			}
		}},
		{"Paper's folder is a link", "tick_history_unavailable", func(t *testing.T, _, target string) {
			elsewhere := t.TempDir()
			if err := os.MkdirAll(filepath.Dir(target), 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(elsewhere, target); err != nil {
				t.Fatal(err)
			}
		}},
		{"Paper has other bytes under the same name", "tick_history_conflict", func(t *testing.T, _, target string) {
			if err := os.MkdirAll(target, 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(target, "2026-01-02_2026-10-30.main.manifest.json"), []byte("other\n"), 0o640); err != nil {
				t.Fatal(err)
			}
		}},
		{"Paper's index is not this dataset's", "tick_history_index_invalid", func(t *testing.T, _, target string) {
			if err := os.MkdirAll(target, 0o755); err != nil {
				t.Fatal(err)
			}
			if err := os.WriteFile(filepath.Join(target, "latest-index.json"), []byte(`{"source":"finmind","dataset":"FuturesKbars1mFromTick","product":"TMF","snapshots":[]}`), 0o640); err != nil {
				t.Fatal(err)
			}
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			source, target, _ := botDataTickHost(t)
			botDataTickSource(t, source, botDataTickSnapshot{"2026-01-02", "2026-10-30", "main"})
			tc.change(t, source, target)
			before, _ := os.ReadFile(filepath.Join(target, "latest-index.json"))
			if code := botDataTickHistory(source, target); code != tc.code {
				t.Fatalf("code %q, want %q", code, tc.code)
			}
			// Paper's index is never written on a refusal.
			if after, _ := os.ReadFile(filepath.Join(target, "latest-index.json")); string(after) != string(before) {
				t.Fatalf("the index changed: %s", after)
			}
		})
	}
}

func TestBotDataCopiesB1sHistoryBeforeThePublicDataAndRecordsWhyItCouldNot(t *testing.T) {
	fx := botDataHost(t, botDataTestDay+" 07:40:00")
	source, target := botDataTickRoots(fx.cfg)
	if err := os.RemoveAll(source); err != nil {
		t.Fatal(err)
	}
	fx.run()
	if item := fx.item("tx_history"); item != (botDataItem{Status: "failed", Code: "tick_history_unavailable", Attempts: 1, At: "07:40"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	// The public data does not wait for it.
	if item := fx.item("tmf_daily"); item.Status != "ok" {
		t.Fatalf("unexpected public item %+v", item)
	}
	botDataTickSource(t, source, botDataTickSnapshot{"2026-01-02", "2026-10-30", "main"})
	fx.at("07:50:00")
	fx.run()
	if item := fx.item("tx_history"); item != (botDataItem{Status: "ok", Attempts: 2, At: "07:50"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	if len(botDataTickRead(t, target)) != 1 {
		t.Fatal("the history was not copied")
	}
}

func TestBotDataAlsoCopiesB1sHistoryAfterTheNightOpen(t *testing.T) {
	// A release switched in after the close: the job's first run that day is
	// the comparison after the night open, and the history is in place (and
	// visible in bot-status) before the next morning's signal.
	fx := botDataHost(t, botDataTestDay+" 15:05:00")
	_, target := botDataTickRoots(fx.cfg)
	fx.run()
	if item := fx.item("tx_history"); item != (botDataItem{Status: "ok", Attempts: 1, At: "15:05"}) {
		t.Fatalf("unexpected item %+v", item)
	}
	if len(botDataTickRead(t, target)) != 1 {
		t.Fatal("the history was not copied")
	}
}
