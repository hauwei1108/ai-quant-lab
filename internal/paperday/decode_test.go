package paperday

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDecodePlanMatchesRuntimeSourceAndRejectsDifferentAuthority(t *testing.T) {
	raw, err := os.ReadFile(filepath.Join(repositoryRoot(t), filepath.FromSlash(DailyPlanPath)))
	if err != nil {
		t.Fatal(err)
	}
	decoded, sha, err := DecodePlan(raw)
	if err != nil || sha == "" {
		t.Fatal(decoded, sha, err)
	}
	loaded, expected, err := load(repositoryRoot(t), DailyPlanPath)
	if err != nil || sha != expected || decoded.ID != loaded.ID {
		t.Fatal(decoded, sha, err)
	}
	if _, _, err = DecodePlan(append(append([]byte{}, raw...), []byte("\nnew_authority: true\n")...)); err == nil {
		t.Fatal("unknown policy silently accepted")
	}
	if _, _, err = DecodePlan(append(append([]byte{}, raw...), []byte("\n---\nlive_effect: enabled\n")...)); err == nil {
		t.Fatal("second policy document accepted")
	}
}
