package main

import (
	"context"
	"testing"

	"github.com/hauwei1108/ai-quant-lab/internal/windowsscm"
)

func TestParseArgumentsRequiresExplicitManifestAndDatabase(t *testing.T) {
	manifest, database, ok := parseArguments([]string{"--manifest", "schedule.json", "--db", "runtime.db"})
	if !ok || manifest != "schedule.json" || database != "runtime.db" {
		t.Fatalf("manifest=%q database=%q ok=%v", manifest, database, ok)
	}
	if _, _, ok := parseArguments([]string{"--manifest", "schedule.json"}); ok {
		t.Fatal("partial arguments were accepted")
	}
}

func TestPhase3bCandidateRejectsBeforeCallingSCMDispatcher(t *testing.T) {
	scm := &fakeSCM{}
	if code := runServiceCandidate(fakeCandidate{}, scm); code != 1 || scm.runCalls != 0 {
		t.Fatalf("code=%d SCM runs=%d", code, scm.runCalls)
	}
}

type fakeCandidate struct{}

func (fakeCandidate) Run(context.Context) error { return nil }
func (fakeCandidate) StartAuthorized() bool     { return false }

type fakeSCM struct{ runCalls int }

func (s *fakeSCM) Run(string, *windowsscm.Controller) error {
	s.runCalls++
	return nil
}
func (*fakeSCM) Inspect(string) (windowsscm.Registration, error) {
	return windowsscm.Registration{}, nil
}

func TestParseServiceArgumentsRequiresExplicitConfig(t *testing.T) {
	config, ok := parseServiceArguments([]string{"--service", "--config", "runtime.json"})
	if !ok || config != "runtime.json" {
		t.Fatalf("config=%q ok=%v", config, ok)
	}
	for _, arguments := range [][]string{{"--service"}, {"--service", "--config", ""}, {"--config", "runtime.json", "--service"}} {
		if _, ok = parseServiceArguments(arguments); ok {
			t.Fatalf("accepted %#v", arguments)
		}
	}
}
