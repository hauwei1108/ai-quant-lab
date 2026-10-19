package papercontrol

import (
	"bytes"
	"context"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"

	"github.com/hauwei1108/ai-quant-lab/internal/agentpaper"
)

type trialCleanupTarget struct {
	path string
	info os.FileInfo
}

func (c *Controller) trialExecutionCleanup(ctx context.Context, day, owner string) error {
	if !recoveryDate.MatchString(day) || owner == "" {
		return fail("trial_cleanup_owner_unknown")
	}
	// Normal and Trial consumers must both have stopped before shared legacy
	// execution files can be discarded. The SQLite archive remains untouched.
	units, err := c.recovery.units(ctx, []string{"aiql-agent-paper-session.service", "aiql-portfolio-paper-tick.service", "aiql-agent-paper-decision-premarket.service", "aiql-agent-paper-decision-intraday.service"})
	if err != nil {
		return err
	}
	for _, unit := range units {
		if unit["LoadState"] == "not-found" {
			continue
		}
		if unit["LoadState"] != "loaded" || unit["ActiveState"] != "inactive" && unit["ActiveState"] != "failed" || unit["Job"] != "" && unit["Job"] != "0" {
			return fail("trial_cleanup_consumer_active")
		}
	}
	workspace := filepath.Join(c.cfg.Root, "paper", "workspace")
	if _, err := os.Lstat(workspace); os.IsNotExist(err) {
		return nil
	}
	base, err := filepath.EvalSymlinks(workspace)
	if err != nil {
		return fail("trial_cleanup_path_invalid")
	}
	cycle := "agent-paper-" + strings.ReplaceAll(day, "-", "")
	targets := []trialCleanupTarget{}
	add := func(path string) error {
		info, err := os.Lstat(path)
		if os.IsNotExist(err) {
			return nil
		}
		if err != nil || info.Mode()&os.ModeSymlink != 0 {
			return fail("trial_cleanup_path_invalid")
		}
		rel, err := filepath.Rel(workspace, path)
		if err != nil || strings.HasPrefix(rel, "..") {
			return fail("trial_cleanup_path_invalid")
		}
		resolved, err := filepath.EvalSymlinks(path)
		if err != nil || resolved != filepath.Join(base, rel) {
			return fail("trial_cleanup_path_invalid")
		}
		targets = append(targets, trialCleanupTarget{path, info})
		return nil
	}
	readObject := func(path string) (map[string]any, error) {
		raw, err := readBounded(path, 128*1024)
		if err != nil {
			return nil, err
		}
		var value map[string]any
		if json.Unmarshal(raw, &value) != nil {
			return nil, fail("trial_cleanup_evidence_invalid")
		}
		return value, nil
	}
	owned := false
	broker := filepath.Join(workspace, "automation", "agent-paper-broker-context.json")
	if recoveryExists(broker) {
		value, err := readObject(broker)
		if err != nil || value["task_id"] != owner || value["mode"] != "simulation" {
			return fail("trial_cleanup_owner_mismatch")
		}
		owned = true
		if err = add(broker); err != nil {
			return err
		}
	}
	// These are the retained fixed-Trial identities, not Portfolio day/multi
	// identities which belong to the separate Portfolio ledger lifecycle.
	for _, suffix := range []string{"entry", "exit", "recovery-exit"} {
		id := cycle + "-" + suffix
		authorization := filepath.Join(workspace, "execution", "authorizations", id+".json")
		directory := filepath.Join(workspace, "broker", "executions", id)
		var auth map[string]any
		if recoveryExists(authorization) {
			auth, err = readObject(authorization)
			if err != nil || auth["task_id"] != owner || auth["mode"] != "simulation" || auth["source_tool"] != "risk" || auth["authorized"] != true || auth["overridable"] != false {
				return fail("trial_cleanup_owner_mismatch")
			}
			owned = true
			if err = add(authorization); err != nil {
				return err
			}
		}
		if recoveryExists(directory) {
			request, err := readObject(filepath.Join(directory, "request.json"))
			if err != nil || request["task_id"] != owner || request["mode"] != "simulation" || request["client_order_id"] != id || auth == nil {
				return fail("trial_cleanup_owner_mismatch")
			}
			raw, err := readBounded(authorization, 128*1024)
			if err != nil || request["authorization_sha256"] != recoveryHash(raw) {
				return fail("trial_cleanup_evidence_invalid")
			}
			owned = true
			if err = add(directory); err != nil {
				return err
			}
		}
	}
	market := filepath.Join(workspace, "automation", "agent-paper-market-context.json")
	if owned && recoveryExists(market) {
		value, err := readObject(market)
		data, _ := value["realtime_market_data"].(map[string]any)
		if err != nil || value["status"] != "active" || data["source"] != "sinopac_shioaji" || data["environment"] != "production_market_data" || data["read_only_login_approved"] != true || data["account_queries"] != false || data["trading"] != false || data["subscribe_trade"] != false {
			return fail("trial_cleanup_owner_mismatch")
		}
		if err = add(market); err != nil {
			return err
		}
	}
	if owned {
		for _, pattern := range []string{filepath.Join(workspace, "data", "market", "realtime", cycle+"-*"), filepath.Join(workspace, "risk", "snapshots", cycle+"-simulation-*.json")} {
			matches, err := filepath.Glob(pattern)
			if err != nil {
				return fail("trial_cleanup_path_invalid")
			}
			for _, path := range matches {
				if err = add(path); err != nil {
					return err
				}
			}
		}
	}
	// Validate the complete scope before removing any item.
	for _, target := range targets {
		current, err := os.Lstat(target.path)
		if err != nil || !os.SameFile(target.info, current) {
			return fail("trial_cleanup_identity_changed")
		}
	}
	for _, target := range targets {
		if err = os.RemoveAll(target.path); err != nil {
			return fail("trial_cleanup_failed")
		}
	}
	return nil
}

func trialSnapshotOwner(values []trialContextSnapshot) (string, error) {
	var raw []byte
	for _, value := range values {
		if value.info != nil {
			if raw != nil && !bytes.Equal(raw, value.raw) {
				return "", fail("trial_context_changed")
			}
			raw = value.raw
		}
	}
	var header agentpaper.TrialRuntimeContext
	if len(raw) == 0 || json.Unmarshal(raw, &header) != nil || header.TaskID == "" {
		return "", fail("trial_cleanup_owner_unknown")
	}
	return header.TaskID, nil
}
