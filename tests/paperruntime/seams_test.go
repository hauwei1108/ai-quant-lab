package paperruntime_test

import (
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/paperbroker"
)

func TestLocalPaperBrokerNeverExposesFormalBrokerConnection(t *testing.T) {
	t.Parallel()
	if paperbroker.NewLocalLedger().MayConnectFormalBroker() {
		t.Fatal("local Paper broker exposed a formal broker connection")
	}
}

func TestPaperCycleDependencyGraphHasNoProcessOrPythonRuntime(t *testing.T) {
	t.Parallel()
	goExecutable := filepath.Join(goruntime.GOROOT(), "bin", "go")
	if goruntime.GOOS == "windows" {
		goExecutable += ".exe"
	}
	command := exec.Command(goExecutable, "list", "-deps", "./internal/paperruntime", "./internal/paperrisk", "./internal/paperbroker")
	command.Dir = repoRoot(t)
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("go list dependencies: %v\n%s", err, output)
	}
	dependencies := "\n" + strings.ReplaceAll(string(output), "\r\n", "\n")
	for _, forbidden := range []string{"\nos/exec\n", "\ngithub.com/hauwei1108/ai-quant-lab/internal/strategyeval\n"} {
		if strings.Contains(dependencies, forbidden) {
			t.Fatalf("paper cycle has forbidden dependency %q", strings.TrimSpace(forbidden))
		}
	}
}

func repoRoot(t *testing.T) string {
	t.Helper()
	root, err := filepath.Abs(filepath.Join("..", ".."))
	if err != nil {
		t.Fatal(err)
	}
	return root
}
