package main

import (
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestRunIntegratedWiresGoStrategyEngineInsteadOfPythonStrategyEvaluate(t *testing.T) {
	source, err := os.ReadFile(filepath.Join("main.go"))
	if err != nil {
		t.Fatal(err)
	}
	text := string(source)
	if !strings.Contains(text, "strategyengineadapter.New(repository, strategyengine.New())") {
		t.Fatal("run-integrated is not wired to the Go strategy engine adapter")
	}
	if strings.Contains(text, "strategyeval.NewAdapter(") {
		t.Fatal("run-integrated still wires Python strategy evaluate")
	}
}
