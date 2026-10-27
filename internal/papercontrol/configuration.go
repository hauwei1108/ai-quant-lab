package papercontrol

import (
	"bufio"
	"bytes"
	"regexp"
	"strings"
)

var configurationName = regexp.MustCompile(`^[A-Z][A-Z0-9_]{0,63}$`)
var configurationValue = regexp.MustCompile(`^[A-Za-z0-9_./:@+=,-]*$`)

// ReadHostConfiguration parses literal scalar assignments; it never evaluates
// shell substitutions, reads .env, or exports credentials to child processes.
func ReadHostConfiguration(path string) (map[string]string, error) {
	raw, err := readBounded(path, 64*1024)
	if err != nil {
		return nil, fail("host_configuration_unavailable")
	}
	values := map[string]string{}
	scanner := bufio.NewScanner(bytes.NewReader(raw))
	for scanner.Scan() {
		line := strings.TrimSpace(scanner.Text())
		if line == "" || strings.HasPrefix(line, "#") {
			continue
		}
		name, value, ok := strings.Cut(line, "=")
		if !ok || !configurationName.MatchString(name) {
			return nil, fail("host_configuration_invalid")
		}
		if len(value) >= 2 && ((value[0] == '\'' && value[len(value)-1] == '\'') || (value[0] == '"' && value[len(value)-1] == '"')) {
			value = value[1 : len(value)-1]
		}
		if len(value) > 2048 || !configurationValue.MatchString(value) {
			return nil, fail("host_configuration_invalid")
		}
		if _, exists := values[name]; exists {
			return nil, fail("host_configuration_duplicate")
		}
		values[name] = value
	}
	if scanner.Err() != nil {
		return nil, fail("host_configuration_invalid")
	}
	// The host runs without any cloud service: it needs its project name and
	// the root-only directory the Owner keeps the secret files in.
	for _, key := range []string{"PROJECT_NAME", "SECRETS_DIR"} {
		if values[key] == "" {
			return nil, fail("host_configuration_missing")
		}
	}
	return values, nil
}
