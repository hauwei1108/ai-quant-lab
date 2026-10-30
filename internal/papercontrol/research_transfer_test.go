package papercontrol

import (
	"archive/tar"
	"bytes"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const researchTestHost = "ai-quant-lab-artifactbucket-rmywyeyqr838.s3.ap-east-2.amazonaws.com"

func researchRequest(t *testing.T, value map[string]any) string {
	t.Helper()
	encoded, err := json.Marshal(value)
	if err != nil {
		t.Fatal(err)
	}
	return base64.RawURLEncoding.EncodeToString(encoded)
}

func TestParseResearchTransferAcceptsOnlyTheBatchKeyOfTheProjectBucket(t *testing.T) {
	if host := researchBucketHost(Config{}); host != researchTestHost {
		t.Fatalf("host = %s", host)
	}
	data := "https://" + researchTestHost + "/transfers/research/data/b1/data.tar.gz?X-Amz-Signature=abc&X-Amz-Expires=600"
	runs := "https://" + researchTestHost + "/transfers/research/runs/b1/runs.tar.gz?X-Amz-Signature=abc"
	sum := hex.EncodeToString(make([]byte, 32))
	if request, err := parseResearchTransfer(researchRequest(t, map[string]any{"schema_version": 1, "batch_id": "b1", "url": data}), "data", researchTestHost); err != nil || request.URL != data {
		t.Fatalf("export = %+v, %v", request, err)
	}
	if request, err := parseResearchTransfer(researchRequest(t, map[string]any{"schema_version": 1, "batch_id": "b1", "url": runs, "sha256": sum}), "runs", researchTestHost); err != nil || request.SHA256 != sum {
		t.Fatalf("import = %+v, %v", request, err)
	}
	for name, value := range map[string]map[string]any{
		"other host":       {"schema_version": 1, "batch_id": "b1", "url": "https://example.com/transfers/research/data/b1/data.tar.gz?X-Amz-Signature=a"},
		"other bucket":     {"schema_version": 1, "batch_id": "b1", "url": "https://cql-research-artifacts-681311246911-ap-east-2.s3.ap-east-2.amazonaws.com/transfers/research/data/b1/data.tar.gz?X-Amz-Signature=a"},
		"http":             {"schema_version": 1, "batch_id": "b1", "url": "http://" + researchTestHost + "/transfers/research/data/b1/data.tar.gz?X-Amz-Signature=a"},
		"port":             {"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + ":8443/transfers/research/data/b1/data.tar.gz?X-Amz-Signature=a"},
		"user":             {"schema_version": 1, "batch_id": "b1", "url": "https://x@" + researchTestHost + "/transfers/research/data/b1/data.tar.gz?X-Amz-Signature=a"},
		"other batch":      {"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + "/transfers/research/data/b2/data.tar.gz?X-Amz-Signature=a"},
		"other prefix":     {"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + "/transfers/research/runs/b1/runs.tar.gz?X-Amz-Signature=a"},
		"escaped path":     {"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + "/transfers/research/data/b1/..%2Fdata.tar.gz?X-Amz-Signature=a"},
		"unsigned":         {"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + "/transfers/research/data/b1/data.tar.gz"},
		"bad batch":        {"schema_version": 1, "batch_id": "B1/..", "url": data},
		"export with hash": {"schema_version": 1, "batch_id": "b1", "url": data, "sha256": sum},
		"schema":           {"schema_version": 2, "batch_id": "b1", "url": data},
		"unknown field":    {"schema_version": 1, "batch_id": "b1", "url": data, "extra": true},
	} {
		if _, err := parseResearchTransfer(researchRequest(t, value), "data", researchTestHost); !isFailure(err, "argument_invalid") {
			t.Fatalf("%s accepted: %v", name, err)
		}
	}
	if _, err := parseResearchTransfer(researchRequest(t, map[string]any{"schema_version": 1, "batch_id": "b1", "url": runs}), "runs", researchTestHost); !isFailure(err, "argument_invalid") {
		t.Fatalf("import without sha256 accepted: %v", err)
	}
	if _, err := parseResearchTransfer("not base64!", "data", researchTestHost); !isFailure(err, "argument_invalid") {
		t.Fatalf("raw text accepted: %v", err)
	}
}

func TestWriteMarketArchiveKeepsRegularFilesOnly(t *testing.T) {
	root := t.TempDir()
	if err := os.MkdirAll(filepath.Join(root, "finmind", "TX"), 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(root, "finmind", "TX", "2026.json"), []byte(`{"rows":1}`), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink("/etc/hostname", filepath.Join(root, "finmind", "link")); err != nil {
		t.Fatal(err)
	}
	var out bytes.Buffer
	files, err := writeMarketArchive(root, &out)
	if err != nil || files != 1 {
		t.Fatalf("files = %d, %v", files, err)
	}
	compressed, err := gzip.NewReader(&out)
	if err != nil {
		t.Fatal(err)
	}
	archive := tar.NewReader(compressed)
	header, err := archive.Next()
	if err != nil || header.Name != "market/finmind/TX/2026.json" {
		t.Fatalf("header = %+v, %v", header, err)
	}
	if _, err := archive.Next(); err != io.EOF {
		t.Fatalf("more entries: %v", err)
	}
	if _, err := writeMarketArchive(filepath.Join(root, "missing"), &out); !isFailure(err, "research_market_data_missing") {
		t.Fatalf("missing root: %v", err)
	}
}

type tarEntry struct {
	name    string
	kind    byte
	content string
}

func runsArchive(t *testing.T, entries ...tarEntry) *os.File {
	t.Helper()
	file, err := os.CreateTemp(t.TempDir(), "runs-*.tar.gz")
	if err != nil {
		t.Fatal(err)
	}
	compressed := gzip.NewWriter(file)
	archive := tar.NewWriter(compressed)
	for _, entry := range entries {
		header := &tar.Header{Name: entry.name, Typeflag: entry.kind, Mode: 0o644, Size: int64(len(entry.content))}
		if entry.kind == tar.TypeSymlink {
			header.Linkname, header.Size = "/etc/passwd", 0
		}
		if err := archive.WriteHeader(header); err != nil {
			t.Fatal(err)
		}
		if entry.kind == tar.TypeReg {
			if _, err := archive.Write([]byte(entry.content)); err != nil {
				t.Fatal(err)
			}
		}
	}
	if archive.Close() != nil || compressed.Close() != nil {
		t.Fatal("close")
	}
	return file
}

func TestReadRunsArchiveAcceptsOnlyNamedRunFiles(t *testing.T) {
	run := `{"run_id":"bt-0123456789abcdef0123"}`
	file := runsArchive(t, tarEntry{"runs/", tar.TypeDir, ""}, tarEntry{"runs/bt-0123456789abcdef0123.json", tar.TypeReg, run})
	dest := t.TempDir()
	runs, err := readRunsArchive(file, dest)
	sum := sha256.Sum256([]byte(run))
	if err != nil || runs["bt-0123456789abcdef0123.json"] != hex.EncodeToString(sum[:]) || len(runs) != 1 {
		t.Fatalf("runs = %v, %v", runs, err)
	}
	if written, err := os.ReadFile(filepath.Join(dest, "bt-0123456789abcdef0123.json")); err != nil || string(written) != run {
		t.Fatalf("written = %q, %v", written, err)
	}
	for name, entries := range map[string][]tarEntry{
		"traversal":     {{"runs/../bt-0123456789abcdef0123.json", tar.TypeReg, run}},
		"nested":        {{"runs/x/bt-0123456789abcdef0123.json", tar.TypeReg, run}},
		"other file":    {{"runs/notes.txt", tar.TypeReg, "x"}},
		"symlink":       {{"runs/bt-0123456789abcdef0123.json", tar.TypeSymlink, ""}},
		"wrong run_id":  {{"runs/bt-0123456789abcdef0123.json", tar.TypeReg, `{"run_id":"bt-ffffffffffffffffffff"}`}},
		"not json":      {{"runs/bt-0123456789abcdef0123.json", tar.TypeReg, "{"}},
		"duplicate":     {{"runs/bt-0123456789abcdef0123.json", tar.TypeReg, run}, {"bt-0123456789abcdef0123.json", tar.TypeReg, run}},
		"empty archive": {},
	} {
		if _, err := readRunsArchive(runsArchive(t, entries...), t.TempDir()); !isFailure(err, "research_archive_invalid") {
			t.Fatalf("%s accepted: %v", name, err)
		}
	}
}

func TestResearchUploadAndDownloadUseOnePresignedRequest(t *testing.T) {
	var uploaded []byte
	server := httptest.NewServer(http.HandlerFunc(func(writer http.ResponseWriter, request *http.Request) {
		switch request.Method {
		case http.MethodPut:
			if request.ContentLength != 5 {
				writer.WriteHeader(http.StatusLengthRequired)
				return
			}
			uploaded, _ = io.ReadAll(request.Body)
		case http.MethodGet:
			if request.URL.Path == "/missing" {
				writer.WriteHeader(http.StatusForbidden)
				return
			}
			_, _ = writer.Write([]byte("runs!"))
		}
	}))
	defer server.Close()
	file, err := os.CreateTemp(t.TempDir(), "a")
	if err != nil {
		t.Fatal(err)
	}
	if _, err := file.WriteString("data!"); err != nil {
		t.Fatal(err)
	}
	if err := researchUpload(context.Background(), server.Client(), server.URL+"/up", file, 5); err != nil || string(uploaded) != "data!" {
		t.Fatalf("upload = %q, %v", uploaded, err)
	}
	download, err := os.CreateTemp(t.TempDir(), "b")
	if err != nil {
		t.Fatal(err)
	}
	if err := researchDownload(context.Background(), server.Client(), server.URL+"/down", download); err != nil {
		t.Fatal(err)
	}
	if digest, size, err := fileDigest(download); err != nil || size != 5 || digest != hex.EncodeToString(func() []byte { s := sha256.Sum256([]byte("runs!")); return s[:] }()) {
		t.Fatalf("download = %s %d %v", digest, size, err)
	}
	if err := researchDownload(context.Background(), server.Client(), server.URL+"/missing", download); !isFailure(err, "research_download_failed") {
		t.Fatalf("forbidden download: %v", err)
	}
}

// researchServer serves the bucket host from a local server: requests keep
// the real presigned URL and are routed here by the client's transport.
type researchRoute struct{ target *httptest.Server }

func (r researchRoute) RoundTrip(request *http.Request) (*http.Response, error) {
	routed := request.Clone(request.Context())
	routed.URL.Scheme, routed.URL.Host = "http", r.target.Listener.Addr().String()
	return http.DefaultTransport.RoundTrip(routed)
}

func useResearchServer(t *testing.T, handler http.HandlerFunc) {
	t.Helper()
	server := httptest.NewServer(handler)
	t.Cleanup(server.Close)
	previous := researchHTTP
	researchHTTP = &http.Client{Transport: researchRoute{server}, CheckRedirect: previous.CheckRedirect}
	t.Cleanup(func() { researchHTTP = previous })
}

type researchHost struct {
	c        *Controller
	locks    *recoveryTestLocks
	commands []string
	present  map[string]string // Runs already in the Development container: name -> sha256
	copied   []string
	stopped  bool
	ledger   int
}

func newResearchHost(t *testing.T) *researchHost {
	t.Helper()
	h := &researchHost{locks: &recoveryTestLocks{held: map[string]int{}}, present: map[string]string{}}
	root := t.TempDir()
	cfg := Config{Root: root, StateDir: filepath.Join(root, "host"), Locks: h.locks, Runner: recoveryTestRunner(h.run)}
	c, err := NewController(cfg)
	if err != nil {
		t.Fatal(err)
	}
	h.c = c
	return h
}

func (h *researchHost) developmentLocked() bool {
	for path, held := range h.locks.held {
		if filepath.Base(path) == "development-control.lock" && held > 0 {
			return true
		}
	}
	return false
}

func (h *researchHost) run(_ context.Context, cmd Command) (CommandResult, error) {
	line := cmd.Name + " " + strings.Join(cmd.Args, " ")
	h.commands = append(h.commands, line)
	if !h.developmentLocked() {
		return CommandResult{ExitCode: 99}, nil
	}
	args := cmd.Args
	switch {
	case args[0] == "start" || args[0] == "stop":
		h.stopped = args[0] == "stop"
	case args[0] == "exec" && args[2] == "mkdir":
	case args[0] == "exec" && args[2] == "ls":
		names := []string{}
		for name := range h.present {
			names = append(names, name)
		}
		return CommandResult{Stdout: []byte(strings.Join(names, "\n") + "\n")}, nil
	case args[0] == "exec" && args[2] == "sha256sum":
		lines := []string{}
		for _, path := range args[4:] {
			lines = append(lines, h.present[filepath.Base(path)]+"  "+path)
		}
		return CommandResult{Stdout: []byte(strings.Join(lines, "\n") + "\n")}, nil
	case args[0] == "cp":
		entries, _ := os.ReadDir(strings.TrimSuffix(args[1], "/."))
		for _, entry := range entries {
			h.copied = append(h.copied, entry.Name())
		}
	case args[0] == "exec" && strings.HasSuffix(args[2], "/bin/entrypoint"):
		h.ledger++
		return CommandResult{Stdout: []byte(`{"imported_runs":[]}`)}, nil
	default:
		return CommandResult{ExitCode: 1}, nil
	}
	return CommandResult{}, nil
}

func TestResearchImportAddsNewRunsReportsConflictsAndRecordsTheLedger(t *testing.T) {
	newRun, sameRun, otherRun := `{"run_id":"bt-00000000000000000001"}`, `{"run_id":"bt-00000000000000000002"}`, `{"run_id":"bt-00000000000000000003"}`
	archive := runsArchive(t, tarEntry{"runs/bt-00000000000000000001.json", tar.TypeReg, newRun},
		tarEntry{"runs/bt-00000000000000000002.json", tar.TypeReg, sameRun}, tarEntry{"runs/bt-00000000000000000003.json", tar.TypeReg, otherRun})
	body, err := os.ReadFile(archive.Name())
	if err != nil {
		t.Fatal(err)
	}
	useResearchServer(t, func(writer http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodGet || request.URL.Path != "/transfers/research/runs/b1/runs.tar.gz" {
			writer.WriteHeader(http.StatusForbidden)
			return
		}
		_, _ = writer.Write(body)
	})
	h := newResearchHost(t)
	digest := func(text string) string { s := sha256.Sum256([]byte(text)); return hex.EncodeToString(s[:]) }
	h.present["bt-00000000000000000002.json"] = digest(sameRun)
	h.present["bt-00000000000000000003.json"] = digest(`{"run_id":"bt-00000000000000000003","changed":true}`)
	sum := sha256.Sum256(body)
	request := researchRequest(t, map[string]any{"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + "/transfers/research/runs/b1/runs.tar.gz?X-Amz-Signature=a", "sha256": hex.EncodeToString(sum[:])})
	result, err := h.c.Execute(context.Background(), []string{"research-import", request})
	if err != nil {
		t.Fatal(err)
	}
	out := result.(map[string]any)
	if out["status"] != "failed" || fmt.Sprint(out["added_runs"]) != "[bt-00000000000000000001.json]" || fmt.Sprint(out["conflicting_runs"]) != "[bt-00000000000000000003.json]" {
		t.Fatalf("result = %v", out)
	}
	// Only the new Run reaches the container; the conflicting one is never copied over.
	if fmt.Sprint(h.copied) != "[bt-00000000000000000001.json]" || h.ledger != 1 || !h.stopped || h.developmentLocked() {
		t.Fatalf("copied=%v ledger=%d stopped=%t commands=%v", h.copied, h.ledger, h.stopped, h.commands)
	}
	for _, line := range h.commands {
		if strings.Contains(line, "aiql-operational") || strings.Contains(line, "systemctl") || strings.Contains(line, "secrets") {
			t.Fatalf("touched Paper: %s", line)
		}
	}
	// A wrong archive digest stops before any container command.
	h.commands = nil
	bad := researchRequest(t, map[string]any{"schema_version": 1, "batch_id": "b1", "url": "https://" + researchTestHost + "/transfers/research/runs/b1/runs.tar.gz?X-Amz-Signature=a", "sha256": strings.Repeat("0", 64)})
	if _, err := h.c.Execute(context.Background(), []string{"research-import", bad}); !isFailure(err, "research_archive_sha256_mismatch") || len(h.commands) != 0 {
		t.Fatalf("mismatch = %v, commands %v", err, h.commands)
	}
}

func TestResearchExportUploadsTheDevelopmentMarketDataOnly(t *testing.T) {
	var uploaded []byte
	useResearchServer(t, func(writer http.ResponseWriter, request *http.Request) {
		if request.Method != http.MethodPut || request.URL.Path != "/transfers/research/data/d1/data.tar.gz" {
			writer.WriteHeader(http.StatusForbidden)
			return
		}
		uploaded, _ = io.ReadAll(request.Body)
	})
	h := newResearchHost(t)
	market := filepath.Join(h.c.cfg.Root, "development", "workspace", "data", "market")
	if err := os.MkdirAll(market, 0o755); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(market, "a.json"), []byte("{}"), 0o644); err != nil {
		t.Fatal(err)
	}
	if err := os.MkdirAll(filepath.Join(h.c.cfg.Root, "paper", "workspace", "data", "market"), 0o755); err != nil {
		t.Fatal(err)
	}
	request := researchRequest(t, map[string]any{"schema_version": 1, "batch_id": "d1", "url": "https://" + researchTestHost + "/transfers/research/data/d1/data.tar.gz?X-Amz-Signature=a"})
	result, err := h.c.Execute(context.Background(), []string{"research-export", request})
	if err != nil {
		t.Fatal(err)
	}
	out := result.(map[string]any)
	sum := sha256.Sum256(uploaded)
	if out["status"] != "exported" || out["files"] != 1 || out["sha256"] != hex.EncodeToString(sum[:]) || len(h.commands) != 0 || h.developmentLocked() {
		t.Fatalf("result = %v commands = %v", out, h.commands)
	}
	if leftover, _ := os.ReadDir(filepath.Join(h.c.cfg.Root, "development", "exports", "research-transfer")); len(leftover) != 0 {
		t.Fatalf("scratch left behind: %v", leftover)
	}
	// A market root that is a symbolic link is refused.
	if err := os.RemoveAll(market); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(h.c.cfg.Root, "paper", "workspace", "data", "market"), market); err != nil {
		t.Fatal(err)
	}
	if _, err := h.c.Execute(context.Background(), []string{"research-export", request}); !isFailure(err, "research_market_data_missing") {
		t.Fatalf("symlinked market: %v", err)
	}
}

func TestResearchHTTPDoesNotFollowRedirects(t *testing.T) {
	if researchHTTP.CheckRedirect == nil || researchHTTP.CheckRedirect(nil, nil) != http.ErrUseLastResponse {
		t.Fatal("redirects followed")
	}
}
