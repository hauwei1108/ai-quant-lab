package papercontrol

import (
	"crypto/rand"
	"encoding/hex"
	"os"
	"os/user"
	"path/filepath"
	"strconv"
)

// The Owner places one file per secret in SECRETS_DIR (root-only, 0700). The
// Host Broker gateway and the Paper container read copies from the tmpfs
// /run/aiql-secrets, which a reboot empties, so the boot unit and the Owner
// refresh it from the files. Values never reach a log, a result or an error.
type runtimeSecret struct {
	name     string
	required bool
	// owner is the account that reads the tmpfs copy: the Host Broker service
	// user, or the Runtime image's user (uid 10001, no host account).
	owner string
}

var runtimeSecrets = []runtimeSecret{
	{name: "SHIOAJI_API_KEY", required: true, owner: "aiql-broker"},
	{name: "SHIOAJI_SECRET_KEY", required: true, owner: "aiql-broker"},
	{name: "FINMIND_TOKEN", required: false, owner: "runtime"},
}

const (
	secretsRuntimeDir  = "/run/aiql-secrets"
	secretsDefaultDir  = "/etc/aiql/secrets"
	secretMaximumBytes = 4096
	runtimeImageUID    = 10001
)

// Tests run without root and without the host accounts; these seams let them
// observe ownership instead of applying it.
var (
	secretsChown  = os.Chown
	secretsLookup = lookupHostAccount
)

func lookupHostAccount(name string) (uid, gid int, err error) {
	account, err := user.Lookup(name)
	if err != nil {
		return 0, 0, err
	}
	uid, err = strconv.Atoi(account.Uid)
	if err != nil {
		return 0, 0, err
	}
	gid, err = strconv.Atoi(account.Gid)
	if err != nil {
		return 0, 0, err
	}
	return uid, gid, nil
}

// RefreshSecrets copies every present secret file into the tmpfs with the
// owner and mode its reader expects (0400) and reports presence by name only.
// The two Shioaji keys are required: without them Status, Reconcile and a
// safety close cannot reach the Broker, so the refresh fails and Paper stays
// fail closed. The FinMind token is optional; a Paper container that bind
// mounts it stays down until the file exists. Nothing else is touched: no
// Gate, timer, image or lock.
func RefreshSecrets(cfg Config) (map[string]any, error) {
	source := cfg.Configuration["SECRETS_DIR"]
	if source == "" {
		source = secretsDefaultDir
	}
	runtimeDir := cfg.Configuration["secrets_runtime_dir"]
	if runtimeDir == "" {
		runtimeDir = secretsRuntimeDir
	}
	_, brokerGID, err := secretsLookup("aiql-broker")
	if err != nil {
		return nil, fail("secrets_broker_account_missing")
	}
	if err := os.MkdirAll(runtimeDir, 0o710); err != nil {
		return nil, fail("secrets_runtime_dir_unavailable")
	}
	if err := os.Chmod(runtimeDir, 0o710); err != nil {
		return nil, fail("secrets_runtime_dir_unavailable")
	}
	if err := secretsChown(runtimeDir, 0, brokerGID); err != nil {
		return nil, fail("secrets_runtime_dir_unavailable")
	}
	presence := map[string]any{}
	missingRequired := false
	for _, secret := range runtimeSecrets {
		raw, ok := readSecretFile(filepath.Join(source, secret.name))
		if !ok {
			presence[secret.name] = "missing"
			if secret.required {
				missingRequired = true
			}
			continue
		}
		uid, gid := runtimeImageUID, runtimeImageUID
		if secret.owner == "aiql-broker" {
			if uid, gid, err = secretsLookup("aiql-broker"); err != nil {
				return nil, fail("secrets_broker_account_missing")
			}
		}
		if err := writeSecretFile(runtimeDir, secret.name, raw, uid, gid); err != nil {
			return nil, fail("secrets_runtime_write_failed")
		}
		presence[secret.name] = "present"
	}
	result := map[string]any{"status": "refreshed", "secrets": presence, "secrets_dir": source, "runtime_dir": runtimeDir, "transaction_authority": false, "live_effect": "none"}
	if missingRequired {
		result["status"] = "shioaji_unavailable"
		return result, fail("secrets_unavailable")
	}
	if presence["FINMIND_TOKEN"] == "missing" {
		result["status"] = "refreshed_without_finmind"
	}
	return result, nil
}

// readSecretFile accepts a regular, non-empty file of bounded size; a symlink,
// an empty file or an oversized one counts as missing.
func readSecretFile(path string) ([]byte, bool) {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() <= 0 || info.Size() > secretMaximumBytes {
		return nil, false
	}
	raw, err := os.ReadFile(path)
	if err != nil || len(raw) == 0 || len(raw) > secretMaximumBytes {
		return nil, false
	}
	for _, b := range raw {
		if b != '\n' && b != '\r' && b != ' ' && b != '\t' {
			return raw, true
		}
	}
	return nil, false
}

// writeSecretFile publishes the copy atomically: a 0400 temporary file in the
// same tmpfs, owned by the reader, renamed over the destination.
func writeSecretFile(dir, name string, raw []byte, uid, gid int) error {
	var nonce [8]byte
	if _, err := rand.Read(nonce[:]); err != nil {
		return err
	}
	temporary := filepath.Join(dir, ".secret-"+hex.EncodeToString(nonce[:]))
	file, err := os.OpenFile(temporary, os.O_WRONLY|os.O_CREATE|os.O_EXCL, 0o400)
	if err != nil {
		return err
	}
	_, writeErr := file.Write(raw)
	syncErr := file.Sync()
	closeErr := file.Close()
	if writeErr != nil || syncErr != nil || closeErr != nil {
		_ = os.Remove(temporary)
		if writeErr != nil {
			return writeErr
		}
		if syncErr != nil {
			return syncErr
		}
		return closeErr
	}
	if err := secretsChown(temporary, uid, gid); err != nil {
		_ = os.Remove(temporary)
		return err
	}
	if err := os.Rename(temporary, filepath.Join(dir, name)); err != nil {
		_ = os.Remove(temporary)
		return err
	}
	return nil
}
