package papercontrol

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"regexp"
	"slices"
	"strings"
	"time"
)

// research-export and research-import move research material between the
// Development environment and the shared research host
// (workspace/decisions/2026-10-30-research-host.md). Both go through one
// presigned S3 URL that the agent creates for a fixed key of the project bucket:
// the host holds no AWS credential, and the URL is accepted only for that
// bucket, that prefix and that batch. Export sends the Development market data;
// import brings back backtest Run files and records them in the Development
// trial ledger. Neither reads or writes Paper, Live, Risk, Broker or a secret.

const (
	researchBucketDefault  = "ai-quant-lab-artifactbucket-rmywyeyqr838"
	researchBucketEndpoint = ".s3.ap-east-2.amazonaws.com"
	researchTransferLimit  = 4 << 30
	researchRunFileLimit   = 64 << 20
	researchRunCountLimit  = 10_000
	researchRunsTotalLimit = 2 << 30
	researchTransferWindow = 30 * time.Minute
	researchRunsDirectory  = containerRepository + "/workspace/backtests/runs"
)

var (
	researchBatch   = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,62}$`)
	researchRunName = regexp.MustCompile(`^bt-[0-9a-f]{20}\.json$`)
)

// researchHTTP never follows a redirect: the presigned URL is the only target.
var researchHTTP = &http.Client{CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}

type researchTransferRequest struct {
	SchemaVersion int    `json:"schema_version"`
	BatchID       string `json:"batch_id"`
	URL           string `json:"url"`
	SHA256        string `json:"sha256,omitempty"`
}

// researchObjectKey is the only object a batch may use in each direction.
func researchObjectKey(kind, batch string) string {
	return "/transfers/research/" + kind + "/" + batch + "/" + kind + ".tar.gz"
}

func researchBucketHost(cfg Config) string {
	bucket := cfg.Configuration["research_bucket"]
	if bucket == "" {
		bucket = researchBucketDefault
	}
	return bucket + researchBucketEndpoint
}

// parseResearchTransfer decodes a base64url JSON request and accepts only a
// presigned https URL for the batch's fixed key in the project bucket. Import
// names the archive's sha256, which the agent read from the research host.
func parseResearchTransfer(encoded, kind, host string) (researchTransferRequest, error) {
	invalid := fail("argument_invalid")
	if encoded == "" || len(encoded) > 16<<10 || !recoveryEncoded.MatchString(encoded) {
		return researchTransferRequest{}, invalid
	}
	content, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil {
		return researchTransferRequest{}, invalid
	}
	decoder := json.NewDecoder(strings.NewReader(string(content)))
	decoder.DisallowUnknownFields()
	var request researchTransferRequest
	if decoder.Decode(&request) != nil || decoder.More() || request.SchemaVersion != 1 || !researchBatch.MatchString(request.BatchID) {
		return researchTransferRequest{}, invalid
	}
	if (kind == "runs") != (request.SHA256 != "") || (request.SHA256 != "" && !recoverySHA.MatchString(request.SHA256)) {
		return researchTransferRequest{}, invalid
	}
	target, err := url.Parse(request.URL)
	if err != nil || target.Scheme != "https" || target.User != nil || target.Host != host || target.Fragment != "" ||
		target.EscapedPath() != researchObjectKey(kind, request.BatchID) || target.Query().Get("X-Amz-Signature") == "" {
		return researchTransferRequest{}, invalid
	}
	return request, nil
}

// ResearchExport archives the Development market data and uploads it.
func (c *Controller) ResearchExport(ctx context.Context, encoded string) (map[string]any, error) {
	request, err := parseResearchTransfer(encoded, "data", researchBucketHost(c.cfg))
	if err != nil {
		return nil, err
	}
	unlock, err := c.recovery.lock(ctx, "development-control.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	archive, err := researchScratch(c.cfg, request.BatchID)
	if err != nil {
		return nil, err
	}
	defer os.Remove(archive.Name())
	defer archive.Close()
	files, err := writeMarketArchive(filepath.Join(c.cfg.Root, "development", "workspace", "data", "market"), archive)
	if err != nil {
		return nil, err
	}
	digest, size, err := fileDigest(archive)
	if err != nil {
		return nil, fail("research_archive_failed")
	}
	if size > researchTransferLimit {
		return nil, fail("research_archive_too_large")
	}
	if err := researchUpload(ctx, researchHTTP, request.URL, archive, size); err != nil {
		return nil, err
	}
	return map[string]any{"status": "exported", "batch_id": request.BatchID, "files": files, "bytes": size, "sha256": digest,
		"transaction_authority": false, "live_effect": "none"}, nil
}

// ResearchImport downloads a research batch's Run files, checks the archive
// sha256, copies the new ones into the Development container and records
// every Run there in the append-only trial ledger. A Run already present with
// other bytes is reported, never overwritten.
func (c *Controller) ResearchImport(ctx context.Context, encoded string) (map[string]any, error) {
	request, err := parseResearchTransfer(encoded, "runs", researchBucketHost(c.cfg))
	if err != nil {
		return nil, err
	}
	unlock, err := c.recovery.lock(ctx, "development-control.lock")
	if err != nil {
		return nil, err
	}
	defer unlock()
	archive, err := researchScratch(c.cfg, request.BatchID)
	if err != nil {
		return nil, err
	}
	defer os.Remove(archive.Name())
	defer archive.Close()
	if err := researchDownload(ctx, researchHTTP, request.URL, archive); err != nil {
		return nil, err
	}
	if digest, _, err := fileDigest(archive); err != nil || digest != request.SHA256 {
		return nil, fail("research_archive_sha256_mismatch")
	}
	staging, err := os.MkdirTemp(filepath.Dir(archive.Name()), "runs-")
	if err != nil {
		return nil, fail("research_archive_failed")
	}
	defer os.RemoveAll(staging)
	runs, err := readRunsArchive(archive, staging)
	if err != nil {
		return nil, err
	}
	if _, err := c.startDevelopment(ctx); err != nil {
		return nil, err
	}
	defer func() {
		stopCtx, cancel := context.WithTimeout(context.WithoutCancel(ctx), 2*time.Minute)
		defer cancel()
		_, _ = hostRun(stopCtx, c.cfg, "paper_container_stop_failed", 60*time.Second, "docker", "stop", "-t", "20", developmentContainer)
	}()
	present, err := c.developmentRunDigests(ctx, slices.Sorted(mapKeys(runs)))
	if err != nil {
		return nil, err
	}
	added, conflicting := []string{}, []string{}
	for _, name := range slices.Sorted(mapKeys(runs)) {
		switch digest, ok := present[name]; {
		case !ok:
			added = append(added, name)
		case digest != runs[name]:
			conflicting = append(conflicting, name)
			if err := os.Remove(filepath.Join(staging, name)); err != nil {
				return nil, fail("research_archive_failed")
			}
		default:
			if err := os.Remove(filepath.Join(staging, name)); err != nil {
				return nil, fail("research_archive_failed")
			}
		}
	}
	if len(added) > 0 {
		if _, err := hostRun(ctx, c.cfg, "research_import_copy_failed", 5*time.Minute, "docker", "cp", staging+"/.", developmentContainer+":"+researchRunsDirectory); err != nil {
			return nil, err
		}
	}
	tool, _ := json.Marshal(map[string]any{"schema_version": 1, "tool": "backtest", "arguments": []string{"trial-history", "--import-existing"}})
	result, err := c.cfg.Runner.Run(ctx, Command{Name: "docker", Args: []string{"exec", developmentContainer, containerRepository + "/bin/entrypoint", "quant-cloud-tool", "--request", base64.RawURLEncoding.EncodeToString(tool)}, Timeout: developmentToolTimeout, ExtraFiles: []*os.File{}})
	if err != nil {
		return nil, fail("development_tool_failed")
	}
	status := "imported"
	if result.ExitCode != 0 || len(conflicting) > 0 {
		status = "failed"
	}
	return map[string]any{"status": status, "batch_id": request.BatchID, "added_runs": added, "conflicting_runs": conflicting,
		"ledger_exit_code": result.ExitCode, "ledger_stdout": boundedText(result.Stdout, 16<<10), "ledger_stderr": boundedText(result.Stderr, 4<<10),
		"transaction_authority": false, "live_effect": "none"}, nil
}

// developmentRunDigests returns the sha256 of each named Run already in the
// Development container; a name missing there is simply absent.
func (c *Controller) developmentRunDigests(ctx context.Context, names []string) (map[string]string, error) {
	if _, err := hostRun(ctx, c.cfg, "research_import_copy_failed", time.Minute, "docker", "exec", developmentContainer, "mkdir", "-p", researchRunsDirectory); err != nil {
		return nil, err
	}
	listing, err := hostRun(ctx, c.cfg, "research_import_copy_failed", time.Minute, "docker", "exec", developmentContainer, "ls", "-1", researchRunsDirectory)
	if err != nil {
		return nil, err
	}
	existing := []string{}
	for _, name := range strings.Split(string(listing), "\n") {
		if slices.Contains(names, name) {
			existing = append(existing, researchRunsDirectory+"/"+name)
		}
	}
	present := map[string]string{}
	if len(existing) == 0 {
		return present, nil
	}
	sums, err := hostRun(ctx, c.cfg, "research_import_copy_failed", 5*time.Minute, "docker", append([]string{"exec", developmentContainer, "sha256sum", "--"}, existing...)...)
	if err != nil {
		return nil, err
	}
	for _, line := range strings.Split(string(sums), "\n") {
		digest, path, ok := strings.Cut(line, "  ")
		if !ok || !recoverySHA.MatchString(digest) {
			return nil, fail("research_import_copy_failed")
		}
		present[filepath.Base(path)] = digest
	}
	return present, nil
}

// researchScratch opens a new archive file under Development's exports
// directory, which only Development uses and which holds nothing protected.
func researchScratch(cfg Config, batch string) (*os.File, error) {
	directory := filepath.Join(cfg.Root, "development", "exports", "research-transfer")
	if err := os.MkdirAll(directory, 0o700); err != nil {
		return nil, fail("research_archive_failed")
	}
	file, err := os.CreateTemp(directory, batch+"-*.tar.gz")
	if err != nil {
		return nil, fail("research_archive_failed")
	}
	return file, nil
}

// writeMarketArchive writes every regular file under root, named market/<path>,
// into a gzip tar. Symbolic links and other special files are left out.
func writeMarketArchive(root string, out io.Writer) (int, error) {
	if info, err := os.Lstat(root); err != nil || !info.IsDir() {
		return 0, fail("research_market_data_missing")
	}
	compressed := gzip.NewWriter(out)
	archive := tar.NewWriter(compressed)
	files := 0
	err := filepath.WalkDir(root, func(path string, entry fs.DirEntry, err error) error {
		if err != nil {
			return err
		}
		if !entry.Type().IsRegular() {
			return nil
		}
		info, err := entry.Info()
		if err != nil {
			return err
		}
		relative, err := filepath.Rel(root, path)
		if err != nil {
			return err
		}
		if err := archive.WriteHeader(&tar.Header{Typeflag: tar.TypeReg, Name: "market/" + filepath.ToSlash(relative), Size: info.Size(), Mode: 0o644, ModTime: info.ModTime()}); err != nil {
			return err
		}
		source, err := os.Open(path)
		if err != nil {
			return err
		}
		defer source.Close()
		if written, err := io.Copy(archive, source); err != nil || written != info.Size() {
			return fmt.Errorf("market file changed while archiving")
		}
		files++
		return nil
	})
	if err == nil {
		err = archive.Close()
	}
	if err == nil {
		err = compressed.Close()
	}
	if err != nil {
		return 0, fail("research_archive_failed")
	}
	return files, nil
}

// readRunsArchive extracts Run files into dest and returns each name's sha256.
// Only flat bt-<20 hex>.json regular files whose run_id matches the name are
// accepted, at most researchRunsTotalLimit bytes in all (dest shares the data
// disk with Paper); anything else in the archive refuses the whole batch.
func readRunsArchive(in io.ReadSeeker, dest string) (map[string]string, error) {
	invalid := fail("research_archive_invalid")
	if _, err := in.Seek(0, io.SeekStart); err != nil {
		return nil, fail("research_archive_failed")
	}
	compressed, err := gzip.NewReader(in)
	if err != nil {
		return nil, invalid
	}
	archive := tar.NewReader(compressed)
	runs := map[string]string{}
	var total int64
	for {
		header, err := archive.Next()
		if errors.Is(err, io.EOF) {
			break
		}
		if err != nil {
			return nil, invalid
		}
		name := strings.TrimPrefix(header.Name, "./")
		if header.Typeflag == tar.TypeDir && (name == "" || name == "runs/") {
			continue
		}
		name = strings.TrimPrefix(name, "runs/")
		total += header.Size
		if header.Typeflag != tar.TypeReg || !researchRunName.MatchString(name) || header.Size > researchRunFileLimit || total > researchRunsTotalLimit || runs[name] != "" || len(runs) >= researchRunCountLimit {
			return nil, invalid
		}
		content, err := io.ReadAll(io.LimitReader(archive, researchRunFileLimit+1))
		if err != nil || int64(len(content)) != header.Size {
			return nil, invalid
		}
		var run struct {
			RunID string `json:"run_id"`
		}
		if json.Unmarshal(content, &run) != nil || run.RunID+".json" != name {
			return nil, invalid
		}
		if err := os.WriteFile(filepath.Join(dest, name), content, 0o644); err != nil {
			return nil, fail("research_archive_failed")
		}
		sum := sha256.Sum256(content)
		runs[name] = hex.EncodeToString(sum[:])
	}
	if len(runs) == 0 {
		return nil, invalid
	}
	return runs, nil
}

func fileDigest(file *os.File) (string, int64, error) {
	if _, err := file.Seek(0, io.SeekStart); err != nil {
		return "", 0, err
	}
	hash := sha256.New()
	size, err := io.Copy(hash, file)
	if err != nil {
		return "", 0, err
	}
	return hex.EncodeToString(hash.Sum(nil)), size, nil
}

func researchUpload(ctx context.Context, client *http.Client, target string, file *os.File, size int64) error {
	if _, err := file.Seek(0, io.SeekStart); err != nil {
		return fail("research_upload_failed")
	}
	ctx, cancel := context.WithTimeout(ctx, researchTransferWindow)
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, http.MethodPut, target, io.NopCloser(file))
	if err != nil {
		return fail("research_upload_failed")
	}
	request.ContentLength = size
	response, err := client.Do(request)
	if err != nil {
		return fail("research_upload_failed")
	}
	defer response.Body.Close()
	_, _ = io.Copy(io.Discard, io.LimitReader(response.Body, 64<<10))
	if response.StatusCode != http.StatusOK {
		return &Failure{Code: "research_upload_failed", Details: map[string]any{"http_status": response.StatusCode}}
	}
	return nil
}

func researchDownload(ctx context.Context, client *http.Client, target string, file *os.File) error {
	ctx, cancel := context.WithTimeout(ctx, researchTransferWindow)
	defer cancel()
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, target, nil)
	if err != nil {
		return fail("research_download_failed")
	}
	response, err := client.Do(request)
	if err != nil {
		return fail("research_download_failed")
	}
	defer response.Body.Close()
	if response.StatusCode != http.StatusOK {
		return &Failure{Code: "research_download_failed", Details: map[string]any{"http_status": response.StatusCode}}
	}
	written, err := io.Copy(file, io.LimitReader(response.Body, researchTransferLimit+1))
	if err != nil || written > researchTransferLimit {
		return fail("research_download_failed")
	}
	return nil
}

func mapKeys[V any](values map[string]V) func(func(string) bool) {
	return func(yield func(string) bool) {
		for key := range values {
			if !yield(key) {
				return
			}
		}
	}
}
