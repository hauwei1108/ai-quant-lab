package main

import "testing"

func TestParseArgumentsRequiresExplicitManifestAndDatabase(t *testing.T) {
	manifest, database, ok := parseArguments([]string{"--manifest", "schedule.json", "--db", "runtime.db"})
	if !ok || manifest != "schedule.json" || database != "runtime.db" {
		t.Fatalf("manifest=%q database=%q ok=%v", manifest, database, ok)
	}
	if _, _, ok := parseArguments([]string{"--manifest", "schedule.json"}); ok {
		t.Fatal("partial arguments were accepted")
	}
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
