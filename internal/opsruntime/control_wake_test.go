package opsruntime

import (
	"context"
	"path/filepath"
	"strings"
	"testing"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/papercontract"
)

func TestDeferredControlWakeNeverBecomesTradingAuthority(t *testing.T) {
	ctx := context.Background()
	s, err := Open(ctx, OpenConfig{Path: filepath.Join(t.TempDir(), "wake.sqlite3")})
	if err != nil {
		t.Fatal(err)
	}
	defer s.Close()
	at := time.Date(2026, 10, 19, 8, 15, 0, 0, time.FixedZone("Asia/Taipei", 8*3600))
	if err = s.InitializePortfolioRehearsalRelease(ctx, PortfolioRehearsalReleaseInput{ReleaseID: "portfolio-rehearsal-wake", ContextPath: "workspace/context/test.json", ContextSHA256: strings.Repeat("a", 64), At: at}); err != nil {
		t.Fatal(err)
	}
	wake := DeferredControlWake{Status: "deferred_control", Binding: papercontract.RuntimeBinding{ReleaseID: "portfolio-rehearsal-wake", ContextSHA256: strings.Repeat("a", 64), ProgramSHA256: strings.Repeat("b", 64), ImageDigest: "example.invalid/runtime@sha256:" + strings.Repeat("c", 64)}, GateNonce: strings.Repeat("d", 32), GateStampNS: at.UnixNano(), InvocationID: strings.Repeat("e", 32), ObservedAt: at, LiveEffect: "none"}
	if err = s.RecordDeferredControlWake(ctx, wake); err != nil {
		t.Fatal(err)
	}
	if err = s.RecordDeferredControlWake(ctx, wake); err != nil {
		t.Fatal(err)
	}
	observed, found, err := s.DeferredControlWake(ctx, wake.GateNonce, wake.InvocationID)
	if err != nil || !found || observed.Binding != wake.Binding || observed.WorkStarted {
		t.Fatalf("wake=%+v found=%t %v", observed, found, err)
	}
	bad := wake
	bad.WorkStarted = true
	if err = s.RecordDeferredControlWake(ctx, bad); err == nil {
		t.Fatal("effectful work claimed a deferred receipt")
	}
	bad = wake
	bad.Binding.ContextSHA256 = strings.Repeat("f", 64)
	if err = s.RecordDeferredControlWake(ctx, bad); err == nil {
		t.Fatal("same invocation rebound to another context")
	}
}
