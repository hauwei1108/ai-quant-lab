package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/hex"
	"os"
	"path/filepath"
	"strconv"
	"time"
)

// captureInputs produces one phase's Agent Paper input snapshot in the fixed
// inbox: it refreshes the frozen market roots (premarket only), archives them
// for the fingerprint, has the Runtime capture and validate the snapshot and
// publishes it read-only for the Runtime user. The daily Context permits a
// bounded cash-only input when market data is unavailable; the legacy and
// Trial Contexts fail closed instead. Nothing here holds a trading lock.
func (c *Controller) captureInputs(ctx context.Context, phase, contextPath, inboxRoot string) (recoveryObject, error) {
	if phase != "premarket" && phase != "intraday" {
		return nil, fail("paper_input_phase_invalid")
	}
	paper := c.paperRoot()
	var contextHost string
	switch contextPath {
	case decisionContextPath:
		contextHost = filepath.Join(paper, "runtime", deploymentContexts[0])
	case trialContextContainer:
		contextHost = filepath.Join(paper, "runtime", deploymentContexts[1])
	default:
		return nil, fail("paper_input_context_invalid")
	}
	inboxName := filepath.Base(inboxRoot)
	if (inboxName != "agent-paper-inbox" && inboxName != trialInboxName) || filepath.Clean(inboxRoot) != filepath.Join(paper, "workspace", "automation", inboxName) {
		return nil, fail("paper_input_inbox_invalid")
	}
	roots, err := c.readMarketRoots(ctx, contextHost, "", "")
	if err != nil {
		return nil, err
	}
	daily := contextPath == decisionContextPath && contextIsDaily(contextHost)
	now := c.now()
	tradingDate := now.Format(time.DateOnly)
	previous := now.AddDate(0, 0, -1).Format(time.DateOnly)
	diag := marketDiagnostics{phase: phase, day: tradingDate, sourceMode: "current"}
	containerInbox := containerWorkspace + "/automation/" + inboxName + "/" + tradingDate
	target := filepath.Join(inboxRoot, tradingDate, phase+".input.json")
	if err := ownedDirectory(paper, filepath.Dir(target), 0o770, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("paper_input_inbox_unavailable")
	}
	validate := func(suffix string) error {
		_, err := c.marketCommand(ctx, diag, "validation", "market-bundle", previous, previous, runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "validate-input", "--repository-root", containerRepository, "--input-snapshot", containerInbox+"/"+phase+".input.json"+suffix, "--task-context", contextPath)
		if err != nil {
			return fail("paper_input_validation_failed")
		}
		return nil
	}
	if info, err := os.Lstat(target); err == nil && info.Mode().IsRegular() && info.Size() > 0 {
		if err := validate(""); err != nil {
			return nil, err
		}
		return recoveryObject{"status": "agent_paper_input_ready", "phase": phase, "trading_date": tradingDate, "existing": true, "simulation": true, "live_effect": "none"}, nil
	}
	exportRoot := filepath.Join(paper, "exports", "agent-paper-inputs")
	if err := ownedDirectory(paper, exportRoot, 0o770, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("paper_input_exports_unavailable")
	}
	cashReason := ""
	premarketDecision := ""
	if phase == "premarket" {
		mode := "strict"
		if daily {
			mode = "candidate-isolated"
		}
		synced, err := c.syncMarketRoots(ctx, roots, previous, mode, diag)
		if c.commandLost {
			// A command the runner lost may still be writing a root, whatever
			// the sync concluded: nothing is captured or published beside it.
			return nil, fail("paper_input_market_sync_failed")
		}
		if err != nil {
			// A provider failure gives the daily Context a cash-only input.
			if !daily {
				return nil, fail("paper_input_market_sync_failed")
			}
			cashReason = "market_data_unavailable"
		}
		roots = synced
	} else {
		premarketDecision = containerInbox + "/premarket.json"
		if daily {
			if roots, err = c.readMarketRoots(ctx, contextHost, "", premarketDecision); err != nil {
				return nil, err
			}
		}
	}
	bundle := filepath.Join(exportRoot, "market-data-"+phase+"-"+strconv.Itoa(os.Getpid())+".tar.gz")
	snapshot := target + ".pending"
	_ = os.Remove(bundle)
	defer os.Remove(bundle)
	defer os.Remove(snapshot)
	archived, bundleSHA, err := archiveMarketRoots(bundle, paper, roots)
	roots = archived
	if err != nil {
		c.recordMarketStage(ctx, diag, "archive", "market-bundle", previous, previous, "failed", 1, nil)
		if !daily {
			return nil, fail("paper_input_archive_failed")
		}
		cashReason = "market_data_unavailable"
		empty := sha256.Sum256(nil)
		bundleSHA = hex.EncodeToString(empty[:])
	}
	args := []string{runtimeEntrypoint, "quant-cloud-runtime", "paper-day", "capture-input", "--environment", "paper", "--db", containerState + "/runtime.sqlite3", "--repository-root", containerRepository, "--task-context", contextPath, "--phase", phase, "--market-bundle-sha256", bundleSHA, "--output", containerInbox + "/" + phase + ".input.json.pending"}
	if cashReason != "" {
		args = append(args, "--cash-only-reason", cashReason)
	}
	if daily && phase == "premarket" && len(roots.failed) > 0 {
		args = append(args, "--failed-market-roots", marketRootList(roots.failed))
	}
	if phase == "intraday" {
		args = append(args, "--preserve-broker-context", "--decision", premarketDecision)
	}
	result, err := c.paperExec(ctx, marketCommandTimeout, nil, args...)
	if err != nil || result.ExitCode != 0 {
		exit := result.ExitCode
		if exit == 0 {
			exit = 1
		}
		c.recordMarketStage(ctx, diag, "capture", "market-bundle", previous, previous, "failed", exit, nil)
		return nil, fail("paper_input_capture_failed")
	}
	summary := recoveryObject{}
	if raw, err := readBounded(snapshot, 4*1024*1024); err == nil {
		if value, err := recoveryJSON(raw); err == nil {
			files := int64(0)
			marketRootsValue, _ := value["market_roots"].([]any)
			for _, item := range marketRootsValue {
				if count, ok := recoveryInt(recoveryMap(item)["file_count"]); ok {
					files += count
				}
			}
			summary = recoveryObject{"cash_only_reason": value["cash_only_reason"], "market_root_count": len(marketRootsValue), "market_file_count": files}
			if cashReason == "" && value["cash_only_reason"] == "market_data_unavailable" {
				summary["error"] = recoveryObject{"code": "market_evidence_unusable"}
				c.recordMarketStage(ctx, diag, "validation", "market-bundle", previous, previous, "failed", 1, recoveryCanonical(summary))
				summary = nil
			}
		}
	}
	if summary != nil {
		c.recordMarketStage(ctx, diag, "capture", "market-bundle", previous, previous, "succeeded", 0, recoveryCanonical(summary))
	}
	if err := publishOwned(snapshot, 0o440, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("paper_input_publish_failed")
	}
	if err := validate(".pending"); err != nil {
		return nil, err
	}
	if err := os.Rename(snapshot, target); err != nil {
		return nil, fail("paper_input_publish_failed")
	}
	published, err := readBounded(target, 4*1024*1024)
	if err != nil {
		return nil, fail("paper_input_publish_failed")
	}
	return recoveryObject{"status": "agent_paper_input_ready", "phase": phase, "trading_date": tradingDate, "input_sha256": recoveryHash(published), "cash_only_reason": cashReason, "failed_market_roots": len(roots.failed), "simulation": true, "live_effect": "none"}, nil
}
