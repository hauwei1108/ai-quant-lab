package diagnosticpaper

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"time"
)

type Submission struct {
	SchemaVersion    int    `json:"diagnostic_paper_schema_version"`
	CycleID          string `json:"cycle_id"`
	TradingDate      string `json:"trading_date"`
	StrategyID       string `json:"strategy_id"`
	StrategyVersion  string `json:"strategy_version"`
	StrategyStatus   string `json:"strategy_status"`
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
	if err != nil || submission.SchemaVersion != 1 || submission.CycleID != "diagnostic-"+date.Format("20060102") || submission.StrategyID == "" || submission.StrategyVersion == "" || submission.StrategyStatus == "" || (submission.Side != Buy && submission.Side != Sell) || !sha256Pattern.MatchString(submission.AssessmentSHA256) {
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
		StrategyVersion: s.StrategyVersion, StrategyStatus: s.StrategyStatus,
		Contract: "TMFR1", Side: s.Side, Quantity: 1,
		ProtectiveStopLossTWD: 4_000, AssessmentSHA256: s.AssessmentSHA256,
		ResumeState: resumeState,
	}
	if err = validateRequest(request); err != nil {
		return Request{}, fmt.Errorf("%w: submission", err)
	}
	return request, nil
}
