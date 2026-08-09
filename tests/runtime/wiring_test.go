package runtime_test

import (
	"os/exec"
	"path/filepath"
	goruntime "runtime"
	"strings"
	"testing"
)

func TestQuantRuntimeDependencyGraphUsesGoStrategyAdapter(t *testing.T) {
	goExecutable := filepath.Join(goruntime.GOROOT(), "bin", "go.exe")
	command := exec.Command(goExecutable, "list", "-deps", "./cmd/quant-runtime")
	command.Dir = repoRoot
	output, err := command.CombinedOutput()
	if err != nil {
		t.Fatalf("go list dependencies: %v\n%s", err, output)
	}
	dependencies := "\n" + strings.ReplaceAll(string(output), "\r\n", "\n")
	if !strings.Contains(dependencies, "\ngithub.com/hauwei1108/ai-quant-lab/internal/strategyengineadapter\n") {
		t.Fatal("quant-runtime dependency graph does not include the Go strategy adapter")
	}
	if strings.Contains(dependencies, "\ngithub.com/hauwei1108/ai-quant-lab/internal/strategyeval\n") {
		t.Fatal("quant-runtime dependency graph still includes the Python strategy evaluator")
	}
}
