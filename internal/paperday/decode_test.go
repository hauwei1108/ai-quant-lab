package paperday

import (
	"os"
	"path/filepath"
	"testing"
)

func TestDecodePlanMatchesRuntimeSourceAndRejectsDifferentAuthority(t *testing.T) {
	for _, tc := range []struct {
		path  string
		trial bool
	}{{DailyPlanPath, false}, {TrialPlanPath, true}} {
		raw, err := os.ReadFile(filepath.Join(repositoryRoot(t), filepath.FromSlash(tc.path)))
		if err != nil {
			t.Fatal(err)
		}
		decoded, sha, err := DecodePlan(raw, tc.trial)
		if err != nil || sha == "" {
			t.Fatal(decoded, sha, err)
		}
		loaded, expected, err := load(repositoryRoot(t), tc.path, tc.trial)
		if err != nil || sha != expected || decoded.ID != loaded.ID {
			t.Fatal(decoded, sha, err)
		}
		if _, _, err = DecodePlan(append(append([]byte{}, raw...), []byte("\nnew_authority: true\n")...), tc.trial); err == nil {
			t.Fatal("unknown policy silently accepted")
		}
		if _, _, err = DecodePlan(append(append([]byte{}, raw...), []byte("\n---\nlive_effect: enabled\n")...), tc.trial); err == nil {
			t.Fatal("second policy document accepted")
		}
	}
}
