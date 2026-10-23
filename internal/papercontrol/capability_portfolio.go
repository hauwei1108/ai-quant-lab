package papercontrol

import (
	"context"
	"encoding/base64"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"
)

var (
	nightReleaseID     = regexp.MustCompile(`^[A-Za-z0-9._:-]{1,128}$`)
	nightDelivery      = regexp.MustCompile(`^[0-9]{6}$`)
	nightContractCode  = regexp.MustCompile(`^TMF[A-Z0-9]+$`)
	portfolioContext   = regexp.MustCompile(`^workspace/context/[A-Za-z0-9._-]+[.]json$`)
	portfolioEnvelopes = []string{"context_path", "context_sha256", "control_schema_version", "portfolio_signal", "purpose"}
)

// portfolioRehearsal prepares, without submitting, the Portfolio open for one
// versioned signal against a Research Context the request names by path and
// SHA. The signal is published read-only for the Runtime user under a
// one-time name, the rehearsal uses a private SQLite that is removed with it,
// and the Runtime's own receipt must say no order and no authority were
// created. The caller holds the control lock and has proven the pause.
func (c *Controller) portfolioRehearsal(ctx context.Context, encoded string) (recoveryObject, error) {
	if len(encoded) < 1 || len(encoded) > 32768 || !recoveryEncoded.MatchString(encoded) {
		return nil, fail("portfolio_rehearsal_request_invalid")
	}
	raw, err := base64.RawURLEncoding.DecodeString(encoded)
	if err != nil {
		return nil, fail("portfolio_rehearsal_request_invalid")
	}
	request, err := recoveryJSON(raw)
	if err != nil || len(request) != len(portfolioEnvelopes) {
		return nil, fail("portfolio_rehearsal_request_invalid")
	}
	for _, key := range portfolioEnvelopes {
		if _, ok := request[key]; !ok {
			return nil, fail("portfolio_rehearsal_request_invalid")
		}
	}
	schema, ok := recoveryInt(request["control_schema_version"])
	contextPath, contextSHA := recoveryString(request, "context_path"), recoveryString(request, "context_sha256")
	signal, isObject := request["portfolio_signal"].(map[string]any)
	if !ok || schema != 1 || request["purpose"] != "portfolio_rehearsal" || !portfolioContext.MatchString(contextPath) || !recoverySHA.MatchString(contextSHA) || !isObject {
		return nil, fail("portfolio_rehearsal_request_invalid")
	}
	result, err := c.paperExec(ctx, 30*time.Second, nil, "sha256sum", containerRepository+"/"+contextPath)
	if err != nil || result.ExitCode != 0 {
		return nil, fail("portfolio_rehearsal_context_unavailable")
	}
	if fields := strings.Fields(string(result.Stdout)); len(fields) == 0 || fields[0] != contextSHA {
		return nil, fail("portfolio_rehearsal_context_sha_mismatch")
	}
	rehearsalID, err := capabilityNonce(16)
	if err != nil {
		return nil, err
	}
	paper := c.paperRoot()
	signalHost := filepath.Join(paper, "workspace", "automation", "portfolio-rehearsal-signal-"+rehearsalID+".json")
	rehearsals := filepath.Join(paper, "runtime", "rehearsals")
	databaseHost := filepath.Join(rehearsals, "portfolio-"+rehearsalID+".sqlite3")
	defer func() {
		for _, path := range []string{signalHost, databaseHost, databaseHost + "-wal", databaseHost + "-shm"} {
			_ = os.Remove(path)
		}
	}()
	if _, err := os.Lstat(signalHost); err == nil {
		return nil, fail("portfolio_rehearsal_signal_busy")
	}
	if err := writeOwned(signalHost, recoveryCanonical(recoveryObject(signal)), 0o440, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("portfolio_rehearsal_signal_unavailable")
	}
	if err := ownedDirectory(paper, rehearsals, 0o770, runtimeImageUID, runtimeImageUID); err != nil {
		return nil, fail("portfolio_rehearsal_storage_unavailable")
	}
	image, err := deploymentPointer(c.cfg, "paper")
	if err != nil || image == "" {
		return nil, fail("paper_image_unavailable")
	}
	running, err := hostRun(ctx, c.cfg, "paper_container_unknown", 10*time.Second, "docker", "inspect", "--format", "{{.Image}}", c.cfg.Paper)
	if err != nil || string(running) != image {
		return nil, fail("portfolio_rehearsal_paper_image_mismatch")
	}
	if _, err := c.assertRuntimeHealthy(ctx); err != nil {
		return nil, err
	}
	output, err := c.paperExec(ctx, 170*time.Second, nil, runtimeEntrypoint, "quant-cloud-runtime", "paper-portfolio", "rehearse-open", "--environment", "development", "--initialize-if-missing", "--repository-root", containerRepository, "--task-context", containerRepository+"/"+contextPath, "--db", containerState+"/rehearsals/"+filepath.Base(databaseHost), "--portfolio-signal", containerWorkspace+"/automation/"+filepath.Base(signalHost))
	if err != nil || output.ExitCode != 0 {
		return nil, fail("portfolio_rehearsal_runtime_failed")
	}
	var value recoveryObject
	if DecodeLastObject(output.Stdout, &value) != nil {
		return nil, fail("portfolio_rehearsal_result_invalid")
	}
	if value["status"] != "prepared_no_submit" || value["broker_order_created"] != false || value["transaction_authority"] != false || value["pending_order"] != false || value["day_lane_flat"] != true || value["multi_day_held"] != false || value["simulation"] != true || value["live_effect"] != "none" {
		return nil, fail("portfolio_rehearsal_result_invalid")
	}
	return value, nil
}
