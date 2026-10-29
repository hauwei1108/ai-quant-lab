package papercontrol

import (
	"context"
)

// ledgerProgram binds the risk-reducing program that owns the stored
// Portfolio ledger when the Host's daily Context is unreadable, so Safety can
// still flatten every held lot through the normal close path. found is false
// only when no ledger exists. It never creates order authority: the Runtime
// loads the program in the risk-reducing scope.
func (c *Controller) ledgerProgram(ctx context.Context) (string, string, bool, error) {
	result, err := c.runtime(ctx, "paper-portfolio", "ledger-program", nil, "--environment", "paper", "--repository-root", "/opt/aiql", "--db", "/var/lib/aiql/runtime.sqlite3")
	if err != nil {
		return "", "", false, err
	}
	value, err := recoveryJSON(lastObject(result.Stdout))
	if err != nil || value["transaction_authority"] != false || value["simulation"] != true || value["live_effect"] != "none" {
		return "", "", false, fail("ledger_program_invalid")
	}
	if value["status"] == "not_initialized" {
		return "", "", false, nil
	}
	const prefix = "/opt/aiql/workspace/automation/runtime-control/contexts/"
	release, path, sha := recoveryString(value, "release_id"), recoveryString(value, "program_path"), recoveryString(value, "program_sha256")
	if value["status"] != "observed" || value["risk_reducing_only"] != true || !recoveryID.MatchString(release) || release == "." || release == ".." || path != prefix+release+"-portfolio-program.json" || !recoverySHA.MatchString(sha) {
		return "", "", false, fail("ledger_program_invalid")
	}
	if digest, e := recoveryDigest(c.recovery.containerPath(path)); e != nil || digest != sha {
		return "", "", false, fail("ledger_program_invalid")
	}
	return path, sha, true, nil
}
