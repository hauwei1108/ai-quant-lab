// Package schedulemanifest 解碼 Runtime Host 候選只載入一次的有限離線 Job；
// 它沒有 Timer、輪詢或營運副作用。
package schedulemanifest

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"strings"
	"time"
)

const SchemaVersion = 1

type Manifest struct {
	ReleaseID   string
	TradingDate string
	Jobs        []Job
}

type Job struct {
	ScheduleID   string
	Session      string
	ScheduledAt  time.Time
	Lease        time.Duration
	InputPath    string
	EvidencePath string
}

type rawManifest struct {
	SchemaVersion *int      `json:"schema_version"`
	ReleaseID     *string   `json:"release_id"`
	TradingDate   *string   `json:"trading_date"`
	Jobs          *[]rawJob `json:"jobs"`
}

type rawJob struct {
	ScheduleID   *string `json:"schedule_id"`
	Session      *string `json:"session"`
	ScheduledAt  *string `json:"scheduled_at"`
	LeaseSeconds *int    `json:"lease_seconds"`
	InputPath    *string `json:"input_path"`
	EvidencePath *string `json:"evidence_path"`
}

// Decode 嚴格驗證 Schema v1。此處只要求 Path 必須存在於契約中；
// Filesystem 與 Evidence Contract 驗證由實際使用它們的整合 Runtime seam 負責。
func Decode(content []byte) (Manifest, error) {
	var raw rawManifest
	decoder := json.NewDecoder(bytes.NewReader(content))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&raw); err != nil {
		return Manifest{}, err
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Manifest{}, errors.New("schedule manifest has trailing JSON")
	}
	if raw.SchemaVersion == nil || raw.ReleaseID == nil || raw.TradingDate == nil || raw.Jobs == nil {
		return Manifest{}, errors.New("schedule manifest missing required field")
	}
	if *raw.SchemaVersion != SchemaVersion || !required(*raw.ReleaseID) || !validTradingDate(*raw.TradingDate) || len(*raw.Jobs) == 0 {
		return Manifest{}, errors.New("schedule manifest header is invalid")
	}
	seen := make(map[string]struct{}, len(*raw.Jobs))
	jobs := make([]Job, 0, len(*raw.Jobs))
	for _, item := range *raw.Jobs {
		if item.ScheduleID == nil || item.Session == nil || item.ScheduledAt == nil || item.LeaseSeconds == nil || item.InputPath == nil || item.EvidencePath == nil {
			return Manifest{}, errors.New("schedule job missing required field")
		}
		if !required(*item.ScheduleID) || !knownSession(*item.Session) || !required(*item.InputPath) || !required(*item.EvidencePath) || *item.LeaseSeconds < 15 || *item.LeaseSeconds > 3600 {
			return Manifest{}, errors.New("schedule job is invalid")
		}
		if _, duplicate := seen[*item.ScheduleID]; duplicate {
			return Manifest{}, fmt.Errorf("duplicate schedule job: %s", *item.ScheduleID)
		}
		at, err := time.Parse(time.RFC3339, *item.ScheduledAt)
		if err != nil {
			return Manifest{}, fmt.Errorf("schedule time is invalid: %w", err)
		}
		seen[*item.ScheduleID] = struct{}{}
		jobs = append(jobs, Job{ScheduleID: *item.ScheduleID, Session: *item.Session, ScheduledAt: at, Lease: time.Duration(*item.LeaseSeconds) * time.Second, InputPath: *item.InputPath, EvidencePath: *item.EvidencePath})
	}
	return Manifest{ReleaseID: *raw.ReleaseID, TradingDate: *raw.TradingDate, Jobs: jobs}, nil
}

func required(value string) bool {
	return value != "" && strings.TrimSpace(value) == value && !strings.ContainsRune(value, '\x00')
}

func validTradingDate(value string) bool {
	parsed, err := time.Parse("2006-01-02", value)
	return err == nil && parsed.Format("2006-01-02") == value
}

func knownSession(value string) bool {
	return value == "day" || value == "night" || value == "cross_midnight"
}
