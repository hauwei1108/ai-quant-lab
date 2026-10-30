package dashboard

import (
	"embed"
	"encoding/json"
	"html/template"
	"net/http"
	"strings"
)

//go:embed web
var dashboardWeb embed.FS

var dashboardPage = template.Must(template.ParseFS(dashboardWeb, "web/index.html"))

// NewApp creates the read-only web application for one fixed environment.
// The caller supplies a Reader (or another DashboardReadModel adapter); this
// module never creates a write-capable data connection and never offers a
// mutation route.
func NewApp(query DashboardReadModel, config AppConfig) (http.Handler, error) {
	if query == nil {
		return nil, ErrInvalidConfig
	}
	source, _ := query.(DataSourceStatus)
	return newApp(Handler(query), source, config)
}

// NewRemoteApp is the production Dashboard: the read model runs in the Paper
// container and remote forwards /api/* to it.
func NewRemoteApp(remote *RemoteReadAPI, config AppConfig) (http.Handler, error) {
	if remote == nil {
		return nil, ErrInvalidConfig
	}
	return newApp(remote, remote, config)
}

func newApp(api http.Handler, source DataSourceStatus, config AppConfig) (http.Handler, error) {
	authenticator, err := newAccessVerifier(config)
	if err != nil {
		return nil, err
	}
	configuration := config.Configuration
	if configuration == "" {
		configuration = ConfigurationAvailable
	}
	if configuration != ConfigurationAvailable && configuration != ConfigurationUnavailable {
		return nil, ErrInvalidConfig
	}
	app := &dashboardApp{api: api, source: source, authenticator: authenticator, mode: config.Mode, configuration: configuration}
	return app, nil
}

// The Host runner reports whether the read-only Program/strategy configuration
// mounts were available; without them the Dashboard still serves Evidence.
const (
	ConfigurationAvailable   = "available"
	ConfigurationUnavailable = "unavailable"
)

type dashboardApp struct {
	api           http.Handler
	source        DataSourceStatus
	authenticator *accessVerifier
	mode          Mode
	configuration string
}

func (a *dashboardApp) ServeHTTP(writer http.ResponseWriter, request *http.Request) {
	setSecurityHeaders(writer)
	if asset, ok := dashboardWebAssetForRoute(request.URL.Path); ok {
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.handleAsset(writer, asset)
		return
	}
	switch request.URL.Path {
	case "/healthz":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.writeHealth(writer, request)
		return
	case "/":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		// Cloudflare Access signs the visitor in before the request gets here;
		// one that arrives without its token did not come through Access.
		if !a.authenticator.authenticated(request) {
			writeAppJSONError(writer, http.StatusForbidden, "authentication_required")
			return
		}
		a.handlePage(writer)
		return
	}
	if strings.HasPrefix(request.URL.Path, "/api/") {
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		if !a.authenticator.authenticated(request) {
			writeAppJSONError(writer, http.StatusUnauthorized, "authentication_required")
			return
		}
		http.StripPrefix("/api", a.api).ServeHTTP(writer, request)
		return
	}
	http.NotFound(writer, request)
}

func (a *dashboardApp) handlePage(writer http.ResponseWriter) {
	writer.Header().Set("Content-Type", "text/html; charset=utf-8")
	writer.Header().Set("Cache-Control", "no-store")
	if err := dashboardPage.Execute(writer, struct{ Mode string }{Mode: strings.ToUpper(string(a.mode))}); err != nil {
		return
	}
}

func (a *dashboardApp) handleAsset(writer http.ResponseWriter, descriptor dashboardWebAsset) {
	asset, err := dashboardWeb.ReadFile(descriptor.embeddedPath)
	if err != nil {
		writeAppJSONError(writer, http.StatusNotFound, "not_found")
		return
	}
	writer.Header().Set("Content-Type", descriptor.contentType)
	writer.Header().Set("Cache-Control", "no-store")
	writer.WriteHeader(http.StatusOK)
	_, _ = writer.Write(asset)
}

func setSecurityHeaders(writer http.ResponseWriter) {
	writer.Header().Set("X-Content-Type-Options", "nosniff")
	writer.Header().Set("X-Frame-Options", "DENY")
	writer.Header().Set("Referrer-Policy", "no-referrer")
	writer.Header().Set("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'")
}

// writeHealth stays "ok" while the server is up so the release health wait does
// not depend on Paper; data_source shows whether the Runtime store is readable.
func (a *dashboardApp) writeHealth(writer http.ResponseWriter, request *http.Request) {
	dataSource := "available"
	if a.source != nil && !a.source.DataSourceAvailable(request.Context()) {
		dataSource = "unavailable"
	}
	writeAppJSON(writer, http.StatusOK, map[string]any{"status": "ok", "mode": a.mode, "read_only": true, "data_source": dataSource, "configuration": a.configuration})
}

func writeAppJSONError(writer http.ResponseWriter, status int, code string) {
	writeAppJSON(writer, status, map[string]string{"error": code})
}

func writeAppJSON(writer http.ResponseWriter, status int, value any) {
	writer.Header().Set("Content-Type", "application/json; charset=utf-8")
	writer.Header().Set("Cache-Control", "no-store")
	writer.WriteHeader(status)
	_ = json.NewEncoder(writer).Encode(value)
}
