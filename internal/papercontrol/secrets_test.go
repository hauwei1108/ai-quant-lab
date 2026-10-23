package papercontrol

import (
	"errors"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

type chownRecord struct {
	path     string
	uid, gid int
}

func secretsFixture(t *testing.T) (Config, string, string, *[]chownRecord) {
	t.Helper()
	root := t.TempDir()
	source := filepath.Join(root, "etc", "aiql", "secrets")
	runtime := filepath.Join(root, "run", "aiql-secrets")
	if err := os.MkdirAll(source, 0o700); err != nil {
		t.Fatal(err)
	}
	records := &[]chownRecord{}
	previousChown, previousLookup := secretsChown, secretsLookup
	secretsChown = func(path string, uid, gid int) error {
		*records = append(*records, chownRecord{path: path, uid: uid, gid: gid})
		return nil
	}
	secretsLookup = func(name string) (int, int, error) {
		if name != "aiql-broker" {
			return 0, 0, errors.New("unknown account")
		}
		return 10002, 10002, nil
	}
	t.Cleanup(func() { secretsChown, secretsLookup = previousChown, previousLookup })
	cfg := Config{Configuration: map[string]string{"SECRETS_DIR": source, "secrets_runtime_dir": runtime}}
	return cfg, source, runtime, records
}

func writeSecretFixture(t *testing.T, directory, name, value string) {
	t.Helper()
	if err := os.WriteFile(filepath.Join(directory, name), []byte(value), 0o400); err != nil {
		t.Fatal(err)
	}
}

func TestRefreshSecretsCopiesEveryPresentFileWithItsReaderAsOwner(t *testing.T) {
	cfg, source, runtime, records := secretsFixture(t)
	writeSecretFixture(t, source, "SHIOAJI_API_KEY", "PRIVATE_API_KEY\n")
	writeSecretFixture(t, source, "SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY\n")
	writeSecretFixture(t, source, "FINMIND_TOKEN", "PRIVATE_TOKEN")
	result, err := RefreshSecrets(cfg)
	if err != nil {
		t.Fatal(err)
	}
	if result["status"] != "refreshed" || result["transaction_authority"] != false || result["live_effect"] != "none" {
		t.Fatalf("result=%v", result)
	}
	for name, want := range map[string]string{"SHIOAJI_API_KEY": "PRIVATE_API_KEY\n", "SHIOAJI_SECRET_KEY": "PRIVATE_SECRET_KEY\n", "FINMIND_TOKEN": "PRIVATE_TOKEN"} {
		raw, err := os.ReadFile(filepath.Join(runtime, name))
		if err != nil || string(raw) != want {
			t.Fatalf("%s: %q %v", name, raw, err)
		}
		info, _ := os.Stat(filepath.Join(runtime, name))
		if info.Mode().Perm() != 0o400 {
			t.Fatalf("%s mode %v", name, info.Mode())
		}
	}
	owners := map[string]chownRecord{}
	for _, record := range *records {
		owners[record.path] = record
	}
	if dir := owners[runtime]; dir.uid != 0 || dir.gid != 10002 {
		t.Fatalf("runtime dir owner %+v", dir)
	}
	// The copies are chowned before the rename, under their temporary name.
	brokerOwned, runtimeOwned := 0, 0
	for _, record := range *records {
		if !strings.Contains(filepath.Base(record.path), ".secret-") {
			continue
		}
		switch {
		case record.uid == 10002 && record.gid == 10002:
			brokerOwned++
		case record.uid == 10001 && record.gid == 10001:
			runtimeOwned++
		default:
			t.Fatalf("unexpected owner %+v", record)
		}
	}
	if brokerOwned != 2 || runtimeOwned != 1 {
		t.Fatalf("broker-owned=%d runtime-owned=%d records=%+v", brokerOwned, runtimeOwned, *records)
	}
	if info, err := os.Stat(runtime); err != nil || info.Mode().Perm() != 0o710 {
		t.Fatalf("runtime dir mode: %v %v", info, err)
	}
	raw, _ := os.ReadDir(runtime)
	if len(raw) != 3 {
		t.Fatalf("temporary files left behind: %v", raw)
	}
}

func TestRefreshSecretsFailsClosedWithoutTheShioajiKeysAndNeverEchoesAValue(t *testing.T) {
	cfg, source, runtime, _ := secretsFixture(t)
	writeSecretFixture(t, source, "SHIOAJI_API_KEY", "PRIVATE_API_KEY\n")
	writeSecretFixture(t, source, "FINMIND_TOKEN", "PRIVATE_TOKEN")
	result, err := RefreshSecrets(cfg)
	if err == nil || PublicError(err, result).Code != "secrets_unavailable" {
		t.Fatalf("expected secrets_unavailable, got %v %v", result, err)
	}
	secrets := result["secrets"].(map[string]any)
	if result["status"] != "shioaji_unavailable" || secrets["SHIOAJI_API_KEY"] != "present" || secrets["SHIOAJI_SECRET_KEY"] != "missing" || secrets["FINMIND_TOKEN"] != "present" {
		t.Fatalf("result=%v", result)
	}
	// The files that exist are still published so Status and Reconcile can use them.
	if _, err := os.Stat(filepath.Join(runtime, "SHIOAJI_API_KEY")); err != nil {
		t.Fatal(err)
	}
	if _, err := os.Stat(filepath.Join(runtime, "SHIOAJI_SECRET_KEY")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("missing secret must not be invented: %v", err)
	}
	for _, text := range []string{strings.Join(stringsOf(result), " "), err.Error()} {
		if strings.Contains(text, "PRIVATE") {
			t.Fatalf("a secret value leaked: %s", text)
		}
	}
}

func TestRefreshSecretsTreatsSymlinksEmptyAndOversizedFilesAsInvalidAndKeepsTheOldCopy(t *testing.T) {
	cfg, source, runtime, _ := secretsFixture(t)
	if err := os.MkdirAll(runtime, 0o710); err != nil {
		t.Fatal(err)
	}
	writeSecretFixture(t, runtime, "SHIOAJI_API_KEY", "OLD_API_KEY\n")
	writeSecretFixture(t, source, "SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY\n")
	writeSecretFixture(t, source, "real-token", "PRIVATE_TOKEN")
	if err := os.Symlink(filepath.Join(source, "real-token"), filepath.Join(source, "FINMIND_TOKEN")); err != nil {
		t.Skip(err)
	}
	writeSecretFixture(t, source, "SHIOAJI_API_KEY", " \n")
	result, err := RefreshSecrets(cfg)
	if err == nil {
		t.Fatalf("whitespace-only required secret accepted: %v", result)
	}
	secrets := result["secrets"].(map[string]any)
	if secrets["SHIOAJI_API_KEY"] != "invalid" || secrets["FINMIND_TOKEN"] != "invalid" || secrets["SHIOAJI_SECRET_KEY"] != "present" || len(result["removed"].([]string)) != 0 {
		t.Fatalf("result=%v", result)
	}
	// A file that exists but is not acceptable never withdraws the copy that
	// Status, Reconcile and a safety close are using right now.
	if raw, _ := os.ReadFile(filepath.Join(runtime, "SHIOAJI_API_KEY")); string(raw) != "OLD_API_KEY\n" {
		t.Fatalf("previous copy withdrawn for an invalid file: %q", raw)
	}
	if err := os.WriteFile(filepath.Join(source, "SHIOAJI_API_KEY"), []byte(strings.Repeat("x", secretMaximumBytes+1)), 0o400); err != nil {
		t.Fatal(err)
	}
	if _, err := RefreshSecrets(cfg); err == nil {
		t.Fatal("oversized secret accepted")
	}
	if raw, _ := os.ReadFile(filepath.Join(runtime, "SHIOAJI_API_KEY")); string(raw) != "OLD_API_KEY\n" {
		t.Fatalf("oversized file replaced or withdrew the copy: %q", raw)
	}
	if _, err := os.Stat(filepath.Join(runtime, "FINMIND_TOKEN")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("rejected secret published: %v", err)
	}
}

func TestRefreshSecretsIsRefusedWithoutTheBrokerAccount(t *testing.T) {
	cfg, source, _, _ := secretsFixture(t)
	writeSecretFixture(t, source, "SHIOAJI_API_KEY", "PRIVATE_API_KEY\n")
	writeSecretFixture(t, source, "SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY\n")
	secretsLookup = func(string) (int, int, error) { return 0, 0, errors.New("no such user") }
	if _, err := RefreshSecrets(cfg); err == nil || PublicError(err, nil).Code != "secrets_broker_account_missing" {
		t.Fatalf("expected secrets_broker_account_missing, got %v", err)
	}
}

func TestRefreshSecretsWithdrawsACopyWhoseSourceIsGone(t *testing.T) {
	cfg, source, runtime, _ := secretsFixture(t)
	if err := os.MkdirAll(runtime, 0o710); err != nil {
		t.Fatal(err)
	}
	for _, name := range []string{"SHIOAJI_API_KEY", "SHIOAJI_SECRET_KEY", "FINMIND_TOKEN"} {
		writeSecretFixture(t, runtime, name, "STALE_"+name)
	}
	writeSecretFixture(t, source, "SHIOAJI_API_KEY", "PRIVATE_API_KEY\n")
	writeSecretFixture(t, source, "SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY\n")
	result, err := RefreshSecrets(cfg)
	if err != nil || result["status"] != "refreshed_without_finmind" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	// The optional FinMind copy stays: a running Paper container bind mounts it
	// and would not start again without its mount source.
	if removed, ok := result["removed"].([]string); !ok || len(removed) != 0 {
		t.Fatalf("removed=%v", result["removed"])
	}
	if raw, err := os.ReadFile(filepath.Join(runtime, "FINMIND_TOKEN")); err != nil || string(raw) != "STALE_FINMIND_TOKEN" {
		t.Fatalf("FinMind copy withdrawn: %q %v", raw, err)
	}
	if raw, _ := os.ReadFile(filepath.Join(runtime, "SHIOAJI_API_KEY")); string(raw) != "PRIVATE_API_KEY\n" {
		t.Fatalf("copy not replaced: %q", raw)
	}
	// Rotating one Shioaji key away withdraws its copy, and the refresh fails
	// closed with the presence map in the public error.
	if err := os.Remove(filepath.Join(source, "SHIOAJI_SECRET_KEY")); err != nil {
		t.Fatal(err)
	}
	result, err = RefreshSecrets(cfg)
	public := PublicError(err, result)
	if err == nil || public.Code != "secrets_unavailable" || result["status"] != "shioaji_unavailable" || recoveryMap(public.Details["secrets"])["SHIOAJI_SECRET_KEY"] != "missing" || recoveryMap(public.Details["secrets"])["SHIOAJI_API_KEY"] != "present" {
		t.Fatalf("result=%v err=%v", result, err)
	}
	if _, err := os.Stat(filepath.Join(runtime, "SHIOAJI_SECRET_KEY")); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("withdrawn key still published: %v", err)
	}
	if removed, ok := result["removed"].([]string); !ok || len(removed) != 1 || removed[0] != "SHIOAJI_SECRET_KEY" {
		t.Fatalf("removed=%v", result["removed"])
	}
	if _, err := os.Stat(filepath.Join(runtime, "SHIOAJI_API_KEY")); err != nil {
		t.Fatalf("present key withdrawn: %v", err)
	}
	for _, text := range []string{strings.Join(stringsOf(result), " "), err.Error()} {
		if strings.Contains(text, "PRIVATE") || strings.Contains(text, "STALE") {
			t.Fatalf("a secret value leaked: %s", text)
		}
	}
}

func TestRefreshSecretsRefusesAnOpenOrLinkedSourceDirectory(t *testing.T) {
	cfg, source, runtime, _ := secretsFixture(t)
	writeSecretFixture(t, source, "SHIOAJI_API_KEY", "PRIVATE_API_KEY\n")
	writeSecretFixture(t, source, "SHIOAJI_SECRET_KEY", "PRIVATE_SECRET_KEY\n")
	if err := os.Chmod(source, 0o750); err != nil {
		t.Fatal(err)
	}
	if _, err := RefreshSecrets(cfg); err == nil || PublicError(err, nil).Code != "secrets_directory_insecure" {
		t.Fatalf("group-readable directory accepted: %v", err)
	}
	if _, err := os.Stat(runtime); !errors.Is(err, os.ErrNotExist) {
		t.Fatalf("refused refresh touched the tmpfs: %v", err)
	}
	if err := os.Chmod(source, 0o700); err != nil {
		t.Fatal(err)
	}
	linked := filepath.Join(filepath.Dir(source), "linked-secrets")
	if err := os.Symlink(source, linked); err != nil {
		t.Skip(err)
	}
	cfg.Configuration["SECRETS_DIR"] = linked
	if _, err := RefreshSecrets(cfg); err == nil || PublicError(err, nil).Code != "secrets_directory_insecure" {
		t.Fatalf("symlinked directory accepted: %v", err)
	}
	cfg.Configuration["SECRETS_DIR"] = source
	if _, err := RefreshSecrets(cfg); err != nil {
		t.Fatal(err)
	}
}

func stringsOf(value map[string]any) []string {
	out := []string{}
	for k, v := range value {
		out = append(out, k)
		switch typed := v.(type) {
		case string:
			out = append(out, typed)
		case map[string]any:
			out = append(out, stringsOf(typed)...)
		}
	}
	return out
}
