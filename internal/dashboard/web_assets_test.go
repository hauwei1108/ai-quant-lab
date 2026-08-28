package dashboard

import (
	"strings"
	"testing"
)

func TestDashboardWebArtifactInterfaceMatchesEmbeddedFiles(t *testing.T) {
	for route, asset := range dashboardWebAssets {
		if !strings.HasPrefix(route, "/") || !strings.HasPrefix(asset.embeddedPath, "web/") || !strings.HasPrefix(asset.contentType, "text/") {
			t.Fatalf("invalid Dashboard web artifact route=%q asset=%+v", route, asset)
		}
		if _, err := dashboardWeb.ReadFile(asset.embeddedPath); err != nil {
			t.Fatalf("missing embedded Dashboard asset %q: %v", asset.embeddedPath, err)
		}
	}
	page, err := dashboardWeb.ReadFile("web/index.html")
	if err != nil {
		t.Fatal(err)
	}
	for _, route := range []string{"/dashboard.js", "/dashboard.css"} {
		if !strings.Contains(string(page), route) {
			t.Fatalf("Dashboard index does not reference %q", route)
		}
	}
}
