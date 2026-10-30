package main

import (
	"context"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"os/signal"
	"strings"
	"syscall"
	"time"

	"github.com/hauwei1108/ai-quant-lab/internal/dashboard"
)

func main() {
	os.Exit(run())
}

func run() int {
	flags := flag.NewFlagSet("aiql-dashboard", flag.ContinueOnError)
	flags.SetOutput(os.Stderr)
	modeValue := flags.String("mode", envOr("AIQL_DASHBOARD_MODE", ""), "fixed dashboard mode: paper or live")
	listen := flags.String("listen", envOr("AIQL_DASHBOARD_LISTEN", "127.0.0.1:8088"), "listen address")
	readAPISocket := flags.String("read-api-socket", envOr("AIQL_DASHBOARD_READ_API_SOCKET", ""), "Unix socket of the Paper container's read API")
	researchDB := flags.String("research-db", envOr("AIQL_DASHBOARD_RESEARCH_DB", ""), "optional read-only Development research summary database")
	if err := flags.Parse(os.Args[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	mode := dashboard.Mode(strings.ToLower(strings.TrimSpace(*modeValue)))
	if mode != dashboard.ModePaper && mode != dashboard.ModeLive || strings.TrimSpace(*readAPISocket) == "" {
		fmt.Fprintln(os.Stderr, "dashboard configuration is invalid")
		return 2
	}
	access, err := loadAccessConfiguration(os.Stdin)
	if err != nil {
		fmt.Fprintln(os.Stderr, "dashboard authentication configuration is invalid")
		return 2
	}
	// The Runtime store has one owner: the Paper container reads it and
	// answers on its socket. While Paper is stopped the API reports
	// dashboard_unavailable and /healthz data_source=unavailable.
	remote, err := dashboard.NewRemoteReadAPI(*readAPISocket, mode, *researchDB)
	if err != nil {
		fmt.Fprintln(os.Stderr, "dashboard configuration is invalid")
		return 2
	}
	app, err := dashboard.NewRemoteApp(remote, dashboard.AppConfig{
		Mode:             mode,
		AccessTeamDomain: access.TeamDomain,
		AccessAudience:   access.Audience,
		AllowedEmail:     access.AllowedEmail,
	})
	if err != nil {
		fmt.Fprintln(os.Stderr, "dashboard authentication configuration is invalid")
		return 2
	}
	server := &http.Server{
		Addr:              *listen,
		Handler:           app,
		ReadHeaderTimeout: 5 * time.Second,
		ReadTimeout:       10 * time.Second,
		WriteTimeout:      15 * time.Second,
		IdleTimeout:       60 * time.Second,
	}
	ctx, stop := signal.NotifyContext(context.Background(), os.Interrupt, syscall.SIGTERM)
	defer stop()
	go func() {
		<-ctx.Done()
		shutdownCtx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
		defer cancel()
		_ = server.Shutdown(shutdownCtx)
	}()
	if err = server.ListenAndServe(); err != nil && err != http.ErrServerClosed {
		fmt.Fprintln(os.Stderr, "dashboard server stopped")
		return 1
	}
	return 0
}

// The Cloudflare Access application the Dashboard sits behind
// (workspace/decisions/2026-10-30-dashboard-cloudflare-access.md). The Host
// runner reads the Owner's file and passes it on stdin, like the other
// root-only settings.
type accessConfiguration struct {
	TeamDomain   string `json:"team_domain"`
	Audience     string `json:"audience"`
	AllowedEmail string `json:"allowed_email"`
}

func loadAccessConfiguration(stdin io.Reader) (accessConfiguration, error) {
	raw, err := io.ReadAll(io.LimitReader(stdin, 64*1024+1))
	if err != nil || len(raw) > 64*1024 {
		return accessConfiguration{}, fmt.Errorf("dashboard access configuration is invalid")
	}
	var access accessConfiguration
	if err = json.Unmarshal(raw, &access); err != nil || strings.TrimSpace(access.TeamDomain) == "" || strings.TrimSpace(access.Audience) == "" || strings.TrimSpace(access.AllowedEmail) == "" {
		return accessConfiguration{}, fmt.Errorf("dashboard access configuration is invalid")
	}
	return access, nil
}

func envOr(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}
