package papercontrol

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
)

// B1's TX 13:30 history (docs/operations/paper-host.md, "bot 自己抓資料").
// The signal wants 60 earlier deviations, and its 13:30 prices before
// November are FinMind's tick-derived minute bars, frozen since the sponsor
// ended on 2026-11-03. Development holds them from 2021 through 2026-10-30; the
// bots' folder (Paper's market data) did not have them, so B1 could not count
// back further than the host's own daily captures. This step copies the
// Development snapshots the signal reads into Paper's folder and adds them to
// its selector index. It copies files byte for byte after checking each one's
// SHA-256 against Development's index, never changes or removes a file or an
// index entry Paper already has, and writes nothing else.

const (
	botDataTickDataset = "FuturesKbars1mFromTick"
	botDataTickProduct = "TX"
	// Free space kept after the copy, as the candidate seed keeps.
	botDataTickReserve  = 256 * 1024 * 1024
	botDataTickIndexMax = 4 * 1024 * 1024
)

// A snapshot file's base name as the Market CLI writes it:
// <start>_<end>.<run id>.jsonl and .manifest.json.
var botDataTickName = regexp.MustCompile(`^[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{4}-[0-9]{2}-[0-9]{2}\.[A-Za-z0-9]{1,64}\.(jsonl|manifest\.json)$`)

// botDataTickRoots are Development's TX tick bars and Paper's.
func botDataTickRoots(cfg Config) (source, target string) {
	tail := filepath.Join("workspace", "data", "market", "finmind", botDataTickDataset, botDataTickProduct)
	return filepath.Join(cfg.Root, "development", tail), filepath.Join(cfg.Root, "paper", tail)
}

type botDataTickIndex struct {
	raw       map[string]json.RawMessage
	snapshots []map[string]any
}

func botDataReadTickIndex(path string) (botDataTickIndex, string) {
	if !regularFile(path) {
		return botDataTickIndex{}, "tick_history_index_missing"
	}
	file, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW, 0)
	if err != nil {
		return botDataTickIndex{}, "tick_history_index_unreadable"
	}
	defer file.Close()
	raw, err := io.ReadAll(io.LimitReader(file, botDataTickIndexMax+1))
	if err != nil || len(raw) > botDataTickIndexMax {
		return botDataTickIndex{}, "tick_history_index_unreadable"
	}
	var index botDataTickIndex
	// Numbers stay as written: an entry goes back out exactly as it came in.
	var snapshots []map[string]any
	if json.Unmarshal(raw, &index.raw) != nil {
		return botDataTickIndex{}, "tick_history_index_invalid"
	}
	decoder := json.NewDecoder(bytes.NewReader(index.raw["snapshots"]))
	decoder.UseNumber()
	if decoder.Decode(&snapshots) != nil || snapshots == nil {
		return botDataTickIndex{}, "tick_history_index_invalid"
	}
	var source, dataset, product string
	_ = json.Unmarshal(index.raw["source"], &source)
	_ = json.Unmarshal(index.raw["dataset"], &dataset)
	_ = json.Unmarshal(index.raw["product"], &product)
	if source != "finmind" || dataset != botDataTickDataset || product != botDataTickProduct {
		return botDataTickIndex{}, "tick_history_index_invalid"
	}
	if session := index.raw["session"]; session != nil && string(session) != `"day"` {
		return botDataTickIndex{}, "tick_history_index_invalid"
	}
	index.snapshots = snapshots
	return index, ""
}

// botDataTickFile is one file a snapshot entry names: its base name in the
// root and the SHA-256 the index records for it.
type botDataTickFile struct{ name, sha string }

func botDataTickFiles(snapshot map[string]any) ([]botDataTickFile, bool) {
	files := []botDataTickFile{}
	for _, key := range []string{"manifest", "data"} {
		path, _ := snapshot[key+"_path"].(string)
		sha, _ := snapshot[key+"_sha256"].(string)
		name := path[strings.LastIndexAny(path, `/\`)+1:]
		if !botDataTickName.MatchString(name) || !recoverySHA.MatchString(sha) {
			return nil, false
		}
		files = append(files, botDataTickFile{name, sha})
	}
	return files, true
}

func botDataFileSha(path string) (string, int64, bool) {
	file, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "", 0, false
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return "", 0, false
	}
	hash := sha256.New()
	size, err := io.Copy(hash, file)
	if err != nil {
		return "", 0, false
	}
	return hex.EncodeToString(hash.Sum(nil)), size, true
}

// botDataTickHistory brings Paper's TX tick bars up to Development's for the
// snapshots the signal reads: every one that reaches B1's signal start. It
// answers "" when Paper then has them all (copied now or before), or a code.
func botDataTickHistory(source, target string) string {
	// Paper's market folder must be there; finmind/<dataset>/TX under it is
	// made when missing, each directory a real one owned by the bots' user.
	market := filepath.Dir(filepath.Dir(filepath.Dir(target)))
	for _, directory := range []string{source, market} {
		if !realDirectory(directory) {
			return "tick_history_unavailable"
		}
	}
	origin, code := botDataReadTickIndex(filepath.Join(source, "latest-index.json"))
	if code != "" {
		return code
	}
	for _, directory := range []string{filepath.Dir(filepath.Dir(target)), filepath.Dir(target), target} {
		if realDirectory(directory) {
			continue
		}
		if _, err := os.Lstat(directory); err == nil || !os.IsNotExist(err) {
			return "tick_history_unavailable"
		}
		if os.Mkdir(directory, 0o770) != nil || hostChown(directory, 10001, 10001) != nil {
			return "tick_history_write_failed"
		}
	}
	// What an earlier run that was cut off staged is this program's own.
	if leftovers, err := filepath.Glob(filepath.Join(target, ".tick-*")); err == nil {
		for _, leftover := range leftovers {
			if regularFile(leftover) {
				_ = os.Remove(leftover)
			}
		}
	}
	destination := botDataTickIndex{raw: map[string]json.RawMessage{}, snapshots: []map[string]any{}}
	indexPath := filepath.Join(target, "latest-index.json")
	if _, err := os.Lstat(indexPath); err == nil {
		if destination, code = botDataReadTickIndex(indexPath); code != "" {
			return code
		}
	} else if !os.IsNotExist(err) {
		return "tick_history_index_unreadable"
	} else {
		for key, value := range origin.raw {
			if key != "snapshots" {
				destination.raw[key] = value
			}
		}
	}
	// An entry Paper lists counts as present only with both of its files.
	present := map[string]bool{}
	for _, snapshot := range destination.snapshots {
		files, ok := botDataTickFiles(snapshot)
		if !ok {
			continue
		}
		whole := true
		for _, file := range files {
			if !regularFile(filepath.Join(target, file.name)) {
				whole = false
			}
		}
		present[files[1].sha] = whole
	}
	type copyJob struct {
		snapshot map[string]any
		files    []botDataTickFile
	}
	var jobs []copyJob
	var needed int64
	for _, snapshot := range origin.snapshots {
		end, _ := snapshot["requested_end"].(string)
		if !recoveryDate.MatchString(end) {
			return "tick_history_index_invalid"
		}
		if end < botDataTaiexFrom {
			continue
		}
		files, ok := botDataTickFiles(snapshot)
		if !ok {
			return "tick_history_index_invalid"
		}
		if whole, listed := present[files[1].sha]; listed {
			if !whole {
				return "tick_history_files_missing"
			}
			continue
		}
		for _, file := range files {
			info, err := os.Lstat(filepath.Join(source, file.name))
			if err != nil || !info.Mode().IsRegular() {
				return "tick_history_source_missing"
			}
			needed += info.Size()
		}
		jobs = append(jobs, copyJob{snapshot, files})
	}
	if len(jobs) == 0 {
		return ""
	}
	var space syscall.Statfs_t
	if syscall.Statfs(target, &space) != nil || int64(space.Bavail)*int64(space.Bsize) < needed+botDataTickReserve {
		return "tick_history_disk_short"
	}
	// Development's entries go before Paper's own, in Development's order, so
	// a day Paper captured itself is still read from Paper's capture.
	added := []map[string]any{}
	for _, job := range jobs {
		for _, file := range job.files {
			if code := botDataCopyTickFile(filepath.Join(source, file.name), filepath.Join(target, file.name), file.sha); code != "" {
				return code
			}
		}
		added = append(added, job.snapshot)
	}
	destination.snapshots = append(added, destination.snapshots...)
	snapshots, err := json.Marshal(destination.snapshots)
	if err != nil {
		return "tick_history_write_failed"
	}
	destination.raw["snapshots"] = snapshots
	raw, err := json.MarshalIndent(destination.raw, "", "  ")
	if err != nil {
		return "tick_history_write_failed"
	}
	if !botDataPublish(indexPath, append(raw, '\n')) {
		return "tick_history_write_failed"
	}
	return ""
}

// botDataCopyTickFile puts one snapshot file in Paper's folder. A file of
// that name already there is kept when it is the same bytes and refused
// otherwise; a source that does not hash to its index entry is not copied.
func botDataCopyTickFile(origin, destination, sha string) string {
	if _, err := os.Lstat(destination); err == nil {
		if got, _, ok := botDataFileSha(destination); ok && got == sha {
			return ""
		}
		return "tick_history_conflict"
	}
	source, err := os.OpenFile(origin, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return "tick_history_source_missing"
	}
	defer source.Close()
	info, err := source.Stat()
	if err != nil || !info.Mode().IsRegular() {
		return "tick_history_source_missing"
	}
	staged, err := os.CreateTemp(filepath.Dir(destination), ".tick-history-*")
	if err != nil {
		return "tick_history_write_failed"
	}
	defer os.Remove(staged.Name())
	hash := sha256.New()
	// Never more than the size counted against the free space: a source that
	// shrinks or grows meanwhile is refused like one that changed.
	copied, copyErr := io.CopyN(io.MultiWriter(staged, hash), source, info.Size())
	if copyErr != nil && copyErr != io.EOF {
		staged.Close()
		return "tick_history_write_failed"
	}
	longer, _ := source.Read(make([]byte, 1))
	if copied != info.Size() || longer != 0 || hex.EncodeToString(hash.Sum(nil)) != sha {
		staged.Close()
		return "tick_history_source_changed"
	}
	if staged.Chmod(0o660) != nil || hostFchown(staged, 10001, 10001) != nil || staged.Sync() != nil || staged.Close() != nil {
		return "tick_history_write_failed"
	}
	// Link, not rename: a file that appeared meanwhile is never replaced.
	if os.Link(staged.Name(), destination) != nil {
		return "tick_history_write_failed"
	}
	return ""
}

// botDataPublish replaces the selector index whole, owned like the files.
func botDataPublish(path string, raw []byte) bool {
	staged, err := os.CreateTemp(filepath.Dir(path), ".tick-index-*")
	if err != nil {
		return false
	}
	defer os.Remove(staged.Name())
	if _, err := staged.Write(raw); err != nil {
		staged.Close()
		return false
	}
	if staged.Chmod(0o660) != nil || hostFchown(staged, 10001, 10001) != nil || staged.Sync() != nil || staged.Close() != nil {
		return false
	}
	return os.Rename(staged.Name(), path) == nil
}
