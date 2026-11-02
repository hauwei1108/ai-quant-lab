package papercontrol

import (
	"archive/tar"
	"compress/gzip"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"io"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

// The frozen market data roots a Paper Context may name, and how each is
// produced: the Runtime reads only these paths, the Host syncs them with the
// Market CLI inside the Paper container and archives them for the input
// fingerprint. Nothing here reads a secret or talks to a provider itself.

const (
	marketRootTMF         = "workspace/data/market/finmind/TaiwanFuturesDaily/TMF"
	marketRootTX          = "workspace/data/market/finmind/TaiwanFuturesDaily/TX"
	marketRootTXInstitute = "workspace/data/market/finmind/InstitutionalDerivatives/TX-INSTITUTIONAL"
	marketRootTWSE        = "workspace/data/market/twse/TwseSectorTotalReturn/TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN"
	marketRootGovernment  = "workspace/data/market/finmind/TaiwanStockGovernmentBankBuySellSupport/TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT"
	marketRootLending     = "workspace/data/market/finmind/TaiwanSecuritiesLendingFeeCrowding/TAIWAN-SECURITIES-LENDING-FEE-CROWDING"
	marketRootTXTick      = "workspace/data/market/finmind/FuturesKbars1mFromTick/TX"
	marketRootTAIEX       = "workspace/data/market/finmind/TaiwanStockPrice/TAIEX-PRICE-INDEX"
	marketCommandTimeout  = 10 * time.Minute
)

var marketRootAllowlist = []string{marketRootTMF, marketRootTX, marketRootTXInstitute, marketRootTWSE, marketRootGovernment, marketRootLending, marketRootTXTick, marketRootTAIEX}

// marketRoots is one Context's frozen data roots with the subset the Host
// could actually provide and the subset that failed.
type marketRoots struct {
	roots, available, failed []string
	isolated                 bool
}

// marketDiagnostics identifies the capture a market stage belongs to for the
// passive recorder: the phase, the Paper day and whether this is a replay.
type marketDiagnostics struct {
	phase, day, sourceMode string
}

func contextIsDaily(contextHost string) bool {
	raw, err := readBounded(contextHost, 1024*1024)
	if err != nil {
		return false
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		return false
	}
	schema, ok := recoveryInt(value["daily_context_schema_version"])
	return ok && schema == 1
}

// readMarketRoots resolves the frozen market roots of one Context: the daily
// Context asks the Runtime (which also reports which roots an existing input
// found available), the legacy Context carries them directly. Every root must
// be in the supported scope.
func (c *Controller) readMarketRoots(ctx context.Context, contextHost, inputHost string) (marketRoots, error) {
	raw, err := readBounded(contextHost, 1024*1024)
	if err != nil {
		return marketRoots{}, fail("paper_market_roots_context_invalid")
	}
	value, err := recoveryJSON(raw)
	if err != nil {
		return marketRoots{}, fail("paper_market_roots_context_invalid")
	}
	var roots marketRoots
	var listed []any
	answered := false
	if schema, ok := recoveryInt(value["daily_context_schema_version"]); ok && schema == 1 {
		contextContainer, err := c.containerPath(contextHost)
		if err != nil {
			return marketRoots{}, fail("paper_market_roots_context_invalid")
		}
		args := []string{runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "market-roots", "--repository-root", containerRepository, "--task-context", contextContainer}
		if inputHost != "" {
			inputContainer, err := c.containerPath(inputHost)
			if err != nil {
				return marketRoots{}, fail("paper_market_roots_input_invalid")
			}
			args = append(args, "--input-snapshot", inputContainer)
		}
		result, err := c.paperExec(ctx, time.Minute, nil, args...)
		if err != nil || result.ExitCode != 0 {
			return marketRoots{}, fail("paper_market_roots_unavailable")
		}
		var response recoveryObject
		if DecodeLastObject(result.Stdout, &response) != nil {
			return marketRoots{}, fail("paper_market_roots_invalid")
		}
		listed, _ = response["market_roots"].([]any)
		if inputHost != "" {
			available, ok := response["available_market_roots"].([]any)
			if !ok {
				return marketRoots{}, fail("paper_market_roots_invalid")
			}
			for _, item := range available {
				name, ok := item.(string)
				if !ok {
					return marketRoots{}, fail("paper_market_roots_invalid")
				}
				roots.available = append(roots.available, name)
			}
			answered = true
		}
	} else if schema, ok := recoveryInt(value["context_schema_version"]); ok && schema == 3 {
		listed = []any{marketRootTMF, marketRootTXInstitute}
	} else {
		return marketRoots{}, fail("paper_market_roots_context_invalid")
	}
	if len(listed) == 0 || len(listed) > 8 {
		return marketRoots{}, fail("paper_market_roots_invalid")
	}
	for _, item := range listed {
		name, ok := item.(string)
		if !ok || !recoveryHas(marketRootAllowlist, name) || recoveryHas(roots.roots, name) {
			return marketRoots{}, fail("paper_market_roots_invalid")
		}
		roots.roots = append(roots.roots, name)
	}
	if !answered {
		roots.available = append([]string{}, roots.roots...)
	}
	return roots, nil
}

// recordMarketStage hands one market stage result to the passive recorder;
// the recorder validates every field again and keeps no raw provider output.
func (c *Controller) recordMarketStage(ctx context.Context, diag marketDiagnostics, stage, product, start, end, status string, exit int, payload []byte) {
	day := diag.day
	if day == "" {
		day = c.now().Format(time.DateOnly)
	}
	mode := diag.sourceMode
	if mode == "" {
		mode = "current"
	}
	phase := diag.phase
	if phase == "" {
		phase = "premarket"
	}
	c.record(ctx, 5*time.Second, payload, phase, stage, product, day, start, end, status, strconv.Itoa(exit), mode)
}

// marketCommand runs one Market CLI command inside the Paper container and
// records its failure (or a backup-provider success) as a bounded stage.
func (c *Controller) marketCommand(ctx context.Context, diag marketDiagnostics, stage, product, start, end string, args ...string) ([]byte, error) {
	result, err := c.paperExec(ctx, marketCommandTimeout, nil, args...)
	exit := result.ExitCode
	if err != nil && exit == 0 {
		exit = 1
	}
	if err != nil || exit != 0 {
		c.recordMarketStage(ctx, diag, stage, product, start, end, "failed", exit, result.Stdout)
		return result.Stdout, fail("paper_market_command_failed")
	}
	if stage == "sync" {
		var value recoveryObject
		if DecodeLastObject(result.Stdout, &value) == nil {
			if data := recoveryMap(value["data"]); data["source"] == "resilient" {
				selected := recoveryObject{}
				for _, key := range []string{"selected_provider", "required_date", "used_verified_cache", "primary_error"} {
					if item, ok := data[key]; ok {
						selected[key] = item
					}
				}
				c.recordMarketStage(ctx, diag, stage, product, start, end, "succeeded", 0, recoveryCanonical(recoveryObject{"data": selected}))
			}
		}
	}
	return result.Stdout, nil
}

func marketCLI(args ...string) []string {
	return append([]string{runtimeEntrypoint, "python", containerRepository + "/tools/market/bin/market.py"}, args...)
}

func marketAuxiliary(root string) bool {
	return root == marketRootGovernment || root == marketRootLending || root == marketRootTXTick || root == marketRootTAIEX
}

// syncMarketRoots refreshes the frozen roots through the Market CLI, primary
// sources first. In strict mode the first failure stops the capture; in the
// candidate-isolated mode of the daily Context every root is attempted and the
// failures are reported for a bounded cash-only input. Auxiliary producers use
// TX's completed date, so they are skipped once TX itself failed to refresh.
func (c *Controller) syncMarketRoots(ctx context.Context, roots marketRoots, endDate, mode string, diag marketDiagnostics) (marketRoots, error) {
	if mode != "strict" && mode != "candidate-isolated" {
		return roots, fail("paper_market_sync_mode_invalid")
	}
	out := marketRoots{roots: append([]string{}, roots.roots...), isolated: mode == "candidate-isolated"}
	var primary, auxiliary []string
	for _, root := range roots.roots {
		if marketAuxiliary(root) {
			auxiliary = append(auxiliary, root)
		} else {
			primary = append(primary, root)
		}
	}
	txFailed := false
	for _, root := range append(primary, auxiliary...) {
		var err error
		if txFailed && marketAuxiliary(root) {
			err = fail("paper_market_tx_unavailable")
		} else {
			err = c.syncMarketRoot(ctx, root, endDate, diag)
		}
		if err == nil {
			out.available = append(out.available, root)
			continue
		}
		out.failed = append(out.failed, root)
		if root == marketRootTX {
			txFailed = true
		}
		// A command the runner lost may still be running in the Paper container;
		// even the candidate-isolated mode stops instead of capturing beside it.
		if !out.isolated || c.commandLost {
			return out, err
		}
	}
	return out, nil
}

func (c *Controller) syncMarketRoot(ctx context.Context, root, endDate string, diag marketDiagnostics) error {
	switch root {
	case marketRootTMF:
		_, err := c.marketCommand(ctx, diag, "sync", "TMF", "2024-07-29", endDate, marketCLI("data", "ensure", "--dataset", "futures-daily", "--product", "TMF", "--start", "2024-07-29", "--end", endDate)...)
		return err
	case marketRootTX:
		_, err := c.marketCommand(ctx, diag, "sync", "TX", "2021-01-04", endDate, marketCLI("data", "ensure", "--dataset", "futures-daily", "--product", "TX", "--start", "2021-01-04", "--end", endDate)...)
		return err
	case marketRootTXInstitute:
		_, err := c.marketCommand(ctx, diag, "sync", "TX-INSTITUTIONAL", "2024-07-29", endDate, marketCLI("data", "ensure", "--dataset", "institutional-derivatives", "--product", "TX-INSTITUTIONAL", "--start", "2024-07-29", "--end", endDate)...)
		return err
	case marketRootTWSE:
		_, err := c.marketCommand(ctx, diag, "sync", "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "2021-01-04", endDate, marketCLI("data", "sync", "--source", "twse", "--dataset", "sector-total-return", "--product", "TWSE-ELECTRONIC-FINANCIAL-TOTAL-RETURN", "--start", "2021-01-04", "--end", endDate)...)
		return err
	case marketRootGovernment:
		return c.syncGovernmentBank(ctx, endDate, diag)
	case marketRootLending:
		return c.syncSecuritiesLending(ctx, endDate, diag)
	case marketRootTXTick:
		// B1's 13:30 TX bar: the study's FinMind tick minute bars, one
		// completed TX date per sync; the history is seeded from Development.
		completed, err := c.completedTXDate(ctx, endDate, diag)
		if err != nil {
			return err
		}
		_, err = c.marketCommand(ctx, diag, "sync", "TX", completed, completed, marketCLI("data", "sync", "--source", "finmind", "--dataset", "futures-kbars-from-tick", "--product", "TX", "--start", completed, "--end", completed)...)
		return err
	case marketRootTAIEX:
		completed, err := c.completedTXDate(ctx, endDate, diag)
		if err != nil {
			return err
		}
		_, err = c.marketCommand(ctx, diag, "sync", "TAIEX-PRICE-INDEX", completed, completed, marketCLI("data", "sync", "--source", "finmind", "--dataset", "taiex-price-index", "--product", "TAIEX-PRICE-INDEX", "--start", completed, "--end", completed)...)
		return err
	}
	return fail("paper_market_root_invalid")
}

// syncGovernmentBank refreshes the government bank facts for the completed TX
// date only, never for a date TX itself has not finished.
func (c *Controller) syncGovernmentBank(ctx context.Context, endDate string, diag marketDiagnostics) error {
	completed, err := c.completedTXDate(ctx, endDate, diag)
	if err != nil {
		return err
	}
	_, err = c.marketCommand(ctx, diag, "sync", "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT", completed, completed, marketCLI("data", "sync", "--source", "finmind", "--dataset", "government-bank-buy-sell-support", "--product", "TAIWAN-GOVERNMENT-BANK-BUY-SELL-SUPPORT", "--start", completed, "--end", completed)...)
	return err
}

// completedTXDate is TX's last completed day session from the refreshed TX
// root, never later than endDate; auxiliary roots sync that date only.
func (c *Controller) completedTXDate(ctx context.Context, endDate string, diag marketDiagnostics) (string, error) {
	invalid := recoveryCanonical(recoveryObject{"error": recoveryObject{"code": "market_summary_date_invalid"}})
	raw, err := c.marketCommand(ctx, diag, "summary", "TX", endDate, endDate, marketCLI("summary", "--product", "TX", "--session", "day")...)
	if err != nil {
		c.recordMarketStage(ctx, diag, "summary", "TX", endDate, endDate, "failed", 1, invalid)
		return "", err
	}
	var summary recoveryObject
	completed := ""
	if DecodeLastObject(raw, &summary) == nil {
		completed = recoveryString(recoveryMap(summary["data"]), "date")
	}
	if !recoveryDate.MatchString(completed) || completed > endDate {
		c.recordMarketStage(ctx, diag, "summary", "TX", endDate, endDate, "failed", 1, invalid)
		return "", fail("paper_market_summary_date_invalid")
	}
	return completed, nil
}

// syncSecuritiesLending extends the securities lending store from its verified
// coverage in 31-day chunks and rebuilds the fee-crowding projection. Only a
// missing seed permits a bootstrap from 2021; schema or I/O errors stop.
func (c *Controller) syncSecuritiesLending(ctx context.Context, endDate string, diag marketDiagnostics) error {
	start := "2021-01-04"
	raw, err := c.marketCommand(ctx, diag, "status", "TAIWAN-SECURITIES-LENDING-ALL", start, endDate, marketCLI("data", "status", "--product", "TAIWAN-SECURITIES-LENDING-ALL")...)
	if err == nil {
		var status recoveryObject
		if DecodeLastObject(raw, &status) != nil {
			status = recoveryObject{}
		}
		data := recoveryMap(status["data"])
		completed, coverageStart := recoveryString(data, "continuous_end"), recoveryString(data, "continuous_start")
		if !recoveryDate.MatchString(completed) || !recoveryDate.MatchString(coverageStart) || completed > endDate {
			c.recordMarketStage(ctx, diag, "status", "TAIWAN-SECURITIES-LENDING-ALL", start, endDate, "failed", 1, recoveryCanonical(recoveryObject{"error": recoveryObject{"code": "market_status_coverage_invalid"}}))
			return fail("paper_market_status_coverage_invalid")
		}
		if coverageStart <= start && completed >= start {
			next, err := marketDateAdd(completed, 1)
			if err != nil {
				return err
			}
			start = next
		}
	} else {
		var status recoveryObject
		if DecodeLastObject(raw, &status) != nil || recoveryString(recoveryMap(status["error"]), "code") != "data_unavailable" {
			return err
		}
	}
	for start <= endDate {
		chunkEnd, err := marketDateAdd(start, 30)
		if err != nil {
			return err
		}
		if chunkEnd > endDate {
			chunkEnd = endDate
		}
		if _, err := c.marketCommand(ctx, diag, "sync", "TAIWAN-SECURITIES-LENDING-ALL", start, chunkEnd, marketCLI("data", "sync", "--source", "finmind", "--dataset", "securities-lending-all", "--product", "TAIWAN-SECURITIES-LENDING-ALL", "--start", start, "--end", chunkEnd)...); err != nil {
			return err
		}
		if start, err = marketDateAdd(chunkEnd, 1); err != nil {
			return err
		}
	}
	_, err = c.marketCommand(ctx, diag, "projection", "TAIWAN-SECURITIES-LENDING-FEE-CROWDING", "2021-01-04", endDate, marketCLI("data", "project", "--dataset", "securities-lending-fee-crowding", "--start", "2021-01-04", "--end", endDate)...)
	return err
}

func marketDateAdd(day string, days int) (string, error) {
	value, err := time.Parse(time.DateOnly, day)
	if err != nil {
		return "", fail("paper_market_date_invalid")
	}
	return value.AddDate(0, 0, days).Format(time.DateOnly), nil
}

// archiveMarketRoots writes the available roots below the Paper storage into
// one gzip tar and returns its SHA-256, the market fingerprint of the input.
// In isolated mode a root whose directory is missing becomes a failed root; a
// symlink anywhere in a root is refused rather than followed.
func archiveMarketRoots(bundle, paper string, roots marketRoots) (marketRoots, string, error) {
	out := marketRoots{roots: append([]string{}, roots.roots...), failed: append([]string{}, roots.failed...), isolated: roots.isolated}
	for _, root := range roots.available {
		info, err := os.Lstat(filepath.Join(paper, filepath.FromSlash(root)))
		present := err == nil && info.IsDir()
		if roots.isolated && !present {
			out.failed = append(out.failed, root)
			continue
		}
		out.available = append(out.available, root)
	}
	file, err := os.OpenFile(bundle, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o600)
	if err != nil {
		return out, "", fail("paper_market_archive_failed")
	}
	digest := sha256.New()
	compressed := gzip.NewWriter(io.MultiWriter(file, digest))
	archive := tar.NewWriter(compressed)
	write := func() error {
		for _, root := range out.available {
			base := filepath.Join(paper, filepath.FromSlash(root))
			err := filepath.WalkDir(base, func(path string, entry os.DirEntry, walkErr error) error {
				if walkErr != nil {
					return walkErr
				}
				info, err := os.Lstat(path)
				if err != nil {
					return err
				}
				relative, err := filepath.Rel(paper, path)
				if err != nil {
					return err
				}
				header := &tar.Header{Name: filepath.ToSlash(relative), ModTime: info.ModTime(), Mode: int64(info.Mode().Perm())}
				switch {
				case info.IsDir():
					header.Typeflag, header.Name = tar.TypeDir, header.Name+"/"
				case info.Mode().IsRegular():
					header.Typeflag, header.Size = tar.TypeReg, info.Size()
				default:
					return fail("paper_market_archive_failed")
				}
				if err := archive.WriteHeader(header); err != nil {
					return err
				}
				if !info.Mode().IsRegular() {
					return nil
				}
				source, err := openNoFollow(path)
				if err != nil {
					return err
				}
				defer source.Close()
				opened, err := source.Stat()
				if err != nil || !opened.Mode().IsRegular() || !os.SameFile(info, opened) {
					return fail("paper_market_archive_failed")
				}
				if _, err := io.CopyN(archive, source, info.Size()); err != nil {
					return err
				}
				return nil
			})
			if err != nil {
				return err
			}
		}
		if err := archive.Close(); err != nil {
			return err
		}
		return compressed.Close()
	}
	if err := write(); err != nil {
		_ = file.Close()
		_ = os.Remove(bundle)
		return out, "", fail("paper_market_archive_failed")
	}
	if err := file.Close(); err != nil {
		_ = os.Remove(bundle)
		return out, "", fail("paper_market_archive_failed")
	}
	return out, hex.EncodeToString(digest.Sum(nil)), nil
}

func marketRootList(roots []string) string { return strings.Join(roots, ",") }
