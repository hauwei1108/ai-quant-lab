package dashboard

type dashboardWebAsset struct {
	embeddedPath string
	contentType  string
}

// dashboardWebAssets is the fixed artifact interface between the Vite build
// adapter and the Go embed adapter. Adding a browser asset requires naming it
// once here and extending the frontend artifact verifier.
var dashboardWebAssets = map[string]dashboardWebAsset{
	"/dashboard.js":  {embeddedPath: "web/dashboard.js", contentType: "text/javascript; charset=utf-8"},
	"/dashboard.css": {embeddedPath: "web/dashboard.css", contentType: "text/css; charset=utf-8"},
}

func dashboardWebAssetForRoute(route string) (dashboardWebAsset, bool) {
	asset, ok := dashboardWebAssets[route]
	return asset, ok
}
