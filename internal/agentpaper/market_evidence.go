package agentpaper

import (
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// MarketEvidenceRoot freezes the same complete JSON/JSONL dataset consumed by
// the existing Market/Strategy readers without serializing an ever-growing
// per-file list into each decision input. No historical rows are discarded.
type MarketEvidenceRoot struct {
	Path      string `json:"path"`
	SHA256    string `json:"sha256"`
	FileCount int    `json:"file_count"`
}

func FingerprintMarketRoot(repositoryRoot, relativeRoot string) (MarketEvidenceRoot, error) {
	result := MarketEvidenceRoot{Path: relativeRoot}
	clean := filepath.ToSlash(filepath.Clean(relativeRoot))
	if clean != relativeRoot || !strings.HasPrefix(clean, "workspace/data/market/") || filepath.IsAbs(relativeRoot) {
		return result, fmt.Errorf("%w: market root path", ErrInvalidDecision)
	}
	dataset, err := openMarketRoot(repositoryRoot, relativeRoot)
	if err != nil {
		return result, fmt.Errorf("market evidence unavailable: %w", err)
	}
	defer dataset.Close()
	paths := []string{}
	err = fs.WalkDir(dataset.FS(), ".", func(path string, entry fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		if entry.Type()&os.ModeSymlink != 0 {
			return fmt.Errorf("market evidence symlink is not allowed")
		}
		if entry.IsDir() {
			return nil
		}
		extension := strings.ToLower(filepath.Ext(path))
		if extension == ".json" || extension == ".jsonl" {
			if !entry.Type().IsRegular() {
				return fmt.Errorf("market evidence must be a regular file")
			}
			paths = append(paths, path)
		}
		return nil
	})
	if err != nil {
		return result, fmt.Errorf("market evidence unavailable: %w", err)
	}
	if len(paths) == 0 {
		return result, fmt.Errorf("market evidence dataset is empty")
	}
	sort.Strings(paths)
	tree := sha256.New()
	_, _ = io.WriteString(tree, "aiql-market-tree-v1\n")
	for _, relative := range paths {
		before, err := dataset.Lstat(relative)
		if err != nil || !before.Mode().IsRegular() {
			return result, fmt.Errorf("market evidence file is unavailable or not regular")
		}
		file, err := dataset.Open(relative)
		if err != nil {
			return result, err
		}
		opened, err := file.Stat()
		if err != nil || !os.SameFile(before, opened) {
			file.Close()
			return result, fmt.Errorf("market evidence changed while opening")
		}
		content := sha256.New()
		_, readErr := io.Copy(content, file)
		closeErr := file.Close()
		if readErr != nil {
			return result, readErr
		}
		if closeErr != nil {
			return result, closeErr
		}
		encoded, err := json.Marshal([]string{relative, hex.EncodeToString(content.Sum(nil))})
		if err != nil {
			return result, err
		}
		_, _ = tree.Write(encoded)
		_, _ = io.WriteString(tree, "\n")
	}
	result.FileCount, result.SHA256 = len(paths), hex.EncodeToString(tree.Sum(nil))
	return result, nil
}

// Anchor each component before walking: checking only the dataset itself misses
// symlinks or junctions in its ancestors. Root also prevents escape if a path is
// replaced between the checks and the open.
func openMarketRoot(repositoryRoot, relativeRoot string) (*os.Root, error) {
	current, err := os.OpenRoot(repositoryRoot)
	if err != nil {
		return nil, err
	}
	for _, component := range strings.Split(relativeRoot, "/") {
		before, statErr := current.Lstat(component)
		if statErr != nil || !before.IsDir() || before.Mode()&os.ModeSymlink != 0 {
			current.Close()
			return nil, fmt.Errorf("market evidence directory is unavailable or linked")
		}
		next, openErr := current.OpenRoot(component)
		current.Close()
		if openErr != nil {
			return nil, openErr
		}
		opened, statErr := next.Stat(".")
		if statErr != nil || !os.SameFile(before, opened) {
			next.Close()
			return nil, fmt.Errorf("market evidence directory changed while opening")
		}
		current = next
	}
	return current, nil
}
