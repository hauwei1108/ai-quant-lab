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
	"path/filepath"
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
	runtimeDB := flags.String("runtime-db", envOr("AIQL_DASHBOARD_RUNTIME_DB", ""), "existing canonical Runtime SQLite path")
	operationDB := flags.String("operation-log-db", envOr("AIQL_DASHBOARD_OPERATION_LOG_DB", ""), "existing operation-log SQLite path")
	publicURL := flags.String("public-url", envOr("AIQL_DASHBOARD_PUBLIC_URL", ""), "public HTTPS URL used for Google OAuth callback")
	repositoryRoot := flags.String("repository-root", envOr("AIQL_DASHBOARD_REPOSITORY_ROOT", "."), "read-only versioned strategy definitions")
	researchDB := flags.String("research-db", envOr("AIQL_DASHBOARD_RESEARCH_DB", ""), "optional read-only Development research summary database")
	if err := flags.Parse(os.Args[1:]); err != nil || flags.NArg() != 0 {
		return 2
	}
	mode := dashboard.Mode(strings.ToLower(strings.TrimSpace(*modeValue)))
	if mode != dashboard.ModePaper && mode != dashboard.ModeLive || strings.TrimSpace(*runtimeDB) == "" {
		fmt.Fprintln(os.Stderr, "dashboard configuration is invalid")
		return 2
	}
	if strings.TrimSpace(*operationDB) == "" {
		*operationDB = filepath.Join(filepath.Dir(*runtimeDB), "operation-log.sqlite3")
	}
	oauth, err := loadGoogleOAuthSecret(os.Stdin)
	if err != nil {
		fmt.Fprintln(os.Stderr, "dashboard authentication configuration is invalid")
		return 2
	}
	configuration := envOr("AIQL_DASHBOARD_CONFIGURATION", dashboard.ConfigurationAvailable)
	// The store may be unreadable while Paper is stopped; serve and retry instead of exiting.
	reader, err := dashboard.NewLazyReader(dashboard.Config{Mode: mode, RuntimeDBPath: *runtimeDB, OperationLogDBPath: *operationDB, RepositoryRoot: *repositoryRoot, ResearchDBPath: *researchDB, ConfigurationUnavailable: configuration == dashboard.ConfigurationUnavailable}, 15*time.Second, os.Stderr)
	if err != nil {
		fmt.Fprintln(os.Stderr, "dashboard configuration is invalid")
		return 2
	}
	defer reader.Close()
	reader.DataSourceAvailable(context.Background())
	app, err := dashboard.NewApp(reader, dashboard.AppConfig{
		Mode:               mode,
		PublicURL:          *publicURL,
		GoogleClientID:     oauth.GoogleClientID,
		GoogleClientSecret: oauth.GoogleClientSecret,
		AllowedEmail:       oauth.AllowedEmail,
		CookieSecure:       true,
		Configuration:      configuration,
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

type googleOAuthSecret struct {
	GoogleClientID     string `json:"google_client_id"`
	GoogleClientSecret string `json:"google_client_secret"`
	AllowedEmail       string `json:"allowed_email"`
}

func loadGoogleOAuthSecret(stdin io.Reader) (googleOAuthSecret, error) {
	if os.Getenv("AIQL_DASHBOARD_GOOGLE_OAUTH_FROM_STDIN") != "true" {
		return googleOAuthSecret{
			GoogleClientID:     os.Getenv("AIQL_DASHBOARD_GOOGLE_CLIENT_ID"),
			GoogleClientSecret: os.Getenv("AIQL_DASHBOARD_GOOGLE_CLIENT_SECRET"),
			AllowedEmail:       os.Getenv("AIQL_DASHBOARD_ALLOWED_EMAIL"),
		}, nil
	}
	raw, err := io.ReadAll(io.LimitReader(stdin, 64*1024+1))
	if err != nil || len(raw) > 64*1024 {
		return googleOAuthSecret{}, fmt.Errorf("dashboard OAuth configuration is invalid")
	}
	var secret googleOAuthSecret
	if err = json.Unmarshal(raw, &secret); err != nil || strings.TrimSpace(secret.GoogleClientID) == "" || strings.TrimSpace(secret.GoogleClientSecret) == "" || strings.TrimSpace(secret.AllowedEmail) == "" {
		return googleOAuthSecret{}, fmt.Errorf("dashboard OAuth configuration is invalid")
	}
	return secret, nil
}

func envOr(name, fallback string) string {
	if value := os.Getenv(name); value != "" {
		return value
	}
	return fallback
}
