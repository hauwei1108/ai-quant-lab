package repositoryhygiene_test

import (
	"bytes"
	"os"
	"os/exec"
	"path"
	"path/filepath"
	"runtime"
	"sort"
	"strings"
	"testing"
)

var allowedPlaceholders = map[string]struct{}{
	"reports/.gitkeep":         {},
	"workspace/data/.gitkeep":  {},
	"workspace/logs/.gitkeep":  {},
	"workspace/state/.gitkeep": {},
}

var generatedRoots = []string{
	"reports/",
	"workspace/data/",
	"workspace/evidence/",
	"workspace/exports/",
	"workspace/logs/",
	"workspace/memory/",
	"workspace/notifications/",
	"workspace/qa/",
	"workspace/release-preflight/",
	"workspace/risk/",
	"workspace/runs/",
	"workspace/runtime/",
	"workspace/state/",
}

func TestTrackedFilesDoNotContainGeneratedOperationalArtifacts(t *testing.T) {
	root := repositoryRoot(t)
	if _, err := os.Stat(filepath.Join(root, ".git")); err != nil {
		t.Skip("不在 Git 工作樹中，略過 tracked-file hygiene check")
	}

	command := exec.Command("git", "-C", root, "ls-files", "--cached", "-z")
	output, err := command.Output()
	if err != nil {
		t.Fatalf("列出 Git tracked files：%v", err)
	}

	var violations []string
	for _, raw := range bytes.Split(output, []byte{0}) {
		if len(raw) == 0 {
			continue
		}
		name := filepath.ToSlash(string(raw))
		if reason := forbiddenReason(name); reason != "" {
			violations = append(violations, name+": "+reason)
		}
	}

	if len(violations) != 0 {
		sort.Strings(violations)
		t.Fatalf("Repository 含不得提交的執行產物：\n%s", strings.Join(violations, "\n"))
	}
}

func TestForbiddenReasonIsNarrowAndExplicit(t *testing.T) {
	tests := map[string]bool{
		"workspace/runtime/ai-quant-lab.sqlite3": true,
		"workspace/qa/evidence/run.json":         true,
		"workspace/exports/review.json":          true,
		"reports/paper-cycle.md":                 true,
		"tmp/debug.log":                          true,
		"tmp/export.tmp":                         true,
		"secrets/.env.local":                     true,
		"secrets/client.pem":                     true,
		"workspace/logs/.gitkeep":                false,
		"workspace/decisions/current.md":         false,
		"docs/research/current-edge.md":          false,
		"tools/ops/migrations/001_initial.sql":   false,
		"tests/testdata/runtime_event.json":      false,
		"archive/2026-08/decision.md":            true,
		"docs/archive/old-plan.md":               true,
		"workspace/archive/run.json":             true,
		"tmp/state.sqlite-journal":               true,
		"tmp/backup.sqlite3.bak":                 true,
		"tools/ops/cache.sqlite.tmp":             true,
		"tmp/run.log":                            true,
		"workspace/evidence/run.json":            true,
		"workspace/exports/review.csv":           true,
		"docs/Archive/old-plan.md":               true,
		"Archive/2026-08/decision.md":            true,
		"workspace/Evidence/run.json":            true,
		"workspace/EXPORTS/review.csv":           true,
		"Reports/paper-cycle.md":                 true,
		"docs/archived-notes.md":                 false,
		"internal/evidence/canonical_json.go":    false,
		"tools/ops/migrations/002_exports.sql":   false,
	}

	for name, forbidden := range tests {
		name, forbidden := name, forbidden
		t.Run(strings.ReplaceAll(name, "/", "_"), func(t *testing.T) {
			if got := forbiddenReason(name) != ""; got != forbidden {
				t.Fatalf("forbiddenReason(%q) = %v, want %v", name, got, forbidden)
			}
		})
	}
}

func repositoryRoot(t *testing.T) string {
	t.Helper()
	_, filename, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("無法定位 Repository root")
	}
	return filepath.Clean(filepath.Join(filepath.Dir(filename), "..", ".."))
}

func forbiddenReason(name string) string {
	name = path.Clean(strings.ReplaceAll(name, "\\", "/"))
	if _, allowed := allowedPlaceholders[name]; allowed {
		return ""
	}

	// Windows 與 macOS 的檔案系統不分大小寫，路徑規則以小寫比對。
	lowered := strings.ToLower(name)
	for _, root := range generatedRoots {
		if strings.HasPrefix(lowered, root) {
			return "執行產物必須留在 SQLite 或工作期間的暫存位置"
		}
	}

	base := strings.ToLower(path.Base(name))
	if base == ".env" || strings.HasPrefix(base, ".env.") {
		return "秘密設定檔不得提交"
	}

	for _, suffix := range []string{
		".crt", ".key", ".log", ".pem", ".pfx", ".pyc", ".sqlite",
		".sqlite-shm", ".sqlite-wal", ".sqlite3", ".sqlite3-shm", ".sqlite3-wal",
		".temp", ".tmp",
	} {
		if strings.HasSuffix(base, suffix) {
			return "明確禁止的秘密、cache、log、暫存檔或本機資料庫"
		}
	}

	if strings.Contains(base, ".sqlite") {
		return "本機資料庫與其 journal、備份不得提交"
	}

	for _, component := range strings.Split(lowered, "/") {
		switch component {
		case "__pycache__", ".pytest_cache", ".ruff_cache", "htmlcov":
			return "cache 或產生物不得提交"
		case "archive":
			return "歷史只保留在 Git，不得提交 archive/ 目錄"
		}
	}
	return ""
}
