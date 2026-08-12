package diagnosticpaper

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"regexp"
	"time"
)

var catalogIdentityPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9-]{0,126}[a-z0-9]$`)
var catalogVersionPattern = regexp.MustCompile(`^[0-9]+\.[0-9]+\.[0-9]+$`)

type Submission struct {
	SchemaVersion    int    `json:"diagnostic_paper_schema_version"`
	CycleID          string `json:"cycle_id"`
	TradingDate      string `json:"trading_date"`
	StrategyID       string `json:"strategy_id"`
	StrategyVersion  string `json:"strategy_version"`
	StrategyStage    string `json:"strategy_catalog_stage"`
	Side             Side   `json:"side"`
	AssessmentSHA256 string `json:"assessment_sha256"`
}

func DecodeSubmission(raw []byte) (Submission, error) {
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.DisallowUnknownFields()
	var submission Submission
	if err := decoder.Decode(&submission); err != nil {
		return Submission{}, ErrInvalidRequest
	}
	var trailing any
	if err := decoder.Decode(&trailing); !errors.Is(err, io.EOF) {
		return Submission{}, ErrInvalidRequest
	}
	date, err := time.Parse(time.DateOnly, submission.TradingDate)
	if err != nil || submission.SchemaVersion != 1 || submission.CycleID != "diagnostic-"+date.Format("20060102") || !catalogIdentityPattern.MatchString(submission.StrategyID) || !catalogVersionPattern.MatchString(submission.StrategyVersion) || submission.StrategyStage != "backtested" || (submission.Side != Buy && submission.Side != Sell) || !sha256Pattern.MatchString(submission.AssessmentSHA256) {
		return Submission{}, ErrInvalidRequest
	}
	return submission, nil
}

func (s Submission) Request(resumeState string) (Request, error) {
	date, err := time.Parse(time.DateOnly, s.TradingDate)
	if err != nil {
		return Request{}, ErrInvalidRequest
	}
	location := time.FixedZone("Asia/Taipei", 8*60*60)
	entry := time.Date(date.Year(), date.Month(), date.Day(), 8, 45, 0, 0, location)
	request := Request{
		CycleID: s.CycleID, TaskID: "diagnostic-paper-" + date.Format("20060102"), At: entry,
		CloseAt: entry.Add(4*time.Hour + 50*time.Minute), StrategyID: s.StrategyID,
		StrategyVersion: s.StrategyVersion, StrategyStatus: "diagnostic_paper",
		Contract: "TMFR1", Side: s.Side, Quantity: 1,
		ProtectiveStopLossTWD: 4_000, AssessmentSHA256: s.AssessmentSHA256,
		ResumeState: resumeState,
	}
	if err = validateRequest(request); err != nil {
		return Request{}, fmt.Errorf("%w: submission", err)
	}
	return request, nil
}

func VerifyCatalog(repositoryRoot string, submission Submission) error {
	root, err := filepath.Abs(repositoryRoot)
	if err != nil || !catalogIdentityPattern.MatchString(submission.StrategyID) || !catalogVersionPattern.MatchString(submission.StrategyVersion) {
		return ErrInvalidRequest
	}
	path := filepath.Join(root, "strategies", "state", submission.StrategyID, submission.StrategyVersion+".json")
	raw, err := os.ReadFile(path)
	if err != nil {
		return ErrInvalidRequest
	}
	var state struct {
		StrategyID string `json:"strategy_id"`
		Version    string `json:"version"`
		Stage      string `json:"stage"`
	}
	if err = json.Unmarshal(raw, &state); err != nil || state.StrategyID != submission.StrategyID || state.Version != submission.StrategyVersion || state.Stage != submission.StrategyStage || state.Stage != "backtested" {
		return ErrInvalidRequest
	}
	return nil
}
