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
