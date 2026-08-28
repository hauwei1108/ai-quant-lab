package dashboard

import (
	"embed"
	"encoding/json"
	"html/template"
	"net/http"
	"strings"
)

//go:embed web/index.html web/dashboard.css web/dashboard.js
var dashboardWeb embed.FS

var dashboardPage = template.Must(template.ParseFS(dashboardWeb, "web/index.html"))

// NewApp creates the read-only web application for one fixed environment.
// The caller supplies a Reader (or another Query adapter); this module never
// creates a write-capable data connection and never offers a mutation route.
func NewApp(query Query, config AppConfig) (http.Handler, error) {
	if query == nil {
		return nil, ErrInvalidConfig
	}
	authenticator, err := newDashboardAuthenticator(config)
	if err != nil {
		return nil, err
	}
	app := &dashboardApp{query: query, authenticator: authenticator, mode: config.Mode}
	return app, nil
}

type dashboardApp struct {
	query         Query
	authenticator *dashboardAuthenticator
	mode          Mode
}

func (a *dashboardApp) ServeHTTP(writer http.ResponseWriter, request *http.Request) {
	setSecurityHeaders(writer)
	switch request.URL.Path {
	case "/healthz":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		writeAppHealth(writer, a.mode)
		return
	case "/dashboard.js":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.handleAsset(writer, "web/dashboard.js", "text/javascript; charset=utf-8")
		return
	case "/dashboard.css":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.handleAsset(writer, "web/dashboard.css", "text/css; charset=utf-8")
		return
	case "/auth/google":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.handleGoogleLogin(writer, request)
		return
	case "/auth/google/callback":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.handleGoogleCallback(writer, request)
		return
	case "/auth/logout":
		if request.Method != http.MethodGet {
			writeAppJSONError(writer, http.StatusMethodNotAllowed, "method_not_allowed")
			return
		}
		a.handleLogout(writer, request)
		return
	case "/":
		if !a.authenticated(request) {
			http.Redirect(writer, request, "/auth/google", http.StatusFound)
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
		if !a.authenticated(request) {
			writeAppJSONError(writer, http.StatusUnauthorized, "authentication_required")
			return
		}
		http.StripPrefix("/api", Handler(a.query)).ServeHTTP(writer, request)
		return
	}
	http.NotFound(writer, request)
}

func (a *dashboardApp) authenticated(request *http.Request) bool {
	cookie, err := request.Cookie(dashboardSessionCookie)
	return err == nil && a.authenticator.validSession(cookie.Value)
}

func (a *dashboardApp) handleGoogleLogin(writer http.ResponseWriter, request *http.Request) {
	location, state, err := a.authenticator.loginURL()
	if err != nil {
		writeAppJSONError(writer, http.StatusServiceUnavailable, "authentication_unavailable")
		return
	}
	a.authenticator.stateCookie(writer, state)
	http.Redirect(writer, request, location, http.StatusFound)
}

func (a *dashboardApp) handleGoogleCallback(writer http.ResponseWriter, request *http.Request) {
	if err := a.authenticator.callbackState(request); err != nil {
		writeAppJSONError(writer, http.StatusForbidden, "authentication_failed")
		return
	}
	code := request.URL.Query().Get("code")
	if code == "" || len(code) > 4096 {
		writeAppJSONError(writer, http.StatusForbidden, "authentication_failed")
		return
	}
	accessToken, err := a.authenticator.exchangeCode(request.Context(), code)
	if err != nil || a.authenticator.verifyGoogleUser(request.Context(), accessToken) != nil {
		writeAppJSONError(writer, http.StatusForbidden, "authentication_failed")
		return
	}
	session, err := a.authenticator.createSession()
	if err != nil {
		writeAppJSONError(writer, http.StatusServiceUnavailable, "authentication_unavailable")
		return
	}
	a.authenticator.sessionCookie(writer, session)
	http.Redirect(writer, request, "/", http.StatusFound)
}

func (a *dashboardApp) handleLogout(writer http.ResponseWriter, request *http.Request) {
	if cookie, err := request.Cookie(dashboardSessionCookie); err == nil {
		a.authenticator.revokeSession(cookie.Value)
	}
	a.authenticator.clearSessionCookie(writer)
	http.Redirect(writer, request, "/", http.StatusFound)
}

func (a *dashboardApp) handlePage(writer http.ResponseWriter) {
	writer.Header().Set("Content-Type", "text/html; charset=utf-8")
	writer.Header().Set("Cache-Control", "no-store")
	if err := dashboardPage.Execute(writer, struct{ Mode string }{Mode: strings.ToUpper(string(a.mode))}); err != nil {
		return
	}
}

func (a *dashboardApp) handleAsset(writer http.ResponseWriter, path, contentType string) {
	asset, err := dashboardWeb.ReadFile(path)
	if err != nil {
		writeAppJSONError(writer, http.StatusNotFound, "not_found")
		return
	}
	writer.Header().Set("Content-Type", contentType)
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

func writeAppHealth(writer http.ResponseWriter, mode Mode) {
	writeAppJSON(writer, http.StatusOK, map[string]any{"status": "ok", "mode": mode, "read_only": true})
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
