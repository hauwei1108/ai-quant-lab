package schedulemanifest

import (
	"strings"
	"testing"
)

func TestDecodeAcceptsFiniteDayNightAndCrossMidnightJobs(t *testing.T) {
	manifest, err := Decode([]byte(`{
  "schema_version": 1,
  "release_id": "offline-release",
  "trading_date": "2026-08-10",
  "jobs": [
    {"schedule_id":"day-open","session":"day","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"testdata/day.json","evidence_path":"C:/temp/day.json"},
    {"schedule_id":"night-open","session":"night","scheduled_at":"2026-08-10T18:00:00+08:00","lease_seconds":60,"input_path":"testdata/night.json","evidence_path":"C:/temp/night.json"},
    {"schedule_id":"cross-open","session":"cross_midnight","scheduled_at":"2026-08-11T00:30:00+08:00","lease_seconds":60,"input_path":"testdata/cross.json","evidence_path":"C:/temp/cross.json"}
  ]
}`))
	if err != nil {
		t.Fatal(err)
	}
	if manifest.ReleaseID != "offline-release" || len(manifest.Jobs) != 3 || manifest.Jobs[2].Session != "cross_midnight" {
		t.Fatalf("manifest = %#v", manifest)
	}
}

func TestDecodeRejectsUnknownDuplicateAndInvalidFields(t *testing.T) {
	valid := `{"schema_version":1,"release_id":"offline-release","trading_date":"2026-08-10","jobs":[{"schedule_id":"day","session":"day","scheduled_at":"2026-08-10T09:00:00+08:00","lease_seconds":60,"input_path":"input.json","evidence_path":"C:/temp/out.json"}]}`
	for name, value := range map[string]string{
		"unknown":   strings.Replace(valid, `"schema_version":1`, `"schema_version":1,"unexpected":true`, 1),
		"duplicate": strings.Replace(valid, `]}`, `,{"schedule_id":"day","session":"day","scheduled_at":"2026-08-10T10:00:00+08:00","lease_seconds":60,"input_path":"input2.json","evidence_path":"C:/temp/out2.json"}]}`, 1),
		"session":   strings.Replace(valid, `"session":"day"`, `"session":"weekend"`, 1),
		"time":      strings.Replace(valid, `2026-08-10T09:00:00+08:00`, `not-a-time`, 1),
		"lease":     strings.Replace(valid, `"lease_seconds":60`, `"lease_seconds":14`, 1),
		"path":      strings.Replace(valid, `"input_path":"input.json"`, `"input_path":""`, 1),
	} {
		t.Run(name, func(t *testing.T) {
			if _, err := Decode([]byte(value)); err == nil {
				t.Fatalf("invalid manifest was accepted: %s", name)
			}
		})
	}
}
