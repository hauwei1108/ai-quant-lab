package main

import (
	"errors"
	"regexp"
	"strings"
	"testing"
	"time"
)

type failingReader struct{}

func (failingReader) Read([]byte) (int, error) { return 0, errors.New("entropy unavailable") }

func TestRandomRunIDFallbackIsUniqueLowercaseHexWhenEntropyFails(t *testing.T) {
	previous := randomSource
	randomSource = failingReader{}
	t.Cleanup(func() { randomSource = previous })
	first, second := randomRunID(), randomRunID()
	pattern := regexp.MustCompile(`^[0-9a-f]{32}$`)
	if !pattern.MatchString(first) || !pattern.MatchString(second) {
		t.Fatalf("fallback run ids must be lowercase hex: %q, %q", first, second)
	}
	if first == second || first == strings.Repeat("0", 32) || second == strings.Repeat("0", 32) {
		t.Fatalf("fallback run ids are not distinct: %q, %q", first, second)
	}
}

func TestTaipeiNowUsesFixedOffsetWhenLocationLoadFails(t *testing.T) {
	previous := loadLocation
	loadLocation = func(string) (*time.Location, error) { return nil, errors.New("timezone unavailable") }
	t.Cleanup(func() { loadLocation = previous })
	got := taipeiNow()
	parsed, err := time.Parse(time.RFC3339, got)
	if err != nil || parsed.Format("-07:00") != "+08:00" {
		t.Fatalf("fallback timestamp = %q (%v)", got, err)
	}
}
