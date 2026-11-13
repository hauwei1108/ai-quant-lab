package papercontrol

import (
	"context"
	"crypto/sha256"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"io"
	"net"
	"net/http"
	"net/url"
	"path/filepath"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
)

// dashboard-read gives the agent the Dashboard's own read model without a
// browser sign-in (workspace/decisions/2026-10-29-agent-dashboard-read.md):
// one GET to the Paper container's read API socket, on a fixed route with
// fixed query keys. The read API has no write route and holds no secret.
//
// The routes and keys are the ones internal/dashboard/handler.go serves; the
// read API still validates every value itself.
var dashboardReadRoutes = map[string][]string{
	"/status":              nil,
	"/logs":                {"limit", "before_sequence", "trading_date"},
	"/portfolio/positions": nil,
	"/portfolio/equity":    {"range", "from", "to", "max_points"},
	"/history/performance": {"range", "from", "to", "strategy_id", "limit", "offset"},
	"/history/trades":      {"range", "from", "to", "strategy_id", "limit", "offset"},
	"/history/strategies":  {"range", "from", "to", "strategy_id", "limit", "offset"},
	"/history/day":         {"trading_date"},
	"/paper/session":       {"trading_date", "session"},
}

// Run Command keeps about 24,000 characters of stdout. A larger body comes in
// numbered parts ("part=N", base64 so a cut never splits a character), each
// with the whole body's sha256: the agent joins them and checks the digest,
// so parts read across a change of the data are never joined unnoticed.
const (
	dashboardReadMaxBody  = 20_000
	dashboardReadPartSize = 12_000
	// The whole body is read at most this far (the largest day with 60-second
	// marks is well under it).
	dashboardReadMaxTotal = 4 << 20
)

var dashboardReadValue = regexp.MustCompile(`^[A-Za-z0-9_.-]{1,64}$`)

// The SSM argument allows only [A-Za-z0-9_.:/=-], so the query is written
// "<path>:key=value:key=value", e.g. "/history/trades:range=all:limit=50".
// "part=N" is the command's own key and never reaches the read API; -1 means
// no part was asked for.
func parseDashboardRead(argument string) (string, int, error) {
	parts := strings.Split(argument, ":")
	path := parts[0]
	allowed, ok := dashboardReadRoutes[path]
	if !ok {
		return "", 0, fail("argument_invalid")
	}
	query := url.Values{}
	part := -1
	for _, item := range parts[1:] {
		key, value, found := strings.Cut(item, "=")
		if found && key == "part" && part < 0 {
			number, err := strconv.Atoi(value)
			if err != nil || number < 0 || number > dashboardReadMaxTotal/dashboardReadPartSize || strconv.Itoa(number) != value {
				return "", 0, fail("argument_invalid")
			}
			part = number
			continue
		}
		if !found || !slices.Contains(allowed, key) || query.Has(key) || !dashboardReadValue.MatchString(value) {
			return "", 0, fail("argument_invalid")
		}
		query.Set(key, value)
	}
	if len(query) == 0 {
		return path, part, nil
	}
	return path + "?" + query.Encode(), part, nil
}

func (c *Controller) dashboardRead(ctx context.Context, argument string) (any, error) {
	target, part, err := parseDashboardRead(argument)
	if err != nil {
		return nil, err
	}
	return dashboardReadSocket(ctx, filepath.Join(c.cfg.Root, "paper", paperReadAPIDirectory, paperReadAPISocket), target, part)
}

func dashboardReadSocket(ctx context.Context, socket, target string, part int) (any, error) {
	body, status, err := dashboardReadBody(ctx, socket, target)
	if err != nil {
		return nil, err
	}
	if part < 0 && len(body) <= dashboardReadMaxBody {
		return map[string]any{"path": target, "status": "ok", "http_status": status, "body": json.RawMessage(body)}, nil
	}
	parts := (len(body) + dashboardReadPartSize - 1) / dashboardReadPartSize
	digest := sha256.Sum256(body)
	result := map[string]any{"path": target, "status": "parts", "http_status": status, "bytes": len(body), "parts": parts, "sha256": hex.EncodeToString(digest[:])}
	if part < 0 {
		return result, nil
	}
	if part >= parts {
		return nil, fail("argument_invalid")
	}
	result["status"], result["part"] = "part", part
	result["base64"] = base64.StdEncoding.EncodeToString(body[part*dashboardReadPartSize : min(len(body), (part+1)*dashboardReadPartSize)])
	return result, nil
}

// dashboardReadBody is the one GET every reader of the read API shares. It
// returns the whole body, bounded and checked to be JSON, with the HTTP status.
func dashboardReadBody(ctx context.Context, socket, target string) ([]byte, int, error) {
	ctx, cancel := context.WithTimeout(ctx, 12*time.Second)
	defer cancel()
	client := &http.Client{Transport: &http.Transport{
		DialContext: func(ctx context.Context, _, _ string) (net.Conn, error) {
			return dialDashboardReadSocket(ctx, socket)
		},
		DisableKeepAlives: true,
	}}
	request, err := http.NewRequestWithContext(ctx, http.MethodGet, "http://read-api"+target, nil)
	if err != nil {
		return nil, 0, fail("argument_invalid")
	}
	response, err := client.Do(request)
	if err != nil {
		return nil, 0, fail("dashboard_read_unavailable")
	}
	defer response.Body.Close()
	body, err := io.ReadAll(io.LimitReader(response.Body, dashboardReadMaxTotal+1))
	if err != nil {
		return nil, 0, fail("dashboard_read_unavailable")
	}
	if len(body) > dashboardReadMaxTotal {
		return nil, 0, fail("dashboard_read_response_too_large")
	}
	if !json.Valid(body) {
		return nil, 0, fail("dashboard_read_response_invalid")
	}
	return body, response.StatusCode, nil
}
